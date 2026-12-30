from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.core.testing import TempMediaMixin, email_for, login_as, make_image, make_user, user_key
from apps.tutors.models import District, Subject, TutorProfile

from .models import CaseApplication, MatchRequest, Message, Review, StudentCase

User = get_user_model()


def make_tutor(key, subject, **extra):
    user = make_user(key, display_name=f"{key} 老師", contact_info=f"LINE：{key}")
    data = {
        "headline": "好老師",
        "bio": "介紹",
        "school": "國立臺灣大學",
        "department": "數學系",
        "hourly_rate_min": 800,
        "hourly_rate_max": 800,
        "city": "taipei",
    }
    data.update(extra)
    tutor = TutorProfile.objects.create(user=user, **data)
    tutor.subjects.add(subject)
    return tutor


class MatchingFlowTests(TestCase):
    def setUp(self):
        self.math = Subject.objects.create(name="數學", level=Subject.Level.JUNIOR)
        self.english = Subject.objects.create(name="英文", level=Subject.Level.JUNIOR)
        self.tutor = make_tutor("teacher", self.math)
        self.student = make_user("student")
        self.request_data = {
            "subject": self.math.id,
            "preferred_schedule": "週六下午",
            "message": "想加強函數",
            "contact_info": "LINE：student",
        }

    def send_request(self):
        login_as(self.client, "student")
        return self.client.post(reverse("matching:create", args=[self.tutor.id]), self.request_data)

    def test_anonymous_user_is_sent_to_login(self):
        response = self.client.get(reverse("matching:create", args=[self.tutor.id]))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("account_login"), response["Location"])

    def test_student_can_send_request(self):
        response = self.send_request()
        self.assertRedirects(response, reverse("matching:list"))
        match = MatchRequest.objects.get()
        self.assertEqual(match.student, self.student)
        self.assertEqual(match.status, MatchRequest.Status.PENDING)

    def test_cannot_request_subject_tutor_does_not_teach(self):
        login_as(self.client, "student")
        data = {**self.request_data, "subject": self.english.id}
        response = self.client.post(reverse("matching:create", args=[self.tutor.id]), data)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(MatchRequest.objects.exists())

    def test_cannot_send_duplicate_pending_request(self):
        self.send_request()
        self.send_request()
        self.assertEqual(MatchRequest.objects.count(), 1)

    def test_tutor_cannot_invite_self(self):
        login_as(self.client, "teacher")
        self.client.post(reverse("matching:create", args=[self.tutor.id]), self.request_data)
        self.assertFalse(MatchRequest.objects.exists())

    def test_contact_hidden_until_accepted(self):
        self.send_request()
        response = self.client.get(reverse("matching:list"))
        self.assertNotContains(response, "LINE：teacher")

        login_as(self.client, "teacher")
        response = self.client.get(reverse("matching:list") + "?tab=received")
        self.assertNotContains(response, "LINE：student")

    def test_tutor_accepts_and_both_see_contact(self):
        self.send_request()
        match = MatchRequest.objects.get()

        login_as(self.client, "teacher")
        self.client.post(reverse("matching:accept", args=[match.id]), {"tutor_reply": "好的"})
        match.refresh_from_db()
        self.assertEqual(match.status, MatchRequest.Status.ACCEPTED)
        self.assertEqual(match.tutor_reply, "好的")
        response = self.client.get(reverse("matching:list") + "?tab=received")
        self.assertContains(response, "LINE：student")

        login_as(self.client, "student")
        response = self.client.get(reverse("matching:list"))
        self.assertContains(response, "LINE：teacher")

    def test_other_user_cannot_accept(self):
        self.send_request()
        match = MatchRequest.objects.get()
        make_user("stranger")
        login_as(self.client, "stranger")
        response = self.client.post(reverse("matching:accept", args=[match.id]))
        self.assertEqual(response.status_code, 404)
        match.refresh_from_db()
        self.assertEqual(match.status, MatchRequest.Status.PENDING)

    def test_student_can_cancel_pending_request(self):
        self.send_request()
        match = MatchRequest.objects.get()
        self.client.post(reverse("matching:cancel", args=[match.id]))
        match.refresh_from_db()
        self.assertEqual(match.status, MatchRequest.Status.CANCELLED)


class ContactInfoTests(TestCase):
    """聯絡方式只存在 User.contact_info 一份，媒合「已接受」後對方才看得到。"""

    def setUp(self):
        self.math = Subject.objects.create(name="數學", level=Subject.Level.JUNIOR)
        self.tutor = make_tutor("teacher", self.math)
        self.student = make_user("student", contact_info="LINE：student_old")
        self.request_url = reverse("matching:create", args=[self.tutor.id])
        self.request_data = {"subject": self.math.id, "preferred_schedule": "週六", "message": "hi"}

    def test_request_form_prefills_and_saves_contact_to_user(self):
        login_as(self.client, "student")
        response = self.client.get(self.request_url)
        self.assertEqual(response.context["form"]["contact_info"].value(), "LINE：student_old")

        self.client.post(self.request_url, {**self.request_data, "contact_info": "LINE：student_new"})
        self.student.refresh_from_db()
        self.assertEqual(self.student.contact_info, "LINE：student_new")

    def test_request_form_requires_contact(self):
        login_as(self.client, "student")
        response = self.client.post(self.request_url, {**self.request_data, "contact_info": ""})
        self.assertEqual(response.status_code, 400)
        self.assertIn("contact_info", response.context["form"].errors)
        self.assertFalse(MatchRequest.objects.exists())

    def test_tutor_form_prefills_and_saves_contact_to_user(self):
        login_as(self.client, "teacher")
        response = self.client.get(reverse("tutors:profile-edit"))
        form = response.context["form"]
        self.assertEqual(form["contact_info"].value(), "LINE：teacher")

        data = {
            "headline": "好老師", "bio": "介紹", "school": "國立臺灣大學", "department_choice": "數學系",
            "education_level": "bachelor", "education_status": "graduated", "subjects": [self.math.id],
            "years_of_experience": 0, "hourly_rate_min": 800, "hourly_rate_max": 800,
            "city": "taipei", "teaching_mode": "both", "is_accepting": "on", "contact_info": "LINE：teacher_new",
            "districts": [District.objects.get(city="taipei", name="大安區").pk],
        }
        self.client.post(reverse("tutors:profile-edit"), data)
        self.tutor.user.refresh_from_db()
        self.assertEqual(self.tutor.user.contact_info, "LINE：teacher_new")

    def test_tutor_detail_shows_contact_only_after_accepted(self):
        match = MatchRequest.objects.create(
            student=self.student, tutor=self.tutor, subject=self.math, message="hi", preferred_schedule="週六",
        )
        detail_url = reverse("tutors:detail", args=[self.tutor.id])
        login_as(self.client, "student")
        self.assertNotContains(self.client.get(detail_url), "LINE：teacher")

        match.status = MatchRequest.Status.ACCEPTED
        match.save()
        self.assertContains(self.client.get(detail_url), "LINE：teacher")

    def test_contact_change_shows_in_existing_match(self):
        MatchRequest.objects.create(
            student=self.student, tutor=self.tutor, subject=self.math, message="hi", preferred_schedule="週六",
            status=MatchRequest.Status.ACCEPTED,
        )
        # 學生之後更新聯絡方式：老師看到的是最新的那一份
        self.student.contact_info = "LINE：student_new"
        self.student.save()
        login_as(self.client, "teacher")
        response = self.client.get(reverse("matching:list") + "?tab=received")
        self.assertContains(response, "LINE：student_new")
        self.assertNotContains(response, "LINE：student_old")


