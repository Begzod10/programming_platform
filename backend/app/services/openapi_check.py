"""Does a team's OpenAPI spec (or Postman collection) describe every endpoint of its blueprint?

Deterministic — no AI: the blueprint is fixed data (method + path per endpoint), so the check is
"every (METHOD, path) of the blueprint appears in the spec". Path parameters are compared by
position only (`<id>`, `{bookId}`, `:id`, `1` all match), a server base path (`servers[0].url`
ending in `/api`) is prefixed, trailing slashes and case are ignored. Used by skill_signals for
the Full Stack "OpenAPI / Postman" requirement.
"""
import json
import re
from typing import Optional
from urllib.parse import urlparse

import yaml

_SPEC_PATH = re.compile(r"(^|/)((openapi|swagger)\.(ya?ml|json)|[^/]*\.postman_collection\.json)$", re.I)
_METHODS = {"get", "post", "put", "patch", "delete"}
_PARAM = re.compile(r"^(<[^>]+>|\{[^}]+\}|:[\w-]+|\d+)$")
MAX_SPEC_BYTES = 200_000


def is_spec_path(path: str) -> bool:
    return bool(_SPEC_PATH.search(str(path or "")))


def _norm_path(path: str) -> str:
    path = re.sub(r"^\{\{[^}]+\}\}", "", (path or "").strip())          # Postman {{base}}
    if "://" in path:
        path = urlparse(path).path
    path = path.split("?", 1)[0]
    parts = [p for p in path.strip("/").split("/") if p]
    return "/" + "/".join("{}" if _PARAM.match(p) else p.lower() for p in parts)


def _load(text: str):
    if not text or not text.strip() or len(text) > MAX_SPEC_BYTES:
        return None
    try:
        return json.loads(text)
    except ValueError:
        pass
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError:
        return None


def _openapi_endpoints(spec: dict) -> set[tuple[str, str]]:
    base = ""
    servers = spec.get("servers")
    if isinstance(servers, list) and servers and isinstance(servers[0], dict):
        base = urlparse(str(servers[0].get("url") or "")).path.rstrip("/")
    if not base and isinstance(spec.get("basePath"), str):           # Swagger 2
        base = spec["basePath"].rstrip("/")
    out = set()
    for path, ops in (spec.get("paths") or {}).items():
        if not isinstance(ops, dict):
            continue
        for method in ops:
            if str(method).lower() in _METHODS:
                out.add((str(method).upper(), _norm_path(base + "/" + str(path).lstrip("/"))))
    return out


def _postman_url(url) -> str:
    if isinstance(url, str):
        return url
    if isinstance(url, dict):
        if isinstance(url.get("path"), list):
            return "/" + "/".join(str(p) for p in url["path"])
        return str(url.get("raw") or "")
    return ""


def _postman_endpoints(items) -> set[tuple[str, str]]:
    out = set()
    for item in items or []:
        if not isinstance(item, dict):
            continue
        if isinstance(item.get("item"), list):
            out |= _postman_endpoints(item["item"])
        req = item.get("request")
        if isinstance(req, dict) and req.get("method"):
            out.add((str(req["method"]).upper(), _norm_path(_postman_url(req.get("url")))))
    return out


def spec_endpoints(text: str) -> Optional[set[tuple[str, str]]]:
    """{(METHOD, normalized path)} in an OpenAPI/Swagger document or Postman collection; None if unreadable."""
    spec = _load(text)
    if not isinstance(spec, dict):
        return None
    if "paths" in spec and ("openapi" in spec or "swagger" in spec):
        return _openapi_endpoints(spec)
    if isinstance(spec.get("item"), list):
        return _postman_endpoints(spec["item"])
    return None


def check_spec(text: str, blueprint: Optional[dict]) -> dict:
    """{"ok": bool, "missing": ["GET /api/x", ...]} — ok only if every blueprint endpoint is described."""
    wanted = [e for e in ((blueprint or {}).get("endpoints") or [])
              if isinstance(e, dict) and e.get("method") and e.get("path")]
    found = spec_endpoints(text)
    if not wanted:
        return {"ok": False, "missing": []}
    if found is None:
        return {"ok": False, "missing": [f"{e['method']} {e['path']}" for e in wanted]}
    missing = [f"{e['method']} {e['path']}" for e in wanted
               if (str(e["method"]).upper(), _norm_path(e["path"])) not in found]
    return {"ok": not missing, "missing": missing}
