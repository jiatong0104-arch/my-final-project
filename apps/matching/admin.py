from django.contrib import admin

from .models import CaseApplication, MatchRequest, StudentCase, TrialLesson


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
