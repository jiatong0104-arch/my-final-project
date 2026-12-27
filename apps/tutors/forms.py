import re
from pathlib import Path

from django import forms
from django.conf import settings
from django.db import transaction

from apps.accounts.forms import UserContactMixin
from apps.core.uploads import MATERIAL_TYPES, clean_document, clean_image, clean_material, clean_video, limit_mb

from . import choices
from .models import CITY_CHOICES, District, Subject, TutorMaterial, TutorPost, TutorProfile, group_districts


def grouped_choices(groups, placeholder):
    """把分組的清單轉成 <optgroup> 用的 choices，最後加上「其他」。"""
    return (
        [("", placeholder)]
        + [(group, [(item, item) for item in items]) for group, items in groups]
        + [(choices.OTHER, "其他（自行輸入）")]
    )


def split_subject_names(text):
    """「作文、閱讀理解, 自然」→ ["作文", "閱讀理解", "自然"]"""
    names = re.split(r"[、,，;；\n]+", text or "")
    return [name.strip()[:50] for name in names if name.strip()]


# 頭貼最長邊縮到幾像素（畫面上最大只顯示 80px，512 在高解析度螢幕也夠清楚）
AVATAR_MAX_SIDE = 512

# 老師最多能選幾個可面授地區：北北基桃全選是 61 個，夠用；全台灣都選就失去篩選的意義
MAX_DISTRICTS = 80


def district_choices(empty_label):
    """行政區下拉選單，依縣市分組；選了縣市後 district_select.js 只留下那個縣市的區。"""
    return [("", empty_label)] + [
        (label, [(d.pk, d.name) for d in items]) for _, label, items in group_districts(District.objects.all())
    ]


# 老師最多能選幾個教學風格（2026-12-19 改為 2 個）
MAX_TEACHING_STYLES = 2

