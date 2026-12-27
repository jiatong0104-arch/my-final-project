from django.contrib import admin, messages
from django.core.paginator import Paginator
from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html

from . import moderation
from .models import Subject, TeachingStyle, TutorMaterial, TutorProfile, TutorPost, VerificationRequest, VideoReview, VideoStatus


def video_preview(file):
    """後台直接播放影片，審核時不用另外下載。"""
    if not file:
        return "（沒有影片）"
    return format_html('<video src="{}" controls preload="metadata" style="max-width:360px;max-height:240px"></video>', file.url)


class PendingVideoFilter(admin.SimpleListFilter):
    """「待審核影片」篩選：有影片、而且狀態是審核中。"""

    title = "影片審核"
    parameter_name = "video_review"
    file_field = ""
    status_field = ""

    def lookups(self, request, model_admin):
        return [("pending", "待審核"), ("approved", "已上架"), ("rejected", "未通過")]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.exclude(**{self.file_field: ""}).filter(**{self.status_field: self.value()})
        return queryset


class TrialVideoFilter(PendingVideoFilter):
    title = "上課十分鐘影片審核"
    file_field = "trial_video"
    status_field = "trial_video_status"


class PostVideoFilter(PendingVideoFilter):
    file_field = "video"
    status_field = "video_status"


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ("__str__", "name", "level", "is_custom")
    list_filter = ("level", "is_custom")
    search_fields = ("name",)


@admin.register(TutorProfile)
class TutorProfileAdmin(admin.ModelAdmin):
    """所有老師檔案的總覽（方便篩選）；要看一個人的全部資料，從「使用者」頁進去。"""

    list_display = ("id", "user_number", "display_name", "headline", "education_label", "is_verified", "trial_video_review", "city", "hourly_rate_min", "hourly_rate_max", "is_accepting")
    list_display_links = ("id", "display_name")
    list_select_related = ("user",)
    list_filter = (TrialVideoFilter, "is_verified", "is_accepting", "education_level", "city", "teaching_mode", "subjects")
    search_fields = ("user__display_name", "user__email", "headline", "school", "department")
    filter_horizontal = ("subjects", "teaching_styles", "districts")
    exclude = ("trial_video_raw", "trial_video_raw_caption")
    readonly_fields = ("trial_video_player", "trial_video_rejected_at", "trial_video_appeal", "trial_video_job", "trial_video_job_at", "trial_video_job_error", "created_at", "updated_at")
    actions = ("approve_trial_videos", "reject_trial_videos")

    def save_model(self, request, obj, form, change):
        """在後台清除或換掉頭貼、上課十分鐘影片時，舊檔案也一起刪掉，不會留在 R2 佔空間。"""
        old = TutorProfile.objects.filter(pk=obj.pk).first() if change else None
        super().save_model(request, obj, form, change)
        for name in ("avatar", "trial_video"):
            old_file = getattr(old, name, None)
            if old_file and old_file.name != getattr(obj, name).name:
                old_file.storage.delete(old_file.name)

    @admin.display(description="上課十分鐘影片")
    def trial_video_review(self, tutor):
        return tutor.get_trial_video_status_display() if tutor.trial_video else "—"

    @admin.display(description="上課十分鐘影片預覽")
    def trial_video_player(self, tutor):
        return video_preview(tutor.trial_video)

    @admin.action(description="上課十分鐘影片：通過並上架（寄信通知老師）")
    def approve_trial_videos(self, request, queryset):
        done = 0
        for tutor in queryset.exclude(trial_video="").exclude(trial_video_status=VideoStatus.APPROVED).select_related("user"):
            moderation.approve_trial_video(tutor)
            done += 1
        self.message_user(request, f"已上架 {done} 部上課十分鐘影片。", messages.SUCCESS)

    @admin.action(description="上課十分鐘影片：退回（請先在老師檔案寫「上課十分鐘影片審核說明」）")
    def reject_trial_videos(self, request, queryset):
        done = 0
        for tutor in queryset.exclude(trial_video="").exclude(trial_video_status=VideoStatus.REJECTED).select_related("user"):
            moderation.reject_trial_video(tutor)
            done += 1
        self.message_user(request, f"已退回 {done} 部上課十分鐘影片。", messages.WARNING)

    @admin.display(description="使用者 ID", ordering="user_id")
    def user_number(self, tutor):
        return tutor.user_id

    @admin.display(description="名稱")
    def display_name(self, tutor):
        return tutor.display_name

    @admin.display(description="學歷")
    def education_label(self, tutor):
        return tutor.education_label


