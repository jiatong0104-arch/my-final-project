from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.core.testing import make_user

User = get_user_model()

SIGNUP = {
    "email": "fresh@example.com",
    "phone": "0912-345-678",
    "password1": "Strong-pass-123",
    "password2": "Strong-pass-123",
    "display_name": "新同學",
}


class SignupTests(TestCase):
    def signup(self, **changes):
        return self.client.post(reverse("account_signup"), {**SIGNUP, **changes})

    def test_signup_saves_all_basic_data_on_user(self):
        self.signup()
        user = User.objects.get(email="fresh@example.com")
        self.assertEqual(user.display_name, "新同學")
        self.assertEqual(user.phone, "+886912345678")
        self.assertEqual(user.contact_info, "")

    def test_simple_password_allowed_but_not_too_short(self):
        # 只要 6 個字元以上就可以，全數字、常見密碼都接受
        self.signup(password1="123456", password2="123456")
        self.assertTrue(User.objects.filter(email="fresh@example.com").exists())
        response = self.signup(email="short@example.com", phone="0912000999", password1="12345", password2="12345")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(email="short@example.com").exists())

    def test_signup_without_phone_fails(self):
        response = self.signup(phone="")
        self.assertEqual(response.status_code, 200)
        self.assertIn("phone", response.context["form"].errors)
        self.assertFalse(User.objects.exists())

    def test_signup_without_display_name_fails(self):
        response = self.signup(display_name="")
        self.assertEqual(response.status_code, 200)
        self.assertIn("display_name", response.context["form"].errors)
        self.assertFalse(User.objects.exists())

    def test_signup_with_taken_phone_fails(self):
        make_user("amy", phone="+886912345678")
        # 同一支手機，換一種寫法也算重複
        response = self.signup(phone="0912 345 678")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"].errors["phone"], ["這個手機號碼已被使用"])
        self.assertEqual(User.objects.count(), 1)

    def test_signup_with_taken_email_fails(self):
        from allauth.account.models import EmailAddress

        user = make_user("amy")
        EmailAddress.objects.create(user=user, email=user.email, primary=True, verified=True)
        # 大小寫不同也算同一個信箱
        response = self.signup(email="AMY@test.tw")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"].errors["email"], ["這個信箱已被使用"])
        self.assertEqual(User.objects.count(), 1)

    def test_signup_sends_verification_email_and_blocks_login(self):
        from django.core import mail

        response = self.signup()
        self.assertRedirects(response, reverse("account_email_verification_sent"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "【放心家教】請驗證你的電子信箱")
        self.assertEqual(mail.outbox[0].to, ["fresh@example.com"])
        self.assertNotIn("_auth_user_id", self.client.session)

        # 還沒驗證：用手機登入也進不去
        self.client.post(reverse("account_login"), {"login": "0912345678", "password": SIGNUP["password1"]})
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_new_user_can_log_in_with_phone_after_verifying(self):
        import re

        from django.core import mail

        self.signup()
        link = re.search(r"https?://\S+/accounts/confirm-email/\S+", mail.outbox[0].body).group(0)
        path = link.split("testserver", 1)[1]
        self.client.post(path)
        self.client.logout()
        self.client.post(reverse("account_login"), {"login": "0912345678", "password": SIGNUP["password1"]})
        user = User.objects.get(email="fresh@example.com")
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.id)


class UserModelTests(TestCase):
    def test_create_user_normalizes_phone_and_str(self):
        user = User.objects.create_user(
            email="Amy@Example.com", password="pass12345", display_name="Amy", phone="0912-000-111",
        )
        self.assertEqual(user.phone, "+886912000111")
        self.assertEqual(user.phone_display, "0912-000-111")
        self.assertEqual(str(user), f"#{user.id} Amy")
        self.assertTrue(user.check_password("pass12345"))

    def test_create_superuser(self):
        admin = User.objects.create_superuser(
            email="admin@example.com", password="pass12345", display_name="管理員", phone="0912000222",
        )
        self.assertTrue(admin.is_staff)
        self.assertTrue(admin.is_superuser)

    def test_admin_user_pages_work(self):
        admin = User.objects.create_superuser(
            email="admin@example.com", password="pass12345", display_name="管理員", phone="0912000222",
        )
        self.client.force_login(admin)
        changelist = reverse("admin:accounts_user_changelist")
        self.assertContains(self.client.get(changelist, {"q": "0912000222"}), "管理員")
        self.assertEqual(self.client.get(reverse("admin:accounts_user_change", args=[admin.id])).status_code, 200)

        # 後台新增使用者：用 email、顯示名稱、手機
        response = self.client.post(reverse("admin:accounts_user_add"), {
            "email": "new@example.com", "display_name": "新帳號", "phone": "0912-000-333",
            "password1": "Strong-pass-123", "password2": "Strong-pass-123", "usable_password": "true",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(User.objects.get(email="new@example.com").phone, "+886912000333")
