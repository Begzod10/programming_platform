"""Deterministic split of a blueprint among the team's members.

The AI used to decide which member gets which file and endpoint, and kept breaking the integrability
rules (a file in two tasks or none, JavaScript for someone who never studied it, the wrong level).
The split is a pure function of the blueprint and the members' finished areas, so it is computed here;
the model only writes the human text of each piece (title, description, acceptance criteria).

`assign_blueprint` returns one skeleton task per member (index == member index) that already satisfies
`validate_plan`; it raises `AssignmentImpossible` when the team cannot cover the blueprint (the caller
then falls back to free-form AI planning).
"""
from __future__ import annotations

import re

from app.services.team_project_constants import SKILL_AREAS
from app.services.team_project_planner import (
    _BACKEND_AREAS, _CODE_FILE_EXT, _beginner_markup_task, _has_area, _norm_file, can_write_react, capped_area_level,
    is_react_blueprint, is_react_code_file, skeleton_owner_index,
)

LEVELS = {"Beginner": 0, "Intermediate": 1, "Advanced": 2}
_MARKUP_EXT = (".html", ".css")
_BACKEND_PREFIXES = ("backend/", "bot/")


class AssignmentImpossible(Exception):
    pass


def _ext(path: str) -> str:
    return "." + path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""


def _is_backend_file(path: str) -> bool:
    return path.startswith(_BACKEND_PREFIXES) or path == ".env.example"


def _candidate_areas(member: dict) -> list[str]:
    areas = [a for a in SKILL_AREAS if _has_area(member, a)]
    if not areas and _beginner_markup_task(member, "html_css"):
        return ["html_css"]
    return areas


def _python_blocked(member: dict, members: list[dict]) -> bool:
    """Mirror of validate_plan's rule: nobody without Python experience gets Python code while a teammate has it."""
    return any(m.get("has_python") for m in members) and not member.get("has_python", True)


def _area_for(member: dict, files: list[str], members: list[dict], preferred: list[str]) -> str | None:
    """The skill area a task owning `files` would declare for `member`, or None when the member cannot do it."""
    code_sets = [_CODE_FILE_EXT[_ext(f)] for f in files if _ext(f) in _CODE_FILE_EXT]
    if any(_ext(f) == ".py" for f in files) and _python_blocked(member, members):
        return None
    candidates = _candidate_areas(member)
    if not candidates:
        return None
    if code_sets:
        # every code file must be covered by SOME area the member finished (a full-stack member may mix two)
        if not all(any(a in s for a in candidates) for s in code_sets):
            return None
        covers = {a: sum(a in s for s in code_sets) for a in candidates}
        best = max(covers.values())
        candidates = [a for a in candidates if covers[a] == best]
    else:
        # markup only: any finished area is formally fine, but html_css is the honest one
        candidates = sorted(candidates, key=lambda a: (a != "html_css", a))
    for a in preferred:
        if a in candidates:
            return a
    return candidates[0]


def _level_in(member: dict, area: str, static: bool = False) -> str:
    if _beginner_markup_task(member, area):
        return "Beginner"
    area_level = (member.get("area_levels") or {}).get(area)
    if not area_level:
        return member["level"]
    return capped_area_level(member, area_level) if static else area_level


def _split_frontend(frontend: list[str]) -> tuple[list[str], list[str]]:
    markup = [f for f in frontend if _ext(f) in _MARKUP_EXT]
    scripts = [f for f in frontend if _ext(f) not in _MARKUP_EXT]
    return markup, scripts


_FRONTEND_CODE_EXT = (".js", ".ts", ".tsx")


def _page_stem(path: str) -> str:
    """'frontend/js/booking_form.js' and 'frontend/src/pages/BookingForm.tsx' -> 'booking_form'."""
    stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    return re.sub(r"(?<!^)(?=[A-Z])", "_", stem).lower()


def _frontend_scripts(files: list[str], skip: set) -> list[str]:
    return [f for f in files if f.startswith("frontend/") and f.endswith(_FRONTEND_CODE_EXT) and f not in skip]


# --- static sites: one page = its .html and its own style file, in one task (team 30) ----------------------

STATIC_MIN_HOURS, STATIC_MAX_HOURS = 6, 20
# Hours per file of a static site: a page's markup, its style file, a page script, the shared parts.
_STATIC_FILE_HOURS = {".html": 4, ".css": 2, ".scss": 2, ".sass": 2, ".js": 4, ".md": 1}


