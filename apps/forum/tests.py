from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils.http import urlencode

from apps.core.testing import TempMediaMixin, email_for, login_as, make_image, make_user
from apps.matching.tests import make_tutor
from apps.tutors.models import Subject

from . import views
from .exam_data import _ceec
from .models import Answer, Exam, Practice, Question, Report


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

    def test_only_author_can_delete(self):
        _, question = self.ask(image=make_image())
        self.post("helper", "answer", [question.id], body="我會", image=make_image())
        answer = Answer.objects.get()
        self.assertEqual(self.post("helper", "delete", [question.id]).status_code, 404)
        self.assertEqual(self.post("asker", "answer-delete", [answer.id]).status_code, 404)
        self.assertNotContains(self.client.get(reverse("forum:detail", args=[question.id])), "已解決")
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
        self.assertContains(self.client.get(url, {"q": "配方", "subject": self.math.id}), "怎麼配方")
        self.assertNotContains(self.client.get(url, {"status": "open"}), "怎麼配方")  # 有人回答了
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
        self.url = reverse("forum:library", args=["gsat", "數學A"])

    def add(self, number=5, **data):
        title = f"115 學測 數學A 第 {number} 題"
        return Question.objects.create(exam=self.exam, number=number, author=self.boss, title=title, body="x", **data)

    def test_loaded_exams_and_pages(self):
        self.assertEqual(Exam.objects.filter(kind="cap").count(), 35)
        self.assertEqual(Exam.objects.filter(kind="gsat").count(), 35)
        self.assertEqual(Exam.objects.filter(kind="ast").count(), 37)
        self.assertFalse(Exam.objects.filter(year=113, subject="數學乙").exists())
        library = reverse("forum:library", args=["cap", "國文"])
        self.assertRedirects(self.client.get(reverse("forum:exam-list")), library)  # 都還沒有題目：第一科
        self.assertEqual(self.client.get(reverse("forum:exam-kind", args=["nope"])).status_code, 404)
        self.assertEqual(self.client.get(reverse("forum:library", args=["cap", "體育"])).status_code, 404)
        self.assertContains(self.client.get(self.url), "這一科的題目還在整理")
        self.add()
        self.assertRedirects(self.client.get(reverse("forum:exam-list")), self.url)  # 有題目的科目優先
        old = self.client.get(reverse("forum:exam", args=[self.exam.id]))  # 舊網址
        self.assertRedirects(old, self.exam.library_url, status_code=301)

    def test_exam_question_is_in_library_only(self):
        question = self.add()
        detail = reverse("forum:detail", args=[question.id])
        self.assertContains(self.client.get(self.url), detail)
        self.assertNotContains(self.client.get(reverse("forum:list")), question.title)
        self.assertContains(self.client.get(reverse("forum:list"), {"q": "數學A"}), question.title)
        self.assertContains(self.client.get("/sitemap.xml"), self.url)

    def test_site_has_no_way_to_add_exam_questions(self):
        """考題只能從後台放；前台連管理員也沒有新增或匯入。"""
        for who in ("asker", "boss"):
            login_as(self.client, who)
            page = self.client.get(self.url)
            self.assertNotContains(page, 'type="file"')
            for path in ("new", "bulk", "folder"):
                self.assertEqual(self.client.post(f"/forum/exam/{self.exam.id}/{path}/", {"number": 5, "body": "x"}).status_code, 404)

    def test_previous_next_and_only_admin_deletes(self):
        for number in (3, 5, 9):
            self.add(number=number)
        login_as(self.client, "boss")
        middle = Question.objects.get(number=5)
        page = self.client.get(reverse("forum:detail", args=[middle.id]))
        self.assertEqual((page.context["previous"].number, page.context["next"].number), (3, 9))
        self.assertNotContains(page, "刪除題目")
        self.assertEqual(self.client.post(reverse("forum:delete", args=[middle.id])).status_code, 404)

    def test_screenshots_from_admin(self):
        self.add(number=2)
        url = reverse("admin:forum_gsatexam_screenshots", args=[self.exam.id])
        names = ("1.png", "2.png", "第12題.png", "99.png", "螢幕擷取畫面 2026-12-30.png")
        login_as(self.client, "asker")
        self.assertEqual(self.client.post(url, {"images": [make_image("1.png")]}).status_code, 302)
        self.assertEqual(self.exam.questions.count(), 1)
        login_as(self.client, "boss")
        self.assertContains(self.client.get(url), "115 學測 數學A")
        self.assertContains(self.client.post(url, {}), "請先選擇截圖")
        response = self.client.post(url, {"images": [make_image(n) for n in names]}, follow=True)
        self.assertEqual(sorted(self.exam.questions.values_list("number", flat=True)), [1, 2, 12])
        self.assertContains(response, "第 1、12 題")
        self.assertContains(response, "第 2 題已經有了")
        self.assertEqual(self.client.get(reverse("admin:forum_exam_changelist")).status_code, 200)

    def test_newest_first(self):
        cabinets = dict(self.client.get(self.url).context["cabinets"])
        self.assertEqual([kind.label for kind in cabinets], ["會考", "學測", "分科測驗"])
        gsat = {d["subject"]: d["exams"] for d in cabinets["gsat"]}
        self.assertEqual(list(gsat)[:4], ["國綜", "國寫", "英文", "數學A"])
        self.assertEqual([e.year for e in gsat["數學A"]], [115, 114, 113, 112, 111])
        ast = {d["subject"]: d["exams"] for d in cabinets["ast"]}
        self.assertEqual([e.year for e in ast["數學乙"]], [115, 114])
        for title in ("舊題目", "新題目"):
            Question.objects.create(author=self.asker, title=title, body="x")
        listed = self.client.get(reverse("forum:list")).context["page"].object_list
        self.assertEqual([q.title for q in listed], ["新題目", "舊題目"])


