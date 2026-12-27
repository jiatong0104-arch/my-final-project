from django.conf import settings
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver

from apps.core.uploads import RandomName
from apps.tutors.models import Subject


class Entry(models.Model):
    """題目和解答共用的欄位：文字、圖片至少要有一個（在表單檢查）。"""

    body = models.TextField(max_length=5000, blank=True, verbose_name="內容")
    image = models.ImageField(upload_to=RandomName("forum"), blank=True, verbose_name="圖片")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="發布時間")

    class Meta:
        abstract = True


class Question(Entry):
    """討論區的一道題目。所有人都能看，登入後可以發問和解題。"""

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="questions", verbose_name="發問者",
    )
    title = models.CharField(max_length=80, verbose_name="標題")
    subject = models.ForeignKey(
        Subject, on_delete=models.SET_NULL, null=True, blank=True, related_name="questions", verbose_name="科目",
    )
    is_solved = models.BooleanField(default=False, verbose_name="已解決")
    is_anonymous = models.BooleanField(default=False, verbose_name="匿名發問")

    class Meta:
        verbose_name = "題目"
        verbose_name_plural = "題目"
        ordering = ("-created_at", "-id")

    def __str__(self):
        return self.title

    @property
    def public_name(self):
        """網站上顯示的名字；匿名時只有後台看得到是誰。"""
        return "匿名" if self.is_anonymous else self.author.display_name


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
