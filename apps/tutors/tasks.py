"""老師相關的定時排程。"""

import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task
def delete_expired_trial_videos():
    """Celery Beat 每小時執行：刪除退回或下架超過 7 天、老師沒有申訴的上課十分鐘影片。"""
    from . import moderation

    count = moderation.delete_expired_trial_videos()
    logger.info("過期上課十分鐘影片：刪除 %s 部", count)
    return count


@shared_task(time_limit=3 * 60 * 60, soft_time_limit=3 * 60 * 60 - 60)
def process_trial_video(tutor_id, raw_name):
    """把剛上傳的上課十分鐘影片壓成 720p，完成後進入審核（由 docker-compose 的 video 服務執行）。"""
    from . import trial_video

    result = trial_video.process(tutor_id, raw_name)
    logger.info("上課十分鐘影片處理：老師 #%s，%s", tutor_id, result)
    return result


@shared_task
def clean_trial_video_uploads():
    """Celery Beat 每小時執行：清掉中斷或沒送出的上課十分鐘影片原始檔。"""
    from . import trial_video

    count = trial_video.clean_uploads()
    logger.info("上課十分鐘影片原始檔：清理 %s 個", count)
    return count
