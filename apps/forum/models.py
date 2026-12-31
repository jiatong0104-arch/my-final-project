from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.urls import reverse

from apps.core.uploads import RandomName
from apps.tutors.models import Subject

from . import exam_layout
from .exam_data import (
    OPEN_ENDED,
    answer_and_rate,
    ceec_exam,
    choice_rate,
    is_free_point,
    scoring_note,
    scoring_url,
    solution,
    transcript,
    writing_levels,
)


class Entry(models.Model):
    """題目和解答共用的欄位：文字、圖片至少要有一個（在表單檢查）。"""

    body = models.TextField(max_length=5000, blank=True, verbose_name="內容")
    image = models.ImageField(upload_to=RandomName("forum"), blank=True, verbose_name="圖片")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="發布時間")

    class Meta:
        abstract = True


class Exam(models.Model):
    """歷屆試題的一份考卷，例如「115 學測 數學A」。題目就是討論區的 Question，用 exam + number 對應。"""

    class Kind(models.TextChoices):
        CAP = "cap", "會考"
        GSAT = "gsat", "學測"
        AST = "ast", "分科測驗"

    # 官方公布試題的頁面
    OFFICIAL_URLS = {
        "cap": "https://cap.rcpet.edu.tw/",
        "gsat": "https://www.ceec.edu.tw/xmfile?xsmsid=0J052424829869345634",
        "ast": "https://www.ceec.edu.tw/xmfile?xsmsid=0J052427633128416650",
    }

    kind = models.CharField(max_length=10, choices=Kind.choices, verbose_name="考試")
    year = models.PositiveSmallIntegerField(verbose_name="年度", help_text="民國年，例如 115。")
    subject = models.CharField(max_length=20, verbose_name="科目")
    order = models.PositiveSmallIntegerField(default=0, verbose_name="科目排序")
    question_count = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(100)],
        verbose_name="總題數", help_text="填了就會顯示每一題的格子，還沒放的題目也能點進去新增。",
    )

    class Meta:
        verbose_name = "歷屆試題考卷"
        verbose_name_plural = "歷屆試題考卷"
        ordering = ("kind", "-year", "order", "id")
        constraints = [
            models.UniqueConstraint(fields=("kind", "year", "subject"), name="one_exam_per_subject_year"),
        ]

    def __str__(self):
        return f"{self.year} {self.get_kind_display()} {self.subject}"

    @property
    def max_number(self):
        return self.question_count or 100

    def number_label(self, number):
        """題號的顯示方式：一般是數字，數學最後兩題非選擇題是「非選 1」「非選 2」。"""
        open_ended = OPEN_ENDED.get((self.kind, self.subject), 0)
        first = (self.question_count or 0) - open_ended + 1
        if open_ended and self.question_count and number >= first:
            return f"非選 {number - first + 1}"
        return str(number)

    @property
    def official_url(self):
        return self.OFFICIAL_URLS[self.kind]

    @property
    def library_url(self):
        """題庫裡這份考卷的位置：科目頁，並選好年度。"""
        return f"{reverse('forum:library', args=[self.kind, self.subject])}?year={self.year}"

    @property
    def source(self):
        owner = "國中教育會考（臺師大心測中心）" if self.kind == self.Kind.CAP else "大學入學考試中心"
        return f"{owner}，{self}"


class CapExam(Exam):
    """後台用的檔案櫃：跟 Exam 是同一張資料表，只是在後台依考試分成三個入口。"""

    class Meta:
        proxy = True
        verbose_name = "會考考卷"
        verbose_name_plural = "檔案櫃：會考"


class GsatExam(Exam):
    class Meta:
        proxy = True
        verbose_name = "學測考卷"
        verbose_name_plural = "檔案櫃：學測"


class AstExam(Exam):
    class Meta:
        proxy = True
        verbose_name = "分科測驗考卷"
        verbose_name_plural = "檔案櫃：分科測驗"


