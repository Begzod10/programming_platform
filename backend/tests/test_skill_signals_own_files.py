"""Full Stack skill credit from the task's own contract files only (not the whole team repo)."""
from app.services.skill_signals import match_own_paths, own_snapshot


# ── Task 1.1: own-file matching ──────────────────────────────────────────────
def test_exact_suffix_and_basename_match():
    paths = ["backend/routes.py", "src/backend/models.py", "frontend/js/cart.js", "Dockerfile"]
    assert match_own_paths(paths, ["backend/routes.py", "backend/models.py", "cart.js"]) == [
        "backend/routes.py", "src/backend/models.py", "frontend/js/cart.js"]


def test_glob_entries_match_generated_names():
    paths = ["backend/alembic/versions/3f2a_init.py", "backend/tests/test_routes_auth.py", "backend/tests/test_models.py"]
    assert match_own_paths(paths, ["backend/alembic/versions/*.py", "backend/tests/test_routes*.py"]) == [
        "backend/alembic/versions/3f2a_init.py", "backend/tests/test_routes_auth.py"]


def test_basename_only_when_contract_entry_has_no_dir():
    assert match_own_paths(["other/models.py"], ["backend/models.py"]) == []


def test_normalisation_and_ignored_dirs():
    assert match_own_paths(["./Backend/App.py", ".github/workflows/ci.yml"],
                           [" backend/app.py ", ".github/workflows/*.yml"]) == [
        "./Backend/App.py", ".github/workflows/ci.yml"]
    assert match_own_paths(["frontend/node_modules/x/cart.js"], ["cart.js"]) == []
    assert match_own_paths(["a.py"], [None, "", 3]) == []


def test_own_snapshot_keeps_only_own_blocks_and_repo_paths():
    snap = {"all_paths": ["a/x.py", "b/y.py", "openapi.yaml"], "files_included": ["a/x.py", "b/y.py"],
            "content_text": "### a/x.py\n```\nX\n```\n\n### b/y.py\n```\nY\n```", "spec_text": "openapi: 3.0.0"}
    own = own_snapshot(snap, ["a/x.py"])
    assert own["all_paths"] == ["a/x.py"] and own["files_included"] == ["a/x.py"]
    assert "X" in own["content_text"] and "Y" not in own["content_text"]
    assert own["spec_text"] is None and own["repo_paths"] == snap["all_paths"]
    assert snap["files_included"] == ["a/x.py", "b/y.py"]          # the original is not mutated


def test_own_snapshot_keeps_spec_when_spec_file_is_own():
    snap = {"all_paths": ["a/x.py", "openapi.yaml"], "content_text": "", "spec_text": "openapi: 3.0.0"}
    assert own_snapshot(snap, ["openapi.yaml"])["spec_text"] == "openapi: 3.0.0"


def test_empty_contract_gives_empty_snapshot():
    own = own_snapshot({"all_paths": ["a.py"], "content_text": "### a.py\n```\nA\n```"}, [])
    assert own["all_paths"] == [] and own["content_text"] == ""


# ── Task 1.2: evaluate_skills in own-file mode ───────────────────────────────
from unittest.mock import AsyncMock, patch  # noqa: E402

from app.services import skill_signals as ss  # noqa: E402


def _confirm_all():
    """The AI confirms whatever it is asked (confirm_skills keeps only the tags it asked about)."""
    return AsyncMock(return_value=("raw", {"confirmed": list(ss.SKILL_TAGS) + ["auth"]}, "mock", 1))


def _blocks(files: dict) -> str:
    return "\n\n".join(f"### {p}\n```\n{body}\n```" for p, body in files.items())


def _snap(files: dict, extra_paths=(), ci=None, spec_text=None) -> dict:
    paths = list(files) + list(extra_paths)
    return {"exists": True, "all_paths": paths, "files_included": list(files),
            "content_text": _blocks(files), "ci_conclusion": ci, "spec_text": spec_text}


async def _evaluate(snap, own_files, **kw):
    with patch.object(ss, "call_chain", _confirm_all()):
        return await ss.evaluate_skills(snap, own_files=own_files, **kw)


async def test_own_mode_ignores_teammate_docker_and_tests():
    snap = _snap({"frontend/index.html": "<h1>Hi</h1>"},
                 ["Dockerfile", "backend/tests/test_api.py", ".github/workflows/ci.yml"], ci="success")
    r = await _evaluate(snap, ["frontend/index.html"])
    assert r["confirmed"] == []
    assert r["teammate_tags"] == ["ci_config", "docker", "tests"]
    assert r["own_files"] == ["frontend/index.html"]


async def test_own_mode_credits_owned_infra():
    snap = _snap({"backend/app.py": "print(1)"},
                 ["Dockerfile", "backend/tests/test_routes_auth.py", ".github/workflows/ci.yml"], ci="success")
    r = await _evaluate(snap, ["Dockerfile", ".github/workflows/*.yml", "backend/tests/test_routes*.py"])
    assert r["confirmed"] == ["ci", "docker", "tests"]
    assert r["teammate_tags"] == []


async def test_own_ci_needs_a_green_run():
    snap = _snap({"backend/app.py": "print(1)"}, [".github/workflows/ci.yml"], ci="failure")
    r = await _evaluate(snap, [".github/workflows/ci.yml"])
    assert "ci" not in r["confirmed"] and "ci_config" in r["detected"]


