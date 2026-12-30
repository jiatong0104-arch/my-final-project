from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver

from apps.accounts.models import StudentProfile
from apps.core.uploads import RandomName, get_private_storage
from apps.tutors.models import City, District, Subject, TutorProfile


class MatchRequest(models.Model):
    """學生送給老師的家教邀請。一位老師可以收到很多筆（多對一）。"""

    class Status(models.TextChoices):
        PENDING = "pending", "等待回覆"
        ACCEPTED = "accepted", "已接受"
        REJECTED = "rejected", "已婉拒"
        CANCELLED = "cancelled", "已取消"

    class DeclineReason(models.TextChoices):
        TIME = "time", "時間無法配合"
        PLACE = "place", "地點或上課方式不方便"
        FEE = "fee", "費用想再討論"
        SUBJECT = "subject", "科目或程度不太適合"
        FULL = "full", "目前沒有名額了"
        PRIVATE = "private", "不方便說明"
        OTHER = "other", "其他（請填寫）"

    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="sent_requests",
        verbose_name="學生",
    )
    tutor = models.ForeignKey(
        TutorProfile,
        on_delete=models.CASCADE,
        related_name="received_requests",
        verbose_name="老師",
    )
    subject = models.ForeignKey(
        Subject,
        on_delete=models.PROTECT,
        related_name="match_requests",
        verbose_name="想上的科目",
    )
    message = models.TextField(
        verbose_name="給老師的話",
        help_text="簡單說明你的程度、目標，或想加強的地方。",
    )
    preferred_schedule = models.CharField(
        max_length=100,
        verbose_name="希望上課時段",
        help_text="例如：每週二、四晚上 7 點後",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        verbose_name="狀態",
    )
    tutor_reply = models.TextField(blank=True, verbose_name="老師回覆")
    decline_reason = models.CharField(
        max_length=20, choices=DeclineReason.choices, blank=True, verbose_name="婉拒原因",
    )
    # 「已上第一堂課」雙方確認：2026-12-25 和評價系統一起停用，欄位與舊資料先保留
    student_lesson_confirmed_at = models.DateTimeField(null=True, blank=True, verbose_name="學生確認已上課")
    tutor_lesson_confirmed_at = models.DateTimeField(null=True, blank=True, verbose_name="老師確認已上課")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="送出時間")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新時間")

    class Meta:
        verbose_name = "媒合邀請"
        verbose_name_plural = "媒合邀請"
        ordering = ("-created_at",)
        constraints = [
            # 同一位學生對同一位老師，同時間只能有一筆「等待回覆」的邀請
            models.UniqueConstraint(
                fields=("student", "tutor"),
                condition=models.Q(status="pending"),
                name="one_pending_request_per_pair",
            ),
        ]

    def __str__(self):
        return f"{self.student} → {self.tutor}｜{self.subject}"

    @property
    def student_name(self):
        return self.student.display_name

    @property
    def is_pending(self):
        return self.status == self.Status.PENDING

    @property
    def is_accepted(self):
        return self.status == self.Status.ACCEPTED

    @property
    def decline_display(self):
        """給學生看的婉拒原因；「其他」寫在老師回覆裡，「不方便說明」不顯示。"""
        if self.decline_reason in ("", self.DeclineReason.OTHER, self.DeclineReason.PRIVATE):
            return ""
        return self.get_decline_reason_display()

    @property
    def lesson_confirmed(self):
        """雙方都確認上過第一堂課了嗎？"""
        return bool(self.student_lesson_confirmed_at and self.tutor_lesson_confirmed_at)

    @property
    def matched_subjects(self):
        """這筆媒合談的科目：從案件成立的可能有好幾科，直接邀請的只有一科。"""
        application = getattr(self, "case_application", None)
        others = application.case.all_subjects if application else []
        return [self.subject, *[s for s in others if s.pk != self.subject_id]]

    @property
    def subjects_label(self):
        return "、".join(str(subject) for subject in self.matched_subjects)

    def is_participant(self, user):
        return user.id in (self.student_id, self.tutor.user_id)

    def other_party_name(self, user):
        """聊天室標題：對學生顯示老師名字，對老師顯示學生名字。"""
        return self.tutor.display_name if user.id == self.student_id else self.student_name


