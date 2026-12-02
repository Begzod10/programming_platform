"""End-of-quarter "summative" test built from the lessons a student finished.

Flow: GET /available (how big a test can I get?) -> POST /start (server picks
the questions, shuffles every question's options and balances where the
correct answer lands, stores it all) -> client plays it fullscreen ->
POST /{id}/violation each time the student leaves fullscreen / the tab ->
POST /{id}/submit (graded here). The correct answers never leave the server
until the attempt is finished.

Turon school students only. Per school quarter there are three tests —
summative 1, summative 2 and a final — each open in a fixed 7-day window from
services/summative_calendar.py, ONE attempt each (a teacher can reopen one
test for one student once). A closed window with no attempt counts 0, worked
out on read (no rows are created for it).

Question sources, all limited to lessons the student has COMPLETED:
  1. LessonQuestion bank (quiz kind) — the main source, in the student's language
  2. LessonVocabulary — "which term matches this definition?"
  3. Quiz/Question rows of the courses those lessons belong to
"""
import random
import re
from datetime import datetime, timedelta, timezone
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rate_limit import rate_limit
from app.dependencies import get_current_instructor, get_current_student, get_db
from app.models.group import Group, student_groups
from app.models.lesson import Lesson, LessonCompletion, LessonVocabulary
from app.models.lesson_question import LessonQuestion
from app.models.quiz import Question, Quiz
from app.models.summative import SummativeAttempt, SummativeReopen, SummativeSet
from app.models.user import Student
from app.services import summative_calendar as cal
from app.utils.datetime_utils import utcnow

router = APIRouter()

# Questions / minutes per test live in summative_calendar.SIZES (30/30, final 40/45).
# (Old: one free test any time, 30 questions, retakes cost 30% of the points.)
MAX_HINTS = 3               # 💡 per test
MIN_QUESTIONS = 10          # below this a "summative" isn't meaningful
REOPEN_DAYS = 7             # a teacher's reopen can be used for this long
GRACE_SECONDS = 20          # network slack on the deadline
MAX_VIOLATIONS = 3          # leaving fullscreen/the tab this often ends the test
VOCAB_MAX_SHARE = 0.3

_CYR = re.compile(r"[А-Яа-яЁё]")


def _lang_of(text: str) -> str:
    return "ru" if _CYR.search(text or "") else "uz"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


# ── question pool ───────────────────────────────────────────────────────────

# DISABLED — school-quarter filter (used by teacher-built tests)
# # School quarters (month ranges, inclusive): the academic year starts 1 September.
# _QUARTER_MONTHS = {1: (9, 10), 2: (11, 12), 3: (1, 3), 4: (4, 5)}
#
#
# def _quarter_range(quarter: int, anchor: datetime):
#     """[start, end) of a school quarter in the academic year `anchor` falls in."""
#     if quarter not in _QUARTER_MONTHS:
#         return None
#     year = anchor.year if anchor.month >= 9 else anchor.year - 1  # academic year's September
#     m1, m2 = _QUARTER_MONTHS[quarter]
#     y1 = year if m1 >= 9 else year + 1
#     y2 = year if m2 >= 9 else year + 1
#     start = datetime(y1, m1, 1, tzinfo=timezone.utc)
#     end = datetime(y2 + (1 if m2 == 12 else 0), 1 if m2 == 12 else m2 + 1, 1, tzinfo=timezone.utc)
#     return start, end
#
#
# async def _completed_lessons(db: AsyncSession, student_id: int, tset: Optional[SummativeSet] = None) -> List[int]:
#     """Lessons finished in the test's period: the teacher's chosen school
#     quarter, or (no set / quarter 0) the last ~3 months."""
#     rng = _quarter_range(tset.quarter, tset.created_at) if tset is not None and tset.quarter else None
#     stmt = select(LessonCompletion.lesson_id).where(LessonCompletion.student_id == student_id)
#     if rng:
#         stmt = stmt.where(LessonCompletion.completed_at >= rng[0], LessonCompletion.completed_at < rng[1])
#     else:
#         stmt = stmt.where(LessonCompletion.completed_at >= utcnow() - timedelta(days=QUARTER_DAYS))
#     return list((await db.execute(stmt)).scalars().all())
#
#
# (the Turon calendar version of _completed_lessons is further down)



