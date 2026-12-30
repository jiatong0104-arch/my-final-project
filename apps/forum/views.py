from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View

from apps.core.uploads import clean_image
from apps.tutors.models import Subject

from . import notifications
from .forms import AnswerForm, BulkUploadForm, ExamQuestionForm, FolderUploadForm, QuestionForm, exam_title
from .importer import import_folder
from .models import Answer, Exam, Question, Report

# 每人 24 小時內最多發幾則，避免洗版
DAILY_QUESTIONS = 10
DAILY_ANSWERS = 50


def reached_limit(entries, limit):
    return entries.filter(created_at__gt=timezone.now() - timedelta(days=1)).count() >= limit


class QuestionListView(View):
    """討論區首頁：不用登入就能看，可以依科目、是否解決、關鍵字篩選。"""

    def get(self, request):
        params = {key: request.GET.get(key, "").strip() for key in ("q", "subject", "status")}
        # 有 Count 這類彙總時，Django 不會套用 Model 的預設排序，要自己指定（新的在前面）
        questions = (
            Question.objects.select_related("author", "subject")
            .annotate(answer_count=Count("answers"))
            .order_by("-created_at", "-id")
        )
        if params["q"]:
            # 搜尋時連歷屆試題一起找；平常歷屆試題只出現在題庫，不會洗掉大家的問題
            questions = questions.filter(Q(title__icontains=params["q"]) | Q(body__icontains=params["q"]))
        else:
            questions = questions.filter(exam__isnull=True)
        if params["subject"].isdecimal():
            questions = questions.filter(subject_id=params["subject"])
        if params["status"] == "open":
            questions = questions.filter(is_solved=False)
        elif params["status"] == "solved":
            questions = questions.filter(is_solved=True)
        context = {
            "page": Paginator(questions, 15).get_page(request.GET.get("page")),
            "params": params,
            "filtered": any(params.values()),
            # 只列真的有題目的科目，選了不會是空的
            "subjects": Subject.objects.filter(questions__isnull=False).distinct(),
            "tab": "questions",
        }
        return render(request, "forum/question_list.html", context)


class QuestionCreateView(LoginRequiredMixin, View):
    def get(self, request):
        return render(request, "forum/question_form.html", {"form": QuestionForm()})

    def post(self, request):
        form = QuestionForm(request.POST, request.FILES)
        if form.is_valid() and reached_limit(request.user.questions, DAILY_QUESTIONS):
            form.add_error(None, f"一天最多發 {DAILY_QUESTIONS} 道題目，明天再來吧。")
        if not form.is_valid():
            return render(request, "forum/question_form.html", {"form": form}, status=400)
        question = form.save(commit=False)
        question.author = request.user
        question.save()
        notifications.new_question(question)
        messages.success(request, "題目已發布！有人解題時會寄信通知你。")
        return redirect("forum:detail", question_id=question.id)


class QuestionDetailView(View):
    def get(self, request, question_id, form=None, status=200):
        question = get_object_or_404(
            Question.objects.select_related("author", "subject", "exam").prefetch_related("files"), id=question_id,
        )
        siblings = Question.objects.filter(exam=question.exam_id) if question.exam_id else Question.objects.none()
        context = {
            "question": question,
            "previous": siblings.filter(number__lt=question.number or 0).order_by("-number").first(),
            "next": siblings.filter(number__gt=question.number or 0).order_by("number").first(),
            "answers": question.answers.select_related("author", "question"),
            "form": form or AnswerForm(),
        }
        return render(request, "forum/question_detail.html", context, status=status)


class AnswerCreateView(LoginRequiredMixin, View):
    def get(self, request, question_id):
        # 沒登入就按送出：登入後會用 GET 回到這個網址，帶回題目頁
        return redirect("forum:detail", question_id=question_id)

    def post(self, request, question_id):
        question = get_object_or_404(Question.objects.select_related("author"), id=question_id)
        form = AnswerForm(request.POST, request.FILES)
        if form.is_valid() and reached_limit(request.user.answers, DAILY_ANSWERS):
            form.add_error(None, f"一天最多留言 {DAILY_ANSWERS} 則，明天再來吧。")
        if not form.is_valid():
            return QuestionDetailView().get(request, question_id, form=form, status=400)
        answer = form.save(commit=False)
        answer.question = question
        answer.author = request.user
        answer.save()
        notifications.new_answer(answer)
        messages.success(request, "留言已送出，謝謝你幫忙解題！")
        return redirect(f"{reverse('forum:detail', args=[question.id])}#answer-{answer.id}")


