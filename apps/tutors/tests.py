import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse

from PIL import Image

from apps.core.testing import TempMediaMixin, email_for, login_as, make_image, make_user, make_video, user_key
from apps.core.uploads import clean_image

from .models import District, Subject, TutorPost, TutorProfile, VerificationRequest

User = get_user_model()


def district_ids(*names, city="taipei"):
    return [District.objects.get(city=city, name=name).pk for name in names]


def make_tutor(key, **extra):
    user = make_user(key, display_name=f"{key} 老師", contact_info="LINE")
    data = {
        "headline": "好老師", "bio": "介紹", "school": "國立臺灣大學", "department": "數學系",
        "hourly_rate_min": 800, "hourly_rate_max": 800, "city": "taipei",
    }
    data.update(extra)
    tutor = TutorProfile.objects.create(user=user, **data)
    tutor.subjects.add(Subject.objects.get_or_create(name="數學", level=Subject.Level.JUNIOR)[0])
    return tutor


class EducationTests(TestCase):
    def setUp(self):
        self.math = Subject.objects.create(name="數學", level=Subject.Level.SENIOR)
        make_user("newbie")
        login_as(self.client, "newbie")
        self.data = {
            "headline": "學長", "subjects": [self.math.id], "bio": "介紹",
            "education_level": "bachelor", "education_status": "studying",
            "school": "國立清華大學", "department_choice": "物理學系",
            "years_of_experience": 1, "hourly_rate_min": 500, "hourly_rate_max": 600,
            "city": "taipei", "teaching_mode": "online", "contact_info": "LINE", "is_accepting": "on",
        }

    def test_education_label(self):
        self.client.post(reverse("tutors:profile-create"), self.data)
        self.assertEqual(TutorProfile.objects.get().education, "國立清華大學 物理學系（大學在學）")

    def test_high_school_only_needs_school_name(self):
        data = {**self.data, "education_level": "high_school", "department_choice": "",
                "school": "臺北市立建國高級中學"}
        response = self.client.post(reverse("tutors:profile-create"), data)
        self.assertEqual(response.status_code, 302)
        tutor = TutorProfile.objects.get()
        self.assertEqual(tutor.department, "")
        self.assertEqual(tutor.education, "臺北市立建國高級中學（高中職在學）")

    def test_high_school_requires_school_name(self):
        data = {**self.data, "education_level": "high_school", "school": ""}
        response = self.client.post(reverse("tutors:profile-create"), data)
        self.assertEqual(response.status_code, 400)
        self.assertIn("school", response.context["form"].errors)

    def test_university_requires_department(self):
        response = self.client.post(reverse("tutors:profile-create"), {**self.data, "department_choice": ""})
        self.assertEqual(response.status_code, 400)
        self.assertIn("department_choice", response.context["form"].errors)

    def test_changing_education_removes_verified_badge(self):
        self.client.post(reverse("tutors:profile-create"), self.data)
        TutorProfile.objects.update(is_verified=True)

        # 只改時薪：標章還在
        self.client.post(reverse("tutors:profile-edit"), {**self.data, "hourly_rate_max": 700})
        self.assertTrue(TutorProfile.objects.get().is_verified)

        # 改成畢業：標章拿掉
        self.client.post(reverse("tutors:profile-edit"), {**self.data, "education_status": "graduated"})
        self.assertFalse(TutorProfile.objects.get().is_verified)


