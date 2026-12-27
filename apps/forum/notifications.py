"""討論區的通知信（寄信方式和媒合共用）。"""

from django.urls import reverse

from apps.matching.notifications import full_url, notify_admins, queue_email


def question_url(question):
    return full_url(reverse("forum:detail", args=[question.id]))


def new_question(question):
    notify_admins(
        "討論區有新題目",
        [f"{question.author.display_name}{'（匿名發問）' if question.is_anonymous else ''} 發了一道題目：{question.title}", question_url(question)],
        reverse("admin:forum_question_change", args=[question.id]),
    )


def new_answer(answer):
    """有人解題 → 通知發問者（自己回自己不寄）。"""
    question = answer.question
    if answer.author_id == question.author_id:
        return
    queue_email(
        question.author,
        "你的題目有新的解答",
        [f"{answer.author.display_name} 回覆了你的題目「{question.title}」：", question_url(question)],
    )


def new_report(report, question):
    target = "題目" if report.question_id else "留言"
    model = "question" if report.question_id else "answer"
    entry = report.question or report.answer
    notify_admins(
        f"討論區有{target}被檢舉",
        [
            f"{report.reporter.display_name} 檢舉了「{question.title}」的{target}。",
            f"內容：{entry.body[:200] or '（只有圖片）'}",
            question_url(question),
        ],
        reverse(f"admin:forum_{model}_change", args=[entry.id]),
    )
