"""建立展示用的假資料：uv run manage.py seed_demo

會建立科目、9 位老師（含教學風格）、3 位學生、學生刊登的案件與老師應徵，以及一些媒合邀請。
可以重複執行，已存在的資料不會重複建立。

只能在自己的電腦上用（開發模式），正式網站會拒絕執行。
每次執行都會換一組隨機密碼並印在畫面上；想自己指定可以加 --password 密碼。

上課十分鐘影片：uv run manage.py seed_demo --video 影片檔路徑
會把影片放到幾位示範老師的個人頁（已經有上課十分鐘影片的老師不會被覆蓋）。
"""

import secrets
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from allauth.account.models import EmailAddress

from apps.matching.models import CaseApplication, MatchRequest, Message, StudentCase
from apps.tutors.models import District, Subject, TeachingStyle, TutorPost, TutorProfile


L = Subject.Level
SUBJECTS = [
    ("數學", L.ELEMENTARY), ("國語", L.ELEMENTARY), ("英文", L.ELEMENTARY), ("社會", L.ELEMENTARY),
    ("數學", L.JUNIOR), ("英文", L.JUNIOR), ("理化", L.JUNIOR), ("國文", L.JUNIOR),
    ("數學", L.SENIOR), ("英文", L.SENIOR), ("物理", L.SENIOR), ("化學", L.SENIOR), ("國文", L.SENIOR),
    ("微積分", L.COLLEGE), ("統計學", L.COLLEGE), ("經濟學", L.COLLEGE), ("Python 程式設計", L.COLLEGE),
    ("多益 TOEIC", L.GENERAL), ("日文", L.GENERAL), ("鋼琴", L.GENERAL),
]

# 老師主頁的動態（只有文字；照片、影片請登入後自己上傳試試看）
POSTS = [
    ("teacher", "這週和國二的學生一起把「一次函數」畫成生活中的計程車費，算式一下子就變得有意思了。\n下週要挑戰斜率，歡迎想一起練習的同學來找我！"),
    ("teacher", "整理了國中數學常錯的 10 個觀念，上課時會用到，已經上課的同學可以在聊天室跟我要檔案。"),
    ("tutor_wang", "多益 900 分的準備方法，其實就是每天 30 分鐘的聽力 + 錯題本。分享給正在準備的大家。"),
]

# 這幾位老師還沒通過身分認證（列表上不會有「學歷已認證」標章）
UNVERIFIED = {"teacher", "tutor_huang", "tutor_wu"}