def text_file(name, body):
    return SimpleUploadedFile(name, body.encode("utf-8"), content_type="text/plain")


class FolderImportTests(TempMediaMixin, TestCase):
    """匯入整理好的題目資料夾：文字、圖片、音檔、官方答案。"""

    def setUp(self):
        super().setUp()
        self.math = Exam.objects.get(kind="cap", year=115, subject="數學")
        self.boss = get_user_model().objects.create_superuser(
            email="boss@test.tw", password="x", display_name="boss", phone="+886911111111",
        )
        make_user("asker")
        login_as(self.client, "boss")
        self.files = lambda: [
            text_file("01.txt", "求 $x<2$ 的 <u>最大</u> 值 <script>alert(1)</script>\n[圖片：01.png]\n(A) $1$\n(B) $2$"),
            make_image("01.png"),
            text_file("非選2.txt", "| 甲 | 乙 |\n|---|---|\n| 1 | 2 |"),
        ]

    def send(self, files, folder="115會考_數學_題目"):
        """不用指定考卷：依資料夾名稱放進對的科目和年度。"""
        url = reverse("admin:forum_capexam_import")
        return self.client.post(url, {"files": files, "folder": folder}, follow=True)

    def test_import_render_and_answer(self):
        self.assertContains(self.send(self.files()), "新增 2 題")
        first, last = Question.objects.order_by("number")
        self.assertEqual((first.number, last.number), (1, 27))
        self.assertEqual(last.title, "115 會考 數學 非選擇題第 2 題")
        self.assertEqual((first.official_answer, first.pass_rate), ("C", 83))
        self.assertEqual((last.official_answer, last.pass_rate), ("", None))
        self.client.logout()
        page = self.client.get(reverse("forum:detail", args=[first.id]))
        self.assertContains(page, "$x&lt;2$ 的 <u>最大</u> 值 &lt;script&gt;")
        self.assertContains(page, first.files.get().file.url)
        self.assertContains(page, "全國通過率 83%")
        self.assertContains(page, "看官方答案")
        self.assertContains(self.client.get(reverse("forum:detail", args=[last.id])), "<th>甲</th><th>乙</th>")

    def test_import_again_updates_and_keeps_answers_but_not_user_posts(self):
        self.send(self.files())
        question = Question.objects.get(number=1)
        old = question.files.get().file
        Answer.objects.create(question=question, author=self.boss, body="解法")
        Question.objects.create(exam=self.math, number=2, author=self.boss, title="使用者開的", body="原本的")
        with self.captureOnCommitCallbacks(execute=True):
            response = self.send([text_file("01.txt", "改過了"), text_file("02.txt", "官方題目")])
        self.assertContains(response, "更新 1 題")
        self.assertContains(response, "第 2 題已經有人開討論了")
        question.refresh_from_db()
        self.assertEqual((question.body, question.answers.count(), question.files.count()), ("改過了", 1, 0))
        self.assertFalse(old.storage.exists(old.name))
        self.assertEqual(Question.objects.get(number=2).body, "原本的")

    def test_problems_stop_everything(self):
        for files, folder, text in (
            (self.files(), "115學測_數學A_題目", "這裡是會考檔案櫃"),
            (self.files(), "110會考_數學_題目", "找不到 110 會考 數學"),
            (self.files(), "數學", "看不出是哪一份考卷"),
            (self.files()[:1], "115會考_數學_題目", "不在資料夾裡"),
            ([text_file("第一題.txt", "x")], "115會考_數學_題目", "看不出題號"),
            ([make_image("01.png")], "115會考_數學_題目", "沒有題目的文字檔"),
            ([text_file("01.txt", "[圖片：01.png]"), text_file("01.png", "not image")], "115會考_數學_題目", "無法讀取這張圖片"),
        ):
            self.assertContains(self.send(files, folder=folder), text)
        self.assertFalse(Question.objects.exists())

    def test_listening_audio(self):
        audio = SimpleUploadedFile("01.mp3", b"ID3" + b"0" * 50, content_type="audio/mpeg")
        self.send([text_file("01.txt", "[音檔：01.mp3]\n(A) a"), audio], "115會考_英語聽力_題目")
        page = self.client.get(reverse("forum:detail", args=[Question.objects.get().id]))
        self.assertContains(page, "<audio src=")

    def test_only_superuser(self):
        login_as(self.client, "asker")
        self.send(self.files())
        self.assertFalse(Question.objects.exists())