class TutorProfileTests(TestCase):
    def setUp(self):
        self.math = Subject.objects.create(name="數學", level=Subject.Level.SENIOR)
        self.user = make_user("newbie")
        self.form_data = {
            "headline": "物理系學長",
            "subjects": [self.math.id],
            "bio": "我會用例子教你",
            "school": "清大",
            "department_choice": "物理學系",
            "education_level": "master",
            "education_status": "graduated",
            "years_of_experience": 2,
            "hourly_rate_min": 700,
            "hourly_rate_max": 900,
            "city": "taipei",
            "teaching_mode": "online",
            "contact_info": "LINE：newbie",
            "is_accepting": "on",
        }

    def test_create_profile_sets_owner_to_current_user(self):
        login_as(self.client, "newbie")
        response = self.client.post(reverse("tutors:profile-create"), self.form_data)
        tutor = TutorProfile.objects.get()
        self.assertEqual(tutor.user, self.user)
        self.assertRedirects(response, reverse("tutors:detail", args=[tutor.id]))
        self.assertEqual(list(tutor.subjects.all()), [self.math])

    def test_profile_requires_subject_and_valid_rate(self):
        login_as(self.client, "newbie")
        data = {**self.form_data, "subjects": [], "hourly_rate_min": 10}
        response = self.client.post(reverse("tutors:profile-create"), data)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(TutorProfile.objects.exists())

    def test_edit_only_changes_own_profile(self):
        other = make_tutor("other", self.math)
        login_as(self.client, "newbie")
        self.client.post(reverse("tutors:profile-create"), self.form_data)
        self.client.post(reverse("tutors:profile-edit"), {**self.form_data, "hourly_rate_max": 999})
        other.refresh_from_db()
        self.assertEqual(other.hourly_rate_max, 800)
        self.assertEqual(TutorProfile.objects.get(user=self.user).hourly_rate_max, 999)

    def test_list_filters(self):
        make_tutor("cheap", self.math, hourly_rate_min=500, hourly_rate_max=900, teaching_mode="online")
        make_tutor("pricey", self.math, hourly_rate_min=1500, hourly_rate_max=2000, teaching_mode="in_person", city="tainan")
        make_tutor("paused", self.math, is_accepting=False)
        url = reverse("tutors:list")

        names = lambda r: {user_key(t.user) for t in r.context["page"].object_list}
        self.assertEqual(names(self.client.get(url)), {"cheap", "pricey"})
        self.assertEqual(names(self.client.get(url, {"max_rate": 800})), {"cheap"})
        self.assertEqual(names(self.client.get(url, {"mode": "online"})), {"cheap"})
        self.assertEqual(names(self.client.get(url, {"city": "tainan"})), {"pricey"})
        self.assertEqual(names(self.client.get(url, {"q": "cheap 老師"})), {"cheap"})

    def test_signup_creates_profile_and_redirects_to_tutor_form(self):
        response = self.client.post(
            reverse("account_signup"),
            {
                "email": "fresh@example.com",
                "phone": "0912-345-678",
                "password1": "Strong-pass-123",
                "password2": "Strong-pass-123",
                "display_name": "新老師",
                "next": reverse("tutors:profile-create"),
            },
        )
        # 註冊後先去收驗證信（ACCOUNT_EMAIL_VERIFICATION = "mandatory"）
        self.assertRedirects(response, reverse("account_email_verification_sent"))
        user = User.objects.get(email="fresh@example.com")
        self.assertEqual(user.display_name, "新老師")
        self.assertEqual(user.phone, "+886912345678")

    def test_school_other_and_custom_subjects(self):
        login_as(self.client, "newbie")
        data = {
            **self.form_data,
            "school": "加州大學柏克萊分校",
            "subjects": [],
            "other_subjects_1": "作文、閱讀理解",
        }
        response = self.client.post(reverse("tutors:profile-create"), data)
        tutor = TutorProfile.objects.get()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(tutor.school, "加州大學柏克萊分校")
        names = sorted(tutor.subjects.values_list("name", flat=True))
        self.assertEqual(names, ["作文", "閱讀理解"])
        self.assertTrue(all(tutor.subjects.values_list("is_custom", flat=True)))

    def test_school_required(self):
        login_as(self.client, "newbie")
        response = self.client.post(reverse("tutors:profile-create"), {**self.form_data, "school": "  "})
        self.assertEqual(response.status_code, 400)
        self.assertIn("school", response.context["form"].errors)

    def test_school_alias_saved_as_full_name(self):
        login_as(self.client, "newbie")
        self.client.post(reverse("tutors:profile-create"), {**self.form_data, "school": "國立台灣 大學"})
        self.assertEqual(TutorProfile.objects.get().school, "國立臺灣大學")

    def test_rate_range_must_be_ordered(self):
        login_as(self.client, "newbie")
        data = {**self.form_data, "hourly_rate_min": 1200, "hourly_rate_max": 800}
        response = self.client.post(reverse("tutors:profile-create"), data)
        self.assertEqual(response.status_code, 400)
        self.assertIn("hourly_rate_max", response.context["form"].errors)

    def test_bio_limited_to_5000_characters(self):
        login_as(self.client, "newbie")
        data = {**self.form_data, "bio": "字" * 5001}
        response = self.client.post(reverse("tutors:profile-create"), data)
        self.assertEqual(response.status_code, 400)
        self.assertIn("bio", response.context["form"].errors)

    def test_max_rate_filter_uses_lowest_rate(self):
        make_tutor("ranged", self.math, hourly_rate_min=600, hourly_rate_max=1200)
        response = self.client.get(reverse("tutors:list"), {"max_rate": 700})
        self.assertEqual([user_key(t.user) for t in response.context["page"].object_list], ["ranged"])


class DeleteProfileTests(TestCase):
    def setUp(self):
        self.math = Subject.objects.create(name="數學", level=Subject.Level.JUNIOR)
        self.tutor = make_tutor("teacher", self.math)
        self.other = make_tutor("other", self.math)
        student = make_user("student")
        MatchRequest.objects.create(
            student=student, tutor=self.tutor, subject=self.math,
            message="hi", preferred_schedule="週六",
        )
        self.url = reverse("tutors:profile-delete")

    def test_get_shows_confirmation_without_deleting(self):
        login_as(self.client, "teacher")
        response = self.client.get(self.url)
        self.assertContains(response, "等待回覆 1 筆")
        self.assertTrue(TutorProfile.objects.filter(id=self.tutor.id).exists())

    def test_post_deletes_only_own_profile(self):
        login_as(self.client, "teacher")
        response = self.client.post(self.url)
        self.assertRedirects(response, reverse("core:home"))
        self.assertFalse(TutorProfile.objects.filter(id=self.tutor.id).exists())
        self.assertTrue(TutorProfile.objects.filter(id=self.other.id).exists())
        self.assertTrue(User.objects.filter(email=email_for("teacher")).exists())
        self.assertFalse(MatchRequest.objects.exists())

    def test_anonymous_cannot_delete(self):
        self.client.post(self.url)
        self.assertEqual(TutorProfile.objects.count(), 2)