class Question(Entry):
    """討論區的一道題目。所有人都能看，登入後可以發問和解題。"""

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="questions", verbose_name="發問者",
    )
    title = models.CharField(max_length=80, verbose_name="標題")
    subject = models.ForeignKey(
        Subject, on_delete=models.SET_NULL, null=True, blank=True, related_name="questions", verbose_name="科目",
    )
    # 歷屆試題才有：哪一份考卷的第幾題
    exam = models.ForeignKey(
        Exam, on_delete=models.PROTECT, null=True, blank=True, related_name="questions", verbose_name="歷屆試題",
    )
    number = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="題號")
    # 匯入的歷屆試題：內容有數學式（LaTeX）、表格和圖片標記，要用 exam_text 顯示
    is_formatted = models.BooleanField(default=False, editable=False, verbose_name="匯入的試題")
    is_anonymous = models.BooleanField(default=False, verbose_name="匿名發問")

    class Meta:
        verbose_name = "題目"
        verbose_name_plural = "大家的問題"
        ordering = ("-created_at", "-id")
        constraints = [
            # 同一題只開一個討論，大家的解法才會集中在一起
            models.UniqueConstraint(fields=("exam", "number"), name="one_question_per_exam_number"),
        ]

    def __str__(self):
        return self.title

    @property
    def number_label(self):
        return self.exam.number_label(self.number) if self.exam else ""

    @property
    def official_answer(self):
        return answer_and_rate(self.exam.kind, self.exam.year, self.exam.subject, self.number)[0] if self.exam else ""

    @property
    def pass_rate(self):
        return answer_and_rate(self.exam.kind, self.exam.year, self.exam.subject, self.number)[1] if self.exam else None

    @property
    def transcript(self):
        return transcript(self.exam.kind, self.exam.year, self.exam.subject, self.number) if self.exam else ""

    @property
    def solution(self):
        if not self.exam:
            return ""
        label = self.number_label.replace(" ", "")
        return solution(f"{self.exam.year}{self.exam.get_kind_display()}_{self.exam.subject}_{label}")

    @property
    def scoring_note(self):
        return scoring_note(self.exam.kind, self.exam.year, self.exam.subject, self.number) if self.exam else ""

    @property
    def answer_kind(self):
        """作答方式：choice 單選、multi 多選、fill 選填；不能對答案就是空字串。"""
        if not (self.exam and self.is_formatted):
            return ""
        key = (self.exam.kind, self.exam.year, self.exam.subject)
        if isinstance(self.official_answer, list):
            return "fill"
        if not self.choices or not (self.official_answer or is_free_point(*key, self.number)):
            return ""
        # 分科生物的單選有 4 個選項、多選有 5 個，題目上沒有另外標
        by_count = key[0] == "ast" and key[2] == "生物" and len(self.choices) == 5
        return "multi" if by_count or self.number in ceec_exam(*key).get("multi", []) else "choice"

    @property
    def can_answer(self):
        return bool(self.answer_kind)

    @property
    def blanks(self):
        """選填題每一格的編號，例如 ["13-1", "13-2"]。"""
        return [f"{self.number}-{i}" for i in range(1, len(self.official_answer) + 1)] if self.answer_kind == "fill" else []

    @property
    def answer_text(self):
        """看官方答案時顯示的文字。"""
        answer = self.official_answer
        if isinstance(answer, list):
            return "、".join(f"{blank} 填 {value.replace('-', '−')}" for blank, value in zip(self.blanks, answer))
        return "、".join(f"({letter})" for letter in answer) if len(answer) > 1 or answer.isdigit() else answer

    @property
    def scoring_url(self):
        """學測、分科的非選擇題：官方評分原則（含參考答案）。"""
        if not self.exam or self.official_answer or not self.is_formatted:
            return ""
        return scoring_url(self.exam.kind, self.exam.year, self.exam.subject)

    def check_answer(self, values):
        """values 是送出的選項或每一格的內容，回傳（要記下來的答案, 對不對, 要顯示的話）；格式不對就回傳 None。"""
        kind = self.answer_kind
        if kind == "fill":
            values = [value.replace("−", "-") for value in values]
            if len(values) != len(self.blanks) or any(value not in [*"0123456789", "-", "±"] for value in values):
                return None
            correct = values == self.official_answer
            return "".join(values), correct, "答對了！" if correct else "答錯了，再填一次看看。"
        chosen = sorted(set(values))
        if not chosen or any(value not in self.choices for value in chosen) or (kind == "choice" and len(chosen) > 1):
            return None
        if kind == "choice":
            return chosen[0], *self.check_choice(chosen[0])
        wrong = len(set(chosen) ^ set(self.official_answer))
        message = f"有 {wrong} 個選項判斷錯了，再選一次看看。" if wrong else "全部答對了！"
        return "".join(chosen), not wrong, message

    def check_choice(self, letter):
        """對答案，回傳（對不對, 要顯示的話）。"""
        key = (self.exam.kind, self.exam.year, self.exam.subject, self.number)
        if letter == self.official_answer:
            return True, "答對了！"
        if is_free_point(*key):
            return True, "這題官方一律給分" + (f"，正確答案是 {self.official_answer}。" if self.official_answer else "。")
        rate = choice_rate(*key, letter)
        if rate is None:
            return False, "答錯了，再選一次看看。"
        share = "不到 1" if rate < 1 else f"{rate:.0f}"
        return False, f"{share}% 考生也做了同樣的選擇，再選一次看看。"

    @property
    def writing_levels(self):
        return writing_levels(self.exam.kind, self.exam.year, self.exam.subject) if self.exam else []

    @property
    def level(self):
        """依全國通過率分難度；沒有通過率就是空字串。"""
        rate = self.pass_rate
        return "" if rate is None else "easy" if rate >= 70 else "medium" if rate >= 45 else "hard"

    @property
    def is_group(self):
        return bool(exam_layout.group_header(self.body))

    @property
    def types(self):
        """題型，可以不只一種（題組裡的多選題）：single 單題、group 題組、multi 多選、fill 選填、open 非選擇題。"""
        types = {"group"} if self.is_group else set()
        if self.answer_kind in ("multi", "fill"):
            types.add(self.answer_kind)
        elif self.is_formatted and not self.choices:
            types.add("open")
        return types or {"single"}

    @property
    def numeric_options(self):
        """選項是 (1)(2)(3) 的題目（學測、分科的數學）。"""
        return isinstance(self.official_answer, str) and self.official_answer.isdigit()

    @property
    def choices(self):
        """選項代號，例如 ["A", "B", "C", "D"]；不是選擇題就是空的。"""
        return exam_layout.choices(self.body, self.numeric_options) if self.is_formatted else []

    @property
    def public_name(self):
        """網站上顯示的名字；匿名時只有後台看得到是誰。"""
        return "匿名" if self.is_anonymous else self.author.display_name


