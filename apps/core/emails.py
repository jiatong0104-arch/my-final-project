"""寄信共用的內容：信件最下面的簽名與聯絡信箱。"""

from django.conf import settings


def signature():
    """每封通知信最下面的幾行。"""
    return [
        "──────────",
        f"需要幫助？聯絡我們：{settings.SUPPORT_EMAIL}（也可以直接回覆這封信）",
        "燭光家教網｜點亮一個人，再一起照亮世界",
    ]


def support_email(request):
    """讓所有模板都能用 {{ support_email }}。"""
    return {"support_email": settings.SUPPORT_EMAIL}
