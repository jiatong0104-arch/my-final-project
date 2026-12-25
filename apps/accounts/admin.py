from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm
from django.core.exceptions import ValidationError

from apps.tutors.models import TutorProfile

from .models import StudentProfile, User
from .phone import normalize_phone


# ── 後台的新增／編輯使用者表單：內建的表單是給 username 用的，改成 email ──────

class PhoneCleanMixin:
    def clean_phone(self):
        return normalize_phone(self.cleaned_data["phone"])


class AdminUserCreationForm(PhoneCleanMixin, UserCreationForm):
    class Meta:
        model = User
        fields = ("email", "display_name", "phone")


class AdminUserChangeForm(PhoneCleanMixin, UserChangeForm):
    class Meta:
        model = User
        fields = "__all__"


# ── 同一頁顯示一個人的所有資料：基本資料 / 學生檔案 / 老師檔案 ──────────────
# inline = 「嵌在使用者頁裡的表單」。沒有那份檔案時會顯示空白表單，不填就不會建立。

class StudentProfileInline(admin.StackedInline):
    model = StudentProfile
    verbose_name_plural = "學生檔案"
    fields = ("learning_stage", "subjects", "learning_goal", "created_at", "updated_at")
    readonly_fields = ("created_at", "updated_at")
    filter_horizontal = ("subjects",)


class TutorProfileInline(admin.StackedInline):
    model = TutorProfile
    verbose_name_plural = "老師檔案"
    filter_horizontal = ("subjects",)
    readonly_fields = ("created_at", "updated_at")
    fieldsets = (
        (None, {"fields": ("headline", "bio", "is_accepting")}),
        ("學歷與認證", {"fields": ("school", "department", "education_level", "education_status", "is_verified")}),
        ("教學", {"fields": ("subjects", "years_of_experience", "hourly_rate_min", "hourly_rate_max", "city", "teaching_mode")}),
        ("其他", {"fields": ("created_at", "updated_at")}),
    )


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    form = AdminUserChangeForm
    add_form = AdminUserCreationForm

    list_display = ("id", "display_name", "email", "phone_number", "is_student", "is_tutor", "date_joined", "last_login", "is_staff")
    list_display_links = ("id", "display_name")
    list_select_related = ("student_profile", "tutor_profile")
    list_filter = ("last_login", "date_joined", "is_staff", "is_superuser", "is_active")
    search_fields = ("display_name", "email", "phone")
    ordering = ("id",)
    inlines = (StudentProfileInline, TutorProfileInline)

    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("基本資料", {"fields": ("display_name", "phone", "contact_info")}),
        ("權限", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("重要日期", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": ("email", "display_name", "phone", "password1", "password2"),
        }),
    )

    def get_search_results(self, request, queryset, search_term):
        # 手機存成 +886912345678，但管理員常輸入 0912-345-678：轉成同一種格式再找
        results, may_have_duplicates = super().get_search_results(request, queryset, search_term)
        try:
            phone = normalize_phone(search_term)
        except ValidationError:
            return results, may_have_duplicates
        return results | queryset.filter(phone=phone), may_have_duplicates

    def get_inlines(self, request, obj):
        # 「新增使用者」那一步只設定帳號基本資料，存檔後再填各份檔案
        return self.inlines if obj else ()

    @admin.display(description="手機", ordering="phone")
    def phone_number(self, user):
        return user.phone_display

    @admin.display(boolean=True, description="學生檔案")
    def is_student(self, user):
        return hasattr(user, "student_profile")

    @admin.display(boolean=True, description="老師檔案")
    def is_tutor(self, user):
        return hasattr(user, "tutor_profile")


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    """所有學生檔案的總覽；要編輯建議從「使用者」頁進去，一次看到全部資料。"""

    list_display = ("id", "user_number", "name", "learning_stage", "created_at")
    list_display_links = ("id", "name")
    list_filter = ("learning_stage", "subjects")
    list_select_related = ("user",)
    search_fields = ("user__id", "user__display_name", "user__email", "learning_goal")
    filter_horizontal = ("subjects",)
    readonly_fields = ("created_at", "updated_at")

    @admin.display(description="使用者 ID", ordering="user_id")
    def user_number(self, student):
        return student.user_id

    @admin.display(description="名稱", ordering="user__display_name")
    def name(self, student):
        return student.user.display_name