def static_page_stem(path: str) -> str:
    """'frontend/aloqa.html', 'frontend/css/aloqa.css', 'frontend/scss/_aloqa.scss' -> 'aloqa'."""
    return path.rsplit("/", 1)[-1].rsplit(".", 1)[0].lstrip("_")


def page_bundles(blueprint: dict, member_count: int) -> dict[str, list[str]] | None:
    """{page stem: [its .html, its style file]} of an HTML/CSS-only static site, the home page first (its .html is
    the skeleton's index.html, so only its style file is listed). None when the site has page scripts or too few
    pages for every member to own one (then style files are split on their own, see static_variant)."""
    if blueprint.get("kind") != "static" or not blueprint.get("html_only"):
        return None
    stems = list(blueprint.get("pages") or [])
    if len(stems) < 2 or len(stems) - 1 < member_count - 1:
        return None
    frontend = blueprint["files"]["frontend"]
    return {stem: [f for f in frontend if static_page_stem(f) == stem] for stem in stems}


def static_hours(files: list[str]) -> int:
    hours = sum(_STATIC_FILE_HOURS.get(_ext(f), 2) for f in files)
    return max(STATIC_MIN_HOURS, min(STATIC_MAX_HOURS, hours))


def _endpoint_groups(blueprint: dict) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for e in blueprint["endpoints"]:
        groups.setdefault(e["id"].split(".", 1)[0], []).append(e["id"])
    return groups


# --- steering toward what each member still misses for the Full Stack certificate (PR 3) ------------------

def _model_file(blueprint: dict) -> str | None:
    from app.services.team_project_planner import _MIGRATIONS
    return _MIGRATIONS.get(blueprint.get("backend_family"), (None, None))[0]


def _wanted_tokens(member: dict, unit_file: str, blueprint: dict) -> list[tuple[int, list[str]]]:
    """[(score, matched want tokens)] for one file: a backend piece for a member who still needs backend work or
    this backend family; a frontend piece for one who needs frontend work or this team's CSS framework; React
    code for React + TypeScript; the model file for database design. Bots steer nothing (their layer is "bot")."""
    wants = set(member.get("wants") or ())
    if not wants or blueprint.get("kind") == "bot":
        return []
    out = []
    if _is_backend_file(unit_file):
        toks = [t for t in ("backend", f"family:{blueprint.get('backend_family')}") if t in wants]
        if toks:
            out.append((2, toks))
    if unit_file.startswith("frontend/"):
        css = (blueprint.get("css_framework") or {}).get("tag")
        toks = [t for t in ("frontend", css) if t and t in wants]
        if toks:
            out.append((2, toks))
    if is_react_blueprint(blueprint) and is_react_code_file(unit_file) and "react_ts" in wants:
        out.append((2, ["react_ts"]))
    if unit_file == _model_file(blueprint) and "db_design" in wants:
        out.append((1, ["db_design"]))
    return out


def _advanced_in(member: dict, area: str | None) -> bool:
    """Only an Advanced task can earn Full Stack certificate credit."""
    return area is not None and _level_in(member, area) == "Advanced"


def want_score(member: dict, unit_file: str, blueprint: dict, area: str | None) -> int:
    """How much `member` still needs the piece `unit_file` for the Full Stack certificate (0 = not at all).
    `area` is the skill area the member's task would declare with this piece: below Advanced the piece cannot
    earn certificate credit, so each matched need counts 1 instead of 2."""
    matched = _wanted_tokens(member, unit_file, blueprint)
    if not matched:
        return 0
    full = _advanced_in(member, area)
    return sum(score if full else min(score, 1) for score, _ in matched)


def _token_fits_area(token: str, area: str, blueprint: dict) -> bool:
    """A need is met only by a task in its layer: a Django task never closes the frontend gap and vice versa."""
    from app.services.fullstack_certificate import task_layer
    layer = task_layer({"skill_area": area})
    css = (blueprint.get("css_framework") or {}).get("tag")
    if token in ("frontend", css):
        return layer == "frontend"
    if token == "react_ts":
        return area in ("react", "typescript")
    if token in ("backend", "db_design") or token.startswith("family:") or token == (blueprint.get("ai") or {}).get("tag"):
        return layer == "backend"
    return False