class ErrorPageTests(TestCase):
    @override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"])
    def test_custom_404_page(self):
        response = self.client.get("/no-such-page/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "找不到這個頁面", status_code=404)


class LoginTests(TestCase):
    def setUp(self):
        from allauth.account.models import EmailAddress

        self.user = User.objects.create_user(
            email="amy@example.com", password="pass12345", display_name="Amy", phone="0912-000-111",
        )
        EmailAddress.objects.create(user=self.user, email="amy@example.com", primary=True, verified=True)

    def login(self, login):
        return self.client.post(reverse("account_login"), {"login": login, "password": "pass12345"})

    def test_login_with_email(self):
        self.login("amy@example.com")
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.id)

    def test_login_with_taiwan_phone_format(self):
        self.login("0912-000-111")
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.id)

    def test_display_name_cannot_log_in(self):
        # 只能用信箱或手機登入，輸入顯示名稱不會登入
        self.login("Amy")
        self.assertNotIn("_auth_user_id", self.client.session)


class ChatTests(TestCase):
    def setUp(self):
        math = Subject.objects.create(name="數學", level=Subject.Level.JUNIOR)
        self.tutor = make_tutor("teacher", math)
        self.student = make_user("student")
        make_user("stranger")
        self.match = MatchRequest.objects.create(
            student=self.student, tutor=self.tutor, subject=math,
            message="hi", preferred_schedule="週六",
            status=MatchRequest.Status.ACCEPTED,
        )
        self.chat_url = reverse("matching:chat", args=[self.match.id])
        self.poll_url = reverse("matching:chat-messages", args=[self.match.id])

    def test_quick_replies_only_when_empty(self):
        login_as(self.client, "student")
        self.assertContains(self.client.get(self.chat_url), "請問可以安排一次試教嗎？")
        login_as(self.client, "teacher")
        self.assertContains(self.client.get(self.chat_url), "可以先安排一次試教")
        Message.objects.create(match_request=self.match, sender=self.student, body="hi")
        self.assertNotContains(self.client.get(self.chat_url), "data-quick-reply")

    def test_participants_can_chat(self):
        login_as(self.client, "student")
        response = self.client.post(self.chat_url, {"body": "老師好"}, HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.json()["message"]["mine"])

        login_as(self.client, "teacher")
        self.assertContains(self.client.get(reverse("matching:list") + "?tab=received"), "1 則新訊息")
        data = self.client.get(self.poll_url, {"after": 0}).json()
        self.assertEqual([m["body"] for m in data["messages"]], ["老師好"])
        self.assertFalse(data["messages"][0]["mine"])

        # GET 只讀取：打開聊天室、查詢新訊息都不會把訊息標成已讀
        self.client.get(self.chat_url)
        self.assertFalse(Message.objects.get().is_read)

        # 標記已讀要用 POST
        read_url = reverse("matching:chat-read", args=[self.match.id])
        self.assertEqual(self.client.get(read_url).status_code, 405)
        self.assertEqual(self.client.post(read_url).json(), {"marked": 1})
        self.assertTrue(Message.objects.get().is_read)

    def test_poll_only_returns_newer_messages(self):
        first = Message.objects.create(match_request=self.match, sender=self.student, body="一")
        Message.objects.create(match_request=self.match, sender=self.student, body="二")
        login_as(self.client, "teacher")
        data = self.client.get(self.poll_url, {"after": first.id}).json()
        self.assertEqual([m["body"] for m in data["messages"]], ["二"])

    def test_sender_cannot_mark_own_messages_read(self):
        Message.objects.create(match_request=self.match, sender=self.student, body="一")
        login_as(self.client, "student")
        self.client.post(reverse("matching:chat-read", args=[self.match.id]))
        self.assertFalse(Message.objects.get().is_read)

    def test_outsider_cannot_read_or_post(self):
        Message.objects.create(match_request=self.match, sender=self.student, body="秘密")
        login_as(self.client, "stranger")
        self.assertEqual(self.client.post(reverse("matching:chat-read", args=[self.match.id])).status_code, 404)
        self.assertEqual(self.client.get(self.chat_url).status_code, 404)
        self.assertEqual(self.client.get(self.poll_url).status_code, 404)
        self.assertEqual(self.client.post(self.chat_url, {"body": "嗨"}).status_code, 404)
        self.assertEqual(Message.objects.count(), 1)

    def test_no_chat_before_accepted(self):
        self.match.status = MatchRequest.Status.PENDING
        self.match.save()
        login_as(self.client, "student")
        self.assertEqual(self.client.get(self.chat_url).status_code, 404)

    def test_blank_message_rejected(self):
        login_as(self.client, "student")
        response = self.client.post(self.chat_url, {"body": "   "}, HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Message.objects.exists())


