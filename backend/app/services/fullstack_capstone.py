"""Solo capstone (Full Stack certificate): topic, submission rules, background check, requirement result.

Flow: the student proposes a topic (any time) -> their own teacher approves or rejects it -> once every
automatic team-project requirement is done the student submits a GitHub repo + live URL -> a background
check (fullstack_capstone_checks + skill_signals + one AI review) marks it passed or failed.
"""
import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import AsyncSessionLocal
from app.models.fullstack import (
    CAP_CHECKING, CAP_FAILED, CAP_NONE, CAP_PASSED, TOPIC_APPROVED, FullStackCapstone,
)
from app.services import fullstack_capstone_checks as cc

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
RESUBMIT_AFTER = timedelta(hours=24)
STUCK_AFTER = timedelta(minutes=30)   # a "checking" row older than this (server restart) may be resubmitted
HISTORY_KEEP = 5
TITLE_MAX, DESCRIPTION_MAX = 200, 1000
REVIEW_TIMEOUT_S = 120

# Topic ideas the student may start from (and edit); the teacher still approves the topic.
IDEAS = (
    ("Kutubxona: kitob band qilish", "Библиотека: бронирование книг"),
    ("Onlayn navbat (klinika)", "Онлайн-очередь (клиника)"),
    ("Ombor hisobi", "Складской учёт"),
    ("Kurs platformasi", "Платформа курсов"),
    ("Restoran: stol band qilish", "Ресторан: бронирование столов"),
    ("Ish e'lonlari sayti", "Сайт вакансий"),
    ("Shaxsiy moliya hisobi", "Личные финансы"),
    ("Sport zali a'zoligi", "Абонементы спортзала"),
    ("Ijara e'lonlari", "Объявления об аренде"),
    ("Vazifalar menejeri (jamoa)", "Менеджер задач (команда)"),
)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _loads(raw, default):
    try:
        data = json.loads(raw) if raw else default
    except (TypeError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


async def get_capstone(db: AsyncSession, student_id: int) -> Optional[FullStackCapstone]:
    return (await db.execute(
        select(FullStackCapstone).where(FullStackCapstone.student_id == student_id))).scalar_one_or_none()


def prerequisites_done(reqs: list[dict]) -> bool:
    """Every automatic requirement except the capstone itself is done (teacher checks wait for the defense)."""
    return all(r["done"] for r in reqs
               if r["key"] != "capstone" and not r.get("teacher_check") and not r.get("locked"))


def submit_block(cap: Optional[FullStackCapstone], now: datetime) -> Optional[dict]:
    """{"code", "message", "retry_after"?} when the capstone may not be submitted now (prerequisites aside)."""
    if cap is None or cap.topic_status != TOPIC_APPROVED:
        return {"code": "topic", "message": "Avval mavzu o'qituvchi tomonidan tasdiqlansin"}
    if cap.status == CAP_PASSED:
        return {"code": "passed", "message": "Capstone allaqachon qabul qilingan"}
    last = _aware(cap.last_submitted_at)
    if cap.status == CAP_CHECKING and last and last + STUCK_AFTER > now:
        return {"code": "checking", "message": "Tekshiruv davom etmoqda"}
    if (cap.attempts or 0) >= MAX_ATTEMPTS:
        return {"code": "attempts", "message": "Urinishlar tugadi — o'qituvchi qayta ochishi kerak"}
    if cap.status == CAP_FAILED and last and last + RESUBMIT_AFTER > now:
        return {"code": "wait", "message": "Qayta topshirish 24 soatdan keyin",
                "retry_after": (last + RESUBMIT_AFTER).isoformat()}
    return None


def capstone_items(cap: Optional[FullStackCapstone]) -> list[dict]:
    """Roadmap chips: the topic, then every check of the last finished attempt (not done before one)."""
    result = _loads(cap.result_json, {}) if cap else {}
    done = {i.get("key"): bool(i.get("done")) for i in result.get("items") or [] if isinstance(i, dict)}
    topic_ok = bool(cap and cap.topic_status == TOPIC_APPROVED)
    out = []
    for key, uz, ru in cc.CAPSTONE_ITEMS:
        label, label_ru = uz, ru
        if key == "backend" and result.get("backend"):
            label = label_ru = f"Backend: {cc.BACKEND_LABELS.get(result['backend'], result['backend'])}"
        if key == "ai" and cap and cap.ai_score is not None:
            label = label_ru = f"AI {cap.ai_score}/{cc.MIN_SCORE}"
        out.append({"key": key, "label": label, "label_ru": label_ru,
                    "done": topic_ok if key == "topic" else done.get(key, False)})
    return out


def capstone_evidence(cap: FullStackCapstone) -> dict:
    result = _loads(cap.result_json, {})
    return {
        "project_title": cap.title, "task_title": "Capstone", "stack": result.get("backend"),
        "ai_score": cap.ai_score, "grade": None, "github_url": cap.repo_url, "live_url": cap.live_url,
        "date": cap.checked_at.isoformat() if cap.checked_at else None,
    }


async def check_capstone(db: AsyncSession, student_id: int):
    """The "capstone" requirement: passed check of a teacher-approved topic."""
    from app.services.fullstack_certificate import RequirementResult
    cap = await get_capstone(db, student_id)
    items = capstone_items(cap)
    n = sum(1 for i in items if i["done"])
    passed = bool(cap and cap.status == CAP_PASSED and cap.topic_status == TOPIC_APPROVED)
    return RequirementResult(passed, f"{n}/{len(items)}", [capstone_evidence(cap)] if passed else [], items)


def capstone_out(cap: Optional[FullStackCapstone], *, unlocked: bool, now: datetime) -> dict:
    block = submit_block(cap, now)
    result = _loads(cap.result_json, {}) if cap else {}
    return dict(
        id=cap.id if cap else None,
        title=cap.title if cap else None, description=cap.description if cap else None,
        topic_status=cap.topic_status if cap else None, topic_note=cap.topic_note if cap else None,
        repo_url=cap.repo_url if cap else None, live_url=cap.live_url if cap else None,
        status=cap.status if cap else CAP_NONE, ai_score=cap.ai_score if cap else None,
        attempts=cap.attempts if cap else 0, max_attempts=MAX_ATTEMPTS,
        last_submitted_at=cap.last_submitted_at if cap else None, checked_at=cap.checked_at if cap else None,
        unlocked=unlocked, can_submit=unlocked and block is None,
        block=block if unlocked else {"code": "locked", "message": "Avval jamoa loyihalari talablarini bajaring"},
        items=capstone_items(cap), result=result, history=_loads(cap.history_json, []) if cap else [],
        ideas=[{"uz": uz, "ru": ru} for uz, ru in IDEAS],
    )


# ---- the background check -------------------------------------------------------------------

async def evaluate_repo(repo_url: str, live_url: str, login: str, title: str, description: str) -> dict:
    """Run every capstone check against the repo and the live app; never raises."""
    from app.services.github_repo_service import fetch_github_snapshot
    from app.services.grok_ai_client import call_chain, parse_ai_json
    from app.services import skill_signals as ss

    snapshot = await fetch_github_snapshot(repo_url, capstone=True)
    if not snapshot.get("exists"):
        return {"passed": False, "items": [], "error": snapshot.get("error") or "Repo o'qilmadi",
                "review": {"score": 0}}
    paths, content = ss._snapshot_paths(snapshot), snapshot.get("content_text") or ""
    skills = await ss.evaluate_skills(snapshot, source="capstone")
    if cc.detect_auth(paths, content):
        skills["detected"] = sorted(set(skills["detected"]) | {"auth"})
        if "auth" in await ss.confirm_skills(snapshot, ["auth"]):
            skills["confirmed"] = sorted(set(skills["confirmed"]) | {"auth"})
    backend = cc.detect_backend(paths, content)
    live, author = await asyncio.gather(cc.check_live_url(live_url), cc.check_sole_author(repo_url, login))
    try:
        _, parsed, _p, _a = await asyncio.wait_for(
            call_chain(cc.review_prompt(snapshot, title, description, ss.repo_facts(snapshot)),
                       max_tokens=900, validator=parse_ai_json),
            timeout=REVIEW_TIMEOUT_S)
        review = cc.parse_review(parsed)
    except Exception as e:   # the AI failed: score 0, the student may resubmit
        logger.warning("[capstone] AI review failed: %s", type(e).__name__)
        review = {**cc.parse_review({}), "error": "AI tekshira olmadi — keyinroq qayta topshiring"}
    v = cc.verdict(snapshot=snapshot, skills=skills, backend=backend, live=live, author=author, review=review)
    return {**v, "backend": backend, "live": live, "author": author, "review": review,
            "skills": {"detected": skills.get("detected"), "confirmed": skills.get("confirmed"),
                       "ci_conclusion": skills.get("ci_conclusion"),
                       "secret_leaks": skills.get("secret_leaks") or []},
            "error": None}


async def run_check(capstone_id: int) -> None:
    """Background: check one submitted capstone and store the verdict. Runs in its own session, never raises."""
    from app.utils.datetime_utils import utcnow
    try:
        async with AsyncSessionLocal() as db:
            cap = await db.get(FullStackCapstone, capstone_id)
            if cap is None or cap.status != CAP_CHECKING:
                return
            from app.models.user import Student
            login = (await db.execute(
                select(Student.github_username).where(Student.id == cap.student_id))).scalar_one_or_none()
            try:
                result = await evaluate_repo(cap.repo_url, cap.live_url, login or "", cap.title, cap.description)
            except Exception as e:
                logger.warning("[capstone] check %s failed: %s", capstone_id, type(e).__name__)
                result = {"passed": False, "items": [], "error": "Tekshiruvda xatolik — qayta topshiring",
                          "review": {"score": 0}}
            now = utcnow()
            score = int((result.get("review") or {}).get("score") or 0)
            cap.status = CAP_PASSED if result.get("passed") else CAP_FAILED
            cap.ai_score = score
            cap.checked_at = now
            cap.result_json = json.dumps(result, ensure_ascii=False)
            history = _loads(cap.history_json, [])
            history.append({"at": now.isoformat(), "score": score, "passed": bool(result.get("passed")),
                            "repo_url": cap.repo_url, "live_url": cap.live_url})
            cap.history_json = json.dumps(history[-HISTORY_KEEP:], ensure_ascii=False)
            await db.commit()
    except Exception as e:
        logger.warning("[capstone] could not store check %s: %s", capstone_id, type(e).__name__)