class VerificationTests(TempMediaMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.tutor = make_tutor("teacher")
        login_as(self.client, "teacher")
        self.url = reverse("tutors:verify")

    def submit(self, file=None):
        return self.client.post(self.url, {"document": file or make_image("學生證.jpg")})

    def make_admin(self, staff=True, permission=True):
        admin = make_user("admin", is_staff=staff)
        if permission:
            admin.user_permissions.add(Permission.objects.get(codename="view_verificationrequest"))
        return admin

    def test_submit_creates_pending_request_with_private_random_name(self):
        self.assertRedirects(self.submit(), self.url)
        verification = VerificationRequest.objects.get()
        self.assertEqual(verification.status, "pending")
        self.assertEqual(verification.education_snapshot, self.tutor.education)
        # 檔名換成隨機字串，不會留下「學生證」之類的原始檔名
        self.assertNotIn("學生證", verification.document.name)
        self.assertTrue(verification.document.path.startswith(self._private))
        # 私密檔案沒有公開網址
        with self.assertRaises(ValueError):
            verification.document.url

    def test_pdf_allowed_other_files_rejected(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        pdf = SimpleUploadedFile("diploma.pdf", b"%PDF-1.4 fake", content_type="application/pdf")
        self.assertEqual(self.submit(pdf).status_code, 302)
        VerificationRequest.objects.all().delete()

        exe = SimpleUploadedFile("virus.jpg", b"MZ not an image", content_type="image/jpeg")
        self.assertEqual(self.submit(exe).status_code, 400)
        self.assertFalse(VerificationRequest.objects.exists())

    def test_only_one_pending_request(self):
        self.submit()
        self.submit()
        self.assertEqual(VerificationRequest.objects.count(), 1)

    def test_document_only_visible_to_admin(self):
        self.submit()
        url = reverse("tutors:verification-document", args=[VerificationRequest.objects.get().id])

        # 老師本人也看不到（證件只給審核的人看）
        self.assertEqual(self.client.get(url).status_code, 404)
        # 只是 staff、沒有權限：也看不到
        self.make_admin(permission=False)
        login_as(self.client, "admin")
        self.assertEqual(self.client.get(url).status_code, 404)

        admin = User.objects.get(email=email_for("admin"))
        admin.user_permissions.add(Permission.objects.get(codename="view_verificationrequest"))
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "private, no-store")

    def test_approve_gives_badge_and_deletes_document(self):
        self.submit()
        verification = VerificationRequest.objects.get()
        path = verification.document.path
        verification.finish(VerificationRequest.Status.APPROVED, self.make_admin())

        self.tutor.refresh_from_db()
        verification.refresh_from_db()
        self.assertTrue(self.tutor.is_verified)
        self.assertFalse(verification.document)
        import os
        self.assertFalse(os.path.exists(path))

    def test_admin_reject_requires_note(self):
        self.submit()
        admin = self.make_admin()
        admin.is_superuser = True
        admin.save()
        login_as(self.client, "admin")
        changelist = reverse("admin:tutors_verificationrequest_changelist")
        ids = [VerificationRequest.objects.get().id]

        self.client.post(changelist, {"action": "reject", "_selected_action": ids})
        self.assertEqual(VerificationRequest.objects.get().status, "pending")

        VerificationRequest.objects.update(admin_note="照片模糊")
        self.client.post(changelist, {"action": "reject", "_selected_action": ids})
        self.assertEqual(VerificationRequest.objects.get().status, "rejected")
        self.tutor.refresh_from_db()
        self.assertFalse(self.tutor.is_verified)

    def test_list_badge_and_filter(self):
        make_tutor("verified", is_verified=True)
        response = self.client.get(reverse("tutors:list"), {"verified": "1"})
        self.assertEqual([user_key(t.user) for t in response.context["page"].object_list], ["verified"])
        # 未認證的老師仍然會出現在一般列表
        response = self.client.get(reverse("tutors:list"))
        self.assertEqual(response.context["page"].paginator.count, 2)
        self.assertContains(response, "學歷已認證", count=1)  # 只有一位老師有標章
        self.assertContains(response, "只看「已認證學歷」的老師")

    def test_experience_filter(self):
        make_tutor("new", years_of_experience=0)
        make_tutor("mid", years_of_experience=4)
        make_tutor("senior", years_of_experience=12)
        names = lambda exp: {user_key(t.user) for t in self.client.get(reverse("tutors:list"), {"exp": exp}).context["page"].object_list}
        self.assertEqual(names("0"), {"new", "teacher"})  # teacher 的年資預設 0
        self.assertEqual(names("3-5"), {"mid"})
        self.assertEqual(names("11-"), {"senior"})
        self.assertEqual(len(names("亂打")), 4)  # 不認得的值就不篩選


class TutorPostTests(TempMediaMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.tutor = make_tutor("teacher")
        self.url = reverse("tutors:post-create")
        login_as(self.client, "teacher")

    def test_text_post(self):
        response = self.client.post(self.url, {"body": "今天教了二次函數"})
        post = TutorPost.objects.get()
        self.assertRedirects(response, reverse("tutors:detail", args=[self.tutor.id]) + f"#post-{post.id}", fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse("tutors:detail", args=[self.tutor.id])), "今天教了二次函數")

    def test_photo_post_is_public(self):
        self.client.post(self.url, {"body": "", "image": make_image()})
        post = TutorPost.objects.get()
        self.assertTrue(post.image.url.startswith("/media/posts/images/"))

    def test_post_cannot_have_video(self):
        # 動態只收文字和照片：就算硬塞影片欄位也會被忽略
        self.client.post(self.url, {"body": "上課片段", "video": make_video()})
        post = TutorPost.objects.get()
        self.assertFalse(post.video)
        self.assertNotContains(self.client.get(reverse("tutors:detail", args=[self.tutor.id])), 'name="video"')

    def test_empty_post_rejected(self):
        self.assertEqual(self.client.post(self.url, {"body": "  "}).status_code, 400)
        self.assertEqual(self.client.post(self.url, {"video": make_video()}).status_code, 400)
        self.assertFalse(TutorPost.objects.exists())

    def test_post_photo_quota(self):
        # 動態照片全部加起來最多 2 張；純文字不限
        self.client.post(self.url, {"image": make_image()})
        self.client.post(self.url, {"image": make_image("two.jpg")})
        response = self.client.post(self.url, {"image": make_image("three.jpg")})
        self.assertContains(response, "動態照片最多 2 張", status_code=400)
        self.assertEqual(self.client.post(self.url, {"body": "文字不限"}).status_code, 302)
        self.assertEqual(TutorPost.objects.count(), 3)
        detail = self.client.get(reverse("tutors:detail", args=[self.tutor.id]))
        self.assertContains(detail, "照片 2/2 張")
        self.assertNotContains(detail, 'name="image"')
        TutorPost.objects.exclude(image="").first().delete()
        self.assertEqual(self.client.post(self.url, {"image": make_image("again.jpg")}).status_code, 302)

    def test_text_post_does_not_need_review(self):
        self.client.post(self.url, {"body": "純文字"})
        self.assertEqual(TutorPost.objects.get().video_status, "approved")

    def test_only_owner_can_delete_and_file_is_removed(self):
        import os

        self.client.post(self.url, {"image": make_image()})
        post = TutorPost.objects.get()
        path = post.image.path
        delete_url = reverse("tutors:post-delete", args=[post.id])

        make_tutor("other")
        login_as(self.client, "other")
        self.assertEqual(self.client.post(delete_url).status_code, 404)

        login_as(self.client, "teacher")
        self.client.post(delete_url)
        self.assertFalse(TutorPost.objects.exists())
        self.assertFalse(os.path.exists(path))

    def test_student_without_profile_cannot_post(self):
        make_user("student")
        login_as(self.client, "student")
        self.client.post(self.url, {"body": "hi"})
        self.assertFalse(TutorPost.objects.exists())


class ImageCleaningTests(TestCase):
    def test_strips_exif_and_shrinks(self):
        cleaned = clean_image(make_image(size=(4000, 1000), with_exif=True), max_side=2000)
        image = Image.open(cleaned)
        self.assertEqual(image.size, (2000, 500))
        self.assertEqual(len(image.getexif()), 0)


class ModeTests(TestCase):
    def test_switch_mode_changes_logo(self):
        list_url = reverse("tutors:list")
        self.assertContains(self.client.get(list_url), "學生模式")

        response = self.client.post(reverse("core:switch-mode"), {"mode": "teacher", "next": "/#teacher"})
        self.assertRedirects(response, "/#teacher", fetch_redirect_response=False)
        self.assertContains(self.client.get(list_url), "老師模式")

    def test_home_shows_split_logo(self):
        response = self.client.get(reverse("core:home"))
        self.assertContains(response, "logo-split")
        self.assertNotContains(response, "學生模式")

    def test_switch_mode_requires_post(self):
        self.assertEqual(self.client.get(reverse("core:switch-mode")).status_code, 405)

    def test_no_redirect_to_other_sites(self):
        response = self.client.post(reverse("core:switch-mode"), {"mode": "student", "next": "https://evil.example/"})
        self.assertRedirects(response, reverse("tutors:list"))

    def test_tutor_defaults_to_teacher_mode(self):
        make_tutor("teacher")
        login_as(self.client, "teacher")
        self.assertContains(self.client.get(reverse("tutors:list")), "老師模式")


class TutorListCacheTests(TestCase):
    """老師列表快取：同樣條件第二次走快取；資料變動後要看到最新結果。"""

    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.url = reverse("tutors:list")

    def names(self, response):
        return [tutor.user.display_name for tutor in response.context["page"].object_list]

    def test_second_request_uses_cache(self):
        from . import cache as tutor_cache

        make_tutor("amy")
        self.client.get(self.url)
        version = tutor_cache.get_version()
        # 第二次同樣的搜尋：快取命中，不會再跑篩選排序的大查詢，所以查詢次數比第一次少
        # 1 次撈這頁老師＋ 撈他們的科目、教學風格、可面授地區各 1 次；篩選選單的選項都走快取
        with self.assertNumQueries(4):
            response = self.client.get(self.url)
        self.assertEqual(self.names(response), ["amy 老師"])
        self.assertEqual(tutor_cache.get_version(), version)

    def test_new_tutor_clears_cache(self):
        make_tutor("amy")
        self.assertEqual(self.names(self.client.get(self.url)), ["amy 老師"])
        make_tutor("ben")
        self.assertCountEqual(self.names(self.client.get(self.url)), ["amy 老師", "ben 老師"])

    def test_stop_accepting_clears_cache(self):
        tutor = make_tutor("amy")
        self.assertEqual(self.names(self.client.get(self.url)), ["amy 老師"])
        tutor.is_accepting = False
        tutor.save()
        self.assertEqual(self.names(self.client.get(self.url)), [])

    def test_name_change_shows_immediately(self):
        tutor = make_tutor("amy")
        self.client.get(self.url)
        tutor.user.display_name = "Amy 學姊"
        tutor.user.save()  # 改名不會清快取，但畫面內容是即時讀的
        self.assertEqual(self.names(self.client.get(self.url)), ["Amy 學姊"])


class TutorListAjaxTests(TestCase):
    """Ajax 換頁：帶 X-Requested-With: fetch 時只回傳結果區片段。"""

    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.url = reverse("tutors:list")

    def test_ajax_returns_fragment(self):
        make_tutor("amy")
        response = self.client.get(self.url, headers={"X-Requested-With": "fetch"})
        self.assertTemplateUsed(response, "tutors/_tutor_results.html")
        self.assertTemplateNotUsed(response, "tutors/tutor_list.html")
        self.assertContains(response, "amy 老師")
        self.assertNotContains(response, "<html")
        self.assertIn("X-Requested-With", response["Vary"])

    def test_normal_request_returns_full_page(self):
        make_tutor("amy")
        response = self.client.get(self.url)
        self.assertTemplateUsed(response, "tutors/tutor_list.html")
        self.assertContains(response, 'id="tutor-results"')
        self.assertContains(response, "tutor_list.js")

    def test_ajax_pagination(self):
        for i in range(10):  # 每頁 9 位，第 10 位在第 2 頁
            make_tutor(f"t{i}")
        response = self.client.get(self.url, {"page": 2, "sort": "newest"}, headers={"X-Requested-With": "fetch"})
        self.assertEqual(len(response.context["page"].object_list), 1)
        self.assertContains(response, "第 2 / 2 頁")


class TrialVideoAndStyleTests(TempMediaMixin, TestCase):
    """「上課十分鐘」影片（上傳、徽章、篩選）與教學風格標籤（選擇、篩選）。"""

    def setUp(self):
        super().setUp()  # TempMediaMixin：上傳檔案放暫存資料夾
        from django.core.cache import cache

        from .models import TeachingStyle

        cache.clear()
        self.amy = make_tutor("amy")
        self.ben = make_tutor("ben")
        self.patient = TeachingStyle.objects.get(name="耐心陪伴型")
        self.url = reverse("tutors:list")

    def names(self, **params):
        response = self.client.get(self.url, params)
        return sorted(t.user.display_name for t in response.context["page"].object_list)

    def test_trial_video_needs_review_before_badge_and_filter(self):
        from django.core import mail

        from . import moderation

        login_as(self.client, "amy")
        response = self.upload_trial(**{"trial_video": make_video()})
        self.assertRedirects(response, reverse("tutors:detail", args=[self.amy.id]))
        self.amy.refresh_from_db()
        self.assertTrue(self.amy.trial_video)
        self.assertEqual(self.amy.trial_video_status, "pending")

        # 審核前：老師自己看得到「審核中」，列表沒有徽章、篩不到
        self.assertContains(self.client.get(reverse("tutors:detail", args=[self.amy.id])), "審核中")
        self.assertEqual(self.names(video="1"), [])
        self.assertNotContains(self.client.get(self.url), "▶ 上課十分鐘")

        with self.captureOnCommitCallbacks(execute=True):
            moderation.approve_trial_video(self.amy)
        self.assertEqual(self.names(video="1"), ["amy 老師"])
        self.assertContains(self.client.get(self.url), "▶ 上課十分鐘", count=1)
        self.assertEqual(mail.outbox[-1].subject, "【燭光家教網】你的「上課十分鐘」影片已成功上架")
        self.assertEqual(mail.outbox[-1].to, [self.amy.user.email])

        # 換新影片要重新審核
        self.upload_trial(**{"trial_video": make_video()})
        self.amy.refresh_from_db()
        self.assertEqual(self.amy.trial_video_status, "pending")

    def test_trial_video_caption_needs_review(self):
        from . import moderation

        login_as(self.client, "amy")
        self.upload_trial(**{"trial_video": make_video(), "caption": "國二一次函數觀念講解"})
        self.amy.refresh_from_db()
        self.assertEqual(self.amy.trial_video_caption, "國二一次函數觀念講解")
        moderation.approve_trial_video(self.amy)
        self.client.logout()
        self.assertContains(self.client.get(reverse("tutors:detail", args=[self.amy.id])), "國二一次函數觀念講解")

        # 只改說明（不換影片）也要重新審核，影片檔不變
        login_as(self.client, "amy")
        video_name = self.amy.trial_video.name
        self.upload_trial(**{"caption": "改成二次函數"})
        self.amy.refresh_from_db()
        self.assertEqual(self.amy.trial_video_caption, "改成二次函數")
        self.assertEqual(self.amy.trial_video_status, "pending")
        self.assertEqual(self.amy.trial_video.name, video_name)

    def test_caption_without_any_video_rejected(self):
        login_as(self.client, "ben")
        response = self.upload_trial(**{"caption": "只有文字"})
        self.assertContains(response, "請選一部「上課十分鐘」影片", status_code=400)

    def test_rejected_trial_video_emails_reason(self):
        from django.core import mail

        from . import moderation

        login_as(self.client, "amy")
        self.upload_trial(**{"trial_video": make_video()})
        self.amy.refresh_from_db()
        self.amy.trial_video_note = "畫面太暗，看不到板書"
        with self.captureOnCommitCallbacks(execute=True):
            moderation.reject_trial_video(self.amy)
        self.assertIn("畫面太暗", mail.outbox[-1].body)
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("tutors:detail", args=[self.amy.id])), "<video")

    def test_upload_rejects_non_video(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        login_as(self.client, "amy")
        fake = SimpleUploadedFile("a.mp4", b"not a video at all", content_type="video/mp4")
        response = self.upload_trial(**{"trial_video": fake})
        self.assertEqual(response.status_code, 400)

    def test_delete_trial_video(self):
        login_as(self.client, "amy")
        self.upload_trial(**{"trial_video": make_video()})
        self.client.post(reverse("tutors:trial-video-delete"))
        self.amy.refresh_from_db()
        self.assertFalse(self.amy.trial_video)

    def test_filter_by_teaching_style(self):
        self.ben.teaching_styles.add(self.patient)
        self.assertEqual(self.names(style=self.patient.id), ["ben 老師"])
        self.assertEqual(self.names(), ["amy 老師", "ben 老師"])

    def test_default_styles_exist(self):
        from .models import TeachingStyle

        self.assertIn("鼓勵引導型", TeachingStyle.objects.values_list("name", flat=True))


class VideoReviewAdminTests(TempMediaMixin, TestCase):
    """後台「影片審核」頁：待審核的「上課十分鐘」影片與動態影片放在一起，可以直接通過或退回。"""

    def setUp(self):
        super().setUp()
        from django.contrib.auth import get_user_model

        admin_user = get_user_model().objects.create_superuser(
            email="boss@test.tw", password="x", display_name="管理員", phone="+886911999888",
        )
        self.client.force_login(admin_user)
        self.tutor = make_tutor("amy", trial_video=make_video())
        self.post = TutorPost.objects.create(tutor=self.tutor, body="上課片段", video=make_video("clip.mp4"))
        self.url = reverse("admin:tutors_videoreview_changelist")

    def test_page_lists_pending_videos_together(self):
        response = self.client.get(self.url)
        self.assertContains(response, "目前待審核：2 部")
        self.assertContains(response, "amy 老師")
        self.assertContains(response, "上課片段")

    def test_approve_and_reject_from_page(self):
        from django.core import mail

        approve = reverse("admin:tutors_videoreview_action", args=["trial", self.tutor.id, "approve"])
        reject = reverse("admin:tutors_videoreview_action", args=["post", self.post.id, "reject"])
        self.assertEqual(self.client.get(approve).status_code, 405)  # 改資料只接受 POST
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(approve)
            self.client.post(reject, {"note": "聲音太小"})
        self.tutor.refresh_from_db()
        self.post.refresh_from_db()
        self.assertEqual(self.tutor.trial_video_status, "approved")
        self.assertEqual(self.post.video_status, "rejected")
        self.assertIn("聲音太小", mail.outbox[-1].body)
        self.assertContains(self.client.get(self.url), "目前待審核：0 部")

    def test_reviewed_videos_stay_on_page(self):
        TutorProfile.objects.filter(pk=self.tutor.pk).update(trial_video_status="approved")
        response = self.client.get(self.url)
        self.assertEqual(len(response.context["page"].object_list), 2)  # 已上架的也還在
        self.assertContains(response, 'value="下架"')
        approved = self.client.get(self.url, {"status": "approved"})
        self.assertEqual([v["kind"] for v in approved.context["page"]], ["trial"])
        pending = self.client.get(self.url, {"status": "pending"})
        self.assertEqual([v["kind"] for v in pending.context["page"]], ["post"])

    def test_take_down_returns_to_same_tab(self):
        TutorProfile.objects.filter(pk=self.tutor.pk).update(trial_video_status="approved")
        reject = reverse("admin:tutors_videoreview_action", args=["trial", self.tutor.id, "reject"])
        response = self.client.post(reject, {"status": "approved"})
        self.assertRedirects(response, self.url + "?status=approved")
        self.tutor.refresh_from_db()
        self.assertEqual(self.tutor.trial_video_status, "rejected")

    def act(self, kind, pk, action, **data):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("admin:tutors_videoreview_action", args=[kind, pk, action]), data)

    def take_down(self, days_ago=0):
        """先上架再下架，並把下架時間往前推。"""
        from datetime import timedelta

        from django.utils import timezone

        self.act("trial", self.tutor.id, "approve")
        self.act("trial", self.tutor.id, "reject", note="拍到學生")
        TutorProfile.objects.filter(pk=self.tutor.pk).update(
            trial_video_rejected_at=timezone.now() - timedelta(days=days_ago),
        )
        self.tutor.refresh_from_db()

    def test_take_down_email_mentions_appeal(self):
        from django.core import mail

        self.take_down()
        self.assertEqual(mail.outbox[-1].subject, "【燭光家教網】你的「上課十分鐘」影片已被下架")
        for text in ("拍到學生", "7 天內", "申訴", "自動刪除"):
            self.assertIn(text, mail.outbox[-1].body)
        self.assertContains(self.client.get(self.url), "後自動刪除")

    def test_expired_video_deleted_after_seven_days(self):
        from .tasks import delete_expired_trial_videos

        self.take_down(days_ago=6)
        self.assertEqual(delete_expired_trial_videos(), 0)
        self.take_down(days_ago=8)
        storage, name = self.tutor.trial_video.storage, self.tutor.trial_video.name
        self.assertTrue(storage.exists(name))
        self.assertEqual(delete_expired_trial_videos(), 1)
        self.tutor.refresh_from_db()
        self.assertFalse(self.tutor.trial_video)
        self.assertFalse(storage.exists(name))
        # 刪除後可以重新上傳
        login_as(self.client, "amy")
        self.upload_trial(**{"trial_video": make_video()})
        self.tutor.refresh_from_db()
        self.assertTrue(self.tutor.trial_video)
        self.assertIsNone(self.tutor.trial_video_rejected_at)
        self.assertEqual(delete_expired_trial_videos(), 0)

    def test_old_rejection_without_date_is_kept(self):
        from .tasks import delete_expired_trial_videos

        TutorProfile.objects.filter(pk=self.tutor.pk).update(trial_video_status="rejected")
        self.assertEqual(delete_expired_trial_videos(), 0)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_appeal_pauses_deletion(self):
        from django.core import mail

        from .tasks import delete_expired_trial_videos

        self.take_down(days_ago=5)
        admin_user = User.objects.get(email="boss@test.tw")
        login_as(self.client, "amy")
        page = reverse("tutors:detail", args=[self.tutor.id])
        self.assertContains(self.client.get(page), "申訴理由")
        self.client.post(reverse("tutors:trial-video-appeal"), {"appeal": "學生家長有同意"})
        self.assertNotContains(self.client.get(page), "申訴理由")
        TutorProfile.objects.filter(pk=self.tutor.pk).update(trial_video_rejected_at="2026-01-01T00:00:00Z")
        self.assertEqual(delete_expired_trial_videos(), 0)

        self.client.force_login(admin_user)
        response = self.client.get(self.url)
        self.assertContains(response, "待處理申訴：1 部")
        self.assertContains(response, "學生家長有同意")
        self.act("trial", self.tutor.id, "delete")
        self.assertIn("申訴結果", mail.outbox[-1].subject)
        self.tutor.refresh_from_db()
        self.assertFalse(self.tutor.trial_video)

    def test_appeal_accepted_puts_video_back(self):
        self.take_down()
        TutorProfile.objects.filter(pk=self.tutor.pk).update(trial_video_appeal="請再看一次")
        self.act("trial", self.tutor.id, "approve")
        self.tutor.refresh_from_db()
        self.assertTrue(self.tutor.has_public_trial_video)
        self.assertEqual(self.tutor.trial_video_appeal, "")

    def test_cannot_appeal_after_deadline(self):
        self.take_down(days_ago=8)
        login_as(self.client, "amy")
        self.client.post(reverse("tutors:trial-video-appeal"), {"appeal": "太晚了"})
        self.tutor.refresh_from_db()
        self.assertEqual(self.tutor.trial_video_appeal, "")

    def test_only_rejected_videos_can_be_deleted(self):
        self.act("trial", self.tutor.id, "approve")
        self.act("trial", self.tutor.id, "delete")
        self.tutor.refresh_from_db()
        self.assertTrue(self.tutor.trial_video)
        self.act("post", self.post.id, "reject")
        self.act("post", self.post.id, "delete")
        self.assertFalse(TutorPost.objects.filter(pk=self.post.pk).exists())

    def test_non_staff_cannot_review(self):
        login_as(self.client, "amy")
        response = self.client.post(reverse("admin:tutors_videoreview_action", args=["trial", self.tutor.id, "approve"]))
        self.assertEqual(response.status_code, 302)
        self.tutor.refresh_from_db()
        self.assertEqual(self.tutor.trial_video_status, "pending")