class ChatImageTests(TempMediaMixin, TestCase):
    def setUp(self):
        super().setUp()
        math = Subject.objects.create(name="數學", level=Subject.Level.JUNIOR)
        self.tutor = make_tutor("teacher", math)
        self.student = make_user("student")
        make_user("stranger")
        self.match = MatchRequest.objects.create(
            student=self.student, tutor=self.tutor, subject=math,
            message="hi", preferred_schedule="週六",
            status=MatchRequest.Status.ACCEPTED,
        )
        self.chat_url = reverse("matching:chat", args=[self.match.id])

    def send_image(self, body=""):
        login_as(self.client, "student")
        return self.client.post(self.chat_url, {"body": body, "image": make_image("我的作業.jpg")}, HTTP_ACCEPT="application/json")

    def test_send_image_only(self):
        response = self.send_image()
        self.assertEqual(response.status_code, 201)
        message = Message.objects.get()
        self.assertEqual(message.body, "")
        self.assertEqual(response.json()["message"]["image_url"], reverse("matching:chat-image", args=[self.match.id, message.id]))
        # 圖片存在私密資料夾，沒有公開網址
        self.assertTrue(message.image.path.startswith(self._private))
        with self.assertRaises(ValueError):
            message.image.url

    def test_only_the_two_participants_can_see_image(self):
        self.send_image("這題不會")
        image_url = reverse("matching:chat-image", args=[self.match.id, Message.objects.get().id])

        self.assertEqual(self.client.get(image_url).status_code, 200)  # 學生（傳送者）
        login_as(self.client, "teacher")
        response = self.client.get(image_url)
        self.assertEqual(response.status_code, 200)  # 老師
        self.assertEqual(response["Content-Type"], "image/jpeg")

        login_as(self.client, "stranger")
        self.assertEqual(self.client.get(image_url).status_code, 404)  # 其他人
        self.client.logout()
        self.assertEqual(self.client.get(image_url).status_code, 302)  # 沒登入 → 登入頁

    def test_image_url_must_match_chat(self):
        """用自己聊天室的網址，換別人訊息的編號，也拿不到圖片。"""
        self.send_image()
        other_match = MatchRequest.objects.create(
            student=User.objects.get(email=email_for("stranger")), tutor=self.tutor, subject=self.match.subject,
            message="hi", preferred_schedule="週日", status=MatchRequest.Status.ACCEPTED,
        )
        login_as(self.client, "stranger")
        url = reverse("matching:chat-image", args=[other_match.id, Message.objects.get().id])
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_non_image_rejected(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        login_as(self.client, "student")
        fake = SimpleUploadedFile("a.jpg", b"not an image", content_type="image/jpeg")
        response = self.client.post(self.chat_url, {"image": fake}, HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Message.objects.exists())


class StudentCaseTests(TestCase):
    """學生刊登案件 → 老師應徵 → 學生挑選（可多位）→ 成立媒合；學生手動關閉。"""

    def setUp(self):
        self.math = Subject.objects.create(name="數學", level=Subject.Level.JUNIOR)
        self.tutor = make_tutor("teacher", self.math)
        self.tutor2 = make_tutor("teacher2", self.math)
        self.student = make_user("student", contact_info="LINE：student")
        self.case_data = {
            "subjects": [self.math.id],
            "learning_stage": "junior",
            "description": "想加強函數",
            "preferred_schedule": "週六下午",
            "budget_min": 500,
            "budget_max": 800,
            "teaching_mode": "in_person",
            "city": "taipei",
            "contact_info": "LINE：student",
        }

    def make_case(self, **changes):
        data = {**self.case_data, **changes}
        data.pop("contact_info")
        data.pop("subjects")
        data["subject"] = self.math
        return StudentCase.objects.create(student=self.student, **data)

    def apply(self, case, key="teacher"):
        login_as(self.client, key)
        return self.client.post(reverse("matching:case-apply", args=[case.id]), {"message": "我可以教"})

    # ── 刊登 ──
    def test_student_can_post_case(self):
        login_as(self.client, "student")
        response = self.client.post(reverse("matching:case-create"), self.case_data)
        case = StudentCase.objects.get()
        self.assertRedirects(response, reverse("matching:case-detail", args=[case.id]))
        self.assertEqual(case.student, self.student)
        self.assertTrue(case.is_open)
        self.student.refresh_from_db()
        self.assertEqual(self.student.contact_info, "LINE：student")

    def test_posting_requires_login(self):
        response = self.client.get(reverse("matching:case-create"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("account_login"), response["Location"])

    def test_budget_max_below_min_fails(self):
        login_as(self.client, "student")
        response = self.client.post(reverse("matching:case-create"), {**self.case_data, "budget_min": 900})
        self.assertEqual(response.status_code, 400)
        self.assertIn("budget_max", response.context["form"].errors)

    def test_in_person_needs_city_but_online_does_not(self):
        login_as(self.client, "student")
        response = self.client.post(reverse("matching:case-create"), {**self.case_data, "city": ""})
        self.assertIn("city", response.context["form"].errors)
        self.client.post(reverse("matching:case-create"), {**self.case_data, "teaching_mode": "online", "city": "taipei"})
        self.assertEqual(StudentCase.objects.get().city, "")

    # ── 列表與內容 ──
    def test_anyone_can_see_open_cases_but_not_closed(self):
        open_case = self.make_case()
        self.make_case(description="已關閉的案件", status=StudentCase.Status.CLOSED)
        response = self.client.get(reverse("matching:case-list"))
        self.assertContains(response, "想加強函數")
        self.assertNotContains(response, "已關閉的案件")
        self.assertEqual(self.client.get(reverse("matching:case-detail", args=[open_case.id])).status_code, 200)

    def test_case_page_does_not_show_student_contact(self):
        self.student.contact_info = "LINE：secret"
        self.student.save()
        case = self.make_case()
        login_as(self.client, "teacher")
        self.assertNotContains(self.client.get(reverse("matching:case-detail", args=[case.id])), "LINE：secret")

    # ── 應徵 ──
    def test_tutor_can_apply_once(self):
        case = self.make_case()
        self.apply(case)
        self.apply(case)
        self.assertEqual(CaseApplication.objects.filter(case=case, tutor=self.tutor).count(), 1)

    def test_user_without_tutor_profile_cannot_apply(self):
        case = self.make_case()
        make_user("nobody")
        response = self.apply(case, "nobody")
        self.assertRedirects(response, reverse("tutors:profile-create"), fetch_redirect_response=False)
        self.assertFalse(CaseApplication.objects.exists())

    def test_cannot_apply_to_own_case(self):
        own_tutor = make_tutor("selfie", self.math)
        case = StudentCase.objects.create(
            student=own_tutor.user, subject=self.math, learning_stage="junior", description="x",
            preferred_schedule="x", budget_min=500, budget_max=500, teaching_mode="online",
        )
        self.apply(case, "selfie")
        self.assertFalse(CaseApplication.objects.exists())

    def test_cannot_apply_to_closed_case(self):
        case = self.make_case(status=StudentCase.Status.CLOSED)
        self.apply(case)
        self.assertFalse(CaseApplication.objects.exists())

    # ── 挑選 ──
    def test_student_can_select_several_tutors(self):
        case = self.make_case()
        self.apply(case, "teacher")
        self.apply(case, "teacher2")
        login_as(self.client, "student")
        for application in case.applications.all():
            self.client.post(reverse("matching:case-select", args=[case.id, application.id]))

        matches = MatchRequest.objects.filter(student=self.student)
        self.assertEqual(matches.count(), 2)
        self.assertTrue(all(m.status == MatchRequest.Status.ACCEPTED for m in matches))
        self.assertTrue(all(a.is_selected and a.match_request for a in case.applications.all()))
        case.refresh_from_db()
        self.assertTrue(case.is_open)  # 不會自動關閉

        # 選上後，老師在「我的媒合」看得到學生聯絡方式，也能進聊天室
        match = matches.get(tutor=self.tutor)
        login_as(self.client, "teacher")
        self.assertContains(self.client.get(reverse("matching:list") + "?tab=received"), self.student.contact_info)
        self.assertEqual(self.client.get(reverse("matching:chat", args=[match.id])).status_code, 200)

    def test_other_user_cannot_select(self):
        case = self.make_case()
        self.apply(case)
        application = case.applications.get()
        make_user("stranger")
        login_as(self.client, "stranger")
        response = self.client.post(reverse("matching:case-select", args=[case.id, application.id]))
        self.assertEqual(response.status_code, 404)
        self.assertFalse(MatchRequest.objects.exists())

    def test_selecting_twice_creates_one_match(self):
        case = self.make_case()
        self.apply(case)
        application = case.applications.get()
        login_as(self.client, "student")
        url = reverse("matching:case-select", args=[case.id, application.id])
        self.client.post(url)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.assertEqual(MatchRequest.objects.count(), 1)

    # ── 關閉 ──
    def test_student_can_close_case(self):
        case = self.make_case()
        login_as(self.client, "student")
        self.client.post(reverse("matching:case-close", args=[case.id]))
        case.refresh_from_db()
        self.assertFalse(case.is_open)

    def test_other_user_cannot_close_case(self):
        case = self.make_case()
        login_as(self.client, "teacher")
        self.assertEqual(self.client.post(reverse("matching:case-close", args=[case.id])).status_code, 404)
        case.refresh_from_db()
        self.assertTrue(case.is_open)

    def test_close_is_post_only(self):
        case = self.make_case()
        login_as(self.client, "student")
        self.assertEqual(self.client.get(reverse("matching:case-close", args=[case.id])).status_code, 405)


class NotificationTests(TestCase):
    """通知信：交給 Celery 背景寄送（測試時 CELERY_TASK_ALWAYS_EAGER，直接執行），寄到 mail.outbox。"""

    def setUp(self):
        self.math = Subject.objects.create(name="數學", level=Subject.Level.JUNIOR)
        self.english = Subject.objects.create(name="英文", level=Subject.Level.JUNIOR)
        self.tutor = make_tutor("teacher", self.math)
        self.tutor2 = make_tutor("teacher2", self.math)
        self.english_tutor = make_tutor("eng", self.english)
        self.student = make_user("student", contact_info="LINE：student")

    def post(self, key, url, data):
        login_as(self.client, key)
        with self.captureOnCommitCallbacks(execute=True):  # 執行 transaction.on_commit 排的工作
            return self.client.post(url, data)

    def recipients(self):
        from django.core import mail

        return sorted(address for message in mail.outbox for address in message.to)

    def test_new_request_emails_tutor(self):
        self.post("student", reverse("matching:create", args=[self.tutor.id]), {
            "subject": self.math.id, "preferred_schedule": "週六", "message": "想加強函數", "contact_info": "LINE",
        })
        self.assertEqual(self.recipients(), [email_for("teacher")])

    def test_accept_emails_student(self):
        match = MatchRequest.objects.create(student=self.student, tutor=self.tutor, subject=self.math, message="hi")
        self.post("teacher", reverse("matching:accept", args=[match.id]), {"tutor_reply": "沒問題"})
        from django.core import mail

        self.assertEqual(self.recipients(), [email_for("student")])
        self.assertIn("接受", mail.outbox[0].subject)
        self.assertIn("沒問題", mail.outbox[0].body)

    def test_new_case_emails_tutors_of_that_subject_only(self):
        self.post("student", reverse("matching:case-create"), {
            "subjects": [self.math.id], "learning_stage": "junior", "description": "想加強函數",
            "preferred_schedule": "週六下午", "budget_min": 500, "budget_max": 800,
            "teaching_mode": "in_person", "city": "taipei", "contact_info": "LINE：student",
        })
        # 教數學的兩位老師收到；教英文的不會收到
        self.assertEqual(self.recipients(), sorted([email_for("teacher"), email_for("teacher2")]))

    def test_not_accepting_tutor_gets_no_case_email(self):
        self.tutor2.is_accepting = False
        self.tutor2.save()
        case = StudentCase.objects.create(
            student=self.student, subject=self.math, learning_stage="junior", description="d",
            preferred_schedule="s", budget_min=500, budget_max=800, teaching_mode="online",
        )
        from .tasks import notify_tutors_new_case

        self.assertEqual(notify_tutors_new_case(case.id), 1)
        self.assertEqual(self.recipients(), [email_for("teacher")])

    def test_application_and_selection_emails(self):
        case = StudentCase.objects.create(
            student=self.student, subject=self.math, learning_stage="junior", description="d",
            preferred_schedule="s", budget_min=500, budget_max=800, teaching_mode="online",
        )
        self.post("teacher", reverse("matching:case-apply", args=[case.id]), {"message": "我可以教"})
        self.assertEqual(self.recipients(), [email_for("student")])

        from django.core import mail

        mail.outbox.clear()
        application = CaseApplication.objects.get()
        self.post("student", reverse("matching:case-select", args=[case.id, application.id]), {})
        self.assertEqual(self.recipients(), [email_for("teacher")])


class PendingReminderTests(TestCase):
    """Celery Beat 每天的提醒：只提醒等了 48～72 小時的邀請，每筆只會被提醒一次。"""

    def setUp(self):
        self.math = Subject.objects.create(name="數學", level=Subject.Level.JUNIOR)
        self.tutor = make_tutor("teacher", self.math)

    def make_request(self, hours_ago, status=MatchRequest.Status.PENDING):
        from datetime import timedelta

        from django.utils import timezone

        # 同一對學生與老師只能有一筆邀請，所以每筆用不同的學生
        student = make_user(f"student{MatchRequest.objects.count()}")
        match = MatchRequest.objects.create(
            student=student, tutor=self.tutor, subject=self.math, message="hi", status=status,
        )
        MatchRequest.objects.filter(id=match.id).update(created_at=timezone.now() - timedelta(hours=hours_ago))
        return match

    def test_only_requests_waiting_48_to_72_hours(self):
        from .tasks import remind_pending_requests

        self.make_request(10)  # 太新
        self.make_request(50)  # ✔ 要提醒
        self.make_request(80)  # 昨天已經提醒過
        self.make_request(50, status=MatchRequest.Status.ACCEPTED)  # 已回覆
        self.assertEqual(remind_pending_requests(), 1)

    def test_beat_schedule_points_to_real_tasks(self):
        from config.celery import app

        app.loader.import_default_modules()
        from django.conf import settings

        for entry in settings.CELERY_BEAT_SCHEDULE.values():
            self.assertIn(entry["task"], app.tasks)


class ReviewRemovedTests(TestCase):
    """評價系統已停用（2026-12-25）：畫面上看不到評價，舊網址也打不開。"""

    def test_no_review_anywhere(self):
        math = Subject.objects.create(name="數學", level=Subject.Level.JUNIOR)
        tutor = make_tutor("teacher", math)
        match = MatchRequest.objects.create(
            student=make_user("student"), tutor=tutor, subject=math, message="hi", status=MatchRequest.Status.ACCEPTED,
        )
        Review.objects.create(match_request=match, rating=5, comment="舊的評語")
        login_as(self.client, "student")
        for url in (
            reverse("core:home"), reverse("tutors:list"), reverse("tutors:detail", args=[tutor.id]),
            reverse("matching:list") + "?tab=sent",
        ):
            response = self.client.get(url)
            for text in ("評價", "舊的評語", "★", "已上第一堂課"):
                self.assertNotContains(response, text)
        for path in ("review", "lesson-confirm"):
            self.assertEqual(self.client.post(f"/matches/{match.id}/{path}/").status_code, 404)


class MyApplicationsTests(TestCase):
    """老師的「我的應徵」頁。"""

    def setUp(self):
        self.math = Subject.objects.create(name="數學", level=Subject.Level.JUNIOR)
        self.tutor = make_tutor("teacher", self.math)
        self.other = make_tutor("other", self.math)
        self.student = make_user("student")
        self.case = StudentCase.objects.create(
            student=self.student, subject=self.math, learning_stage="junior", description="d",
            preferred_schedule="s", budget_min=500, budget_max=800, teaching_mode="online",
        )
        CaseApplication.objects.create(case=self.case, tutor=self.tutor, message="我的留言")
        CaseApplication.objects.create(case=self.case, tutor=self.other, message="別人的留言")

    def test_lists_only_my_applications(self):
        login_as(self.client, "teacher")
        response = self.client.get(reverse("matching:case-applied"))
        self.assertContains(response, "我的留言")
        self.assertNotContains(response, "別人的留言")
        self.assertContains(response, "等待學生挑選")

    def test_non_tutor_is_sent_to_create_profile(self):
        login_as(self.client, "student")
        self.assertRedirects(self.client.get(reverse("matching:case-applied")), reverse("tutors:profile-create"))


class TrialLessonTests(TestCase):
    """聊天室的正式試教確認：任一方發起、對方同意後置頂、寄信通知。"""

    def setUp(self):
        from datetime import timedelta

        from django.utils import timezone

        math = Subject.objects.create(name="數學", level=Subject.Level.JUNIOR)
        self.tutor = make_tutor("teacher", math)
        self.student = make_user("student")
        make_user("stranger")
        self.match = MatchRequest.objects.create(
            student=self.student, tutor=self.tutor, subject=math,
            message="hi", preferred_schedule="週六", status=MatchRequest.Status.ACCEPTED,
        )
        self.when = (timezone.localtime() + timedelta(days=3)).strftime("%Y-%m-%dT19:00")
        self.data = {"subject": math.id, "scheduled_at": self.when, "place": "線上 Google Meet", "fee": 0}
        self.create_url = reverse("matching:trial-create", args=[self.match.id])
        self.chat_url = reverse("matching:chat", args=[self.match.id])

    def propose(self, who="student", **changes):
        login_as(self.client, who)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.create_url, {**self.data, **changes})

    def test_student_proposes_tutor_accepts_and_it_is_pinned(self):
        from django.core import mail

        from .models import TrialLesson

        response = self.propose()
        self.assertRedirects(response, self.chat_url)
        trial = TrialLesson.objects.get()
        self.assertEqual(trial.proposed_by, self.student)
        self.assertEqual(mail.outbox[-1].to, [self.tutor.user.email])
        # 聊天室留一則紀錄訊息
        self.assertIn("發出試教邀請", Message.objects.get().body)

        # 發起人自己不能同意
        accept_url = reverse("matching:trial-accept", args=[self.match.id, trial.id])
        self.assertEqual(self.client.post(accept_url).status_code, 404)

        login_as(self.client, "teacher")
        self.assertContains(self.client.get(self.chat_url), "同意試教")
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(accept_url)
        trial.refresh_from_db()
        self.assertEqual(trial.status, "accepted")
        self.assertEqual(mail.outbox[-1].to, [self.student.email])
        self.assertContains(self.client.get(self.chat_url), "已確認試教")

        # 輪詢也會帶回置頂區塊，對方不用重新整理
        login_as(self.client, "student")
        poll = self.client.get(reverse("matching:chat-messages", args=[self.match.id]), {"after": 0}).json()
        self.assertIn("已確認試教", poll["trial_html"])

    def test_tutor_can_propose_and_student_declines(self):
        from .models import TrialLesson

        self.propose("teacher", fee=500)
        trial = TrialLesson.objects.get()
        self.assertEqual(trial.fee_display, "$500")
        login_as(self.client, "student")
        self.client.post(reverse("matching:trial-decline", args=[self.match.id, trial.id]), {"decline_reason": "time"})
        trial.refresh_from_db()
        self.assertEqual(trial.status, "declined")
        self.assertNotContains(self.client.get(self.chat_url), "已確認試教")

    def decline(self, who, **data):
        from .models import TrialLesson

        trial = TrialLesson.objects.latest("id")
        login_as(self.client, who)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("matching:trial-decline", args=[self.match.id, trial.id]), data)
        trial.refresh_from_db()
        return trial

    def test_decline_reason_reaches_chat_and_mail(self):
        from django.core import mail

        self.propose()
        trial = self.decline("teacher", decline_reason="time", decline_note="段考後可以")
        self.assertEqual(trial.status, "declined")
        for text in (Message.objects.latest("id").body, mail.outbox[-1].body):
            self.assertIn("原因：時間無法配合", text)
            self.assertIn("補充：段考後可以", text)

    def test_other_needs_text_and_private_hides_reason(self):
        self.propose()
        self.assertEqual(self.decline("teacher", decline_reason="other", decline_note="  ").status, "pending")
        self.assertEqual(self.decline("teacher").status, "pending")
        self.decline("teacher", decline_reason="other", decline_note="要出國")
        self.assertIn("原因：要出國", Message.objects.latest("id").body)
        self.propose()
        self.decline("teacher", decline_reason="private")
        self.assertEqual(Message.objects.latest("id").body, "婉拒了這次的試教邀請。")

    def test_each_side_has_its_own_reasons(self):
        self.propose()
        login_as(self.client, "teacher")
        page = self.client.get(self.chat_url)
        self.assertContains(page, "目前沒有名額了")
        self.assertNotContains(page, "已經找到其他老師")
        self.assertEqual(self.decline("teacher", decline_reason="found").status, "pending")
        self.decline("teacher", decline_reason="full")
        self.propose("teacher")
        self.assertEqual(self.decline("student", decline_reason="found").status, "declined")

    def test_only_one_pending_and_proposer_can_cancel(self):
        from .models import TrialLesson

        self.propose()
        self.propose()
        self.assertEqual(TrialLesson.objects.count(), 1)
        trial = TrialLesson.objects.get()
        login_as(self.client, "teacher")
        cancel_url = reverse("matching:trial-cancel", args=[self.match.id, trial.id])
        self.assertEqual(self.client.post(cancel_url).status_code, 404)
        login_as(self.client, "student")
        self.client.post(cancel_url)
        trial.refresh_from_db()
        self.assertEqual(trial.status, "cancelled")
        self.propose()
        self.assertEqual(TrialLesson.objects.count(), 2)

    def test_past_time_and_outsiders_rejected(self):
        from .models import TrialLesson

        self.propose(scheduled_at="2020-01-01T10:00")
        self.assertFalse(TrialLesson.objects.exists())
        login_as(self.client, "stranger")
        self.assertEqual(self.client.post(self.create_url, self.data).status_code, 404)