@admin.register(VerificationRequest)
class VerificationRequestAdmin(admin.ModelAdmin):
    """審核流程：打開證件 → 對照「申請時填寫的學歷」→ 勾選後執行「通過」或「退回」。

    退回前先在列表的「審核說明」欄填寫原因並儲存，老師會在認證頁看到。
    """

    list_display = ("tutor", "education_snapshot", "document_link", "status", "admin_note", "submitted_at")
    list_editable = ("admin_note",)
    list_filter = ("status",)
    search_fields = ("tutor__user__display_name", "education_snapshot")
    readonly_fields = ("tutor", "education_snapshot", "document_link", "status", "submitted_at", "reviewed_at", "reviewed_by")
    fields = ("tutor", "education_snapshot", "document_link", "status", "admin_note", "submitted_at", "reviewed_at", "reviewed_by")
    actions = ("approve", "reject")

    def has_add_permission(self, request):
        return False  # 申請只能由老師自己送出

    @admin.display(description="證件")
    def document_link(self, obj):
        if not obj.document:
            return "（審核完成，已刪除）"
        url = reverse("tutors:verification-document", args=[obj.id])
        return format_html('<a href="{}" target="_blank" rel="noopener">開啟證件</a>', url)

    def _finish(self, request, queryset, status):
        done = 0
        for verification in queryset.filter(status=VerificationRequest.Status.PENDING).select_related("tutor"):
            verification.finish(status, request.user, verification.admin_note)
            done += 1
        return done

    @admin.action(description="通過：給老師「學歷已認證」標章，並刪除證件檔案")
    def approve(self, request, queryset):
        done = self._finish(request, queryset, VerificationRequest.Status.APPROVED)
        self.message_user(request, f"已通過 {done} 筆申請。", messages.SUCCESS)

    @admin.action(description="退回：不給標章，並刪除證件檔案（請先填寫審核說明）")
    def reject(self, request, queryset):
        if queryset.filter(status=VerificationRequest.Status.PENDING, admin_note="").exists():
            self.message_user(request, "請先在「審核說明」寫下退回原因並儲存，老師才知道要怎麼補件。", messages.ERROR)
            return
        done = self._finish(request, queryset, VerificationRequest.Status.REJECTED)
        self.message_user(request, f"已退回 {done} 筆申請。", messages.WARNING)


@admin.register(TutorPost)
class TutorPostAdmin(admin.ModelAdmin):
    """動態是公開內容，管理員可以下架不當貼文。"""

    list_display = ("tutor", "short_body", "has_image", "video_review", "video_note", "created_at")
    list_editable = ("video_note",)
    list_filter = (PostVideoFilter,)
    search_fields = ("tutor__user__display_name", "body")
    readonly_fields = ("tutor", "video_player", "created_at")
    actions = ("approve_videos", "reject_videos")

    @admin.display(description="影片")
    def video_review(self, post):
        return post.get_video_status_display() if post.video else "—"

    @admin.display(description="影片預覽")
    def video_player(self, post):
        return video_preview(post.video)

    @admin.action(description="影片：通過並上架（寄信通知老師）")
    def approve_videos(self, request, queryset):
        done = 0
        for post in queryset.exclude(video="").exclude(video_status=VideoStatus.APPROVED).select_related("tutor__user"):
            moderation.approve_post_video(post)
            done += 1
        self.message_user(request, f"已上架 {done} 部動態影片。", messages.SUCCESS)

    @admin.action(description="影片：退回（請先在列表填「影片審核說明」並儲存）")
    def reject_videos(self, request, queryset):
        done = 0
        for post in queryset.exclude(video="").select_related("tutor__user"):
            moderation.reject_post_video(post)
            done += 1
        self.message_user(request, f"已退回 {done} 部動態影片。", messages.WARNING)

    @admin.display(description="內容")
    def short_body(self, post):
        return post.body[:40]

    @admin.display(boolean=True, description="照片")
    def has_image(self, post):
        return bool(post.image)

    @admin.display(boolean=True, description="影片")
    def has_video(self, post):
        return bool(post.video)



@admin.register(TutorMaterial)
class TutorMaterialAdmin(admin.ModelAdmin):
    """老師教材上傳後直接公開；有問題（例如盜版、留聯絡方式）在這裡刪除，檔案會一起刪掉。"""

    list_display = ("title", "tutor", "kind", "download", "created_at")
    list_select_related = ("tutor__user",)
    search_fields = ("title", "tutor__user__display_name")
    readonly_fields = ("tutor", "size", "download", "created_at")
    fields = ("title", "tutor", "download", "size", "created_at")

    def has_add_permission(self, request):
        return False

    @admin.display(description="檔案")
    def download(self, material):
        return format_html('<a href="{}">下載</a>', reverse("tutors:material-download", args=[material.pk]))


@admin.register(TeachingStyle)
class TeachingStyleAdmin(admin.ModelAdmin):
    list_display = ("name", "order")
    list_editable = ("order",)


