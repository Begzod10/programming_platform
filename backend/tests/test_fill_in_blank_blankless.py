"""fill_in_blank exercises with NO ___ blank and ONE expected answer.

Prod bug 2026-12-09: "why / what is missing" questions were authored as
fill_in_blank with a description that has no blank and a single-token key
(#4679 `content`, #4705 `for`, #4703 `position`, #3300 `preserve-3d`).
Students wrote the answer as code (`content: "";`, `<label for="username">`,
`transform-style: preserve-3d;`) and were marked wrong, because the grader
comma-split the answer and compared it to the key exactly.

Rule for these exercises (see `_blankless_key_matches`): after stripping
backticks and quotes, the answer is accepted when it equals the key, or the
key appears as a CSS property (`key:`), an HTML attribute (`key=`), or — for a
hyphenated key such as `preserve-3d` — as a whole value token. The answer is
not split on commas. A prose mention without code syntax ("position kerak")
stays wrong. Exercises with a blank or several keys keep the old behaviour.
"""
import pytest

from app.models.exercise import Exercise
from app.services.exercise_service import check_answer_locally


def _ex(key: str, description: str = "Nima yetishmayapti va nima uchun?") -> Exercise:
    return Exercise(id=99001, lesson_id=1, title="t", description=description,
                    exercise_type="fill_in_blank", correct_answers=key)


@pytest.mark.parametrize("key,answer", [
    ("content", 'content: "";'),
    ("content", 'content:""'),
    ("content", '`content: ""'),
    ("content", 'content: ""; bu yozilmasa, ::before umuman chiqmaydi, chunki'),
    ("content", "Content"),
    ("position", "position: absolute"),
    ("position", ".badge { position: absolute; z-index: 999; top: 0; } — position"),
    ("for", '<label for="username">Foydalanuvchi nomi</label> <input id="username">'),
    ("for", 'for="username"'),
    ("for", "for = 'username'"),
    ("preserve-3d", "transform-style: preserve-3d;"),
    ("preserve-3d", "preserve-3d"),
])
def test_code_answers_are_accepted(key, answer):
    assert check_answer_locally(_ex(key), answer)["is_correct"] is True


@pytest.mark.parametrize("key,answer", [
    ("position", "z-index qaysi xususiyat berilmagan"),
    ("position", "position kerak"),                    # prose mention only
    ("position", "top: 0; left: 0"),
    ("content", 'contents: ""'),                       # different property
    ("content", 'align-content: center'),              # key only as part of another property
    ("for", "for loop ishlatiladi"),
    ("for", '<label id="username">'),
    ("preserve-3d", "transform-style: flat;"),
    ("preserve-3d", "preserve-3dx"),
    ("index", "z-index: 5"),                           # part of a hyphenated property
])
def test_wrong_or_prose_answers_stay_wrong(key, answer):
    assert check_answer_locally(_ex(key), answer)["is_correct"] is False


def test_exercise_with_blank_keeps_exact_matching():
    ex = _ex("content", description="::before uchun ___ xususiyati shart")
    assert check_answer_locally(ex, "content")["is_correct"] is True
    assert check_answer_locally(ex, 'content: "";')["is_correct"] is False


def test_several_keys_keep_exact_matching():
    ex = _ex("position,absolute")
    assert check_answer_locally(ex, "position,absolute")["is_correct"] is True
    assert check_answer_locally(ex, "position: absolute")["is_correct"] is False


def test_ru_translated_key_still_works(monkeypatch):
    from app.services import translation_store as ts

    def fake_get(kind, eid, lang, field):
        return "содержимое" if (kind, eid, lang, field) == ("exercise", 99001, "ru", "correct_answers") else None

    monkeypatch.setattr(ts, "get", fake_get)
    ex = _ex("content")
    assert check_answer_locally(ex, "содержимое", lang="ru")["is_correct"] is True
    assert check_answer_locally(ex, "Содержимое", lang="ru")["is_correct"] is True


def test_ru_code_key_unchanged_by_translation(monkeypatch):
    from app.services import translation_store as ts
    monkeypatch.setattr(ts, "get", lambda *a: "content")
    assert check_answer_locally(_ex("content"), 'content: "";', lang="ru")["is_correct"] is True
