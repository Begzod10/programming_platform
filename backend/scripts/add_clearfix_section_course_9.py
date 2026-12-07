"""HTML CSS course (id 9), lesson 13 "10-dars before-after": explain clearfix.

The lesson's diagram lists "clearfix" as a ::before/::after use case and the
lesson project requires a clearfix, but the lesson never says what it is.
This script:

1. Adds a short "Clearfix nima?" block to the lesson text (text_content and
   the matching text section of sections_json, which is what the student page
   renders), right before the "🐛 Ataylab xato" block if there is one,
   otherwise at the end.
2. Fixes the project requirement: `.clearfix::after { content: ''; clear: both; }`
   does not work without `display: block` (::after is inline by default and
   `clear` only applies to block boxes). Fixed in task_requirements and in any
   project section of sections_json.
3. Writes the same changes into the Russian translation cache, with the new
   source hashes, so RU students see the new block too.

Idempotent: re-running changes nothing once both fixes are in.

The running service serves RU from an in-memory store loaded at startup, so
after a real run the RU text shows only after POST /api/v1/translations/reload
(teacher token) or a service restart.

Usage (from backend/):
    python scripts/add_clearfix_section_course_9.py --dry-run   # prints, writes nothing
    python scripts/add_clearfix_section_course_9.py             # writes
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))  # noqa: E402

from app.db import base as _base  # noqa: E402,F401  (registers all models first)
from sqlalchemy import select  # noqa: E402

from app.models.lesson import Lesson  # noqa: E402
from app.models.translation_cache import TranslationCache  # noqa: E402

COURSE_ID = 9
LESSON_ID = 13
TITLE_MUST_CONTAIN = "before-after"

MARKER = 'id="clearfix-nima"'
# The bug block's <h3> starts with 🐛; its wording differs between fields on prod
# (UZ "Ataylab xato", RU text_content "Намеренная ошибка", RU sections_json "Специальная ошибка").
BUG_MARKER_UZ = BUG_MARKER_RU = "🐛"

CLEARFIX_HTML_UZ = f"""<h3 {MARKER}>🧹 Clearfix nima?</h3>
<p>6-darsda (Div tegi) ko'rgan muammoni eslang: elementlarni <code>float: left</code> bilan yonma-yon qo'ysak, ular oddiy oqimdan "chiqib ketadi". Ota element ularning balandligini hisobga olmaydi va <strong>balandligi 0 bo'lib qoladi</strong>: foni va chegarasi ko'rinmay qoladi.</p>
<p><strong>Clearfix</strong> shu muammoni <code>::after</code> yordamida hal qiladi. Ota elementning eng oxiriga ko'rinmas bo'sh element qo'shamiz va unga <code>clear: both</code> beramiz. Bu element float'lardan pastga tushadi va ota elementni ularni o'rab olishga majbur qiladi.</p>
<pre><code class="lang-css">.clearfix::after {{
  content: "";     /* ::after paydo bo'lishi uchun shart */
  display: block;  /* clear faqat block elementda ishlaydi */
  clear: both;     /* chap va o'ng float'lardan pastga tushadi */
}}</code></pre>
<pre><code class="lang-html">&lt;div class="clearfix" style="border: 2px solid black;"&gt;
  &lt;div style="float:left; width:150px; height:100px; background:lightblue;"&gt;Chap&lt;/div&gt;
  &lt;div style="float:left; width:150px; height:100px; background:lightcoral;"&gt;O'ng&lt;/div&gt;
