from django.conf import settings


def google_login(request):
    """登入、註冊頁用來決定要不要顯示「使用 Google 登入」按鈕（.env 沒填金鑰就不顯示）。"""
    return {"google_login_enabled": settings.GOOGLE_LOGIN_ENABLED}
