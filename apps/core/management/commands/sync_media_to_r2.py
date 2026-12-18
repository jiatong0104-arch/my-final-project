"""把本機已經上傳過的檔案（media/、private_media/）複製到 R2。

改用 R2 之後，資料庫裡舊資料指向的檔案還在本機，要先搬上去畫面才看得到。
已經在 R2 的檔案會跳過，所以重複執行也沒關係。

    uv run manage.py sync_media_to_r2
"""

from pathlib import Path

from django.conf import settings
from django.core.files import File
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError

from apps.core.uploads import private_storage


class Command(BaseCommand):
    help = "把本機 media/、private_media/ 的檔案複製到 Cloudflare R2"

    def handle(self, *args, **options):
        if not settings.USE_R2:
            raise CommandError("還沒設定 R2：請先在 .env 填好 R2_ACCOUNT_ID、R2_BUCKET_NAME 與金鑰。")
        for root, storage, label in (
            (Path(settings.MEDIA_ROOT), default_storage, "公開"),
            (Path(settings.PRIVATE_MEDIA_ROOT), private_storage, "私密"),
        ):
            if not root.exists():
                continue
            uploaded = skipped = 0
            for path in sorted(p for p in root.rglob("*") if p.is_file()):
                name = path.relative_to(root).as_posix()
                if storage.exists(name):
                    skipped += 1
                    continue
                with path.open("rb") as handle:
                    storage.save(name, File(handle))
                uploaded += 1
                self.stdout.write(f"  上傳 {label}：{name}")
            self.stdout.write(self.style.SUCCESS(f"{label}檔案：上傳 {uploaded} 個，已存在跳過 {skipped} 個"))
