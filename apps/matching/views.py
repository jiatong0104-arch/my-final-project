from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views import View

from apps.core import modes
from apps.core.files import private_file_response
from apps.core.uploads import limit_mb
from apps.tutors.models import Subject, TutorProfile

from .forms import CaseApplicationForm, MatchRequestForm, MessageForm, ReviewForm, StudentCaseForm, TrialLessonForm, TutorReplyForm
from .models import CaseApplication, MatchRequest, Message, StudentCase, TrialLesson
from . import notifications


class MatchRequestCreateView(LoginRequiredMixin, View):
    """學生向某位老師送出家教邀請。"""

    template_name = "matching/request_form.html"

    def get_tutor(self, tutor_id):
        return get_object_or_404(
            TutorProfile.objects.select_related("user").prefetch_related("subjects"),
            id=tutor_id,
        )

    def check_allowed(self, request, tutor):
        """回傳 None 表示可以送出；否則回傳要導向的 response。"""
        if tutor.user_id == request.user.id:
            messages.error(request, "不能邀請自己喔。")
            return redirect("tutors:detail", tutor_id=tutor.id)
        if not tutor.is_accepting:
            messages.error(request, "這位老師目前暫停接案。")
            return redirect("tutors:detail", tutor_id=tutor.id)
        if MatchRequest.objects.filter(
            student=request.user, tutor=tutor, status=MatchRequest.Status.PENDING
        ).exists():
            messages.info(request, "你已經邀請過這位老師，請等待回覆。")
            return redirect("matching:list")
        return None

    def get(self, request, tutor_id):
        tutor = self.get_tutor(tutor_id)
        blocked = self.check_allowed(request, tutor)
        if blocked:
            return blocked

        initial = {}
        subject_id = request.GET.get("subject")
        if subject_id and tutor.subjects.filter(id=subject_id).exists():
            initial["subject"] = subject_id
        form = MatchRequestForm(tutor=tutor, user=request.user, initial=initial)
        return render(request, self.template_name, {"form": form, "tutor": tutor})

    def post(self, request, tutor_id):
        tutor = self.get_tutor(tutor_id)
        blocked = self.check_allowed(request, tutor)
        if blocked:
            return blocked

        form = MatchRequestForm(request.POST, tutor=tutor, user=request.user)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form, "tutor": tutor}, status=400)

        match = form.save(commit=False)
        match.student = request.user
        match.tutor = tutor
        match.save()
        form.save_contact()
        notifications.new_request(match)
        messages.success(request, f"邀請已送出！{tutor.display_name} 回覆後，你會在這裡看到結果。")
        return redirect("matching:list")


class MyMatchesView(LoginRequiredMixin, View):
    """我的媒合：學生看「我送出的」，老師多一個「我收到的」。"""

    def get(self, request):
        tutor = TutorProfile.objects.filter(user=request.user).first()

        # 每筆媒合附上「對方傳來、我還沒讀」的訊息數
        unread = Count(
            "messages",
            filter=Q(messages__is_read=False) & ~Q(messages__sender=request.user),
        )
        sent = (
            MatchRequest.objects.filter(student=request.user)
            .select_related("tutor__user", "subject", "review")
            .annotate(unread_count=unread)
        )
        received = MatchRequest.objects.none()
        if tutor:
            received = (
                MatchRequest.objects.filter(tutor=tutor)
                .select_related("student", "subject", "review")
                .annotate(unread_count=unread)
            )

        tab = request.GET.get("tab")
        if tab not in ("sent", "received") or (tab == "received" and not tutor):
            # 老師模式，或老師有待回覆邀請時，預設先看「我收到的」
            has_pending = tutor and received.filter(status=MatchRequest.Status.PENDING).exists()
            teacher_mode = tutor and modes.get_mode(request) == modes.TEACHER
            tab = "received" if (has_pending or teacher_mode) else "sent"

        context = {
            "tab": tab,
            "tutor": tutor,
            "sent": sent,
            "received": received,
            "received_pending": received.filter(status=MatchRequest.Status.PENDING).count() if tutor else 0,
            "reply_form": TutorReplyForm(),
        }
        return render(request, "matching/match_list.html", context)


