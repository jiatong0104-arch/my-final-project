"""「上課十分鐘」影片的上傳與壓縮。

流程：
1. 瀏覽器把原始檔直接傳到 R2 的私密資料夾（不經過網站，所以不受 Cloudflare 單次 100 MB 的限制）。
   沒有設定 R2 時（本機開發），改成一般的表單上傳。
2. 老師送出表單 → start()：記下原始檔，排入背景工作。
3. 背景工作 process()：檢查長度 → 壓成最高 720p → 進入「審核中」並通知管理員 → 刪除原始檔。
處理期間，老師原本的影片維持不變。
"""

import json
import logging
import shutil
import subprocess
import tempfile
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core import signing
from django.core.files import File
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.core.uploads import VIDEO_TYPES, RandomName, private_storage, video_seconds
from apps.matching.notifications import full_url, notify_admins, queue_email

from . import cache as tutor_cache
from .models import TutorProfile, VideoStatus

logger = logging.getLogger(__name__)

RAW_FOLDER = "tutors/trial_raw"
TOKEN_SALT = "trial-video-upload"
TOKEN_MAX_AGE = 6 * 60 * 60  # 秒：大檔案用手機網路可能要傳很久
STUCK_AFTER = timedelta(hours=3)
FFMPEG_TIMEOUT = 2 * 60 * 60


class VideoError(Exception):
    """可以直接告訴老師的失敗原因。"""


# ── 上傳 ──────────────────────────────────────────────────────

def create_upload(user, filename, size):
    """產生一個有時效的 R2 上傳網址，只能用來傳這一個檔案（檔名、大小、格式都固定）。"""
    import boto3
    from botocore.config import Config

    ext = Path(filename).suffix.lower()
    name = RandomName(RAW_FOLDER)(None, filename)
    client = boto3.client(
        "s3",
        endpoint_url=settings.R2_OPTIONS["endpoint_url"],
        aws_access_key_id=settings.R2_OPTIONS["access_key"],
        aws_secret_access_key=settings.R2_OPTIONS["secret_key"],
        region_name="auto",
        # when_required：不要在網址裡加檢查碼，瀏覽器算不出來會被 R2 拒絕
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}, request_checksum_calculation="when_required"),
    )
    content_type = VIDEO_TYPES[ext]
    url = client.generate_presigned_url(
        "put_object",
        Params={
            "Bucket": settings.R2_BUCKET_NAME, "Key": f"private/{name}",
            "ContentType": content_type, "ContentLength": size,
        },
        ExpiresIn=3600,
    )
    token = signing.dumps({"name": name, "user": user.id, "size": size}, salt=TOKEN_SALT)
    return {"url": url, "content_type": content_type, "token": token}


def read_upload(token, user):
    """確認這個上傳是這位使用者的，而且檔案真的傳完了。回傳檔名；不對就回傳 None。"""
    try:
        data = signing.loads(token, salt=TOKEN_SALT, max_age=TOKEN_MAX_AGE)
    except signing.BadSignature:
        return None
    if data["user"] != user.id:
        return None
    try:
        if private_storage.size(data["name"]) != data["size"]:
            return None
    except Exception:  # 檔案不存在或 R2 連不上
        logger.warning("找不到剛上傳的「上課十分鐘」影片：%s", data["name"], exc_info=True)
        return None
    return data["name"]


def start(tutor, raw, caption):
    """記下原始檔並排入背景工作。raw 是 R2 上的檔名（直接上傳），或表單上傳的檔案。"""
    from .tasks import process_trial_video

    old_raw = tutor.trial_video_raw.name
    if isinstance(raw, str):
        tutor.trial_video_raw.name = raw
    else:
        tutor.trial_video_raw = raw
    tutor.trial_video_raw_caption = caption
    tutor.trial_video_job = "processing"
    tutor.trial_video_job_at = timezone.now()
    tutor.trial_video_job_error = ""
    tutor.save(update_fields=[
        "trial_video_raw", "trial_video_raw_caption", "trial_video_job", "trial_video_job_at", "trial_video_job_error",
    ])
    name = tutor.trial_video_raw.name
    if old_raw and old_raw != name:
        private_storage.delete(old_raw)
    transaction.on_commit(lambda: process_trial_video.delay(tutor.pk, name))


# ── 背景處理 ──────────────────────────────────────────────────

def process(tutor_id, raw_name):
    tutor = TutorProfile.objects.select_related("user").filter(
        pk=tutor_id, trial_video_raw=raw_name, trial_video_job="processing",
    ).first()
    if tutor is None:
        return "skipped"  # 老師又換了一部，或老師檔案已刪除
    try:
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / f"raw{Path(raw_name).suffix}"
            _download(raw_name, source)
            result = _compress(source, Path(folder) / "720p.mp4")
            _finish(tutor, raw_name, result)
        return "ok"
    except VideoError as error:
        fail(tutor, raw_name, str(error))
    except Exception:
        logger.exception("「上課十分鐘」影片處理失敗：老師 #%s", tutor_id)
        fail(tutor, raw_name, "影片處理時發生問題，請重新上傳一次。")
    return "failed"


def _download(name, target):
    bucket = getattr(private_storage, "bucket", None)
    if bucket is not None:
        # 直接寫到硬碟：影片可能有 1–2 GB，不能放進記憶體
        bucket.download_file(f"private/{name}", str(target))
        return
    with private_storage.open(name) as source, open(target, "wb") as output:
        shutil.copyfileobj(source, output)


