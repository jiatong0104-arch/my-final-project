from django.urls import path

from .views import (
    AnswerCreateView,
    AnswerDeleteView,
    ExamView,
    LibraryHomeView,
    LibraryView,
    PracticeView,
    QuestionCreateView,
    QuestionDeleteView,
    QuestionDetailView,
    QuestionListView,
    ReportView,
)

app_name = "forum"

urlpatterns = [
    path("", QuestionListView.as_view(), name="list"),
    path("new/", QuestionCreateView.as_view(), name="create"),
    path("exams/", LibraryHomeView.as_view(), name="exam-list"),
    path("exams/<slug:kind>/", LibraryHomeView.as_view(), name="exam-kind"),
    path("exams/<slug:kind>/<str:subject>/", LibraryView.as_view(), name="library"),
    path("exam/<int:exam_id>/", ExamView.as_view(), name="exam"),
    path("<int:question_id>/", QuestionDetailView.as_view(), name="detail"),
    path("<int:question_id>/answer/", AnswerCreateView.as_view(), name="answer"),
    path("<int:question_id>/practice/", PracticeView.as_view(), name="practice"),
    path("<int:question_id>/delete/", QuestionDeleteView.as_view(), name="delete"),
    path("answers/<int:answer_id>/delete/", AnswerDeleteView.as_view(), name="answer-delete"),
    path("report/<str:kind>/<int:entry_id>/", ReportView.as_view(), name="report"),
]
