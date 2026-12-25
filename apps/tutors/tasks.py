"""老師相關的定時排程。"""

import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task
def delete_expired_trial_videos():
    """Celery Beat 每小時執行：刪除退回或下架超過 7 天、老師沒有申訴的試教影片。"""
    from . import moderation

    count = moderation.delete_expired_trial_videos()
    logger.info("過期試教影片：刪除 %s 部", count)
    return count
