from .base import *

DEBUG = True

ALLOWED_HOSTS = []
 #ALLOWED_HOSTS 用來限制哪些網址可連到 Django，避免 HTTP Host header 攻擊

#開發環境中，DEBUG = True 且 ALLOWED_HOSTS = [] 時，Django 會自動允許 localhost、127.0.0.1 與 [::1]，因此使用 http://127.0.0.1:8000/ 練習時不需要填入任何值。
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

# 開發與跑測試時不用壓縮／加雜湊的靜態檔設定。
# 原因：跑測試時 Django 會把 DEBUG 設成 False，若沿用 base.py 的 Manifest 設定，
# 沒先 collectstatic 就會出現「Missing staticfiles manifest entry」錯誤。
# 正式環境（prod.py）沿用 base.py 的 WhiteNoise 設定。
STORAGES = {
    **STORAGES,
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}

# 跑測試時改用很快的密碼雜湊（只在 test 指令生效）。
# 正式的密碼雜湊故意算得很慢來防破解，但測試會建立大量帳號，會拖慢整體速度。
import sys

if "test" in sys.argv:
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    # 測試用記憶體快取：不需要開著 Redis 也能跑測試，而且每次測試互不干擾
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    # allauth 的次數限制記在快取裡，測試之間會互相影響（例如同一信箱 3 分鐘內只寄一次驗證信）
    ACCOUNT_RATE_LIMITS = False
    # 測試時 task 直接在同一個行程執行，不需要開 Redis 和 worker
    CELERY_TASK_ALWAYS_EAGER = True
    CELERY_TASK_EAGER_PROPAGATES = True
    # 測試不連 R2：上傳檔案一律存本機暫存資料夾
    USE_R2 = False
    # 測試用的假影片不能壓縮；要測壓縮的測試會自己打開
    TRIAL_VIDEO_TRANSCODE = False
    STORAGES = {**STORAGES, "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