async def _build_pool(db: AsyncSession, lesson_ids: List[int], lang: str) -> List[dict]:
    """Raw questions {text, options, correct(index), kind, explanation} with
    the answer still in its ORIGINAL position (shuffled later)."""
    if not lesson_ids:
        return []
    pool: List[dict] = []
    seen = set()

    def add(text, options, correct, kind, explanation=None, lesson_id=None):
        key = _norm(text)
        options = [str(o) for o in options if o is not None and str(o).strip()]
        if (
            not key or key in seen or correct is None or not (0 <= correct < len(options))
            or len(options) < 2 or len(set(map(_norm, options))) != len(options)
        ):
            return
        seen.add(key)
        pool.append({"text": text, "options": options, "correct": correct, "kind": kind,
                     "explanation": explanation, "lesson_id": lesson_id})

    # 1) lesson question bank — uz and ru rows are paired translations, so use
    #    the student's language and only fall back to the other if none exist.
    bank = (await db.execute(
        select(LessonQuestion).where(
            LessonQuestion.lesson_id.in_(lesson_ids), LessonQuestion.question_kind == "quiz",
        )
    )).scalars().all()
    mine = [q for q in bank if _lang_of(q.question_text) == lang]
    for q in (mine or bank):
        if q.options:
            add(q.question_text, q.options, q.correct_option, "bank", lesson_id=q.lesson_id)

    # 2) course quizzes of the courses these lessons belong to
    course_ids = list((await db.execute(
        select(Lesson.course_id).where(Lesson.id.in_(lesson_ids)).distinct()
    )).scalars().all())
    if course_ids:
        rows = (await db.execute(
            select(Question).join(Quiz, Quiz.id == Question.quiz_id)
            .where(Quiz.course_id.in_(course_ids), Quiz.is_active.is_(True))
        )).scalars().all()
        for r in rows:
            opts = [r.option_a, r.option_b, r.option_c, r.option_d]
            letters = ["A", "B", "C", "D"]
            kept = [(letters[i], o) for i, o in enumerate(opts) if o and str(o).strip()]
            labels = [k for k, _ in kept]
            if r.correct_answer in labels:
                add(r.text, [o for _, o in kept], labels.index(r.correct_answer), "quiz", r.explanation)

    # 3) vocabulary: definition -> term (distractors are other finished terms)
    vocab = (await db.execute(
        select(LessonVocabulary).where(LessonVocabulary.lesson_id.in_(lesson_ids))
    )).scalars().all()
    words = list({v.word for v in vocab})
    if len(words) >= 4:
        vocab_qs = []
        for v in vocab:
            others = [w for w in words if _norm(w) != _norm(v.word)]
            if len(others) < 3:
                continue
            opts = [v.word] + random.sample(others, 3)
            vocab_qs.append((v.definition, opts, 0, v.lesson_id))
        random.shuffle(vocab_qs)
        cap = max(0, int((len(pool) + len(vocab_qs)) * VOCAB_MAX_SHARE))
        for text, opts, correct, lid in vocab_qs[:cap if pool else len(vocab_qs)]:
            add(text, opts, correct, "vocab", lesson_id=lid)
    return pool


def _pick_balanced(pool: List[dict], count: int) -> List[dict]:
    """Take `count` questions spread evenly over the finished lessons (round
    robin), so every lesson of the quarter is represented instead of a few
    lessons with big question banks crowding the rest out."""
    groups = {}
    for q in pool:
        groups.setdefault(q.get("lesson_id"), []).append(q)
    buckets = list(groups.values())
    for b in buckets:
        random.shuffle(b)
    random.shuffle(buckets)
    picked: List[dict] = []
    while len(picked) < count and any(buckets):
        for b in buckets:
            if b and len(picked) < count:
                picked.append(b.pop())
    return picked


def _place_answers(questions: List[dict]) -> List[dict]:
    """Shuffle every question's options and spread the correct answer evenly
    across A/B/C/D, so it never clusters on one letter (e.g. always "B").
    Each question gets a target slot from a shuffled round-robin; the rest of
    the options fill the other slots in random order. True/false style
    2-option questions use slots 0-1 only."""
    slots_by_len = {}
    out = []
    for q in questions:
        n = len(q["options"])
        bucket = slots_by_len.setdefault(n, [])
        if not bucket:
            bucket.extend(random.sample(range(n), n))
        target = bucket.pop()
        correct_opt = q["options"][q["correct"]]
        rest = [o for i, o in enumerate(q["options"]) if i != q["correct"]]
        random.shuffle(rest)
        options = rest[:target] + [correct_opt] + rest[target:]
        out.append({**q, "options": options, "correct": target})
    random.shuffle(out)
    return out


# ── helpers ─────────────────────────────────────────────────────────────────

def _public_questions(att: SummativeAttempt) -> List[dict]:
    return [{"text": q["text"], "options": q["options"]} for q in att.questions]


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    """SQLite hands back naive datetimes; everything here is UTC."""
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _deadline(att: SummativeAttempt):
    return _aware(att.started_at) + timedelta(seconds=att.time_limit_seconds)