class MatchRespondView(LoginRequiredMixin, View):
    """老師接受或婉拒邀請。只查得到「寄給自己」的邀請，別人的一律 404。"""

    def post(self, request, match_id, action):
        match = get_object_or_404(
            MatchRequest,
            id=match_id,
            tutor__user=request.user,
            status=MatchRequest.Status.PENDING,
        )
        form = TutorReplyForm(request.POST)
        reply = form.cleaned_data["tutor_reply"] if form.is_valid() else ""

        if action == "accept":
            match.status = MatchRequest.Status.ACCEPTED
            messages.success(request, f"已接受 {match.student_name} 的邀請，現在可以看到對方的聯絡方式了。")
        else:
            match.status = MatchRequest.Status.REJECTED
            messages.info(request, f"已婉拒 {match.student_name} 的邀請。")
        match.tutor_reply = reply
        match.save(update_fields=["status", "tutor_reply", "updated_at"])
        notifications.request_answered(match)
        return redirect(f"{reverse('matching:list')}?tab=received")


class MatchCancelView(LoginRequiredMixin, View):
    """學生取消自己送出、尚未回覆的邀請。"""

    def post(self, request, match_id):
        match = get_object_or_404(
            MatchRequest,
            id=match_id,
            student=request.user,
            status=MatchRequest.Status.PENDING,
        )
        match.status = MatchRequest.Status.CANCELLED
        match.save(update_fields=["status", "updated_at"])
        messages.info(request, "邀請已取消。")
        return redirect("matching:list")


class ReviewCreateView(LoginRequiredMixin, View):
    """學生替「已接受」的媒合留下評價，每筆只能評一次。"""

    template_name = "matching/review_form.html"

    def get_match(self, request, match_id):
        return get_object_or_404(
            MatchRequest.objects.select_related("tutor__user", "subject"),
            id=match_id,
            student=request.user,
            status=MatchRequest.Status.ACCEPTED,
        )

    def not_yet(self, request):
        messages.info(request, "雙方都按下「已上第一堂課」之後，才能留下評價。")
        return redirect(f"{reverse('matching:list')}?tab=sent")

    def get(self, request, match_id):
        match = self.get_match(request, match_id)
        if not match.lesson_confirmed:
            return self.not_yet(request)
        if hasattr(match, "review"):
            messages.info(request, "你已經評價過這位老師了。")
            return redirect("tutors:detail", tutor_id=match.tutor_id)
        return render(request, self.template_name, {"form": ReviewForm(), "match": match})

    def post(self, request, match_id):
        match = self.get_match(request, match_id)
        if not match.lesson_confirmed:
            return self.not_yet(request)
        if hasattr(match, "review"):
            return redirect("tutors:detail", tutor_id=match.tutor_id)

        form = ReviewForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form, "match": match}, status=400)

        review = form.save(commit=False)
        review.match_request = match
        review.save()
        messages.success(request, "感謝你的評價！")
        return redirect("tutors:detail", tutor_id=match.tutor_id)


class LessonConfirmView(LoginRequiredMixin, View):
    """學生或老師按「已上第一堂課」。雙方都按了才開放評價，避免還沒上課（或開分身）就灌評價。"""

    def post(self, request, match_id):
        match = get_object_or_404(
            MatchRequest.objects.select_related("tutor__user", "student"),
            id=match_id,
            status=MatchRequest.Status.ACCEPTED,
        )
        if not match.is_participant(request.user):
            raise Http404
        field = "student_lesson_confirmed_at" if request.user.id == match.student_id else "tutor_lesson_confirmed_at"
        if getattr(match, field) is None:
            setattr(match, field, timezone.now())
            match.save(update_fields=[field, "updated_at"])
            if match.lesson_confirmed:
                notifications.review_invitation(match)
                messages.success(request, "雙方都確認上過第一堂課了！學生現在可以留下評價。")
            else:
                messages.success(request, "已確認上過第一堂課，等對方也確認後，學生就能評價。")
        tab = "sent" if request.user.id == match.student_id else "received"
        return redirect(f"{reverse('matching:list')}?tab={tab}")