class AvatarTests(TempMediaMixin, TestCase):
    """老師頭貼：上傳、更換、移除、顯示。"""

    def setUp(self):
        super().setUp()
        self.tutor = make_tutor("amy")
        self.page = reverse("tutors:detail", args=[self.tutor.id])
        login_as(self.client, "amy")

    def save(self, **extra):
        data = {
            "headline": "好老師", "bio": "介紹", "education_level": "high_school", "education_status": "graduated",
            "school": "建國高中", "hourly_rate_min": 800, "hourly_rate_max": 800, "years_of_experience": 1,
            "city": "taipei", "teaching_mode": "both", "is_accepting": "on", "contact_info": "LINE",
            "districts": district_ids("大安區"),
            "subjects": [self.tutor.subjects.first().id], **extra,
        }
        response = self.client.post(reverse("tutors:profile-edit"), data)
        self.tutor.refresh_from_db()
        return response

    def test_upload_replace_and_remove(self):
        self.assertRedirects(self.save(avatar=make_image(size=(1200, 900), with_exif=True)), self.page)
        first = self.tutor.avatar.name
        with Image.open(self.tutor.avatar.path) as image:
            self.assertEqual(max(image.size), 512)
            self.assertFalse(image.getexif())
        for url in (self.page, reverse("tutors:list"), reverse("tutors:profile-edit")):
            self.assertContains(self.client.get(url), self.tutor.avatar.url)

        self.save()  # 沒選新照片：保留原本的
        self.assertEqual(self.tutor.avatar.name, first)

        storage = self.tutor.avatar.storage
        self.save(avatar=make_image())
        second = self.tutor.avatar.name
        self.assertNotEqual(first, second)
        self.assertFalse(storage.exists(first))

        self.save(remove_avatar="on")
        self.assertFalse(self.tutor.avatar)
        self.assertFalse(storage.exists(second))
        self.assertNotContains(self.client.get(self.page), "的頭貼")

    def test_rejects_non_image(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        response = self.save(avatar=SimpleUploadedFile("a.jpg", b"not an image", content_type="image/jpeg"))
        self.assertContains(response, "無法讀取這張圖片", status_code=400)
        self.assertFalse(self.tutor.avatar)


class AdminNotificationTests(TempMediaMixin, TestCase):
    """後台有新變動時，寄信給最高權限管理員。"""

    def setUp(self):
        super().setUp()
        User.objects.create_superuser(email="boss@test.tw", password="x", display_name="管理員", phone="+886911999888")
        self.tutor = make_tutor("amy")
        login_as(self.client, "amy")

    def send(self, name, data):
        from django.core import mail

        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse(name), data)
        return [m for m in mail.outbox if m.to == ["boss@test.tw"]]

    def test_video_verification_and_appeal(self):
        from django.utils import timezone

        sent = self.send("tutors:trial-video-upload", {"trial_video": make_video(), "caption": "一次函數"})
        self.assertEqual(len(sent), 1)
        self.assertIn("等你審核", sent[0].subject)
        self.assertIn("/admin/tutors/videoreview/?status=pending", sent[0].body)

        sent = self.send("tutors:verify", {"document": make_image()})
        self.assertEqual(len(sent), 1)
        self.assertIn("申請學歷認證", sent[0].subject)

        TutorProfile.objects.filter(pk=self.tutor.pk).update(
            trial_video_status="rejected", trial_video_rejected_at=timezone.now(),
        )
        sent = self.send("tutors:trial-video-appeal", {"appeal": "請再看一次"})
        self.assertEqual(len(sent), 1)
        self.assertIn("請再看一次", sent[0].body)
        # 重複申訴不成立，也不會再寄
        self.assertEqual(self.send("tutors:trial-video-appeal", {"appeal": "再一次"}), [])

    def test_new_tutor(self):
        make_user("ben")
        login_as(self.client, "ben")
        sent = self.send("tutors:profile-create", {
            "headline": "新老師", "bio": "介紹", "education_level": "high_school", "education_status": "graduated",
            "school": "建國高中", "hourly_rate_min": 800, "hourly_rate_max": 800, "years_of_experience": 1,
            "city": "taipei", "teaching_mode": "both", "is_accepting": "on", "contact_info": "LINE",
            "districts": district_ids("大安區"),
            "subjects": [self.tutor.subjects.first().id], "avatar": make_image(),
        })
        self.assertEqual(len(sent), 1)
        self.assertIn("新老師 ben 加入了", sent[0].subject)
        self.assertTrue(TutorProfile.objects.get(user__email=email_for("ben")).avatar)

    def test_admin_clearing_avatar_deletes_file(self):
        self.tutor.avatar = make_image()
        self.tutor.save()
        storage, name = self.tutor.avatar.storage, self.tutor.avatar.name
        self.client.force_login(User.objects.get(email="boss@test.tw"))
        url = reverse("admin:tutors_tutorprofile_change", args=[self.tutor.pk])
        form = self.client.get(url).context["adminform"].form
        data = {k: v for k, v in form.initial.items() if v is not None and k not in ("avatar", "trial_video")}
        data["subjects"] = [s.pk for s in self.tutor.subjects.all()]
        data["teaching_styles"] = []
        data["avatar-clear"] = "on"
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.tutor.refresh_from_db()
        self.assertFalse(self.tutor.avatar)
        self.assertFalse(storage.exists(name))