class QuestionDeleteView(LoginRequiredMixin, View):
    """只能刪自己的題目，別人的一律 404；底下的留言會一起刪除。"""

    def post(self, request, question_id):
        question = get_object_or_404(Question, id=question_id, author=request.user)
        exam_id = question.exam_id
        question.delete()
        messages.info(request, "題目已刪除。")
        return redirect("forum:exam", exam_id=exam_id) if exam_id else redirect("forum:list")


class AnswerDeleteView(LoginRequiredMixin, View):
    def post(self, request, answer_id):
        answer = get_object_or_404(Answer, id=answer_id, author=request.user)
        answer.delete()
        messages.info(request, "留言已刪除。")
        return redirect("forum:detail", question_id=answer.question_id)


class QuestionSolveView(LoginRequiredMixin, View):
    """發問者標記「已解決」，再按一次就取消。"""

    def post(self, request, question_id):
        question = get_object_or_404(Question, id=question_id, author=request.user)
        question.is_solved = not question.is_solved
        question.save(update_fields=["is_solved"])
        return redirect("forum:detail", question_id=question.id)


class ReportView(LoginRequiredMixin, View):
    """檢舉題目或留言：寄信通知管理員，由管理員決定要不要刪除。"""

    def post(self, request, kind, entry_id):
        if kind not in ("question", "answer"):
            raise Http404
        entry = get_object_or_404(Question if kind == "question" else Answer, id=entry_id)
        question = entry if kind == "question" else entry.question
        report, created = Report.objects.get_or_create(reporter=request.user, **{kind: entry})
        if created:
            notifications.new_report(report, question)
        messages.info(request, "已收到檢舉，我們會盡快查看。")
        return redirect("forum:detail", question_id=question.id)


# ───────────── 歷屆試題題庫 ─────────────


def exam_drawers():
    """{考試: [抽屜, …]}：一科一個抽屜，裡面是各年度的考卷，新的在前面。"""
    cabinets = {kind: {} for kind in Exam.Kind}
    # 科目順序照最新年度的考卷
    for exam in Exam.objects.annotate(total=Count("questions")).order_by("-year", "order"):
        cabinets[Exam.Kind(exam.kind)].setdefault(exam.subject, []).append(exam)
    return {
        kind: [
            {"subject": subject, "exams": exams, "total": sum(exam.total for exam in exams)}
            for subject, exams in subjects.items()
        ]
        for kind, subjects in cabinets.items()
    }


class ExamCabinetsView(View):
    """題庫首頁：會考、學測、分科測驗三個檔案櫃。"""

    def get(self, request):
        return render(request, "forum/exam_cabinets.html", {"tab": "exams", "cabinets": exam_drawers().items()})


class ExamListView(View):
    """打開一個檔案櫃：科目 → 年度（學生通常一科一科練）。?subject= 會先拉開那一科的抽屜。"""

    def get(self, request, kind):
        if kind not in Exam.Kind.values:
            raise Http404
        kind = Exam.Kind(kind)
        context = {"kind": kind, "drawers": exam_drawers()[kind], "opened": request.GET.get("subject", "")}
        return render(request, "forum/exam_list.html", context)


class ExamDetailView(View):
    """一份考卷：列出已經有討論的題目；有填總題數就畫出每一題的格子。"""

    def get(self, request, exam_id, status=200):
        exam = get_object_or_404(Exam, id=exam_id)
        questions = list(exam.questions.annotate(answer_count=Count("answers")).order_by("number"))
        posted = {q.number: q for q in questions}
        context = {
            "exam": exam,
            "questions": questions,
            "other_years": Exam.objects.filter(kind=exam.kind, subject=exam.subject).order_by("-year"),
            "slots": [(exam.number_label(n), n, posted.get(n)) for n in range(1, (exam.question_count or 0) + 1)],
            "list": [q for q in questions if q.answer_count or not q.is_formatted] if exam.question_count else questions,
            "folder_form": FolderUploadForm() if request.user.is_superuser else None,
            "bulk_form": BulkUploadForm() if request.user.is_superuser else None,
        }
        return render(request, "forum/exam_detail.html", context, status=status)


