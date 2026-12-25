from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.cache import cache
from django.core.paginator import Paginator
from django.db.models import Avg, Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.cache import patch_vary_headers
from django.views import View

from apps.core import modes
from apps.core.files import private_file_response
from apps.core.uploads import limit_mb
from apps.matching.models import MatchRequest, Review
from apps.matching.notifications import notify_admins

from . import cache as tutor_cache
from . import moderation
from .forms import TrialVideoForm, TutorPostForm, TutorProfileForm, VerificationForm
from .models import Subject, TeachingStyle, TutorPost, TutorProfile, VerificationRequest, VideoStatus

SORT_OPTIONS = {
    "rating": ("評價最高", ("-avg_rating", "-review_count", "-created_at")),
    "price_low": ("時薪由低到高", ("hourly_rate_min", "hourly_rate_max", "-created_at")),
    "price_high": ("時薪由高到低", ("-hourly_rate_max", "-hourly_rate_min", "-created_at")),
    "experience": ("年資最多", ("-years_of_experience", "-created_at")),
    "newest": ("最新加入", ("-created_at",)),
}


# 教學經驗區間：網址參數 → (顯示文字, 最少年資, 最多年資)
EXPERIENCE_RANGES = {
    "0": ("未滿 1 年", 0, 0),
    "1-2": ("1–2 年", 1, 2),
    "3-5": ("3–5 年", 3, 5),
    "6-10": ("6–10 年", 6, 10),
    "11-": ("10 年以上", 11, None),
}


def with_rating(queryset):
    """替老師加上平均評分與評價數（透過 媒合邀請 → 評價 的關聯計算）。"""
    return queryset.annotate(
        avg_rating=Avg("received_requests__review__rating"),
        review_count=Count("received_requests__review", distinct=True),
    )


