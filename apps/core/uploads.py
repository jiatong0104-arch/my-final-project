"""上傳檔案的共用工具：存放位置、檔名、檢查格式與大小。

兩種存放位置（.env 有設定 R2 時改存 Cloudflare R2，見 settings 的 USE_R2）：
- 公開（default_storage → media/ 或 R2 public/）：老師動態的照片、影片、上課十分鐘影片。
- 私密（private_storage → private_media/ 或 R2 private/）：身分證件、聊天室圖片。
  url() 會直接報錯，所以不會產生公開網址，只能透過檢查權限的 View 讀取。
"""

import io
import struct
import uuid
import zipfile
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible
from django.utils.functional import LazyObject

from PIL import Image, ImageOps, UnidentifiedImageError


class PrivateFileSystemStorage(FileSystemStorage):
    """存在 PRIVATE_MEDIA_ROOT，而且故意不提供網址：要看檔案只能經過檢查權限的 View。"""

    def url(self, name):
        raise ValueError("私密檔案沒有公開網址，請透過檢查權限的 View 讀取。")


def _private_r2_storage():
    """正式環境：私密檔案存在 R2 的 private/ 資料夾，一樣不提供網址。"""
    from storages.backends.s3 import S3Storage

    class PrivateR2Storage(S3Storage):
        def url(self, name, *args, **kwargs):
            raise ValueError("私密檔案沒有公開網址，請透過檢查權限的 View 讀取。")

    return PrivateR2Storage(**{**settings.R2_OPTIONS, "location": "private"})


class _PrivateStorage(LazyObject):
    def _setup(self):
        if getattr(settings, "USE_R2", False):
            self._wrapped = _private_r2_storage()
        else:
            self._wrapped = PrivateFileSystemStorage(location=settings.PRIVATE_MEDIA_ROOT)


private_storage = _PrivateStorage()


def get_private_storage():
    """給 FileField(storage=...) 用；寫成函式，migration 才不會把路徑寫死。"""
    return private_storage


@deconstructible
class RandomName:
    """把上傳的檔名換成隨機字串：避免檔名洩漏個資（例如「王小明_學生證.jpg」），也不會撞名。"""

    def __init__(self, folder):
        self.folder = folder

    def __call__(self, instance, filename):
        ext = Path(filename).suffix.lower()[:10]
        return f"{self.folder}/{uuid.uuid4().hex}{ext}"

    def __eq__(self, other):
        return isinstance(other, RandomName) and other.folder == self.folder


def limit_mb(kind):
    return settings.UPLOAD_LIMITS_MB[kind]


def check_size(file, kind):
    limit = limit_mb(kind)
    if file.size > limit * 1024 * 1024:
        raise ValidationError(f"檔案太大了，上限是 {limit} MB。")


IMAGE_FORMATS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "GIF": ".gif"}


def clean_image(file, max_side=2000):
    """確認是真的圖片，並重新存一份：
    - 縮小到最長邊 max_side 像素，節省空間；
    - 依照 EXIF 轉正手機拍的照片；
    - 重新存檔時不保留 EXIF，順便清掉照片裡的 GPS 位置等個資。
    回傳新的 ContentFile。
    """
    check_size(file, "image")
    try:
        image = Image.open(file)
        image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValidationError("無法讀取這張圖片，請上傳 JPG、PNG 或 WEBP。")
    if image.format not in IMAGE_FORMATS:
        raise ValidationError("只能上傳 JPG、PNG、WEBP 或 GIF 圖片。")

    image = ImageOps.exif_transpose(image)
    image.thumbnail((max_side, max_side))
    output = io.BytesIO()
    if image.format == "PNG" or image.mode in ("RGBA", "LA", "P"):
        image.save(output, format="PNG", optimize=True)
        ext = ".png"
    else:
        image.convert("RGB").save(output, format="JPEG", quality=85, optimize=True)
        ext = ".jpg"
    return ContentFile(output.getvalue(), name=f"image{ext}")


def clean_document(file):
    """身分證件：可以是照片（JPG、PNG）或 PDF。"""
    check_size(file, "document")
    head = file.read(5)
    file.seek(0)
    if head == b"%PDF-":
        return file
    try:
        return clean_image(file)
    except ValidationError:
        raise ValidationError("請上傳證件的照片（JPG、PNG）或 PDF 檔。")


