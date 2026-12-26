"""給搜尋引擎和使用者直接進入的地區、科目頁面，例如「台北大安區國中數學家教」。

- 頁面內容就是老師列表的篩選結果，只是有自己的網址、標題和介紹。
- 有哪些頁面，由目前開放接案的老師決定；沒有老師的組合不會放進網站地圖，也不會被連結。
"""

from collections import Counter
from dataclasses import dataclass

from django.core.cache import cache
from django.urls import reverse

from . import cache as tutor_cache
from .districts import DISTRICTS
from .models import CITY_CHOICES, City, Subject, TutorProfile

# 「行政區＋科目」的組合最多，只有一位老師時內容和上一層幾乎一樣，所以至少兩位才讓搜尋引擎收錄
MIN_TUTORS_DISTRICT_SUBJECT = 2


@dataclass(frozen=True)
class Area:
    """一個頁面：縣市、行政區、科目都可以是空的，但至少要有縣市或科目。"""

    city: str = ""
    district: str = ""
    subject: str = ""

    @property
    def place(self):
        """完整地名：台北市大安區"""
        return (City(self.city).label if self.city else "") + self.district

    @property
    def short_place(self):
        """大家搜尋時會打的說法：台北大安區、苗栗。新竹、嘉義的市和縣同名，所以保留。"""
        if not self.city:
            return ""
        label = City(self.city).label
        return (label if label[:2] in ("新竹", "嘉義") else label[:-1]) + self.district

    @property
    def name(self):
        """例如：台北大安區國中數學家教"""
        return f"{self.short_place}{self.subject}家教"

    @property
    def url(self):
        if not self.city:
            return reverse("tutors:area-subject", args=[self.subject])
        parts = [part for part in (self.district, self.subject) if part]
        return reverse(f"tutors:area-{len(parts) + 1}", args=[self.city.replace("_", "-"), *parts])


def official_subjects():
    """{科目名稱: 科目}，只含管理員維護的科目（老師自己輸入的不做成頁面）。"""
    return {str(s): s for s in Subject.objects.filter(is_custom=False) if "/" not in str(s)}


def find_area(city="", first="", second=""):
    """把網址的各段變成 Area；有任何一段不存在就回傳 None。"""
    subjects = official_subjects()
    if not city:
        return Area(subject=first) if first in subjects else None
    city = city.replace("-", "_")
    if city not in DISTRICTS:
        return None
    if second:
        valid = first in DISTRICTS[city] and second in subjects
        return Area(city, first, second) if valid else None
    if not first:
        return Area(city)
    if first in DISTRICTS[city]:
        return Area(city, first)
    return Area(city, subject=first) if first in subjects else None


def area_counts():
    """每個頁面有幾位老師：{Area: 人數}。老師資料一變動就會重算（和老師列表共用版本號）。"""
    key = f"tutors:areas:v{tutor_cache.get_version()}"
    counts = cache.get(key)
    if counts is None:
        counts = Counter()
        subjects = set(official_subjects())
        tutors = TutorProfile.objects.filter(is_accepting=True).prefetch_related("subjects", "districts")
        for tutor in tutors:
            taught = [name for name in map(str, tutor.subjects.all()) if name in subjects]
            districts = tutor.districts.all()
            places = {(tutor.city, "")} | {(d.city, "") for d in districts} | {(d.city, d.name) for d in districts}
            places = {place for place in places if place[0] in DISTRICTS}
            counts.update(Area(subject=name) for name in taught)
            counts.update(Area(city, district) for city, district in places)
            counts.update(Area(city, district, name) for city, district in places for name in taught)
        cache.set(key, counts, tutor_cache.LIST_TIMEOUT)
    return counts


def is_indexable(area, count):
    return count >= (MIN_TUTORS_DISTRICT_SUBJECT if area.district and area.subject else 1)


def indexable_areas():
    """要放進網站地圖的頁面，順序固定。"""
    return sorted(
        (area for area, count in area_counts().items() if is_indexable(area, count)),
        key=lambda area: (area.city, area.district, area.subject),
    )


def links(**fixed):
    """某個範圍底下可以點的頁面：home 用 links()，台北市用 links(city="taipei")。

    回傳 {"cities": [...], "districts": [...], "subjects": [...]}，每一項是 (顯示文字, 網址, 老師人數)。
    """
    here = Area(**fixed)
    counts = area_counts()

    def pick(areas, label):
        return [(label(a), a.url, counts[a]) for a in areas if is_indexable(a, counts.get(a, 0))]

    cities = [] if here.city else pick([Area(c, subject=here.subject) for c, _ in CITY_CHOICES], lambda a: a.name)
    districts = [] if here.district or not here.city else pick(
        [Area(here.city, d, here.subject) for d in DISTRICTS[here.city]], lambda a: a.district + a.subject + "家教",
    )
    subjects = [] if here.subject else pick(
        [Area(here.city, here.district, name) for name in official_subjects()], lambda a: a.name,
    )
    subjects.sort(key=lambda item: -item[2])
    return {"cities": cities, "districts": districts, "subjects": subjects[:16]}
