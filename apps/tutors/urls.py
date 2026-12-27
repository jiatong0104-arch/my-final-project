from django.urls import path

from .views import (
    AreaView,
    MaterialDeleteView,
    MaterialDownloadView,
    MaterialUploadView,
    TutorDetailView,
    TrialVideoAppealView,
    TrialVideoDeleteView,
    TrialVideoPresignView,
    TrialVideoUploadView,
    TutorPostCreateView,
    TutorPostDeleteView,
    TutorVerificationView,
    VerificationDocumentView,
    TutorListView,
    TutorProfileCreateView,
    TutorProfileDeleteView,
    TutorProfileUpdateView,
)

app_name = "tutors"

urlpatterns = [
    path("", TutorListView.as_view(), name="list"),
    # 地區、科目頁面（給搜尋引擎收錄）：縣市 → 縣市＋區或科目 → 縣市＋區＋科目
    path("area/<slug:city>/", AreaView.as_view(), name="area-1"),
    path("area/<slug:city>/<str:first>/", AreaView.as_view(), name="area-2"),
    path("area/<slug:city>/<str:first>/<str:second>/", AreaView.as_view(), name="area-3"),
    path("subject/<str:first>/", AreaView.as_view(), name="area-subject"),
    path("me/create/", TutorProfileCreateView.as_view(), name="profile-create"),
    path("me/edit/", TutorProfileUpdateView.as_view(), name="profile-edit"),
    path("me/delete/", TutorProfileDeleteView.as_view(), name="profile-delete"),
    path("me/verify/", TutorVerificationView.as_view(), name="verify"),
    path("me/trial-video/", TrialVideoUploadView.as_view(), name="trial-video-upload"),
    path("me/trial-video/presign/", TrialVideoPresignView.as_view(), name="trial-video-presign"),
    path("me/trial-video/delete/", TrialVideoDeleteView.as_view(), name="trial-video-delete"),
    path("me/trial-video/appeal/", TrialVideoAppealView.as_view(), name="trial-video-appeal"),
    path("me/posts/", TutorPostCreateView.as_view(), name="post-create"),
    path("me/posts/<int:post_id>/delete/", TutorPostDeleteView.as_view(), name="post-delete"),
    path("me/materials/", MaterialUploadView.as_view(), name="material-upload"),
    path("me/materials/<int:material_id>/delete/", MaterialDeleteView.as_view(), name="material-delete"),
    path("materials/<int:material_id>/", MaterialDownloadView.as_view(), name="material-download"),
    path("verifications/<int:verification_id>/document/", VerificationDocumentView.as_view(), name="verification-document"),
    path("<int:tutor_id>/", TutorDetailView.as_view(), name="detail"),
]
