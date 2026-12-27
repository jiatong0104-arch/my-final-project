from datetime import timedelta

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone

from apps.core.uploads import RandomName, get_private_storage

from .districts import DISTRICTS


class Subject(models.Model):
    """可教授的科目，例如「國中數學」。由管理員在 Admin 維護。"""

    class Level(models.IntegerChoices):
        ELEMENTARY = 1, "國小"
        JUNIOR = 2, "國中"
        SENIOR = 3, "高中"
        COLLEGE = 4, "大學"
        GENERAL = 5, "不分年級"

    name = models.CharField(max_length=50, verbose_name="科目名稱")
    level = models.PositiveSmallIntegerField(
        choices=Level.choices,
        default=Level.GENERAL,
        verbose_name="年級",
    )
    is_custom = models.BooleanField(
        default=False,
        verbose_name="老師自行新增",
        help_text="老師在「其他」欄位自行輸入的科目。",
    )

    class Meta:
        verbose_name = "科目"
        verbose_name_plural = "科目"
        ordering = ("level", "name")
        constraints = [
            models.UniqueConstraint(fields=("name", "level"), name="unique_subject_per_level"),
        ]

    def __str__(self):
        if self.level == self.Level.GENERAL:
            return self.name
        return f"{self.get_level_display()}{self.name}"


# 上課十分鐘影片退回或下架後，老師有幾天可以申訴；過了沒申訴就自動刪除影片
TRIAL_VIDEO_APPEAL_DAYS = 7


class VideoStatus(models.TextChoices):
    """影片審核狀態（上課十分鐘影片、動態影片共用）：上傳後先「審核中」，管理員通過才會公開。"""

    PENDING = "pending", "審核中"
    APPROVED = "approved", "已上架"
    REJECTED = "rejected", "未通過"


class TeachingStyle(models.Model):
    """教學風格標籤（例如「重觀念理解」「會定期回報家長」）。老師可以選多個，家長可以用來篩選。
    預設標籤由 migration 建立，之後可以在後台新增。"""

    name = models.CharField(max_length=20, unique=True, verbose_name="名稱")
    order = models.PositiveSmallIntegerField(default=0, verbose_name="排序")

    class Meta:
        verbose_name = "教學風格"
        verbose_name_plural = "教學風格"
        ordering = ("order", "id")

    def __str__(self):
        return self.name


class City(models.TextChoices):
    """全台 22 個縣市，由北到南、再到離島。"""

    TAIPEI = "taipei", "台北市"
    NEW_TAIPEI = "new_taipei", "新北市"
    KEELUNG = "keelung", "基隆市"
    TAOYUAN = "taoyuan", "桃園市"
    HSINCHU_CITY = "hsinchu_city", "新竹市"
    HSINCHU_COUNTY = "hsinchu_county", "新竹縣"
    MIAOLI = "miaoli", "苗栗縣"
    TAICHUNG = "taichung", "台中市"
    CHANGHUA = "changhua", "彰化縣"
    NANTOU = "nantou", "南投縣"
    YUNLIN = "yunlin", "雲林縣"
    CHIAYI_CITY = "chiayi_city", "嘉義市"
    CHIAYI_COUNTY = "chiayi_county", "嘉義縣"
    TAINAN = "tainan", "台南市"
    KAOHSIUNG = "kaohsiung", "高雄市"
    PINGTUNG = "pingtung", "屏東縣"
    YILAN = "yilan", "宜蘭縣"
    HUALIEN = "hualien", "花蓮縣"
    TAITUNG = "taitung", "台東縣"
    PENGHU = "penghu", "澎湖縣"
    KINMEN = "kinmen", "金門縣"
    LIENCHIANG = "lienchiang", "連江縣"
    OTHER = "other", "其他縣市"  # 舊資料用；選單已經不列出


# 選單用的縣市（不含舊的「其他縣市」）
CITY_CHOICES = [choice for choice in City.choices if choice[0] != City.OTHER]