class Review(models.Model):
    """評價（2026-12-25 停用）：網站上已經沒有任何地方會用到，只保留資料表和舊資料，之後想恢復才救得回來。"""

    match_request = models.OneToOneField(
        MatchRequest,
        on_delete=models.CASCADE,
        related_name="review",
        verbose_name="媒合邀請",
    )
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)],
        verbose_name="評分",
    )
    comment = models.TextField(verbose_name="評語")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="評價時間")

    class Meta:
        verbose_name = "評價"
        verbose_name_plural = "評價"
        ordering = ("-created_at",)

    def __str__(self):
        return f"{self.match_request.tutor}｜{self.rating} 星"


class Message(models.Model):
    """聊天室訊息：媒合成功後，學生與老師在網站上對話。一筆媒合有很多則訊息（多對一）。"""

    match_request = models.ForeignKey(
        MatchRequest,
        on_delete=models.CASCADE,
        related_name="messages",
        verbose_name="媒合邀請",
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="sent_messages",
        verbose_name="傳送者",
    )
    body = models.TextField(max_length=2000, blank=True, verbose_name="內容")
    # 聊天圖片是私人對話內容：存在 private_media/，只能透過 ChatImageView（檢查是不是聊天的兩人）讀取
    image = models.ImageField(
        upload_to=RandomName("chat"),
        storage=get_private_storage,
        blank=True,
        verbose_name="圖片",
    )
    is_read = models.BooleanField(default=False, verbose_name="已讀")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="傳送時間")

    class Meta:
        verbose_name = "聊天訊息"
        verbose_name_plural = "聊天訊息"
        ordering = ("created_at", "id")

    def __str__(self):
        return f"{self.sender}：{self.body[:20] or '（圖片）'}"

    def to_dict(self, viewer):
        """轉成 JSON 給聊天室的 JavaScript 使用。"""
        from django.utils import timezone

        local = timezone.localtime(self.created_at)
        from django.urls import reverse

        return {
            "id": self.id,
            "body": self.body,
            "image_url": reverse("matching:chat-image", args=[self.match_request_id, self.id]) if self.image else "",
            "mine": self.sender_id == viewer.id,
            "time": local.strftime("%H:%M"),
            "date": local.strftime("%Y-%m-%d"),
        }


class TrialLesson(models.Model):
    """正式試教確認：聊天中任一方發出試教邀請，對方同意後置頂在聊天室最上方。

    同一筆媒合同時只能有一筆「等待回覆」的邀請；同意、婉拒、取消後才能再發新的。
    每個動作也會在聊天室留一則訊息當作紀錄（對方的未讀數、輪詢都沿用原本的訊息流程）。
    """

    class Status(models.TextChoices):
        PENDING = "pending", "等待回覆"
        ACCEPTED = "accepted", "已確認"
        DECLINED = "declined", "已婉拒"
        CANCELLED = "cancelled", "已取消"

    class DeclineReason(models.TextChoices):
        TIME = "time", "時間無法配合"
        PLACE = "place", "地點或上課方式不方便"
        FEE = "fee", "費用想再討論"
        SUBJECT = "subject", "科目或程度不太適合"
        FULL = "full", "目前沒有名額了"
        FOUND = "found", "已經找到其他老師"
        THINKING = "thinking", "想再考慮一下"
        PRIVATE = "private", "不方便說明"
        OTHER = "other", "其他（請填寫）"

    # 老師和學生（家長）看到的婉拒原因不同
    TUTOR_DECLINE_REASONS = ("time", "place", "fee", "subject", "full", "private", "other")
    STUDENT_DECLINE_REASONS = ("time", "place", "fee", "found", "thinking", "private", "other")

    match_request = models.ForeignKey(
        MatchRequest,
        on_delete=models.CASCADE,
        related_name="trial_lessons",
        verbose_name="媒合",
    )
    proposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="proposed_trial_lessons",
        verbose_name="發起人",
    )
    subject = models.ForeignKey(
        Subject,
        on_delete=models.PROTECT,
        related_name="trial_lessons",
        verbose_name="上課學科",
    )
    scheduled_at = models.DateTimeField(verbose_name="試教時間")
    place = models.CharField(
        max_length=100,
        verbose_name="上課方式或地點",
        help_text="例如：線上（Google Meet）、大安捷運站附近咖啡廳",
    )
    fee = models.PositiveIntegerField(
        default=0,
        validators=[MaxValueValidator(10000)],
        verbose_name="試教費用",
        help_text="免費試教填 0",
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, verbose_name="狀態",
    )
    decline_reason = models.CharField(
        max_length=20, choices=DeclineReason.choices, blank=True, verbose_name="婉拒原因",
    )
    decline_note = models.CharField(max_length=200, blank=True, verbose_name="婉拒補充說明")
    responded_at = models.DateTimeField(null=True, blank=True, verbose_name="回覆時間")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="發起時間")

    class Meta:
        verbose_name = "試教確認"
        verbose_name_plural = "試教確認"
        ordering = ("-created_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=("match_request",),
                condition=models.Q(status="pending"),
                name="one_pending_trial_per_match",
                violation_error_message="已經有一筆試教邀請在等待回覆了。",
            ),
        ]

    def __str__(self):
        return f"{self.match_request}｜{self.summary}"

    @property
    def is_pending(self):
        return self.status == self.Status.PENDING

    @classmethod
    def decline_choices(cls, is_student):
        allowed = cls.STUDENT_DECLINE_REASONS if is_student else cls.TUTOR_DECLINE_REASONS
        return [(value, cls.DeclineReason(value).label) for value in allowed]

    @property
    def decline_lines(self):
        """聊天室訊息和通知信裡的婉拒原因；選「不方便說明」就不列原因。"""
        reason, note = self.decline_reason, self.decline_note
        if reason == self.DeclineReason.OTHER:
            return [f"原因：{note}"]
        lines = []
        if reason and reason != self.DeclineReason.PRIVATE:
            lines.append(f"原因：{self.get_decline_reason_display()}")
        if note:
            lines.append(f"補充：{note}")
        return lines

    @property
    def fee_display(self):
        return "免費" if self.fee == 0 else f"${self.fee:,}"

    @property
    def time_display(self):
        """例如：12 月 25 日（四）19:00"""
        from django.utils import timezone

        local = timezone.localtime(self.scheduled_at)
        weekday = "一二三四五六日"[local.weekday()]
        return f"{local.month} 月 {local.day} 日（{weekday}）{local:%H:%M}"

    @property
    def summary(self):
        return f"{self.time_display}｜{self.subject}｜{self.place}｜試教費 {self.fee_display}"