def get_chat_match(request, match_id):
    """只有媒合成功的兩個人（學生和老師）能進入聊天室，其他人一律 404。"""
    return get_object_or_404(
        MatchRequest.objects.select_related("tutor__user", "student", "subject"),
        Q(student=request.user) | Q(tutor__user=request.user),
        id=match_id,
        status=MatchRequest.Status.ACCEPTED,
    )


def mark_read(match, user):
    """回傳這次標記為已讀的訊息數。"""
    return match.messages.filter(is_read=False).exclude(sender=user).update(is_read=True)


def trial_context(match):
    """聊天室上方的試教區塊：等待回覆的邀請、最新一筆已確認（置頂）的試教。"""
    trials = match.trial_lessons.select_related("subject", "proposed_by")
    return {
        "pending_trial": trials.filter(status=TrialLesson.Status.PENDING).first(),
        "accepted_trial": trials.filter(status=TrialLesson.Status.ACCEPTED).first(),
    }


def render_trial_panel(request, match):
    return render_to_string(
        "matching/_trial_panel.html", {"match": match, **trial_context(match)}, request=request,
    )


# 聊天室還沒有任何訊息時，讓使用者一鍵送出的開場白（學生、老師各一組）
QUICK_REPLIES = {
    "student": [
        "老師好！想先了解您平常怎麼上課？",
        "請問可以安排一次試教嗎？",
        "想跟老師討論上課時間和地點。",
        "孩子目前的程度和想加強的地方，我先簡單說明一下。",
    ],
    "tutor": [
        "你好！很高興認識你，方便說說目前的程度和想加強的地方嗎？",
        "可以先安排一次試教，讓你感受我的上課方式。",
        "請問比較方便的上課時段是什麼時候？",
        "上課前我會先做一個小診斷，找出卡住的觀念。",
    ],
}


class ChatView(LoginRequiredMixin, View):
    """聊天室頁面；POST 送出訊息。"""

    template_name = "matching/chat.html"

    def get(self, request, match_id):
        # GET 只讀取，不改資料；「標記已讀」交給 ChatReadView（POST）
        match = get_chat_match(request, match_id)
        is_student = request.user.id == match.student_id
        context = {
            "match": match,
            "chat_messages": match.messages.all(),
            "quick_replies": QUICK_REPLIES["student" if is_student else "tutor"],
            "trial_form": TrialLessonForm(match=match),
            **trial_context(match),
            "form": MessageForm(),
            "other_name": match.other_party_name(request.user),
            "is_student": request.user.id == match.student_id,
            "image_limit": limit_mb("image"),
        }
        return render(request, self.template_name, context)

    def post(self, request, match_id):
        match = get_chat_match(request, match_id)
        form = MessageForm(request.POST, request.FILES)
        wants_json = request.headers.get("Accept", "").startswith("application/json")

        if not form.is_valid():
            error = form.first_error()
            if wants_json:
                return JsonResponse({"error": error}, status=400)
            messages.error(request, error)
            return redirect("matching:chat", match_id=match.id)

        message = Message.objects.create(
            match_request=match,
            sender=request.user,
            body=form.cleaned_data["body"],
            image=form.cleaned_data["image"],
        )
        if wants_json:
            return JsonResponse({"message": message.to_dict(request.user)}, status=201)
        return redirect("matching:chat", match_id=match.id)


class ChatReadView(LoginRequiredMixin, View):
    """把對方傳來的訊息標記為已讀。會改變資料，所以只接受 POST。"""

    def post(self, request, match_id):
        match = get_chat_match(request, match_id)
        updated = mark_read(match, request.user)
        return JsonResponse({"marked": updated})