def _grade(att: SummativeAttempt, answers: Optional[List[Optional[int]]], reason: str) -> None:
    answers = list(answers or [])
    answers += [None] * (len(att.questions) - len(answers))
    answers = answers[: len(att.questions)]
    att.answers = [a if isinstance(a, int) and not isinstance(a, bool) else None for a in answers]
    att.correct = sum(1 for q, a in zip(att.questions, att.answers) if a == q["correct"])
    att.total = len(att.questions)
    att.score = round(100 * att.correct / att.total) if att.total else 0
    att.status = "finished"
    att.finish_reason = reason
    att.finished_at = utcnow()


def _summary(att: SummativeAttempt) -> dict:
    return {
        "id": att.id, "status": att.status, "finish_reason": att.finish_reason, "total": att.total,
        "correct": att.correct, "score": att.score, "violations": att.violations,
        "started_at": att.started_at, "finished_at": att.finished_at, "scope": att.scope,
        "time_limit_seconds": att.time_limit_seconds, "quarter_key": att.quarter_key, "kind": att.kind,
    }


def _review(att: SummativeAttempt) -> List[dict]:
    return [
        {"text": q["text"], "options": q["options"], "correct": q["correct"], "chosen": a,
         "explanation": q.get("explanation")}
        for q, a in zip(att.questions, att.answers or [None] * len(att.questions))
    ]


async def _mine(db: AsyncSession, attempt_id: int, student: Student) -> SummativeAttempt:
    att = (await db.execute(
        select(SummativeAttempt).where(SummativeAttempt.id == attempt_id, SummativeAttempt.student_id == student.id)
    )).scalar_one_or_none()
    if att is None:
        raise HTTPException(status_code=404, detail="Test topilmadi")
    return att


async def _expire_if_late(db: AsyncSession, att: SummativeAttempt) -> None:
    """An abandoned attempt past its deadline is graded as-is (unanswered = wrong)."""
    if att.status == "in_progress" and utcnow() > _deadline(att) + timedelta(seconds=GRACE_SECONDS):
        _grade(att, None, "time")
        await db.commit()


# DISABLED — teacher-made sets helpers
# # ── teacher-made sets (student side) ────────────────────────────────────────
#
# async def _active_set(db: AsyncSession, student: Student) -> Optional[SummativeSet]:
#     """The newest active set assigned to any group the student is in."""
#     group_ids = list((await db.execute(
#         select(student_groups.c.group_id).where(student_groups.c.student_id == student.id)
#     )).scalars().all())
#     if not group_ids:
#         return None
#     return (await db.execute(
#         select(SummativeSet).where(SummativeSet.group_id.in_(group_ids), SummativeSet.is_active.is_(True))
#         .order_by(SummativeSet.id.desc()).limit(1)
#     )).scalar_one_or_none()
#
#
# async def _set_attempt(db: AsyncSession, set_id: int, student_id: int) -> Optional[SummativeAttempt]:
#     return (await db.execute(
#         select(SummativeAttempt).where(SummativeAttempt.set_id == set_id, SummativeAttempt.student_id == student_id)
#         .order_by(SummativeAttempt.id.desc()).limit(1)
#     )).scalar_one_or_none()
#
#
# def _set_count(tset: SummativeSet) -> int:
#     return tset.question_count or len(tset.question_ids or []) or 25
#
#
# ── Turon calendar: who may take which test when ────────────────────────────

def _is_turon(student: Student) -> bool:
    return student.turon_id is not None and not student.is_demo


async def get_turon_student(student: Student = Depends(get_current_student)) -> Student:
    """Summatives are for Turon school students only (not Gennis, not demo)."""
    if not _is_turon(student):
        raise HTTPException(status_code=403, detail="Summativ testlar faqat Turon maktabi o'quvchilari uchun")
    return student


def _quarter_or_404(quarter_key: Optional[str], now: datetime) -> dict:
    q = cal.quarter_by_key(quarter_key) if quarter_key else cal.current_quarter(now)
    if q is None:
        raise HTTPException(status_code=404, detail="Chorak topilmadi")
    return q


def _quarter_info(q: dict) -> dict:
    return {"key": q["key"], "number": q["number"], "start": q["start"].isoformat(), "end": q["end"].isoformat()}


async def _slots(db: AsyncSession, student_ids: List[int], quarter_keys: Optional[List[str]] = None):
    """({(student_id, quarter_key, kind): [attempts oldest first]},
         {(student_id, quarter_key, kind): newest unused reopen})"""
    attempts, reopens = {}, {}
    if not student_ids:
        return attempts, reopens
    a_stmt = select(SummativeAttempt).where(
        SummativeAttempt.student_id.in_(student_ids), SummativeAttempt.quarter_key.is_not(None))
    r_stmt = select(SummativeReopen).where(
        SummativeReopen.student_id.in_(student_ids), SummativeReopen.used_at.is_(None))
    if quarter_keys:
        a_stmt = a_stmt.where(SummativeAttempt.quarter_key.in_(quarter_keys))
        r_stmt = r_stmt.where(SummativeReopen.quarter_key.in_(quarter_keys))
    for a in (await db.execute(a_stmt.order_by(SummativeAttempt.id))).scalars().all():
        await _expire_if_late(db, a)
        attempts.setdefault((a.student_id, a.quarter_key, a.kind), []).append(a)
    for r in (await db.execute(r_stmt.order_by(SummativeReopen.id))).scalars().all():
        reopens[(r.student_id, r.quarter_key, r.kind)] = r
    return attempts, reopens


