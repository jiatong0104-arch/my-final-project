from django.urls import path

from .views import (
    AnswerCreateView,
    AnswerDeleteView,
    QuestionCreateView,
    QuestionDeleteView,
    QuestionDetailView,
    QuestionListView,
    QuestionSolveView,
    ReportView,
)

app_name = "forum"

urlpatterns = [
    path("", QuestionListView.as_view(), name="list"),
    path("new/", QuestionCreateView.as_view(), name="create"),
    path("<int:question_id>/", QuestionDetailView.as_view(), name="detail"),
    path("<int:question_id>/answer/", AnswerCreateView.as_view(), name="answer"),
    path("<int:question_id>/solve/", QuestionSolveView.as_view(), name="solve"),
    path("<int:question_id>/delete/", QuestionDeleteView.as_view(), name="delete"),
    path("answers/<int:answer_id>/delete/", AnswerDeleteView.as_view(), name="answer-delete"),
    path("report/<str:kind>/<int:entry_id>/", ReportView.as_view(), name="report"),
]
