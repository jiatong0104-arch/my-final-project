"""教學風格改版（2026-12-19）：從 10 個細項改成 4 種教學個性，老師最多選 2 個。

舊標籤會刪掉（老師身上的舊標籤也會一起拿掉），之後可以在後台改名或新增。
"""

from django.db import migrations

OLD_STYLES = [
    "重觀念理解", "大量練習題", "耐心引導", "考前衝刺", "擅長基礎薄弱",
    "會出作業並批改", "定期回報家長", "嚴格督促", "幽默活潑", "培養讀書方法",
]
NEW_STYLES = ["嚴格督促型", "鼓勵引導型", "快樂學習型", "耐心陪伴型"]


def replace_styles(apps, schema_editor):
    TeachingStyle = apps.get_model("tutors", "TeachingStyle")
    TeachingStyle.objects.filter(name__in=OLD_STYLES).delete()
    for order, name in enumerate(NEW_STYLES, start=1):
        TeachingStyle.objects.update_or_create(name=name, defaults={"order": order})


def restore_styles(apps, schema_editor):
    TeachingStyle = apps.get_model("tutors", "TeachingStyle")
    TeachingStyle.objects.filter(name__in=NEW_STYLES).delete()
    for order, name in enumerate(OLD_STYLES, start=1):
        TeachingStyle.objects.get_or_create(name=name, defaults={"order": order})


class Migration(migrations.Migration):
    dependencies = [
        ("tutors", "0003_default_teaching_styles"),
    ]

    operations = [
        migrations.RunPython(replace_styles, restore_styles),
    ]