class CaseDistrictTests(TestCase):
    """學生案件可以指定行政區，老師可以用區篩選。"""

    def setUp(self):
        self.math = Subject.objects.create(name="數學", level=Subject.Level.JUNIOR)
        make_user("student", contact_info="LINE")
        login_as(self.client, "student")
        self.daan = District.objects.get(city="taipei", name="大安區")
        self.shilin = District.objects.get(city="taipei", name="士林區")
        self.data = {
            "subjects": [self.math.id], "learning_stage": "junior", "description": "說明", "preferred_schedule": "週六",
            "budget_min": 500, "budget_max": 800, "teaching_mode": "in_person", "city": "taipei", "contact_info": "LINE",
        }

    def create(self, **changes):
        return self.client.post(reverse("matching:case-create"), {**self.data, **changes})

    def found(self, **params):
        page = self.client.get(reverse("matching:case-list"), params).context["page"]
        return sorted(case.description for case in page.object_list)

    def test_create_and_filter(self):
        wrong = District.objects.get(city="keelung", name="中正區")
        self.assertContains(self.create(district=wrong.pk), "這個區不在你選的縣市裡", status_code=400)
        self.create(district=self.daan.pk, description="大安")
        self.create(district=self.shilin.pk, description="士林")
        self.create(description="沒指定")
        self.create(teaching_mode="online", district=self.daan.pk, description="線上")
        self.assertIsNone(StudentCase.objects.get(description="線上").district)
        self.assertEqual(StudentCase.objects.get(description="大安").place_display, "台北市大安區（面授）")
        self.assertEqual(self.found(city="taipei", district=self.daan.pk), sorted(["大安", "沒指定", "線上"]))
        self.assertEqual(self.found(city="taipei"), sorted(["大安", "士林", "沒指定", "線上"]))
        self.assertEqual(self.found(city="keelung"), ["線上"])