def _slot_state(q: dict, kind: str, now: datetime, attempts: List[SummativeAttempt],
                reopen: Optional[SummativeReopen]) -> dict:
    """State of one test for one student:
    in_progress > reopened > done > open > upcoming > missed (score 0) > none
    ("none" = the window closed before the feature launched)."""
    first, last = q["windows"][kind]
    count, minutes = cal.size(kind)
    latest = attempts[-1] if attempts else None
    active = reopen if reopen is not None and _aware(reopen.expires_at) > now else None
    out = {
        "kind": kind, "start": first.isoformat(), "end": last.isoformat(), "questions": count, "minutes": minutes,
        "state": "none", "score": None, "attempt_id": latest.id if latest else None,
        "reopen_until": None, "can_start": False,
    }
    if latest is not None and latest.status == "finished":
        out["score"] = latest.score
    if latest is not None and latest.status == "in_progress":
        out.update(state="in_progress", can_start=True)
    elif active is not None:
        out.update(state="reopened", can_start=True, reopen_until=_aware(active.expires_at).isoformat())
    elif latest is not None:
        out["state"] = "done"
    elif cal.is_open(q, kind, now):
        out.update(state="open", can_start=True)
    elif not cal.is_closed(q, kind, now):
        out["state"] = "upcoming"
    elif cal.counts_as_missed(q, kind, now):
        out.update(state="missed", score=0)
    return out


async def _completed_lessons(db: AsyncSession, student_id: int, since: datetime, until: datetime) -> List[int]:
    """Lessons the student finished in [since, until)."""
    stmt = select(LessonCompletion.lesson_id).where(
        LessonCompletion.student_id == student_id,
        LessonCompletion.completed_at >= since,
        LessonCompletion.completed_at < until,
    )
    return list((await db.execute(stmt)).scalars().all())


# ── endpoints ───────────────────────────────────────────────────────────────

@router.get("/available")
async def available(
        lang: str = "uz",
        db: AsyncSession = Depends(get_db),
        student: Student = Depends(get_current_student),
):
    """The current quarter's three tests and their state for this student."""
    if not _is_turon(student):
        return {"eligible": False, "tests": []}
    now = utcnow()
    q = cal.current_quarter(now)
    attempts, reopens = await _slots(db, [student.id], [q["key"]])
    tests = [
        _slot_state(q, kind, now, attempts.get((student.id, q["key"], kind), []),
                    reopens.get((student.id, q["key"], kind)))
        for kind in cal.KINDS
    ]
    # how many questions the student could get right now, for the startable tests
    for t in tests:
        if t["can_start"] and t["state"] != "in_progress":
            since, until = cal.pool_range(q, t["kind"], now)
            pool = await _build_pool(db, await _completed_lessons(db, student.id, since, until),
                                     "ru" if lang == "ru" else "uz")
            t["available_questions"] = len(pool)
            t["planned"] = min(t["questions"], len(pool))
    open_att = (await db.execute(
        select(SummativeAttempt).where(
            SummativeAttempt.student_id == student.id, SummativeAttempt.status == "in_progress")
        .order_by(SummativeAttempt.id.desc()).limit(1)
    )).scalar_one_or_none()
    if open_att is not None:
        await _expire_if_late(db, open_att)
    return {
        "eligible": True, "quarter": _quarter_info(q), "tests": tests,
        "in_progress": open_att.id if open_att is not None and open_att.status == "in_progress" else None,
        "min_questions": MIN_QUESTIONS, "max_hints": MAX_HINTS,
    }


class StartBody(BaseModel):
    kind: Literal["summative_1", "summative_2", "final"]
    lang: str = "uz"
    quarter_key: Optional[str] = None   # default: the current quarter