MATERIAL_TYPES = (".pdf", ".docx", ".pptx", ".txt")


def clean_material(file):
    """老師教材：PDF、Word、PowerPoint、純文字。除了副檔名，也檢查內容真的是那種檔案、沒有夾帶巨集。"""
    name = Path(file.name).name
    limit = limit_mb("material")
    if file.size > limit * 1024 * 1024:
        raise ValidationError(f"「{name}」太大了，每份上限是 {limit} MB。")
    ext = Path(name).suffix.lower()
    if ext in (".doc", ".ppt"):
        raise ValidationError(f"「{name}」是舊版格式，請另存成 {ext}x 或 PDF 再上傳。")
    if ext not in MATERIAL_TYPES:
        raise ValidationError(f"「{name}」不能上傳，只接受 PDF、Word（docx）、PowerPoint（pptx）和文字檔（txt）。")
    file.seek(0)
    if ext == ".pdf":
        valid = file.read(5) == b"%PDF-"
    elif ext == ".txt":
        valid = b"\x00" not in file.read(4096)
    else:
        try:
            names = zipfile.ZipFile(file).namelist()
        except (zipfile.BadZipFile, ValueError, OSError):
            names = []
        folder = "word/" if ext == ".docx" else "ppt/"
        valid = any(n.startswith(folder) for n in names) and not any("vbaproject" in n.lower() for n in names)
    file.seek(0)
    if not valid:
        raise ValidationError(f"「{name}」的內容和副檔名不符，請確認檔案可以正常打開再上傳。")
    return file


VIDEO_TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".m4v": "video/mp4"}


def video_seconds(file):
    """從 MP4／MOV 的檔案資訊（moov → mvhd）讀出影片有幾秒；讀不到就回傳 None（例如 WEBM）。

    MP4 由一塊一塊的資料組成，每塊開頭是「長度 4 bytes＋名稱 4 bytes」，所以可以直接跳過影像內容，不用整個讀完。
    """
    file.seek(0)
    end = file.size
    try:
        while file.tell() + 8 <= end:
            start = file.tell()
            size, name = struct.unpack(">I4s", file.read(8))
            header = 8
            if size == 1:  # 長度太大放不下，改放在後面 8 bytes
                size, header = struct.unpack(">Q", file.read(8))[0], 16
            elif size == 0:  # 這一塊到檔案結尾
                size = end - start
            if size < header:
                return None
            if name == b"moov":
                end = min(end, start + size)  # 進到 moov 裡面繼續找 mvhd
                continue
            if name == b"mvhd":
                version = file.read(4)[0]
                file.seek(16 if version == 1 else 8, 1)  # 跳過建立、修改時間
                scale, length = struct.unpack(">IQ" if version == 1 else ">II", file.read(12 if version == 1 else 8))
                return length / scale if scale else None
            file.seek(start + size)
        return None
    except (struct.error, IndexError):
        return None
    finally:
        file.seek(0)


def clean_video(file, max_minutes=None):
    """影片：檢查副檔名、檔頭、大小；有給 max_minutes 就再檢查長度。"""
    check_size(file, "video")
    ext = Path(file.name).suffix.lower()
    if ext not in VIDEO_TYPES:
        raise ValidationError("只能上傳 MP4、MOV 或 WEBM 影片。")
    head = file.read(12)
    file.seek(0)
    # MP4／MOV 的第 4–8 個位元組是 "ftyp"；WEBM 開頭是 1A 45 DF A3
    if head[4:8] != b"ftyp" and not head.startswith(b"\x1a\x45\xdf\xa3"):
        raise ValidationError("這個檔案看起來不是影片，請重新選擇。")
    if max_minutes:
        seconds = video_seconds(file)
        if seconds and seconds > max_minutes * 60 + 10:  # 多給 10 秒，不為了一點點誤差退回
            raise ValidationError(f"影片最長 {max_minutes} 分鐘，這部大約 {seconds / 60:.1f} 分鐘，請剪短後再上傳。")
    return file
