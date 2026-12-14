"""The teacher's listed requirements in a teacher-written team project must each land in some task.

The teacher writes the project description; its bullet / numbered lines are the requirements. The planner is told
to put each one into exactly one member's task (description + an acceptance criterion). After the AI answers, code
checks coverage WITHOUT another AI call: significant-word overlap between each requirement and each task's text,
normalised for Uzbek (apostrophe variants dropped, words cut to a 5-letter prefix so suffixes like -lar/-ni/-da/-li
do not matter). One repair round lists what is missing; whatever is still missing after it is appended to the
lightest-loaded member's task and reported to the teacher — the project never fails over it.

A description without a list has no requirements: nothing is invented and nothing is checked."""
import math
import re
from typing import Optional

_BULLET_RE = re.compile(r"^\s*(?:[-*•–—]|\d{1,2}[.)])\s+(.+?)\s*$")
_APOSTROPHES_RE = re.compile(r"[’‘ʻʼ`´']")
_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
_STEM = 5
_MIN_WORD = 3
_COVER_SHARE = 0.5
_APPENDED_LOAD = 2          # hours a requirement appended by code adds to its member's load (spreads several)

# Generic words that say nothing about WHICH feature is meant (uz / ru / en), compared after normalisation.
_STOPWORDS = {
    "va", "bilan", "uchun", "orqali", "yoki", "har", "bir", "barcha", "hamma", "ham", "esa", "kabi", "ta", "dan",
    "da", "ga", "ni", "bu", "shu", "u", "lar", "qilish", "qiladi", "bolsin", "boladi", "kerak", "mumkin",
    "qoshish", "korsatish", "korsatiladi", "sahifa", "sahifasi", "ilova", "sayt", "foydalanuvchi", "loyiha",
    "talab", "talablar", "nechta", "kabi",
    "и", "в", "на", "с", "для", "или", "по", "из", "все", "каждый", "страница", "приложение", "пользователь",
    "the", "and", "for", "with", "page", "app", "user",
}


def extract_requirements(description: Optional[str]) -> list[str]:
    """The bullet (-, *, •, –, —) and numbered (1. / 1)) lines of the description, markers stripped."""
    out = []
    for line in (description or "").splitlines():
        m = _BULLET_RE.match(line)
        if m:
            text = m.group(1).strip().rstrip(";,.")
            if text and _words(text):
                out.append(text)
    return out


def _words(text: str) -> set[str]:
    text = _APOSTROPHES_RE.sub("", str(text).lower())
    return {w[:_STEM] for w in _WORD_RE.findall(text)
            if len(w) >= _MIN_WORD and not w.isdigit() and w not in _STOPWORDS}


def _task_words(task: dict) -> set[str]:
    parts = [task.get("description"), task.get("description_ru")]
    for key in ("acceptance_criteria", "acceptance_criteria_ru"):
        value = task.get(key)
        if isinstance(value, list):
            parts += value
    return _words(" ".join(str(p) for p in parts if p))


def _covers(req_words: set[str], task_words: set[str]) -> bool:
    need = max(1, math.ceil(len(req_words) * _COVER_SHARE))
    return len(req_words & task_words) >= need


def uncovered(requirements: list[str], tasks: list) -> list[str]:
    """The requirements no single task's description + acceptance criteria covers, in the teacher's order."""
    texts = [_task_words(t) for t in tasks if isinstance(t, dict)]
    return [r for r in requirements if not any(_covers(_words(r), tw) for tw in texts)]


def requirements_rule(requirements: list[str]) -> str:
    """The planner prompt block: every listed requirement goes to exactly one member's task, fairly split."""
    listed = "\n".join(f"{n}. {r}" for n, r in enumerate(requirements, 1))
    return ("O'QITUVCHI RO'YXATIDAGI TALABLAR (har biri majburiy):\n"
            f"{listed}\n"
            "- Har bir talab aynan BITTA a'zoning vazifasiga tegishli bo'lsin: o'sha vazifaning `description` ida "
            "aniq yozilsin VA kamida bitta `acceptance_criteria` bandi shu talabni tekshirsin (talab so'zlaridan "
            "foydalaning).\n"
            "- Hech bir talab tushib qolmasin; talablarni a'zolar o'rtasida adolatli taqsimlang.")


def coverage_errors(missing: list[str]) -> list[str]:
    """The repair-round problems, one line per missing requirement (fed to the existing repair prompt)."""
    return [f"O'qituvchi talabi hech bir vazifada yo'q: «{r}» — uni bitta a'zoning vazifasi `description` iga va "
            "`acceptance_criteria` siga qo'shing" for r in missing]


def _load(task: dict) -> int:
    try:
        return int(task.get("estimated_hours") or 4)
    except (TypeError, ValueError):
        return 4


def append_missing(tasks: list[dict], missing: list[str]) -> dict[str, int]:
    """Deterministic fallback: each missing requirement goes to the task of the member with the least work
    (estimated hours; ties -> fewer criteria, then the lower index), in uz and — when the task has them — ru.
    Returns {requirement: index of the task it went to}."""
    load = [_load(t) for t in tasks]
    placed = {}
    for req in missing:
        i = min(range(len(tasks)),
                key=lambda k: (load[k], len(tasks[k].get("acceptance_criteria") or []), k))
        task = tasks[i]
        task["description"] = f"{task.get('description') or ''}\n\nO'qituvchi talabi: {req}".strip()
        task["acceptance_criteria"] = list(task.get("acceptance_criteria") or []) + [f"O'qituvchi talabi bajarilgan: {req}"]
        if task.get("description_ru"):
            task["description_ru"] = f"{task['description_ru']}\n\nТребование учителя: {req}"
        if isinstance(task.get("acceptance_criteria_ru"), list) and task["acceptance_criteria_ru"]:
            task["acceptance_criteria_ru"] = task["acceptance_criteria_ru"] + [f"Требование учителя выполнено: {req}"]
        load[i] += _APPENDED_LOAD
        placed[req] = i
    return placed