class RecommendedOrderTests(TempMediaMixin, TestCase):
    """預設的「推薦」排序：有「上課十分鐘」影片 → 學歷已認證 → 最新加入。"""

    def test_order(self):
        from django.core.cache import cache

        cache.clear()
        make_tutor("video", trial_video=make_video(), trial_video_status="approved")
        make_tutor("verified", is_verified=True)
        make_tutor("pending", trial_video=make_video())
        make_tutor("newest")
        expected = ["video 老師", "verified 老師", "newest 老師", "pending 老師"]
        # 舊的 ?sort=rating 連結也會改用推薦排序
        for params in ({}, {"sort": "rating"}):
            page = self.client.get(reverse("tutors:list"), params).context["page"]
            self.assertEqual([t.display_name for t in page.object_list], expected)
        featured = self.client.get(reverse("core:home")).context["featured_tutors"]
        self.assertEqual([t.display_name for t in featured], expected[:3])


class TrialVideoLengthTests(TempMediaMixin, TestCase):
    """「上課十分鐘」影片最長 10 分鐘。"""

    def video(self, seconds, version=0):
        """做一個只有檔案資訊的 MP4：影像內容在前、moov 在後（手機錄影常見的順序）。"""
        import struct

        from django.core.files.uploadedfile import SimpleUploadedFile

        def box(name, body):
            return struct.pack(">I4s", len(body) + 8, name) + body

        if version == 1:
            info = struct.pack(">IQQIQ", 1 << 24, 0, 0, 600, seconds * 600)
        else:
            info = struct.pack(">IIIII", 0, 0, 0, 600, seconds * 600)
        data = box(b"ftyp", b"mp42" + b"\0" * 12) + box(b"mdat", b"\0" * 500) + box(b"moov", box(b"mvhd", info + b"\0" * 80))
        return SimpleUploadedFile("lesson.mp4", data, content_type="video/mp4")

    def test_ten_minute_limit(self):
        tutor = make_tutor("amy")
        login_as(self.client, "amy")
        url = reverse("tutors:trial-video-upload")
        for version in (0, 1):
            response = self.client.post(url, {"trial_video": self.video(12 * 60, version)})
            self.assertContains(response, "影片最長 10 分鐘", status_code=400)
        tutor.refresh_from_db()
        self.assertFalse(tutor.trial_video)

        self.assertEqual(self.upload_trial(trial_video=self.video(10 * 60)).status_code, 302)
        self.assertContains(self.client.get(reverse("tutors:detail", args=[tutor.id])), "上課十分鐘")