@router.post("/start")
async def start(
        body: StartBody,
        db: AsyncSession = Depends(get_db),
        student: Student = Depends(get_turon_student),
        _rl: None = Depends(rate_limit(max_calls=6, window_seconds=60)),
):
    lang = "ru" if body.lang == "ru" else "uz"
    now = utcnow()
    q = _quarter_or_404(body.quarter_key, now)
    kind = body.kind

    # Resume an unfinished attempt instead of letting a student re-roll
    # questions until they get an easy set.
    open_att = (await db.execute(
        select(SummativeAttempt).where(
            SummativeAttempt.student_id == student.id, SummativeAttempt.status == "in_progress")
        .order_by(SummativeAttempt.id.desc()).limit(1)
    )).scalar_one_or_none()
    if open_att:
        await _expire_if_late(db, open_att)
        if open_att.status == "in_progress":
            if (open_att.quarter_key, open_att.kind) == (q["key"], kind):
                return _start_payload(open_att)
            raise HTTPException(status_code=409, detail="Avval boshlangan testni tugating")

    attempts, reopens = await _slots(db, [student.id], [q["key"]])
    done = attempts.get((student.id, q["key"], kind), [])
    reopen = reopens.get((student.id, q["key"], kind))
    if reopen is not None and _aware(reopen.expires_at) <= now:
        reopen = None
    use_reopen = None
    if not done and cal.is_open(q, kind, now):
        pass
    elif reopen is not None:
        use_reopen = reopen
    elif done:
        raise HTTPException(status_code=409, detail="Siz bu testni allaqachon topshirgansiz")
    else:
        first, last = q["windows"][kind]
        raise HTTPException(
            status_code=409,
            detail=f"Bu test faqat {first:%d.%m.%Y} – {last:%d.%m.%Y} kunlari ochiq",
        )

    since, until = cal.pool_range(q, kind, now)
    lessons = await _completed_lessons(db, student.id, since, until)
    pool = await _build_pool(db, lessons, lang)
    if len(pool) < MIN_QUESTIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Test uchun savol yetarli emas ({len(pool)} ta). Avval ko'proq dars tugating.",
        )
    count, minutes = cal.size(kind)
    chosen = _place_answers(_pick_balanced(pool, min(count, len(pool))))
    attempt_no = len(done) + 1
    att = SummativeAttempt(
        student_id=student.id, scope="quarter", lang=lang, total=len(chosen), questions=chosen,
        time_limit_seconds=minutes * 60, started_at=now,
        quarter_key=q["key"], kind=kind, attempt_no=attempt_no,
    )
    db.add(att)
    if use_reopen is not None:
        use_reopen.used_at = now
    try:
        await db.commit()
    except IntegrityError:
        # double-click: the other request created this slot first
        await db.rollback()
        att = (await db.execute(select(SummativeAttempt).where(
            SummativeAttempt.student_id == student.id, SummativeAttempt.quarter_key == q["key"],
            SummativeAttempt.kind == kind, SummativeAttempt.attempt_no == attempt_no,
        ))).scalar_one_or_none()
        if att is None or att.status != "in_progress":
            raise HTTPException(status_code=409, detail="Siz bu testni allaqachon topshirgansiz")
        return _start_payload(att)
    await db.refresh(att)
    return _start_payload(att)


def _start_payload(att: SummativeAttempt) -> dict:
    remaining = max(0, int((_deadline(att) - utcnow()).total_seconds()))
    hinted = [i for i, q in enumerate(att.questions) if q.get("hint")]
    return {
        "id": att.id, "total": att.total, "remaining_seconds": remaining,
        "violations": att.violations, "max_violations": MAX_VIOLATIONS,
        "questions": _public_questions(att),
        "answers": att.answers, "hinted": hinted, "hints_left": MAX_HINTS - len(hinted),
        "kind": att.kind, "quarter_key": att.quarter_key,
    }


@router.get("/history")
async def history(
        db: AsyncSession = Depends(get_db),
        student: Student = Depends(get_turon_student),
):
    """Finished attempts plus every closed window with no attempt ("missed", 0 ball)."""
    now = utcnow()
    rows = (await db.execute(
        select(SummativeAttempt).where(SummativeAttempt.student_id == student.id)
        .order_by(SummativeAttempt.id.desc()).limit(20)
    )).scalars().all()
    for r in rows:
        await _expire_if_late(db, r)
    out = [_summary(r) for r in rows]
    attempts, reopens = await _slots(db, [student.id])
    for q in cal.SUMMATIVE_CALENDAR:
        for kind in cal.KINDS:
            st = _slot_state(q, kind, now, attempts.get((student.id, q["key"], kind), []),
                             reopens.get((student.id, q["key"], kind)))
            if st["state"] == "missed":
                closed = cal.window_bounds(q, kind)[1]
                out.append({
                    "id": None, "status": "missed", "finish_reason": "missed", "total": 0, "correct": 0,
                    "score": 0, "violations": 0, "started_at": None, "finished_at": closed,
                    "scope": "quarter", "time_limit_seconds": st["minutes"] * 60,
                    "quarter_key": q["key"], "kind": kind,
                })
    out.sort(key=lambda x: _aware(x["finished_at"] or x["started_at"]) or now, reverse=True)
    return out


