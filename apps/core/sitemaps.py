"""網站地圖 /sitemap.xml：把想讓搜尋引擎收錄的頁面全部列出來。"""

from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from apps.forum.models import Exam, Question
from apps.tutors.areas import indexable_areas
from apps.tutors.models import TutorProfile


class PageSitemap(Sitemap):
    def items(self):
        return ["core:home", "tutors:list", "matching:case-list", "forum:list", "core:teach"]

    def location(self, item):
        return reverse(item)


class AreaSitemap(Sitemap):
    def items(self):
        return indexable_areas()

    def location(self, item):
        return item.url


class TutorSitemap(Sitemap):
    def items(self):
        return TutorProfile.objects.filter(is_accepting=True).order_by("id")

    def location(self, item):
        return reverse("tutors:detail", args=[item.pk])

    def lastmod(self, item):
        return item.updated_at


class QuestionSitemap(Sitemap):
    """討論區題目：有人解題的才收錄。"""

    def items(self):
        return Question.objects.filter(answers__isnull=False).distinct()

    def location(self, item):
        return reverse("forum:detail", args=[item.pk])


class ExamSitemap(Sitemap):
    """歷屆試題：有放題目的科目才收錄，一科一頁。"""

    def items(self):
        return Exam.objects.filter(questions__isnull=False).order_by("kind", "subject").values_list("kind", "subject").distinct()

    def location(self, item):
        return reverse("forum:library", args=item)


SITEMAPS = {"pages": PageSitemap, "areas": AreaSitemap, "tutors": TutorSitemap, "questions": QuestionSitemap, "exams": ExamSitemap}