@unittest.skipUnless(shutil.which("ffmpeg"), "需要安裝 ffmpeg")
class TrialVideoCompressTests(TempMediaMixin, TestCase):
    """「上課十分鐘」影片壓成最高 720p，完成後才換掉舊影片、進入審核。"""

    def setUp(self):
        super().setUp()
        override = override_settings(TRIAL_VIDEO_TRANSCODE=True)
        override.enable()
        self.addCleanup(override.disable)
        self.tutor = make_tutor("amy")
        login_as(self.client, "amy")

    def record(self, size, ext="mp4", seconds=1):
        """用 ffmpeg 產生一小段有聲音、帶拍攝地點的真影片。"""
        from django.core.files.uploadedfile import SimpleUploadedFile

        with tempfile.TemporaryDirectory() as folder:
            path = f"{folder}/a.{ext}"
            codec = ["-c:v", "libvpx", "-c:a", "libvorbis"] if ext == "webm" else ["-c:v", "libx264", "-preset", "ultrafast"]
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size={size}:rate=60:duration={seconds}",
                "-f", "lavfi", "-i", f"sine=duration={seconds}", *codec, "-metadata", "location=+25.0330+121.5654/", path,
            ], check=True)
            with open(path, "rb") as f:
                return SimpleUploadedFile(f"a.{ext}", f.read())

    def info(self):
        self.tutor.refresh_from_db()
        out = subprocess.run([
            "ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height,r_frame_rate:format_tags", "-of", "json",
            self.tutor.trial_video.path,
        ], capture_output=True, check=True).stdout
        return json.loads(out)

    def test_sizes(self):
        for size, ext, expected in [
            ("1920x1080", "mp4", (1280, 720)), ("1080x1920", "mov", (720, 1280)),
            ("3840x2160", "mp4", (1280, 720)), ("640x360", "webm", (640, 360)),
        ]:
            with self.subTest(size=size):
                self.upload_trial(trial_video=self.record(size, ext), caption=size)
                info = self.info()
                video, audio = info["streams"]
                self.assertEqual((video["width"], video["height"]), expected)
                self.assertEqual((video["codec_name"], audio["codec_name"]), ("h264", "aac"))
                self.assertEqual(video["r_frame_rate"], "30/1")
                self.assertNotIn("25.0330", json.dumps(info))
                self.assertEqual(self.tutor.trial_video_caption, size)
                self.assertEqual((self.tutor.trial_video_status, self.tutor.trial_video_job, self.tutor.trial_video_raw.name), ("pending", "", ""))
        # 原始檔和被換掉的舊影片都刪掉了，只剩現在這一部
        files = [f for folder in (self._media, self._private) for f in Path(folder).rglob("*") if f.is_file()]
        self.assertEqual(files, [Path(self.tutor.trial_video.path)])

    def test_old_video_stays_until_new_one_is_ready(self):
        self.tutor.trial_video = make_video()
        self.tutor.trial_video_status = "approved"
        self.tutor.save()
        old = self.tutor.trial_video.name
        # 背景工作還沒跑：舊影片照常公開，老師看得到「處理中」
        self.client.post(reverse("tutors:trial-video-upload"), {"trial_video": self.record("320x240")})
        self.tutor.refresh_from_db()
        self.assertEqual((self.tutor.trial_video.name, self.tutor.trial_video_status), (old, "approved"))
        page = reverse("tutors:detail", args=[self.tutor.id])
        self.assertContains(self.client.get(page), "正在處理畫質")

    def test_broken_file_keeps_old_video_and_emails_tutor(self):
        from django.core import mail

        self.upload_trial(trial_video=make_video())  # 只有檔頭的假影片
        self.tutor.refresh_from_db()
        self.assertEqual((self.tutor.trial_video_job, self.tutor.trial_video.name, self.tutor.trial_video_raw.name), ("failed", "", ""))
        self.assertIn("沒有處理成功", mail.outbox[-1].subject)
        self.assertEqual(mail.outbox[-1].to, [email_for("amy")])
        self.assertContains(self.client.get(reverse("tutors:detail", args=[self.tutor.id])), "無法讀取")

    def test_interrupted_job_is_cleaned(self):
        from datetime import timedelta

        from django.utils import timezone

        from .tasks import clean_trial_video_uploads

        self.client.post(reverse("tutors:trial-video-upload"), {"trial_video": self.record("320x240")})
        self.assertEqual(clean_trial_video_uploads(), 0)
        TutorProfile.objects.update(trial_video_job_at=timezone.now() - timedelta(hours=4))
        self.assertEqual(clean_trial_video_uploads(), 1)
        self.tutor.refresh_from_db()
        self.assertEqual(self.tutor.trial_video_job, "failed")