class SupplementTests(TestCase):
    """老師回覆前，學生單方面補充留言。"""

    def setUp(self):
        self.math = Subject.objects.create(name="數學", level=Subject.Level.JUNIOR)
        self.tutor = make_tutor("teacher", self.math)
        self.student = make_user("student")
        make_user("stranger")
        self.match = MatchRequest.objects.create(
            student=self.student, tutor=self.tutor, subject=self.math, message="想加強函數", preferred_schedule="週六",
        )
        self.url = reverse("matching:supplement", args=[self.match.id])

    def send(self, body="週日也可以", who="student"):
        login_as(self.client, who)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.url, {"body": body}, follow=True)

    @override_settings(CELERY_TASK_ALWAYS_EAGER=True)
    def test_student_supplements_and_tutor_sees_and_is_mailed(self):
        from django.core import mail

        response = self.send()
        self.assertContains(response, "週日也可以")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.tutor.user.email])
        self.assertIn("週日也可以", mail.outbox[0].body)
        login_as(self.client, "teacher")
        response = self.client.get(reverse("matching:list") + "?tab=received")
        self.assertContains(response, "週日也可以")
        self.assertEqual(response.context["nav_badge_count"], 1)  # 只算那筆邀請，不重複算留言

    def test_only_the_student_can_supplement(self):
        for who in ("teacher", "stranger"):
            self.assertEqual(self.send(who=who).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.post(self.url, {"body": "x"}).status_code, 302)
        self.assertFalse(Message.objects.exists())

    def test_blank_too_long_and_over_limit_are_refused(self):
        self.send("   ")
        self.send("字" * 501)
        self.assertEqual(Message.objects.count(), 0)
        for i in range(6):
            response = self.send(f"第 {i} 則")
        self.assertEqual(Message.objects.count(), 5)
        self.assertNotContains(response, "送出留言")

    def test_chat_stays_closed_until_accepted_then_holds_the_supplements(self):
        self.send()
        chat = reverse("matching:chat", args=[self.match.id])
        self.assertEqual(self.client.get(chat).status_code, 404)
        login_as(self.client, "teacher")
        self.assertEqual(self.client.get(chat).status_code, 404)
        self.client.post(reverse("matching:accept", args=[self.match.id]))
        response = self.client.get(chat)
        self.assertContains(response, "週日也可以")
        self.assertEqual(response.context["unread_message_count"], 0)

    def test_closed_after_answer(self):
        for status in ("accepted", "rejected", "cancelled"):
            MatchRequest.objects.filter(id=self.match.id).update(status=status)
            self.send()
        self.assertEqual(Message.objects.count(), 0)