class TutorListView(View):
    """老師列表：用查詢參數搜尋、篩選與排序。"""

    def get(self, request):
        params = {
            "q": request.GET.get("q", "").strip(),
            "subject": request.GET.get("subject", ""),
            "level": request.GET.get("level", ""),
            "city": request.GET.get("city", ""),
            "mode": request.GET.get("mode", ""),
            "max_rate": request.GET.get("max_rate", "").strip(),
            "verified": request.GET.get("verified", ""),
            "exp": request.GET.get("exp", ""),
            "style": request.GET.get("style", ""),
            "video": request.GET.get("video", ""),
            "sort": request.GET.get("sort", "rating"),
        }

        if params["sort"] not in SORT_OPTIONS:
            params["sort"] = "rating"
        page = self.get_page(params, request.GET.get("page") or "1")

        # 換頁時保留目前的篩選條件
        query = request.GET.copy()
        query.pop("page", None)

        active_filters = any(
            params[key] for key in ("q", "subject", "level", "city", "mode", "max_rate", "verified", "exp", "style", "video")
        )

        context = {
            "page": page,
            "params": params,
            "querystring": query.urlencode(),
            "active_filters": active_filters,
            "subjects": self.get_subjects(),
            "styles": self.get_styles(),
            "levels": Subject.Level.choices,
            "cities": TutorProfile.City.choices,
            "experience_ranges": [(key, label) for key, (label, _, _) in EXPERIENCE_RANGES.items()],
            "sort_options": [(key, label) for key, (label, _) in SORT_OPTIONS.items()],
        }
        if request.headers.get("X-Requested-With") == "fetch":
            # Ajax 請求：只回傳結果區，給 tutor_list.js 替換畫面
            response = render(request, "tutors/_tutor_results.html", context)
        else:
            response = render(request, "tutors/tutor_list.html", context)
        # 同一個網址會依請求方式回傳整頁或片段：告訴瀏覽器分開快取，
        # 避免按「上一頁」時只顯示出沒有版面的片段
        patch_vary_headers(response, ["X-Requested-With"])
        return response

    PER_PAGE = 9

    def filter_tutors(self, params):
        """依搜尋條件篩選、排序老師（這段最花時間，所以結果會被快取）。"""
        tutors = with_rating(
            TutorProfile.objects.filter(is_accepting=True)
            .select_related("user")
            .prefetch_related("subjects", "teaching_styles")
        )

        if params["q"]:
            keyword = params["q"]
            matched_ids = TutorProfile.objects.filter(
                Q(headline__icontains=keyword)
                | Q(bio__icontains=keyword)
                | Q(school__icontains=keyword)
                | Q(department__icontains=keyword)
                | Q(user__display_name__icontains=keyword)
                | Q(subjects__name__icontains=keyword)
            ).values("id")
            tutors = tutors.filter(id__in=matched_ids)
        if params["subject"].isdigit():
            tutors = tutors.filter(id__in=Subject.objects.filter(id=params["subject"]).values("tutors"))
        if params["level"].isdigit():
            tutors = tutors.filter(id__in=Subject.objects.filter(level=params["level"]).values("tutors"))
        if params["city"] in TutorProfile.City.values:
            tutors = tutors.filter(city=params["city"])
        if params["mode"] == TutorProfile.TeachingMode.ONLINE:
            tutors = tutors.exclude(teaching_mode=TutorProfile.TeachingMode.IN_PERSON)
        elif params["mode"] == TutorProfile.TeachingMode.IN_PERSON:
            tutors = tutors.exclude(teaching_mode=TutorProfile.TeachingMode.ONLINE)
        if params["max_rate"].isdigit():
            # 預算內：老師的最低時薪不超過預算
            tutors = tutors.filter(hourly_rate_min__lte=int(params["max_rate"]))

        if params["exp"] in EXPERIENCE_RANGES:
            _, low, high = EXPERIENCE_RANGES[params["exp"]]
            tutors = tutors.filter(years_of_experience__gte=low)
            if high is not None:
                tutors = tutors.filter(years_of_experience__lte=high)
        if params["verified"] == "1":
            tutors = tutors.filter(is_verified=True)
        if params["style"].isdigit():
            tutors = tutors.filter(id__in=TeachingStyle.objects.filter(id=params["style"]).values("tutors"))
        if params["video"] == "1":
            # 只算審核通過的試教影片
            tutors = tutors.exclude(trial_video="").filter(trial_video_status=VideoStatus.APPROVED)

        tutors = tutors.order_by(*SORT_OPTIONS[params["sort"]][1])

        return tutors

    def get_page(self, params, page_number):
        """先查快取；沒有才真的查資料庫，並把結果（老師 id 與總數）存進快取。"""
        key = tutor_cache.list_key(params, page_number)
        cached = cache.get(key)
        if cached is None:
            real_page = Paginator(self.filter_tutors(params), self.PER_PAGE).get_page(page_number)
            tutors_on_page = list(real_page.object_list)
            cached = {
                "ids": [tutor.id for tutor in tutors_on_page],
                "count": real_page.paginator.count,
                "number": real_page.number,
            }
            cache.set(key, cached, tutor_cache.LIST_TIMEOUT)
        else:
            # 快取命中：只用 id 撈這一頁的老師（主鍵查詢很快），內容永遠是最新的
            found = with_rating(
                TutorProfile.objects.filter(id__in=cached["ids"])
                .select_related("user")
                .prefetch_related("subjects", "teaching_styles")
            ).in_bulk()
            tutors_on_page = [found[i] for i in cached["ids"] if i in found]

        # 用「總筆數」做出一個分頁物件，給模板顯示頁碼；內容換成這一頁的老師
        page = Paginator(range(cached["count"]), self.PER_PAGE).get_page(cached["number"])
        page.object_list = tutors_on_page
        return page

    def get_styles(self):
        """篩選選單的教學風格（很少變動，放進快取）。"""
        key = tutor_cache.styles_key()
        styles = cache.get(key)
        if styles is None:
            styles = list(TeachingStyle.objects.all())
            cache.set(key, styles, tutor_cache.LIST_TIMEOUT)
        return styles

    def get_subjects(self):
        """篩選選單的科目：官方科目，加上至少有一位老師在教的自訂科目。"""
        key = tutor_cache.subjects_key()
        subjects = cache.get(key)
        if subjects is None:
            subjects = list(Subject.objects.filter(Q(is_custom=False) | Q(tutors__isnull=False)).distinct())
            cache.set(key, subjects, tutor_cache.LIST_TIMEOUT)
        return subjects


