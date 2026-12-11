"""PR 3: the deterministic split prefers giving each member a piece they still miss for the Full Stack
certificate (`wants`), without changing the team's technologies or anyone's allowed level."""
from app.services.team_project_assignment import assign_blueprint, want_score
from app.services.team_project_blueprints import add_ai_feature, add_css_framework, get_blueprint
from app.services.team_project_planner import validate_plan
from tests.test_team_project_assignment import member, with_text


def _files(task):
    return task["interface_contract"]["files"]


def _fullstack(i, wants=(), **extra):
    m = member(i, django="Advanced", python="Advanced", javascript="Advanced", html_css="Advanced", **extra)
    m["level"] = "Advanced"
    m["wants"] = sorted(wants)
    return m


def test_want_score_by_piece():
    bp = add_css_framework(get_blueprint("booking", "django"), [], tag="css_bootstrap")
    m = {"wants": ["family:django", "css_bootstrap", "db_design"], "level": "Advanced"}
    assert want_score(m, "backend/api/views.py", bp, "django") == 2
    assert want_score(m, "backend/api/models.py", bp, "django") == 3          # backend + the model file (db design)
    assert want_score(m, "frontend/js/booking_form.js", bp, "javascript") == 2    # the team's CSS framework
    assert want_score({"wants": ["css_tailwind"]}, "frontend/js/booking_form.js", bp, "javascript") == 0   # not this team's CSS
    assert want_score({"wants": ["family:flask"]}, "backend/api/views.py", bp, "django") == 0          # not this team's backend
    assert want_score({}, "backend/api/views.py", bp, "django") == 0


def test_react_code_scores_for_react_ts():
    bp = get_blueprint("booking", "react_fastapi")
    react_file = next(f for f in bp["files"]["frontend"] if f.endswith(".tsx"))
    assert want_score({"wants": ["react_ts"], "level": "Advanced"}, react_file, bp, "react") == 2
    assert want_score({"wants": ["react_ts", "frontend"], "level": "Advanced"}, react_file, bp, "react") == 4


def test_the_member_who_needs_django_gets_the_backend_and_the_one_who_needs_frontend_the_pages():
    bp = get_blueprint("booking", "django")
    lead = _fullstack(0)
    a = _fullstack(1, wants=["family:django"])
    b = _fullstack(2, wants=["frontend"])
    tasks = assign_blueprint(bp, [lead, a, b])
    assert validate_plan(with_text(tasks), [lead, a, b], require_level_match=True, blueprint=bp) == []
    # pass 2 balances workload first, so A may also get frontend leftovers; the backend still lands on A, not B
    assert any(f.startswith("backend/") for f in _files(tasks[1]))
    assert all(f.startswith("frontend/") for f in _files(tasks[2]))
    # swapped wants -> swapped pieces
    a2, b2 = _fullstack(1, wants=["frontend"]), _fullstack(2, wants=["family:django"])
    swapped = assign_blueprint(bp, [lead, a2, b2])
    assert any(f.startswith("backend/") for f in _files(swapped[2]))
    assert all(f.startswith("frontend/") for f in _files(swapped[1]))


def _spread(tasks, skip):
    counts = [len(_files(t)) for t in tasks if t["assign_to_member_index"] != skip]
    return max(counts) - min(counts)


def test_one_member_wanting_backend_gets_backend_without_unbalancing_the_team():
    """Pass 2 keeps workload first: wants only break ties, so one keen member does not take every leftover
    backend unit (fastapi: 4 backend units, 3 backend-capable members + a markup-only member)."""
    from app.services.team_project_planner import skeleton_owner_index
    bp = get_blueprint("booking", "fastapi")

    def team(keen_wants):
        ms = [_fullstack(i, wants=keen_wants if i == 2 else [], fastapi="Advanced") for i in range(3)]
        weak = member(3, html_css="Intermediate")
        weak["wants"] = []
        return ms + [weak]

    plain, keen = team([]), team(["backend", "family:fastapi"])
    owner = skeleton_owner_index(keen, bp)
    base, steered = assign_blueprint(bp, plain), assign_blueprint(bp, keen)
    backend = set(bp["files"]["backend"])
    keen_backend = [f for f in _files(steered[2]) if f in backend]
    assert keen_backend                                                     # steering still works
    assert len(keen_backend) <= 2                                           # but not every leftover backend unit
    assert any(f in backend for f in _files(steered[1]))
    assert _spread(steered, owner) <= _spread(base, owner)
    assert validate_plan(with_text(steered), keen, require_level_match=True, blueprint=bp) == []


def test_why_names_what_the_member_still_needs():
    bp = get_blueprint("booking", "django")
    tasks = assign_blueprint(bp, [_fullstack(0), _fullstack(1, wants=["family:django"]), _fullstack(2, wants=["frontend"])])
    assert tasks[1]["why"] == {"uz": "backend: Django kerak", "ru": "backend: нужен Django"}
    assert tasks[2]["why"] == {"uz": "frontend loyihasi kerak", "ru": "нужен frontend-проект"}
    assert tasks[0]["why"] == {"uz": "", "ru": ""}


def test_why_lists_css_and_db_design():
    bp = add_css_framework(get_blueprint("booking", "django"), [], tag="css_tailwind")
    tasks = assign_blueprint(bp, [_fullstack(0), _fullstack(1, wants=["db_design", "backend"]),
                                  _fullstack(2, wants=["css_tailwind"])])
    assert tasks[1]["why"]["uz"] == "backend loyihasi kerak; ma'lumotlar bazasi dizayni kerak"
    assert tasks[1]["why"]["ru"] == "нужен backend-проект; нужен дизайн базы данных"
    assert tasks[2]["why"] == {"uz": "frontend: Tailwind kerak", "ru": "frontend: нужен Tailwind"}


