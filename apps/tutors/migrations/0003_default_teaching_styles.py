"""建立預設的教學風格標籤（之後可以在後台新增或調整排序）。"""

from django.db import migrations

DEFAULT_STYLES = [
    "重觀念理解",
    "大量練習題",
    "耐心引導",
    "考前衝刺",
    "擅長基礎薄弱",
    "會出作業並批改",
    "定期回報家長",
    "嚴格督促",
    "幽默活潑",
    "培養讀書方法",
]


def create_styles(apps, schema_editor):
    TeachingStyle = apps.get_model("tutors", "TeachingStyle")
    for order, name in enumerate(DEFAULT_STYLES, start=1):
        TeachingStyle.objects.get_or_create(name=name, defaults={"order": order})


def remove_styles(apps, schema_editor):
    apps.get_model("tutors", "TeachingStyle").objects.filter(name__in=DEFAULT_STYLES).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("tutors", "0002_trial_video_teaching_styles"),
    ]

    operations = [
        migrations.RunPython(create_styles, remove_styles),
    ]