class QuestionFile(models.Model):
    """匯入的試題附的圖片或聽力音檔；題目文字用 [圖片：檔名]、[音檔：檔名] 標出位置。"""

    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="files", verbose_name="題目")
    name = models.CharField(max_length=60, verbose_name="檔名")
    file = models.FileField(upload_to=RandomName("forum/exams"), verbose_name="檔案")

    class Meta:
        verbose_name = "試題附檔"
        verbose_name_plural = "試題附檔"
        constraints = [models.UniqueConstraint(fields=("question", "name"), name="one_file_per_name")]

    def __str__(self):
        return self.name


class Answer(Entry):
    """題目下面的留言、解題。"""

    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="answers", verbose_name="題目")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="answers", verbose_name="留言者",
    )

    class Meta:
        verbose_name = "解題留言"
        verbose_name_plural = "解題留言"
        ordering = ("created_at", "id")

    def __str__(self):
        return self.body[:20] or "（圖片）"

    @property
    def is_anonymous(self):
        """匿名發問的人在自己的題目下留言也要匿名，否則一回覆就知道是誰。"""
        return self.question.is_anonymous and self.author_id == self.question.author_id

    @property
    def public_name(self):
        return "匿名（發問者）" if self.is_anonymous else self.author.display_name


class Practice(models.Model):
    """登入的人練習歷屆試題的紀錄：每做一次記一筆，同一次裡答錯再選，只記第一次選的。"""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="practices", verbose_name="使用者")
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="practices", verbose_name="題目")
    choice = models.CharField(max_length=20, blank=True, verbose_name="作答內容")
    # 非選擇題、寫作沒辦法對答案，只記錄練過了
    is_correct = models.BooleanField(null=True, verbose_name="答對")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="練習時間")

    class Meta:
        verbose_name = "練習紀錄"
        verbose_name_plural = "練習紀錄"
        ordering = ("created_at", "id")

    def __str__(self):
        return f"{self.user} {self.question}"


class Report(models.Model):
    """使用者檢舉的題目或留言（二選一）。同一個人對同一則只能檢舉一次。"""

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="forum_reports", verbose_name="檢舉人",
    )
    question = models.ForeignKey(
        Question, on_delete=models.CASCADE, null=True, blank=True, related_name="reports", verbose_name="題目",
    )
    answer = models.ForeignKey(
        Answer, on_delete=models.CASCADE, null=True, blank=True, related_name="reports", verbose_name="留言",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="檢舉時間")

    class Meta:
        verbose_name = "檢舉"
        verbose_name_plural = "檢舉"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(fields=("reporter", "question"), name="one_report_per_question"),
            models.UniqueConstraint(fields=("reporter", "answer"), name="one_report_per_answer"),
        ]

    def __str__(self):
        return f"{self.reporter} 檢舉「{self.question or self.answer}」"


@receiver(post_delete, sender=Question)
@receiver(post_delete, sender=Answer)
def delete_image(sender, instance, **kwargs):
    if instance.image:
        instance.image.delete(save=False)


@receiver(post_delete, sender=QuestionFile)
def delete_file(sender, instance, **kwargs):
    # 等資料庫確定存好才刪檔案：中途失敗時舊圖還在，也不會在刪檔時鎖住資料庫
    transaction.on_commit(lambda: instance.file.delete(save=False))