class AdminCabinetTests(TestCase):
    """後台：會考、學測、分科測驗三個檔案櫃，跟大家的問題分開。"""

    def setUp(self):
        self.boss = get_user_model().objects.create_superuser(
            email="boss@test.tw", password="x", display_name="boss", phone="+886911111111",
        )
        login_as(self.client, "boss")
        self.exam = Exam.objects.get(kind="cap", year=115, subject="數學")
        for number in (2, 1):
            Question.objects.create(exam=self.exam, number=number, author=self.boss, title=f"考題{number}", body="x")
        Question.objects.create(author=self.boss, title="一般提問", body="x")

    def test_three_cabinets_by_subject(self):
        index = self.client.get(reverse("admin:index"))
        for name in ("檔案櫃：會考", "檔案櫃：學測", "檔案櫃：分科測驗", "大家的問題"):
            self.assertContains(index, name)
        self.assertNotContains(index, "歷屆試題考卷")
        page = self.client.get(reverse("admin:forum_capexam_changelist"), {"subject": "數學"})
        self.assertEqual([d["subject"] for d in page.context["drawers"]][:2], ["國文", "英語閱讀"])
        self.assertContains(page, "2 / 27")
        self.assertContains(page, f"?source={self.exam.id}")
        for name in ("gsatexam", "astexam"):
            page = self.client.get(reverse(f"admin:forum_{name}_changelist"))
            self.assertNotContains(page, "英語閱讀")

    def test_question_list_separates_exams(self):
        url = reverse("admin:forum_question_changelist")
        titles = lambda **query: [q.title for q in self.client.get(url, query).context["cl"].result_list]
        self.assertEqual(titles(), ["一般提問"])
        self.assertEqual(titles(source=self.exam.id), ["考題1", "考題2"])
        self.assertEqual(len(titles(source="all")), 3)
        self.assertContains(self.client.get(url, {"source": self.exam.id}), "83%")

    def test_edit_and_add_stay_in_cabinet(self):
        change = reverse("admin:forum_capexam_change", args=[self.exam.id])
        data = {"kind": "cap", "year": 115, "subject": "數學", "order": 3, "question_count": 26}
        self.assertEqual(self.client.post(change, data).status_code, 302)
        self.exam.refresh_from_db()
        self.assertEqual(self.exam.question_count, 26)
        add = reverse("admin:forum_capexam_add")
        self.assertContains(self.client.post(add, data), "已經存在")
        self.assertContains(self.client.post(add, {**data, "kind": "gsat", "year": 116}), "errorlist")
        self.assertEqual(self.client.post(add, {**data, "year": 116}).status_code, 302)

    def test_members_cannot_open(self):
        make_user("asker")
        login_as(self.client, "asker")
        self.assertEqual(self.client.get(reverse("admin:forum_capexam_changelist")).status_code, 302)

    def test_answers_live_under_their_question(self):
        question = Question.objects.get(title="一般提問")
        kept, removed = (Answer.objects.create(question=question, author=self.boss, body=b) for b in ("好解法", "壞留言"))
        other = Question.objects.get(title="考題1")
        Answer.objects.create(question=other, author=self.boss, body="別題的留言")
        self.assertNotContains(self.client.get(reverse("admin:index")), "解題留言")
        listed = self.client.get(reverse("admin:forum_question_changelist")).context["cl"].result_list
        self.assertEqual(listed[0].answer_total, 2)
        url = reverse("admin:forum_question_change", args=[question.id])
        page = self.client.get(url)
        self.assertContains(page, "好解法")
        self.assertNotContains(page, "別題的留言")
        self.client.post(url, {
            "title": question.title, "subject": "", "exam": "", "number": "", "body": "x",
            "answers-TOTAL_FORMS": 2, "answers-INITIAL_FORMS": 2,
            "answers-0-id": kept.id, "answers-0-question": question.id,
            "answers-1-id": removed.id, "answers-1-question": question.id, "answers-1-DELETE": "on",
        })
        self.assertEqual(list(question.answers.all()), [kept])
        Report.objects.create(reporter=self.boss, answer=kept)
        self.assertContains(self.client.get(reverse("admin:forum_report_changelist")), url)