R2_TEST = {
    "endpoint_url": "https://acc.r2.cloudflarestorage.com", "access_key": "key", "secret_key": "secret",
}


class DirectUploadTests(TempMediaMixin, TestCase):
    """影片直接傳到 R2：產生上傳網址、檢查憑證。"""

    def setUp(self):
        super().setUp()
        self.tutor = make_tutor("amy")
        make_tutor("ben")
        login_as(self.client, "amy")
        self.url = reverse("tutors:trial-video-presign")

    def test_presign(self):
        from urllib.parse import parse_qs, urlparse

        self.assertEqual(self.client.post(self.url, {"filename": "a.mp4", "size": 10}).status_code, 404)  # 沒有設定 R2
        with override_settings(USE_R2=True, R2_BUCKET_NAME="bucket", R2_OPTIONS=R2_TEST):
            self.assertEqual(self.client.post(self.url, {"filename": "a.exe", "size": 10}).status_code, 400)
            self.assertEqual(self.client.post(self.url, {"filename": "a.mp4", "size": 3 * 1024**3}).status_code, 400)
            data = self.client.post(self.url, {"filename": "課.MOV", "size": 700 * 1024**2}).json()
        url = urlparse(data["url"])
        self.assertTrue(url.path.startswith("/bucket/private/tutors/trial_raw/"))
        query = parse_qs(url.query)
        self.assertEqual(query["X-Amz-SignedHeaders"], ["content-length;content-type;host"])
        self.assertFalse([k for k in query if "checksum" in k.lower()])
        self.assertEqual(data["content_type"], "video/quicktime")

    def test_token_only_works_for_owner_with_complete_file(self):
        from django.core import signing

        from apps.core.uploads import private_storage

        name = private_storage.save("tutors/trial_raw/x.mp4", make_video())
        size = private_storage.size(name)

        def token(**changes):
            return signing.dumps({"name": name, "user": self.tutor.user_id, "size": size, **changes}, salt="trial-video-upload")

        for bad in ("abc", token(user=self.tutor.user_id + 1), token(size=size + 1), token(name="tutors/trial_raw/none.mp4")):
            self.assertContains(self.upload_trial(upload_token=bad), "影片沒有上傳完成", status_code=400)
        self.assertEqual(self.upload_trial(upload_token=token(), caption="直接上傳").status_code, 302)
        self.tutor.refresh_from_db()
        self.assertTrue(self.tutor.trial_video)
        self.assertEqual(self.tutor.trial_video_caption, "直接上傳")
        self.assertFalse(private_storage.exists(name))