class TutorProfileForm(UserContactMixin, forms.ModelForm):
    # 不寫 image/*：列出格式的話，iPhone 會自動把 HEIC 照片轉成 JPG 再上傳
    avatar = forms.FileField(
        label="頭貼", required=False,
        widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp", "class": "w-full"}),
    )
    remove_avatar = forms.BooleanField(label="移除目前的頭貼", required=False)
    # 學校很多間：用輸入框，邊打字邊顯示建議（tutor_form.js），清單上沒有的直接輸入完整校名
    school = forms.CharField(
        label="學校",
        max_length=100,
        widget=forms.TextInput(attrs={
            "placeholder": "輸入校名或簡稱，例如「台大」「成大」",
            "autocomplete": "off",
            "data-autocomplete": "school-options",
        }),
    )
    # 系所是否必填要看最高學歷（高中職不用填），所以在 clean() 裡檢查
    department_choice = forms.ChoiceField(
        label="系所", required=False, choices=grouped_choices(choices.DEPARTMENTS, "請選擇系所"),
    )
    department_other = forms.CharField(
        label="系所名稱", required=False, max_length=100,
        widget=forms.TextInput(attrs={"placeholder": "請輸入系所名稱"}),
    )
    subjects = forms.ModelMultipleChoiceField(
        queryset=Subject.objects.none(),
        widget=forms.CheckboxSelectMultiple,
        required=False,
        label="可教科目",
    )

    class Meta:
        model = TutorProfile
        fields = (
            "headline",
            "education_level",
            "education_status",
            "school",
            "bio",
            "subjects",
            "hourly_rate_min",
            "hourly_rate_max",
            "years_of_experience",
            "city",
            "teaching_mode",
            "districts",
            "teaching_styles",
            "is_accepting",
        )
        widgets = {
            "bio": forms.Textarea(attrs={"rows": 8, "maxlength": 5000}),
            "teaching_styles": forms.CheckboxSelectMultiple,
            "districts": forms.CheckboxSelectMultiple,
            "education_level": forms.RadioSelect,
            "education_status": forms.RadioSelect,
            "hourly_rate_min": forms.NumberInput(attrs={"step": 50, "placeholder": "例如 600"}),
            "hourly_rate_max": forms.NumberInput(attrs={"step": 50, "placeholder": "例如 1000"}),
        }
        labels = {"hourly_rate_min": "最低", "hourly_rate_max": "最高"}

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.add_contact_field(user, "例如 LINE ID 或 Email。只有你接受邀請的學生看得到。")
        self.fields["city"].choices = [("", "請選擇縣市"), *CITY_CHOICES]
        # 科目清單：官方科目 + 這位老師自己新增過的科目
        own = self.instance.subjects.all() if self.instance.pk else Subject.objects.none()
        self.fields["subjects"].queryset = (
            Subject.objects.filter(is_custom=False) | Subject.objects.filter(id__in=own.values("id"))
        ).distinct()

        # 每個年級一個「其他」輸入框
        for value, label in Subject.Level.choices:
            self.fields[f"other_subjects_{value}"] = forms.CharField(
                required=False,
                max_length=200,
                label=f"{label}其他科目",
                widget=forms.TextInput(attrs={"placeholder": "例如：作文、閱讀理解（多個用頓號分隔）"}),
            )

        # 編輯時，把已存的系所放回下拉選單；不在清單裡的就放進「其他」
        if self.instance.pk:
            for name, options in (("department", choices.DEPARTMENTS),):
                saved = getattr(self.instance, name)
                if saved in choices.flat(options):
                    self.initial[f"{name}_choice"] = saved
                elif saved:
                    self.initial[f"{name}_choice"] = choices.OTHER
                    self.initial[f"{name}_other"] = saved

    def school_options(self):
        """學校建議清單，模板用 json_script 交給 JavaScript。"""
        return choices.school_suggestions()

    # ── 讓模板可以依年級分組顯示科目 ──
    def subjects_by_level(self):
        selected = {str(value) for value in (self["subjects"].value() or [])}
        groups = {value: {"label": label, "items": [], "other": self[f"other_subjects_{value}"]}
                  for value, label in Subject.Level.choices}
        for subject in self.fields["subjects"].queryset:
            groups[subject.level]["items"].append({"subject": subject, "checked": str(subject.pk) in selected})
        return groups.values()

    def districts_by_city(self):
        """讓模板可以依縣市分組顯示行政區；有勾選的縣市預設展開。"""
        selected = {str(value) for value in (self["districts"].value() or [])}
        main_city = self["city"].value()
        groups = []
        for city, label, items in group_districts(District.objects.all()):
            items = [{"district": d, "checked": str(d.pk) in selected} for d in items]
            count = sum(item["checked"] for item in items)
            groups.append({"city": city, "label": label, "items": items, "count": count, "open": bool(count) or city == main_city})
        return groups

    def clean_avatar(self):
        avatar = self.cleaned_data.get("avatar")
        return clean_image(avatar, max_side=AVATAR_MAX_SIDE) if avatar else None

    def _resolve(self, name, label):
        choice = self.cleaned_data.get(f"{name}_choice")
        if choice == choices.OTHER:
            text = (self.cleaned_data.get(f"{name}_other") or "").strip()
            if not text:
                self.add_error(f"{name}_other", "選擇「其他」時，請輸入名稱。")
            return text
        if not choice:
            self.add_error(f"{name}_choice", f"請選擇{label}。")
        return choice or ""

    def clean(self):
        cleaned = super().clean()
        # 「台大」「國立台灣大學」都存成正式名稱「國立臺灣大學」，搜尋和認證比較好對照
        self.school_value = choices.canonical_school(cleaned.get("school"))
        if cleaned.get("education_level") == TutorProfile.EducationLevel.HIGH_SCHOOL:
            self.department_value = ""  # 高中職不用填系所
        else:
            self.department_value = self._resolve("department", "系所")

        if len(cleaned.get("teaching_styles") or []) > MAX_TEACHING_STYLES:
            self.add_error("teaching_styles", f"教學風格最多選 {MAX_TEACHING_STYLES} 個，挑最能代表你的就好。")

        if cleaned.get("teaching_mode") == TutorProfile.TeachingMode.ONLINE:
            cleaned["districts"] = District.objects.none()
        elif cleaned.get("teaching_mode") and "districts" in cleaned:
            count = len(cleaned["districts"])
            if not count:
                self.add_error("districts", "可以面授的話，請至少勾選一個地區。")
            elif count > MAX_DISTRICTS:
                self.add_error("districts", f"地區最多選 {MAX_DISTRICTS} 個，請只留下你真的能到的地方。")

        low, high = cleaned.get("hourly_rate_min"), cleaned.get("hourly_rate_max")
        if low is not None and high is not None and low > high:
            self.add_error("hourly_rate_max", "最高時薪不能低於最低時薪。")

        self.custom_subjects = [
            (level, name)
            for level, _ in Subject.Level.choices
            for name in split_subject_names(cleaned.get(f"other_subjects_{level}"))
        ]
        if not cleaned.get("subjects") and not self.custom_subjects:
            self.add_error("subjects", "請至少選擇或輸入一個可教科目。")
        return cleaned

    def save(self, commit=True):
        tutor = super().save(commit=False)
        tutor.school = self.school_value
        tutor.department = self.department_value
        # 有選新照片就換掉；沒選新照片、又勾了「移除」才清空
        old_avatar = tutor.avatar.name if tutor.avatar else ""
        new_avatar = self.cleaned_data.get("avatar")
        if new_avatar:
            tutor.avatar = new_avatar
        elif self.cleaned_data.get("remove_avatar"):
            tutor.avatar = ""
        if commit:
            tutor.save()
            self.save_m2m()
            if old_avatar and tutor.avatar.name != old_avatar:
                tutor.avatar.storage.delete(old_avatar)
        return tutor

    def _save_m2m(self):
        super()._save_m2m()
        for level, name in self.custom_subjects:
            subject = Subject.objects.filter(name__iexact=name, level=level).first()
            if subject is None:
                subject = Subject.objects.create(name=name, level=level, is_custom=True)
            self.instance.subjects.add(subject)