class LibraryTests(TestCase):
    """題庫頁：左邊科目、上面篩選、下面直接看題目；作答紀錄。"""

    def setUp(self):
        self.author = make_user("author")
        self.student = make_user("student")
        self.exam = Exam.objects.get(kind="cap", year=115, subject="國文")
        story = "請閱讀以下短文，並回答2～3題：\n\n從前有一座山。\n\n"
        bodies = {
            1: "下列何者正確？\n(A) 甲\n(B) 乙",
            2: story + "山在哪裡？\n(A) 甲\n(B) 乙",
            3: story + "誰在山上？\n(A) 甲\n(B) 乙",
        }
        self.questions = {n: self.make(self.exam, n, body) for n, body in bodies.items()}
        self.url = reverse("forum:library", args=["cap", "國文"])

    def make(self, exam, number, body):
        return Question.objects.create(
            exam=exam, number=number, author=self.author, title=f"{exam} {number}", body=body, is_formatted=True,
        )

    def numbers(self, **query):
        return [q.number for q in self.client.get(self.url, query).context["page"].object_list]

    def test_reads_questions_directly_and_filters(self):
        page = self.client.get(self.url)
        self.assertContains(page, "山在哪裡？")
        self.assertContains(page, "從前有一座山。", count=1)  # 題組的文章只出現一次
        self.assertContains(page, "exam-divider", count=1)
        # 手機的科目選單：一進來打開，篩選後才收起來
        self.assertNotContains(page, "data-folded")
        self.assertContains(self.client.get(self.url, {"type": "group"}), "data-folded")
        self.assertEqual(self.numbers(type="group"), [2, 3])
        self.assertEqual(self.numbers(type="single", year=115), [1])
        self.assertEqual(self.numbers(year="999", type="x", page="x"), [1, 2, 3])
        self.assertEqual(self.numbers(status="new"), [1, 2, 3])
        self.assertContains(page, "記錄答對、答錯")

    def answer(self, question, headers=None, **data):
        headers = {"accept": "application/json"} if headers is None else headers
        return self.client.post(reverse("forum:practice", args=[question.id]), data, headers=headers)

    def test_guest_must_log_in(self):
        one = self.questions[1]
        page = self.client.get(self.url, {"year": 115}).content.decode()
        self.assertNotIn("data-answer", page)
        back = urlencode({"next": f"{self.url}?year=115#q{one.id}"})  # 登入後回到同一頁的同一題
        self.assertIn(f"{reverse('account_login')}?{back}", page)
        response = self.answer(one, choice="A")
        self.assertEqual(response.status_code, 401)
        self.assertIn(reverse("account_login"), response.json()["login"])
        self.assertIn(reverse("account_login"), self.answer(one, headers={}, choice="A")["Location"])
        self.assertFalse(Practice.objects.exists())

    def test_answer_in_list_and_records_every_time(self):
        choices = "\n(C) 丙\n(D) 丁"
        for question in self.questions.values():
            Question.objects.filter(id=question.id).update(body=question.body + choices)
        one, two = Question.objects.filter(number__in=(1, 2)).order_by("number")
        login_as(self.client, "student")
        self.assertContains(self.client.get(self.url), "data-answer")
        self.assertEqual(self.answer(one, choice="Z").status_code, 400)
        self.assertEqual(self.answer(one, choice=one.official_answer).json(), {"correct": True, "message": "答對了！"})
        wrong = next(c for c in "ABCD" if c != two.official_answer)
        response = self.answer(two, choice=wrong).json()
        self.assertFalse(response["correct"])
        self.assertRegex(response["message"], r"^(不到 1|\d+)% 考生也做了同樣的選擇")
        # 同一次裡再選：只對答案，不另外記，這次仍然算答錯
        self.assertTrue(self.answer(two, choice=two.official_answer, again="1").json()["correct"])
        self.assertEqual(Practice.objects.count(), 2)
        self.assertEqual(self.numbers(status="wrong"), [2])
        self.assertEqual(self.numbers(status="new"), [3])
        # 下一次重做：另外記一筆，篩選看最近一次
        self.answer(two, headers={}, choice=two.official_answer)
        self.assertEqual(two.practices.count(), 2)
        self.assertEqual(self.numbers(status="wrong"), [])
        self.assertEqual(self.numbers(status="done"), [1, 2])
        self.assertContains(self.client.get(self.url), "做過 2 次，上次答對")

    def test_special_scoring(self):
        exam = Exam.objects.get(kind="cap", year=112, subject="英語閱讀")
        free = self.make(exam, 1, "Look.\n(A) a\n(B) b\n(C) c\n(D) d")
        login_as(self.client, "student")
        self.assertEqual(self.answer(free, choice="B").json(), {"correct": True, "message": "答對了！"})
        self.assertEqual(self.answer(free, choice="A").json(), {"correct": True, "message": "這題官方一律給分，正確答案是 B。"})
        page = self.client.get(reverse("forum:library", args=["cap", "英語閱讀"]))
        self.assertContains(page, "官方一律給分")
        self.assertNotContains(page, "通過率 ")
        self.assertEqual(self.make(exam, 2, "x").scoring_note, "")
        math = Exam.objects.get(kind="cap", year=115, subject="數學")
        self.assertEqual(self.make(math, 25, "x").scoring_note, "")
        self.assertIn("0 到 3 級分", self.make(math, 26, "x").scoring_note)

    def test_extras(self):
        exam = lambda subject: Exam.objects.get(kind="cap", year=115, subject=subject)
        page = lambda question: self.client.get(reverse("forum:detail", args=[question.id]))
        listening = self.make(exam("英語聽力"), 1, "選出圖片\n(A) a\n(B) b\n(C) c")
        response = page(listening)
        self.assertContains(response, "sailing his boat")
        body = response.content.decode()
        self.assertLess(body.index("看逐字稿"), body.index("看官方答案"))
        self.assertContains(page(self.make(exam("數學"), 26, "跑步")), r"最早從第 $17$ 週的星期四開始")
        self.assertContains(page(self.make(exam("數學"), 27, "沙發")), r"$30+120\sqrt{3}$ 公分")
        writing = self.make(exam("寫作"), 1, "寫一篇文章")
        response = page(writing)
        for level in range(1, 7):
            self.assertContains(response, f"看官方公布的 {level} 級分範文")
        login_as(self.client, "student")
        self.assertContains(page(writing), "我練過這題了")
        self.client.post(reverse("forum:practice", args=[writing.id]))
        self.assertIsNone(Practice.objects.get().is_correct)
        self.assertNotContains(page(self.questions[1]), "級分範文")