class ChatMessagesView(LoginRequiredMixin, View):
    """回傳 JSON：聊天室每隔幾秒來問「after 這則之後有沒有新訊息」。"""

    def get(self, request, match_id):
        match = get_chat_match(request, match_id)
        after = request.GET.get("after", "0")
        new_messages = match.messages.filter(id__gt=int(after) if after.isdigit() else 0)
        return JsonResponse({
            "messages": [m.to_dict(request.user) for m in new_messages],
            # 試教區塊也一起更新：對方同意後，置頂資訊不用重新整理就會出現
            "trial_html": render_trial_panel(request, match),
        })


class TrialLessonCreateView(LoginRequiredMixin, View):
    """在聊天室發出正式試教邀請（學生、老師都可以發起）。"""

    def post(self, request, match_id):
        match = get_chat_match(request, match_id)
        form = TrialLessonForm(request.POST, match=match)
        if not form.is_valid():
            messages.error(request, form.first_error())
            return redirect("matching:chat", match_id=match.id)
        with transaction.atomic():
            if match.trial_lessons.filter(status=TrialLesson.Status.PENDING).exists():
                messages.error(request, "已經有一筆試教邀請在等待回覆了，先等對方回覆或取消它。")
                return redirect("matching:chat", match_id=match.id)
            trial = form.save(commit=False)
            trial.match_request = match
            trial.proposed_by = request.user
            trial.save()
            Message.objects.create(match_request=match, sender=request.user, body=f"📅 發出試教邀請\n{trial.summary}")
            notifications.trial_proposed(trial)
        messages.success(request, "試教邀請已送出，對方同意後會置頂在聊天室最上方。")
        return redirect("matching:chat", match_id=match.id)


class TrialLessonRespondView(LoginRequiredMixin, View):
    """收到試教邀請的人同意或婉拒（發起人自己不能回覆）。"""

    def post(self, request, match_id, trial_id, action):
        match = get_chat_match(request, match_id)
        trial = get_object_or_404(
            match.trial_lessons.exclude(proposed_by=request.user),
            id=trial_id, status=TrialLesson.Status.PENDING,
        )
        accepted = action == "accept"
        trial.status = TrialLesson.Status.ACCEPTED if accepted else TrialLesson.Status.DECLINED
        trial.responded_at = timezone.now()
        trial.save(update_fields=["status", "responded_at"])
        body = f"✅ 同意試教\n{trial.summary}" if accepted else "婉拒了這次的試教邀請，可以再討論其他時間。"
        Message.objects.create(match_request=match, sender=request.user, body=body)
        notifications.trial_answered(trial, request.user)
        messages.success(request, "已確認試教！資訊已置頂在聊天室最上方。" if accepted else "已婉拒這次的試教邀請。")
        return redirect("matching:chat", match_id=match.id)


class TrialLessonCancelView(LoginRequiredMixin, View):
    """發起人取消還沒被回覆的試教邀請。"""

    def post(self, request, match_id, trial_id):
        match = get_chat_match(request, match_id)
        trial = get_object_or_404(
            match.trial_lessons.filter(proposed_by=request.user),
            id=trial_id, status=TrialLesson.Status.PENDING,
        )
        trial.status = TrialLesson.Status.CANCELLED
        trial.responded_at = timezone.now()
        trial.save(update_fields=["status", "responded_at"])
        Message.objects.create(match_request=match, sender=request.user, body="取消了試教邀請。")
        messages.info(request, "已取消試教邀請。")
        return redirect("matching:chat", match_id=match.id)


class ChatImageView(LoginRequiredMixin, View):
    """聊天室的圖片：先用 get_chat_match 確認是聊天的兩人，再從這個聊天室裡找圖片。

    圖片存在 private_media/，沒有公開網址；就算有人拿到這個網址，
    不是聊天的兩人（或沒登入）一律 404，看不到圖片。
    """

    def get(self, request, match_id, message_id):
        match = get_chat_match(request, match_id)
        message = get_object_or_404(match.messages.exclude(image=""), id=message_id)
        return private_file_response(message.image)


# ───────────── 學生刊登案件、老師應徵 ─────────────


