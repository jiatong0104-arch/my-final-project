from django.contrib import admin
from django.db.models import Count
from django.utils.html import format_html

from .models import Answer, Exam, Question, Report


class EntryAdmin(admin.ModelAdmin):
    """討論區內容直接公開；不當內容在這裡刪除，圖片會一起刪掉。"""

    readonly_fields = ("author", "picture", "created_at")

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(report_total=Count("reports", distinct=True))

    @admin.display(description="檢舉數", ordering="report_total")
    def report_count(self, entry):
        return entry.report_total

    @admin.display(description="圖片預覽")
    def picture(self, entry):
        return format_html('<img src="{}" style="max-width:480px">', entry.image.url) if entry.image else "—"


@admin.register(Exam)
class ExamAdmin(admin.ModelAdmin):
    """歷屆試題的考卷；總題數可以直接在列表填。"""

    list_display = ("__str__", "kind", "year", "subject", "question_count")
    list_editable = ("question_count",)
    list_filter = ("kind", "year")
    list_per_page = 200


@admin.register(Question)
class QuestionAdmin(EntryAdmin):
    list_display = ("title", "author", "subject", "is_anonymous", "is_solved", "report_count", "created_at")
    list_filter = ("is_solved", ("exam", admin.EmptyFieldListFilter), "subject")
    list_select_related = ("author", "subject")
    search_fields = ("title", "body", "author__display_name", "author__email")
    fields = ("title", "author", "subject", "exam", "number", "body", "picture", "is_anonymous", "is_solved", "created_at")


@admin.register(Answer)
class AnswerAdmin(EntryAdmin):
    list_display = ("__str__", "question", "author", "report_count", "created_at")
    list_select_related = ("author", "question")
    search_fields = ("body", "question__title", "author__display_name", "author__email")
    readonly_fields = (*EntryAdmin.readonly_fields, "question")
    fields = ("question", "author", "body", "picture", "created_at")


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ("created_at", "reporter", "question", "answer")
    list_select_related = ("reporter", "question", "answer")
    readonly_fields = ("reporter", "question", "answer", "created_at")

    def has_add_permission(self, request):
        return False