class RequestDeclineTests(TestCase):
    """老師婉拒家教邀請要選原因。"""

    def setUp(self):
        self.math = Subject.objects.create(name="數學", level=Subject.Level.JUNIOR)
        self.tutor = make_tutor("teacher", self.math)
        self.match = MatchRequest.objects.create(
            student=make_user("student"), tutor=self.tutor, subject=self.math, message="hi", preferred_schedule="週六",
        )

    def reject(self, **data):
        login_as(self.client, "teacher")
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("matching:reject", args=[self.match.id]), data)
        self.match.refresh_from_db()
        return self.match.status

    def test_reason_is_required_and_other_needs_text(self):
        self.assertEqual(self.reject(), "pending")
        self.assertEqual(self.reject(decline_reason="nope"), "pending")
        self.assertEqual(self.reject(decline_reason="other", tutor_reply=" "), "pending")
        self.assertEqual(self.reject(decline_reason="other", tutor_reply="要出國"), "rejected")

    def test_student_sees_reason_on_page_and_mail(self):
        from django.core import mail

        self.assertEqual(self.reject(decline_reason="full", tutor_reply="寒假後可以"), "rejected")
        self.assertIn("原因：目前沒有名額了", mail.outbox[-1].body)
        login_as(self.client, "student")
        page = self.client.get(reverse("matching:list"))
        self.assertContains(page, "婉拒原因：目前沒有名額了")
        self.assertContains(page, "寒假後可以")

    def test_private_reason_is_not_shown_to_student(self):
        from django.core import mail

        self.reject(decline_reason="private")
        self.assertNotIn("原因", mail.outbox[-1].body)
        login_as(self.client, "student")
        self.assertNotContains(self.client.get(reverse("matching:list")), "婉拒原因")


class ApplicationSupplementTests(TestCase):
    """老師應徵案件後、學生挑選前，補充留言。"""

    def setUp(self):
        self.math = Subject.objects.create(name="數學", level=Subject.Level.JUNIOR)
        self.tutor = make_tutor("teacher", self.math)
        make_tutor("teacher2", self.math)
        self.case = StudentCase.objects.create(
            student=make_user("student"), subject=self.math, learning_stage="junior", description="說明",
            preferred_schedule="週六", budget_min=500, budget_max=800, teaching_mode="online",
        )
        self.application = CaseApplication.objects.create(case=self.case, tutor=self.tutor, message="我可以教")
        self.detail = reverse("matching:case-detail", args=[self.case.id])

    def send(self, body="週日也可以", who="teacher"):
        login_as(self.client, who)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("matching:case-supplement", args=[self.case.id]), {"body": body})

    def test_student_sees_it_and_is_mailed_then_it_moves_to_chat(self):
        from django.core import mail

        self.send()
        self.assertEqual(mail.outbox[-1].to, [email_for("student")])
        login_as(self.client, "student")
        self.assertContains(self.client.get(self.detail), "週日也可以")
        self.client.post(reverse("matching:case-select", args=[self.case.id, self.application.id]))
        message = Message.objects.get()
        self.assertEqual((message.body, message.sender, message.is_read), ("週日也可以", self.tutor.user, True))
        self.assertEqual(message.created_at, self.application.supplements.get().created_at)
        self.send("太晚了")
        self.assertEqual(self.application.supplements.count(), 1)

    def test_limits_and_permissions(self):
        for who in ("student", "teacher2"):
            self.assertEqual(self.send(who=who).status_code, 404)
        for _ in range(7):
            self.send()
        self.send(" ")
        self.assertEqual(self.application.supplements.count(), 5)
        # 其他老師看不到別人的留言
        login_as(self.client, "teacher2")
        self.assertNotContains(self.client.get(self.detail), "週日也可以")

    def test_closed_case(self):
        StudentCase.objects.update(status="closed")
        self.send()
        self.assertEqual(self.application.supplements.count(), 0)