TUTORS = [
    {
        "key": "teacher", "name": "林思妤",
        "headline": "讓數學變成你最有把握的一科",
        "school": "國立臺灣大學", "department": "數學系", "education_level": "bachelor", "education_status": "graduated",
        "years": 4, "rate": (700, 1000),
        "city": "taipei", "mode": "both",
        "subjects": [("數學", L.JUNIOR), ("數學", L.SENIOR), ("微積分", L.COLLEGE)],
        "bio": "我相信每個人都學得會數學，只是需要對的切入點。上課會先診斷觀念哪裡卡住，再用生活例子把抽象概念講清楚。\n\n每堂課結束會給 3～5 題剛好的練習，下次上課先檢討，確保真的懂了才往下走。帶過的學生會考數學平均進步 2 個等級。",
    },
    {
        "key": "tutor_chen", "name": "陳柏翰",
        "headline": "物理化學不靠死背，靠理解",
        "school": "國立清華大學", "department": "物理學系", "education_level": "master", "education_status": "graduated",
        "years": 6, "rate": (900, 1300),
        "city": "new_taipei", "mode": "in_person",
        "subjects": [("理化", L.JUNIOR), ("物理", L.SENIOR), ("化學", L.SENIOR)],
        "bio": "專攻國高中自然科。我會用簡單實驗和動畫幫你建立物理直覺，公式自然記得住。\n\n擅長帶學測、分科衝刺，也很歡迎基礎比較弱、想重新打底的同學。",
    },
    {
        "key": "tutor_wang", "name": "王語涵",
        "headline": "多益 900+，帶你用對方法學英文",
        "school": "國立政治大學", "department": "英國語文學系", "education_level": "bachelor", "education_status": "graduated",
        "years": 5, "rate": (800, 1200),
        "city": "taipei", "mode": "online",
        "subjects": [("英文", L.JUNIOR), ("英文", L.SENIOR), ("多益 TOEIC", L.GENERAL)],
        "bio": "多益 965 分，曾在美國交換一年。課程以「聽說讀寫平衡」為主，依照你的目標（會考、學測、多益、出國）客製教材。\n\n上課全程線上，會提供共享筆記與單字卡，課後也能傳訊息問問題。",
    },
    {
        "key": "tutor_huang", "name": "黃冠宇",
        "headline": "統計系學長，期中期末救火隊",
        "school": "國立臺北大學", "department": "統計學系", "education_level": "bachelor", "education_status": "studying",
        "years": 2, "rate": (500, 700),
        "city": "new_taipei", "mode": "both",
        "subjects": [("統計學", L.COLLEGE), ("微積分", L.COLLEGE), ("經濟學", L.COLLEGE)],
        "bio": "大學必修卡關嗎？我修過也教過這些科目，知道老師出題的重點在哪裡。\n\n可以針對考古題逐題講解，也可以從頭幫你把章節觀念整理成一張圖。價格對學生友善。",
    },
    {
        "key": "tutor_lee", "name": "李承恩",
        "headline": "零基礎也能寫出第一個 Python 程式",
        "school": "國立陽明交通大學", "department": "資訊工程學系", "education_level": "master", "education_status": "graduated",
        "years": 3, "rate": (1000, 1500),
        "city": "taoyuan", "mode": "online",
        "subjects": [("Python 程式設計", L.COLLEGE), ("數學", L.SENIOR)],
        "bio": "現職軟體工程師。教學以「做出東西」為目標：從爬蟲、資料分析到網站，每堂課都會完成一個小專案。\n\n也可以協助大學程式作業的除錯與觀念釐清。",
    },
    {
        "key": "tutor_tsai", "name": "蔡佳穎",
        "headline": "溫柔有耐心，國小孩子的學習夥伴",
        "school": "國立臺北教育大學", "department": "教育學系", "education_level": "bachelor", "education_status": "graduated",
        "years": 7, "rate": (600, 800),
        "city": "taichung", "mode": "in_person",
        "subjects": [("數學", L.ELEMENTARY), ("國語", L.ELEMENTARY), ("英文", L.ELEMENTARY), ("社會", L.ELEMENTARY)],
        "bio": "擁有國小教師證，擅長陪伴孩子建立讀書習慣。會和家長定期回報學習狀況，一起找出最適合孩子的節奏。\n\n課程包含作業陪寫、閱讀理解與數學基礎加強。",
    },
    {
        "key": "tutor_chang", "name": "張雅婷",
        "headline": "國文作文從 B 到 A+ 的關鍵",
        "school": "國立臺灣師範大學", "department": "國文學系", "education_level": "master", "education_status": "graduated",
        "years": 8, "rate": (900, 1200),
        "city": "taipei", "mode": "both",
        "subjects": [("國文", L.JUNIOR), ("國文", L.SENIOR)],
        "bio": "專注國文與寫作。會用拆解範文的方式帶你看懂「好文章為什麼好」，再一步步練出自己的寫作架構。\n\n文言文也會整理成好記的脈絡，不用死背翻譯。",
    },
    {
        "key": "tutor_liu", "name": "劉宇辰",
        "headline": "日文檢定 N1，日劇也能變教材",
        "school": "東吳大學", "department": "日本語文學系", "education_level": "bachelor", "education_status": "graduated",
        "years": 3, "rate": (600, 800),
        "city": "tainan", "mode": "online",
        "subjects": [("日文", L.GENERAL)],
        "bio": "從五十音到 JLPT 檢定都可以教。喜歡用動漫、日劇片段練聽力，讓學日文不無聊。",
    },
    {
        "key": "tutor_wu", "name": "吳品萱",
        "headline": "古典鋼琴與樂理，成人初學也歡迎",
        "school": "國立臺灣藝術大學", "department": "音樂學系", "education_level": "bachelor", "education_status": "graduated",
        "years": 10, "rate": (1000, 1400),
        "city": "kaohsiung", "mode": "in_person",
        "subjects": [("鋼琴", L.GENERAL)],
        "bio": "教學十年，學生年齡從 5 歲到 60 歲都有。可準備檢定與比賽，也可以單純學喜歡的流行歌。",
    },
]

