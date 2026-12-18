# Django 啟動時一併載入 Celery，這樣 View 裡呼叫 task.delay() 才找得到設定
from .celery import app as celery_app

__all__ = ("celery_app",)
