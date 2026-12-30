from django.db import migrations

# 108 課綱上路後的考試（111 年起），題型和範圍才和現在的學生有關
YEARS = range(111, 116)
CAP = ("國文", "英語", "數學", "社會", "自然")
GSAT = ("國綜", "英文", "數學A", "數學B", "社會", "自然")
AST = ("數學甲", "物理", "化學", "生物", "歷史", "地理", "公民與社會")
# 目前核對過官方試題的總題數；其他考卷在後台填
COUNTS = {("gsat", 115, "數學A"): 20}


def load(apps, schema_editor):
    Exam = apps.get_model("forum", "Exam")
    for year in YEARS:
        ast = AST if year < 114 else ("數學甲", "數學乙", *AST[1:])  # 114 學年度起新增數學乙
        for kind, subjects in (("cap", CAP), ("gsat", GSAT), ("ast", ast)):
            for order, subject in enumerate(subjects):
                Exam.objects.get_or_create(
                    kind=kind, year=year, subject=subject,
                    defaults={"order": order, "question_count": COUNTS.get((kind, year, subject))},
                )


class Migration(migrations.Migration):
    dependencies = [("forum", "0003_exams")]
    operations = [migrations.RunPython(load, migrations.RunPython.noop)]