def _container(path):
    """看檔頭決定格式並告訴 ffmpeg，不讓它自己猜：避免偽裝成影片的檔案觸發別的功能。"""
    with open(path, "rb") as f:
        head = f.read(12)
    if head[4:8] == b"ftyp":
        return "mov"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "matroska"
    raise VideoError("這個檔案看起來不是影片，請重新選擇。")


def _check_length(seconds):
    limit = settings.TRIAL_VIDEO_MAX_MINUTES
    if seconds and seconds > limit * 60 + 10:
        raise VideoError(f"影片最長 {limit} 分鐘，這部大約 {seconds / 60:.1f} 分鐘，請剪短後再上傳。")


def _compress(source, target):
    container = _container(source)
    if not settings.TRIAL_VIDEO_TRANSCODE:
        with open(source, "rb") as f:
            _check_length(video_seconds(File(f)))
        return source

    safe = ["-protocol_whitelist", "file", "-f", container]
    probe = subprocess.run(
        ["ffprobe", "-v", "error", *safe, "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(source)],
        capture_output=True, timeout=120,
    )
    info = json.loads(probe.stdout or b"{}")
    if probe.returncode or not any(s.get("codec_type") == "video" for s in info.get("streams", [])):
        raise VideoError("這部影片無法讀取，可能沒有錄完整，請換一部再試。")
    _check_length(float(info.get("format", {}).get("duration") or 0))

    # 橫的影片高度最多 720、直的寬度最多 720；原本就比較小的不放大
    scale = "scale=w='if(gte(iw,ih),-2,trunc(min(720,iw)/2)*2)':h='if(gte(iw,ih),trunc(min(720,ih)/2)*2,-2)'"
    result = subprocess.run(
        [
            "ffmpeg", "-nostdin", "-v", "error", "-y", *safe, "-i", str(source),
            "-map", "0:v:0", "-map", "0:a:0?",
            "-vf", scale, "-fpsmax", "30",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-maxrate", "1500k", "-bufsize", "3000k",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-ac", "2",
            "-map_metadata", "-1",  # 清掉拍攝地點等資訊
            "-t", str(settings.TRIAL_VIDEO_MAX_MINUTES * 60 + 10),
            "-movflags", "+faststart",  # 不用等整部下載完就能播
            str(target),
        ],
        capture_output=True, timeout=FFMPEG_TIMEOUT,
    )
    if result.returncode or not target.exists():
        logger.error("ffmpeg 失敗：%s", result.stderr.decode(errors="replace")[-1000:])
        raise VideoError("這部影片無法轉檔，請換一部，或用手機重新錄一次。")
    return target


def _finish(tutor, raw_name, path):
    field = TutorProfile._meta.get_field("trial_video")
    with open(path, "rb") as f:
        name = field.storage.save(field.generate_filename(tutor, path.name), File(f))
    with transaction.atomic():
        current = TutorProfile.objects.filter(pk=tutor.pk).values_list("trial_video", flat=True).first()
        updated = TutorProfile.objects.filter(pk=tutor.pk, trial_video_raw=raw_name, trial_video_job="processing").update(
            trial_video=name, trial_video_caption=tutor.trial_video_raw_caption,
            trial_video_status=VideoStatus.PENDING, trial_video_note="", trial_video_rejected_at=None, trial_video_appeal="",
            trial_video_raw="", trial_video_raw_caption="", trial_video_job="", trial_video_job_at=None, updated_at=timezone.now(),
        )
    if not updated:  # 處理到一半老師又換了一部
        field.storage.delete(name)
        return
    if current:
        field.storage.delete(current)
    private_storage.delete(raw_name)
    tutor_cache.bump_version()
    caption = tutor.trial_video_raw_caption
    notify_admins(
        f"{tutor.display_name} 的「上課十分鐘」影片等你審核",
        [f"{tutor.display_name} 上傳了「上課十分鐘」影片，等你審核。", *([f"影片說明：{caption}"] if caption else [])],
        reverse("admin:tutors_videoreview_changelist") + "?status=pending",
    )


def fail(tutor, raw_name, reason):
    updated = TutorProfile.objects.filter(pk=tutor.pk, trial_video_raw=raw_name, trial_video_job="processing").update(
        trial_video_raw="", trial_video_raw_caption="", trial_video_job="failed", trial_video_job_at=None,
        trial_video_job_error=reason[:200],
    )
    if not updated:
        return
    private_storage.delete(raw_name)
    queue_email(
        tutor.user,
        "你的「上課十分鐘」影片沒有處理成功",
        [
            "你剛剛上傳的「上課十分鐘」影片沒有處理成功。",
            f"原因：{reason}",
            "",
            "請到個人頁重新上傳：",
            full_url(reverse("tutors:detail", args=[tutor.id])),
        ],
    )


def clean_uploads():
    """清掉中斷的工作（例如處理到一半主機重開），以及傳到 R2 卻沒有送出表單的原始檔。"""
    stuck = TutorProfile.objects.select_related("user").filter(
        trial_video_job="processing", trial_video_job_at__lt=timezone.now() - STUCK_AFTER,
    )
    count = 0
    for tutor in stuck:
        fail(tutor, tutor.trial_video_raw.name, "影片處理中斷了，請重新上傳一次。")
        count += 1
    bucket = getattr(private_storage, "bucket", None)
    if bucket is not None:
        used = set(TutorProfile.objects.exclude(trial_video_raw="").values_list("trial_video_raw", flat=True))
        yesterday = timezone.now() - timedelta(days=1)
        for item in bucket.objects.filter(Prefix=f"private/{RAW_FOLDER}/"):
            if item.last_modified < yesterday and item.key.removeprefix("private/") not in used:
                item.delete()
                count += 1
    return count