class CeecAnswerTests(TestCase):
    """學測、分科：數字選項、多選題、選填題、官方評分原則。"""

    def setUp(self):
        self.author = make_user("author")
        make_user("student")
        self.exam = Exam.objects.get(kind="gsat", year=115, subject="數學A")

    def make(self, number, body, exam=None):
        exam = exam or self.exam
        return Question.objects.create(
            exam=exam, number=number, author=self.author, title=f"{exam} {number}", body=body, is_formatted=True,
        )

    def answer(self, question, *values):
        url = reverse("forum:practice", args=[question.id])
        response = self.client.post(url, {"choice": values}, headers={"accept": "application/json"})
        return response.json() if response.status_code == 200 else response.status_code

    def test_every_answer_fits_its_kind(self):
        for kind, years in _ceec().items():
            for year, subjects in years.items():
                for subject, facts in subjects.items():
                    self.assertTrue(facts["scoring"].startswith("https://www.ceec.edu.tw/files/"))
                    exam = Exam.objects.get(kind=kind, year=year, subject=subject)
                    self.assertEqual(exam.question_count, facts["count"])
                    for number, answer in facts["answers"].items():
                        if isinstance(answer, str) and len(answer) > 1 and subject != "生物":
                            self.assertIn(int(number), facts["multi"], f"{exam} {number}")

    def test_single_multi_and_fill(self):
        options = "\n".join(f"({n}) 選項{n}" for n in range(1, 6))
        single, multi = self.make(1, "期望值\n" + options), self.make(7, "象限\n" + options)
        fill = self.make(13, r"機率為 $\dfrac{\boxed{13}}{2}$。")
        self.assertEqual([q.answer_kind for q in (single, multi, fill)], ["choice", "multi", "fill"])
        guest = self.client.get(reverse("forum:library", args=["gsat", "數學A"]))
        self.assertContains(guest, "登入後作答")
        self.assertNotContains(guest, "data-answer")
        login_as(self.client, "student")
        page = self.client.get(reverse("forum:library", args=["gsat", "數學A"]))
        for text in ("選填題", "多選題", 'data-answer="fill"', "13-3", "(3)、(4)", "13-1 填 9"):
            self.assertContains(page, text)
        self.assertTrue(self.answer(single, "2")["correct"])
        self.assertEqual(self.answer(single, "1", "2"), 400)
        self.assertEqual(self.answer(multi, "3")["message"], "有 1 個選項判斷錯了，再選一次看看。")
        self.assertTrue(self.answer(multi, "4", "3")["correct"])
        self.assertEqual(self.answer(multi), 400)
        self.assertTrue(self.answer(fill, "9", "1", "0")["correct"])
        self.assertFalse(self.answer(fill, "9", "1", "−")["correct"])
        self.assertEqual(self.answer(fill, "9", "1"), 400)
        self.assertEqual(self.answer(fill, "9", "1", "x"), 400)
        self.assertEqual(Practice.objects.filter(question=fill).last().choice, "91-")
        filtered = self.client.get(reverse("forum:library", args=["gsat", "數學A"]), {"type": "fill"})
        self.assertEqual([q.number for q in filtered.context["page"].object_list], [13])

    def test_open_questions_link_to_official_scoring(self):
        question = self.make(19, "18-20題為題組\n\n有一平行六面體\n\n(1) 求平面方程式。\n(2) 求體積。")
        self.assertEqual((question.answer_kind, question.choices, question.is_group), ("", [], True))
        page = self.client.get(reverse("forum:detail", args=[question.id]))
        self.assertContains(page, "看官方評分原則和參考答案")
        self.assertContains(page, "<p>(1) 求平面方程式。</p>")
        writing = self.make(1, "寫一篇文章", Exam.objects.get(kind="gsat", year=115, subject="國寫"))
        self.assertContains(self.client.get(reverse("forum:detail", args=[writing.id])), "這題滿分 25 分")

    def test_no_answer_question_and_biology(self):
        letters = lambda text: "題目\n" + "\n".join(f"({c}) {c}" for c in text)
        login_as(self.client, "student")
        free = self.make(14, letters("ABCD"), Exam.objects.get(kind="ast", year=114, subject="歷史"))
        self.assertEqual(self.answer(free, "A"), {"correct": True, "message": "這題官方一律給分。"})
        biology = Exam.objects.get(kind="ast", year=115, subject="生物")
        self.assertEqual(self.make(1, letters("ABCD"), biology).answer_kind, "choice")
        self.assertEqual(self.make(28, letters("ABCDE"), biology).answer_kind, "multi")

    def test_math_in_comments(self):
        question = Question.objects.create(author=self.author, title="分數", body=r"求 \(\frac{1}{2}\) 的平方，賞 $100 和 $50")
        listed = self.client.get(reverse("forum:list"))
        self.assertContains(listed, "求 ［數學式］ 的平方")
        login_as(self.client, "student")
        page = self.client.get(reverse("forum:detail", args=[question.id]))
        self.assertContains(page, "data-user-math")
        self.assertContains(page, "data-math-input")
        self.assertContains(page, r"\(\frac{1}{2}\) 的平方，賞 $100 和 $50")
