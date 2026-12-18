"""媒合相關的背景工作與定時排程。"""

import logging
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from apps.core.tasks import send_email_task

logger = logging.getLogger(__name__)


@shared_task
def notify_tutors_new_case(case_id):
    """新案件刊登：寄信給教這個科目、開放接案的老師（刊登者自己除外）。"""
    from apps.tutors.models import TutorProfile

    from .models import StudentCase

    case = StudentCase.objects.select_related("subject", "student").filter(id=case_id).first()
    if case is None or not case.is_open:
        return 0
    tutors = (
        TutorProfile.objects.filter(is_accepting=True, subjects=case.subject)
        .exclude(user=case.student)
        .select_related("user")
    )
    url = f"{settings.SITE_URL}{reverse('matching:case-detail', args=[case.id])}"
    count = 0
    for tutor in tutors:
        body = "\n".join([
            f"{tutor.display_name} 你好：",
            "",
            f"有學生刊登了新的 {case.subject} 案件（{case.get_learning_stage_display()}），可能適合你：",
            url,
            "",
            "放心家教｜放心學 放心教",
        ])
        send_email_task.delay(tutor.user.email, f"【放心家教】新的 {case.subject} 案件", body)
        count += 1
    logger.info("案件 #%s：通知了 %s 位老師", case.id, count)
    return count


@shared_task
def remind_pending_requests():
    """Celery Beat 每天早上 9 點執行：提醒老師回覆等了超過 48 小時的邀請。

    只挑「48～72 小時前」送出的邀請，每天跑一次，每筆邀請剛好只會被提醒一次，
    不需要另外記錄「提醒過了沒」。
    """
    from .models import MatchRequest

    now = timezone.now()
    pending = MatchRequest.objects.filter(
        status=MatchRequest.Status.PENDING,
        created_at__lte=now - timedelta(hours=48),
        created_at__gt=now - timedelta(hours=72),
    ).select_related("tutor__user", "student", "subject")
    url = f"{settings.SITE_URL}{reverse('matching:list')}?tab=received"
    count = 0
    for match in pending:
        body = "\n".join([
            f"{match.tutor.display_name} 你好：",
            "",
            f"{match.student_name} 在兩天前送出 {match.subject} 的家教邀請，還在等你回覆。",
            "不管接不接，都請回覆讓學生知道，這樣對方才能安心找其他老師：",
            url,
            "",
            "放心家教｜放心學 放心教",
        ])
        send_email_task.delay(match.tutor.user.email, "【放心家教】有一筆邀請還在等你回覆", body)
        count += 1
    logger.info("邀請回覆提醒：寄出 %s 封", count)
    return count


@shared_task
def remind_reviews():
    """Celery Beat 每天晚上 8 點執行：雙方確認上課滿 3 天、學生還沒評價的，寄信提醒學生。

    和邀請提醒一樣，只挑「3～4 天前」完成確認的，每筆只會被提醒一次。
    「完成確認」的時間 = 兩邊確認時間裡比較晚的那個（Greatest）。
    """
    from django.db.models.functions import Greatest

    from .models import MatchRequest

    now = timezone.now()
    matches = (
        MatchRequest.objects.filter(
            status=MatchRequest.Status.ACCEPTED,
            student_lesson_confirmed_at__isnull=False,
            tutor_lesson_confirmed_at__isnull=False,
            review__isnull=True,
        )
        .annotate(confirmed_at=Greatest("student_lesson_confirmed_at", "tutor_lesson_confirmed_at"))
        .filter(confirmed_at__lte=now - timedelta(days=3), confirmed_at__gt=now - timedelta(days=4))
        .select_related("tutor__user", "student")
    )
    count = 0
    for match in matches:
        url = f"{settings.SITE_URL}{reverse('matching:review', args=[match.id])}"
        body = "\n".join([
            f"{match.student_name} 你好：",
            "",
            f"你和 {match.tutor.display_name} 已經上過課幾天了，感覺怎麼樣？",
            "你的評價能幫其他家長更放心地選老師，也讓認真的老師被看見：",
            url,
            "",
            "放心家教｜放心學 放心教",
        ])
        send_email_task.delay(match.student.email, "【放心家教】幫老師留個評價吧", body)
        count += 1
    logger.info("評價提醒：寄出 %s 封", count)
    return count
