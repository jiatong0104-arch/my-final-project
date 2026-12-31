"""看懂題目文字的結構：哪裡是文章、哪裡是問題、有哪些選項。題目文字檔的格式說明在 PROJECT.md。"""

import re
from typing import NamedTuple

LETTER_OPTION = re.compile(r"^\(([A-J])\)\s*(.*)$")
# 學測、分科數學的選項是 (1)(2)(3)；非選擇題的小題也長這樣，所以要官方答案是數字時才當成選項
NUMBER_OPTION = re.compile(r"^\((\d)\)\s*(.*)$")
# 題組的第一行：「請閱讀以下短文，並回答33～34題：」、「18-20題為題組」或英文題組的「(24-26)」
GROUP = re.compile(r"^(?:\d+\s*[-–～~至]\s*\d+\s*題為題組.*|.*回答.*?\d+\s*[～~至\-–]\s*\d+\s*題.*|\(\d+\s*[-–～~]\s*\d+\))$")
# 同一段裡先引一段文字、再問問題：「……。」根據本文，下列何者……？
QUOTED = re.compile(r"^(.{40,}」)\s*((?:根據|依據|關於)[^」]*？)$")


class Layout(NamedTuple):
    passage: str  # 文章、資料；沒有就是空字串
    question: str  # 問題本人，包含選項和後面的註解


def group_header(body):
    first = body.lstrip().split("\n", 1)[0].strip()
    return first if GROUP.match(first) else ""


def option_pattern(numeric=False):
    return NUMBER_OPTION if numeric else LETTER_OPTION


def choices(body, numeric=False):
    return [m.group(1) for m in map(option_pattern(numeric).match, body.splitlines()) if m]


def split(body, has_reading=False, numeric=False):
    """把文章和問題切開，網頁才能在中間畫線。

    題組：問題是選項前面的最後一段。has_reading（國文）的單題：最後一行是問句，前面就是文章。
    """
    lines = body.strip().splitlines()
    option = option_pattern(numeric)
    first_option = next((i for i, line in enumerate(lines) if option.match(line)), len(lines))
    head, tail = lines[:first_option], lines[first_option:]
    while head and not head[-1].strip():
        head.pop()
    at = None
    if group_header(body):
        blanks = [i for i, line in enumerate(head) if not line.strip()]
        at = blanks[-1] if blanks else None
    elif has_reading and head:
        if len(head) > 1 and head[-1].rstrip().endswith("？"):
            at = len(head) - 1
        elif len(head) == 1 and (match := QUOTED.match(head[0])):
            head, at = list(match.groups()), 1
    if not at:
        return Layout("", body.strip())
    return Layout("\n".join(head[:at]).strip(), "\n".join([*head[at:], *tail]).strip())
