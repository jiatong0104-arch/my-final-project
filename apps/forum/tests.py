from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.urls import reverse

from apps.core.testing import TempMediaMixin, email_for, login_as, make_image, make_user
from apps.matching.tests import make_tutor
from apps.tutors.models import Subject

from . import views
from .models import Answer, Exam, Question, Report


class ForumTests(TempMediaMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.math = Subject.objects.create(name="測試數學", level=Subject.Level.JUNIOR)
        self.asker = make_user("asker")
        self.helper = make_user("helper")
        self.admin = get_user_model().objects.create_superuser(
            email="boss@test.tw", password="x", display_name="boss", phone="+886911111111",
        )

    def post(self, who, name, args=(), **data):
        login_as(self.client, who)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse(f"forum:{name}", args=args), data)

    def ask(self, **data):
        response = self.post("asker", "create", **{"title": "怎麼配方", "body": "x^2+4x", **data})
        return response, Question.objects.first()

    def test_ask_answer_and_mail(self):
        response, question = self.ask(subject=self.math.id, image=make_image(with_exif=True))
        self.assertRedirects(response, reverse("forum:detail", args=[question.id]))
        self.assertEqual(mail.outbox[-1].to, ["boss@test.tw"])
        self.post("helper", "answer", [question.id], body="先加 4 再減 4")
        self.assertEqual(mail.outbox[-1].to, [email_for("asker")])
        sent = len(mail.outbox)
        self.post("asker", "answer", [question.id], body="懂了")
        self.assertEqual(len(mail.outbox), sent)

        self.client.logout()  # 不用登入就能看
        self.assertContains(self.client.get(reverse("forum:list")), "怎麼配方")
        page = self.client.get(reverse("forum:detail", args=[question.id]))
        self.assertContains(page, "先加 4 再減 4")
        self.assertContains(page, "登入後就能留言解題")
        self.assertContains(self.client.get("/sitemap.xml"), reverse("forum:detail", args=[question.id]))

    def test_login_needed_to_post(self):
        _, question = self.ask()
        self.client.logout()
        for name, args in (("create", []), ("answer", [question.id]), ("report", ["question", question.id])):
            response = self.client.post(reverse(f"forum:{name}", args=args), {"body": "x"})
            self.assertIn(reverse("account_login"), response["Location"])
        self.assertEqual(Answer.objects.count(), 0)

    def test_needs_text_or_image(self):
        self.assertEqual(self.ask(body="  ")[0].status_code, 400)
        self.assertEqual(self.ask(body="", image=make_image())[0].status_code, 302)
        question = Question.objects.get()
        self.assertEqual(self.post("helper", "answer", [question.id], body="").status_code, 400)

    def test_only_author_can_delete_or_solve(self):
        _, question = self.ask(image=make_image())
        self.post("helper", "answer", [question.id], body="我會", image=make_image())
        answer = Answer.objects.get()
        self.assertEqual(self.post("helper", "delete", [question.id]).status_code, 404)
        self.assertEqual(self.post("helper", "solve", [question.id]).status_code, 404)
        self.assertEqual(self.post("asker", "answer-delete", [answer.id]).status_code, 404)
        self.post("asker", "solve", [question.id])
        question.refresh_from_db()
        self.assertTrue(question.is_solved)
        self.post("asker", "delete", [question.id])
        self.assertFalse(Answer.objects.exists())
        for entry in (question, answer):
            self.assertFalse(entry.image.storage.exists(entry.image.name) if entry.image else False)

    def test_report_once_and_mail_admin(self):
        _, question = self.ask()
        self.post("helper", "answer", [question.id], body="加我 LINE")
        answer = Answer.objects.get()
        sent = len(mail.outbox)
        self.post("asker", "report", ["answer", answer.id])
        self.post("asker", "report", ["answer", answer.id])
        self.assertEqual(Report.objects.count(), 1)
        self.assertEqual(len(mail.outbox), sent + 1)
        self.assertEqual(self.post("asker", "report", ["user", 1]).status_code, 404)
        login_as(self.client, "boss")
        for model in ("question", "answer", "report"):
            self.assertEqual(self.client.get(reverse(f"admin:forum_{model}_changelist")).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:forum_answer_change", args=[answer.id])).status_code, 200)

    def test_anonymous_question_hides_name_everywhere(self):
        _, question = self.ask(is_anonymous="on")
        self.assertIn("asker（匿名發問）", mail.outbox[-1].body)  # 管理員知道是誰
        self.post("asker", "answer", [question.id], body="我補充一下")
        self.post("helper", "answer", [question.id], body="這樣解")
        self.client.logout()
        for url in (reverse("forum:list"), reverse("forum:detail", args=[question.id])):
            page = self.client.get(url)
            self.assertContains(page, "匿名")
            self.assertNotContains(page, "asker")
        self.assertContains(page, "匿名（發問者）", count=1)
        self.assertContains(page, "helper")

    def test_filters_daily_limit_and_no_tutor_label(self):
        tutor = make_tutor("teacher", self.math)
        _, question = self.ask(subject=self.math.id)
        self.post("teacher", "answer", [question.id], body="這樣解")
        self.client.logout()  # 登入的老師，導覽列本來就有自己主頁的連結
        page = self.client.get(reverse("forum:detail", args=[question.id]))
        self.assertContains(page, "這樣解")
        self.assertNotContains(page, reverse("tutors:detail", args=[tutor.id]))
        self.assertNotContains(page, "學歷已認證")
        url = reverse("forum:list")
        self.assertContains(self.client.get(url, {"q": "配方", "subject": self.math.id, "status": "open"}), "怎麼配方")
        self.assertNotContains(self.client.get(url, {"status": "solved"}), "怎麼配方")
        self.assertEqual(self.client.get(url, {"subject": "abc", "page": "x"}).status_code, 200)
        for _ in range(views.DAILY_QUESTIONS - 1):
            self.ask()
        self.assertEqual(self.ask()[0].status_code, 400)
        self.assertEqual(Question.objects.count(), views.DAILY_QUESTIONS)


class ExamLibraryTests(TempMediaMixin, TestCase):
    """歷屆試題題庫：依考試、年度、科目瀏覽，每一題只開一個討論。"""

    def setUp(self):
        super().setUp()
        self.exam = Exam.objects.get(kind="gsat", year=115, subject="數學A")
        self.asker = make_user("asker")
        make_user("helper")
        self.boss = get_user_model().objects.create_superuser(
            email="boss@test.tw", password="x", display_name="boss", phone="+886911111111",
        )
        self.url = reverse("forum:exam", args=[self.exam.id])
        self.create_url = reverse("forum:exam-create", args=[self.exam.id])

    def add(self, who="asker", **data):
        login_as(self.client, who)
        return self.client.post(self.create_url, {"number": 5, "body": "這題怎麼想", **data})

    def test_loaded_exams_and_pages(self):
        self.assertEqual(Exam.objects.filter(kind="cap").count(), 25)
        self.assertEqual(Exam.objects.filter(kind="gsat").count(), 30)
        self.assertEqual(Exam.objects.filter(kind="ast").count(), 37)
        self.assertFalse(Exam.objects.filter(year=113, subject="數學乙").exists())
        for kind, text in (("cap", "115 會考"), ("gsat", "115 學測"), ("ast", "115 分科測驗")):
            self.assertContains(self.client.get(reverse("forum:exam-kind", args=[kind])), text)
        self.assertEqual(self.client.get(reverse("forum:exam-kind", args=["nope"])).status_code, 404)
        self.assertEqual(len(self.client.get(self.url).context["slots"]), 20)

    def test_add_question_then_it_is_in_library_only(self):
        self.add(topic="矩陣與向量", image=make_image())
        question = Question.objects.get()
        self.assertEqual(question.title, "115 學測 數學A 第 5 題｜矩陣與向量")
        self.assertRedirects(self.client.get(self.create_url + "?number=5"), reverse("forum:detail", args=[question.id]))
        self.assertContains(self.client.get(self.url), question.title)
        self.assertNotContains(self.client.get(reverse("forum:list")), question.title)
        self.assertContains(self.client.get(reverse("forum:list"), {"q": "矩陣"}), question.title)
        self.assertContains(self.client.get("/sitemap.xml"), self.url)

    def test_one_discussion_per_number_and_range(self):
        self.add()
        question = Question.objects.get()
        self.assertRedirects(self.add("helper"), reverse("forum:detail", args=[question.id]))
        self.assertEqual(self.add(number=21).status_code, 400)
        self.assertEqual(self.add(number=0).status_code, 400)
        self.assertEqual(self.add(number=6, body=" ").status_code, 400)
        self.assertEqual(Question.objects.count(), 1)

    def test_previous_next_and_delete_goes_back_to_exam(self):
        for number in (3, 5, 9):
            self.add(number=number)
        middle = Question.objects.get(number=5)
        page = self.client.get(reverse("forum:detail", args=[middle.id]))
        self.assertEqual((page.context["previous"].number, page.context["next"].number), (3, 9))
        self.assertRedirects(self.client.post(reverse("forum:delete", args=[middle.id])), self.url)

    def test_bulk_upload_is_for_superuser_and_skips(self):
        self.add(number=2)
        bulk = reverse("forum:exam-bulk", args=[self.exam.id])
        names = ("1.png", "2.png", "第12題.png", "99.png", "螢幕擷取畫面 2026-12-30.png")
        self.assertEqual(self.client.post(bulk, {"images": [make_image(n) for n in names]}).status_code, 403)
        self.assertNotContains(self.client.get(self.url), "一次上傳多題")
        login_as(self.client, "boss")
        response = self.client.post(bulk, {"images": [make_image(n) for n in names]}, follow=True)
        self.assertEqual(sorted(self.exam.questions.values_list("number", flat=True)), [1, 2, 12])
        self.assertContains(response, "第 1、12 題")
        self.assertContains(response, "第 2 題已經有了")
        self.assertEqual(self.client.get(reverse("admin:forum_exam_changelist")).status_code, 200)

    def test_newest_first(self):
        page = self.client.get(reverse("forum:exam-list"))
        subjects = dict(page.context["subjects"])
        self.assertEqual(list(subjects)[:3], ["國綜", "英文", "數學A"])
        self.assertEqual([e.year for e in subjects["數學A"]], [115, 114, 113, 112, 111])
        ast = dict(self.client.get(reverse("forum:exam-kind", args=["ast"])).context["subjects"])
        self.assertEqual(list(ast)[:3], ["數學甲", "數學乙", "物理"])
        self.assertEqual([e.year for e in ast["數學乙"]], [115, 114])
        for title in ("舊題目", "新題目"):
            Question.objects.create(author=self.asker, title=title, body="x")
        listed = self.client.get(reverse("forum:list")).context["page"].object_list
        self.assertEqual([q.title for q in listed], ["新題目", "舊題目"])
