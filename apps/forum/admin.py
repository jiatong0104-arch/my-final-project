from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.template.response import TemplateResponse
from django.utils.html import format_html

from .models import Answer, AstExam, CapExam, Exam, GsatExam, Question, Report
from .views import exam_drawers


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

    def has_module_permission(self, request):
        """選單上只放下面三個檔案櫃；前台的「設定總題數」仍然會連到這裡。"""
        return False


class CabinetAdmin(admin.ModelAdmin):
    """一個考試一個檔案櫃：科目 → 年度 → 題目。"""

    kind = None

    def get_queryset(self, request):
        return super().get_queryset(request).filter(kind=self.kind)

    def get_changeform_initial_data(self, request):
        return {"kind": self.kind, **super().get_changeform_initial_data(request)}

    def formfield_for_choice_field(self, db_field, request, **kwargs):
        if db_field.name == "kind":
            kwargs["choices"] = [(self.kind.value, self.kind.label)]
        return super().formfield_for_choice_field(db_field, request, **kwargs)

    def changelist_view(self, request, extra_context=None):
        if not self.has_view_permission(request):
            raise PermissionDenied
        context = {
            **self.admin_site.each_context(request),
            "title": f"{self.kind.label}檔案櫃",
            "opts": self.opts,
            "drawers": exam_drawers()[self.kind],
            "opened": request.GET.get("subject", ""),
            "add_url": f"admin:forum_{self.opts.model_name}_add",
            "change_url": f"admin:forum_{self.opts.model_name}_change",
        }
        return TemplateResponse(request, "admin/forum/exam_cabinet.html", context)


@admin.register(CapExam)
class CapExamAdmin(CabinetAdmin):
    kind = Exam.Kind.CAP


@admin.register(GsatExam)
class GsatExamAdmin(CabinetAdmin):
    kind = Exam.Kind.GSAT


@admin.register(AstExam)
class AstExamAdmin(CabinetAdmin):
    kind = Exam.Kind.AST


class SourceFilter(admin.SimpleListFilter):
    """預設只列大家的問題；歷屆試題從檔案櫃點進來（?source=考卷編號）。"""

    title = "來源"
    parameter_name = "source"

    def lookups(self, request, model_admin):
        return [("all", "全部（含歷屆試題）")]

    def queryset(self, request, queryset):
        value = self.value()
        if value == "all":
            return queryset
        if value and value.isdecimal():
            return queryset.filter(exam_id=int(value))
        return queryset.filter(exam=None)

    def choices(self, changelist):
        default, everything = super().choices(changelist)
        yield {**default, "display": "大家的問題"}
        yield everything


@admin.register(Question)
class QuestionAdmin(EntryAdmin):
    list_display = ("title", "author", "subject", "is_anonymous", "is_solved", "report_count", "created_at")
    list_filter = (SourceFilter, "is_solved", "subject")
    list_select_related = ("author", "subject", "exam")
    search_fields = ("title", "body", "author__display_name", "author__email")
    fields = ("title", "author", "subject", "exam", "number", "body", "picture", "is_anonymous", "is_solved", "created_at")

    @staticmethod
    def opened_exam(request):
        """從檔案櫃點進來時，是哪一份考卷；其他情況回傳 None。"""
        value = request.GET.get("source", "")
        return Exam.objects.filter(id=value).first() if value.isdecimal() else None

    def get_list_display(self, request):
        if self.opened_exam(request):
            return ("title", "answer", "rate", "report_count", "created_at")
        return self.list_display

    def get_ordering(self, request):
        return ("number",) if self.opened_exam(request) else ("-created_at", "-id")

    def changelist_view(self, request, extra_context=None):
        exam = self.opened_exam(request)
        extra = {"title": f"{exam} 的題目"} if exam else {}
        return super().changelist_view(request, {**extra, **(extra_context or {})})

    @admin.display(description="官方答案")
    def answer(self, question):
        return question.official_answer or "—"

    @admin.display(description="通過率")
    def rate(self, question):
        return "—" if question.pass_rate is None else f"{question.pass_rate}%"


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
