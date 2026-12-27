from django import forms
from django.db import transaction

from apps.accounts.forms import UserContactMixin
from apps.core.uploads import clean_image

from apps.tutors.forms import district_choices
from apps.tutors.models import CITY_CHOICES, Subject, TutorProfile

from .models import CaseApplication, MatchRequest, StudentCase, TrialLesson


class MatchRequestForm(UserContactMixin, forms.ModelForm):
    class Meta:
        model = MatchRequest
        fields = ("subject", "preferred_schedule", "message")
        widgets = {
            "message": forms.Textarea(attrs={"rows": 5}),
        }

    def __init__(self, *args, tutor, user, **kwargs):
        super().__init__(*args, **kwargs)
        # 只能選這位老師有教的科目
        self.fields["subject"].queryset = tutor.subjects.all()
        self.fields["subject"].empty_label = "請選擇科目"
        self.add_contact_field(user, "LINE ID 或 Email。老師接受邀請後才看得到。")


class TutorReplyForm(forms.Form):
    tutor_reply = forms.CharField(
        required=False,
        max_length=500,
        label="給學生的回覆（選填）",
        widget=forms.Textarea(attrs={"rows": 2}),
    )


class SupplementForm(forms.Form):
    """還在等待對方回覆時的補充留言（只有文字）：學生補充邀請、老師補充應徵共用。"""

    body = forms.CharField(
        max_length=500,
        error_messages={"required": "留言不能是空白。", "max_length": "一則留言最多 500 字。"},
    )


class RequestDeclineForm(forms.Form):
    """婉拒家教邀請：選一個原因，選「其他」要自己填寫。"""

    decline_reason = forms.ChoiceField(
        choices=MatchRequest.DeclineReason.choices,
        error_messages={"required": "請選擇婉拒的原因。", "invalid_choice": "請從選單選擇婉拒的原因。"},
    )
    tutor_reply = forms.CharField(
        required=False, max_length=500, error_messages={"max_length": "說明最多 500 字。"},
    )

    def clean(self):
        cleaned = super().clean()
        if (
            cleaned.get("decline_reason") == MatchRequest.DeclineReason.OTHER
            and not cleaned.get("tutor_reply") and "tutor_reply" not in self.errors
        ):
            self.add_error("tutor_reply", "選「其他」的話，請簡單寫一下原因。")
        return cleaned

    def first_error(self):
        for errors in self.errors.values():
            return errors[0]
        return ""


class MessageForm(forms.Form):
    """一則訊息可以是文字、圖片，或兩者都有。"""

    body = forms.CharField(
        required=False,
        max_length=2000,
        label="訊息",
        widget=forms.Textarea(attrs={"rows": 1, "placeholder": "輸入訊息…（Enter 送出，Shift + Enter 換行）"}),
    )

    image = forms.ImageField(required=False, label="圖片")

    def clean_body(self):
        return self.cleaned_data["body"].strip()

    def clean_image(self):
        image = self.cleaned_data.get("image")
        return clean_image(image, max_side=1600) if image else None

    def clean(self):
        cleaned = super().clean()
        if not self.errors and not cleaned.get("body") and not cleaned.get("image"):
            raise forms.ValidationError("訊息不能是空白。")
        return cleaned

    def first_error(self):
        for errors in self.errors.values():
            return errors[0]
        return "訊息沒有送出，請再試一次。"


# 一個案件最多可以選幾科
MAX_CASE_SUBJECTS = 5