async def test_manifest_does_not_credit_ai_provider():
    snap = _snap({"backend/requirements.txt": "fastapi\ngroq==0.9", "backend/app.py": "print('no ai here')"})
    r = await _evaluate(snap, ["backend/requirements.txt", "backend/app.py"])
    assert "ai_groq" not in r["detected"] and "ai_groq" not in r["confirmed"]
    whole = await _evaluate(snap, None)                     # whole-repo mode still reads the manifest
    assert "ai_groq" in whole["detected"]


async def test_ai_provider_from_own_code():
    snap = _snap({"backend/ai_service.py": "from groq import Groq\nclient = Groq()",
                  "backend/requirements.txt": "groq==0.9"})
    r = await _evaluate(snap, ["backend/ai_service.py"])
    assert "ai_groq" in r["confirmed"]


async def test_teammate_ai_code_is_not_credited():
    snap = _snap({"backend/ai_service.py": "from groq import Groq", "backend/routes.py": "x = 1"})
    r = await _evaluate(snap, ["backend/routes.py"])
    assert "ai_groq" not in r["detected"] and "ai_groq" in r["teammate_tags"]


async def test_typescript_enabled_by_repo_tsconfig():
    snap = _snap({"frontend/src/pages/Cart.tsx": "export const Cart = () => <div/>;"}, ["frontend/tsconfig.json"])
    r = await _evaluate(snap, ["frontend/src/pages/Cart.tsx"])
    assert {"react", "typescript"} <= set(r["detected"])
    no_cfg = _snap({"frontend/src/pages/Cart.tsx": "export const Cart = () => <div/>;"})
    assert "typescript" not in (await _evaluate(no_cfg, ["frontend/src/pages/Cart.tsx"]))["detected"]


async def test_tailwind_needs_own_classes():
    plain = _snap({"frontend/src/Page.jsx": 'export default () => <div className="page">Hi</div>;'},
                  ["tailwind.config.js"])
    r = await _evaluate(plain, ["frontend/src/Page.jsx"])
    assert "css_tailwind" not in r["detected"]
    styled = _snap({"frontend/src/Page.jsx": 'export default () => <div className="flex p-4">Hi</div>;'},
                   ["tailwind.config.js"])
    r = await _evaluate(styled, ["frontend/src/Page.jsx"])
    assert "css_tailwind" in r["confirmed"]


async def test_tailwind_classes_without_tailwind_in_repo_do_not_count():
    snap = _snap({"frontend/src/Page.jsx": '<div className="flex p-4">Hi</div>'})
    assert "css_tailwind" not in (await _evaluate(snap, ["frontend/src/Page.jsx"]))["detected"]


async def test_bootstrap_needs_own_classes():
    link = '<link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css">'
    snap = _snap({"frontend/index.html": link + '<div class="main">x</div>',
                  "frontend/cart.html": '<div class="container"><div class="row"><div class="col-md-6">x</div></div></div>'})
    assert "css_bootstrap" not in (await _evaluate(snap, ["frontend/index.html"]))["detected"]
    assert "css_bootstrap" in (await _evaluate(snap, ["frontend/cart.html"]))["confirmed"]


async def test_bootstrap_in_package_json_alone_is_not_credited():
    snap = _snap({"frontend/package.json": '{"dependencies": {"bootstrap": "^5.3.0"}}',
                  "frontend/src/App.jsx": "export default () => null;"})
    r = await _evaluate(snap, ["frontend/package.json", "frontend/src/App.jsx"])
    assert "css_bootstrap" not in r["detected"]


_BP = {"endpoints": [{"id": "auth.register", "method": "POST", "path": "/api/auth/register"},
                     {"id": "auth.login", "method": "POST", "path": "/api/auth/login"}]}
_SPEC = "openapi: 3.0.0\npaths:\n  /api/auth/register:\n    post: {}\n"


async def test_openapi_checks_only_produced_endpoints():
    snap = _snap({"backend/routes.py": "x = 1"}, ["openapi.yaml"], spec_text=_SPEC)
    own = ["backend/routes.py", "openapi.yaml"]
    r = await _evaluate(snap, own, blueprint=_BP, produces=["auth.register"])
    assert "openapi" in r["confirmed"] and r["openapi_missing"] == []
    r = await _evaluate(snap, own, blueprint=_BP, produces=["auth.login"])
    assert "openapi" not in r["confirmed"] and r["openapi_missing"] == ["POST /api/auth/login"]
    r = await _evaluate(snap, own, blueprint=_BP, produces=[])
    assert "openapi" not in r["confirmed"]
    r = await _evaluate(snap, ["backend/routes.py"], blueprint=_BP, produces=["auth.register"])
    assert "openapi" not in r["confirmed"]                  # the spec file belongs to a teammate


async def test_empty_contract_gets_no_credit():
    snap = _snap({"backend/app.py": "from groq import Groq"}, ["Dockerfile"])
    r = await _evaluate(snap, [])
    assert r["detected"] == [] and r["confirmed"] == []


async def test_whole_repo_mode_unchanged():
    snap = {"exists": True, "files_included": ["backend/app.py"],
            "all_paths": ["backend/app.py", "backend/tests/test_app.py", "Dockerfile", ".github/workflows/ci.yml"],
            "content_text": "### backend/app.py\n```\nprint('hi')\n```", "ci_conclusion": "success"}
    r = await _evaluate(snap, None)
    assert r["detected"] == ["ci_config", "docker", "tests"]
    assert r["confirmed"] == ["ci", "docker", "tests"]
    assert "own_files" not in r and "teammate_tags" not in r