&lt;/div&gt;</code></pre>
<p><strong>Natija:</strong> qora chegara endi ikkala qutini o'rab turadi. <code>clearfix</code> klassini olib tashlasangiz, chegara ingichka chiziqqa aylanadi.</p>
<p><strong>Esda tuting:</strong> uchala qator ham kerak. <code>content</code> bo'lmasa <code>::after</code> umuman yaratilmaydi, <code>display: block</code> bo'lmasa <code>clear</code> ishlamaydi.</p>
<p>💡 Hozir elementlarni yonma-yon qo'yish uchun ko'pincha <code>display: flex</code> ishlatiladi (7-darsda o'rgangansiz), u bunday muammo keltirib chiqarmaydi. Lekin eski saytlar kodida clearfix'ni tez-tez uchratasiz.</p>"""

CLEARFIX_HTML_RU = f"""<h3 {MARKER}>🧹 Что такое clearfix?</h3>
<p>Вспомните проблему из 6-го урока (тег div): если поставить элементы рядом с помощью <code>float: left</code>, они "выпадают" из обычного потока. Родитель не учитывает их высоту, и его <strong>высота становится 0</strong>: фон и рамка пропадают.</p>
<p><strong>Clearfix</strong> решает эту проблему с помощью <code>::after</code>. В самый конец родителя добавляем невидимый пустой элемент и задаём ему <code>clear: both</code>. Он опускается ниже float-элементов и заставляет родителя охватить их.</p>
<pre><code class="lang-css">.clearfix::after {{
  content: "";     /* без этого ::after не появится */
  display: block;  /* clear работает только у блочного элемента */
  clear: both;     /* опускается ниже левых и правых float */
}}</code></pre>
<pre><code class="lang-html">&lt;div class="clearfix" style="border: 2px solid black;"&gt;
  &lt;div style="float:left; width:150px; height:100px; background:lightblue;"&gt;Слева&lt;/div&gt;
  &lt;div style="float:left; width:150px; height:100px; background:lightcoral;"&gt;Справа&lt;/div&gt;
&lt;/div&gt;</code></pre>
<p><strong>Результат:</strong> чёрная рамка теперь охватывает оба блока. Уберите класс <code>clearfix</code>, и рамка превратится в тонкую линию.</p>
<p><strong>Запомните:</strong> нужны все три строки. Без <code>content</code> псевдоэлемент <code>::after</code> вообще не создаётся, без <code>display: block</code> не работает <code>clear</code>.</p>
<p>💡 Сейчас для размещения элементов рядом чаще используют <code>display: flex</code> (вы проходили его в 7-м уроке), он такой проблемы не создаёт. Но в коде старых сайтов clearfix встречается часто.</p>"""

OLD_REQ_SNIPPET = ".clearfix::after { content: ''; clear: both; }"
NEW_REQ_SNIPPET = ".clearfix::after { content: ''; display: block; clear: both; }"


def insert_block(html: str, block: str, bug_marker: str) -> str:
    """Put block right before the first <h3> whose text holds bug_marker, else append. No-op if already there."""
    if MARKER in html:
        return html
    h3 = _bug_h3(html, bug_marker)
    if h3 != -1:
        return html[:h3] + block + "\n\n" + html[h3:]
    return html + "\n\n" + block


def _bug_h3(html: str, bug_marker: str) -> int:
    found = re.search(r"<h3\b[^>]*>[^<]*" + re.escape(bug_marker), html)
    return found.start() if found else -1


def fix_req(text: str) -> str:
    return text.replace(OLD_REQ_SNIPPET, NEW_REQ_SNIPPET)


def fix_sections(sections_json: str, block: str, bug_marker: str) -> str:
    """Add block to the text section holding bug_marker (else the last text section)
    and fix the snippet in every project section. Returns the input unchanged if nothing to do."""
    tree = json.loads(sections_json)
    changed = False
    texts = [s for s in tree if isinstance(s, dict) and s.get("type") == "text"]
    if texts and not any(MARKER in (s.get("html") or "") for s in texts):
        target = next((s for s in texts if _bug_h3(s.get("html") or "", bug_marker) != -1), texts[-1])
        target["html"] = insert_block(target.get("html") or "", block, bug_marker)
        changed = True
    for s in tree:
        if isinstance(s, dict) and s.get("type") == "project" and OLD_REQ_SNIPPET in (s.get("requirements") or ""):
            s["requirements"] = fix_req(s["requirements"])
            changed = True
    return json.dumps(tree, ensure_ascii=False) if changed else sections_json


async def _ru_row(db, lesson_id: int, field: str):
    return (await db.execute(select(TranslationCache).where(
        TranslationCache.entity_type == "lesson", TranslationCache.entity_id == lesson_id,
        TranslationCache.lang == "ru", TranslationCache.field_name == field,
    ))).scalar_one_or_none()


async def run(db, dry_run: bool, lesson_id: int = LESSON_ID, course_id: int = COURSE_ID) -> list[str]:
    from write_ru_translations import _write  # noqa: E402  (imports app settings)

    log: list[str] = []
    lesson = (await db.execute(select(Lesson).where(Lesson.id == lesson_id))).scalar_one()
    if lesson.course_id != course_id or TITLE_MUST_CONTAIN not in (lesson.title or ""):
        raise SystemExit(f"lesson {lesson_id} is {lesson.title!r} in course {lesson.course_id}; stop")
    log.append(f"lesson {lesson_id}: {lesson.title!r} (course {lesson.course_id})")

    # Read the RU rows before touching the Uzbek columns (autoflush).
    ru = {f: await _ru_row(db, lesson_id, f) for f in ("text_content", "sections_json", "task_requirements")}

    # Uzbek side: compute every new value first, so RU hashes match the final source.
    new_uz = {
        "text_content": insert_block(lesson.text_content or "", CLEARFIX_HTML_UZ, BUG_MARKER_UZ)
        if lesson.text_content is not None else None,
        "sections_json": fix_sections(lesson.sections_json, CLEARFIX_HTML_UZ, BUG_MARKER_UZ)
        if lesson.sections_json else lesson.sections_json,
        "task_requirements": fix_req(lesson.task_requirements or "") if lesson.task_requirements else None,
    }
    ru_transform = {
        "text_content": lambda t: insert_block(t, CLEARFIX_HTML_RU, BUG_MARKER_RU),
        "sections_json": lambda t: fix_sections(t, CLEARFIX_HTML_RU, BUG_MARKER_RU),
        "task_requirements": fix_req,
    }

    for field, new in new_uz.items():
        old = getattr(lesson, field)
        if new is None or new == old:
            log.append(f"{field}: nothing to change, skip")
            continue
        setattr(lesson, field, new)
        log.append(f"{field}: updated ({len(old or '')} -> {len(new)} chars)")
        row = ru[field]
        if row is None:
            log.append(f"RU {field}: no cached translation, skip")
            continue
        new_ru = ru_transform[field](row.translated_text or "")
        if new_ru == row.translated_text:
            log.append(f"RU {field}: WARNING nothing matched in cached RU, only the source hash is refreshed (check by hand)")
        else:
            log.append(f"RU {field}: updated")
        await _write(db, "lesson", lesson_id, field, new, new_ru)

    req = lesson.task_requirements or ""
    if NEW_REQ_SNIPPET in req:
        log.append(f"requirement now: {NEW_REQ_SNIPPET}")
    elif re.search(r"\.clearfix::after\s*\{[^}]*display:\s*block", req):
        log.append("task_requirements: clearfix line already has display: block, left as is")
    else:
        log.append("task_requirements: clearfix snippet NOT found, nothing changed there. Current text:\n" + req)

    if dry_run:
        await db.rollback()
        log.append("DRY RUN: nothing written")
    else:
        await db.commit()
        log.append("written (RU shows after POST /api/v1/translations/reload or a restart)")
    return log


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    from app.db.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        for line in await run(db, args.dry_run):
            print(line)


if __name__ == "__main__":
    asyncio.run(main())
