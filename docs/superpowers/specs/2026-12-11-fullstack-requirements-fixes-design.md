# Full Stack certificate — fixing how requirements are earned (design)

Date: 2026-12-11. Status: approved in conversation, waiting on the written-doc OK.

## Why

We traced what happens when a student works in a team project. The Full Stack certificate is
supposed to certify what *this student* can do. Today it gets several things wrong:

1. **Credit goes by repo, not by author.** Skill tags (React, TS, CSS frameworks, tests, migrations,
   Docker, CI, OpenAPI, AI providers) are detected in the whole team repo snapshot that a student
   submits for their task (`team_project_task_review.py` → `skill_signals.evaluate_skills(snapshot)`
   → `task.skills_json`). A frontend student whose backend teammate wrote the Dockerfile, the
   tests and the Groq call gets "Docker+CI", "Tests", "DB design" and "AI: Groq" credited.
2. **Hidden course prerequisite.** A task only counts if it is `required_level == "Advanced"`. The
   planner sets a member's task level from their level *in that skill area*
   (`team_project_skills.level_for`: Advanced = ≥80% of the matching course **and** one approved
   project in it). The roadmap only shows the 4 base courses, so students never learn they need
   Django/Flask/FastAPI/Express/React/TS/Tailwind/Bootstrap/SASS courses at ≥80%.
3. **Students can't get the work they still need.** The AI decides who does frontend/backend from
   levels only. Ali may need Django backend but keep getting frontend, so a project adds nothing.
4. **One teammate can sink everyone.** `_qualifying()` requires the team final to be
   `Project.status == "Approved"` and `TeamStatus.reviewed`. If a teammate never delivers, nobody's
   task counts.
5. **Git workflow is easy to miss.** The check only runs when the student presses the button
   (`POST /fullstack/git-check`). Teammates without a `github_username` cannot be approvers, so the
   requirement can't be met, and nobody is told.

## Goals

- A requirement is met only by code the student owned in their own task.
- A student's approved work counts even if a teammate fails the team.
- Task splitting steers each student toward the certificate requirements they still miss.
- The roadmap shows every prerequisite, including course levels, and git checks run without a click.

## Non-goals

- Telegram bot (aiogram) projects stay outside the certificate. This is a web Full Stack certificate.
- No change to how the teacher grades the final or runs the defense.
- No commit-author/blame analysis. Ownership is by the task contract's file list (the user chose this).

## Anti-goals (a failure even if it "works")

- A student can no longer meet Tests / DB design / Docker+CI / OpenAPI at all because those files
  belong to nobody.
