from django.db import migrations, models


class Migration(migrations.Migration):
    """練習紀錄從「一題一筆」改成「每做一次記一筆」；原本的紀錄保留，當成第一次。"""

    dependencies = [("forum", "0008_practice")]

    operations = [
        migrations.RemoveConstraint(model_name="practice", name="one_practice_per_question"),
        migrations.RenameField(model_name="practice", old_name="updated_at", new_name="created_at"),
        migrations.AlterField(
            model_name="practice", name="created_at",
            field=models.DateTimeField(auto_now_add=True, verbose_name="練習時間"),
        ),
        migrations.AlterModelOptions(
            name="practice",
            options={"ordering": ("created_at", "id"), "verbose_name": "練習紀錄", "verbose_name_plural": "練習紀錄"},
        ),
    ]