# ── teacher: Turon students' status per quarter + reopen ───────────────────
# Registered before "/{attempt_id}"; these paths have two segments anyway.

@router.get("/teacher/overview")
async def teacher_overview(
        quarter_key: Optional[str] = None,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_instructor),
):
    now = utcnow()
    q = _quarter_or_404(quarter_key, now)
    groups = (await db.execute(
        select(Group).where(Group.teacher_id == teacher.id).order_by(Group.name)
    )).scalars().all()
    members = {}
    for g in groups:
        members[g.id] = (await db.execute(
            select(Student.id, Student.full_name, Student.username)
            .join(student_groups, student_groups.c.student_id == Student.id)
            .where(student_groups.c.group_id == g.id, Student.turon_id.is_not(None), Student.is_demo.is_(False))
            .order_by(Student.full_name, Student.username)
        )).all()
    all_ids = list({sid for rows in members.values() for sid, _, _ in rows})
    attempts, reopens = await _slots(db, all_ids, [q["key"]])
    out = []
    for g in groups:
        students = []
        for sid, full, uname in members[g.id]:
            tests = {}
            for kind in cal.KINDS:
                st = _slot_state(q, kind, now, attempts.get((sid, q["key"], kind), []),
                                 reopens.get((sid, q["key"], kind)))
                st["can_reopen"] = st["state"] in ("missed", "done")
                tests[kind] = st
            students.append({"id": sid, "name": full or uname, "tests": tests})
        if students:
            out.append({"id": g.id, "name": g.name, "students": students})
    return {"quarter": _quarter_info(q), "kinds": list(cal.KINDS), "groups": out,
            "reopen_days": REOPEN_DAYS}


class ReopenBody(BaseModel):
    student_id: int
    kind: Literal["summative_1", "summative_2", "final"]
    quarter_key: Optional[str] = None


@router.post("/teacher/reopen")
async def teacher_reopen(
        body: ReopenBody,
        db: AsyncSession = Depends(get_db),
        teacher: Student = Depends(get_current_instructor),
):
    """Give one student of the teacher's own group ONE more attempt at a test
    they missed or already finished, usable for REOPEN_DAYS days."""
    now = utcnow()
    q = _quarter_or_404(body.quarter_key, now)
    owns = (await db.execute(
        select(student_groups.c.student_id)
        .join(Group, Group.id == student_groups.c.group_id)
        .where(Group.teacher_id == teacher.id, student_groups.c.student_id == body.student_id)
        .limit(1)
    )).first()
    if owns is None:
        raise HTTPException(status_code=403, detail="Bu o'quvchi sizning guruhingizda emas")
    student = (await db.execute(select(Student).where(Student.id == body.student_id))).scalar_one_or_none()
    if student is None or not _is_turon(student):
        raise HTTPException(status_code=404, detail="Turon o'quvchisi topilmadi")
    attempts, reopens = await _slots(db, [student.id], [q["key"]])
    st = _slot_state(q, body.kind, now, attempts.get((student.id, q["key"], body.kind), []),
                     reopens.get((student.id, q["key"], body.kind)))
    if st["state"] not in ("missed", "done"):
        raise HTTPException(
            status_code=409,
            detail="Faqat o'tkazib yuborilgan yoki topshirilgan testni qayta ochish mumkin",
        )
    reopen = SummativeReopen(
        student_id=student.id, teacher_id=teacher.id, quarter_key=q["key"], kind=body.kind,
        expires_at=now + timedelta(days=REOPEN_DAYS),
    )
    db.add(reopen)
    await db.commit()
    return {"ok": True, "expires_at": reopen.expires_at}


@router.get("/{attempt_id}")
async def get_attempt(
        attempt_id: int,
        db: AsyncSession = Depends(get_db),
        student: Student = Depends(get_turon_student),
):
    att = await _mine(db, attempt_id, student)
    await _expire_if_late(db, att)
    if att.status == "in_progress":
        return _start_payload(att)
    return {**_summary(att), "review": _review(att)}


class ViolationBody(BaseModel):
    reason: str = ""


@router.post("/{attempt_id}/violation")
async def violation(
        attempt_id: int,
        body: ViolationBody,
        db: AsyncSession = Depends(get_db),
        student: Student = Depends(get_turon_student),
):
    att = await _mine(db, attempt_id, student)
    if att.status != "in_progress":
        return {"status": att.status, "violations": att.violations}
    att.violations += 1
    ended = att.violations >= MAX_VIOLATIONS
    if ended:
        # Too many exits: grade with what's been saved so far (see /answers).
        _grade(att, att.answers, "violations")
    await db.commit()
    return {"status": att.status, "violations": att.violations, "max_violations": MAX_VIOLATIONS}


