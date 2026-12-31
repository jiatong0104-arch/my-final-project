from django import forms

from apps.core.uploads import clean_image
from apps.tutors.forms import MultipleFileField, MultipleFileInput
from apps.tutors.models import Subject

from .models import Answer, Question


class EntryForm(forms.ModelForm):
    """題目和解答共用：圖片會縮小並清掉拍攝資訊；文字和圖片至少要有一個。"""

    empty_message = "寫點文字，或放一張圖片。"

    def clean_image(self):
        image = self.cleaned_data.get("image")
        return clean_image(image, max_side=1600) if image else image

    def clean(self):
        cleaned = super().clean()
        cleaned["body"] = (cleaned.get("body") or "").strip()
        if not self.errors and not cleaned["body"] and not cleaned.get("image"):
            raise forms.ValidationError(self.empty_message)
        return cleaned


class QuestionForm(EntryForm):
    empty_message = "請放上題目的圖片，或用文字寫出題目。"

    class Meta:
        model = Question
        fields = ("title", "subject", "body", "image", "is_anonymous")
        labels = {"body": "題目說明", "image": "題目圖片"}
        help_texts = {
            "title": "用一句話說明，例如「二次函數求最大值，不懂為什麼要配方」。",
            "body": "可以打上題目，寫下你試過的方法和卡住的地方。",
            "image": "拍清楚題目就好，不要拍到姓名、學校或班級座號。JPG、PNG 或 WEBP，5 MB 以內。",
        }
        widgets = {
            "body": forms.Textarea(attrs={"rows": 6, "maxlength": 5000, "data-math-input": True}),
            "image": forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp", "class": "w-full"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["subject"].queryset = Subject.objects.filter(is_custom=False)
        self.fields["subject"].empty_label = "不指定"


def exam_title(exam, number):
    label = exam.number_label(number)
    name = label.replace("非選 ", "非選擇題第 ") + " 題" if label.startswith("非選") else f"第 {label} 題"
    return f"{exam} {name}"


class BulkUploadForm(forms.Form):
    """管理員一次上傳整份考卷的截圖；檔名就是題號，例如 1.png、12.png。"""

    images = MultipleFileField(
        label="題目截圖", widget=MultipleFileInput(attrs={"accept": "image/jpeg,image/png,image/webp", "class": "w-full"}),
        error_messages={"required": "請先選擇截圖。"},
    )


class FolderInput(MultipleFileInput):
    """讓瀏覽器直接選整個資料夾。"""

    def __init__(self, attrs=None):
        super().__init__({"webkitdirectory": True, "class": "w-full", **(attrs or {})})


class FolderUploadForm(forms.Form):
    """管理員匯入整理好的一科題目：直接選資料夾。"""

    files = MultipleFileField(
        label="題目資料夾", widget=FolderInput(), error_messages={"required": "請先選擇資料夾。"},
    )
    folder = forms.CharField(required=False, max_length=100, widget=forms.HiddenInput())


class AnswerForm(EntryForm):
    class Meta:
        model = Answer
        fields = ("body", "image")
        labels = {"body": "你的解法或想法", "image": "圖片"}
        help_texts = {"image": "可以放手寫的計算過程。5 MB 以內。"}
        widgets = {
            "body": forms.Textarea(attrs={"rows": 4, "maxlength": 5000, "data-math-input": True}),
            "image": forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp", "class": "w-full"}),
        }
