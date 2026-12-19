"""影片審核：老師上傳的試教影片、動態影片要管理員在後台通過才會公開。

通過或退回都會寄信通知老師（經 Celery 在背景寄出）。
"""

from django.urls import reverse

from apps.matching.notifications import full_url, queue_email

from .models import VideoStatus


def _profile_url(tutor):
    return full_url(reverse("tutors:detail", args=[tutor.id]))


def approve_trial_video(tutor):
    tutor.trial_video_status = VideoStatus.APPROVED
    tutor.trial_video_note = ""
    tutor.save(update_fields=["trial_video_status", "trial_video_note", "updated_at"])
    queue_email(
        tutor.user,
        "你的試教影片已成功上架",
        [
            "你上傳的試教影片已經通過審核，現在家長和學生都看得到了！",
            "列表上你的卡片也會出現「試教影片」標章。",
            "",
            "看看你的個人頁：",
            _profile_url(tutor),
        ],
    )


def reject_trial_video(tutor):
    tutor.trial_video_status = VideoStatus.REJECTED
    tutor.save(update_fields=["trial_video_status", "updated_at"])
    queue_email(
        tutor.user,
        "你的試教影片沒有通過審核",
        [
            "很抱歉，你上傳的試教影片這次沒有通過審核，目前不會公開。",
            f"原因：{tutor.trial_video_note or '影片內容不符合試教影片的規範。'}",
            "",
            "修改後可以到個人頁重新上傳：",
            _profile_url(tutor),
        ],
    )


def approve_post_video(post):
    post.video_status = VideoStatus.APPROVED
    post.video_note = ""
    post.save(update_fields=["video_status", "video_note"])
    queue_email(
        post.tutor.user,
        "你的動態影片已成功上架",
        [
            "你在動態分享的影片已經通過審核，現在大家都看得到了！",
            "",
            "看看你的個人頁：",
            _profile_url(post.tutor) + f"#post-{post.id}",
        ],
    )


def reject_post_video(post):
    post.video_status = VideoStatus.REJECTED
    post.save(update_fields=["video_status"])
    queue_email(
        post.tutor.user,
        "你的動態影片沒有通過審核",
        [
            "很抱歉，你在動態分享的影片這次沒有通過審核，這則動態目前不會公開。",
            f"原因：{post.video_note or '影片內容不符合網站規範。'}",
            "",
            "你可以刪除這則動態後重新發布：",
            _profile_url(post.tutor),
        ],
    )