class SaveBody(BaseModel):
    answers: List[Optional[int]]


class HintBody(BaseModel):
    q: int


@router.post("/{attempt_id}/hint")
async def use_hint(
        attempt_id: int,
        body: HintBody,
        db: AsyncSession = Depends(get_db),
        student: Student = Depends(get_turon_student),
):
    """💡 The server picks the answer for this question (the client then selects
    it). Three per test; asking again about the same question is free."""
    att = await _mine(db, attempt_id, student)
    if att.status != "in_progress":
        raise HTTPException(status_code=409, detail="Test tugagan")
    if not 0 <= body.q < len(att.questions):
        raise HTTPException(status_code=422, detail="Savol topilmadi")
    questions = [dict(q) for q in att.questions]
    used = sum(1 for q in questions if q.get("hint"))
    if not questions[body.q].get("hint"):
        if used >= MAX_HINTS:
            raise HTTPException(status_code=409, detail="Yordam tugagan")
        questions[body.q]["hint"] = True
        att.questions = questions  # reassign so the JSON column is flagged dirty
        used += 1
        await db.commit()
    return {"correct": att.questions[body.q]["correct"], "hints_left": MAX_HINTS - used}


@router.post("/{attempt_id}/save")
async def save_progress(
        attempt_id: int,
        body: SaveBody,
        db: AsyncSession = Depends(get_db),
        student: Student = Depends(get_turon_student),
):
    """Autosave of the answers so far — used if the test is ended by the
    server (too many exits / time) before the student presses finish."""
    att = await _mine(db, attempt_id, student)
    if att.status == "in_progress":
        att.answers = body.answers[: len(att.questions)]
        await db.commit()
    return {"ok": True}


@router.post("/{attempt_id}/submit")
async def submit(
        attempt_id: int,
        body: SaveBody,
        db: AsyncSession = Depends(get_db),
        student: Student = Depends(get_turon_student),
):
    att = await _mine(db, attempt_id, student)
    if att.status == "in_progress":
        late = utcnow() > _deadline(att) + timedelta(seconds=GRACE_SECONDS)
        # Past the deadline only what was autosaved counts.
        _grade(att, att.answers if late else body.answers, "time" if late else "submitted")
        await db.commit()
    return {**_summary(att), "review": _review(att)}