class District(models.Model):
    """鄉鎮市區。資料由 migration 建立（見 districts.py），不用在後台維護。"""

    city = models.CharField(max_length=20, choices=CITY_CHOICES, verbose_name="縣市")
    name = models.CharField(max_length=10, verbose_name="鄉鎮市區")
    order = models.PositiveSmallIntegerField(verbose_name="排序")

    class Meta:
        verbose_name = "鄉鎮市區"
        verbose_name_plural = "鄉鎮市區"
        ordering = ("order",)
        constraints = [models.UniqueConstraint(fields=("city", "name"), name="unique_district_per_city")]

    def __str__(self):
        return f"{self.get_city_display()}{self.name}"


def group_districts(districts):
    """把一串行政區依縣市分組：[(縣市代碼, 縣市名稱, [行政區, ...]), ...]"""
    groups = {}
    for district in districts:
        groups.setdefault(district.city, []).append(district)
    return [(city, City(city).label, items) for city, items in groups.items()]


class TutorProfile(models.Model):
    """老師檔案：一位 User 最多一份（一對一）。有這份檔案的人就是老師。"""

    class EducationLevel(models.TextChoices):
        HIGH_SCHOOL = "high_school", "高中職"
        ASSOCIATE = "associate", "專科"
        BACHELOR = "bachelor", "大學"
        MASTER = "master", "碩士"
        DOCTOR = "doctor", "博士"

    class EducationStatus(models.TextChoices):
        STUDYING = "studying", "在學"
        GRADUATED = "graduated", "畢業"

    class TeachingMode(models.TextChoices):
        ONLINE = "online", "線上"
        IN_PERSON = "in_person", "面授"
        BOTH = "both", "線上、面授皆可"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="tutor_profile",
        verbose_name="使用者",
    )
    # 頭貼：選填，不用審核；沒有上傳就顯示名字的第一個字
    avatar = models.ImageField(upload_to=RandomName("tutors/avatars"), blank=True, verbose_name="頭貼")
    headline = models.CharField(
        max_length=60,
        verbose_name="一句話介紹",
        help_text="例如：讓數學不再可怕的台大電機學長",
    )
    bio = models.TextField(max_length=5000, verbose_name="自我介紹與教學方式")
    school = models.CharField(max_length=100, verbose_name="學校")
    # 高中職不用填系所，所以可以空白
    department = models.CharField(max_length=100, blank=True, verbose_name="系所")
    education_level = models.CharField(
        max_length=20,
        choices=EducationLevel.choices,
        default=EducationLevel.BACHELOR,
        verbose_name="最高學歷",
    )
    education_status = models.CharField(
        max_length=20,
        choices=EducationStatus.choices,
        default=EducationStatus.GRADUATED,
        verbose_name="在學／畢業",
    )
    is_verified = models.BooleanField(
        default=False,
        verbose_name="已認證",
        help_text="管理員審核學生證或畢業證書後打勾。修改學歷時會自動取消，需要重新審核。",
    )
    years_of_experience = models.PositiveSmallIntegerField(
        default=0,
        validators=[MaxValueValidator(50)],
        verbose_name="教學年資（年）",
    )
    # 時薪是一個區間：不同科目、年級的收費可能不同
    hourly_rate_min = models.PositiveIntegerField(
        validators=[MinValueValidator(100), MaxValueValidator(5000)],
        verbose_name="最低時薪",
    )
    hourly_rate_max = models.PositiveIntegerField(
        validators=[MinValueValidator(100), MaxValueValidator(5000)],
        verbose_name="最高時薪",
    )
    city = models.CharField(max_length=20, choices=City.choices, verbose_name="主要上課縣市")
    # 可以面授的地區，能跨縣市（例如台北市大安區＋新北市板橋區）；純線上的老師不用填
    districts = models.ManyToManyField(District, blank=True, related_name="tutors", verbose_name="可面授地區")
    teaching_mode = models.CharField(
        max_length=20,
        choices=TeachingMode.choices,
        default=TeachingMode.BOTH,
        verbose_name="上課方式",
    )
    subjects = models.ManyToManyField(
        Subject,
        related_name="tutors",
        verbose_name="可教科目",
    )
    teaching_styles = models.ManyToManyField(
        TeachingStyle,
        blank=True,
        related_name="tutors",
        verbose_name="教學風格",
    )
    # 上課十分鐘影片：放在個人頁最上面，讓家長先看到老師怎麼教（燭光家教網的核心）
    trial_video = models.FileField(
        upload_to=RandomName("tutors/trial_videos"), blank=True, verbose_name="上課十分鐘影片",
    )
    trial_video_caption = models.CharField(
        max_length=300, blank=True, verbose_name="上課十分鐘影片說明", help_text="老師對這部影片的說明，顯示在影片下方。",
    )
    trial_video_status = models.CharField(
        max_length=20, choices=VideoStatus.choices, default=VideoStatus.PENDING, verbose_name="上課十分鐘影片審核",
    )
    trial_video_note = models.CharField(
        max_length=200, blank=True, verbose_name="上課十分鐘影片審核說明", help_text="退回時寫原因，會寄給老師。",
    )
    trial_video_rejected_at = models.DateTimeField(
        null=True, blank=True, verbose_name="上課十分鐘影片退回／下架時間", help_text="7 天內沒有申訴就自動刪除影片。",
    )
    trial_video_appeal = models.CharField(
        max_length=300, blank=True, verbose_name="上課十分鐘影片申訴內容", help_text="老師申訴後暫停自動刪除，等管理員處理。",
    )
    # 剛上傳的原始檔：放在私密空間，背景壓成 720p 後才會變成上面的 trial_video，原始檔接著刪除
    trial_video_raw = models.FileField(
        upload_to=RandomName("tutors/trial_raw"), storage=get_private_storage, blank=True, verbose_name="上課十分鐘影片原始檔",
    )
    trial_video_raw_caption = models.CharField(max_length=300, blank=True, verbose_name="新影片的說明")
    trial_video_job = models.CharField(
        max_length=20, choices=[("processing", "處理中"), ("failed", "處理失敗")], blank=True, verbose_name="上課十分鐘影片處理狀態",
    )
    trial_video_job_at = models.DateTimeField(null=True, blank=True, verbose_name="上課十分鐘影片開始處理時間")
    trial_video_job_error = models.CharField(max_length=200, blank=True, verbose_name="上課十分鐘影片處理失敗原因")
    is_accepting = models.BooleanField(default=True, verbose_name="開放接案")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="建立時間")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新時間")

    class Meta:
        verbose_name = "老師檔案"
        verbose_name_plural = "老師檔案"
        ordering = ("-created_at",)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(hourly_rate_min__lte=models.F("hourly_rate_max")),
                name="rate_min_not_above_max",
                violation_error_message="最高時薪不能低於最低時薪。",
            ),
        ]

    def __str__(self):
        return self.display_name

    @property
    def education(self):
        """例如：國立臺灣大學 數學系（大學畢業）、建國高中（高中職在學）"""
        place = f"{self.school} {self.department}".strip()
        return f"{place}（{self.education_label}）"

    @property
    def education_label(self):
        return f"{self.get_education_level_display()}{self.get_education_status_display()}"

    @property
    def rate_display(self):
        if self.hourly_rate_min == self.hourly_rate_max:
            return f"${self.hourly_rate_min:,}"
        return f"${self.hourly_rate_min:,}–{self.hourly_rate_max:,}"

    @property
    def display_name(self):
        return self.user.display_name

    @property
    def has_public_trial_video(self):
        """有影片而且審核通過，才會公開顯示。"""
        return bool(self.trial_video) and self.trial_video_status == VideoStatus.APPROVED

    @property
    def areas(self):
        """可面授地區依縣市分組，主要上課縣市排最前面；整個縣市都選就顯示「全區」。"""
        groups = group_districts(self.districts.all())
        groups.sort(key=lambda group: group[0] != self.city)
        return [
            {"city": label, "names": [d.name for d in items], "all": len(items) == len(DISTRICTS[city])}
            for city, label, items in groups
        ]

    @property
    def area_label(self):
        """老師卡片上的一行地區，例如：台北市大安區、信義區等 5 區＋新北市"""
        areas = self.areas
        if not areas:
            return self.get_city_display()
        first, *others = areas
        if first["all"]:
            text = f"{first['city']}全區"
        else:
            text = first["city"] + "、".join(first["names"][:2])
            if len(first["names"]) > 2:
                text += f"等 {len(first['names'])} 區"
        return "＋".join([text, *(area["city"] for area in others)])

    @property
    def trial_video_delete_at(self):
        """申訴期限，也是自動刪除的時間。沒有退回時間（舊資料）或已經申訴的，不會自動刪除。"""
        if self.trial_video_status != VideoStatus.REJECTED or not self.trial_video_rejected_at or self.trial_video_appeal:
            return None
        return self.trial_video_rejected_at + timedelta(days=TRIAL_VIDEO_APPEAL_DAYS)

    @property
    def can_appeal_trial_video(self):
        """被退回或下架、還沒申訴過，而且沒有超過期限。"""
        return bool(
            self.trial_video
            and self.trial_video_delete_at
            and timezone.now() < self.trial_video_delete_at
        )

    @property
    def initial(self):
        return self.display_name[:1].upper()


