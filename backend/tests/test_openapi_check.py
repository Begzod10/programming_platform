"""OpenAPI / Postman spec vs the team's blueprint endpoints (Full Stack phase 2 PR-B)."""
import json

from app.services import openapi_check as oc
from app.services.team_project_blueprints import get_blueprint

BP = {"endpoints": [
    {"id": "auth.login", "method": "POST", "path": "/api/login"},
    {"id": "books.list", "method": "GET", "path": "/api/books"},
    {"id": "books.get", "method": "GET", "path": "/api/books/<id>"},
    {"id": "books.delete", "method": "DELETE", "path": "/api/books/<id>"},
]}

FULL_YAML = """
openapi: 3.0.3
info: {title: Library, version: "1.0"}
paths:
  /api/login:
    post: {responses: {"200": {description: ok}}}
  /api/books:
    get: {responses: {"200": {description: ok}}}
  /api/books/{bookId}:
    get: {responses: {"200": {description: ok}}}
    delete: {responses: {"200": {description: ok}}}
"""


def test_full_openapi_yaml_covers_the_blueprint():
    r = oc.check_spec(FULL_YAML, BP)
    assert r["ok"] is True and r["missing"] == []


def test_missing_endpoint_is_reported():
    spec = FULL_YAML.replace("    delete: {responses: {\"200\": {description: ok}}}\n", "")
    r = oc.check_spec(spec, BP)
    assert r["ok"] is False and r["missing"] == ["DELETE /api/books/<id>"]


def test_server_base_path_and_trailing_slash_are_normalized():
    spec = {"openapi": "3.0.0", "servers": [{"url": "http://127.0.0.1:5000/api"}],
            "paths": {"/login/": {"post": {}}, "/books": {"get": {}}, "/books/{id}": {"get": {}, "delete": {}}}}
    assert oc.check_spec(json.dumps(spec), BP)["ok"] is True


def test_postman_collection_counts_too():
    coll = {"info": {"schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"},
            "item": [
                {"name": "auth", "item": [{"request": {"method": "POST", "url": {"raw": "{{base}}/api/login"}}}]},
                {"request": {"method": "GET", "url": "http://127.0.0.1:5000/api/books"}},
                {"request": {"method": "GET", "url": {"raw": "{{base}}/api/books/:id"}}},
                {"request": {"method": "DELETE", "url": {"path": ["api", "books", "1"]}}},
            ]}
    assert oc.check_spec(json.dumps(coll), BP)["ok"] is True


def test_garbage_or_empty_spec_is_not_ok():
    assert oc.check_spec("not: [valid", BP)["ok"] is False
    assert oc.check_spec("", BP)["ok"] is False
    assert oc.check_spec(FULL_YAML, {"endpoints": []})["ok"] is False      # nothing to compare (bot)


def test_real_blueprint_endpoints_can_be_matched():
    bp = get_blueprint("booking", "vanilla")
    paths = {}
    for e in bp["endpoints"]:
        paths.setdefault(e["path"].replace("<id>", "{id}"), {})[e["method"].lower()] = {}
    assert oc.check_spec(json.dumps({"openapi": "3.0.0", "paths": paths}), bp)["ok"] is True


def test_spec_path_detection():
    assert oc.is_spec_path("openapi.yaml") and oc.is_spec_path("backend/openapi.json")
    assert oc.is_spec_path("docs/swagger.yml") and oc.is_spec_path("api.postman_collection.json")
    assert not oc.is_spec_path("backend/package.json")