class CaseListView(View):
    """案件列表：所有人都能看（不用登入）。只列「徵求中」的案件，可以用科目、縣市、上課方式篩選。"""

    def get(self, request):
        params = {
            "subject": request.GET.get("subject", ""),
            "city": request.GET.get("city", ""),
            "mode": request.GET.get("mode", ""),
        }
        cases = (
            StudentCase.objects.filter(status=StudentCase.Status.OPEN)
            .select_related("student", "subject")
            .annotate(application_count=Count("applications"))
            # 有 Count 這類彙總時，Django 不會套用 Model 的預設排序，要自己指定，換頁才不會重複或漏掉案件
            .order_by("-created_at", "-id")
        )
        if params["subject"].isdigit():
            cases = cases.filter(subject_id=params["subject"])
        if params["city"] in TutorProfile.City.values:
            # 選了縣市：該縣市的案件 + 純線上案件（線上不分地區）
            cases = cases.filter(Q(city=params["city"]) | Q(teaching_mode=TutorProfile.TeachingMode.ONLINE))
        if params["mode"] == TutorProfile.TeachingMode.ONLINE:
            cases = cases.exclude(teaching_mode=TutorProfile.TeachingMode.IN_PERSON)
        elif params["mode"] == TutorProfile.TeachingMode.IN_PERSON:
            cases = cases.exclude(teaching_mode=TutorProfile.TeachingMode.ONLINE)

        if request.user.is_authenticated:
            # 老師看列表時，標出「已應徵」的案件
            cases = cases.annotate(
                applied=Exists(CaseApplication.objects.filter(case=OuterRef("pk"), tutor__user=request.user))
            )

        context = {
            "page": Paginator(cases, 10).get_page(request.GET.get("page")),
            "params": params,
            "subjects": Subject.objects.filter(is_custom=False),
            "cities": TutorProfile.City.choices,
            "active_filters": any(params.values()),
        }
        return render(request, "matching/case_list.html", context)


class MyCasesView(LoginRequiredMixin, View):
    """學生自己刊登的案件（含已關閉），附上待挑選的應徵數。"""

    def get(self, request):
        cases = (
            StudentCase.objects.filter(student=request.user)
            .select_related("student", "subject")
            .annotate(
                application_count=Count("applications"),
                pending_count=Count("applications", filter=Q(applications__status=CaseApplication.Status.PENDING)),
            )
        )
        return render(request, "matching/case_mine.html", {"cases": cases})


class MyApplicationsView(LoginRequiredMixin, View):
    """老師的「我的應徵」：看自己應徵過哪些案件、有沒有被選上。"""

    def get(self, request):
        tutor = TutorProfile.objects.filter(user=request.user).first()
        if tutor is None:
            messages.info(request, "先建立老師檔案，才能應徵學生的案件。")
            return redirect("tutors:profile-create")
        applications = (
            CaseApplication.objects.filter(tutor=tutor)
            .select_related("case__subject", "case__student", "match_request")
            .order_by("-created_at", "-id")
        )
        return render(request, "matching/application_list.html", {"applications": applications})


class CaseCreateView(LoginRequiredMixin, View):
    """學生刊登案件。"""

    template_name = "matching/case_form.html"

    def get(self, request):
        return render(request, self.template_name, {"form": StudentCaseForm(user=request.user)})

    def post(self, request):
        form = StudentCaseForm(request.POST, user=request.user)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form}, status=400)
        case = form.save(commit=False)
        case.student = request.user
        case.save()
        form.save_contact()
        notifications.new_case(case)
        messages.success(request, "案件已刊登！老師應徵後，你會在案件頁看到。")
        return redirect("matching:case-detail", case_id=case.id)