# 「推薦」排序：有上架上課十分鐘影片的優先，再來是學歷已認證，最後看加入時間（列表預設排序、首頁推薦共用）
RECOMMENDED_ORDER = (
    models.Case(
        models.When(models.Q(trial_video_status=VideoStatus.APPROVED) & ~models.Q(trial_video=""), then=0),
        default=1,
        output_field=models.IntegerField(),
    ),
    "-is_verified",
    "-created_at",
)


class VerificationRequest(models.Model):
    """老師身分認證：上傳學生證（在學）或畢業證書（畢業），由管理員在後台審核。

    證件是敏感個資：存在 private_media/，沒有公開網址，只有管理員能透過 View 看；
    審核完成（通過或退回）就刪除檔案，只留下審核紀錄。
    """

    class Status(models.TextChoices):
        PENDING = "pending", "審核中"
        APPROVED = "approved", "已通過"
        REJECTED = "rejected", "未通過"

    tutor = models.ForeignKey(
        TutorProfile,
        on_delete=models.CASCADE,
        related_name="verifications",
        verbose_name="老師",
    )
    document = models.FileField(
        upload_to=RandomName("verification"),
        storage=get_private_storage,
        blank=True,
        verbose_name="證件檔案",
    )
    education_snapshot = models.CharField(
        max_length=200,
        verbose_name="申請時填寫的學歷",
        help_text="審核時對照證件上的學校、系所是否相符。",
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, verbose_name="狀態",
    )
    admin_note = models.CharField(
        max_length=200, blank=True, verbose_name="審核說明",
        help_text="未通過時寫給老師看的原因，例如「照片模糊，看不清楚學校名稱」。",
    )
    submitted_at = models.DateTimeField(auto_now_add=True, verbose_name="申請時間")
    reviewed_at = models.DateTimeField(null=True, blank=True, verbose_name="審核時間")
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="審核者",
    )

    class Meta:
        verbose_name = "身分認證申請"
        verbose_name_plural = "身分認證申請"
        ordering = ("-submitted_at",)
        constraints = [
            # 同一位老師同時只能有一筆審核中的申請
            models.UniqueConstraint(
                fields=("tutor",),
                condition=models.Q(status="pending"),
                name="one_pending_verification_per_tutor",
            ),
        ]

    def __str__(self):
        return f"{self.tutor.display_name}（{self.get_status_display()}）"

    def finish(self, status, reviewer, note=""):
        """審核完成：更新狀態、老師的標章，並刪除證件檔案。"""
        self.status = status
        self.admin_note = note
        self.reviewed_at = timezone.now()
        self.reviewed_by = reviewer
        if self.document:
            self.document.delete(save=False)
        self.save()
        if status == self.Status.APPROVED:
            TutorProfile.objects.filter(pk=self.tutor_id).update(is_verified=True)


