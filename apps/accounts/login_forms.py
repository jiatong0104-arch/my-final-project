# 獨立成一個檔案：ACCOUNT_SIGNUP_FORM_CLASS 所在的模組不能匯入 allauth 的表單，否則會循環匯入。
from allauth.account.forms import LoginForm, SignupForm
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

from .phone import normalize_phone

LOGIN_NOT_FOUND = "信箱或手機號碼未註冊"
WRONG_PASSWORD = "密碼錯誤"


class EmailOrPhoneLoginForm(LoginForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["login"].label = "信箱或手機號碼"
        self.fields["login"].widget.attrs["placeholder"] = "you@example.com 或 0912345678"
        self.fields["password"].label = "密碼"
        self.fields["password"].help_text = ""  # 本專案沒有寄信功能，先不顯示「忘記密碼」連結

    def clean(self):
        # allauth 登入失敗只會給一句「使用者名稱和／或密碼不正確」，
        # 這裡改成分開告訴使用者：是帳號沒註冊，還是密碼打錯。
        try:
            return super().clean()
        except ValidationError as error:
            codes = {getattr(e, "code", "") or "" for e in error.error_list}
            if not any(code.endswith("password_mismatch") for code in codes):
                raise  # 其他錯誤（例如嘗試太多次）照原本的訊息
            login = self.data.get(self.add_prefix("login"), "")
            if self._account_exists(login):
                self.add_error("password", WRONG_PASSWORD)
            else:
                self.add_error("login", LOGIN_NOT_FOUND)
            return self.cleaned_data

    @staticmethod
    def _account_exists(login):
        login = (login or "").strip()
        User = get_user_model()
        if "@" in login:
            return (
                User.objects.filter(email__iexact=login).exists()
                or EmailAddress.objects.filter(email__iexact=login).exists()
            )
        try:
            phone = normalize_phone(login)
        except ValidationError:
            return False
        return User.objects.filter(phone=phone).exists()


class ZhSignupForm(SignupForm):
    """allauth 註冊表單，把欄位名稱改成中文。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        labels = {
            "email": ("電子信箱", "you@example.com", "登入時使用。"),
            "phone": ("手機號碼", "0912345678", "必填，也可以用手機號碼登入。"),
            "password1": ("密碼", "至少 8 個字元", None),
            "password2": ("確認密碼", "再輸入一次密碼", None),
        }
        for name, (label, placeholder, help_text) in labels.items():
            if name in self.fields:
                self.fields[name].label = label
                self.fields[name].widget.attrs["placeholder"] = placeholder
                if help_text:
                    self.fields[name].help_text = help_text