# 每位老師的教學風格（名稱要和 migration 0004 建立的標籤一致，每人最多 2 個）
STYLES = {
    "teacher": ["鼓勵引導型", "耐心陪伴型"],
    "tutor_chen": ["嚴格督促型"],
    "tutor_wang": ["快樂學習型", "鼓勵引導型"],
    "tutor_huang": ["嚴格督促型"],
    "tutor_lee": ["快樂學習型", "耐心陪伴型"],
    "tutor_tsai": ["耐心陪伴型", "鼓勵引導型"],
    "tutor_chang": ["嚴格督促型", "鼓勵引導型"],
    "tutor_liu": ["快樂學習型"],
    "tutor_wu": ["耐心陪伴型"],
}

# 有 --video 時，放上上課十分鐘影片的老師（列表上會出現「上課十分鐘」徽章）
TRIAL_VIDEO_TUTORS = ["teacher", "tutor_chen", "tutor_wang"]

# 學生刊登的案件：(學生, 科目, 學習階段, 需求說明, 時段, 預算, 上課方式, 地區, 應徵的老師)
CASES = [
    (
        "student", ("數學", L.JUNIOR), "junior",
        "國二下學期，函數和幾何證明一直搞不懂，段考數學大概 60 分。希望老師能從觀念慢慢講，不要只叫我寫題目。目標是會考數學拿到 A。",
        "每週六下午，或平日晚上 7 點後", (600, 900), "both", "taipei",
        [("teacher", "你好！我是思妤，帶過很多國二卡在函數的學生。第一堂會先做 20 分鐘小診斷，找出是哪個觀念沒接上，再用生活例子重新講一次。週六下午可以。")],
    ),
    (
        "student_amy", ("英文", L.SENIOR), "senior",
        "高二，準備學測英文。閱讀測驗速度很慢、作文常常寫不完。想找會教閱讀技巧和作文架構的老師，線上上課就可以。",
        "平日晚上 8 點後", (700, 1100), "online", "",
        [("tutor_wang", "Amy 你好，我是語涵。閱讀速度可以靠「先看題目再找段落」的方法練起來，作文我會給你一套固定的段落架構，每週批改一篇。")],
    ),
    (
        "student_kai", ("統計學", L.COLLEGE), "college",
        "大二經濟系，統計學期中考不及格，期末要考假設檢定和迴歸。想在一個月內把觀念補起來，也希望能帶我寫考古題。",
        "週日全天都可以", (500, 800), "both", "new_taipei",
        [
            ("tutor_huang", "學弟你好，我是統計系的冠宇，去年才修過一樣的內容。可以先用兩堂課把假設檢定的邏輯整理成一張圖，之後每堂帶一份考古題。"),
            ("teacher", "你好，我是數學系畢業的思妤，統計的機率基礎也能一起補，週日可以上課。"),
        ],
    ),
    (
        "student_amy", ("理化", L.JUNIOR), "junior",
        "幫國一的弟弟找理化老師（下學期開始上理化）。希望老師有耐心、會定期跟家長說孩子的學習狀況。",
        "每週三晚上", (600, 900), "in_person", "taipei",
        [],
    ),
]

STUDENTS = [
    ("student", "陳小明"),
    ("student_amy", "Amy 張"),
    ("student_kai", "許凱"),
]