class StudentCaseForm(UserContactMixin, forms.ModelForm):
    """學生刊登案件，可以一次找好幾科。聯絡方式存回 User，被選上的老師才看得到。"""

    subjects = forms.ModelMultipleChoiceField(
        # 只列管理員維護的正式科目，不列老師自行新增的
        queryset=Subject.objects.filter(is_custom=False),
        label="想上的科目",
        widget=forms.CheckboxSelectMultiple,
        error_messages={"required": "請至少選一個科目。"},
    )

    class Meta:
        model = StudentCase
        fields = (
            "learning_stage", "description", "preferred_schedule",
            "budget_min", "budget_max", "teaching_mode", "city", "district",
        )
        widgets = {
            "description": forms.Textarea(attrs={"rows": 5}),
            "budget_min": forms.NumberInput(attrs={"step": 50, "placeholder": "例如 500"}),
            "budget_max": forms.NumberInput(attrs={"step": 50, "placeholder": "例如 800"}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["learning_stage"].choices = [("", "請選擇學習階段"), *list(self.fields["learning_stage"].choices)[1:]]
        self.fields["city"].choices = [("", "請選擇縣市"), *CITY_CHOICES]
        self.fields["district"].choices = district_choices("不指定")
        self.fields["district"].widget.attrs["data-district-for"] = "city"
        self.fields["district"].help_text = "只會顯示到區，不用填詳細地址。"
        self.fields["city"].help_text = "選「線上」可以不填。"
        self.add_contact_field(user, "LINE ID 或 Email。只有你選上的老師看得到。")

    @property
    def subjects_by_level(self):
        """科目依年級分組，給模板畫勾選框。"""
        selected = {str(value) for value in (self["subjects"].value() or [])}
        groups = {}
        for subject in self.fields["subjects"].queryset:
            groups.setdefault(subject.get_level_display(), []).append((subject, str(subject.pk) in selected))
        return groups.items()

    def clean_subjects(self):
        subjects = list(self.cleaned_data["subjects"])
        if len(subjects) > MAX_CASE_SUBJECTS:
            raise forms.ValidationError(f"一個案件最多選 {MAX_CASE_SUBJECTS} 科，科目差很多的話建議分開刊登。")
        return subjects

    def save_for(self, student):
        case = self.save(commit=False)
        case.student = student
        case.subject, *extra = self.cleaned_data["subjects"]
        with transaction.atomic():
            case.save()
            case.extra_subjects.set(extra)
        return case

    def clean(self):
        cleaned = super().clean()
        low, high = cleaned.get("budget_min"), cleaned.get("budget_max")
        if low and high and low > high:
            self.add_error("budget_max", "預算上限不能低於下限。")
        mode = cleaned.get("teaching_mode")
        if mode and mode != TutorProfile.TeachingMode.ONLINE and not cleaned.get("city"):
            self.add_error("city", "要面授的話，請選擇上課縣市。")
        if mode == TutorProfile.TeachingMode.ONLINE:
            cleaned["city"] = ""
            cleaned["district"] = None
        district = cleaned.get("district")
        if district and district.city != cleaned.get("city"):
            self.add_error("district", "這個區不在你選的縣市裡，請重新選擇。")
        return cleaned


class CaseApplicationForm(forms.ModelForm):
    class Meta:
        model = CaseApplication
        fields = ("message",)
        widgets = {
            "message": forms.Textarea(attrs={"rows": 4, "placeholder": "例如：我教國中數學 3 年，可以先約一堂試教，週二、四晚上都可以。"}),
        }


class TrialDeclineForm(forms.Form):
    """婉拒試教：選一個原因，選「其他」要自己填寫。"""

    decline_reason = forms.ChoiceField(
        error_messages={"required": "請選擇婉拒的原因。", "invalid_choice": "請從選單選擇婉拒的原因。"},
    )
    decline_note = forms.CharField(
        required=False, max_length=200, error_messages={"max_length": "說明最多 200 字。"},
    )

    def __init__(self, *args, is_student, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["decline_reason"].choices = TrialLesson.decline_choices(is_student)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("decline_reason") == TrialLesson.DeclineReason.OTHER and not cleaned.get("decline_note"):
            if "decline_note" not in self.errors:
                self.add_error("decline_note", "選「其他」的話，請簡單寫一下原因。")
        return cleaned

    def first_error(self):
        for errors in self.errors.values():
            return errors[0]
        return ""


class TrialLessonForm(forms.ModelForm):
    """聊天室裡發出正式試教邀請：日期時間、上課方式或地點、試教費用、上課學科。"""

    class Meta:
        model = TrialLesson
        fields = ("subject", "scheduled_at", "place", "fee")
        widgets = {
            # 瀏覽器內建的日期時間選擇器
            "scheduled_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "fee": forms.NumberInput(attrs={"min": 0, "max": 10000, "step": 50}),
        }

    def __init__(self, *args, match, **kwargs):
        super().__init__(*args, **kwargs)
        # 預設是這筆媒合的科目；聊過之後想換別科也可以，所以其他科目也列出來
        matched = match.matched_subjects
        matched_ids = {s.pk for s in matched}
        taught = [s for s in match.tutor.subjects.all() if s.pk not in matched_ids]
        listed = matched_ids | {s.pk for s in taught}
        others = list(Subject.objects.filter(is_custom=False).exclude(pk__in=listed))
        field = self.fields["subject"]
        field.queryset = Subject.objects.filter(pk__in=listed | {s.pk for s in others})
        groups = (("這次媒合的科目", matched), ("老師也有教的科目", taught), ("其他科目", others))
        field.choices = [(label, [(s.pk, str(s)) for s in items]) for label, items in groups if items]
        self.fields["scheduled_at"].input_formats = ["%Y-%m-%dT%H:%M"]
        if not self.is_bound:
            self.initial.setdefault("subject", match.subject_id)

    def clean_scheduled_at(self):
        from django.utils import timezone

        value = self.cleaned_data["scheduled_at"]
        if value <= timezone.now():
            raise forms.ValidationError("試教時間要選未來的時間。")
        return value

    def first_error(self):
        for errors in self.errors.values():
            return errors[0]
        return ""
