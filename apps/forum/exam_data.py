"""會考官方答案與通過率（111–115 年），整理自臺師大心測中心公布的參考答案與各題通過率。"""

import json
from functools import lru_cache
from pathlib import Path

# 選擇題後面還有幾題非選擇題（沒有官方答案可以對）
OPEN_ENDED = {("cap", "數學"): 2}


@lru_cache(maxsize=1)
def _cap():
    return json.loads((Path(__file__).parent / "cap_answers.json").read_text(encoding="utf-8"))


def choice_count(kind, year, subject):
    """選擇題有幾題；沒有資料回傳 None。"""
    facts = _cap().get(str(year), {}).get(subject) if kind == "cap" else None
    return len(facts["answers"]) if facts else None


def answer_and_rate(kind, year, subject, number):
    """回傳（官方答案, 通過率 %）；沒有資料就是空字串和 None。"""
    facts = _cap().get(str(year), {}).get(subject) if kind == "cap" else None
    if not facts or not number or not 1 <= number <= len(facts["answers"]):
        return "", None
    return facts["answers"][number - 1], facts["pass"][number - 1]
