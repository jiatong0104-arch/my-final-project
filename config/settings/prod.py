import os
import dj_database_url
from .base import *

DEBUG = False

ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(",")
    if host.strip()
]

DATABASES = {
    "default": dj_database_url.parse(
        os.environ["DATABASE_URL"],
        conn_max_age=600,
    )
}

SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# 網站放在 Cloudflare Tunnel 後面：使用者 →（HTTPS）→ Cloudflare →（Tunnel）→ Django。
# Django 自己收到的是 HTTP，要看 Cloudflare 加的 X-Forwarded-Proto 標頭才知道使用者原本用的是 HTTPS；
# 少了這行，SECURE_SSL_REDIRECT 會以為一直是 HTTP、不停轉址（無限重新導向）。
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# 從正式網域送出的表單（登入、刊登案件……）要列在這裡，CSRF 檢查才會通過
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]

#DJANGO_ALLOWED_HOSTS 以逗號分隔多個可接受的網站網域，例如 example.com,www.example.com。
#正式環境的 SECRET_KEY 與 DJANGO_ALLOWED_HOSTS 都不應寫死在 GitHub repository 中；
#後續部署時由部署平台的環境變數設定功能提供。現在的 prod.py 只是先建立清楚的設定位置，不能直接視為完整的上線設定。