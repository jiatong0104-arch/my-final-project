import logging

from allauth.account.adapter import DefaultAccountAdapter
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

from .phone import TaiwanPhoneField, normalize_phone

logger = logging.getLogger(__name__)


class AccountAdapter(DefaultAccountAdapter):
    """讓 allauth 知道手機號碼存在 User.phone，並接受台灣手機格式。"""

    error_messages = {
        **DefaultAccountAdapter.error_messages,
        "email_taken": "這個信箱已被使用",
        "phone_taken": "這個手機號碼已被使用",
    }

    def render_mail(self, *args, **kwargs):
        # 驗證信也一樣：使用者直接按回覆，會寄到聯絡信箱而不是 noreply
        message = super().render_mail(*args, **kwargs)
        message.reply_to = [settings.SUPPORT_EMAIL]
        return message

    def save_user(self, request, user, form, commit=True):
        # allauth 會先存 User、之後才呼叫 set_phone 和表單的 signup()，
        # 但 display_name、phone 是必填欄位，所以要在第一次存檔前就放進去。
        data = form.cleaned_data
        user.display_name = data.get("display_name", "")
        user.phone = data.get("phone", "")
        return super().save_user(request, user, form, commit=commit)

    def phone_form_field(self, **kwargs):
        return TaiwanPhoneField(**kwargs)

    def get_phone(self, user):
        if user.phone:
            return user.phone, True
        return None

    def set_phone(self, user, phone, verified):
        if user.phone != phone:
            user.phone = phone
            user.save(update_fields=["phone"])

    def set_phone_verified(self, user, phone):
        # 本專案不寄送簡訊驗證碼（ACCOUNT_PHONE_VERIFICATION_ENABLED = False）
        pass

    def get_user_by_phone(self, phone):
        try:
            phone = normalize_phone(phone)
        except ValidationError:
            return None
        return get_user_model().objects.filter(phone=phone).first()

    def send_verification_code_sms(self, user, phone, code, **kwargs):
        # 沒有串接簡訊服務；開發時把驗證碼印在終端機
        logger.warning("簡訊驗證碼（開發用）：%s → %s", phone, code)


class SocialAccountAdapter(DefaultSocialAccountAdapter):
    """Google 登入：第一次登入的補資料頁，先帶入 Google 帳號的名字當顯示名稱。

    手機和顯示名稱一樣是必填，存檔由 AccountAdapter.save_user 處理（和一般註冊共用）。
    """

    def get_signup_form_initial_data(self, sociallogin):
        initial = super().get_signup_form_initial_data(sociallogin)
        name = (sociallogin.account.extra_data or {}).get("name", "")
        if name:
            initial.setdefault("display_name", name[:50])
        return initial
