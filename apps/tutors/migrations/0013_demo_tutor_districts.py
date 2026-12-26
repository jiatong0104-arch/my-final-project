"""替現有的示範老師（xxx@demo.tw）補上可面授地區。只動示範帳號，真實老師由本人自己勾選。"""

from django.db import migrations

# 純線上的示範老師（tutor_wang、tutor_lee、tutor_liu）不需要地區
DEMO_DISTRICTS = {
    "teacher": {"taipei": ["大安區", "信義區", "中正區", "文山區"]},
    "tutor_chen": {"new_taipei": ["板橋區", "中和區", "永和區", "土城區"], "taipei": ["萬華區"]},
    "tutor_huang": {"new_taipei": ["新莊區", "三重區", "蘆洲區"]},
    "tutor_tsai": {"taichung": ["西屯區", "北屯區", "南屯區"]},
    "tutor_chang": {"taipei": ["士林區", "北投區", "內湖區", "中山區"], "keelung": ["七堵區"]},
    "tutor_wu": {"kaohsiung": ["左營區", "三民區", "鼓山區"]},
}


def fill(apps, schema_editor):
    District = apps.get_model("tutors", "District")
    TutorProfile = apps.get_model("tutors", "TutorProfile")
    demo = TutorProfile.objects.filter(user__email__endswith="@demo.tw", districts__isnull=True).exclude(teaching_mode="online")
    for tutor in demo.select_related("user"):
        areas = DEMO_DISTRICTS.get(tutor.user.email.split("@")[0])
        if areas:
            chosen = [d for city, names in areas.items() for d in District.objects.filter(city=city, name__in=names)]
        else:  # 後來用示範帳號自己建立的老師檔案：先放主要縣市的前三區
            chosen = District.objects.filter(city=tutor.city).order_by("order")[:3]
        tutor.districts.set(chosen)


class Migration(migrations.Migration):

    dependencies = [
        ("tutors", "0012_load_districts"),
        ("accounts", "__first__"),
    ]

    operations = [
        migrations.RunPython(fill, migrations.RunPython.noop),
    ]