def test_a_beginner_never_gets_work_it_could_not_take_before():
    bp = get_blueprint("booking", "django")
    weak = member(2, html_css="Intermediate")
    weak["wants"] = ["backend", "family:django", "db_design"]
    members = [_fullstack(0), _fullstack(1), weak]
    tasks = assign_blueprint(bp, members)
    assert all(f.endswith((".html", ".css")) for f in _files(tasks[2]))
    assert tasks[2]["required_level"] == "Intermediate"
    assert validate_plan(with_text(tasks), members, require_level_match=True, blueprint=bp) == []
    assert tasks[2]["why"] == {"uz": "", "ru": ""}


def test_without_wants_the_split_is_unchanged():
    bp = get_blueprint("booking", "django")
    plain = [_fullstack(i) for i in range(3)]
    for m in plain:
        del m["wants"]
    empty = [_fullstack(i) for i in range(3)]
    strip = lambda ts: [{k: v for k, v in t.items() if k != "why"} for t in ts]  # noqa: E731
    assert strip(assign_blueprint(bp, plain)) == strip(assign_blueprint(bp, empty))


def test_the_ai_piece_prefers_the_member_who_needs_that_provider():
    members = [_fullstack(0), _fullstack(1), _fullstack(2)]
    bp = add_ai_feature(get_blueprint("booking", "django"), members)
    tag, label = bp["ai"]["tag"], bp["ai"]["provider_label"]
    members[2]["wants"] = [tag]
    tasks = assign_blueprint(bp, members)
    assert bp["ai"]["file"] in _files(tasks[2])
    assert tasks[2]["why"] == {"uz": f"AI: {label} kerak", "ru": f"AI: нужен {label}"}
    assert validate_plan(with_text(tasks), members, require_level_match=True, blueprint=bp) == []


# --- final review fixes: `why` matches the task's area (I1), credit needs Advanced (I2) ---------------------

def test_why_matches_the_final_area_frontend_wanted_but_backend_area():
    """Member 0 (integrator) wants frontend but ends with a Django task (tie -> backend family): no frontend reason."""
    bp = get_blueprint("booking", "django")
    tasks = assign_blueprint(bp, [_fullstack(0, wants=["frontend"]), _fullstack(1)])
    assert tasks[0]["interface_contract"]["skill_area"] == "django"
    assert tasks[0]["why"] == {"uz": "", "ru": ""}


def test_why_matches_the_final_area_backend_wanted_but_frontend_area():
    bp = get_blueprint("booking", "flask")
    members = [_fullstack(i, wants=["family:flask"] if i == 0 else [], flask="Advanced") for i in range(3)]
    tasks = assign_blueprint(bp, members)
    assert tasks[0]["interface_contract"]["skill_area"] == "javascript"
    assert tasks[0]["why"] == {"uz": "", "ru": ""}


def test_why_keeps_only_the_tokens_of_the_final_layer():
    from app.services.team_project_assignment import _why
    bp = add_css_framework(get_blueprint("booking", "django"), [], tag="css_tailwind")
    m = _fullstack(0, wants=["frontend", "css_tailwind", "family:django", "db_design"])
    files = ["backend/api/models.py", "frontend/js/booking_form.js"]
    assert _why(m, files, bp, "django") == {"uz": "backend: Django kerak; ma'lumotlar bazasi dizayni kerak",
                                            "ru": "backend: нужен Django; нужен дизайн базы данных"}
    assert _why(m, files, bp, "javascript") == {"uz": "frontend: Tailwind kerak", "ru": "frontend: нужен Tailwind"}


def test_want_score_counts_full_only_at_advanced():
    bp = get_blueprint("booking", "django")
    adv = {"wants": ["family:django", "db_design"], "level": "Advanced"}
    mid = {"wants": ["family:django", "db_design"], "level": "Intermediate"}
    assert want_score(adv, "backend/api/views.py", bp, "django") == 2
    assert want_score(mid, "backend/api/views.py", bp, "django") == 1
    assert want_score(adv, "backend/api/models.py", bp, "django") == 3
    assert want_score(mid, "backend/api/models.py", bp, "django") == 2


def test_the_advanced_member_gets_the_wanted_backend_before_an_intermediate_one():
    """Both want Django and both can write it; only the Advanced one can earn certificate credit with it.
    The Intermediate member (who chooses first) also wants frontend at Advanced, so takes the page instead."""
    bp = get_blueprint("booking", "django")
    lead = _fullstack(0)
    mid = _fullstack(1, wants=["family:django", "frontend"])
    mid["area_levels"]["django"] = "Intermediate"
    adv = _fullstack(2, wants=["family:django"])
    members = [lead, mid, adv]
    tasks = assign_blueprint(bp, members)
    backend = set(bp["files"]["backend"])
    # each member's first file is its pass-1 pick (pass 2 may still hand out leftovers by workload)
    assert _files(tasks[1])[0] not in backend
    assert _files(tasks[2])[0] in backend
    assert validate_plan(with_text(tasks), members, require_level_match=True, blueprint=bp) == []


def test_an_intermediate_task_has_no_why():
    bp = get_blueprint("booking", "django")
    mid = _fullstack(1, wants=["family:django", "backend"])
    mid["area_levels"]["django"] = "Intermediate"
    mid["area_levels"]["javascript"] = "Beginner"
    members = [_fullstack(0), mid, _fullstack(2)]
    tasks = assign_blueprint(bp, members)
    assert tasks[1]["interface_contract"]["skill_area"] == "django"
    assert tasks[1]["required_level"] == "Intermediate"
    assert tasks[1]["why"] == {"uz": "", "ru": ""}
