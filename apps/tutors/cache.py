"""老師列表的 Redis 快取。

做法：「版本號」失效法
- 快取存的是「某組搜尋條件＋第幾頁」查出來的老師 id 與總筆數，不存整個老師資料。
  老師的名字、評分等內容每次都從資料庫即時讀，所以畫面上的資料不會過期；
  被快取的只有最花時間的部分：篩選、排序、計算平均評分。
- 每個快取鍵都帶著目前的版本號（tutors:list:v3:...）。
  只要有老師資料、科目或評價變動，就把版本號 +1，舊的快取鍵從此不會再被讀到，
  等 5 分鐘後由 Redis 自動清掉。這樣不用一個一個去找要刪哪些鍵。
"""

import hashlib
import json

from django.core.cache import cache

VERSION_KEY = "tutors:list_version"
LIST_TIMEOUT = 300  # 秒；就算忘了清快取，最多 5 分鐘也會自動更新


def get_version():
    version = cache.get(VERSION_KEY)
    if version is None:
        version = 1
        cache.set(VERSION_KEY, version, None)  # None = 永不過期
    return version


def bump_version():
    """老師列表相關資料有變動時呼叫：讓所有舊的列表快取失效。"""
    try:
        cache.incr(VERSION_KEY)
    except ValueError:  # 版本號還不存在（例如 Redis 剛重開）
        cache.set(VERSION_KEY, 2, None)


def list_key(params, page_number):
    """把搜尋條件與頁碼變成固定長度的快取鍵（同樣條件一定得到同一把鍵）。"""
    raw = json.dumps({"params": params, "page": str(page_number)}, sort_keys=True, ensure_ascii=False)
    digest = hashlib.md5(raw.encode("utf-8")).hexdigest()
    return f"tutors:list:v{get_version()}:{digest}"


def subjects_key():
    return f"tutors:subjects:v{get_version()}"


def styles_key():
    return f"tutors:styles:v{get_version()}"