class VerificationForm(forms.Form):
    document = forms.FileField(
        label="證件照片或 PDF",
        widget=forms.ClearableFileInput(attrs={"accept": "image/*,application/pdf"}),
    )

    def clean_document(self):
        return clean_document(self.cleaned_data["document"])


# 每位老師的動態裡最多能放幾張照片（全部動態加起來算）。動態不能放影片，影片只有「上課十分鐘」影片一部。
MAX_POST_IMAGES = 2


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    """一次可以選好幾個檔案的欄位；cleaned_data 是檔案的 list。"""

    def clean(self, data, initial=None):
        files = [f for f in (data if isinstance(data, (list, tuple)) else [data]) if f]
        if not files:
            if self.required:
                raise forms.ValidationError(self.error_messages["required"])
            return []
        return [super(MultipleFileField, self).clean(f, initial) for f in files]


# 每位老師最多放幾份教材、一次最多選幾份
MAX_MATERIALS = 20
MAX_MATERIALS_PER_UPLOAD = 5


class MaterialsForm(forms.Form):
    """老師上傳自己做的教材；檔名（去掉副檔名）就是顯示的標題。"""

    materials = MultipleFileField(
        label="教材檔案",
        error_messages={"required": "請先選擇要上傳的檔案。"},
        widget=MultipleFileInput(attrs={
            "accept": ",".join(MATERIAL_TYPES), "class": "w-full", "data-materials": "",
        }),
    )

    def __init__(self, *args, tutor=None, required=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.tutor = tutor
        self.fields["materials"].required = required
        self.fields["materials"].widget.is_required = required
        self.fields["materials"].widget.attrs.update({
            "data-max-mb": limit_mb("material"), "data-max-files": MAX_MATERIALS_PER_UPLOAD,
        })

    def clean_materials(self):
        files = self.cleaned_data["materials"]
        if len(files) > MAX_MATERIALS_PER_UPLOAD:
            raise forms.ValidationError(f"一次最多選 {MAX_MATERIALS_PER_UPLOAD} 份，請分次上傳。")
        used = self.tutor.materials.count() if self.tutor else 0
        if files and used + len(files) > MAX_MATERIALS:
            raise forms.ValidationError(f"每位老師最多放 {MAX_MATERIALS} 份教材，目前已有 {used} 份，請先刪除舊的。")
        return [clean_material(f) for f in files]

    def save(self, tutor):
        saved = []
        with transaction.atomic():
            for file in self.cleaned_data["materials"]:
                title = Path(file.name).stem.strip()[:100] or "教材"
                saved.append(TutorMaterial.objects.create(tutor=tutor, title=title, file=file, size=file.size))
        return saved


class TutorPostForm(forms.ModelForm):
    """老師發動態：文字，可以附一張照片（不能全部空白）。

    全部動態加起來最多 2 張照片；額滿要先刪掉舊的動態才能再上傳。影片請放在「上課十分鐘」。
    """

    def __init__(self, *args, tutor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tutor = tutor

    class Meta:
        model = TutorPost
        fields = ("body", "image")
        widgets = {
            "body": forms.Textarea(attrs={"rows": 3, "maxlength": 3000, "placeholder": "分享教學心得、上課花絮、學生的進步…"}),
            "image": forms.FileInput(attrs={"accept": "image/*"}),
        }

    def clean_image(self):
        image = self.cleaned_data.get("image")
        return clean_image(image) if image else image

    def clean(self):
        cleaned = super().clean()
        cleaned["body"] = (cleaned.get("body") or "").strip()
        if not (cleaned["body"] or cleaned.get("image")) and not self.errors:
            raise forms.ValidationError("寫點文字，或加一張照片再發布。")
        if self.tutor is not None and cleaned.get("image") and self.quota(self.tutor)["image_full"]:
            raise forms.ValidationError(f"動態照片最多 {MAX_POST_IMAGES} 張，請先刪除舊的照片動態再上傳。")
        return cleaned

    @staticmethod
    def limits():
        return {"image": limit_mb("image"), "video": limit_mb("video")}

    @staticmethod
    def quota(tutor):
        """這位老師已經用了幾張照片（畫面顯示「照片 1/2」用）。"""
        images = tutor.posts.exclude(image="").count()
        return {"images": images, "max_images": MAX_POST_IMAGES, "image_full": images >= MAX_POST_IMAGES}


class TrialVideoForm(forms.Form):
    """上傳（或換掉）「上課十分鐘」影片，並附上一段說明文字。

    已經有影片的老師可以只改說明文字；影片或文字有任何更動都要重新審核。
    """

    trial_video = forms.FileField(
        label="上課十分鐘影片",
        required=False,
        widget=forms.FileInput(attrs={"accept": "video/mp4,video/quicktime,video/webm,.mp4,.mov,.webm"}),
    )
    # 直接傳到 R2 的影片：瀏覽器傳完後，帶回這串簽章過的憑證（見 trial_video.py）
    upload_token = forms.CharField(required=False, widget=forms.HiddenInput)
    caption = forms.CharField(
        label="影片說明",
        required=False,
        max_length=300,
        widget=forms.Textarea(attrs={"rows": 2, "maxlength": 300, "placeholder": "例如：國二數學「一次函數」的觀念講解，適合剛開始學函數的同學"}),
    )

    def __init__(self, *args, tutor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tutor = tutor
        if tutor is not None and not self.is_bound:
            self.initial["caption"] = tutor.trial_video_caption

    def clean_trial_video(self):
        video = self.cleaned_data.get("trial_video")
        return clean_video(video, settings.TRIAL_VIDEO_MAX_MINUTES) if video else video

    def clean(self):
        cleaned = super().clean()
        cleaned["caption"] = (cleaned.get("caption") or "").strip()
        cleaned["raw"] = cleaned.get("trial_video")
        if cleaned.get("upload_token"):
            from . import trial_video

            cleaned["raw"] = trial_video.read_upload(cleaned["upload_token"], self.tutor.user)
            if not cleaned["raw"]:
                raise forms.ValidationError("影片沒有上傳完成，請重新選擇影片再試一次。")
        has_video = self.tutor is not None and bool(self.tutor.trial_video)
        if not cleaned["raw"] and not has_video and not self.errors:
            raise forms.ValidationError("請選一部「上課十分鐘」影片。")
        return cleaned
