from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View

from apps.tutors.models import Subject

from . import notifications
from .forms import AnswerForm, QuestionForm
from .models import Answer, Question, Report

# 每人 24 小時內最多發幾則，避免洗版
DAILY_QUESTIONS = 10
DAILY_ANSWERS = 50


def reached_limit(entries, limit):
    return entries.filter(created_at__gt=timezone.now() - timedelta(days=1)).count() >= limit


class QuestionListView(View):
    """討論區首頁：不用登入就能看，可以依科目、是否解決、關鍵字篩選。"""

    def get(self, request):
        params = {key: request.GET.get(key, "").strip() for key in ("q", "subject", "status")}
        questions = Question.objects.select_related("author", "subject").annotate(answer_count=Count("answers"))
        if params["q"]:
            questions = questions.filter(Q(title__icontains=params["q"]) | Q(body__icontains=params["q"]))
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
            Question.objects.select_related("author__tutor_profile", "subject"), id=question_id,
        )
        context = {
            "question": question,
            "answers": question.answers.select_related("author__tutor_profile"),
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
        get_object_or_404(Question, id=question_id, author=request.user).delete()
        messages.info(request, "題目已刪除。")
        return redirect("forum:list")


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
