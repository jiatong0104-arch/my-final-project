"""匯入整理好的試題資料夾：每題一個文字檔（01.txt、非選1.txt），圖片和音檔用檔名標在文字裡。"""

import re
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.db import transaction

from apps.core.uploads import clean_image

from .exam_data import OPEN_ENDED
from .forms import exam_title
from .models import Question, QuestionFile
from .templatetags.exam_text import MARK

IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".webp")
MAX_AUDIO_MB = 10


def check_folder(exam, folder):
    """資料夾名稱例如「115會考_數學_題目」；年度、考試或科目不對就擋下來，避免傳錯考卷。"""
    kinds = {"cap": "會考", "gsat": "學測", "ast": "分科(?:測驗)?"}
    if folder and not re.match(rf"{exam.year}{kinds[exam.kind]}_{re.escape(exam.subject)}(?:_|$)", folder):
        raise ValidationError(f"資料夾「{folder}」看起來不是 {exam} 的題目，請確認有沒有選錯。")


def number_of(exam, stem):
    """01 → 1；非選1 → 接在選擇題後面。看不懂的檔名回傳 None。"""
    match = re.fullmatch(r"(非選)?(\d{1,3})", stem)
    if not match:
        return None
    number = int(match.group(2))
    if match.group(1):
        open_ended = OPEN_ENDED.get((exam.kind, exam.subject), 0)
        if not open_ended or not exam.question_count or not 1 <= number <= open_ended:
            return None
        number += exam.question_count - open_ended
    return number if 1 <= number <= exam.max_number else None


def clean_attachment(file, name):
    if Path(name).suffix.lower() in IMAGE_TYPES:
        return clean_image(file, max_side=1600)
    head = file.read(3)
    file.seek(0)
    # MP3：開頭是 ID3 標籤，或 0xFF 加上同步位元
    if not (head == b"ID3" or (head[:1] == b"\xff" and head[1:2] and head[1] & 0xE0 == 0xE0)):
        raise ValidationError(f"{name} 不是可以播放的 MP3。")
    if file.size > MAX_AUDIO_MB * 1024 * 1024:
        raise ValidationError(f"{name} 超過 {MAX_AUDIO_MB} MB。")
    return file


def import_folder(exam, uploads, author, folder=""):
    """回傳（新增題號, 更新題號, 跳過的說明）。有任何檔案不對就整批不存。

    先前匯入過的題目會更新內容、保留留言；使用者自己開的討論不會被蓋掉。
    """
    check_folder(exam, folder)
    by_name = {Path(f.name).name: f for f in uploads}
    texts, problems = {}, []
    for name, file in by_name.items():
        if Path(name).suffix.lower() != ".txt":
            continue
        number = number_of(exam, Path(name).stem)
        if number is None:
            problems.append(f"{name} 的檔名看不出題號")
            continue
        try:
            body = file.read().decode("utf-8-sig").strip()
        except UnicodeDecodeError:
            problems.append(f"{name} 不是 UTF-8 文字檔")
            continue
        names = list(dict.fromkeys(m.group(2) for m in MARK.finditer(body)))
        problems += [f"{name} 用到的 {n} 不在資料夾裡" for n in names if n not in by_name]
        if not body:
            problems.append(f"{name} 是空的")
        texts[number] = (body, names)
    if not texts and not problems:
        problems.append("資料夾裡沒有題目的文字檔")
    if problems:
        raise ValidationError(problems)

    existing = {q.number: q for q in exam.questions.all()}
    skipped = [f"第 {exam.number_label(n)} 題已經有人開討論了" for n in texts if n in existing and not existing[n].is_formatted]
    todo = {n: v for n, v in texts.items() if n not in existing or existing[n].is_formatted}

    # 先把檔案都傳好，最後才一次寫進資料庫：避免上傳檔案的時候鎖住資料庫、卡到其他使用者
    saved = []
    try:
        ready = {}
        for number, (_, names) in todo.items():
            ready[number] = []
            for name in names:
                content = clean_attachment(by_name[name], name)
                field = QuestionFile._meta.get_field("file")
                stored = default_storage.save(field.generate_filename(None, content.name), content)
                saved.append(stored)
                ready[number].append((name, stored))
        added, updated = [], []
        with transaction.atomic():
            for number, (body, _) in sorted(todo.items()):
                question = existing.get(number)
                if question is None:
                    question = Question.objects.create(
                        exam=exam, number=number, author=author, title=exam_title(exam, number),
                        body=body, is_formatted=True,
                    )
                    added.append(number)
                else:
                    question.body = body
                    question.save(update_fields=["body"])
                    for old in question.files.all():
                        old.delete()
                    updated.append(number)
                QuestionFile.objects.bulk_create(
                    QuestionFile(question=question, name=name, file=stored) for name, stored in ready[number]
                )
    except Exception:
        for stored in saved:
            default_storage.delete(stored)
        raise
    return added, updated, skipped
