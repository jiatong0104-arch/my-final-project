"""共用的背景工作。"""

import logging

from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMessage

logger = logging.getLogger(__name__)

DEMO_EMAIL_DOMAIN = "@demo.tw"


@shared_task
def log_beat_heartbeat():
    """Celery Beat 每小時呼叫一次，只寫 log：用來確認排程和 worker 都正常運作。"""
    logger.info("Celery Beat heartbeat：排程與 worker 正常運作中")
    return "ok"


@shared_task(bind=True, autoretry_for=(Exception,), retry_backoff=True, max_retries=3)
def send_email_task(self, to, subject, body):
    """在背景寄一封純文字信。寄信要連外部伺服器、可能要好幾秒，所以不在網頁請求裡做。

    寄失敗會自動重試（等 1、2、4 秒……最多 3 次），暫時的網路問題不會讓信寄丟。
    """
    # 示範帳號（seed_demo 建立的 xxx@demo.tw）信箱不存在，真的寄出會被退信，
    # 退信太多寄信網域會被 Resend 停用，所以只寫 log 不寄
    if to.lower().endswith(DEMO_EMAIL_DOMAIN):
        logger.info("示範帳號不寄信（%s）：%s", to, subject)
        return
    # 寄件人是 noreply，所以設定 Reply-To，使用者直接按回覆才會寄到聯絡信箱
    EmailMessage(subject, body, to=[to], reply_to=[settings.SUPPORT_EMAIL]).send()
    logger.info("已寄出通知信給 %s：%s", to, subject)
