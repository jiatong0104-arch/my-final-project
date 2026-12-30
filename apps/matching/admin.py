from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Max
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.template.response import TemplateResponse
from django.urls import path

from apps.core.files import private_file_response

from .models import CaseApplication, Conversation, ConversationAccess, MatchRequest, StudentCase, TrialLesson


@admin.register(MatchRequest)
class MatchRequestAdmin(admin.ModelAdmin):
    list_display = ("student", "tutor", "subject", "status", "decline_reason", "created_at")
    list_filter = ("status", "decline_reason", "subject")
    search_fields = ("student__display_name", "student__email", "tutor__user__display_name", "tutor__user__email")
    readonly_fields = ("created_at", "updated_at")


class CaseApplicationInline(admin.TabularInline):
    model = CaseApplication
    extra = 0
    fields = ("tutor", "status", "message", "match_request", "created_at")
    readonly_fields = ("created_at",)


@admin.register(StudentCase)
class StudentCaseAdmin(admin.ModelAdmin):
    list_display = ("student", "subjects_label", "learning_stage", "teaching_mode", "city", "district", "status", "created_at")
    list_select_related = ("student", "subject", "district")
    list_filter = ("status", "teaching_mode", "city", "subject")
    search_fields = ("student__display_name", "student__email", "description")
    readonly_fields = ("created_at", "updated_at")
    filter_horizontal = ("extra_subjects",)
    inlines = (CaseApplicationInline,)


@admin.register(TrialLesson)
class TrialLessonAdmin(admin.ModelAdmin):
    """聊天室裡的正式試教確認（只看紀錄，由使用者在聊天室操作）。"""

    list_display = ("match_request", "proposed_by", "subject", "scheduled_at", "place", "fee", "status", "decline_reason", "created_at")
    list_filter = ("status", "decline_reason")
    list_select_related = ("match_request__student", "match_request__tutor__user", "proposed_by", "subject")
    readonly_fields = ("match_request", "proposed_by", "responded_at", "created_at")


class SuperuserReadOnlyAdmin(admin.ModelAdmin):
    """只有最高權限管理員能看，而且只能看、不能新增、修改或刪除。"""

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Conversation)
class ConversationAdmin(SuperuserReadOnlyAdmin):
    """聊天室與邀請補充留言。每次打開一段對話都會自動留下查看紀錄。"""

    list_display = ("id", "student", "tutor", "subject", "status", "message_total", "last_message")
    list_filter = ("status",)
    list_select_related = ("student", "tutor__user", "subject")
    search_fields = ("student__display_name", "student__email", "tutor__user__display_name", "tutor__user__email")

    def get_queryset(self, request):
        return (
            super().get_queryset(request)
            .annotate(message_total_count=Count("messages"), last_message_at=Max("messages__created_at"))
            .filter(message_total_count__gt=0)
            .order_by("-last_message_at")
        )

    @admin.display(description="訊息數", ordering="message_total_count")
    def message_total(self, match):
        return match.message_total_count

    @admin.display(description="最後一則", ordering="last_message_at")
    def last_message(self, match):
        return match.last_message_at

    def get_urls(self):
        image = path(
            "<int:match_id>/images/<int:message_id>/",
            self.admin_site.admin_view(self.image_view), name="matching_conversation_image",
        )
        return [image, *super().get_urls()]

    def change_view(self, request, object_id, form_url="", extra_context=None):
        if not self.has_view_permission(request):
            raise PermissionDenied
        match = self.get_object(request, object_id)
        if match is None:
            raise Http404
        ConversationAccess.objects.create(admin=request.user, match_request_id=match.pk)
        context = {
            **self.admin_site.each_context(request),
            "title": "對話紀錄",
            "match": match,
            "chat_messages": match.messages.select_related("sender"),
        }
        return TemplateResponse(request, "admin/matching/conversation.html", context)

    def image_view(self, request, match_id, message_id):
        if not self.has_view_permission(request):
            raise PermissionDenied
        match = get_object_or_404(MatchRequest, pk=match_id)
        return private_file_response(get_object_or_404(match.messages.exclude(image=""), pk=message_id).image)


@admin.register(ConversationAccess)
class ConversationAccessAdmin(SuperuserReadOnlyAdmin):
    list_display = ("created_at", "admin", "match_request")
    list_select_related = ("admin", "match_request__student", "match_request__tutor__user", "match_request__subject")