class TutorPost(models.Model):
    """老師主頁的動態：一段文字，可以附一張照片或一部影片（二選一）。"""

    tutor = models.ForeignKey(
        TutorProfile,
        on_delete=models.CASCADE,
        related_name="posts",
        verbose_name="老師",
    )
    body = models.TextField(max_length=3000, blank=True, verbose_name="內容")
    image = models.ImageField(upload_to=RandomName("posts/images"), blank=True, verbose_name="照片")
    video = models.FileField(upload_to=RandomName("posts/videos"), blank=True, verbose_name="影片")
    video_status = models.CharField(
        max_length=20, choices=VideoStatus.choices, default=VideoStatus.PENDING, verbose_name="影片審核",
    )
    video_note = models.CharField(
        max_length=200, blank=True, verbose_name="影片審核說明", help_text="退回時寫原因，會寄給老師。",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="發布時間")

    class Meta:
        verbose_name = "老師動態"
        verbose_name_plural = "老師動態"
        ordering = ("-created_at", "-id")

    def __str__(self):
        return f"{self.tutor.display_name}：{self.body[:20] or '（照片／影片）'}"

    @property
    def is_public(self):
        """沒有影片的動態直接公開；有影片的要等審核通過。"""
        return not self.video or self.video_status == VideoStatus.APPROVED


