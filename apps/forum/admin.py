from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html
from django.utils.http import urlencode

from .forms import BulkUploadForm, FolderUploadForm
from .importer import exam_for_folder, import_folder, import_screenshots
from .models import Answer, AstExam, CapExam, Exam, GsatExam, Question, Report
from .views import exam_drawers


class EntryAdmin(admin.ModelAdmin):
    """討論區內容直接公開；不當內容在這裡刪除，圖片會一起刪掉。"""

    readonly_fields = ("author", "picture", "created_at")

    def has_add_permission(self, request):
        """題目和留言都從網站發，考題從檔案櫃匯入。"""
        return False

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
        """選單上只放下面三個檔案櫃；這裡可以一次改很多份考卷的總題數。"""
        return False


class CabinetAdmin(admin.ModelAdmin):
    """一個考試一個檔案櫃：科目 → 年度 → 題目。考題只有管理員能從這裡放進去。"""

    kind = None

    def get_queryset(self, request):
        return super().get_queryset(request).filter(kind=self.kind)

    def get_changeform_initial_data(self, request):
        return {"kind": self.kind, **super().get_changeform_initial_data(request)}

    def formfield_for_choice_field(self, db_field, request, **kwargs):
        if db_field.name == "kind":
            kwargs["choices"] = [(self.kind.value, self.kind.label)]
        return super().formfield_for_choice_field(db_field, request, **kwargs)

    def get_urls(self):
        name = self.opts.model_name
        return [
            path("import/", self.admin_site.admin_view(self.import_view), name=f"forum_{name}_import"),
            path("<int:exam_id>/screenshots/", self.admin_site.admin_view(self.screenshots_view), name=f"forum_{name}_screenshots"),
            *super().get_urls(),
        ]

    def cabinet_url(self, exam=None):
        """回到檔案櫃；有指定考卷就先打開那一科的抽屜。"""
        url = reverse(f"admin:forum_{self.opts.model_name}_changelist")
        return f"{url}?{urlencode({'subject': exam.subject})}" if exam else url

    def import_view(self, request):
        """選一個題目資料夾，依資料夾名稱放進對的科目和年度。"""
        if not self.has_add_permission(request):
            raise PermissionDenied
        if request.method != "POST":
            return redirect(self.cabinet_url())
        form = FolderUploadForm(request.POST, request.FILES)
        if not form.is_valid():
            messages.error(request, next(iter(form.errors.values()))[0])
            return redirect(self.cabinet_url())
        exam = None
        try:
            exam = exam_for_folder(self.kind, form.cleaned_data["folder"])
            added, updated, skipped = import_folder(exam, form.cleaned_data["files"], request.user)
        except ValidationError as error:
            more = f"（還有 {len(error.messages) - 5} 個問題）" if len(error.messages) > 5 else ""
            messages.error(request, "沒有匯入任何題目：" + "；".join(error.messages[:5]) + more)
            return redirect(self.cabinet_url(exam))
        if added or updated:
            messages.success(request, f"{exam} 匯入完成：新增 {len(added)} 題，更新 {len(updated)} 題。")
        if skipped:
            messages.warning(request, "跳過：" + "；".join(skipped))
        return redirect(self.cabinet_url(exam))

    def screenshots_view(self, request, exam_id):
        """沒有整理成文字檔的考卷：一次上傳很多張截圖。"""
        if not self.has_add_permission(request):
            raise PermissionDenied
        exam = get_object_or_404(Exam, id=exam_id, kind=self.kind)
        form = BulkUploadForm(request.POST, request.FILES) if request.method == "POST" else BulkUploadForm()
        if request.method == "POST" and form.is_valid():
            added, skipped = import_screenshots(exam, form.cleaned_data["images"], request.user)
            if added:
                messages.success(request, f"已新增 {len(added)} 題：第 {'、'.join(map(str, added))} 題。")
            if skipped:
                messages.warning(request, "沒有新增：" + "；".join(skipped))
            return redirect(self.cabinet_url(exam))
        context = {
            **self.admin_site.each_context(request),
            "title": f"{exam}：上傳題目截圖",
            "opts": self.opts,
            "exam": exam,
            "form": form,
            "cabinet_url": self.cabinet_url(exam),
        }
        return TemplateResponse(request, "admin/forum/exam_screenshots.html", context)

    def changelist_view(self, request, extra_context=None):
        if not self.has_view_permission(request):
            raise PermissionDenied
        context = {
            **self.admin_site.each_context(request),
            "title": f"{self.kind.label}檔案櫃",
            "opts": self.opts,
            "drawers": exam_drawers()[self.kind],
            "opened": request.GET.get("subject", ""),
            "form": FolderUploadForm(),
            "sample": f"115{self.kind.label}_{'數學' if self.kind == Exam.Kind.CAP else '數學A' if self.kind == Exam.Kind.GSAT else '數學甲'}_題目",
            "import_url": f"admin:forum_{self.opts.model_name}_import",
            "screenshots_url": f"admin:forum_{self.opts.model_name}_screenshots",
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


class AnswerInline(admin.StackedInline):
    """這一題底下的解題留言；勾「刪除」再儲存就會刪掉，圖片也會一起刪。"""

    model = Answer
    extra = 0
    fields = readonly_fields = ("author", "body", "picture", "created_at")
    ordering = ("created_at", "id")

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("author")

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="圖片預覽")
    def picture(self, answer):
        return format_html('<img src="{}" style="max-width:480px">', answer.image.url) if answer.image else "—"


@admin.register(Question)
class QuestionAdmin(EntryAdmin):
    inlines = (AnswerInline,)
    list_display = ("title", "answer_count", "author", "subject", "is_anonymous", "is_solved", "report_count", "created_at")
    list_filter = (SourceFilter, "is_solved", "subject")
    list_select_related = ("author", "subject", "exam")
    search_fields = ("title", "body", "author__display_name", "author__email")
    fields = ("title", "author", "subject", "exam", "number", "body", "picture", "is_anonymous", "is_solved", "created_at")

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(answer_total=Count("answers", distinct=True))

    @admin.display(description="留言數", ordering="answer_total")
    def answer_count(self, question):
        return question.answer_total

    @staticmethod
    def opened_exam(request):
        """從檔案櫃點進來時，是哪一份考卷；其他情況回傳 None。"""
        value = request.GET.get("source", "")
        return Exam.objects.filter(id=value).first() if value.isdecimal() else None

    def get_list_display(self, request):
        if self.opened_exam(request):
            return ("title", "answer_count", "answer", "rate", "report_count", "created_at")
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

    def has_module_permission(self, request):
        """不放在選單上：留言跟著題目，在題目頁下面看和刪。"""
        return False


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ("created_at", "reporter", "question", "answer", "topic")
    list_select_related = ("reporter", "question", "answer__question")
    readonly_fields = ("reporter", "question", "answer", "created_at")

    @admin.display(description="在哪一題")
    def topic(self, report):
        question = report.question or report.answer.question
        return format_html('<a href="{}">{}</a>', reverse("admin:forum_question_change", args=[question.id]), question)

    def has_add_permission(self, request):
        return False
