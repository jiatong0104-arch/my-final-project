"""建立全台 368 個鄉鎮市區（見 apps/tutors/districts.py）。"""

from django.db import migrations

from apps.tutors.districts import DISTRICTS


def load(apps, schema_editor):
    District = apps.get_model("tutors", "District")
    rows = [(city, name) for city, names in DISTRICTS.items() for name in names]
    District.objects.bulk_create(
        [District(city=city, name=name, order=i) for i, (city, name) in enumerate(rows, start=1)],
    )


class Migration(migrations.Migration):

    dependencies = [
        ("tutors", "0011_districts"),
    ]

    operations = [
        migrations.RunPython(load, migrations.RunPython.noop),
    ]
