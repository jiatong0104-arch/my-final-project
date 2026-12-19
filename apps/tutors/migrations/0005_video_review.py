"""影片審核（2026-12-19）：新上傳的試教影片、動態影片要管理員通過才公開。

這次 migration 之前就已經上傳的影片直接視為「已上架」，網站上不會突然消失。
"""

from django.db import migrations, models


def approve_existing(apps, schema_editor):
    TutorProfile = apps.get_model("tutors", "TutorProfile")
    TutorPost = apps.get_model("tutors", "TutorPost")
    TutorProfile.objects.exclude(trial_video="").update(trial_video_status="approved")
    TutorPost.objects.exclude(video="").update(video_status="approved")


class Migration(migrations.Migration):

    dependencies = [
        ('tutors', '0004_new_teaching_styles'),
    ]

    operations = [
        migrations.AddField(
            model_name='tutorpost',
            name='video_note',
            field=models.CharField(blank=True, help_text='退回時寫原因，會寄給老師。', max_length=200, verbose_name='影片審核說明'),
        ),
        migrations.AddField(
            model_name='tutorpost',
            name='video_status',
            field=models.CharField(choices=[('pending', '審核中'), ('approved', '已上架'), ('rejected', '未通過')], default='pending', max_length=20, verbose_name='影片審核'),
        ),
        migrations.AddField(
            model_name='tutorprofile',
            name='trial_video_note',
            field=models.CharField(blank=True, help_text='退回時寫原因，會寄給老師。', max_length=200, verbose_name='試教影片審核說明'),
        ),
        migrations.AddField(
            model_name='tutorprofile',
            name='trial_video_status',
            field=models.CharField(choices=[('pending', '審核中'), ('approved', '已上架'), ('rejected', '未通過')], default='pending', max_length=20, verbose_name='試教影片審核'),
        ),
        migrations.RunPython(approve_existing, migrations.RunPython.noop),
    ]
