"""私密檔案的回應：權限檢查由各個 View 自己做，這裡只負責把檔案送出去。"""

import mimetypes
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, HttpResponseRedirect
from django.utils.http import content_disposition_header


def private_file_response(field_file):
    content_type = mimetypes.guess_type(field_file.name)[0] or "application/octet-stream"
    response = FileResponse(field_file.open("rb"), content_type=content_type)
    response["Content-Disposition"] = f'inline; filename="{Path(field_file.name).name}"'
    # 不讓瀏覽器或中間的伺服器快取私密檔案，也不讓瀏覽器猜測檔案類型
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def download_response(field_file, filename):
    """下載檔案（一律存檔，不在瀏覽器直接打開）。

    正式環境轉到 R2 的簽名網址，檔案不經過主機，不佔主機的記憶體；本機開發直接讀硬碟。
    """
    if settings.USE_R2:
        return HttpResponseRedirect(field_file.storage.url(field_file.name, parameters={
            "ResponseContentDisposition": content_disposition_header(True, filename),
            "ResponseContentType": "application/octet-stream",
        }))
    response = FileResponse(field_file.open("rb"), as_attachment=True, filename=filename)
    response["X-Content-Type-Options"] = "nosniff"
    return response