def _why(member: dict, files: list[str], blueprint: dict, area: str | None) -> dict:
    """{"uz", "ru"}: why this member got this piece, from the want tokens it matched ("" when none). Only needs
    this task can actually close count: its final skill `area` must be in the need's layer and Advanced."""
    from app.services.fullstack_certificate import AI_PROVIDERS, BACKEND_FAMILIES, CSS_FRAMEWORKS
    labels = dict(BACKEND_FAMILIES + CSS_FRAMEWORKS + AI_PROVIDERS)
    if not _advanced_in(member, area):
        return {"uz": "", "ru": ""}
    matched: list[str] = []
    for f in files:
        for _, toks in _wanted_tokens(member, f, blueprint):
            matched += [t for t in toks if t not in matched]
    ai = blueprint.get("ai") or {}
    if ai.get("file") in files and ai.get("tag") in set(member.get("wants") or ()):
        matched.append(ai["tag"])
    matched = [t for t in matched if _token_fits_area(t, area, blueprint)]
    css = (blueprint.get("css_framework") or {}).get("tag")
    family = f"family:{blueprint.get('backend_family')}"
    uz, ru = [], []
    for t in matched:
        if t == "backend" and family in matched or t == "frontend" and css in matched:
            continue      # the specific technology says it already
        if t.startswith("family:"):
            name = labels.get(t[len("family:"):], t)
            uz.append(f"backend: {name} kerak"), ru.append(f"backend: нужен {name}")
        elif t == "backend":
            uz.append("backend loyihasi kerak"), ru.append("нужен backend-проект")
        elif t == "frontend":
            uz.append("frontend loyihasi kerak"), ru.append("нужен frontend-проект")
        elif t == css:
            uz.append(f"frontend: {labels.get(t, t)} kerak"), ru.append(f"frontend: нужен {labels.get(t, t)}")
        elif t == "react_ts":
            uz.append("React + TypeScript kerak"), ru.append("нужен React + TypeScript")
        elif t == "db_design":
            uz.append("ma'lumotlar bazasi dizayni kerak"), ru.append("нужен дизайн базы данных")
        elif t == ai.get("tag"):
            uz.append(f"AI: {labels.get(t, t)} kerak"), ru.append(f"AI: нужен {labels.get(t, t)}")
    return {"uz": "; ".join(uz), "ru": "; ".join(ru)}


