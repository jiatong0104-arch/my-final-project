"""媒合相關的通知信。

View 只負責「決定要通知誰」，真正寄信交給 Celery 在背景做：
- transaction.on_commit：等資料真的存進資料庫才排入工作，避免 worker 讀不到剛建立的資料
- .delay()：把工作丟進 Redis 佇列後立刻返回，使用者不用等信寄完
"""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.urls import reverse

from apps.core.emails import signature
from apps.core.tasks import send_email_task

from . import tasks


def full_url(path):
    return f"{settings.SITE_URL}{path}"


def queue_email(user, subject, lines):
    body = "\n".join([f"{user.display_name} 你好：", "", *lines, "", *signature()])
    transaction.on_commit(lambda: send_email_task.delay(user.email, f"【燭光家教網】{subject}", body))


def notify_admins(subject, lines, path):
    """後台有新的變動 → 寄信給所有最高權限管理員（後台「使用者」裡勾了超級使用者的帳號）。"""
    for admin_user in get_user_model().objects.filter(is_superuser=True, is_active=True):
        queue_email(admin_user, f"後台通知：{subject}", [*lines, "", "到後台查看：", full_url(path)])


def new_request(match):
    """學生送出邀請 → 通知老師。"""
    queue_email(
        match.tutor.user,
        f"{match.student_name} 想請你當家教",
        [
            f"{match.student_name} 送出了一筆 {match.subject} 的家教邀請。",
            "請到「我的媒合」查看並回覆：",
            full_url(reverse("matching:list") + "?tab=received"),
        ],
    )


def request_supplemented(match, message):
    """學生在老師回覆前補充留言 → 通知老師。"""
    queue_email(
        match.tutor.user,
        f"{match.student_name} 補充了邀請留言",
        [
            f"{match.student_name} 在 {match.subject} 的家教邀請補充了一則留言：",
            "",
            message.body,
            "",
            "請到「我的媒合」查看並回覆：",
            full_url(reverse("matching:list") + "?tab=received"),
        ],
    )


def request_answered(match):
    """老師接受或婉拒 → 通知學生。"""
    accepted = match.status == match.Status.ACCEPTED
    queue_email(
        match.student,
        f"{match.tutor.display_name} {'接受' if accepted else '婉拒'}了你的邀請",
        [
            f"{match.tutor.display_name} {'接受了你的邀請，現在可以看到對方的聯絡方式、開始聊天。' if accepted else '這次無法接受你的邀請。'}",
            *([f"原因：{match.decline_display}"] if not accepted and match.decline_display else []),
            *( [f"老師的回覆：{match.tutor_reply}"] if match.tutor_reply else [] ),
            full_url(reverse("matching:list")),
        ],
    )


def new_application(application):
    """老師應徵案件 → 通知刊登案件的學生。"""
    case = application.case
    queue_email(
        case.student,
        f"{application.tutor.display_name} 應徵了你的案件",
        [
            f"你刊登的 {case.subjects_label} 案件有新的老師應徵。",
            "到案件頁看看老師的介紹，挑選適合的老師：",
            full_url(reverse("matching:case-detail", args=[case.id])),
        ],
    )


def application_supplemented(application, supplement):
    """老師應徵後補充留言 → 通知刊登案件的學生。"""
    case = application.case
    queue_email(
        case.student,
        f"{application.tutor.display_name} 補充了應徵留言",
        [
            f"{application.tutor.display_name} 在你的 {case.subjects_label} 案件補充了一則留言：",
            "",
            supplement.body,
            "",
            "到案件頁查看：",
            full_url(reverse("matching:case-detail", args=[case.id])),
        ],
    )


def application_selected(application):
    """學生選上應徵的老師 → 通知老師。"""
    case = application.case
    queue_email(
        application.tutor.user,
        "恭喜！你應徵的案件選上你了",
        [
            f"{case.student.display_name} 在 {case.subjects_label} 案件中選擇了你。",
            "現在可以在「我的媒合」看到對方的聯絡方式、開始聊天：",
            full_url(reverse("matching:list") + "?tab=received"),
        ],
    )


def new_case(case):
    """學生刊登新案件 → 通知所有教這個科目、開放接案的老師。
    要找的老師可能很多，連「找人」這一步都交給 worker 做。"""
    transaction.on_commit(lambda: tasks.notify_tutors_new_case.delay(case.id))


def _other_party(match, user):
    return match.student if user.id == match.tutor.user_id else match.tutor.user


def trial_proposed(trial):
    """發出試教邀請 → 通知對方。"""
    match = trial.match_request
    queue_email(
        _other_party(match, trial.proposed_by),
        f"{trial.proposed_by.display_name} 想跟你約試教",
        [
            f"{trial.proposed_by.display_name} 發出了試教邀請：",
            trial.summary,
            "",
            "請到聊天室同意或婉拒：",
            full_url(reverse("matching:chat", args=[match.id])),
        ],
    )


def trial_answered(trial, responder):
    """對方同意或婉拒 → 通知發起人。"""
    match = trial.match_request
    accepted = trial.status == trial.Status.ACCEPTED
    queue_email(
        trial.proposed_by,
        f"{responder.display_name} {'同意了' if accepted else '婉拒了'}你的試教邀請",
        [
            f"{responder.display_name} {'同意了' if accepted else '婉拒了'}試教邀請：",
            trial.summary,
            *([] if accepted else trial.decline_lines),
            "",
            "確認後的試教資訊會置頂在聊天室最上方。" if accepted else "想調整的話，可以在聊天室討論後再發一次邀請。",
            full_url(reverse("matching:chat", args=[match.id])),
        ],
    )
