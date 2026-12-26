"""資料變動時清掉老師列表的快取（見 apps/tutors/cache.py 的說明）。"""

from django.db.models.signals import m2m_changed, post_delete, post_save
from django.dispatch import receiver

from . import cache as tutor_cache
from .models import Subject, TeachingStyle, TutorProfile


@receiver([post_save, post_delete], sender=TutorProfile)  # 新增、修改、刪除老師檔案（含「開放接案」開關）
@receiver([post_save, post_delete], sender=Subject)  # 科目變動
@receiver([post_save, post_delete], sender=TeachingStyle)  # 後台新增或修改教學風格
@receiver(m2m_changed, sender=TutorProfile.subjects.through)  # 老師改教的科目
@receiver(m2m_changed, sender=TutorProfile.teaching_styles.through)  # 老師改教學風格
@receiver(m2m_changed, sender=TutorProfile.districts.through)  # 老師改可面授地區
def clear_tutor_list_cache(**kwargs):
    tutor_cache.bump_version()