def assign_blueprint(blueprint: dict, members: list[dict]) -> list[dict]:
    n = len(members)
    files = blueprint["files"]
    react = is_react_blueprint(blueprint)
    family_areas = _BACKEND_AREAS.get(blueprint.get("backend_family"), [])
    preferred = list(family_areas) + (["react", "typescript"] if react else []) + ["javascript", "html_css"]
    owner = skeleton_owner_index(members, blueprint)
    fskel = list(blueprint.get("frontend_skeleton") or [])

    held: list[list[str]] = [[] for _ in range(n)]
    weight = [0] * n

    skeleton = list(files["skeleton"])
    if _area_for(members[owner], skeleton, members, preferred) is None:
        raise AssignmentImpossible(f"skeleton owner {owner} cannot own {skeleton}")
    held[owner] += skeleton
    weight[owner] += 2

    # The AI piece (PR-D): its backend file and endpoint go to a member at Advanced in the backend's course
    # (the reason the endpoint exists), preferably not the integrator who already carries the skeleton.
    ai = blueprint.get("ai") or {}
    ai_owner = None
    if ai:
        able_ai = [i for i in range(n) if any((members[i].get("area_levels") or {}).get(a) == "Advanced"
                                               for a in ai.get("areas") or [])
                   and not (_ext(ai["file"]) == ".py" and _python_blocked(members[i], members))]
        if not able_ai and ai.get("forced"):
            # The teacher ticked AI and nobody is Advanced: whoever can write that backend file.
            able_ai = [i for i in range(n) if any(_has_area(members[i], a) for a in ai.get("areas") or [])
                       and _area_for(members[i], [ai["file"]], members, preferred) is not None]
        if not able_ai:
            raise AssignmentImpossible("nobody at Advanced can own the AI piece")
        def wants_ai(i: int) -> bool:   # only an Advanced owner can earn the provider's certificate credit
            return ai.get("tag") in (members[i].get("wants") or ()) and any(
                (members[i].get("area_levels") or {}).get(a) == "Advanced" for a in ai.get("areas") or [])
        ai_owner = min(able_ai, key=lambda i: (not wants_ai(i), i == owner, weight[i], i))
        held[ai_owner].append(ai["file"])
        weight[ai_owner] += 2

    # The userbot piece (bot teams): a member who studied that library (Telethon / Pyrogram) and can write the
    # bot's Python, preferably not the integrator.
    ub = blueprint.get("userbot") or {}
    if ub:
        able_ub = [i for i in range(n) if _has_area(members[i], ub["area"])
                   and _area_for(members[i], held[i] + [ub["file"]], members, preferred) is not None]
        if not able_ub and ub.get("forced"):
            # The teacher chose the library and nobody studied it: whoever can write the bot's Python.
            able_ub = [i for i in range(n) if _area_for(members[i], held[i] + [ub["file"]], members, preferred) is not None]
        if not able_ub:
            raise AssignmentImpossible("nobody who studied the userbot library can own the userbot piece")
        ub_owner = min(able_ub, key=lambda i: (i == owner, weight[i], i))
        held[ub_owner].append(ub["file"])
        weight[ub_owner] += 2

    markup, scripts = _split_frontend([f for f in files["frontend"] if f not in fskel])
    backend_units = [("backend", f) for f in files["backend"] if f not in (ai.get("file"), ub.get("file"))]
    bundles = page_bundles(blueprint, n)
    if bundles:
        # An HTML/CSS-only site: each page and its own style file are one piece; the home page's style file stays
        # with index.html (the lead), next to the shared styles and the header/footer.
        home = bundles.pop(blueprint["pages"][0])
        if _area_for(members[owner], held[owner] + home, members, preferred) is None:
            raise AssignmentImpossible(f"skeleton owner {owner} cannot own {home}")
        held[owner] += home
        weight[owner] += len(home)
        markup_units = [("markup", *page) for page in bundles.values() if page]
        in_pages = set(home).union(*bundles.values())
        scripts = [f for f in scripts if f not in in_pages]     # SASS partials are not .html/.css
    else:
        markup_units = [("markup", f) for f in markup]
    unit_order = backend_units + [("js", f) for f in scripts] + markup_units
    unassigned = list(unit_order)

    def feasible(i: int, unit: tuple) -> bool:
        for unit_file in unit[1:]:
            # React + TypeScript code needs both courses (React alone or plain JavaScript is not enough).
            if react and is_react_code_file(unit_file) and not can_write_react(members[i]):
                return False
            # Express routes are .js, the same language as the frontend: a JavaScript-only member could formally
            # cover them but has never studied Express, so server .js files need the backend's own course (node).
            # (Python server files are already limited to Python-family areas by the extension check.)
            if (_is_backend_file(unit_file) and _ext(unit_file) == ".js"
                    and not any(_has_area(members[i], a) for a in family_areas)):
                return False
        return _area_for(members[i], held[i] + list(unit[1:]), members, preferred) is not None

    def give(i: int, unit: tuple) -> None:
        held[i] += unit[1:]
        weight[i] += len(unit) - 1 if unit[0] == "markup" else 2
        unassigned.remove(unit)

    # The React frontend skeleton (build config, entry, router) is one piece: the integrator when they can
    # write React + TypeScript, otherwise the strongest member who can.
    if fskel:
        def react_rank(i: int):
            lv = members[i].get("area_levels") or {}
            return (i == owner, min(LEVELS.get(lv.get(a, "Beginner"), 0) for a in ("react", "typescript")), -i)
        able = [i for i in range(n) if can_write_react(members[i])
                and _area_for(members[i], held[i] + fskel, members, preferred) is not None]
        if not able:
            raise AssignmentImpossible("nobody can own the React frontend skeleton")
        fs_owner = max(able, key=react_rank)
        held[fs_owner] += fskel
        weight[fs_owner] += 2

    # Pass 1: everybody gets a piece. The weakest members (fewest finished areas) choose first and
    # take the lightest pieces they can do; stronger members take backend / script pieces.
    def rank(i: int):
        return (len(_candidate_areas(members[i])), i)

    for i in sorted((i for i in range(n) if not held[i]), key=rank):
        markup_only = all(a == "html_css" for a in _candidate_areas(members[i]))
        kinds = ["markup", "js", "backend"] if markup_only else ["backend", "js", "markup"]
        able_units = [u for u in unassigned if u[0] in kinds and feasible(i, u)]
        # the piece the member still needs for the certificate first, then the usual kind order
        pick = min(able_units, key=lambda u: (-want_score(members[i], u[1], blueprint, _area_for(
            members[i], held[i] + list(u[1:]), members, preferred)), kinds.index(u[0]), unassigned.index(u)), default=None)
        if pick is None:
            raise AssignmentImpossible(f"member {i} cannot take any piece")
        give(i, pick)

    # Pass 2: the rest, heaviest kinds first, to whoever can do it and has the least so far.
    for unit in list(unassigned):
        able = [i for i in range(n) if feasible(i, unit)]
        if ai_owner is not None and unit[0] != "backend" and len(able) > 1:
            able = [i for i in able if i != ai_owner] or able   # keep the AI owner's task a backend task
        if not able:
            raise AssignmentImpossible(f"nobody can take {unit[1]}")
        # workload first; a wanted piece only breaks ties between equally loaded members
        def pass2_key(i: int):
            area = _area_for(members[i], held[i] + list(unit[1:]), members, preferred)
            return (weight[i], -want_score(members[i], unit[1], blueprint, area), -LEVELS.get(_level_in(members[i], area), 0), i)
        give(min(able, key=pass2_key), unit)

    # Endpoints: bots tie flows to handler files by name; web teams share them among the backend holders.
    holders = [i for i in range(n) if any(_is_backend_file(f) for f in held[i])]
    produces: list[list[str]] = [[] for _ in range(n)]
    groups = _endpoint_groups(blueprint)
    if blueprint.get("kind") == "bot":
        by_stem = {f.rsplit("/", 1)[-1].rsplit(".", 1)[0]: i for i in range(n) for f in held[i] if f.startswith("bot/handlers/")}
        for prefix, ids in groups.items():
            produces[by_stem.get(prefix, by_stem.get("start", owner))] += ids
    else:
        script_owner = {_page_stem(f): i for i in range(n) for f in _frontend_scripts(held[i], set(fskel))}
        if ai_owner is not None:
            produces[ai_owner] += groups.pop(ai["endpoint"].split(".", 1)[0], [])
        for prefix, ids in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            # the member who writes the page that calls these endpoints writes them too, when they can
            same_page = next((i for stem, i in script_owner.items()
                              if i in holders and (stem.startswith(prefix) or prefix.startswith(stem))), None)
            target = same_page if same_page is not None and len(produces[same_page]) <= min(
                len(produces[h]) for h in holders) + len(ids) else min(holders, key=lambda i: (len(produces[i]), i))
            produces[target] += ids

    # What each frontend script calls (a different task must produce it), and bot handlers waiting for the core.
    core_holder = next((i for i in range(n) if "bot/core/db.py" in held[i]), None)
    tasks = []
    for i in range(n):
        area = _area_for(members[i], held[i], members, preferred)
        scripts_here = _frontend_scripts(held[i], set(fskel))
        consumes: list[str] = []
        for f in scripts_here:
            stem = _page_stem(f)
            wanted = [e["id"] for e in blueprint["endpoints"]
                      if (e["id"].split(".", 1)[0].startswith(stem) or stem.startswith(e["id"].split(".", 1)[0]))
                      and e["id"] not in produces[i]]
            consumes += [e for e in (wanted or [x["id"] for x in blueprint["endpoints"] if x["id"] not in produces[i]])[:2]
                         if e not in consumes]
        depends = [core_holder] if (core_holder is not None and core_holder != i
                                    and any(f.startswith("bot/handlers/") for f in held[i])) else []
        tasks.append({
            "assign_to_member_index": i,
            "required_level": _level_in(members[i], area, blueprint.get("kind") == "static"),
            "interface_contract": {"files": list(held[i]), "produces": list(produces[i]),
                                   "consumes": consumes, "skill_area": area},
            "depends_on": depends,
            "estimated_hours": (static_hours(held[i]) if blueprint.get("kind") == "static"
                                else max(2, min(14, round(1.5 * len(held[i]) + 0.5 * len(produces[i]))))),
            "why": _why(members[i], held[i], blueprint, area),
        })
    return tasks