class TutorDetailView(View):
    """老師詳細頁：用路徑參數找到一位老師。"""

    def get(self, request, tutor_id, post_form=None, trial_video_form=None, status=200):
        tutor = get_object_or_404(
            with_rating(
                TutorProfile.objects.select_related("user").prefetch_related("subjects", "teaching_styles")
            ),
            id=tutor_id,
        )
        reviews = (
            Review.objects.filter(match_request__tutor=tutor)
            .select_related("match_request__student", "match_request__subject")
        )

        is_owner = request.user.is_authenticated and tutor.user_id == request.user.id
        pending_request = None
        accepted_request = None
        if request.user.is_authenticated and not is_owner:
            my_requests = MatchRequest.objects.filter(student=request.user, tutor=tutor)
            pending_request = my_requests.filter(status=MatchRequest.Status.PENDING).first()
            accepted_request = my_requests.filter(status=MatchRequest.Status.ACCEPTED).first()

        context = {
            "tutor": tutor,
            "reviews": reviews,
            # 別人只看得到公開的動態（有影片的要審核通過）；老師自己看得到全部，並顯示審核狀態
            "posts": tutor.posts.all() if is_owner else tutor.posts.filter(Q(video="") | Q(video_status=VideoStatus.APPROVED)),
            "is_owner": is_owner,
            "pending_request": pending_request,
            "accepted_request": accepted_request,
        }
        if is_owner:
            context["trial_video_form"] = trial_video_form or TrialVideoForm(tutor=tutor)
            context["post_form"] = post_form or TutorPostForm()
            context["upload_limits"] = TutorPostForm.limits()
            context["post_quota"] = TutorPostForm.quota(tutor)
            context["verification"] = tutor.verifications.first()
        return render(request, "tutors/tutor_detail.html", context, status=status)


class TutorProfileCreateView(LoginRequiredMixin, View):
    """成為老師：替目前登入的使用者建立老師檔案。"""

    template_name = "tutors/tutor_form.html"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and hasattr(request.user, "tutor_profile"):
            messages.info(request, "你已經有老師檔案了，可以在這裡修改。")
            return redirect("tutors:profile-edit")
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        return render(request, self.template_name, {"form": TutorProfileForm(user=request.user), "is_create": True})

    def post(self, request):
        form = TutorProfileForm(request.POST, request.FILES, user=request.user)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form, "is_create": True}, status=400)

        tutor = form.save(commit=False)
        tutor.user = request.user  # 擁有者一律是目前登入的人，不從表單接收
        tutor.save()
        form.save_m2m()
        form.save_contact()
        modes.set_mode(request, modes.TEACHER)
        notify_admins(
            f"新老師 {tutor.display_name} 加入了",
            [f"{tutor.display_name} 建立了老師檔案。", f"一句話介紹：{tutor.headline}", f"學歷：{tutor.education}"],
            reverse("admin:tutors_tutorprofile_change", args=[tutor.id]),
        )
        messages.success(request, "老師檔案建立完成！學生現在可以找到你了。")
        return redirect("tutors:detail", tutor_id=tutor.id)


class TutorProfileUpdateView(LoginRequiredMixin, View):
    """編輯自己的老師檔案：只會拿到 request.user 自己的那一份。"""

    template_name = "tutors/tutor_form.html"

    def get_tutor(self, request):
        return TutorProfile.objects.filter(user=request.user).first()

    def get(self, request):
        tutor = self.get_tutor(request)
        if tutor is None:
            return redirect("tutors:profile-create")
        return render(request, self.template_name, {"form": TutorProfileForm(instance=tutor, user=request.user), "tutor": tutor})

    def post(self, request):
        tutor = self.get_tutor(request)
        if tutor is None:
            return redirect("tutors:profile-create")

        education_before = tutor.education
        form = TutorProfileForm(request.POST, request.FILES, instance=tutor, user=request.user)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form, "tutor": tutor}, status=400)

        tutor = form.save()
        form.save_contact()
        if tutor.is_verified and tutor.education != education_before:
            # 認證的是「舊的學歷」，改了學歷就要重新審核
            tutor.is_verified = False
            tutor.save(update_fields=["is_verified"])
            messages.info(request, "你修改了學歷，「學歷已認證」標章先拿掉了。重新上傳證件，審核通過後就會恢復。")
        messages.success(request, "老師檔案已更新。")
        return redirect("tutors:detail", tutor_id=tutor.id)