class ExamQuestionCreateView(LoginRequiredMixin, View):
    """在題庫開一題討論；這一題已經有人開了，就直接帶過去。"""

    def show(self, request, exam, form, status=200):
        return render(request, "forum/exam_question_form.html", {"exam": exam, "form": form}, status=status)

    def existing(self, request, exam, number):
        question = exam.questions.filter(number=number).first() if number else None
        if question is None:
            return None
        messages.info(request, "這一題已經有討論了，直接在下面留言就好。")
        return redirect("forum:detail", question_id=question.id)

    def get(self, request, exam_id):
        exam = get_object_or_404(Exam, id=exam_id)
        number = request.GET.get("number", "")
        number = int(number) if number.isdecimal() and len(number) < 4 else None
        return self.existing(request, exam, number) or self.show(
            request, exam, ExamQuestionForm(exam=exam, initial={"number": number}),
        )

    def post(self, request, exam_id):
        exam = get_object_or_404(Exam, id=exam_id)
        form = ExamQuestionForm(request.POST, request.FILES, exam=exam)
        if form.is_valid():
            found = self.existing(request, exam, form.cleaned_data["number"])
            if found:
                return found
            if not request.user.is_superuser and reached_limit(request.user.questions, DAILY_QUESTIONS):
                form.add_error(None, f"一天最多發 {DAILY_QUESTIONS} 道題目，明天再來吧。")
        if not form.is_valid():
            return self.show(request, exam, form, status=400)
        question = form.fill(form.save(commit=False), request.user)
        try:
            with transaction.atomic():
                question.save()
        except IntegrityError:  # 兩個人同時開同一題
            return self.existing(request, exam, question.number)
        notifications.new_question(question)
        messages.success(request, "題目已放進題庫！有人解題時會寄信通知你。")
        return redirect("forum:detail", question_id=question.id)


class ExamFolderUploadView(LoginRequiredMixin, View):
    """管理員匯入一整科：選「115會考_數學_題目」這種資料夾，文字、圖片、音檔一次放進去。"""

    def post(self, request, exam_id):
        if not request.user.is_superuser:
            raise PermissionDenied
        exam = get_object_or_404(Exam, id=exam_id)
        back = redirect("forum:exam", exam_id=exam.id)
        form = FolderUploadForm(request.POST, request.FILES)
        if not form.is_valid():
            messages.error(request, next(iter(form.errors.values()))[0])
            return back
        try:
            added, updated, skipped = import_folder(
                exam, form.cleaned_data["files"], request.user, form.cleaned_data["folder"],
            )
        except ValidationError as error:
            shown = error.messages[:5]
            more = f"（還有 {len(error.messages) - 5} 個問題）" if len(error.messages) > 5 else ""
            messages.error(request, "沒有匯入任何題目：" + "；".join(shown) + more)
            return back
        if added or updated:
            messages.success(request, f"匯入完成：新增 {len(added)} 題，更新 {len(updated)} 題。")
        if skipped:
            messages.error(request, "跳過：" + "；".join(skipped))
        return back


class ExamBulkUploadView(LoginRequiredMixin, View):
    """管理員一次上傳多張截圖，檔名是題號；已經有的題目會跳過，不會蓋掉。"""

    def post(self, request, exam_id):
        if not request.user.is_superuser:
            raise PermissionDenied
        exam = get_object_or_404(Exam, id=exam_id)
        back = redirect("forum:exam", exam_id=exam.id)
        form = BulkUploadForm(request.POST, request.FILES)
        if not form.is_valid():
            messages.error(request, form.errors["images"][0])
            return back
        taken = set(exam.questions.values_list("number", flat=True))
        added, skipped = [], []
        for file in form.cleaned_data["images"]:
            number = form.number_from(file.name)
            if number is None or not 1 <= number <= exam.max_number:
                skipped.append(f"{file.name}（檔名看不出題號）")
                continue
            if number in taken:
                skipped.append(f"{file.name}（第 {number} 題已經有了）")
                continue
            try:
                image = clean_image(file, max_side=1600)
            except ValidationError as error:
                skipped.append(f"{file.name}（{error.messages[0]}）")
                continue
            Question.objects.create(
                exam=exam, number=number, author=request.user, image=image,
                title=exam_title(exam, number), body=f"題目出處：{exam.source}。",
            )
            taken.add(number)
            added.append(number)
        if added:
            messages.success(request, f"已新增 {len(added)} 題：第 {'、'.join(map(str, sorted(added)))} 題。")
        if skipped:
            messages.error(request, "沒有新增：" + "；".join(skipped))
        return back