# --- the text the model still writes -----------------------------------------------------------------

def _describe_endpoint(e: dict, bot: bool) -> str:
    if bot:
        return f"{e['id']} ({e['method']} {e['path']}): kirish {e['request']!r} -> bot javobi {e['response']!r}"
    return f"{e['id']}: {e['method']} {e['path']} | so'rov: {e['request']!r} | javob: {e['response']!r}"


def build_text_prompt(theme_label: str, stack: dict, members: list[dict], blueprint: dict, skeleton: list[dict]) -> str:
    from app.services.team_project_planner import (
        MIN_ACCEPTANCE_CRITERIA, MIN_DESCRIPTION_LEN, _INJECTION_GUARD,
    )
    bot = blueprint.get("kind") == "bot"
    endpoints = {e["id"]: e for e in blueprint["endpoints"]}
    blocks = []
    for t in skeleton:
        i = t["assign_to_member_index"]
        c = t["interface_contract"]
        m = members[i]
        lines = [f"{i}. {m['full_name']} — daraja {t['required_level']}, soha {c['skill_area']}",
                 f"   Fayllar: {', '.join(c['files'])}"]
        if c["produces"]:
            lines.append("   Amalga oshiradi:\n" + "\n".join(f"     - {_describe_endpoint(endpoints[x], bot)}" for x in c["produces"]))
        if c["consumes"]:
            lines.append("   Foydalanadi (boshqa a'zo yozgan): " + ", ".join(c["consumes"]))
        if t["depends_on"]:
            lines.append(f"   Tayanadi: {t['depends_on']}-vazifa tayyor bo'lgach")
        if c["skill_area"] in ("html_css", "css_frameworks") and not bot:
            lines.append("   Faqat HTML/CSS: bu a'zoga JavaScript (fetch, localStorage, DOM, JS testlari, API'dan ma'lumot "
                         "olish) YOZILMAYDI — sahifa tuzilmasi va stili, skriptlar ulanadigan elementlarga id/class.")
        lines.append(f"   A'zo xulosasi: <student_input>{m['summary']}</student_input>")
        blocks.append("\n".join(lines))
    static = blueprint.get("kind") == "static"
    if bot:
        kind = f"{stack['label']} (frontendsiz Telegram bot)"
    elif static:
        kind = f"{stack['frontend']} (faqat frontend, backend yo'q — statik sayt)"
    else:
        kind = f"{stack['frontend']} (frontend) va {stack['backend']} (backend)"
    if is_react_blueprint(blueprint):
        tech_rule = (
            "- Frontend — React + TypeScript (Vite, react-router, oddiy CSS). Har sahifa `frontend/src/pages/*.tsx` dagi "
            "funksional komponent; props, state va API javoblari `frontend/src/types.ts` dagi interfeyslar bilan tiplanadi, "
            "`any` ishlatilmaydi; so'rovlar faqat `frontend/src/api.ts` orqali. Redux, Next.js va boshqa yangi kutubxona "
            "QO'SHMA.")
    else:
        tech_rule = ("- Faqat a'zoning xulosasida uchraydigan texnologiyalardan foydalan; yangi framework yoki kutubxona "
                     "(Redux, TypeScript va h.k.) QO'SHMA.")
    from app.services.team_project_planner import ai_rule, css_rule, static_rule, userbot_rule
    if static:
        tech_rule += "\n" + static_rule(blueprint)
    if blueprint.get("css_framework"):
        tech_rule += "\n" + css_rule(blueprint)
    elif not bot:
        tech_rule += "\n- CSS freymvork (Tailwind, Bootstrap, SASS) QO'SHMA: oddiy CSS bilan yoz."
    if blueprint.get("ai"):
        tech_rule += "\n" + ai_rule(blueprint)
    if blueprint.get("userbot"):
        tech_rule += "\n" + userbot_rule(blueprint)
    return f"""Sen tajribali dasturlash o'qituvchisisiz. {len(members)} nafar o'quvchidan iborat jamoa "{theme_label}" mavzusida, {kind} texnologiyalarida kichik, real loyiha quradi.

{_INJECTION_GUARD}

Loyiha shartnomasi va har bir a'zoning qismi (fayllar, endpoint/oqimlar, soha, daraja) TAYYOR va O'ZGARMAYDI. Sening vazifang — har bir qism uchun o'quvchiga tushunarli matn yozish.

QISMLAR (indeks — a'zo):
{chr(10).join(blocks)}

TALABLAR:
- `tasks` ro'yxatida har bir indeks uchun aynan bitta yozuv bo'lsin; `index` — yuqoridagi indeks. Fayl, endpoint, soha, daraja haqida hech narsa o'zgartirma va yangisini o'ylab topma.
- `description` — o'quvchi hech kimdan so'ramasdan ishni boshlay oladigan darajada aniq (kamida {MIN_DESCRIPTION_LEN} belgi, amalda 2-4 jumla): aynan shu qismdagi fayllar va endpoint/oqimlar nima qilishi kerakligini yoz.
- Qism darajasiga mos bo'lsin: Beginner uchun sodda, aniq qadamli ish; Advanced uchun murakkab mantiq (validatsiya, xatolarni boshqarish, holat).
{tech_rule}
- `acceptance_criteria` kamida {MIN_ACCEPTANCE_CRITERIA} ta ANIQ, tekshirib bo'ladigan band (masalan "Noto'g'ri parolda forma ustida xato xabari chiqadi" — "Yaxshi ishlaydi" emas).
- `title_ru`, `description_ru`, `acceptance_criteria_ru` — o'zbekcha matnning tabiiy, TO'LIQ ruscha varianti (har band uchun bitta rus bandi, bir xil tartibda). Bo'sh yoki o'zbekcha qoldirish TAQIQLANADI.
- `project_title` va `project_description` — loyihaning qisqa nomi va tavsifi (uzbekcha).

JAVOB FORMATI — faqat quyidagi JSON, boshqa hech narsa yozma:
{{
  "project_title": "...",
  "project_description": "...",
  "tasks": [
    {{
      "index": 0,
      "title": "Login sahifasi", "title_ru": "Страница входа",
      "description": "Foydalanuvchi nomi va parol maydonlari bo'lgan login formasi yasang. Muvaffaqiyatli kirishda /dashboard sahifasiga yo'naltiring, xato bo'lsa forma ustida qizil xato xabari chiqsin.",
      "description_ru": "Создайте форму входа с полями имени пользователя и пароля. При успешном входе перенаправляйте на страницу /dashboard, при ошибке показывайте красное сообщение об ошибке над формой.",
      "acceptance_criteria": ["To'g'ri login/parolda /dashboard'ga yo'naltiradi", "Noto'g'ri parolda forma ustida xato xabari chiqadi"],
      "acceptance_criteria_ru": ["При верном логине и пароле перенаправляет на /dashboard", "При неверном пароле над формой показывается сообщение об ошибке"]
    }}
  ]
}}
"""


