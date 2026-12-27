from django.db.models import Q

from .models import CaseApplication, MatchRequest, Message


def pending_requests(request):
    """導覽列的提醒數字：老師待回覆的邀請 + 聊天室未讀訊息；另外給「我的案件」的新應徵數。"""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}
    pending = MatchRequest.objects.filter(
        tutor__user=user,
        status=MatchRequest.Status.PENDING,
    ).count()
    unread = (
        # 只算進得了聊天室的（已接受）；等待回覆時的補充留言已經含在「待回覆的邀請」裡
        Message.objects.filter(is_read=False, match_request__status=MatchRequest.Status.ACCEPTED)
        .filter(Q(match_request__student=user) | Q(match_request__tutor__user=user))
        .exclude(sender=user)
        .count()
    )
    # 學生自己「徵求中」的案件，還沒挑選的應徵數
    new_applications = CaseApplication.objects.filter(
        case__student=user,
        case__status="open",
        status=CaseApplication.Status.PENDING,
    ).count()
    return {
        "case_application_count": new_applications,
        "pending_request_count": pending,
        "unread_message_count": unread,
        "nav_badge_count": pending + unread,
    }
