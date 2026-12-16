"""Teacher-written team projects.

The teacher writes the project's title and what it must contain, ticks the technologies, and picks the
students, who form ONE team. Unlike auto-formed teams there is no hand-written blueprint for a free-text
project, so the AI first writes the contract (entities + endpoints + pages, or bot flows + handlers) in
the blueprint's own shape; code validates it and adds everything fixed by the backend family (skeleton,
backend files, auth endpoints, run commands). After that the normal pipeline runs: the deterministic
file split (team_project_assignment), the AI writes only the task texts, and the stored contract keeps
the stack / CSS / AI / userbot tags the Full Stack certificate reads.
"""
import copy
import json
import re
from typing import Optional

from app.services import team_project_blueprints as B
from app.services import team_project_bot_themes as _bots
from app.services.team_project_constants import STATIC_STACK, TECH_STACKS

CUSTOM_THEME = "custom"
# "Backend yo'q": a frontend-only static site. Its stack key, backend "family" and blueprint kind are all "static".
STATIC_FAMILY = "static"

_WEB_METHODS = ("GET", "POST", "PUT", "DELETE")
_BOT_TRIGGERS = {_bots.COMMAND: "/", _bots.CALLBACK: "cb:", _bots.FSM: "fsm:", _bots.JOB: "job:"}
_ID_RE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
_STEM_RE = re.compile(r"^[a-z][a-z0-9_]{1,24}$")
_RESERVED_PAGES = {"index", "api", "auth", "login", "styles"}
_RESERVED_STATIC_PAGES = _RESERVED_PAGES | {"app"}
STATIC_SKELETON = ["README.md", "frontend/index.html", "frontend/css/styles.css"]
STATIC_SHARED_SCRIPT = "frontend/js/app.js"     # localStorage helpers, light/dark theme, navigation
STATIC_RUN = {"frontend": "frontend/index.html ni brauzerda oching (yoki: cd frontend && python -m http.server 8080)"}
_RESERVED_HANDLERS = {"start", "admin"}
_RESERVED_COMMANDS = {"/start", "/help", "/stats"}


