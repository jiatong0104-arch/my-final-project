from django.urls import path

from .views import (
    CaseApplyView,
    CaseCloseView,
    CaseCreateView,
    CaseDetailView,
    CaseListView,
    CaseSelectView,
    CaseSupplementView,
    MyApplicationsView,
    MyCasesView,
    ChatImageView,
    ChatMessagesView,
    ChatReadView,
    ChatView,
    MatchCancelView,
    MatchRequestCreateView,
    MatchRespondView,
    MatchSupplementView,
    MyMatchesView,
    TrialLessonCancelView,
    TrialLessonCreateView,
    TrialLessonRespondView,
)

app_name = "matching"

urlpatterns = [
    path("", MyMatchesView.as_view(), name="list"),
    path("new/<int:tutor_id>/", MatchRequestCreateView.as_view(), name="create"),
    path("<int:match_id>/accept/", MatchRespondView.as_view(), {"action": "accept"}, name="accept"),
    path("<int:match_id>/reject/", MatchRespondView.as_view(), {"action": "reject"}, name="reject"),
    path("<int:match_id>/cancel/", MatchCancelView.as_view(), name="cancel"),
    path("<int:match_id>/supplement/", MatchSupplementView.as_view(), name="supplement"),
    path("<int:match_id>/chat/", ChatView.as_view(), name="chat"),
    path("<int:match_id>/chat/messages/", ChatMessagesView.as_view(), name="chat-messages"),
    path("<int:match_id>/chat/read/", ChatReadView.as_view(), name="chat-read"),
    path("<int:match_id>/chat/images/<int:message_id>/", ChatImageView.as_view(), name="chat-image"),
    path("<int:match_id>/trial/", TrialLessonCreateView.as_view(), name="trial-create"),
    path("<int:match_id>/trial/<int:trial_id>/accept/", TrialLessonRespondView.as_view(), {"action": "accept"}, name="trial-accept"),
    path("<int:match_id>/trial/<int:trial_id>/decline/", TrialLessonRespondView.as_view(), {"action": "decline"}, name="trial-decline"),
    path("<int:match_id>/trial/<int:trial_id>/cancel/", TrialLessonCancelView.as_view(), name="trial-cancel"),
    # 學生刊登案件、老師應徵
    path("cases/", CaseListView.as_view(), name="case-list"),
    path("cases/new/", CaseCreateView.as_view(), name="case-create"),
    path("cases/mine/", MyCasesView.as_view(), name="case-mine"),
    path("cases/applied/", MyApplicationsView.as_view(), name="case-applied"),
    path("cases/<int:case_id>/", CaseDetailView.as_view(), name="case-detail"),
    path("cases/<int:case_id>/apply/", CaseApplyView.as_view(), name="case-apply"),
    path("cases/<int:case_id>/supplement/", CaseSupplementView.as_view(), name="case-supplement"),
    path("cases/<int:case_id>/close/", CaseCloseView.as_view(), name="case-close"),
    path("cases/<int:case_id>/applications/<int:application_id>/select/", CaseSelectView.as_view(), name="case-select"),
]