@admin.register(VideoReview)
class VideoReviewAdmin(admin.ModelAdmin):
    """影片審核：所有上課十分鐘影片和動態影片集中在同一頁，直接播放、通過、退回、下架或永久刪除。"""

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_urls(self):
        custom = [
            path(
                "<str:kind>/<int:pk>/<str:action>/",
                self.admin_site.admin_view(self.review_action),
                name="tutors_videoreview_action",
            ),
        ]
        return custom + super().get_urls()

    def changelist_view(self, request, extra_context=None):
        """所有影片都在這一頁，審核完也不會消失；用 ?status= 切換待審核、已上架、未通過。"""
        trials = TutorProfile.objects.exclude(trial_video="").select_related("user")
        posts = TutorPost.objects.exclude(video="").select_related("tutor__user")
        videos = [
            {
                "kind": "trial", "kind_label": "上課十分鐘影片", "pk": tutor.pk, "tutor": tutor,
                "file": tutor.trial_video, "text": tutor.trial_video_caption,
                "status": tutor.trial_video_status, "status_label": tutor.get_trial_video_status_display(),
                "note": tutor.trial_video_note, "appeal": tutor.trial_video_appeal,
                "delete_at": tutor.trial_video_delete_at, "time": tutor.updated_at, "time_label": "最後更新",
            }
            for tutor in trials
        ] + [
            {
                "kind": "post", "kind_label": "動態影片", "pk": post.pk, "tutor": post.tutor,
                "file": post.video, "text": post.body,
                "status": post.video_status, "status_label": post.get_video_status_display(),
                "note": post.video_note, "time": post.created_at, "time_label": "發布時間",
            }
            for post in posts
        ]
        # 要處理的（待審核、有申訴）排最前面，其他照時間由新到舊
        videos.sort(key=lambda v: v["time"], reverse=True)
        videos.sort(key=lambda v: not (v["status"] == VideoStatus.PENDING or v.get("appeal")))

        status = request.GET.get("status", "")
        if status not in VideoStatus.values:
            status = ""
        tabs = [{"value": "", "label": "全部", "count": len(videos)}] + [
            {"value": value, "label": label, "count": sum(v["status"] == value for v in videos)}
            for value, label in [
                (VideoStatus.PENDING, "待審核"), (VideoStatus.APPROVED, "已上架"), (VideoStatus.REJECTED, "未通過"),
            ]
        ]
        shown = [v for v in videos if not status or v["status"] == status]
        context = {
            **self.admin_site.each_context(request),
            "title": "影片審核",
            "opts": self.model._meta,
            "tabs": tabs,
            "status": status,
            "page": Paginator(shown, 24).get_page(request.GET.get("page")),
            "pending_total": tabs[1]["count"],
            "appeal_total": sum(bool(v.get("appeal")) for v in videos),
        }
        return TemplateResponse(request, "admin/tutors/video_review.html", context)

    def review_action(self, request, kind, pk, action):
        if request.method != "POST":
            return HttpResponseNotAllowed(["POST"])
        if not self.has_change_permission(request):
            return redirect("admin:index")
        if action not in ("approve", "reject", "delete"):
            raise Http404
        note = request.POST.get("note", "").strip()[:200]
        if kind == "trial":
            tutor = get_object_or_404(TutorProfile.objects.select_related("user"), pk=pk)
            if action == "approve":
                moderation.approve_trial_video(tutor)
            elif action == "delete":
                deleted = moderation.delete_trial_video(tutor)
            else:
                tutor.trial_video_note = note
                moderation.reject_trial_video(tutor)
            name = f"{tutor.display_name} 的上課十分鐘影片"
        elif kind == "post":
            post = get_object_or_404(TutorPost.objects.select_related("tutor__user"), pk=pk)
            if action == "approve":
                moderation.approve_post_video(post)
            elif action == "delete":
                # 舊的影片動態：整則刪除（只拿掉影片的話，剩下的文字會變成公開）
                deleted = post.video_status == VideoStatus.REJECTED
                if deleted:
                    post.delete()
            else:
                post.video_note = note
                moderation.reject_post_video(post)
            name = f"{post.tutor.display_name} 的動態影片"
        else:
            return redirect("admin:tutors_videoreview_changelist")
        if action == "approve":
            self.message_user(request, f"已上架{name}，並寄信通知老師。", messages.SUCCESS)
        elif action == "delete":
            if deleted:
                self.message_user(request, f"已永久刪除{name}。", messages.SUCCESS)
            else:
                self.message_user(request, "沒有刪除：只能刪除「未通過」的影片，請先下架。", messages.ERROR)
        else:
            self.message_user(request, f"已退回{name}，並寄信通知老師。", messages.WARNING)
        # 回到原本看的分類
        status = request.POST.get("status", "")
        query = f"?status={status}" if status in VideoStatus.values else ""
        return redirect(reverse("admin:tutors_videoreview_changelist") + query)
