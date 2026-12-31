"""歷屆試題的官方資料：會考（臺師大心測中心）、學測和分科測驗（大考中心），111–115 年。"""

import json
from functools import lru_cache
from pathlib import Path

# 選擇題後面還有幾題非選擇題（沒有官方答案可以對）
OPEN_ENDED = {("cap", "數學"): 2}


@lru_cache(maxsize=1)
def _cap():
    return json.loads((Path(__file__).parent / "cap_answers.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _ceec():
    return json.loads((Path(__file__).parent / "ceec_answers.json").read_text(encoding="utf-8"))


def ceec_exam(kind, year, subject):
    """學測、分科一份考卷的資料：count 題數、answers 答案、multi 多選題號、scoring 評分原則網址。"""
    return _ceec().get(kind, {}).get(str(year), {}).get(subject, {})


def scoring_url(kind, year, subject):
    return ceec_exam(kind, year, subject).get("scoring", "")


def choice_count(kind, year, subject):
    """選擇題有幾題；沒有資料就是 0。"""
    facts = _cap().get(str(year), {}).get(subject) if kind == "cap" else None
    return len(facts["answers"]) if facts else 0


def answer_and_rate(kind, year, subject, number):
    """回傳（官方答案, 通過率 %）；沒有資料就是空字串和 None。

    答案是字串：單選 "C"、多選 "ACD"；選填題是每一格的清單 ["9", "1", "0"]。
    """
    if kind != "cap":
        return ceec_exam(kind, year, subject).get("answers", {}).get(str(number), ""), None
    facts = _cap().get(str(year), {}).get(subject) if kind == "cap" else None
    if not facts or not number or not 1 <= number <= len(facts["answers"]):
        return "", None
    return facts["answers"][number - 1], facts["pass"][number - 1]


@lru_cache(maxsize=1)
def _transcripts():
    return json.loads((Path(__file__).parent / "cap_transcripts.json").read_text(encoding="utf-8"))


def transcript(kind, year, subject, number):
    """英語聽力的逐字稿（官方錄音稿）；沒有就是空字串。"""
    if (kind, subject) != ("cap", "英語聽力"):
        return ""
    return _transcripts().get(str(year), {}).get(str(number), "")


@lru_cache(maxsize=256)
def solution(name):
    """自己整理的參考解答，檔名例如 solutions/115會考_數學_非選1.txt，格式跟題目文字檔一樣。"""
    path = Path(__file__).parent / "solutions" / f"{name}.txt"
    return path.read_text(encoding="utf-8").strip() if path.exists() else ""


# 寫作測驗：各級分的重點（依官方評分規準的四個面向改寫），範文連到官方公布的樣卷
WRITING_LEVELS = {
    6: "很優秀。選材緊扣題目，還能進一步說明來凸顯主旨；結構完整、前後連貫；用詞精確、句型有變化；幾乎沒有錯字。",
    5: "在一般水準之上。選材適當，主旨說得清楚；結構大致完整，偶爾轉折不順；用詞正確、句子通順；錯字很少。",
    4: "已達一般水準。選材大致切題，但說明不夠充分；段落之間偶爾不連貫；意思表達得清楚，偶爾有冗詞；有一些錯字。",
    3: "還不夠充分。有試著選材，但不夠適當或發展不足；結構鬆散、前後不連貫；用詞不太精確、贅詞較多；錯字會影響閱讀。",
    2: "有明顯缺點。選材不足或不太切題；結構不完整，連貫不起來；常用錯詞、句子不通順；錯字較多。",
    1: "有嚴重缺點。只抄題目或說明，看不出主旨；沒有明顯的段落；句子多半難以理解；錯字非常多。",
}
WRITING_SAMPLES = {
    # 年度: 六級分到一級分的官方樣卷（Google 雲端硬碟檔案編號）
    115: (
        "1MSG0LyS7baOyiQljRUhAnav11YCl81AB 1ouJumyoxquh1ATPkquwmK0xfeeJGyW28 1Yf5EmXto6V2K--jZ4tfR8-hYzRMIQ3I9 "
        "1_GJZMfcChtvM_DQIXOPTb5f82ruEKTWn 1mS81C5952AMQQOb3dr07YheaOJXdNQ6e 13GtEq6MJQantl8i8JeogplVjD6y67if9"
    ),
    114: (
        "12qsAjT9hZmLlUVlyIVuWXBVh2EwN_dNn 1-dF82RWJZmPur8ZS_H2FTZ94KEHFc5R5 1KAwA7ciXY1bSBeWGPPYSNuuh1iG31TWB "
        "1ETD6ijohLO4TXxugi5BgjhByXhxdTyRG 1d-z3cn0MPMLj1P0gRVrIZnHDB2sI6x9x 1WFBMajVFGw2tkAiVF2degOM28yGBnwaP"
    ),
    113: (
        "1K7Z2yQ9s-UpgoYSuOKhxnTvv9TlFwwFO 1RX4DlMGGUTXRUBIwueC4LGo6p7Lox4iN 11ciX2wAIYjjgceu81mwOd4Rq4lYdYMw0 "
        "1WvR7iPlF4wrweXvImvx1i8wY9oN6OxHb 1tgW6UuyeZ_I0-N80AaZ17uvW6Dvt_JHN 1mimetKVCcVHcal93-IW7scnsja6DlxNP"
    ),
    112: (
        "1x2RjSG5jR9ahz9GJgjX78oHaGdphhhmY 12qM8jSZRWipRXGwUE45FElhf4OmnSw9S 1nMSkzBqWeMboitOQHeEYP6QrvSOucak4 "
        "1DL_AbbejRdtoBnnFO6FdstuY9-aRzYGE 117u2Cd6zVJWdCJzHS-MfKLLjEXfo8CE6 1MbUxO0nhWCjkLFu2iARpTqW8rsi9isDv"
    ),
    111: (
        "1SXBUEWkZD4qAZpJaMtayd6oBkcx7Kl1L 10Th-dkkR-Cesgbc8QzlEgRThZvXGgjtl 1JKwK43EuSZjGstPRYtQAjznAsCP0V3Cn "
        "1XMvWkIqRV1ugpwj5L10cMx1vqB4urVX5 1Bfuv_CNbCcg5Ye6TX39Gm4MdCCIzrN0F 1NN-plCtEvrJ1AriYqOCe51zNO1KLgB4p"
    ),
}


def writing_levels(kind, year, subject):
    """[(級分, 重點, 官方樣卷網址)]；不是會考寫作就是空的。"""
    if (kind, subject) != ("cap", "寫作"):
        return []
    samples = dict(zip(range(6, 0, -1), WRITING_SAMPLES.get(year, "").split()))
    return [
        (level, text, f"https://drive.google.com/file/d/{samples[level]}/view" if level in samples else "")
        for level, text in WRITING_LEVELS.items()
    ]


@lru_cache(maxsize=1)
def _choices():
    return json.loads((Path(__file__).parent / "cap_choices.json").read_text(encoding="utf-8"))


def choice_rate(kind, year, subject, number, letter):
    """當年全國有百分之幾的考生選這個選項；沒有統計就是 None。"""
    rows = _choices().get(str(year), {}).get(subject, []) if kind == "cap" else []
    row = rows[number - 1] if number and 1 <= number <= len(rows) else None
    return row["ABCD".index(letter)] if row and letter in list("ABCD") else None


# 官方一律給分的題目：(考試, 年度, 科目, 題號)。通過率和選項統計都是空的，選什麼都算對
FREE_POINTS = {
    ("cap", 112, "英語閱讀", 1): "官方一律給分（跟 108 年公告的參考試題重複）",
    ("ast", 114, "歷史", 14): "官方一律給分（題目用詞不夠周延，沒有標準答案）",
}


def is_free_point(kind, year, subject, number):
    return (kind, year, subject, number) in FREE_POINTS


def scoring_note(kind, year, subject, number):
    """跟一般選擇題不一樣的計分方式，題目上要標出來；沒有就是空字串。"""
    if is_free_point(kind, year, subject, number):
        return FREE_POINTS[(kind, year, subject, number)]
    if (kind, subject) == ("cap", "寫作"):
        return "整篇給 0 到 6 級分"
    if (kind, subject) == ("gsat", "國寫"):
        return "這題滿分 25 分"
    if (kind, subject) == ("cap", "數學") and number and number > choice_count(kind, year, subject):
        return "依解題過程給 0 到 3 級分，只寫答案不給分"
    return ""
