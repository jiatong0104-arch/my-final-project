from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.views import View

from apps.tutors.models import Subject

from . import notifications
from .forms import AnswerForm, QuestionForm
from .exam_layout import group_header
from .models import Answer, Exam, Practice, Question, Report

# 每人 24 小時內最多發幾則，避免洗版
DAILY_QUESTIONS = 10
DAILY_ANSWERS = 50


def reached_limit(entries, limit):
    return entries.filter(created_at__gt=timezone.now() - timedelta(days=1)).count() >= limit


def attach_practices(user, questions):
    """幫每一題加上 practice（最近一次練習）和 times（做過幾次）。"""
    for question in questions:
        question.practice, question.times = None, 0
    if not user.is_authenticated:
        return
    by_id = {question.id: question for question in questions}
    for practice in Practice.objects.filter(user=user, question__in=by_id).order_by("created_at", "id"):
        by_id[practice.question_id].practice = practice
        by_id[practice.question_id].times += 1


class QuestionListView(View):
    """討論區首頁：不用登入就能看，可以依科目、有沒有人回答、關鍵字篩選。"""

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
            questions = questions.filter(answers=None)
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
        attach_practices(request.user, [question])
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
    """只能刪自己在「大家的問題」發的題目，別人的一律 404。歷屆試題只能從後台刪。"""

    def post(self, request, question_id):
        question = get_object_or_404(Question, id=question_id, author=request.user, exam=None)
        question.delete()
        messages.info(request, "題目已刪除。")
        return redirect("forum:list")


class AnswerDeleteView(LoginRequiredMixin, View):
    def post(self, request, answer_id):
        answer = get_object_or_404(Answer, id=answer_id, author=request.user)
        answer.delete()
        messages.info(request, "留言已刪除。")
        return redirect("forum:detail", question_id=answer.question_id)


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


class LibraryHomeView(View):
    """/forum/exams/ 和 /forum/exams/cap/：直接帶到第一個有題目的科目，不用再點一層。"""

    def get(self, request, kind=None):
        if kind is not None and kind not in Exam.Kind.values:
            raise Http404
        drawers = [(k, d) for k, items in exam_drawers().items() if kind in (None, k) for d in items]
        wanted = request.GET.get("subject")
        chosen = (
            next((d for d in drawers if d[1]["subject"] == wanted), None)
            or next((d for d in drawers if d[1]["total"]), None)
            or next(iter(drawers), None)
        )
        if chosen is None:
            raise Http404
        return redirect("forum:library", kind=chosen[0].value, subject=chosen[1]["subject"])


class ExamView(View):
    """舊網址 /forum/exam/<id>/：轉到題庫裡同一份考卷。"""

    def get(self, request, exam_id):
        return redirect(get_object_or_404(Exam, id=exam_id).library_url, permanent=True)