class TutorProfileDeleteView(LoginRequiredMixin, View):
    """刪除自己的老師檔案：GET 顯示確認頁，POST 才真的刪除。"""

    template_name = "tutors/tutor_confirm_delete.html"

    def get_tutor(self, request):
        return TutorProfile.objects.filter(user=request.user).first()

    def get(self, request):
        tutor = self.get_tutor(request)
        if tutor is None:
            return redirect("tutors:profile-create")
        requests = MatchRequest.objects.filter(tutor=tutor)
        context = {
            "tutor": tutor,
            # 讓老師知道刪除後會一起消失的資料（on_delete=CASCADE）
            "pending_count": requests.filter(status=MatchRequest.Status.PENDING).count(),
            "accepted_count": requests.filter(status=MatchRequest.Status.ACCEPTED).count(),
            "review_count": Review.objects.filter(match_request__tutor=tutor).count(),
            "message_count": tutor.received_requests.aggregate(total=Count("messages"))["total"],
        }
        return render(request, self.template_name, context)

    def post(self, request):
        tutor = self.get_tutor(request)
        if tutor is None:
            return redirect("tutors:profile-create")
        tutor.delete()
        messages.success(request, "老師檔案已刪除。你的帳號還在，之後想教學可以重新建立。")
        return redirect("core:home")


def get_own_tutor(request):
    return TutorProfile.objects.filter(user=request.user).first()


class TutorVerificationView(LoginRequiredMixin, View):
    """老師申請身分認證：在學上傳學生證，畢業上傳畢業證書。"""

    template_name = "tutors/verification.html"

    def render_page(self, request, tutor, form, status=200):
        context = {
            "tutor": tutor,
            "form": form,
            "history": tutor.verifications.all()[:5],
            "pending": tutor.verifications.filter(status=VerificationRequest.Status.PENDING).first(),
            "is_student": tutor.education_status == TutorProfile.EducationStatus.STUDYING,
            "limit_mb": limit_mb("document"),
        }
        return render(request, self.template_name, context, status=status)

    def get(self, request):
        tutor = get_own_tutor(request)
        if tutor is None:
            return redirect("tutors:profile-create")
        return self.render_page(request, tutor, VerificationForm())

    def post(self, request):
        tutor = get_own_tutor(request)
        if tutor is None:
            return redirect("tutors:profile-create")
        if tutor.is_verified or tutor.verifications.filter(status=VerificationRequest.Status.PENDING).exists():
            messages.info(request, "你已經認證過，或是還有一筆申請在審核中。")
            return redirect("tutors:verify")

        form = VerificationForm(request.POST, request.FILES)
        if not form.is_valid():
            return self.render_page(request, tutor, form, status=400)

        VerificationRequest.objects.create(
            tutor=tutor,
            document=form.cleaned_data["document"],
            education_snapshot=tutor.education,
        )
        notify_admins(
            f"{tutor.display_name} 申請學歷認證",
            [f"{tutor.display_name} 上傳了證件，等你審核。", f"填寫的學歷：{tutor.education}"],
            reverse("admin:tutors_verificationrequest_changelist") + "?status__exact=pending",
        )
        messages.success(request, "證件已送出！審核通過後，你的檔案會出現「學歷已認證」標章。")
        return redirect("tutors:verify")


class VerificationDocumentView(LoginRequiredMixin, View):
    """證件檔案只給「有權限查看認證申請」的管理員看；其他人（包含老師本人）一律 404。"""

    def get(self, request, verification_id):
        if not request.user.has_perm("tutors.view_verificationrequest"):
            raise Http404
        verification = get_object_or_404(VerificationRequest, id=verification_id)
        if not verification.document:
            raise Http404("審核完成後，證件檔案已經刪除。")
        return private_file_response(verification.document)


class TutorPostCreateView(LoginRequiredMixin, View):
    """在自己的主頁發動態。"""

    def post(self, request):
        tutor = get_own_tutor(request)
        if tutor is None:
            return redirect("tutors:profile-create")
        form = TutorPostForm(request.POST, request.FILES, tutor=tutor)
        if not form.is_valid():
            # 顯示同一頁並保留剛剛打的文字（上傳的檔案瀏覽器不會保留，需要重選）
            return TutorDetailView().get(request, tutor.id, post_form=form, status=400)
        post = form.save(commit=False)
        post.tutor = tutor
        # 動態不能放影片，所以不用審核，直接公開
        post.video_status = VideoStatus.APPROVED
        post.save()
        messages.success(request, "動態已發布！")
        return redirect(f"{reverse('tutors:detail', args=[tutor.id])}#post-{post.id}")


