from django.db import migrations, models

from apps.forum.exam_data import ceec_exam

GSAT = ("國綜", "國寫", "英文", "數學A", "數學B", "社會", "自然")


def forwards(apps, schema_editor):
    """學測加上國寫；學測、分科填好每一份考卷的總題數（依官方答案表）。"""
    Exam = apps.get_model("forum", "Exam")
    for year in range(111, 116):
        for order, subject in enumerate(GSAT):
            Exam.objects.update_or_create(kind="gsat", year=year, subject=subject, defaults={"order": order})
    for exam in Exam.objects.filter(kind__in=("gsat", "ast"), year__range=(111, 115)):
        count = ceec_exam(exam.kind, exam.year, exam.subject).get("count")
        if count:
            exam.question_count = count
            exam.save(update_fields=["question_count"])


class Migration(migrations.Migration):
    dependencies = [("forum", "0009_practice_every_time")]

    operations = [
        migrations.AlterField(
            model_name="practice", name="choice",
            field=models.CharField(blank=True, max_length=20, verbose_name="作答內容"),
        ),
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