# (學生, 老師, 科目, 狀態)
MATCHES = [
    ("student_amy", "teacher", ("數學", L.SENIOR), "accepted"),
    ("student_kai", "teacher", ("微積分", L.COLLEGE), "accepted"),
    ("student_amy", "tutor_wang", ("多益 TOEIC", L.GENERAL), "accepted"),
    ("student_kai", "tutor_chen", ("物理", L.SENIOR), "accepted"),
    ("student_amy", "tutor_huang", ("統計學", L.COLLEGE), "accepted"),
    ("student_kai", "tutor_lee", ("Python 程式設計", L.COLLEGE), "accepted"),
    ("student_amy", "tutor_chang", ("國文", L.SENIOR), "accepted"),
    ("student", "teacher", ("數學", L.JUNIOR), "pending"),
    ("student_kai", "tutor_tsai", ("數學", L.ELEMENTARY), "rejected"),
]

PENDING_MESSAGES = {
    ("student", "teacher"): ("國二，函數和幾何比較弱，希望會考數學可以拿到 A。", "每週六下午"),
}


# 已接受的媒合裡，預先放幾則聊天訊息（True = 學生說的）
CHATS = {
    ("student_amy", "teacher"): [
        (True, "老師好！我是 Amy，高二，三角函數一直卡住。"),
        (False, "Amy 你好～我們第一堂先做個小診斷，看是哪個觀念沒接上。"),
        (True, "好的！這週六下午兩點可以嗎？"),
        (False, "可以，我們約在大安捷運站附近的咖啡廳，記得帶課本和最近的考卷。"),
    ],
}


# 可面授地區；純線上的老師不用填
DEMO_DISTRICTS = {
    "teacher": {"taipei": ["大安區", "信義區", "中正區", "文山區"]},
    "tutor_chen": {"new_taipei": ["板橋區", "中和區", "永和區", "土城區"], "taipei": ["萬華區"]},
    "tutor_huang": {"new_taipei": ["新莊區", "三重區", "蘆洲區"]},
    "tutor_tsai": {"taichung": ["西屯區", "北屯區", "南屯區"]},
    "tutor_chang": {"taipei": ["士林區", "北投區", "內湖區", "中山區"], "keelung": ["七堵區"]},
    "tutor_wu": {"kaohsiung": ["左營區", "三民區", "鼓山區"]},
}