_TEXT_FIELDS = ("title", "title_ru", "description", "description_ru", "acceptance_criteria", "acceptance_criteria_ru")


def merge_texts(skeleton: list[dict], parsed: dict | None) -> dict:
    """The fixed assignment plus the model's text, matched by `index` (or by position when the index is missing)."""
    if not isinstance(parsed, dict) or not isinstance(parsed.get("tasks"), list):
        raise ValueError("AI did not return a usable plan")
    by_index: dict[int, dict] = {}
    for pos, item in enumerate(parsed["tasks"]):
        if isinstance(item, dict):
            idx = item.get("index", item.get("assign_to_member_index", pos))
            if isinstance(idx, int) and idx not in by_index:
                by_index[idx] = item
    tasks = []
    for t in skeleton:
        text = by_index.get(t["assign_to_member_index"], {})
        merged = {**{k: text.get(k) for k in _TEXT_FIELDS}, **t}
        merged["interface_contract"] = dict(t["interface_contract"])
        why = merged.pop("why", None)
        if isinstance(why, dict) and (why.get("uz") or why.get("ru")):
            merged["interface_contract"]["why"] = why     # saved with the task; the teacher card shows it
        tasks.append(merged)
    return {
        "project_title": str(parsed.get("project_title") or "Jamoaviy loyiha")[:300],
        "project_description": str(parsed.get("project_description") or ""),
        "tasks": tasks,
    }


