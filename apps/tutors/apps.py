from django.apps import AppConfig


class TutorsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.tutors"
    verbose_name = "師資"

    def ready(self):
        # 載入 signals，資料變動時才會自動清快取
        from . import signals  # noqa: F401