class Command(BaseCommand):
    help = "建立家教媒合平台的展示資料"

    def add_arguments(self, parser):
        parser.add_argument("--password", help="示範帳號的密碼；沒填就隨機產生")
        parser.add_argument("--video", help="上課十分鐘影片檔案路徑（mp4），會放到幾位示範老師的個人頁")

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("示範帳號只能在開發模式建立，正式網站不能執行 seed_demo。")
        password = options.get("password") or secrets.token_urlsafe(9)
        User = get_user_model()

        video_path = options.get("video")
        if video_path and not Path(video_path).is_file():
            raise CommandError(f"找不到影片檔：{video_path}")

        styles = {style.name: style for style in TeachingStyle.objects.all()}

        subjects = {}
        for name, level in SUBJECTS:
            subject, _ = Subject.objects.get_or_create(name=name, level=level)
            subjects[(name, level)] = subject

        phone_numbers = iter(range(1, 100))

        def make_user(key, display_name):
            # key 只用來組出示範帳號的信箱（例如 teacher@demo.tw）和 LINE ID
            email = f"{key}@demo.tw"
            details = {
                "display_name": display_name,
                "phone": f"+88691100{next(phone_numbers):04d}",
                "contact_info": f"LINE ID：{key}_line",
            }
            user = User.objects.filter(email=email).first()
            if user is None:
                user = User.objects.create_user(email=email, password=password, **details)
            else:
                for field, value in details.items():
                    setattr(user, field, value)
                user.set_password(password)
                user.save(update_fields=[*details, "password"])
            EmailAddress.objects.update_or_create(
                user=user, email=user.email, defaults={"primary": True, "verified": True}
            )
            return user

        users = {}
        for data in TUTORS:
            user = make_user(data["key"], data["name"])
            users[data["key"]] = user
            tutor, _ = TutorProfile.objects.update_or_create(
                user=user,
                defaults={
                    "headline": data["headline"],
                    "bio": data["bio"],
                    "school": data["school"],
                    "department": data["department"],
                    "education_level": data["education_level"],
                    "education_status": data["education_status"],
                    # teacher 留著未認證，展示「申請認證」的流程
                    "is_verified": data["key"] not in UNVERIFIED,
                    "years_of_experience": data["years"],
                    "hourly_rate_min": data["rate"][0],
                    "hourly_rate_max": data["rate"][1],
                    "city": data["city"],
                    "teaching_mode": data["mode"],
                    "is_accepting": True,
                },
            )
            tutor.subjects.set([subjects[key] for key in data["subjects"]])
            tutor.districts.set([
                district
                for city, names in DEMO_DISTRICTS.get(data["key"], {}).items()
                for district in District.objects.filter(city=city, name__in=names)
            ])
            # 風格標籤是由 migration 建立的；後台改過名稱的話就略過找不到的
            tutor.teaching_styles.set(
                [styles[name] for name in STYLES.get(data["key"], []) if name in styles]
            )
            if video_path and data["key"] in TRIAL_VIDEO_TUTORS and not tutor.trial_video:
                with open(video_path, "rb") as f:
                    tutor.trial_video.save(Path(video_path).name, File(f), save=False)
                tutor.trial_video_status = "approved"  # 示範資料直接視為審核通過
                tutor.save()

        for key, name in STUDENTS:
            users[key] = make_user(key, name)

        for student, tutor, subject_key, status in MATCHES:
            tutor_profile = users[tutor].tutor_profile
            match = MatchRequest.objects.filter(student=users[student], tutor=tutor_profile).first()
            if match is None:
                message, schedule = PENDING_MESSAGES.get(
                    (student, tutor),
                    ("想加強這一科的觀念，也希望能多練習題目。", "平日晚上"),
                )
                match = MatchRequest.objects.create(
                    student=users[student],
                    tutor=tutor_profile,
                    subject=subjects[subject_key],
                    message=message,
                    preferred_schedule=schedule,
                    status=status,
                    tutor_reply="很高興認識你，我們在聊天室約時間！" if status == "accepted" else "",
                )

            if (student, tutor) in CHATS and not match.messages.exists():
                for from_student, body in CHATS[(student, tutor)]:
                    Message.objects.create(
                        match_request=match,
                        sender=users[student] if from_student else users[tutor],
                        body=body,
                        is_read=True,
                    )

        # 學生刊登的案件與老師的應徵（直接建立資料，不會寄通知信）
        for student, subject_key, stage, description, schedule, budget, mode, city, applicants in CASES:
            case, _ = StudentCase.objects.get_or_create(
                student=users[student],
                subject=subjects[subject_key],
                defaults={
                    "learning_stage": stage,
                    "description": description,
                    "preferred_schedule": schedule,
                    "budget_min": budget[0],
                    "budget_max": budget[1],
                    "teaching_mode": mode,
                    "city": city,
                },
            )
            for tutor_key, message in applicants:
                CaseApplication.objects.get_or_create(
                    case=case,
                    tutor=users[tutor_key].tutor_profile,
                    defaults={"message": message},
                )

        for key, body in POSTS:
            tutor_profile = users[key].tutor_profile
            if not tutor_profile.posts.filter(body=body).exists():
                TutorPost.objects.create(tutor=tutor_profile, body=body)

        self.stdout.write(self.style.SUCCESS("展示資料建立完成！"))
        self.stdout.write(f"  老師：teacher@demo.tw 或 0911000001，密碼 {password}（有一筆待回覆邀請）")
        self.stdout.write(f"  學生：student@demo.tw 或 0911000010，密碼 {password}")
        self.stdout.write(f"  學生 Amy：student_amy@demo.tw，密碼 {password}（和 teacher 有聊天紀錄）")
        self.stdout.write(f"  案件：{len(CASES)} 筆（student 的國中數學案件有 teacher 應徵）")
        if not video_path:
            self.stdout.write("  提示：加上 --video 影片路徑，就能讓示範老師有上課十分鐘影片")
