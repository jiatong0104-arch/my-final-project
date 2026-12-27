"""影片審核：老師上傳的「上課十分鐘」影片、動態影片要管理員在後台通過才會公開。

通過或退回都會寄信通知老師（經 Celery 在背景寄出）。
"""

from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from apps.matching.notifications import full_url, queue_email

from .models import TRIAL_VIDEO_APPEAL_DAYS, TutorProfile, VideoStatus


def _profile_url(tutor):
    return full_url(reverse("tutors:detail", args=[tutor.id]))


def approve_trial_video(tutor):
    tutor.trial_video_status = VideoStatus.APPROVED
    tutor.trial_video_note = ""
    tutor.trial_video_rejected_at = None
    tutor.trial_video_appeal = ""
    tutor.save(update_fields=[
        "trial_video_status", "trial_video_note", "trial_video_rejected_at", "trial_video_appeal", "updated_at",
    ])
    queue_email(
        tutor.user,
        "你的「上課十分鐘」影片已成功上架",
        [
            "你上傳的「上課十分鐘」影片已經通過審核，現在家長和學生都看得到了！",
            "列表上你的卡片也會出現「上課十分鐘」標章。",
            "",
            "看看你的個人頁：",
            _profile_url(tutor),
        ],
    )


def reject_trial_video(tutor):
    """退回（還沒公開）或下架（已經公開）「上課十分鐘」影片，並告訴老師 7 天內可以申訴。"""
    was_public = tutor.trial_video_status == VideoStatus.APPROVED
    tutor.trial_video_status = VideoStatus.REJECTED
    tutor.trial_video_rejected_at = timezone.now()
    tutor.trial_video_appeal = ""
    tutor.save(update_fields=[
        "trial_video_status", "trial_video_note", "trial_video_rejected_at", "trial_video_appeal", "updated_at",
    ])
    deadline = timezone.localtime(tutor.trial_video_delete_at).strftime("%Y/%m/%d %H:%M")
    queue_email(
        tutor.user,
        "你的「上課十分鐘」影片已被下架" if was_public else "你的「上課十分鐘」影片沒有通過審核",
        [
            "你的「上課十分鐘」影片已經被下架，家長和學生目前看不到。" if was_public
            else "很抱歉，你上傳的「上課十分鐘」影片這次沒有通過審核，目前不會公開。",
            f"原因：{tutor.trial_video_note or '影片內容不符合「上課十分鐘」影片的規範。'}",
            "",
            f"如果你認為有誤會，可以在 {deadline} 前（{TRIAL_VIDEO_APPEAL_DAYS} 天內）到個人頁提出申訴：",
            _profile_url(tutor),
            "",
            "超過期限沒有申訴，系統會自動刪除這部影片。你隨時可以重新上傳一部新的影片。",
        ],
    )


def appeal_trial_video(tutor, text):
    """老師申訴：暫停自動刪除，等管理員處理。剛好過期或已經申訴過就回傳 False。"""
    return bool(
        TutorProfile.objects.filter(
            pk=tutor.pk,
            trial_video_status=VideoStatus.REJECTED,
            trial_video_appeal="",
            trial_video_rejected_at__gt=timezone.now() - timedelta(days=TRIAL_VIDEO_APPEAL_DAYS),
        ).exclude(trial_video="").update(trial_video_appeal=text)
    )


def _erase_trial_video(tutor, **conditions):
    """永久刪除影片檔、說明和審核紀錄（老師檔案不受影響）。

    先用條件更新資料庫、成功了才刪檔案：如果老師剛好在這時換了新影片或提出申訴，就不會誤刪。
    """
    name = tutor.trial_video.name
    storage = tutor.trial_video.storage
    erased = TutorProfile.objects.filter(
        pk=tutor.pk, trial_video=name, trial_video_status=VideoStatus.REJECTED, **conditions,
    ).update(
        trial_video="", trial_video_caption="", trial_video_note="", trial_video_appeal="",
        trial_video_rejected_at=None, trial_video_status=VideoStatus.PENDING,
    )
    if erased:
        storage.delete(name)
    return bool(erased)


def delete_trial_video(tutor):
    """管理員手動永久刪除「未通過」的「上課十分鐘」影片。老師有申訴的話，寄信告訴他結果。"""
    if not tutor.trial_video:
        return False
    appealed = bool(tutor.trial_video_appeal)
    if not _erase_trial_video(tutor):
        return False
    if appealed:
        queue_email(
            tutor.user,
            "你的「上課十分鐘」影片申訴結果",
            [
                "我們重新看過你的「上課十分鐘」影片和申訴內容，很抱歉，這部影片還是無法上架，已經刪除。",
                "",
                "歡迎到個人頁重新上傳一部新的影片：",
                _profile_url(tutor),
            ],
        )
    return True


def delete_expired_trial_videos():
    """刪除退回或下架超過 7 天、沒有申訴的「上課十分鐘」影片，回傳刪除幾部。"""
    cutoff = timezone.now() - timedelta(days=TRIAL_VIDEO_APPEAL_DAYS)
    expired = TutorProfile.objects.filter(
        trial_video_status=VideoStatus.REJECTED, trial_video_rejected_at__lte=cutoff, trial_video_appeal="",
    ).exclude(trial_video="")
    return sum(
        _erase_trial_video(tutor, trial_video_appeal="", trial_video_rejected_at__lte=cutoff) for tutor in expired
    )


def approve_post_video(post):
    post.video_status = VideoStatus.APPROVED
    post.video_note = ""
    post.save(update_fields=["video_status", "video_note"])
    queue_email(
        post.tutor.user,
        "你的動態影片已成功上架",
        [
            "你在動態分享的影片已經通過審核，現在大家都看得到了！",
            "",
            "看看你的個人頁：",
            _profile_url(post.tutor) + f"#post-{post.id}",
        ],
    )


def reject_post_video(post):
    post.video_status = VideoStatus.REJECTED
    post.save(update_fields=["video_status"])
    queue_email(
        post.tutor.user,
        "你的動態影片沒有通過審核",
        [
            "很抱歉，你在動態分享的影片這次沒有通過審核，這則動態目前不會公開。",
            f"原因：{post.video_note or '影片內容不符合網站規範。'}",
            "",
            "你可以刪除這則動態後重新發布：",
            _profile_url(post.tutor),
        ],
    )
