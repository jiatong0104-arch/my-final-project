"""Celery 設定：讓耗時的工作（寄信、大量查詢）在背景由 worker 處理，不卡住使用者的網頁請求。

啟動方式（Windows 要加 --pool=solo，因為 Celery 預設的多行程模式不支援 Windows）：
    uv run celery -A config worker --loglevel=info --pool=solo
    uv run celery -A config beat --loglevel=info
"""

import os

from celery import Celery
from dotenv import load_dotenv

load_dotenv()
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

app = Celery("config")
# 讀取 settings 裡所有 CELERY_ 開頭的設定
app.config_from_object("django.conf:settings", namespace="CELERY")
# 自動找出每個 App 底下的 tasks.py
app.autodiscover_tasks()