- An existing approved task silently loses credit with no explanation on the roadmap.
- Task splitting becomes so certificate-driven that weak members get impossible Advanced work. Level
  rules (`required_level` == the member's level in that area) stay as they are.

## Decisions (made by the user)

| # | Topic | Decision |
|---|---|---|
| 1 | Who gets a skill | Only from the files listed in the student's own task contract (`interface_contract.files`) |
| 1b | Infra files | Each task owns its own tests, migrations for the tables it creates, and OpenAPI entries for its endpoints. Docker + CI belong to the skeleton owner, and that role rotates between members across projects |
| 2 | Team dependency | The student's own task counts if it is approved, Advanced and scored 85+, **and the team is "closed"**. A team is closed when any one of these holds: (a) the team final was submitted (`TeamStatus.submitted`/`reviewed`), accepted or not; (b) the team deadline has passed; (c) the teacher closed the team early with a new «Jamoani yopish» action. Under (b) and (c), only the approved tasks count, and the final is not needed. **Integrator** still needs an accepted final with grade A |
| 3 | Task assignment | The AI also takes each member's missing certificate requirements into account. The teacher can still change the result in the form |
| — | Delivery | Four PRs, one after another (below). The capstone PRs #30–#32 must be merged first, because they touch the same files |

## Proposals stated by me, not objected to

- A change to a file outside one's own task earns no credit and gets no penalty.
- CI "green" stays repo-level (the workflow conclusion). Only the owner of the workflow file gets `ci` credit.
- Finished tasks are re-scored under the new rule. 0 certificates exist on prod, so nobody loses one.
- The roadmap gets a «Kerakli kurslar» (required courses) row: per technology, course % and what
  Advanced needs (80% + 1 approved project).
- The git check runs automatically when a team final is submitted. The button stays. The roadmap warns
  about teammates with no GitHub login.

## Calls I made after the builder check (the user may overrule)

1. **The lead stays the lead.** Docker + CI files (`Dockerfile`, `docker-compose.yml`,
   `.github/workflows/*`) become their own file group. It goes to a member who still lacks `docker_ci`
   and is Advanced in the backend area; if there is none, it falls back to the lead. Lead selection,
   finalize rights and the integrator requirement do not change. `openapi.yaml` follows the PR 1 rule
   (per-task ownership of its endpoints).
2. **File matching is lenient.** A submitted path matches a contract file by full path, or by suffix or
   basename. Migrations and tests match by per-family glob patterns, because their names are generated.
   If a contract file is missing from the submission, the review tells the student (a feedback note),
   so they learn before approval.
3. **Shared config enables, own files prove.** Repo-level config (`tsconfig.json`, `package.json`,
   `requirements.txt`, `tailwind.config.*`) may *enable* a tag. The usage evidence (code, classes,
   imports, calls) must be in the student's own files.
4. **The re-score only removes.** No new AI calls. A previously confirmed tag is kept only if own-file
   detection still finds evidence. Each dropped tag stores a reason in `skills_json`, e.g.
   `{"dropped": {"docker": "file belongs to a teammate"}}`, and the roadmap shows it.
5. **PR 3 does not change team technologies.** The stack, CSS and AI provider chosen by the teacher form
   (#29), or by the existing rotation (#25), stay. Steering only decides which member gets which piece
   inside that choice.
6. **Capstone stays whole-repo.** The solo capstone (#30) keeps the whole-repo `evaluate_skills` mode.
   PRs #30–#32 merge before PR 1 starts.

PR 2 therefore also needs:
- the teacher «Jamoani yopish» action, stored as a new `closed_at` timestamp on the team. That is a new
  column on an existing table, so it needs a `database.py` reconcile entry and a test;
- a deadline check (`created_at + deadline_days` or the team's existing deadline field).

## Approaches considered (delivery)

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | 4 PRs in sequence | Small, reviewable, each ships on its own. Slower overall |
| B | One big change | Done at once, but ~3000+ lines, hard to review, one bug delays everything |
| C | Only PRs 1 and 2 now, 3 and 4 later | Closes the credit hole fastest, but the assignment and prerequisite problems stay |

## The four PRs

### PR 1 — skill credit from own files only

- **Planner** (`team_project_planner.py`, blueprints in `team_project_blueprints.py`):
  - Every backend task's contract `files` must include its tests (e.g. `backend/tests/test_<feature>.*`
    or the stack's equivalent: Django `*/tests.py`, Express `backend/tests/*.test.js`).
  - The task that creates a model/table also owns its migration path (stack-specific:
    Alembic/Django migrations/knex or sequelize, per family).
  - Each backend task owns the OpenAPI fragment for its endpoints, or one shared `openapi.yaml`
    whose ownership the builder decides (see open items).
  - The skeleton owner's contract includes `Dockerfile`(s), `docker-compose.yml` and
    `.github/workflows/*.yml`.
  - Frontend tasks own their style files, so CSS framework detection works per task. A React task owns
    its `.tsx` files.
  - The validator ("every file in exactly one task") must accept these paths. Skeleton/Docker+CI
    ownership rotates: prefer a member who has not yet met `docker_ci`.
- **Review** (`team_project_task_review.py`, `skill_signals.py`): `evaluate_skills` gets the task's
  own file list and detects and confirms tags only from those paths and their content. The AI-confirm
  prompt sees only those files. `ci` is confirmed only if the student owns a workflow file and the
  repo's latest run is green. `openapi` is checked against the endpoints this task `produces`.
- **Re-score**: a script (dry run by default, `--apply`) recomputes `skills_json` for finished tasks
  from stored submissions. The repo is re-fetched if needed; if it can't be fetched, the old tags are
  kept and flagged.
- **Old projects** whose contracts lack infra files: no retroactive file assignment. Their tests,
  Docker etc. simply stop crediting. Accepted, because nobody is close to a certificate.

### PR 2 — own approved task counts once the team is closed

- `_qualifying()` (`fullstack_certificate.py`): replace "final Approved + team reviewed" with "team
  closed": the final was submitted (accepted or not), OR the deadline passed, OR the teacher closed the
  team (new `closed_at`). Keep task approved, Advanced, and 85+.
- The teacher gets a «Jamoani yopish» button on the team card, with a confirm step.
- `_check_integrator` keeps "final Approved, grade A".
- `qualifying_teams()` (git workflow source) follows the same submitted-final rule.
- The capstone gate added in PR #30 ("all team requirements done") follows automatically.

### PR 3 — assignment steers toward missing requirements

- When a team project is created (auto or teacher form, PR #28/#29), compute each member's roadmap
  gaps (reuse `compute_requirements` / the rating's stats helper) and pass them to the planner prompt
  and to the deterministic assignment (`team_project_assignment.py`). Prefer giving each member a
  layer/stack/CSS/AI piece they still miss, within their allowed level per area.
- Show the teacher, in the form result, why each member got their task (e.g. «Ali — backend: Django
  kerak»). The teacher can reassign before confirming. The builder decides the exact UI, keeping it
  small.

### PR 4 — roadmap prerequisites and automatic git checks

- Roadmap (`FullStackRoadmap`) «Kerakli kurslar» row: for each certificate technology (4 backends,
  React, TS, Tailwind, Bootstrap, SASS), show course %, whether a verified project exists, and the
  resulting level. Data comes from `build_skill_levels`.
- Run `refresh_git_checks` in the background when a team final is submitted, for every member with a
  GitHub login. Show the roadmap warning "jamoadoshda GitHub login yo'q" when an approver is missing.
- Mirror the same info on the teacher rating drawer (read-only roadmap, PR #27).

## Constraints

- Prod deploy runs no alembic. New tables come via `create_all`. New columns on existing tables must
  go in the `ALTER TABLE … ADD COLUMN IF NOT EXISTS` reconcile list in `backend/app/db/database.py`,
  with a test.
- TDD, a PR into `server`, CI green, merge only on the user's "merge qil".
- UZ + RU strings for everything student- or teacher-facing.
- Each PR must leave the certificate computable. No requirement may become impossible between PRs.
  In particular, PR 1 must ship planner and review together.

## Left to the builder

- Exact test/migration/OpenAPI path conventions per backend family, consistent with existing blueprints.
- Whether OpenAPI is one shared file or per-task fragments merged at build time. Pick whichever the
  existing `openapi_spec` detection and the contract check handle with the least change.
- The re-score script's batching and rate limits for the GitHub fetch.
- The small UI for the "why this task" note in PR 3.