class MultiSubjectTests(TestCase):
    """案件可以找好幾科；試教邀請可以改選別的科目。"""

    def setUp(self):
        self.math = Subject.objects.create(name="測試數學", level=Subject.Level.JUNIOR)
        self.english = Subject.objects.create(name="測試英文", level=Subject.Level.JUNIOR)
        self.physics = Subject.objects.create(name="測試物理", level=Subject.Level.SENIOR)
        self.tutor = make_tutor("teacher", self.english)
        make_tutor("other", self.physics)
        self.student = make_user("student")

    def post_case(self, *subjects):
        login_as(self.client, "student")
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("matching:case-create"), {
                "subjects": [s.id for s in subjects], "learning_stage": "junior", "description": "說明",
                "preferred_schedule": "週六", "budget_min": 500, "budget_max": 800,
                "teaching_mode": "online", "contact_info": "LINE",
            })

    def test_post_list_filter_and_mail(self):
        from django.core import mail

        self.post_case(self.math, self.english)
        case = StudentCase.objects.get()
        self.assertEqual(case.all_subjects, [self.math, self.english])
        self.assertEqual([m.to for m in mail.outbox], [[email_for("teacher")]])
        CaseApplication.objects.create(case=case, tutor=self.tutor, message="hi")
        url = reverse("matching:case-list")
        for subject, count in ((self.math, 1), (self.english, 1), (self.physics, 0)):
            page = self.client.get(url, {"subject": subject.id}).context["page"]
            self.assertEqual(len(page.object_list), count)
        found = self.client.get(url, {"subject": self.english.id})
        self.assertContains(found, "國中測試數學、國中測試英文")
        self.assertEqual(found.context["page"].object_list[0].application_count, 1)

    def test_none_or_too_many_subjects(self):
        self.assertEqual(self.post_case().status_code, 400)
        many = [Subject.objects.create(name=f"科目{i}", level=Subject.Level.COLLEGE) for i in range(6)]
        self.assertEqual(self.post_case(*many).status_code, 400)
        self.assertFalse(StudentCase.objects.exists())

    def test_match_defaults_to_taught_subject_and_trial_can_change(self):
        from datetime import timedelta

        from django.utils import timezone

        self.post_case(self.math, self.english)
        case = StudentCase.objects.get()
        application = CaseApplication.objects.create(case=case, tutor=self.tutor, message="hi")
        self.client.post(reverse("matching:case-select", args=[case.id, application.id]))
        match = MatchRequest.objects.get()
        self.assertEqual(match.subject, self.english)
        chat = self.client.get(reverse("matching:chat", args=[match.id]))
        form = chat.context["trial_form"]
        self.assertEqual(form["subject"].value(), self.english.pk)
        self.assertEqual([label for label, _ in form.fields["subject"].choices], ["這次媒合的科目", "其他科目"])
        self.assertContains(self.client.get(reverse("matching:list")), "國中測試英文、國中測試數學")

        when = (timezone.localtime() + timedelta(days=2)).strftime("%Y-%m-%dT19:00")
        self.client.post(reverse("matching:trial-create", args=[match.id]), {
            "subject": self.physics.id, "scheduled_at": when, "place": "線上", "fee": 0,
        })
        self.assertEqual(match.trial_lessons.get().subject, self.physics)
        self.assertIn("高中測試物理", match.messages.get().body)


class ConversationAdminTests(TempMediaMixin, TestCase):
    """後台對話紀錄：只有最高權限管理員能看、不能改，每次查看都留紀錄。"""

    def setUp(self):
        super().setUp()
        math = Subject.objects.create(name="數學", level=Subject.Level.JUNIOR)
        self.match = MatchRequest.objects.create(
            student=make_user("student"), tutor=make_tutor("teacher", math), subject=math,
            message="hi", preferred_schedule="週六", status="accepted",
        )
        self.message = Message.objects.create(
            match_request=self.match, sender=self.match.student, body="<b>你好</b>", image=make_image(),
        )
        User.objects.create_superuser(email="boss@test.tw", password="x", display_name="boss", phone="+886911111111")
        staff = make_user("staff")
        staff.is_staff = True
        staff.save()
        self.page = reverse("admin:matching_conversation_change", args=[self.match.id])
        self.image = reverse("admin:matching_conversation_image", args=[self.match.id, self.message.id])

    def test_superuser_reads_and_is_logged(self):
        from .models import ConversationAccess

        login_as(self.client, "boss")
        self.assertContains(self.client.get(reverse("admin:matching_conversation_changelist")), "student")
        self.assertFalse(ConversationAccess.objects.exists())
        page = self.client.get(self.page)
        self.assertContains(page, "&lt;b&gt;你好&lt;/b&gt;")
        self.assertEqual(self.client.get(self.image).status_code, 200)
        log = ConversationAccess.objects.get()
        self.assertEqual((log.admin.email, log.match_request), ("boss@test.tw", self.match))
        self.message.refresh_from_db()
        self.assertFalse(self.message.is_read)  # 管理員看過不會變成已讀
        self.assertContains(self.client.get(reverse("admin:matching_conversationaccess_changelist")), "boss")
        delete = reverse("admin:matching_conversationaccess_delete", args=[log.id])
        self.assertEqual(self.client.post(delete, {"post": "yes"}).status_code, 403)

    def test_others_cannot_open(self):
        for who in ("staff", "teacher"):
            login_as(self.client, who)
            for url in (self.page, self.image):
                self.assertIn(self.client.get(url).status_code, (302, 403))

    def test_users_are_told(self):
        login_as(self.client, "student")
        self.assertContains(self.client.get(reverse("matching:chat", args=[self.match.id])), "網站管理員可能會查看")


class NewestFirstTests(TestCase):
    """我的媒合、我的案件：新的在最前面。"""

    def test_lists(self):
        math = Subject.objects.create(name="數學", level=Subject.Level.JUNIOR)
        student, teacher = make_user("student"), make_tutor("teacher", math)
        matches = [
            MatchRequest.objects.create(
                student=student, tutor=teacher, subject=math, message="hi", preferred_schedule="週六", status=status,
            ) for status in ("rejected", "cancelled", "pending")
        ]
        cases = [
            StudentCase.objects.create(
                student=student, subject=math, learning_stage="junior", description="d", preferred_schedule="週六",
                budget_min=500, budget_max=800, teaching_mode="online",
            ) for _ in range(3)
        ]
        login_as(self.client, "student")
        self.assertEqual(list(self.client.get(reverse("matching:list")).context["sent"]), matches[::-1])
        self.assertEqual(list(self.client.get(reverse("matching:case-mine")).context["cases"]), cases[::-1])
        login_as(self.client, "teacher")
        received = self.client.get(reverse("matching:list") + "?tab=received").context["received"]
        self.assertEqual(list(received), matches[::-1])
