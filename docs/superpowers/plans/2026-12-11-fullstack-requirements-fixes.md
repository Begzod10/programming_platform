# Full Stack requirements fixes — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Full Stack certificate requirement is met only by code the student owned in their own approved task, a teammate cannot block it, task splitting steers students toward what they still miss, and the roadmap shows every prerequisite.

**Architecture:** Four PRs into `server`, each shippable alone. PR 1 adds own-file skill evaluation (`skill_signals`) and assigns infra files (tests, migrations, Docker+CI, OpenAPI, SCSS) to tasks in `augment_plan`. PR 2 replaces "final Approved" with "team closed" in `_qualifying`. PR 3 feeds each member's certificate gaps into the deterministic split. PR 4 adds a «Kerakli kurslar» roadmap row and automatic git checks.

**Tech Stack:** FastAPI + async SQLAlchemy, pytest (pytest-asyncio), React (CRA) + Jest/RTL.

**Spec:** `docs/superpowers/specs/2026-12-11-fullstack-requirements-fixes-design.md` (read it with this plan; its "Calls I made" section is binding).

## Global Constraints

- Base: current `origin/server` (capstone #30–#32 and hotfix #33 merged). One branch per PR, each cut from `server` **after** the previous PR is merged (no stacking).
- Prod deploy runs no alembic. New tables via `create_all`. A new column on an existing table goes into the `ALTER TABLE … ADD COLUMN IF NOT EXISTS` list in `backend/app/db/database.py` (`_reconcile_indexes`), with a test like `tests/test_team_project_spec_column_reconcile.py`.
- Every student/teacher-facing string in UZ and RU.
- The solo capstone (`fullstack_capstone.py`) keeps whole-repo `evaluate_skills` (no `own_files`).
- Level rules stay: a task's `required_level` is the member's level in that area; the certificate counts only `Advanced`, score ≥ 85.
- No AI calls in the re-score script.
- TDD; never merge (main session merges on «merge qil»); stage only named files; never force-push; never read `.env`.
- Backend tests: `cd backend && rm -f test.db && /tmp/ppvenv311/bin/python -m pytest` (≈10 min, background, never two at once). Single file: `/tmp/ppvenv311/bin/python -m pytest tests/<file> -q`. Frontend: `cd frontend && CI=true npx react-scripts test --watchAll=false`.

## Review Focus

1. **A task whose contract has no `files`** (legacy free-form plan, manual plan) — must get no credit, not crash; `own_snapshot` with `[]` returns an empty snapshot. Test in PR1 Task 1.
2. **Repo-level manifests owned by the skeleton owner** (`requirements.txt` with `groq`, `package.json` with `bootstrap`) — must not credit an AI provider or CSS framework to the skeleton owner. Test in PR1 Task 2.
3. **The submission is byte-capped and the student's own files fall outside the cap** — own files must be fetched first (`prefer=`). Test in PR1 Task 4.
4. **A team closed by deadline while a task is still `submitted`** — only already-approved tasks count; a later approval still counts (status is read at compute time). Test in PR2 Task 2.
5. **Re-score when GitHub is unreachable or the ZIP is gone** — old tags kept, `rescore: "fetch_failed"` stored, nothing dropped. Test in PR1 Task 5.

---

# PR 1 — skill credit from own files only

Branch: `claude/fullstack-own-file-skills` from `origin/server`.

### Task 1.1: Own-file matching in `skill_signals`

**Files:**
- Modify: `backend/app/services/skill_signals.py`
- Test: `backend/tests/test_skill_signals_own_files.py` (new)

**Interfaces:**
- Produces:
  - `match_own_paths(paths: list[str], contract_files: list[str]) -> list[str]` — a path is own when, after normalising (`strip`, `lstrip("./")`, lower-case), it equals a contract entry, one ends with `"/" + other`, or basenames are equal **and** the contract entry has no directory part; a contract entry containing `*` is an `fnmatch` glob against the normalised path. Paths matching `_IGNORED` never match.
  - `own_snapshot(snapshot: dict, contract_files: list[str]) -> dict` — a copy with `all_paths` and `files_included` limited to own paths, `content_text` limited to the `### <path>` blocks of own paths (`_BLOCK_RE` from task review: `^### (.+?)\n```\n(.*?)\n````), `spec_text` kept only if an own path `is_spec_path`, and a new key `repo_paths` = the original full path list (for config that *enables* a tag).

- [ ] **Step 1: Write failing tests**

```python
from app.services.skill_signals import match_own_paths, own_snapshot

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

def test_own_snapshot_keeps_only_own_blocks_and_repo_paths():
    snap = {"all_paths": ["a/x.py", "b/y.py", "openapi.yaml"], "files_included": ["a/x.py", "b/y.py"],
            "content_text": "### a/x.py\n```\nX\n```\n\n### b/y.py\n```\nY\n```", "spec_text": "openapi: 3.0.0"}
    own = own_snapshot(snap, ["a/x.py"])
    assert own["all_paths"] == ["a/x.py"] and own["files_included"] == ["a/x.py"]
    assert "X" in own["content_text"] and "Y" not in own["content_text"]
    assert own["spec_text"] is None and own["repo_paths"] == snap["all_paths"]

def test_empty_contract_gives_empty_snapshot():
    own = own_snapshot({"all_paths": ["a.py"], "content_text": "### a.py\n```\nA\n```"}, [])
    assert own["all_paths"] == [] and own["content_text"] == ""
```

- [ ] **Step 2: Run** `/tmp/ppvenv311/bin/python -m pytest tests/test_skill_signals_own_files.py -q` — Expected: FAIL (ImportError).
- [ ] **Step 3: Implement** both functions in `skill_signals.py` (move `_BLOCK_RE` here and import it in `team_project_task_review.py`).
- [ ] **Step 4: Run** the same test — Expected: PASS.
- [ ] **Step 5: Commit** `git add backend/app/services/skill_signals.py backend/app/services/team_project_task_review.py backend/tests/test_skill_signals_own_files.py && git commit -m "feat(skills): own-file matching for task contracts"`

### Task 1.2: `evaluate_skills` own-file mode

**Files:**
- Modify: `backend/app/services/skill_signals.py`
- Modify: `backend/app/services/openapi_check.py` (only if a helper is needed; prefer building the subset blueprint in `skill_signals`)
- Test: `backend/tests/test_skill_signals_own_files.py`

**Interfaces:**
- Consumes: `own_snapshot`, `match_own_paths` (Task 1.1).
- Produces: `async evaluate_skills(snapshot: dict, source: str = "review", blueprint: Optional[dict] = None, *, own_files: Optional[list[str]] = None, produces: Optional[list[str]] = None) -> dict`. `own_files is None` → today's whole-repo behaviour (capstone). Otherwise:
  - detection and the AI-confirm prompt run on `own_snapshot(snapshot, own_files)`;
  - `typescript`: own `.ts/.tsx` + a `tsconfig*.json` anywhere in `repo_paths`;
  - `css_tailwind`: enabled by `tailwind.config.*` in `repo_paths` **or** `tailwindcss`/`cdn.tailwindcss.com` anywhere in the full `content_text`; evidence = own content matching `_TAILWIND_USE` (`class(Name)?=` containing a utility such as `flex|grid|p[xy]?-\d|m[xy]?-\d|text-(xs|sm|lg|xl|\dxl)|bg-[a-z]+-\d{2,3}|rounded`) or `@tailwind`;
  - `css_bootstrap`: enabled by the current `_CSS_CONTENT["css_bootstrap"]` rule on the full content; evidence = own content matching `_BOOTSTRAP_USE` (`class(Name)?=` containing `container|row|col(-\w+)?-\d+|btn btn-|navbar|card-body`);
  - `css_sass`: own `.scss/.sass` path (unchanged rule, own paths);
  - AI providers: own content only, excluding manifest blocks (`_MANIFEST = (^|/)(requirements[\w.-]*\.txt|package(-lock)?\.json|pyproject\.toml|Pipfile(\.lock)?)$`); the `_dep` patterns are not used in own mode;
  - `ci`: only if an own path matches `ci_config` and `ci_conclusion == "success"`;
  - `openapi`: only if an own path `is_spec_path`, `produces` is non-empty and `check_spec(spec_text, {**blueprint, "endpoints": [e for e in blueprint["endpoints"] if e["id"] in produces]})["ok"]`;
  - result dict gains `"own_files": own_files` and `"teammate_tags": sorted(whole_repo_detected - own_detected)` (used later as the "file belongs to a teammate" reason).

- [ ] **Step 1: Write failing tests** (mock `skill_signals.call_chain` to confirm whatever it is asked, like `test_team_project_task_review_skills.py`):
  - `test_own_mode_ignores_teammate_docker_and_tests` — repo has `Dockerfile`, `backend/tests/test_api.py`, `.github/workflows/ci.yml` (ci success); own files `["frontend/index.html"]` → `confirmed == []`, `teammate_tags == ["ci_config", "docker", "tests"]`.
  - `test_own_mode_credits_owned_infra` — own files `["Dockerfile", ".github/workflows/*.yml", "backend/tests/test_routes*.py"]` → `confirmed == ["ci", "docker", "tests"]`.
  - `test_manifest_does_not_credit_ai_provider` — own files `["backend/requirements.txt", "backend/app.py"]`, requirements block `groq==0.9`, app.py block without groq → no `ai_groq`.
  - `test_ai_provider_from_own_code` — own `backend/ai_service.py` block `from groq import Groq` → `ai_groq` confirmed.
  - `test_typescript_enabled_by_repo_tsconfig` — repo `frontend/tsconfig.json`, own `frontend/src/pages/Cart.tsx` → `react`, `typescript` detected.
  - `test_tailwind_needs_own_classes` — repo `tailwind.config.js`; own page without utility classes → no `css_tailwind`; own page with `className="flex p-4"` → `css_tailwind`.
  - `test_openapi_checks_only_produced_endpoints` — spec covers `auth.register` only; own files include `openapi.yaml`; `produces=["auth.register"]` → `openapi` confirmed; `produces=["auth.login"]` → not.
  - `test_whole_repo_mode_unchanged` — `own_files=None` gives the same result as before (reuse the existing `test_review_stores_confirmed_skills` snapshot: `detected == ["ci_config", "docker", "tests"]`).
- [ ] **Step 2: Run** the file — Expected: FAIL.
- [ ] **Step 3: Implement** in `evaluate_skills` / `detect_skill_signals` (add an `own: bool` flag or a separate `_detect_own(own_snap, full_snap)`; keep `detect_skill_signals(paths, content)` signature for existing callers).
- [ ] **Step 4: Run** the file plus `tests/test_skill_signals.py tests/test_fullstack_capstone_checks.py` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(skills): evaluate skills from the task's own files only`.

### Task 1.3: Planner assigns infra files to tasks

**Files:**
- Modify: `backend/app/services/team_project_planner.py` (`_augment_fullstack`, `augment_plan`, `generate_plan_for_team`)
- Modify: `backend/app/services/fullstack_certificate.py` (new helper)
- Test: `backend/tests/test_fullstack_infra_ownership.py` (new); update `tests/test_fullstack_phase2b_planner.py` where it asserts the owner holds `openapi.yaml`.

**Interfaces:**
- Produces:
  - `INFRA_DOCKER_CI = ("Dockerfile", "docker-compose.yml", ".github/workflows/*.yml")` (replaces `_SKELETON_EXTRA_FILES`; update `_CI_CRITERIA` text to name `.github/workflows/ci.yml` as before).
  - `test_files_for(blueprint: dict, files: list[str]) -> list[str]` — one glob per task, from the stem of the task's first backend code file (`backend/…` `.py/.js`, not skeleton):
    `flask|fastapi → backend/tests/test_<stem>*.py`, `django → backend/api/tests/test_<stem>*.py`, `express → backend/tests/<stem>*.test.js`, bot (`kind == "bot"`) → `bot/tests/test_<stem>*.py`. Stem = file basename without extension; for `index.js` use the parent dir (`routes`, `controllers`).
  - `migration_files_for(blueprint: dict, files: list[str]) -> list[str]` — only for the task owning the model file: `flask → backend/migrations/versions/*.py`, `fastapi → backend/alembic/versions/*.py`, `django → backend/api/migrations/*.py`, `express → backend/migrations/*.js` (owner of `backend/controllers/index.js`). Bots: none.
  - `scss_files_for(blueprint: dict, files: list[str]) -> list[str]` — only when `blueprint["css_framework"]["tag"] == "css_sass"`: vanilla `frontend/scss/_<stem>.scss` per own `frontend/js/<stem>.js`; React `frontend/src/styles/<Page>.scss` per own `frontend/src/pages/<Page>.tsx`.
  - `docker_ci_owner_index(plan_tasks: list[dict], members_summary: list[dict], blueprint: dict) -> int` — the member index whose task is `Advanced`, whose `members_summary[i]["docker_ci_done"]` is false, and who is Advanced in a backend area of the blueprint (`_BACKEND_AREAS[family]`); ties → not the skeleton owner first, then lowest index; none → `skeleton_owner_index(...)`.
  - `async docker_ci_done_by_student(db, student_ids: list[int]) -> set[int]` in `fullstack_certificate.py` — ids whose `docker_ci` requirement check is done (reuse `_skill_check("docker", "ci")`).
  - `augment_plan` (unchanged signature) now: Docker+CI files + `_DOCKER_CRITERIA` + `_CI_CRITERIA` go to `docker_ci_owner_index`; each Advanced backend task with `produces` gets `openapi.yaml` and a per-task criterion `("openapi.yaml shu vazifaning endpointlarini (method + path, so'rov va javob shakli) tavsiflaydi", "openapi.yaml описывает эндпоинты этой задачи (method + path, формы запроса и ответа)")`; tests/migration/scss globs are appended to `interface_contract.files` next to the existing tests/migration criteria. `force` (teacher spec) keeps working: `force.docker_ci` on a non-Advanced plan still gives the Docker+CI group to the skeleton owner.
  - `generate_plan_for_team` sets `members_summary[i]["docker_ci_done"]` from `docker_ci_done_by_student` before `augment_plan`.

- [ ] **Step 1: Write failing tests** (pure functions on `get_blueprint(...)` + a hand-built `members_summary`, like `tests/test_team_project_assignment.py`):
  - `test_each_advanced_backend_task_owns_its_tests` — fastapi blueprint, two Advanced backend tasks owning `backend/routes.py` and `backend/models.py` → their files contain `backend/tests/test_routes*.py` and `backend/tests/test_models*.py`.
  - `test_model_owner_owns_migrations_per_family` — parametrize `flask/fastapi/django/express` → expected glob above.
  - `test_docker_ci_goes_to_member_who_lacks_it` — lead `docker_ci_done=True`, Advanced backend member `False` → member owns the three Docker+CI entries; lead owns none.
  - `test_docker_ci_falls_back_to_skeleton_owner` — nobody qualifies → skeleton owner.
  - `test_openapi_in_every_advanced_backend_task_with_produces`.
  - `test_scss_partials_only_for_sass_teams`.
  - `test_augment_is_idempotent` — calling `augment_plan` twice adds no duplicate files or criteria.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** the helpers and the `augment_plan` changes; `docker_ci_done_by_student` + the call in `generate_plan_for_team`.
- [ ] **Step 4: Run** the new file + `tests/test_fullstack_phase2b_planner.py tests/test_team_project_planner_validation.py tests/test_team_project_assignment.py tests/test_fullstack_react_stack.py tests/test_fullstack_ai_userbot.py` — Expected: PASS (fix assertions that pinned the old owner-gets-everything rule).
- [ ] **Step 5: Commit** `feat(team-planner): tasks own their tests, migrations, OpenAPI; Docker+CI rotates`.

### Task 1.4: Review uses own files; own files fetched first; missing-file note

**Files:**
- Modify: `backend/app/services/team_project_task_review.py` (`_review`)
- Modify: `backend/app/services/github_repo_service.py` (`fetch_github_snapshot`, `fetch_zip_snapshot`, `_select_paths`)
- Test: `backend/tests/test_team_project_task_review_skills.py` (update + add), `backend/tests/test_github_snapshot_prefer.py` (new)

**Interfaces:**
- Consumes: `evaluate_skills(..., own_files=, produces=)`, `match_own_paths`.
- Produces:
  - `fetch_github_snapshot(github_url, *, capstone=False, prefer: Optional[list[str]] = None)` and `fetch_zip_snapshot(project_files_url, *, capstone=False, prefer=None)` — paths matching `match_own_paths(paths, prefer)` are selected first (before priority order), still within `max_files`/byte cap.
  - `missing_contract_files(contract_files: list[str], paths: list[str]) -> list[str]` in `team_project_task_review.py` — non-glob contract entries with no match.
  - `_review` passes `prefer=contract["files"]`, calls `evaluate_skills(snapshot, blueprint=blueprint, own_files=contract.get("files") or [], produces=contract.get("produces") or [])`, and appends to `warnings`/`warnings_ru` one line per missing file (max 5): UZ «Vazifangizdagi `{f}` fayli topilmadi — u ko'nikma sifatida hisoblanmaydi.», RU «Файл `{f}` из вашей задачи не найден — он не засчитывается как навык.». Never changes score/approval.
- [ ] **Step 1: Write failing tests**
  - Update `test_review_stores_confirmed_skills`: the `submitted_task` contract gets `files: ["backend/app.py", "backend/tests/test_app*.py", "Dockerfile", ".github/workflows/*.yml"]` → expectations unchanged; add `test_review_does_not_credit_teammate_files` (contract `["backend/app.py"]` → `confirmed == []`, `teammate_tags` contains `docker`).
  - `test_review_warns_about_missing_contract_file` — contract `["backend/app.py", "backend/routes.py"]`, snapshot lacks routes → warning mentions `backend/routes.py` in both languages; status still decided by AI.
  - `test_select_paths_prefers_own_files` — 40 low-priority paths + own file `deep/dir/own.js`, `max_files=5` → own file selected.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `tests/test_team_project_task_review_skills.py tests/test_team_project_task_review_timeout.py tests/test_team_task_review_async.py tests/test_github_snapshot_prefer.py` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(task-review): credit skills from the task's own files; warn on missing contract files`.

### Task 1.5: Re-score script for finished tasks

**Files:**
- Create: `backend/app/services/skill_rescore.py`, `backend/scripts/rescore_task_skills.py`
- Test: `backend/tests/test_skill_rescore.py`

**Interfaces:**
- Consumes: `own_snapshot`, `detect_skill_signals`, `match_own_paths`.
- Produces:
  - `rescore_skills(old: dict, snapshot: Optional[dict], contract: dict, blueprint: Optional[dict]) -> dict` (pure, no AI) — `snapshot is None` → `{**old, "rescore": "fetch_failed"}`. Else new `confirmed` = old `confirmed` ∩ own evidence (own detection; `ci` needs own `ci_config`; `openapi` needs own spec + produced endpoints covered). Every removed tag goes to `dropped[tag]` = `"teammate_file"` if whole-repo detection found it, else `"no_own_evidence"`. Adds `"rescore": "ok"`, `"own_files"`.
  - `async rescore_tasks(db, *, apply: bool, team_id: Optional[int] = None, limit: Optional[int] = None, pause_s: float = 1.0) -> list[dict]` — approved tasks with non-null `skills_json`; fetch with `prefer=` (GitHub URL or ZIP); one fetch per task, `asyncio.sleep(pause_s)` between GitHub fetches; writes only when `apply`. Returns `[{"task_id", "before", "after", "dropped"}]`.
  - CLI: `python -m scripts.rescore_task_skills [--apply] [--team-id N] [--limit N]` (dry run prints the table).
- [ ] **Step 1: Write failing tests:** `test_drops_teammate_tags_with_reason`, `test_keeps_owned_tags`, `test_never_adds_tags` (own detection finds `react` that was never confirmed → not added), `test_fetch_failure_keeps_old_tags`, `test_dry_run_writes_nothing` (db, `rescore_tasks(apply=False)` leaves `skills_json` unchanged; patch the fetch functions).
- [ ] **Step 2–4:** run → FAIL, implement, run → PASS.
- [ ] **Step 5: Commit** `feat(skills): dry-run re-score of finished tasks under the own-file rule`.

### Task 1.6: Roadmap shows why a tag was dropped

**Files:**
- Modify: `backend/app/services/fullstack_certificate.py` (`RequirementResult`, `_skill_check`, `_all_skills_check`, `_check_react_ts`, `compute_requirements`)
- Modify: `backend/app/schemas/fullstack.py` (`RequirementOut.dropped: list[Any] = []`)
- Modify: `frontend/src/components/fullstack/FullStackRoadmap.js`
- Test: `backend/tests/test_fullstack_certificate_requirements.py`, `frontend/src/__tests__/FullStackRoadmap.test.js`

**Interfaces:**
- Produces: `RequirementResult.dropped: list = []` — for a requirement that is not done, `[{"tag", "reason", "task_title", "project_title"}]` from qualifying tasks whose `skills_json["dropped"]` holds a needed tag (or the `teammate_tags` of a review under the new rule, reason `"teammate_file"`). `compute_requirements` emits `"dropped"`.
- Frontend: under a not-done requirement, one muted line per entry: reason `teammate_file` → UZ «{task_title}: {tag} fayli jamoadoshingizniki — o'z vazifangizda yozing», RU «{task_title}: файл {tag} принадлежит товарищу — напишите его в своей задаче»; `no_own_evidence` → UZ «{task_title}: {tag} o'z fayllaringizda topilmadi», RU «{task_title}: {tag} — не найдено в ваших файлах».
- [ ] **Step 1: Write failing tests:** backend `test_tests_requirement_lists_dropped_reason` (make_team task with `skills_json = {"confirmed": [], "dropped": {"tests": "teammate_file"}}` → requirement `tests` has `dropped[0]["reason"] == "teammate_file"`); frontend test renders the UZ line.
- [ ] **Step 2–4:** FAIL → implement → PASS (`tests/test_fullstack_certificate_requirements.py tests/test_fullstack_me_stats.py` and the roadmap Jest file).
- [ ] **Step 5: Commit** `feat(fullstack): roadmap explains dropped skill credit`.

### Task 1.7: Verify and open PR 1

- [ ] Full backend suite in background; frontend suite. Expected: all green.
- [ ] Prod dry run (read-only): `ssh gennis` → `cd /home/student_platform/backend && venv/bin/python -m scripts.rescore_task_skills --limit 20` — only if the script is deployed; otherwise run after merge. Paste the counts (not code) in the PR.
- [ ] Push the branch, open PR into `server` with the summary + test plan; bind it (`get_status`/`bind_pr`); report CI. Do not merge.

---

# PR 2 — own approved task counts once the team is closed

Branch: `claude/fullstack-team-closed` from `server` after PR 1 merges.

### Task 2.1: `closed_at` on teams + reconcile

**Files:** Modify `backend/app/models/team_project.py` (`TeamProjectTeam.closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)`), `backend/app/db/database.py` (add `ALTER TABLE team_project_teams ADD COLUMN IF NOT EXISTS closed_at TIMESTAMP WITH TIME ZONE` next to `unmet_lessons_json`); Test: `backend/tests/test_team_closed_at_reconcile.py` (copy the `_RecordingConn` pattern).
- [ ] Failing test asserting that exact SQL string → run FAIL → implement → PASS → commit `feat(team-projects): closed_at column on teams`.

### Task 2.2: `_qualifying` uses "team closed"

**Files:** Modify `backend/app/services/fullstack_certificate.py`; Test: `backend/tests/test_fullstack_team_closed.py`; extend `tests/fullstack_helpers.make_team` with `final_status=None` (no final project), `closed_at=None`, `task deadline_at`.

**Interfaces:**
- Produces:
  - `team_deadline(team, task_deadlines: list[datetime], deadline_days: int) -> Optional[datetime]` — `max(task_deadlines)` if any, else `(team.plan_generated_at or team.created_at) + timedelta(days=deadline_days)`.
  - `is_team_closed(team, deadline: Optional[datetime], now: datetime) -> bool` — `team.status in (submitted, reviewed)` or `team.closed_at is not None` or `deadline is not None and deadline <= now` (compare via `_naive_utc`-style normalisation).
  - `_qualifying(db, student_id, layer=None)` — outer-joins `Project` (final optional), keeps task approved / Advanced / ≥85, loads each team's `max(TeamProjectTask.deadline_at)` and `TeamProject.deadline_days` in one grouped query, filters with `is_team_closed`. Return shape unchanged: `[(task, team, project_or_None)]`. `_evidence` already tolerates `project=None`.
  - `_check_integrator` unchanged (final Approved, grade A, reviewed).
- [ ] **Failing tests:** `test_task_counts_when_final_submitted_but_rejected`, `test_task_counts_after_deadline_without_final`, `test_task_counts_when_teacher_closed`, `test_task_not_counted_while_team_open`, `test_integrator_still_needs_approved_A`, `test_capstone_gate_sees_closed_team_work` (capstone `all team requirements done` follows).
- [ ] Run FAIL → implement → run with `tests/test_fullstack_certificate_requirements.py tests/test_fullstack_all_mandatory.py tests/test_fullstack_capstone_api.py tests/test_fullstack_teacher_rating.py tests/test_fullstack_me_stats.py` PASS → commit `feat(fullstack): own approved task counts once the team is closed`.

### Task 2.3: Git workflow source follows the submitted-final rule

**Files:** Modify `qualifying_teams` in `fullstack_certificate.py`; Test: `backend/tests/test_fullstack_git_workflow.py`.
- Produces: `qualifying_teams` = member of a team with `status in (submitted, reviewed)` and a final `Project.github_url` not null (no `Project.status == "Approved"`).
- [ ] Failing test `test_git_check_includes_submitted_rejected_final` → implement → PASS → commit.

### Task 2.4: Teacher «Jamoani yopish»

**Files:** Modify `backend/app/api/v1/endpoints/team_project.py` (new `POST /teams/{team_id}/close`), team read schema (`closed_at`), task-submit guard; `frontend/src/views/teacher/teamprojects/TeacherTeamProjectDetail.js` (button + confirm); Tests: `backend/tests/test_team_close_endpoint.py`, `frontend/src/__tests__/TeacherTeamProjectDetail.close.test.js`.

**Interfaces:**
- `POST /api/v1/team-projects/teams/{team_id}/close` (teacher who owns the team, `_load_owned_team`) → 200 `TeamRead` with `closed_at`; 409 if `closed_at` set or team submitted/reviewed; writes `TeamProjectEvent(event_type="team_closed")`; broadcasts team + project.
- After close, task submit and finalize return 409 «Jamoa yopilgan» / «Команда закрыта» (the record is frozen). Only `closed_at` blocks them: a passed **deadline never blocks** submission or finalize (late teams submit exactly as today); the deadline only makes approved tasks count in `_qualifying`. Add a test `test_deadline_passed_still_allows_submit_and_finalize`.
- UI: «Jamoani yopish» / «Закрыть команду» button on the team card, `window.confirm` text UZ «Jamoa yopilsinmi? Tasdiqlangan vazifalar sertifikatga hisoblanadi, qolganlari topshirilmaydi.» / RU «Закрыть команду? Одобренные задачи засчитаются в сертификат, остальные сдать будет нельзя.»; hidden once closed, then shows «Yopilgan: {date}». Add `team_closed` to `formatTeamEvent.js`.
- [ ] Failing tests: 200 + event, 403 for another teacher, 409 twice, submit after close → 409; Jest: confirm → POST called, button hidden after. → implement → PASS → commit.

### Task 2.5: Verify and open PR 2 (same as 1.7, no prod script).

---

# PR 3 — assignment steers toward missing requirements

Branch: `claude/fullstack-steer-assignment` from `server` after PR 2 merges.

### Task 3.1: Per-member certificate gaps

**Files:** Create `backend/app/services/fullstack_gaps.py`; Test `backend/tests/test_fullstack_gaps.py`.
- Produces: `async member_wants(db, student_ids: list[int]) -> dict[int, set[str]]` from `compute_requirements` per student. Tokens: `"frontend"`, `"backend"` (layer not done), `"family:<fastapi|django|flask|express>"` (stacks items not done), `css_tailwind|css_bootstrap|css_sass`, `ai_openai|ai_groq|ai_gemini|ai_anthropic`, `"react_ts"`, `"tests"`, `"db_design"`, `"docker_ci"`, `"openapi"`.
- `generate_plan_for_team` (and the teacher-form path in `team_project_custom.py`, same call site) sets `members_summary[i]["wants"]`; `docker_ci_done` (PR 1) becomes `"docker_ci" not in wants` (delete `docker_ci_done_by_student`).
- [ ] Failing tests on made teams (student with one django backend task → wants lacks `family:django`, has `family:flask`) → implement → PASS → commit.

### Task 3.2: Deterministic split prefers wanted pieces

**Files:** Modify `backend/app/services/team_project_assignment.py`; Test `backend/tests/test_team_project_assignment_steering.py`.
- Produces: `want_score(member: dict, unit_file: str, blueprint: dict) -> int` — +2 if the unit is backend and member wants `"backend"` or `f"family:{blueprint['backend_family']}"`; +2 if frontend and wants `"frontend"` or the blueprint's CSS tag; +2 if React code and wants `"react_ts"`; +1 if the unit is the model file and wants `"db_design"`. Used as the **first** key (negated) in pass-1 pick order among feasible units and in pass-2 `min(able, key=...)`; the AI piece's owner prefers a member who wants the provider tag. `feasible()` is unchanged (levels stay).
- Each returned task gets `"why": {"uz": ..., "ru": ...}` built from the matched tokens, e.g. UZ «backend: Django kerak», RU «backend: нужен Django»; empty when no token matched.
- [ ] Failing tests: two members both able for backend+frontend, A wants `family:django`, B wants `frontend` → A gets backend; a Beginner never receives Advanced work it could not do before (same `feasible`); `why` texts. → implement → run with `tests/test_team_project_assignment.py` → PASS → commit.

### Task 3.3: Free-form prompt and teacher view show the reason

**Files:** Modify `team_project_planner._member_area_table` (column «Kerak» listing wants), `merge_texts` / planner save so `why` lands in `interface_contract_json["why"]`; `frontend/src/views/teacher/teamprojects/TeacherTaskCard.js` shows `why` (lang-aware) as one muted line; Tests: planner prompt test, Jest for the card.
- [ ] Failing tests → implement → PASS → commit. Teacher reassign stays as-is.

### Task 3.4: Verify and open PR 3.

---

# PR 4 — roadmap prerequisites and automatic git checks

Branch: `claude/fullstack-roadmap-prereqs` from `server` after PR 3 merges.

### Task 4.1: «Kerakli kurslar» data

**Files:** Create `backend/app/services/fullstack_courses.py`; modify `fullstack.py` `_roadmap` + `schemas/fullstack.py` (`required_courses: list[dict] = []`); Test `backend/tests/test_fullstack_required_courses.py`.
- Produces: `async required_courses(db, student_id) -> list[dict]` — for areas `fastapi, django, flask, node, react, typescript, tailwind, bootstrap, sass` (labels FastAPI, Django, Flask, Node/Express, React, TypeScript, Tailwind, Bootstrap, SASS): `{"area", "label", "percent": round(ratio*100), "has_project": bool, "level", "advanced": level == "Advanced"}` from `build_skill_levels`; `has_project` = the same verified-project test `build_skill_levels` uses (expose it from `team_project_skills` instead of re-querying).
- [ ] Failing test (80% + project → advanced; 90% no project → Intermediate, has_project False) → implement → PASS → commit.

### Task 4.2: Roadmap row (student + teacher drawer)

**Files:** `frontend/src/components/fullstack/FullStackRoadmap.js` (new section «Kerakli kurslar» / «Нужные курсы»: one chip per course with `percent%`, ✓ project, level; hint «Advanced = kurs 80% + 1 tasdiqlangan loyiha» / «Advanced = курс 80% + 1 одобренный проект»), used read-only by `FullStackRating.js` drawer automatically if it renders `FullStackRoadmap`; Test: `FullStackRoadmap.test.js`.
- [ ] Failing Jest → implement → PASS → commit.

### Task 4.3: Automatic git check on final submit + missing-login warning

**Files:** `backend/app/services/fullstack_certificate.py` (`async refresh_git_checks_for_team(team_id: int) -> None` — own session via the same factory `generate_plan_for_team_standalone` uses; for each member with `github_username`, `refresh_git_checks`; exceptions logged), `team_project.py` finalize endpoint adds it as a `BackgroundTasks` job after commit; `_roadmap` adds `teammates_without_github: [{"project_title", "names": [...]}]` for the student's `qualifying_teams`; roadmap shows UZ «Jamoadoshda GitHub login yo'q: {names} — ular approve qila olmaydi» / RU «У товарища нет логина GitHub: {names} — он не сможет сделать approve». Tests: `test_finalize_schedules_git_check` (patch the job), `test_roadmap_lists_teammates_without_github`, Jest for the warning.
- [ ] Failing tests → implement → PASS → commit. The manual button and its 10-minute limit stay.

### Task 4.4: Verify and open PR 4.