class DistrictTests(TestCase):
    """全台行政區：資料完整、老師可以跨縣市勾選、家長可以用縣市和區篩選。"""

    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.url = reverse("tutors:list")
        self.amy = make_tutor("amy")
        self.amy.districts.set(district_ids("大安區", "信義區", "中山區") + district_ids("板橋區", city="new_taipei"))
        self.ben = make_tutor("ben")  # 舊資料：只有縣市，還沒勾區
        self.kay = make_tutor("kay", city="keelung")
        self.kay.districts.set(District.objects.filter(city="keelung"))

    def names(self, **params):
        page = self.client.get(self.url, params).context["page"]
        return sorted(user_key(t.user) for t in page.object_list)

    def test_all_districts_loaded(self):
        self.assertEqual(District.objects.count(), 368)
        self.assertEqual(len(set(District.objects.values_list("city", flat=True))), 22)
        self.assertEqual(str(District.objects.first()), "台北市中正區")

    def test_filter(self):
        daan, shilin = district_ids("大安區", "士林區")
        self.assertEqual(self.names(city="taipei"), ["amy", "ben"])
        self.assertEqual(self.names(city="new_taipei"), ["amy"])  # 跨縣市勾選也找得到
        self.assertEqual(self.names(city="keelung"), ["kay"])
        self.assertEqual(self.names(city="taipei", district=daan), ["amy"])
        self.assertEqual(self.names(city="taipei", district=shilin), [])
        self.assertEqual(self.names(city="keelung", district=daan), [])  # 區和縣市不符
        self.assertEqual(self.names(city="taipei", district="abc"), ["amy", "ben"])
        self.assertContains(self.client.get(self.url, {"city": "taipei", "district": shilin}), "這一區還沒有老師")

    def test_labels(self):
        self.assertEqual(self.amy.area_label, "台北市中山區、大安區等 3 區＋新北市")
        self.assertEqual(self.ben.area_label, "台北市")
        self.assertEqual(self.kay.area_label, "基隆市全區")
        detail = self.client.get(reverse("tutors:detail", args=[self.amy.id]))
        self.assertContains(detail, "中山區、大安區、信義區")

    def test_changing_districts_clears_list_cache(self):
        shilin = district_ids("士林區")
        self.assertEqual(self.names(city="taipei", district=shilin[0]), [])
        self.ben.districts.set(shilin)
        self.assertEqual(self.names(city="taipei", district=shilin[0]), ["ben"])

    def test_form_rules(self):
        login_as(self.client, "ben")
        url = reverse("tutors:profile-edit")
        data = {
            "headline": "好老師", "bio": "介紹", "education_level": "high_school", "education_status": "graduated",
            "school": "建國高中", "hourly_rate_min": 800, "hourly_rate_max": 800, "years_of_experience": 1,
            "city": "keelung", "teaching_mode": "in_person", "is_accepting": "on", "contact_info": "LINE",
            "subjects": [self.ben.subjects.first().id],
        }
        self.assertContains(self.client.post(url, data), "請至少勾選一個地區", status_code=400)
        everywhere = list(District.objects.values_list("pk", flat=True))
        self.assertContains(self.client.post(url, {**data, "districts": everywhere}), "地區最多選 80 個", status_code=400)
        chosen = district_ids("暖暖區", city="keelung")
        self.assertEqual(self.client.post(url, {**data, "districts": chosen}).status_code, 302)
        self.assertEqual(self.ben.districts.get().name, "暖暖區")
        # 改成純線上：地區清空
        self.client.post(url, {**data, "teaching_mode": "online", "districts": everywhere[:3]})
        self.assertEqual(self.ben.districts.count(), 0)
        self.assertNotContains(self.client.get(url), "其他縣市")

    def test_demo_migration_only_touches_demo_tutors(self):
        from importlib import import_module

        from django.apps import apps

        for key, tutor_key, mode in [("a", "tutor_chen", "in_person"), ("b", "tutor_wang", "online"), ("c", "student", "both")]:
            user = make_tutor(key, teaching_mode=mode).user
            user.email = f"{tutor_key}@demo.tw"
            user.save()
        import_module("apps.tutors.migrations.0013_demo_tutor_districts").fill(apps, None)
        areas = {t.user.email: t.area_label for t in TutorProfile.objects.filter(user__email__endswith="@demo.tw")}
        self.assertEqual(areas["tutor_chen@demo.tw"], "台北市萬華區＋新北市")
        self.assertEqual(areas["tutor_wang@demo.tw"], "台北市")
        self.assertEqual(areas["student@demo.tw"], "台北市中正區、大同區等 3 區")
        self.assertEqual(self.ben.districts.count(), 0)  # 真實老師不動
        self.assertEqual(self.amy.districts.count(), 4)


