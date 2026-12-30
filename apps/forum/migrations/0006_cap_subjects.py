from django.db import migrations

# 會考各科題數（111–115 年都一樣）：依官方參考答案；數學含 2 題非選擇題
SUBJECTS = (("國文", 42), ("英語閱讀", 43), ("英語聽力", 21), ("數學", 27), ("社會", 54), ("自然", 50), ("寫作", 1))


def forwards(apps, schema_editor):
    """英語拆成閱讀和聽力（題號各自從 1 開始）、加上寫作，並填好總題數。"""
    Exam = apps.get_model("forum", "Exam")
    for year in range(111, 116):
        Exam.objects.filter(kind="cap", year=year, subject="英語").update(subject="英語閱讀")
        for order, (subject, count) in enumerate(SUBJECTS):
            Exam.objects.update_or_create(
                kind="cap", year=year, subject=subject, defaults={"order": order, "question_count": count},
            )


class Migration(migrations.Migration):
    dependencies = [("forum", "0005_exam_import")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
