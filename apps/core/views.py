from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import TemplateView

from apps.matching.models import MatchRequest
from apps.tutors import areas
from apps.tutors.models import RECOMMENDED_ORDER, Subject, TutorProfile, VideoStatus

from . import modes


class HomeView(TemplateView):
    template_name = "core/home.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["stats"] = {
            "tutors": TutorProfile.objects.filter(is_accepting=True).count(),
            "subjects": Subject.objects.count(),
            "matches": MatchRequest.objects.filter(status=MatchRequest.Status.ACCEPTED).count(),
        }
        context["featured_tutors"] = (
            TutorProfile.objects.filter(is_accepting=True)
            .select_related("user")
            .prefetch_related("subjects", "teaching_styles", "districts")
            .order_by(*RECOMMENDED_ORDER)[:3]
        )
        context["area_links"] = areas.links()
        # 首頁最下方：審核通過的上課十分鐘影片（最新 6 部）
        context["trial_videos"] = (
            TutorProfile.objects.filter(is_accepting=True, trial_video_status=VideoStatus.APPROVED)
            .exclude(trial_video="")
            .select_related("user")
            .prefetch_related("subjects")
            .order_by("-updated_at")[:6]
        )
        return context


class TeachView(TemplateView):
    """「想當家教」介紹頁：不用登入就能看，搜尋引擎也找得到。"""

    template_name = "core/teach.html"


def robots_txt(request):
    """告訴搜尋引擎哪些頁面不用看，以及網站地圖在哪裡。"""
    lines = [
        "User-agent: *",
        "Disallow: /admin/",
        "Disallow: /accounts/",
        "",
        f"Sitemap: {request.build_absolute_uri(reverse('sitemap'))}",
        "",
    ]
    return HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")


class SwitchModeView(View):
    """切換學生／老師模式。會改變 session 的資料，所以只接受 POST。"""

    def post(self, request):
        mode = request.POST.get("mode")
        modes.set_mode(request, mode)

        next_url = request.POST.get("next", "")
        # 只允許跳回本站的網址，避免被利用來導向其他網站（open redirect）
        if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
            next_url = ""
        if not next_url:
            if mode == modes.TEACHER:
                tutor = getattr(request.user, "tutor_profile", None) if request.user.is_authenticated else None
                return redirect("tutors:detail", tutor_id=tutor.id) if tutor else redirect("tutors:profile-create")
            return redirect("tutors:list")
        return redirect(next_url)
