from django.contrib import admin

from .models import CaseApplication, MatchRequest, Review, StudentCase


class ReviewInline(admin.StackedInline):
    model = Review
    extra = 0


@admin.register(MatchRequest)
class MatchRequestAdmin(admin.ModelAdmin):
    list_display = ("student", "tutor", "subject", "status", "created_at")
    list_filter = ("status", "subject")
    search_fields = ("student__display_name", "student__email", "tutor__user__display_name", "tutor__user__email")
    readonly_fields = ("created_at", "updated_at")
    inlines = (ReviewInline,)


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("match_request", "rating", "created_at")
    list_filter = ("rating",)


class CaseApplicationInline(admin.TabularInline):
    model = CaseApplication
    extra = 0
    fields = ("tutor", "status", "message", "match_request", "created_at")
    readonly_fields = ("created_at",)


@admin.register(StudentCase)
class StudentCaseAdmin(admin.ModelAdmin):
    list_display = ("student", "subject", "learning_stage", "teaching_mode", "city", "status", "created_at")
    list_filter = ("status", "teaching_mode", "city", "subject")
    search_fields = ("student__display_name", "student__email", "description")
    readonly_fields = ("created_at", "updated_at")
    inlines = (CaseApplicationInline,)
