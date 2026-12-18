"""共用的背景工作。"""

import logging

from celery import shared_task
from django.core.mail import send_mail

logger = logging.getLogger(__name__)


@shared_task
def log_beat_heartbeat():
    """Celery Beat 每 10 分鐘呼叫一次，只寫 log：用來確認排程和 worker 都正常運作。"""
    logger.info("Celery Beat heartbeat：排程與 worker 正常運作中")
    return "ok"


@shared_task(bind=True, autoretry_for=(Exception,), retry_backoff=True, max_retries=3)
def send_email_task(self, to, subject, body):
    """在背景寄一封純文字信。寄信要連外部伺服器、可能要好幾秒，所以不在網頁請求裡做。

    寄失敗會自動重試（等 1、2、4 秒……最多 3 次），暫時的網路問題不會讓信寄丟。
    """
    send_mail(subject, body, None, [to])  # None = 使用 DEFAULT_FROM_EMAIL
    logger.info("已寄出通知信給 %s：%s", to, subject)