@receiver(post_delete, sender=Message)
def delete_message_image(sender, instance, **kwargs):
    if instance.image:
        instance.image.delete(save=False)


class StudentCase(models.Model):
    """學生刊登的家教案件：老師看到後可以應徵，學生再從應徵的老師裡挑選。

    一個案件可以挑好幾位老師（例如想先比較試教），每挑一位就成立一筆「已接受」的 MatchRequest，
    之後的聯絡方式、聊天室都沿用原本的媒合流程。案件由學生自己關閉。
    """

    class Status(models.TextChoices):
        OPEN = "open", "徵求中"
        CLOSED = "closed", "已關閉"

    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="cases",
        verbose_name="學生",
    )
    subject = models.ForeignKey(
        Subject,
        on_delete=models.PROTECT,
        related_name="cases",
        verbose_name="想上的科目",
    )
    # 一個案件可以找好幾科：subject 是第一科，其他科放這裡；要全部的科目用 all_subjects
    extra_subjects = models.ManyToManyField(
        Subject, blank=True, related_name="extra_cases", verbose_name="其他想上的科目",
    )
    learning_stage = models.CharField(
        max_length=20,
        choices=StudentProfile.LearningStage.choices,
        verbose_name="學習階段",
    )
    description = models.TextField(
        max_length=2000,
        verbose_name="需求說明",
        help_text="你的程度、想加強的地方、對老師的期待。",
    )
    preferred_schedule = models.CharField(
        max_length=100,
        verbose_name="希望上課時段",
        help_text="例如：每週二、四晚上 7 點後",
    )
    budget_min = models.PositiveIntegerField(
        validators=[MinValueValidator(100), MaxValueValidator(5000)],
        verbose_name="預算下限（每小時）",
    )
    budget_max = models.PositiveIntegerField(
        validators=[MinValueValidator(100), MaxValueValidator(5000)],
        verbose_name="預算上限（每小時）",
    )
    teaching_mode = models.CharField(
        max_length=20,
        choices=TutorProfile.TeachingMode.choices,
        default=TutorProfile.TeachingMode.BOTH,
        verbose_name="上課方式",
    )
    # 只上線上課時不用填地區
    city = models.CharField(
        max_length=20,
        choices=City.choices,
        blank=True,
        verbose_name="上課縣市",
    )
    district = models.ForeignKey(
        District, on_delete=models.SET_NULL, null=True, blank=True, related_name="cases", verbose_name="鄉鎮市區",
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.OPEN, verbose_name="狀態",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="刊登時間")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新時間")

    class Meta:
        verbose_name = "學生案件"
        verbose_name_plural = "學生案件"
        ordering = ("-created_at",)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(budget_min__lte=models.F("budget_max")),
                name="case_budget_min_not_above_max",
                violation_error_message="預算上限不能低於下限。",
            ),
        ]

    def __str__(self):
        return f"{self.student}｜{self.subject}"

    @property
    def all_subjects(self):
        return [self.subject, *self.extra_subjects.all()]

    @property
    def subjects_label(self):
        """例如：國中數學、國中英文"""
        return "、".join(str(subject) for subject in self.all_subjects)

    @property
    def is_open(self):
        return self.status == self.Status.OPEN

    @property
    def budget_display(self):
        if self.budget_min == self.budget_max:
            return f"${self.budget_min:,}"
        return f"${self.budget_min:,}–{self.budget_max:,}"

    @property
    def place_display(self):
        """例如：線上、台北市大安區（面授）、台北市（線上、面授皆可）"""
        if self.teaching_mode == TutorProfile.TeachingMode.ONLINE or not self.city:
            return self.get_teaching_mode_display()
        area = self.get_city_display() + (self.district.name if self.district else "")
        return f"{area}（{self.get_teaching_mode_display()}）"