class CaseDetailView(View):
    """案件內容。

    - 刊登的學生：看到所有應徵的老師，可以挑選、關閉案件
    - 有老師檔案的人：可以應徵（或看到自己的應徵狀態）
    - 其他人：只看案件內容
    學生的聯絡方式不會出現在這頁，要等老師被選上、到「我的媒合」才看得到。
    """

    def get(self, request, case_id, form=None, status=200):
        case = get_object_or_404(StudentCase.objects.select_related("student", "subject"), id=case_id)
        user = request.user
        is_owner = user.is_authenticated and case.student_id == user.id
        tutor = TutorProfile.objects.filter(user=user).first() if user.is_authenticated else None

        context = {
            "case": case,
            "is_owner": is_owner,
            "tutor": tutor,
            "applications": (
                case.applications.select_related("tutor__user", "match_request").prefetch_related("tutor__subjects")
                if is_owner else None
            ),
            "my_application": case.applications.filter(tutor=tutor).first() if tutor and not is_owner else None,
            "application_count": case.applications.count(),
            "form": form or CaseApplicationForm(),
        }
        return render(request, "matching/case_detail.html", context, status=status)


class CaseApplyView(LoginRequiredMixin, View):
    """老師應徵案件。"""

    def post(self, request, case_id):
        case = get_object_or_404(StudentCase, id=case_id)
        tutor = TutorProfile.objects.filter(user=request.user).first()
        if tutor is None:
            messages.info(request, "先建立老師檔案，才能應徵學生的案件。")
            return redirect("tutors:profile-create")
        if case.student_id == request.user.id:
            messages.error(request, "不能應徵自己刊登的案件喔。")
            return redirect("matching:case-detail", case_id=case.id)
        if not case.is_open:
            messages.error(request, "這個案件已經關閉了。")
            return redirect("matching:case-detail", case_id=case.id)
        if case.applications.filter(tutor=tutor).exists():
            messages.info(request, "你已經應徵過這個案件了。")
            return redirect("matching:case-detail", case_id=case.id)

        form = CaseApplicationForm(request.POST)
        if not form.is_valid():
            return CaseDetailView().get(request, case_id, form=form, status=400)
        application = form.save(commit=False)
        application.case = case
        application.tutor = tutor
        application.save()
        notifications.new_application(application)
        messages.success(request, "已送出應徵！學生選上你之後，會出現在「我的媒合」裡。")
        return redirect("matching:case-detail", case_id=case.id)


class CaseSelectView(LoginRequiredMixin, View):
    """學生選上一位應徵的老師：建立一筆「已接受」的媒合，雙方就能看到聯絡方式、使用聊天室。

    只查得到自己案件的應徵，別人的一律 404。可以選好幾位，案件不會自動關閉。
    """

    def post(self, request, case_id, application_id):
        application = get_object_or_404(
            CaseApplication.objects.select_related("case", "tutor__user"),
            id=application_id,
            case_id=case_id,
            case__student=request.user,
            case__status=StudentCase.Status.OPEN,
            status=CaseApplication.Status.PENDING,
        )
        case = application.case
        with transaction.atomic():
            match = MatchRequest.objects.create(
                student=request.user,
                tutor=application.tutor,
                subject=case.subject,
                message=case.description,
                preferred_schedule=case.preferred_schedule,
                status=MatchRequest.Status.ACCEPTED,
                tutor_reply=application.message[:500],
            )
            application.status = CaseApplication.Status.SELECTED
            application.match_request = match
            application.save(update_fields=["status", "match_request"])
        notifications.application_selected(application)
        messages.success(
            request,
            f"已選上 {application.tutor.display_name}！現在可以在「我的媒合」看到對方的聯絡方式、開始聊天。",
        )
        return redirect("matching:case-detail", case_id=case.id)


class CaseCloseView(LoginRequiredMixin, View):
    """學生關閉自己的案件：不再出現在列表，老師也不能再應徵。已成立的媒合不受影響。"""

    def post(self, request, case_id):
        case = get_object_or_404(StudentCase, id=case_id, student=request.user, status=StudentCase.Status.OPEN)
        case.status = StudentCase.Status.CLOSED
        case.save(update_fields=["status", "updated_at"])
        messages.info(request, "案件已關閉。")
        return redirect("matching:case-mine")
