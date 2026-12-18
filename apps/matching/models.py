from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver

from apps.accounts.models import StudentProfile
from apps.core.uploads import RandomName, get_private_storage
from apps.tutors.models import Subject, TutorProfile


class MatchRequest(models.Model):
    """學生送給老師的家教邀請。一位老師可以收到很多筆（多對一）。"""

    class Status(models.TextChoices):
        PENDING = "pending", "等待回覆"
        ACCEPTED = "accepted", "已接受"
        REJECTED = "rejected", "已婉拒"
        CANCELLED = "cancelled", "已取消"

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
    # 「已上第一堂課」雙方確認：兩邊都按了，學生才能評價（防止開分身灌水）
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
    def lesson_confirmed(self):
        """雙方都確認上過第一堂課了嗎？"""
        return bool(self.student_lesson_confirmed_at and self.tutor_lesson_confirmed_at)

    @property
    def can_review(self):
        return self.is_accepted and self.lesson_confirmed

    def is_participant(self, user):
        return user.id in (self.student_id, self.tutor.user_id)

    def other_party_name(self, user):
        """聊天室標題：對學生顯示老師名字，對老師顯示學生名字。"""
        return self.tutor.display_name if user.id == self.student_id else self.student_name


class Review(models.Model):
    """評價：只有「已接受」的媒合可以評價一次（一對一）。"""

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


@receiver(post_delete, sender=Message)
def delete_message_image(sender, instance, **kwargs):
    if instance.image:
        instance.image.delete(save=False)


class StudentCase(models.Model):
    """學生刊登的家教案件：老師看到後可以應徵，學生再從應徵的老師裡挑選。

    一個案件可以挑好幾位老師（例如想先比較試教），每挑一位就成立一筆「已接受」的 MatchRequest，
    之後的聯絡方式、聊天室、評價都沿用原本的媒合流程。案件由學生自己關閉。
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
        choices=TutorProfile.City.choices,
        blank=True,
        verbose_name="上課地區",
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
    def is_open(self):
        return self.status == self.Status.OPEN

    @property
    def budget_display(self):
        if self.budget_min == self.budget_max:
            return f"${self.budget_min:,}"
        return f"${self.budget_min:,}–{self.budget_max:,}"

    @property
    def place_display(self):
        """例如：線上、台北市 面授、台北市（線上、面授皆可）"""
        if self.teaching_mode == TutorProfile.TeachingMode.ONLINE or not self.city:
            return self.get_teaching_mode_display()
        return f"{self.get_city_display()}（{self.get_teaching_mode_display()}）"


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
    # 學生選上這位老師時建立的媒合；聯絡方式、聊天室、評價都掛在這筆媒合上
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
