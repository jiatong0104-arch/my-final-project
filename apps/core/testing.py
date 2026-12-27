"""測試用的小工具：建立使用者、產生圖片、把上傳檔案放到暫存資料夾。"""

import io
import itertools
import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from PIL import Image

PASSWORD = "pass12345"
_phone_numbers = itertools.count(1)


def email_for(key):
    """測試裡用一個短名字代表一位使用者：teacher → teacher@test.tw"""
    return f"{key}@test.tw"


def user_key(user):
    """email_for 的反向：teacher@test.tw → teacher（方便比對列表裡有哪些人）"""
    return user.email.split("@")[0]


def make_user(key, **extra):
    """建立一位有完整基本資料的使用者；手機號碼自動編號，不會重複。"""
    fields = {
        "display_name": key,
        "phone": f"+88690000{next(_phone_numbers):04d}",
        **extra,
    }
    return get_user_model().objects.create_user(email=email_for(key), password=PASSWORD, **fields)


def login_as(client, key):
    client.force_login(get_user_model().objects.get(email=email_for(key)))


def make_image(name="photo.jpg", size=(64, 48), fmt="JPEG", with_exif=False):
    buffer = io.BytesIO()
    image = Image.new("RGB", size, "red")
    kwargs = {}
    if with_exif:
        exif = Image.Exif()
        exif[0x010F] = "PhoneMaker"  # Make
        kwargs["exif"] = exif
    image.save(buffer, format=fmt, **kwargs)
    content_type = {"JPEG": "image/jpeg", "PNG": "image/png"}[fmt]
    return SimpleUploadedFile(name, buffer.getvalue(), content_type=content_type)


def make_video(name="lesson.mp4"):
    # MP4 檔頭：前 4 個位元組是長度，接著是 "ftyp"
    return SimpleUploadedFile(name, b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 100, content_type="video/mp4")


class TempMediaMixin:
    """每個測試都用新的暫存資料夾存上傳檔案，測完刪掉，不會弄髒專案的 media/。"""

    def upload_trial(self, **data):
        """上傳上課十分鐘影片，並把背景工作也跑完。"""
        from django.urls import reverse

        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("tutors:trial-video-upload"), data)

    def setUp(self):
        super().setUp()
        self._media = tempfile.mkdtemp()
        self._private = tempfile.mkdtemp()
        self._override = override_settings(MEDIA_ROOT=self._media, PRIVATE_MEDIA_ROOT=self._private)
        self._override.enable()
        # private_storage 第一次使用時才建立；清掉它，才會套用新的暫存資料夾
        from django.utils.functional import empty
        from apps.core.uploads import private_storage
        private_storage._wrapped = empty

    def tearDown(self):
        self._override.disable()
        from django.utils.functional import empty
        from apps.core.uploads import private_storage
        private_storage._wrapped = empty
        shutil.rmtree(self._media, ignore_errors=True)
        shutil.rmtree(self._private, ignore_errors=True)
        super().tearDown()
