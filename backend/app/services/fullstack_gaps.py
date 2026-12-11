"""What each student still misses for the Full Stack certificate, as "want" tokens.

The team planner steers the deterministic split with these: a member who still needs Django gets the Django
backend piece, a member who still needs Docker + CI gets the infra files. Tokens:

- "frontend", "backend": that layer requirement is not done;
- "family:<fastapi|django|flask|express>": that backend family has no qualifying task yet ("stacks");
- "css_tailwind", "css_bootstrap", "css_sass": that CSS framework is not confirmed yet ("css_framework");
- "ai_openai", "ai_groq", "ai_gemini", "ai_anthropic": that AI provider is not confirmed yet ("ai");
- "react_ts", "tests", "db_design", "docker_ci", "openapi": that requirement is not done.
"""
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.fullstack_certificate import compute_requirements

# requirement key -> the token wanted while it is not done
_PLAIN = {"frontend": "frontend", "backend": "backend", "react_ts": "react_ts", "tests": "tests",
          "db_design": "db_design", "docker_ci": "docker_ci", "openapi": "openapi"}
# requirement key -> how one of its not-done items becomes a token
_PER_ITEM = {"stacks": lambda key: f"family:{key}", "css_framework": lambda key: key, "ai": lambda key: key}


def wants_from_requirements(reqs: list[dict]) -> set[str]:
    wants: set[str] = set()
    for r in reqs:
        key = r.get("key")
        if key in _PLAIN and not r.get("done"):
            wants.add(_PLAIN[key])
        elif key in _PER_ITEM:
            wants.update(_PER_ITEM[key](i["key"]) for i in (r.get("items") or []) if not i.get("done"))
    return wants


async def member_wants(db: AsyncSession, student_ids: list[int]) -> dict[int, set[str]]:
    return {sid: wants_from_requirements(await compute_requirements(db, sid)) for sid in student_ids}