# DISABLED — teacher-built tests (re-enable by removing the leading "# ")
# # ── teacher: build and manage sets ──────────────────────────────────────────
# # Registered after the student routes; none of these paths collide with
# # "/{attempt_id}" (they all have a second segment).
#
# class SetBody(BaseModel):
#     group_ids: List[int]
#     title: str = ""
#     question_count: int = 25
#     quarter: int = 0
#     minutes: int = 30
#
#
# async def _own_group(db: AsyncSession, group_id: int, teacher: Student) -> Group:
#     g = (await db.execute(select(Group).where(Group.id == group_id))).scalar_one_or_none()
#     if g is None or g.teacher_id != teacher.id:
#         raise HTTPException(status_code=403, detail="Bu guruh sizga tegishli emas")
#     return g
#
#
# @router.get("/teacher/groups")
# async def teacher_groups(
#         db: AsyncSession = Depends(get_db),
#         teacher: Student = Depends(get_current_instructor),
# ):
#     rows = (await db.execute(
#         select(Group.id, Group.name, func.count(student_groups.c.student_id))
#         .outerjoin(student_groups, student_groups.c.group_id == Group.id)
#         .where(Group.teacher_id == teacher.id).group_by(Group.id, Group.name).order_by(Group.name)
#     )).all()
#     return [{"id": i, "name": n, "students": c} for i, n, c in rows]
#
#
# @router.post("/teacher/sets")
# async def create_set(
#         body: SetBody,
#         db: AsyncSession = Depends(get_db),
#         teacher: Student = Depends(get_current_instructor),
# ):
#     group_ids = list(dict.fromkeys(body.group_ids))
#     if not group_ids:
#         raise HTTPException(status_code=422, detail="Kamida bitta sinfni tanlang")
#     for gid in group_ids:
#         await _own_group(db, gid, teacher)
#     if not 1 <= body.question_count <= 100:
#         raise HTTPException(status_code=422, detail="Savollar soni 1 dan 100 gacha bo'lishi kerak")
#     if not 5 <= body.minutes <= 180:
#         raise HTTPException(status_code=422, detail="Vaqt 5 dan 180 daqiqagacha bo'lishi kerak")
#     if body.quarter not in (0, 1, 2, 3, 4):
#         raise HTTPException(status_code=422, detail="Chorak 1-4 bo'lishi kerak")
#     # One live test per group: a new one replaces the previous.
#     for old in (await db.execute(
#         select(SummativeSet).where(SummativeSet.group_id.in_(group_ids), SummativeSet.is_active.is_(True))
#     )).scalars().all():
#         old.is_active = False
#     title = body.title.strip()[:200] or "Summativ test"
#     for gid in group_ids:
#         db.add(SummativeSet(
#             teacher_id=teacher.id, group_id=gid, title=title, question_count=body.question_count,
#             quarter=body.quarter, minutes=body.minutes,
#         ))
#     await db.commit()
#     return {"created": len(group_ids), "count": body.question_count}
#
#
# @router.get("/teacher/sets")
# async def list_sets(
#         db: AsyncSession = Depends(get_db),
#         teacher: Student = Depends(get_current_instructor),
# ):
#     rows = (await db.execute(
#         select(SummativeSet, Group.name).join(Group, Group.id == SummativeSet.group_id)
#         .where(SummativeSet.teacher_id == teacher.id).order_by(SummativeSet.id.desc()).limit(50)
#     )).all()
#     out = []
#     for st, gname in rows:
#         stats = (await db.execute(
#             select(func.count(SummativeAttempt.id), func.avg(SummativeAttempt.score)).where(
#                 SummativeAttempt.set_id == st.id, SummativeAttempt.status == "finished")
#         )).one()
#         members = (await db.execute(
#             select(func.count(student_groups.c.student_id)).where(student_groups.c.group_id == st.group_id)
#         )).scalar() or 0
#         out.append({
#             "id": st.id, "title": st.title, "group_id": st.group_id, "group": gname, "count": _set_count(st),
#             "minutes": st.minutes, "quarter": st.quarter, "is_active": st.is_active, "created_at": st.created_at,
#             "finished": stats[0] or 0, "average": round(float(stats[1])) if stats[1] is not None else None,
#             "students": members,
#         })
#     return out
#
#
# class ActiveBody(BaseModel):
#     is_active: bool
#
#
# async def _own_set(db: AsyncSession, set_id: int, teacher: Student) -> SummativeSet:
#     st = (await db.execute(select(SummativeSet).where(SummativeSet.id == set_id))).scalar_one_or_none()
#     if st is None or st.teacher_id != teacher.id:
#         raise HTTPException(status_code=404, detail="Test topilmadi")
#     return st
#
#
# @router.patch("/teacher/sets/{set_id}")
# async def toggle_set(
#         set_id: int,
#         body: ActiveBody,
#         db: AsyncSession = Depends(get_db),
#         teacher: Student = Depends(get_current_instructor),
# ):
#     st = await _own_set(db, set_id, teacher)
#     if body.is_active:  # one live test per group
#         for other in (await db.execute(
#             select(SummativeSet).where(SummativeSet.group_id == st.group_id, SummativeSet.is_active.is_(True),
#                                        SummativeSet.id != st.id)
#         )).scalars().all():
#             other.is_active = False
#     st.is_active = body.is_active
#     await db.commit()
#     return {"ok": True}
#
#
# @router.delete("/teacher/sets/{set_id}")
# async def delete_set(
#         set_id: int,
#         db: AsyncSession = Depends(get_db),
#         teacher: Student = Depends(get_current_instructor),
# ):
#     st = await _own_set(db, set_id, teacher)
#     await db.delete(st)
#     await db.commit()
#     return {"ok": True}
#
#
# @router.get("/teacher/sets/{set_id}/results")
# async def set_results(
#         set_id: int,
#         db: AsyncSession = Depends(get_db),
#         teacher: Student = Depends(get_current_instructor),
# ):
#     st = await _own_set(db, set_id, teacher)
#     students = (await db.execute(
#         select(Student.id, Student.full_name, Student.username)
#         .join(student_groups, student_groups.c.student_id == Student.id)
#         .where(student_groups.c.group_id == st.group_id).order_by(Student.full_name)
#     )).all()
#     atts = {a.student_id: a for a in (await db.execute(
#         select(SummativeAttempt).where(SummativeAttempt.set_id == st.id).order_by(SummativeAttempt.id)
#     )).scalars().all()}
#     for a in atts.values():
#         await _expire_if_late(db, a)
#     return {
#         "title": st.title, "count": _set_count(st),
#         "students": [
#             {
#                 "id": sid, "name": full or uname,
#                 "status": atts[sid].status if sid in atts else "not_started",
#                 "score": atts[sid].score if sid in atts and atts[sid].status == "finished" else None,
#                 "correct": atts[sid].correct if sid in atts else None,
#                 "total": atts[sid].total if sid in atts else _set_count(st),
#                 "violations": atts[sid].violations if sid in atts else 0,
#                 "finish_reason": atts[sid].finish_reason if sid in atts else None,
#             }
#             for sid, full, uname in students
#         ],
#     }
#