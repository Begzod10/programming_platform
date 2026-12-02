"""School-quarter calendar for the Turon summative tests.

Every quarter has three tests — summative 1, summative 2 and a final — each
open for a fixed 7-day window. Dates are Tashkent calendar days, both ends
inclusive: a window runs from 00:00 on its first day to 23:59:59 on its last
day, Asia/Tashkent (UTC+5, no daylight saving).

NEXT SCHOOL YEAR: only SUMMATIVE_CALENDAR (and LAUNCHED_ON if useful) change.
"""
from datetime import date, datetime, time, timedelta, timezone
from typing import List, Optional, Tuple

TASHKENT = timezone(timedelta(hours=5), "Asia/Tashkent")

KINDS = ("summative_1", "summative_2", "final")

# (questions, minutes) per kind
SIZES = {"summative_1": (30, 30), "summative_2": (30, 30), "final": (40, 45)}

# Windows that closed before this day are not counted as "missed" (the feature
# shipped in December 2026, so Q1 2026/27 never had tests).
LAUNCHED_ON = date(2026, 12, 1)

# 2026/2027 Uzbek state school calendar. Q2's tests are shifted to December
# because the feature ships then.
SUMMATIVE_CALENDAR: List[dict] = [
    {"key": "2026-27-Q1", "number": 1, "start": date(2026, 9, 2), "end": date(2026, 11, 3), "windows": {
        "summative_1": (date(2026, 9, 21), date(2026, 9, 27)),
        "summative_2": (date(2026, 10, 12), date(2026, 10, 18)),
        "final": (date(2026, 10, 28), date(2026, 11, 3)),
    }},
    {"key": "2026-27-Q2", "number": 2, "start": date(2026, 11, 10), "end": date(2026, 12, 27), "windows": {
        "summative_1": (date(2026, 12, 3), date(2026, 12, 9)),
        "summative_2": (date(2026, 12, 13), date(2026, 12, 19)),
        "final": (date(2026, 12, 21), date(2026, 12, 27)),
    }},
    {"key": "2026-27-Q3", "number": 3, "start": date(2027, 1, 11), "end": date(2027, 3, 20), "windows": {
        "summative_1": (date(2027, 2, 1), date(2027, 2, 7)),
        "summative_2": (date(2027, 2, 22), date(2027, 2, 28)),
        "final": (date(2027, 3, 14), date(2027, 3, 20)),
    }},
    {"key": "2026-27-Q4", "number": 4, "start": date(2027, 3, 28), "end": date(2027, 5, 25), "windows": {
        "summative_1": (date(2027, 4, 13), date(2027, 4, 19)),
        "summative_2": (date(2027, 5, 4), date(2027, 5, 10)),
        "final": (date(2027, 5, 19), date(2027, 5, 25)),
    }},
]


def _day_start(d: date) -> datetime:
    """00:00 Tashkent on day `d`, as a UTC datetime."""
    return datetime.combine(d, time(0), tzinfo=TASHKENT).astimezone(timezone.utc)


def _aware(now: datetime) -> datetime:
    return now if now.tzinfo else now.replace(tzinfo=timezone.utc)


def quarter_by_key(key: Optional[str]) -> Optional[dict]:
    return next((q for q in SUMMATIVE_CALENDAR if q["key"] == key), None)


def quarter_start(q: dict) -> datetime:
    return _day_start(q["start"])


def quarter_end(q: dict) -> datetime:
    """Exclusive end: 00:00 Tashkent the day after the last day."""
    return _day_start(q["end"] + timedelta(days=1))


def current_quarter(now: datetime) -> dict:
    """The quarter `now` falls in; during the holidays the next one; after the
    last listed quarter, the last one."""
    now = _aware(now)
    for q in SUMMATIVE_CALENDAR:
        if now < quarter_end(q):
            return q
    return SUMMATIVE_CALENDAR[-1]


def window_bounds(q: dict, kind: str) -> Tuple[datetime, datetime]:
    """[open, close) in UTC."""
    first, last = q["windows"][kind]
    return _day_start(first), _day_start(last + timedelta(days=1))


def is_open(q: dict, kind: str, now: datetime) -> bool:
    opens, closes = window_bounds(q, kind)
    return opens <= _aware(now) < closes


def is_closed(q: dict, kind: str, now: datetime) -> bool:
    return _aware(now) >= window_bounds(q, kind)[1]


def counts_as_missed(q: dict, kind: str, now: datetime) -> bool:
    """Closed, and closed after the feature launched."""
    return is_closed(q, kind, now) and q["windows"][kind][1] >= LAUNCHED_ON


def pool_range(q: dict, kind: str, now: datetime) -> Tuple[datetime, datetime]:
    """[from, to) of LessonCompletion.completed_at for a test's questions:
    summative 1 and final: since the quarter start; summative 2: since the
    summative 1 window opened. Never past the quarter's end (a reopened test
    taken later still asks about that quarter)."""
    start = window_bounds(q, "summative_1")[0] if kind == "summative_2" else quarter_start(q)
    return start, min(_aware(now), quarter_end(q))


def size(kind: str) -> Tuple[int, int]:
    return SIZES[kind]