class CustomBlueprintInvalid(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


# ── the teacher's technology choices -> a stack ──────────────────────────────

def _family(stack: dict) -> str:
    return B.backend_family(stack["key"])


def stacks_for_spec(spec) -> list[dict]:
    """Every stack that matches the ticked frontend/backend ("auto" matches anything). A Telegram bot has no
    frontend, so the frontend choice is ignored for it; "auto"/"auto" means a web project. "none" = a frontend-only static site (never
    chosen by "auto")."""
    if spec.backend == "none":
        return [dict(STATIC_STACK)]
    if spec.backend == "aiogram":
        return [s for s in TECH_STACKS if s["key"] == "aiogram"]
    out = []
    for s in TECH_STACKS:
        if s.get("kind") != "web":
            continue
        if spec.backend != "auto" and _family(s) != spec.backend:
            continue
        if spec.frontend != "auto" and (B.frontend_family(s["key"]) or "vanilla") != spec.frontend:
            continue
        out.append(s)
    return out


def choose_stack(candidates: list[dict], skills: list[dict], past: list[set]) -> dict:
    """One of `candidates`: a stack the team can do (stack_fits), the backend family most members have not had
    yet first; when none fits, the teacher's choice still stands (they saw the warning in the form)."""
    from app.services.team_project_service import stack_fits
    fitting = [s for s in candidates if stack_fits(s, skills)] or list(candidates)

    def missing(s: dict) -> int:
        tag = f"family:{_family(s)}"
        return sum(1 for p in past if tag not in p)
    best = max(missing(s) for s in fitting)
    return next(s for s in fitting if missing(s) == best)


# ── the AI-written contract -> a blueprint ───────────────────────────────────

def _check_shape(value, where: str, errors: list[str]) -> None:
    if value is not None and not isinstance(value, (dict, list, str)):
        errors.append(f"{where}: request/response JSON obyekt, ro'yxat yoki matn bo'lishi kerak")


def _check_entities(generated: dict, errors: list[str]) -> dict:
    entities = generated.get("entities")
    if not isinstance(entities, dict) or not entities or len(entities) > 8 or not all(
            isinstance(k, str) and isinstance(v, dict) and v for k, v in entities.items()):
        errors.append("entities: 1-8 ta jadval, har biri {maydon: tur}")
        return {}
    return entities


def _check_items(items, *, key: str, low: int, high: int, errors: list[str], bot: bool) -> list[dict]:
    if not isinstance(items, list) or not (low <= len(items) <= high):
        errors.append(f"{key}: {low}-{high} ta element kerak")
        return []
    seen_ids, seen_routes = set(), set()
    for n, e in enumerate(items):
        where = f"{key}[{n}]"
        if not isinstance(e, dict):
            errors.append(f"{where}: obyekt bo'lishi kerak")
            continue
        id_, method, path = e.get("id"), e.get("method"), e.get("path")
        if not isinstance(id_, str) or not _ID_RE.match(id_):
            errors.append(f"{where}: id '<bo'lim>.<amal>' ko'rinishida bo'lsin (kichik lotin harflari)")
        elif id_ in seen_ids:
            errors.append(f"{where}: id '{id_}' takrorlangan")
        elif id_.startswith("auth.") or id_ in ("start.menu", "help.show", "admin.stats", B.AI_ENDPOINT_ID):
            errors.append(f"{where}: id '{id_}' tizim uchun band")
        seen_ids.add(id_)
        if bot:
            prefix = _BOT_TRIGGERS.get(method)
            if prefix is None:
                errors.append(f"{where}: method {sorted(_BOT_TRIGGERS)} dan biri bo'lsin")
            elif not isinstance(path, str) or not path.startswith(prefix) or len(path) <= len(prefix):
                errors.append(f"{where}: {method} uchun trigger '{prefix}...' bilan boshlansin")
            elif path in _RESERVED_COMMANDS:
                errors.append(f"{where}: {path} buyrug'i tizim uchun band")
        else:
            if method not in _WEB_METHODS:
                errors.append(f"{where}: method {list(_WEB_METHODS)} dan biri bo'lsin")
            if not isinstance(path, str) or not path.startswith("/api/") or path in ("/api/login", "/api/register"):
                errors.append(f"{where}: path '/api/...' bilan boshlansin (login/register tizimda bor)")
        if (method, path) in seen_routes:
            errors.append(f"{where}: {method} {path} takrorlangan")
        seen_routes.add((method, path))
        _check_shape(e.get("request"), where, errors)
        _check_shape(e.get("response"), where, errors)
    return [{"id": e.get("id"), "method": e.get("method"), "path": e.get("path"), "auth": bool(e.get("auth")),
             "request": e.get("request"), "response": e.get("response")} for e in items if isinstance(e, dict)]


def _check_stems(items, *, key: str, low: int, high: int, reserved: set, errors: list[str]) -> list[str]:
    if not isinstance(items, list) or not (low <= len(items) <= high):
        errors.append(f"{key}: {low}-{high} ta nom kerak")
        return []
    out = []
    for n, stem in enumerate(items):
        if not isinstance(stem, str) or not _STEM_RE.match(stem) or stem in reserved or stem in out:
            errors.append(f"{key}[{n}]: kichik lotin harflari va '_' (masalan 'catalog'), takrorlanmasin, "
                          f"{sorted(reserved)} band")
        else:
            out.append(stem)
    return out


def _ai_purpose(generated: dict) -> Optional[dict]:
    p = generated.get("ai_purpose")
    if isinstance(p, dict) and isinstance(p.get("uz"), str) and p["uz"].strip():
        return {"uz": p["uz"].strip()[:300], "ru": str(p.get("ru") or p["uz"]).strip()[:300]}
    return None


def _web_pages(stems: list[str]) -> list[str]:
    files = ["frontend/index.html", f"frontend/js/{stems[0]}.js"]
    for stem in stems[1:]:
        files += [f"frontend/{stem}.html", f"frontend/js/{stem}.js"]
    return files + ["frontend/login.html", "frontend/js/auth.js", "frontend/js/api.js", "frontend/css/styles.css"]


def _static_pages(stems: list[str]) -> list[str]:
    """The first page renders into index.html (a skeleton file); every other page has its own .html."""
    files = [f"frontend/js/{stems[0]}.js"]
    for stem in stems[1:]:
        files += [f"frontend/{stem}.html", f"frontend/js/{stem}.js"]
    return files + [STATIC_SHARED_SCRIPT]


def _static_blueprint(generated: dict, errors: list[str]) -> dict:
    """A frontend-only site: no endpoints, no server, no auth — pages, a shared script and localStorage data."""
    entities = _check_entities(generated, errors)
    pages = _check_stems(generated.get("pages"), key="pages", low=2, high=6, reserved=_RESERVED_STATIC_PAGES,
                         errors=errors)
    if errors:
        raise CustomBlueprintInvalid(errors)
    return {
        "theme": CUSTOM_THEME, "backend_family": STATIC_FAMILY, "kind": "static",
        "base_url": None, "cors": False, "auth": None,
        "entities": entities, "storage": "localStorage", "endpoints": [], "pages": list(pages),
        "files": {"skeleton": list(STATIC_SKELETON), "backend": [], "frontend": _static_pages(pages)},
        "run": dict(STATIC_RUN),
        "requires": B.lesson_needs(CUSTOM_THEME, STATIC_FAMILY),
    }


# Pages of the contract-less fallback (the contract AI is down or kept writing an invalid contract).
_FALLBACK_PAGES = ["bosh_sahifa", "haqida", "xizmatlar", "galereya", "yangiliklar", "aloqa"]
# Members who can write the page scripts of a static site (the areas whose courses cover `.js`).
_JS_AREAS = ("javascript", "node", "react")
_FRAMEWORK_STYLED = ("css_tailwind", "css_bootstrap")    # pages styled with classes need no own style file


def fallback_static_blueprint(member_count: int) -> dict:
    """A static contract written by code, so a frontend-only team never falls back to free-form planning (which
    ignores the blueprint layout, the skill areas and who may write JavaScript)."""
    pages = _FALLBACK_PAGES[:min(len(_FALLBACK_PAGES), max(2, member_count))]
    return _static_blueprint({"entities": {"sahifa": {"key": "str", "title": "str", "text": "str"}}, "pages": pages}, [])


def _page_stems(blueprint: dict) -> list[str]:
    if blueprint.get("pages"):
        return list(blueprint["pages"])
    # a contract stored before `pages` was kept: the page scripts name the pages
    return [f[len("frontend/js/"):-3] for f in blueprint["files"]["frontend"]
            if f.startswith("frontend/js/") and f.endswith(".js") and f != STATIC_SHARED_SCRIPT]


def _knows_javascript(member: dict) -> bool:
    levels = member.get("area_levels") or {}
    return any(levels.get(a, "Beginner") != "Beginner" for a in _JS_AREAS)


def _html_pages(stems: list[str], css_tag: Optional[str], member_count: int) -> list[str]:
    """An HTML/CSS-only site: one .html per page (the first page is index.html, a skeleton file) and, unless the
    pages are styled with Tailwind/Bootstrap classes, one style file per page next to the shared styles.css
    (SASS: a partial). Style files are added anyway when the pages alone are too few for every member."""
    files = [f"frontend/{stem}.html" for stem in stems[1:]]
    if css_tag not in _FRAMEWORK_STYLED or len(files) + 1 < member_count:
        files += [f"frontend/scss/_{stem}.scss" if css_tag == "css_sass" else f"frontend/css/{stem}.css"
                  for stem in stems]
    return files


def static_variant(blueprint: dict, members: list[dict]) -> dict:
    """The static contract fitted to the team: with nobody who finished a JavaScript course the site is HTML/CSS
    only (no page scripts, no shared app.js — nobody could write them); otherwise every page has its script.
    Rebuilt from the page list every time (a stored contract is reused on regenerate, the team may have changed).
    Returns a new dict; anything but a static blueprint is returned unchanged."""
    if blueprint.get("kind") != "static":
        return blueprint
    stems = _page_stems(blueprint)
    bp = copy.deepcopy(blueprint)
    bp["pages"] = stems
    html_only = bool(members) and not any(_knows_javascript(m) for m in members)
    if html_only:
        css_tag = (bp.get("css_framework") or {}).get("tag")
        bp["files"]["frontend"] = _html_pages(stems, css_tag, len(members))
        bp["html_only"] = True
    else:
        bp["files"]["frontend"] = _static_pages(stems)
        bp.pop("html_only", None)
    return bp


def build_custom_blueprint(generated, family: str, frontend: Optional[str]) -> dict:
    """The AI's contract (see contract_prompt) -> a blueprint of the same shape as the hand-written ones.
    Raises CustomBlueprintInvalid with every problem found (fed back to the AI for a repair)."""
    if not isinstance(generated, dict):
        raise CustomBlueprintInvalid(["javob JSON obyekt bo'lishi kerak"])
    errors: list[str] = []
    if family == STATIC_FAMILY:
        return _static_blueprint(generated, errors)
    entities = _check_entities(generated, errors)
    if family == "aiogram":
        flows = _check_items(generated.get("flows"), key="flows", low=3, high=10, errors=errors, bot=True)
        handlers = _check_stems(generated.get("handlers"), key="handlers", low=1, high=3,
                                reserved=_RESERVED_HANDLERS, errors=errors)
        if errors:
            raise CustomBlueprintInvalid(errors)
        return {
            "theme": CUSTOM_THEME, "backend_family": "aiogram", "kind": "bot",
            "base_url": None, "cors": False, "auth": {"admin_only": "ADMIN_IDS"},
            "entities": entities, "endpoints": copy.deepcopy(_bots.COMMON_FLOWS) + flows,
            "files": {"skeleton": list(_bots.SKELETON_FILES),
                      "backend": list(_bots.CORE_FILES) + [f"bot/handlers/{h}.py" for h in ["start", *handlers, "admin"]],
                      "frontend": []},
            "run": dict(_bots.RUN),
            "requires": B.lesson_needs(CUSTOM_THEME, "aiogram"),
        }
    endpoints = _check_items(generated.get("endpoints"), key="endpoints", low=3, high=14, errors=errors, bot=False)
    pages = _check_stems(generated.get("pages"), key="pages", low=1, high=4, reserved=_RESERVED_PAGES, errors=errors)
    if family not in B._FAMILIES:
        errors.append(f"noma'lum backend: {family}")
    if errors:
        raise CustomBlueprintInvalid(errors)
    f = B._FAMILIES[family]
    bp = {
        "theme": CUSTOM_THEME, "backend_family": family,
        "base_url": B.BASE_URL, "cors": True, "auth": dict(B._AUTH),
        "entities": entities,
        "endpoints": [copy.deepcopy(B._REGISTER), copy.deepcopy(B._LOGIN)] + endpoints,
        "files": {"skeleton": list(f["skeleton"]), "backend": list(f["backend"]), "frontend": _web_pages(pages)},
        "run": dict(f["run"]),
        "requires": B.lesson_needs(CUSTOM_THEME, family),
    }
    purpose = _ai_purpose(generated)
    if purpose:
        bp["ai_purpose"] = purpose
    return B._react_variant(bp) if frontend == "react_ts" else bp


_DEFAULT_AI_PURPOSE = {"uz": "Foydalanuvchi kiritgan matndan qisqa va foydali xulosa yozish",
                       "ru": "Писать короткий полезный вывод по тексту, который ввёл пользователь"}


def contract_prompt(title: str, description: str, family: str, frontend: Optional[str], member_count: int) -> str:
    """Asks the AI for the contract only (no tasks): what build_custom_blueprint validates."""
    if family == STATIC_FAMILY:
        return _static_contract_prompt(title, description, member_count)
    if family == "aiogram":
        shape = """{
  "entities": {"<jadval>": {"<maydon>": "<tur>"}},
  "flows": [{"id": "<bo'lim>.<amal>", "method": "COMMAND|CALLBACK|FSM|JOB", "path": "/buyruq | cb:<bo'lim>:<amal> | fsm:<nom> | job:<nom>",
             "auth": false, "request": "<foydalanuvchi nima yuboradi>", "response": "<bot nima javob beradi>"}],
  "handlers": ["<fayl nomi>"]
}
- flows: 3-10 ta (o'qituvchi yozgan funksiyalar); /start, /help, /stats tizimda bor — ularni yozmang. auth=true = faqat admin.
- handlers: 1-3 ta handler fayl nomi (start va admin tizimda bor), masalan ["notes", "reminders"]."""
        kind = "Telegram bot (aiogram)"
    else:
        shape = """{
  "entities": {"<jadval>": {"<maydon>": "<tur>"}},
  "endpoints": [{"id": "<bo'lim>.<amal>", "method": "GET|POST|PUT|DELETE", "path": "/api/...", "auth": true,
                 "request": {"<maydon>": "<tur>"} yoki null, "response": {"<maydon>": "<tur>"} yoki [{...}]}],
  "pages": ["<sahifa nomi>"],
  "ai_purpose": {"uz": "<AI endpoint nima qiladi, 1 jumla>", "ru": "<то же по-русски>"}
}
- endpoints: 3-14 ta; /api/register va /api/login tizimda bor — ularni yozmang. Yo'l parametri: /api/books/<id>.
- pages: 1-4 ta sahifa nomi (lotin, kichik harf, '_'), birinchisi bosh sahifa; login sahifasi tizimda bor."""
        kind = ("React + TypeScript" if frontend == "react_ts" else "Vanilla JS") + f" + {family}"
    return f"""Sen tajribali dasturlash o'qituvchisisiz. {member_count} nafar o'quvchidan iborat jamoa {kind} bilan quyidagi loyihani quradi.

LOYIHA: {title}
O'QITUVCHI YOZGAN TALABLAR:
{description}

Faqat loyihaning API SHARTNOMASINI yoz (vazifalar emas): jadvallar, {'bot oqimlari' if family == 'aiogram' else 'endpointlar va sahifalar'}.
O'qituvchi yozgan har bir funksiya shartnomada bo'lsin, ortiqchasini qo'shma. Faqat JSON qaytar:
{shape}
- id: '<bo'lim>.<amal>' (masalan books.list), kichik lotin harflari, takrorlanmasin."""


def _static_contract_prompt(title: str, description: str, member_count: int) -> str:
    pages = min(6, max(2, member_count))
    return f"""Sen tajribali dasturlash o'qituvchisisiz. {member_count} nafar o'quvchidan iborat jamoa BACKENDSIZ statik sayt
quradi: HTML, CSS, oddiy JavaScript. Server ham, o'z API'si ham, login ham YO'Q (backend yo'q): ma'lumotlar brauzerning
localStorage'ida saqlanadi, tashqi ma'lumot kerak bo'lsa ochiq (kalitsiz) API'ga fetch bilan murojaat qilinadi.

LOYIHA: {title}
O'QITUVCHI YOZGAN TALABLAR:
{description}

Faqat loyihaning SHARTNOMASINI yoz (vazifalar emas): localStorage'da saqlanadigan ma'lumot shakllari va sahifalar.
O'qituvchi yozgan har bir funksiya biror sahifada bo'lsin, ortiqchasini qo'shma. Faqat JSON qaytar:
{{
  "entities": {{"<ma'lumot nomi>": {{"<maydon>": "<tur>"}}}},
  "pages": ["<sahifa nomi>"]
}}
- entities: 1-8 ta — localStorage'dagi yozuvlar shakli (masalan kitob: key, title, shelf, rating, note).
- pages: {pages}-6 ta sahifa nomi (lotin, kichik harf, '_'), birinchisi bosh sahifa (index.html); har a'zoga kamida
  bitta sahifa tegishi uchun kamida {pages} ta. "app" nomi band (umumiy skript: localStorage, mavzu, navigatsiya)."""


def contract_repair_prompt(prompt: str, previous, errors: list[str]) -> str:
    return (f"{prompt}\n\nOldingi javobing:\n{json.dumps(previous, ensure_ascii=False)[:6000]}\n\n"
            "Unda quyidagi xatolar bor, hammasini tuzatib, to'liq JSON ni qaytadan yoz:\n- " + "\n- ".join(errors))


# ── the teacher's choices on top of the blueprint ────────────────────────────

def apply_spec(blueprint: dict, spec: dict, members: list[dict], history: Optional[dict]) -> dict:
    """The ticked CSS framework / AI endpoint / userbot and the forced Docker+CI / tests flags. "auto" keeps the
    rotation of auto-formed teams, "none" (or an unticked AI box) leaves the piece out. Idempotent."""
    bp = blueprint
    if bp.get("kind") == "bot":
        ub = spec.get("userbot", "auto")
        if ub != "none":
            bp = B.add_userbot_feature(bp, members, history, tag=None if ub == "auto" else ub)
    else:
        css = spec.get("css", "auto")
        if css != "none":
            bp = B.add_css_framework(bp, members, history, tag=None if css == "auto" else css)
        if spec.get("ai") and bp.get("kind") != "static":     # a static site has no server for it
            if not bp.get("ai_purpose") and bp.get("theme") not in B.AI_PURPOSES:
                bp = {**copy.deepcopy(bp), "ai_purpose": dict(_DEFAULT_AI_PURPOSE)}
            bp = B.add_ai_feature(bp, members, history, force=True)
    flags = ("tests",) if bp.get("kind") == "static" else ("docker_ci", "tests")
    force = {k: True for k in flags if spec.get(k)}
    if force and bp.get("force") != force:
        bp = {**copy.deepcopy(bp), "force": force}
    return bp