class TutorPostDeleteView(LoginRequiredMixin, View):
    """刪除自己的動態：只查得到自己的，別人的一律 404。"""

    def post(self, request, post_id):
        post = get_object_or_404(TutorPost, id=post_id, tutor__user=request.user)
        tutor_id = post.tutor_id
        post.delete()
        messages.info(request, "動態已刪除。")
        return redirect(f"{reverse('tutors:detail', args=[tutor_id])}#posts")


class TrialVideoUploadView(LoginRequiredMixin, View):
    """老師上傳或換掉自己的試教影片、修改影片說明（換新影片時，舊檔案一起刪掉）。

    影片或說明有任何更動都要重新審核，通過前不會公開。
    """

    def post(self, request):
        tutor = get_own_tutor(request)
        if tutor is None:
            return redirect("tutors:profile-create")
        form = TrialVideoForm(request.POST, request.FILES, tutor=tutor)
        if not form.is_valid():
            return TutorDetailView().get(request, tutor.id, trial_video_form=form, status=400)
        new_video = form.cleaned_data["trial_video"]
        caption = form.cleaned_data["caption"]
        if not new_video and caption == tutor.trial_video_caption:
            messages.info(request, "內容沒有變更。")
            return redirect("tutors:detail", tutor_id=tutor.id)

        old_video = tutor.trial_video.name if (new_video and tutor.trial_video) else ""
        if new_video:
            tutor.trial_video = new_video
        tutor.trial_video_caption = caption
        tutor.trial_video_status = VideoStatus.PENDING
        tutor.trial_video_note = ""
        tutor.trial_video_rejected_at = None
        tutor.trial_video_appeal = ""
        tutor.save(update_fields=[
            "trial_video", "trial_video_caption", "trial_video_status", "trial_video_note",
            "trial_video_rejected_at", "trial_video_appeal", "updated_at",
        ])
        if old_video:
            tutor.trial_video.storage.delete(old_video)
        notify_admins(
            f"{tutor.display_name} 的試教影片等你審核",
            [
                f"{tutor.display_name} {'上傳了試教影片' if new_video else '修改了試教影片的說明'}，等你審核。",
                *([f"影片說明：{caption}"] if caption else []),
            ],
            reverse("admin:tutors_videoreview_changelist") + "?status=pending",
        )
        if new_video:
            messages.success(request, "試教影片已上傳！審核通過後就會出現在你的個人頁和列表上，我們會寄信通知你。")
        else:
            messages.success(request, "影片說明已更新！重新審核通過後就會公開，我們會寄信通知你。")
        return redirect("tutors:detail", tutor_id=tutor.id)


class TrialVideoAppealView(LoginRequiredMixin, View):
    """老師對被退回或下架的試教影片提出申訴（7 天內、每次退回限一次）。"""

    def post(self, request):
        tutor = get_own_tutor(request)
        if tutor is None:
            raise Http404
        text = request.POST.get("appeal", "").strip()[:300]
        if not text:
            messages.error(request, "請寫下申訴的理由。")
        elif moderation.appeal_trial_video(tutor, text):
            notify_admins(
                f"{tutor.display_name} 對試教影片提出申訴",
                [f"{tutor.display_name} 提出申訴，影片會保留到你處理為止。", f"申訴理由：{text}"],
                reverse("admin:tutors_videoreview_changelist") + "?status=rejected",
            )
            messages.success(request, "已送出申訴！處理期間影片會保留，結果會寄信通知你。")
        else:
            messages.error(request, "這部影片目前不能申訴（可能已超過期限或已經申訴過）。")
        return redirect("tutors:detail", tutor_id=tutor.id)


class TrialVideoDeleteView(LoginRequiredMixin, View):
    """老師刪除自己的試教影片。"""

    def post(self, request):
        tutor = get_own_tutor(request)
        if tutor is None:
            raise Http404
        if tutor.trial_video:
            tutor.trial_video.delete(save=False)
            tutor.trial_video = ""
            tutor.save(update_fields=["trial_video", "updated_at"])
            messages.info(request, "已刪除試教影片。")
        return redirect("tutors:detail", tutor_id=tutor.id)