class TutorMaterial(models.Model):
    """老師自己做的教材、筆記：所有人看得到清單，登入後才能下載。"""

    tutor = models.ForeignKey(
        TutorProfile, on_delete=models.CASCADE, related_name="materials", verbose_name="老師",
    )
    title = models.CharField(max_length=100, verbose_name="標題")
    file = models.FileField(upload_to=RandomName("tutors/materials"), verbose_name="檔案")
    size = models.PositiveIntegerField(default=0, verbose_name="檔案大小（bytes）")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="上傳時間")

    class Meta:
        verbose_name = "老師教材"
        verbose_name_plural = "老師教材"
        ordering = ("-created_at", "-id")

    def __str__(self):
        return self.title

    @property
    def extension(self):
        return self.file.name.rsplit(".", 1)[-1].lower()

    @property
    def kind(self):
        return {"pdf": "PDF", "docx": "Word", "pptx": "PPT", "txt": "文字"}.get(self.extension, "檔案")

    @property
    def filename(self):
        return f"{self.title}.{self.extension}"


class VideoReview(TutorPost):
    """後台「影片審核」入口用的代理模型（不會多一張資料表）。

    打開後是一個獨立頁面，把待審核的上課十分鐘影片和動態影片放在一起（見 admin.py 的 VideoReviewAdmin）。
    """

    class Meta:
        proxy = True
        verbose_name = "影片審核"
        verbose_name_plural = "影片審核"


@receiver(post_delete, sender=TutorPost)
@receiver(post_delete, sender=TutorMaterial)
@receiver(post_delete, sender=VerificationRequest)
@receiver(post_delete, sender=TutorProfile)
def delete_uploaded_files(sender, instance, **kwargs):
    """資料刪除後，一起刪掉硬碟上的檔案（包含刪除老師檔案時連帶刪除的貼文與上課十分鐘影片）。"""
    for name in ("image", "video", "document", "trial_video", "trial_video_raw", "avatar", "file"):
        file = getattr(instance, name, None)
        if file:
            file.delete(save=False)
