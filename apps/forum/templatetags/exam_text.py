"""把匯入的試題文字轉成網頁：圖片、音檔、表格、選項；數學式留給瀏覽器的 KaTeX 畫。

使用者輸入的內容一律先跳脫（escape），再只放回我們自己產生的標籤，所以不會被塞進惡意程式碼。
"""

import re

from django import template
from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe

from apps.forum.exam_layout import OPTION, split

register = template.Library()

MARK = re.compile(r"\[(圖片|音檔)：([^\]]+)\]")
UNDERLINE = re.compile(r"&lt;u&gt;(.*?)&lt;/u&gt;")
BOLD = re.compile(r"\*\*(.+?)\*\*")


def inline(text, files):
    html, last = "", 0
    for match in MARK.finditer(text):
        html += escape(text[last:match.start()])
        kind, name = match.groups()
        url = files.get(name)
        if url is None:
            html += escape(f"（缺少{kind}）")
        elif kind == "圖片":
            html += format_html('<img src="{}" alt="題目附圖" loading="lazy">', url)
        else:
            html += format_html('<audio src="{}" controls preload="none"></audio>', url)
        last = match.end()
    html += escape(text[last:])
    return BOLD.sub(r"<strong>\1</strong>", UNDERLINE.sub(r"<u>\1</u>", html))


def table(rows, files):
    cells = [[cell.strip() for cell in row.strip().strip("|").split("|")] for row in rows]
    has_head = len(cells) > 1 and all(re.fullmatch(r":?-+:?", cell) for cell in cells[1])
    body = cells[2:] if has_head else cells
    html = "<thead><tr>" + "".join(f"<th>{inline(c, files)}</th>" for c in cells[0]) + "</tr></thead>" if has_head else ""
    html += "<tbody>" + "".join(
        "<tr>" + "".join(f"<td>{inline(c, files)}</td>" for c in row) + "</tr>" for row in body
    ) + "</tbody>"
    return f'<div class="exam-table"><table>{html}</table></div>'


def options(items, files):
    pictures = all("[圖片：" in text for _, text in items)
    html = "".join(f"<li><span>({letter})</span><div>{inline(text, files)}</div></li>" for letter, text in items)
    return f'<ul class="exam-options{" exam-options-pictures" if pictures else ""}">{html}</ul>'


def render(body, files):
    html, rows, items = [], [], []

    def flush():
        if rows:
            html.append(table(rows, files))
            rows.clear()
        if items:
            html.append(options(items, files))
            items.clear()

    for line in body.splitlines():
        option = OPTION.match(line)
        if line.startswith("|"):
            if items:
                flush()
            rows.append(line)
        elif option:
            if rows:
                flush()
            items.append(option.groups())
        else:
            flush()
            if line.strip():
                html.append(f"<p>{inline(line, files)}</p>")
    flush()
    return mark_safe("".join(html))


@register.inclusion_tag("forum/_exam_text.html")
def exam_text(question, same_passage=False, compact=False):
    """題目內容：文章（如果有）、分隔線、問題和選項。

    same_passage：列表裡跟上一題同一篇文章，就不重複顯示；compact：列表裡長文章先收起來。
    """
    files = {item.name: item.file.url for item in question.files.all()}
    layout = split(question.body, has_reading=question.exam is not None and question.exam.subject == "國文")
    return {
        "passage": render(layout.passage, files) if not same_passage else "",
        "question": render(layout.question, files),
        "same_passage": same_passage and layout.passage,
        "is_long": compact and len(layout.passage) > 350,
    }


@register.filter
def exam_format(text):
    """參考解答、逐字稿：格式跟題目一樣，只是沒有附檔。"""
    return render(text, {})


@register.filter
def exam_label(exam, number):
    label = exam.number_label(number)
    return label if label.startswith("非選") else f"第 {label} 題"
