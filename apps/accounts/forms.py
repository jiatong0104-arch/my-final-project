from django import forms


class ProfileSignupForm(forms.Form):
    """註冊表單額外的欄位。值由 AccountAdapter.save_user 在 User 第一次存檔前放進去。"""

    display_name = forms.CharField(
        max_length=50,
        label="顯示名稱",
        help_text="老師和學生會看到這個名字，例如「王小明」。",
    )

    field_order = ["display_name", "email", "phone", "password1", "password2"]

    def signup(self, request, user):
        pass  # 已在 AccountAdapter.save_user 處理


class UserContactMixin:
    """給老師檔案、送邀請表單用的「聯絡方式」欄位。

    資料只存在 User.contact_info 一份：表單打開時帶入目前的值，送出後用 save_contact() 存回 User。
    """

    def add_contact_field(self, user, help_text):
        self.user = user
        self.fields["contact_info"] = forms.CharField(
            label="聯絡方式",
            max_length=user._meta.get_field("contact_info").max_length,
            help_text=help_text,
        )
        self.initial.setdefault("contact_info", user.contact_info)

    def save_contact(self):
        contact = self.cleaned_data["contact_info"]
        if self.user.contact_info != contact:
            self.user.contact_info = contact
            self.user.save(update_fields=["contact_info"])