def build_text_repair_prompt(prompt: str, parsed: dict | None, errors: list[str]) -> str:
    import json
    shown = json.dumps(parsed, ensure_ascii=False)[:6000] if parsed else "(yo'q)"
    problems = "\n".join(f"- {e}" for e in errors[:15])
    return (f"{prompt}\n\nDIQQAT: avvalgi javobingizda quyidagi XATOLAR topildi:\n{problems}\n\n"
            f"Avvalgi javobingiz:\n{shown}\n\n"
            "Faqat matnni tuzating (fayl/endpoint/daraja o'zgarmaydi) va TO'LIQ JSONni qaytaring (faqat JSON).")


# --- the text code writes itself when the AI cannot (static sites only, see generate_plan_for_team) ----------

def _page_names(files: list[str]) -> list[str]:
    out = []
    for f in files:
        name = f.rsplit("/", 1)[-1]
        stem = name.rsplit(".", 1)[0].lstrip("_")
        if f in ("README.md", "frontend/css/styles.css"):
            continue
        if f == "frontend/index.html":
            stem = "index"
        if stem not in out:
            out.append(stem)
    return out


def fallback_texts(skeleton: list[dict], members: list[dict], blueprint: dict) -> dict:
    """A parsed-like answer (for merge_texts) written from the split alone: every task names its files and what
    to build in them, in uz and ru. Plain but valid, so the team gets a plan instead of staying `forming`."""
    html_only = bool(blueprint.get("html_only"))
    tasks = []
    for t in skeleton:
        c = t["interface_contract"]
        files = c["files"]
        pages = ", ".join(_page_names(files)) or "index"
        listed = ", ".join(files)
        lead = "frontend/index.html" in files
        scripts = any(f.endswith(".js") for f in files)
        if lead:
            title, title_ru = f"Sayt asosi va sahifalar: {pages}", f"Основа сайта и страницы: {pages}"
            uz = ("Sayt asosini yarating: frontend/index.html (bosh sahifa), umumiy header, navigatsiya va footer, "
                  "frontend/css/styles.css dagi umumiy ranglar va shriftlar, README.md da saytni ochish tartibi.")
            ru = ("Создайте основу сайта: frontend/index.html (главная страница), общий header, навигация и footer, "
                  "общие цвета и шрифты в frontend/css/styles.css, порядок открытия сайта в README.md.")
            crit = [("index.html brauzerda ochiladi, header va footer ko'rinadi",
                     "index.html открывается в браузере, видны header и footer"),
                    ("Navigatsiyadagi har bir havola tegishli sahifani ochadi",
                     "Каждая ссылка в навигации открывает нужную страницу")]
        elif scripts:
            title, title_ru = f"Sahifalar mantig'i: {pages}", f"Логика страниц: {pages}"
            uz = (f"Quyidagi fayllarda sahifalarning JavaScript mantig'ini yozing: {listed}. Ma'lumotlar localStorage'da "
                  "saqlanadi, umumiy yordamchi funksiyalar umumiy skriptda; xatolarda foydalanuvchiga xabar chiqsin.")
            ru = (f"Напишите JavaScript-логику страниц в файлах: {listed}. Данные хранятся в localStorage, общие "
                  "вспомогательные функции — в общем скрипте; при ошибках пользователь видит сообщение.")
            crit = [("Sahifa qayta yuklanganda saqlangan ma'lumotlar yo'qolmaydi",
                     "После перезагрузки страницы сохранённые данные не пропадают"),
                    ("Brauzer konsolida xato yo'q", "В консоли браузера нет ошибок")]
        else:
            title, title_ru = f"Sahifa tuzilmasi va stili: {pages}", f"Структура и стили страниц: {pages}"
            uz = (f"Quyidagi fayllarda sahifa tuzilmasi va stilini yarating: {listed}. Umumiy header va footer "
                  "bosh sahifadagidek bo'lsin, sarlavhalar, bo'limlar va rasmlar semantik teglar bilan yozilsin"
                  + ("." if html_only else ", skriptlar ulanadigan elementlarga aniq id/class qo'yilsin."))
            ru = (f"Создайте структуру и стили страниц в файлах: {listed}. Общие header и footer как на главной "
                  "странице, заголовки, разделы и изображения — семантическими тегами"
                  + ("." if html_only else ", у элементов для скриптов — понятные id/class."))
            crit = [("Sahifa brauzerda ochiladi va telefon ekranida ham buzilmaydi",
                     "Страница открывается в браузере и не ломается на экране телефона"),
                    ("Header, footer va navigatsiya boshqa sahifalardagidek",
                     "Header, footer и навигация такие же, как на других страницах")]
        tasks.append({"index": t["assign_to_member_index"], "title": title, "title_ru": title_ru,
                      "description": uz, "description_ru": ru,
                      "acceptance_criteria": [a for a, _ in crit], "acceptance_criteria_ru": [b for _, b in crit]})
    return {"project_title": "Jamoaviy sayt", "project_description": "Backendsiz statik sayt", "tasks": tasks}