class AreaPageTests(TestCase):
    """地區、科目頁面與網站地圖。"""

    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.amy = make_tutor("amy", hourly_rate_min=600, hourly_rate_max=900)
        self.amy.districts.set(district_ids("大安區") + district_ids("板橋區", city="new_taipei"))
        self.ben = make_tutor("ben")
        self.ben.districts.set(district_ids("大安區", "士林區"))
        self.off = make_tutor("off", city="keelung", is_accepting=False)

    def get(self, path):
        return self.client.get(f"/tutors/{path}/")

    def test_city_page(self):
        response = self.get("area/taipei")
        self.assertContains(response, "<title>台北家教老師推薦｜燭光家教網</title>")
        self.assertContains(response, "目前有 2 位台北市的家教老師，時薪 $600–900。")
        self.assertNotContains(response, "noindex")
        self.assertContains(response, reverse("tutors:area-2", args=["taipei", "大安區"]))
        # 跨縣市勾選的老師也會出現在新北
        self.assertEqual([t.pk for t in self.get("area/new-taipei").context["tutors"]], [self.amy.pk])

    def test_district_and_subject_pages(self):
        for path, name, count in [
            ("area/taipei/大安區", "台北大安區家教", 2), ("area/taipei/國中數學", "台北國中數學家教", 2),
            ("area/taipei/大安區/國中數學", "台北大安區國中數學家教", 2), ("subject/國中數學", "國中數學家教", 2),
        ]:
            response = self.get(path)
            self.assertContains(response, f"<title>{name}老師推薦｜燭光家教網</title>")
            self.assertEqual(len(response.context["tutors"]), count)
            self.assertNotContains(response, "noindex")
        # 區＋科目只有一位老師、或完全沒有老師：打得開，但不讓搜尋引擎收錄
        self.assertContains(self.get("area/taipei/士林區/國中數學"), "noindex")
        self.assertContains(self.get("area/keelung"), "目前還沒有基隆市的家教老師")
        self.assertContains(self.get("area/keelung"), "noindex")

    def test_unknown_area_is_404(self):
        for path in ("area/mars", "area/taipei/板橋區", "area/taipei/大安區/魔法", "subject/魔法", "area/other"):
            self.assertEqual(self.get(path).status_code, 404, path)

    def test_filter_button_gives_same_tutors(self):
        page = self.get("area/taipei/大安區/國中數學")
        found = self.client.get(page.context["filter_url"]).context["page"].object_list
        self.assertEqual({t.pk for t in found}, {self.amy.pk, self.ben.pk})

    def test_page_follows_tutor_changes(self):
        self.ben.is_accepting = False
        self.ben.save()
        self.assertContains(self.get("area/taipei"), "目前有 1 位")
        self.assertNotContains(self.get("area/taipei"), "士林區家教")

    def test_sitemap_and_robots(self):
        from urllib.parse import unquote

        xml = unquote(self.client.get("/sitemap.xml").content.decode())
        for path in (
            "/teach/", "/tutors/area/taipei/", "/tutors/area/taipei/大安區/國中數學/", "/tutors/subject/國中數學/", f"/tutors/{self.amy.pk}/",
        ):
            self.assertIn(f"http://testserver{path}</loc>", xml)
        for path in ("士林區/國中數學", "keelung", f"/tutors/{self.off.pk}/"):
            self.assertNotIn(path, xml)
        # 網站地圖裡的每一頁都打得開，而且沒有標示不要收錄
        import re

        for url in re.findall(r"<loc>http://testserver([^<]+)</loc>", self.client.get("/sitemap.xml").content.decode()):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertNotContains(response, "noindex")
        self.assertContains(self.client.get("/robots.txt"), "Sitemap: http://testserver/sitemap.xml")

    def test_titles_and_filtered_list(self):
        self.assertContains(self.client.get("/"), "<title>燭光家教網｜找家教、刊登家教案件的媒合平台</title>")
        self.assertContains(self.client.get("/"), "台北家教")
        self.assertContains(self.client.get("/teach/"), "想當家教？免費建立老師檔案")
        self.assertNotContains(self.client.get("/tutors/"), "noindex")
        self.assertContains(self.client.get("/tutors/", {"city": "taipei"}), "noindex")
        self.assertContains(self.client.get(reverse("tutors:detail", args=[self.off.pk])), "noindex")


def make_file(name, content=b"%PDF-1.4 test"):
    from django.core.files.uploadedfile import SimpleUploadedFile

    return SimpleUploadedFile(name, content)


def make_office(name, *members):
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for member in members:
            archive.writestr(member, "x")
    return make_file(name, buffer.getvalue())


class MaterialTests(TempMediaMixin, TestCase):
    """老師教材：上傳、公開清單、登入才能下載、刪除連檔案一起刪。"""

    def setUp(self):
        super().setUp()
        self.tutor = make_tutor("amy")
        make_tutor("bob")
        login_as(self.client, "amy")

    def upload(self, *files):
        return self.client.post(reverse("tutors:material-upload"), {"materials": files}, follow=True)

    def test_upload_list_download_delete(self):
        self.upload(make_file("一次函數筆記.pdf"), make_office("講義.docx", "word/document.xml"), make_file("單字.txt", "蘋果".encode()))
        self.assertEqual(self.tutor.materials.count(), 3)
        material = self.tutor.materials.get(title="一次函數筆記")
        url = reverse("tutors:material-download", args=[material.id])

        self.client.logout()
        self.assertContains(self.client.get(reverse("tutors:detail", args=[self.tutor.id])), "一次函數筆記")
        self.assertIn(reverse("account_login"), self.client.get(url)["Location"])

        login_as(self.client, "bob")
        response = self.client.get(url)
        self.assertEqual(b"".join(response.streaming_content), b"%PDF-1.4 test")
        self.assertTrue(response["Content-Disposition"].startswith("attachment"))
        delete = reverse("tutors:material-delete", args=[material.id])
        self.assertEqual(self.client.post(delete).status_code, 404)

        login_as(self.client, "amy")
        storage, name = material.file.storage, material.file.name
        self.assertTrue(storage.exists(name))
        self.client.post(delete)
        self.assertFalse(storage.exists(name))

    def test_bad_files_are_refused(self):
        for file in (
            make_file("a.exe", b"MZ"), make_file("a.pdf", b"not pdf"), make_file("a.doc", b"x"),
            make_file("a.docx", b"not zip"), make_office("a.docx", "ppt/x.xml"),
            make_office("a.docx", "word/document.xml", "word/vbaProject.bin"), make_file("a.txt", b"\x00\x01"),
        ):
            self.upload(file)
            self.assertEqual(self.tutor.materials.count(), 0, file.name)
        self.upload(*[make_file(f"{i}.pdf") for i in range(6)])
        self.assertEqual(self.tutor.materials.count(), 0)
        with override_settings(UPLOAD_LIMITS_MB={"image": 5, "document": 10, "video": 95, "material": 0}):
            self.assertContains(self.upload(make_file("big.pdf")), "太大了")

    def test_total_limit(self):
        for _ in range(5):
            self.upload(*[make_file(f"{i}.pdf") for i in range(4)])
        self.upload(make_file("more.pdf"))
        self.assertEqual(self.tutor.materials.count(), 20)

    def test_upload_while_creating_profile(self):
        make_user("ben")
        login_as(self.client, "ben")
        data = {
            "headline": "新老師", "bio": "介紹", "education_level": "high_school", "education_status": "graduated",
            "school": "建國高中", "hourly_rate_min": 800, "hourly_rate_max": 800, "years_of_experience": 1,
            "city": "taipei", "teaching_mode": "online", "is_accepting": "on", "contact_info": "LINE",
            "subjects": [self.tutor.subjects.first().id],
        }
        url = reverse("tutors:profile-create")
        self.assertContains(self.client.get(url), "教材與筆記")
        response = self.client.post(url, {**data, "materials": [make_file("壞掉.pdf", b"x")]})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(TutorProfile.objects.filter(user__email=email_for("ben")).exists())
        self.client.post(url, {**data, "materials": [make_file("筆記.pdf")]})
        self.assertEqual(TutorProfile.objects.get(user__email=email_for("ben")).materials.get().title, "筆記")

    def test_r2_download_redirects_to_signed_url(self):
        from unittest import mock

        from apps.core.files import download_response

        field = mock.Mock()
        field.name = "tutors/materials/a.pdf"
        field.storage.url.return_value = "https://r2.example/a.pdf?sig=1"
        with override_settings(USE_R2=True):
            response = download_response(field, "筆記.pdf")
        self.assertEqual(response["Location"], "https://r2.example/a.pdf?sig=1")
        self.assertIn("attachment", field.storage.url.call_args.kwargs["parameters"]["ResponseContentDisposition"])