class CaseApplication(models.Model):
    """老師應徵學生案件。同一位老師對同一個案件只能應徵一次。"""

    class Status(models.TextChoices):
        PENDING = "pending", "等待學生挑選"
        SELECTED = "selected", "已被選上"

    case = models.ForeignKey(
        StudentCase,
        on_delete=models.CASCADE,
        related_name="applications",
        verbose_name="案件",
    )
    tutor = models.ForeignKey(
        TutorProfile,
        on_delete=models.CASCADE,
        related_name="case_applications",
        verbose_name="老師",
    )
    message = models.TextField(
        max_length=1000,
        verbose_name="給學生的話",
        help_text="簡單介紹你會怎麼幫這位學生，例如教學方式、可以上課的時間。",
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, verbose_name="狀態",
    )
    # 學生選上這位老師時建立的媒合；聯絡方式、聊天室都掛在這筆媒合上
    match_request = models.OneToOneField(
        MatchRequest,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="case_application",
        verbose_name="成立的媒合",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="應徵時間")

    class Meta:
        verbose_name = "案件應徵"
        verbose_name_plural = "案件應徵"
        ordering = ("created_at", "id")
        constraints = [
            models.UniqueConstraint(fields=("case", "tutor"), name="one_application_per_tutor_per_case"),
        ]

    def __str__(self):
        return f"{self.tutor} → {self.case}"

    @property
    def is_selected(self):
        return self.status == self.Status.SELECTED


class ApplicationSupplement(models.Model):
    """老師應徵後、學生挑選前，補充給學生的留言。被選上時會一起放進聊天室。"""

    application = models.ForeignKey(
        CaseApplication, on_delete=models.CASCADE, related_name="supplements", verbose_name="應徵",
    )
    body = models.TextField(max_length=500, verbose_name="內容")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="傳送時間")

    class Meta:
        verbose_name = "應徵補充留言"
        verbose_name_plural = "應徵補充留言"
        ordering = ("created_at", "id")

    def __str__(self):
        return self.body[:20]


class Conversation(MatchRequest):
    """後台「對話紀錄」入口用的代理模型（不會多一張資料表）。"""

    class Meta:
        proxy = True
        verbose_name = "對話紀錄"
        verbose_name_plural = "對話紀錄"


class ConversationAccess(models.Model):
    """誰在什麼時候從後台打開了哪一段對話。自動記錄，後台不能修改或刪除。"""

    admin = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+", verbose_name="查看的管理員",
    )
    match_request = models.ForeignKey(
        MatchRequest, on_delete=models.SET_NULL, null=True, related_name="+", verbose_name="對話",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="查看時間")

    class Meta:
        verbose_name = "對話查看紀錄"
        verbose_name_plural = "對話查看紀錄"
        ordering = ("-created_at", "-id")

    def __str__(self):
        return f"{self.admin} 查看 {self.match_request}"