class LibraryView(View):
    """歷屆試題：左邊選考試和科目，右邊上面篩選、下面直接看題目。"""

    TYPES = (("single", "單題"), ("group", "題組"), ("multi", "多選題"), ("fill", "選填題"), ("open", "非選擇題"))
    LEVELS = (("easy", "簡單"), ("medium", "中等"), ("hard", "困難"))
    STATUSES = (("new", "還沒練"), ("done", "練過了"), ("wrong", "答錯的"))

    def get(self, request, kind, subject):
        cabinets = exam_drawers()
        if kind not in Exam.Kind.values:
            raise Http404
        kind = Exam.Kind(kind)
        drawer = next((d for d in cabinets[kind] if d["subject"] == subject), None)
        if drawer is None:
            raise Http404
        # 題型、難度是從題目內容和通過率算出來的，一科最多幾百題，全部拿出來再篩
        questions = list(
            Question.objects.filter(exam__kind=kind, exam__subject=subject)
            .select_related("exam").prefetch_related("files")
            .annotate(answer_count=Count("answers")).order_by("-exam__year", "number")
        )
        attach_practices(request.user, questions)

        tests = {
            "year": lambda q, value: str(q.exam.year) == value,
            "type": lambda q, value: value in q.types,
            "level": lambda q, value: q.level == value,
            "status": lambda q, value: {
                "new": q.practice is None,
                "done": q.practice is not None,
                "wrong": q.practice is not None and q.practice.is_correct is False,
            }[value],
        }
        # 只列真的有題目的選項，選了不會是空的；練習狀態固定全列
        choices = {
            "year": [(str(e.year), str(e.year)) for e in drawer["exams"] if e.total],
            "type": [c for c in self.TYPES if any(c[0] in q.types for q in questions)],
            "level": [c for c in self.LEVELS if any(q.level == c[0] for q in questions)],
            "status": self.STATUSES if request.user.is_authenticated else (),
        }
        params = {
            name: value for name, options in choices.items()
            if (value := request.GET.get(name, "")) in dict(options)
        }
        shown = [q for q in questions if all(tests[name](q, value) for name, value in params.items())]
        page = Paginator(shown, 10).get_page(request.GET.get("page"))
        # 題組的文章只在同一頁的第一題顯示
        previous = None
        for question in page.object_list:
            passage = (question.exam_id, group_header(question.body)) if question.is_group else None
            question.same_passage = passage is not None and passage == previous
            previous = passage

        def link(**changes):
            query = {k: v for k, v in {**params, **changes}.items() if v}
            return f"{request.path}?{urlencode(query)}" if query else request.path

        labels = {"year": "年份", "type": "題型", "level": "難度", "status": "練習狀態"}
        filters = [
            {
                "name": name,
                "label": label,
                "options": [
                    {"label": text, "url": link(**{name: value}), "active": params.get(name, "") == value}
                    for value, text in (("", "全部"), *choices[name])
                ],
            }
            for name, label in labels.items() if choices[name]
        ]
        context = {
            "tab": "exams",
            "cabinets": cabinets.items(),
            "kind": kind,
            "subject": subject,
            "filters": filters,
            "page": page,
            "total": len(questions),
            "params": params,
            "previous_url": link(page=page.previous_page_number()) if page.has_previous() else "",
            "next_url": link(page=page.next_page_number()) if page.has_next() else "",
            # 選了年份就能直接跳到某一題
            "numbers": shown if "year" in params else [],
        }
        return render(request, "forum/library.html", context)


class PracticeView(View):
    """作答：單選、多選、選填對答案，其他題目只記「練過了」。

    每做一次記一筆；同一次裡答錯再選（again=1）只對答案、不記錄。
    網頁用 fetch 送出時回 JSON，沒有 JavaScript 就用一般表單、回題目頁顯示結果。
    """

    def get(self, request, question_id):
        # 沒登入就送出：登入後會用 GET 回到這個網址，帶回題目頁
        return redirect("forum:detail", question_id=question_id)

    def post(self, request, question_id):
        wants_json = "application/json" in request.headers.get("Accept", "")
        if not request.user.is_authenticated:
            detail = reverse("forum:detail", args=[question_id])
            login = f"{reverse('account_login')}?{urlencode({'next': detail})}"
            return JsonResponse({"login": login}, status=401) if wants_json else redirect(login)
        question = get_object_or_404(Question.objects.select_related("exam"), id=question_id, exam__isnull=False)
        choice, correct, message = "", None, "記下來了，這題練過了。"
        if question.can_answer:
            result = question.check_answer(request.POST.getlist("choice"))
            if result is None:
                return JsonResponse({}, status=400) if wants_json else redirect("forum:detail", question_id=question.id)
            choice, correct, message = result
        if "again" not in request.POST:
            Practice.objects.create(user=request.user, question=question, choice=choice, is_correct=correct)
        if wants_json:
            return JsonResponse({"correct": correct, "message": message})
        messages.info(request, message)
        return redirect("forum:detail", question_id=question.id)
