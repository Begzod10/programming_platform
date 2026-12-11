"""Re-score finished team-project tasks' `skills_json` under the own-file rule.

Only ever removes confirmed tags (never adds), makes no AI calls. See
scripts/rescore_task_skills.py for the CLI (dry run by default).
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Optional

from sqlalchemy import select

from app.models.team_project import TeamProjectTask, TeamProjectTeam, TaskStatus
from app.services import skill_signals as ss
from app.services.github_repo_service import _should_skip, fetch_github_snapshot, fetch_zip_snapshot
from app.services.openapi_check import check_spec, is_spec_path

logger = logging.getLogger(__name__)


def _str_list(value) -> list[str]:
    return [x for x in value if isinstance(x, str)] if isinstance(value, list) else []


def _json_dict(raw) -> dict:
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def is_spec_path_any(snap: dict) -> bool:
    return any(is_spec_path(p) for p in snap.get("all_paths") or [])


def rescore_skills(old: dict, snapshot: Optional[dict], contract: dict, blueprint: Optional[dict]) -> dict:
    """`old` skills dict -> re-scored dict. Pure; keeps every old key, overwrites `confirmed`,
    adds `dropped` (merged with earlier drop reasons, so a re-run keeps them), `rescore`,
    `own_files`. `teammate_file` only when the repo shows the tag but the student owns none of its evidence; an own spec that fails the produced endpoints (or empty `produces` / no blueprint) drops `openapi` as no_own_evidence."""
    if snapshot is None:
        return {**old, "rescore": "fetch_failed"}
    contract = contract if isinstance(contract, dict) else {}
    own_files = _str_list(contract.get("files"))
    produces = set(_str_list(contract.get("produces")))
    own_snap = ss.own_snapshot(snapshot, own_files)
    own_tags = set(ss._detect_own(own_snap, snapshot))
    whole = set(ss.detect_skill_signals(ss._snapshot_paths(snapshot), snapshot.get("content_text") or ""))

    evidence = set(own_tags)
    if "ci_config" in own_tags:
        evidence.add("ci")
    if own_snap.get("spec_text") and isinstance(blueprint, dict) and produces:
        sub = {**blueprint, "endpoints": [e for e in (blueprint.get("endpoints") or [])
                                          if isinstance(e, dict) and e.get("id") in produces]}
        if check_spec(own_snap["spec_text"], sub)["ok"]:
            evidence.add("openapi")

    old_dropped = old.get("dropped") if isinstance(old.get("dropped"), dict) else {}
    old_confirmed = _str_list(old.get("confirmed"))
    kept = sorted(t for t in old_confirmed if t in evidence)
    dropped = {}
    for t in old_confirmed:
        if t in evidence:
            continue
        # whole-repo view: the tag (or its ci/openapi source) exists, but not in the student's files
        src = {"ci": "ci_config", "openapi": "openapi_spec"}.get(t, t)
        owns = src in own_tags or (is_spec_path_any(own_snap) if src == "openapi_spec"
                                   else bool(ss._matching_paths(ss._clean_paths(own_snap.get("all_paths") or []), src))
                                   if src in ss._PATH_RULES else False)
        dropped[t] = "teammate_file" if src in whole and not owns else "no_own_evidence"
    return {**old, "confirmed": kept,
            "dropped": {**old_dropped, **dropped}, "rescore": "ok", "own_files": own_files}


async def _fetch(task: TeamProjectTask, own_files: list[str]) -> Optional[dict]:
    try:
        if task.submission_url:
            snap = await fetch_github_snapshot(task.submission_url, prefer=own_files)
        elif task.submission_files:
            snap = fetch_zip_snapshot(task.submission_files, prefer=own_files)
        else:
            return None
    except Exception as e:  # noqa: BLE001
        logger.warning("[skill-rescore] fetch failed for task %s: %s", task.id, e)
        return None
    if not (isinstance(snap, dict) and snap.get("exists")):
        return None
    if _partial(snap, own_files):
        logger.warning("[skill-rescore] partial fetch for task %s; keeping old tags", task.id)
        return None
    return snap


def _partial(snap: dict, own_files: list[str]) -> bool:
    """A snapshot that cannot be trusted to show the student's own evidence: no content at all, or an
    own exact (non-glob) file that is in the repo and fetchable (not a dot-path, binary or migration)
    but was not read. Re-scoring it would drop tags for files we never saw."""
    if not (snap.get("content_text") or "").strip():
        return True
    exact = [f for f in own_files if "*" not in f]
    included = set(snap.get("files_included") or [])
    return any(p not in included and not _should_skip(p)
               for p in ss.match_own_paths(snap.get("all_paths") or [], exact))


async def rescore_tasks(db, *, apply: bool, team_id: Optional[int] = None, limit: Optional[int] = None,
                        pause_s: float = 1.0) -> list[dict]:
    """Re-score approved tasks that have `skills_json`. Writes only when `apply`."""
    q = select(TeamProjectTask).where(TeamProjectTask.status == TaskStatus.approved,
                                      TeamProjectTask.skills_json.is_not(None)).order_by(TeamProjectTask.id)
    if team_id is not None:
        q = q.where(TeamProjectTask.team_id == team_id)
    if limit:
        q = q.limit(limit)
    tasks = (await db.execute(q)).scalars().all()
    blueprints: dict[int, dict] = {}
    results = []
    fetched_github = False
    for task in tasks:
        old = _json_dict(task.skills_json)
        contract = _json_dict(task.interface_contract_json)
        if task.team_id not in blueprints:
            team = await db.get(TeamProjectTeam, task.team_id)
            blueprints[task.team_id] = _json_dict(team.shared_contract_json) if team else {}
        if fetched_github and task.submission_url and pause_s:
            await asyncio.sleep(pause_s)
        snap = await _fetch(task, _str_list(contract.get("files")))
        fetched_github = fetched_github or bool(task.submission_url)
        new = rescore_skills(old, snap, contract, blueprints[task.team_id] or None)
        if apply:
            task.skills_json = json.dumps(new, ensure_ascii=False)
        results.append({"task_id": task.id, "before": _str_list(old.get("confirmed")),
                        "after": _str_list(new.get("confirmed")), "dropped": new.get("dropped") or {}})
    if apply:
        await db.commit()
    return results
