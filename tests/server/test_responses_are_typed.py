"""Guard: every route says what its JSON response is.

Typed clients (the Latris app's API types) are generated from the OpenAPI document, so a route whose 2xx JSON
response is only "an object" (a ``dict[str, Any]``, or a list of them) leaves its callers to guess the shape,
and a guess can drift from what the route sends. A route that returns a file or text says so with its
``response_class``; every other route declares a response model.

Routes untyped when this guard arrived are listed in ``untyped_responses.txt``; the list only shrinks, as
``untested_routes.txt`` does. See docs/engineering/TESTING.md.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from latris.server import app as app_module
from latris.server.app import create_app

ALLOWED = Path(__file__).with_name("untyped_responses.txt")


def _openapi(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    # latris's own routes only: an installed plugin (the Latris app's) brings routes this repo doesn't own.
    monkeypatch.setattr(app_module, "_register_plugins", lambda app: None)
    return create_app(project_root=tmp_path).openapi()


def _untyped(schema: dict[str, Any] | None, components: dict[str, Any]) -> bool:
    """Whether ``schema`` says no more than "some JSON": empty, a free-form object, or a list or envelope of one."""
    while isinstance(schema, dict) and "$ref" in schema:
        schema = components[schema["$ref"].rsplit("/", 1)[-1]]
    if not schema:
        return True
    if "anyOf" in schema:
        return any(_untyped(s, components) for s in schema["anyOf"] if s.get("type") != "null")
    if schema.get("type") == "array":
        return _untyped(schema.get("items"), components)
    props = schema.get("properties")
    if props is not None and set(props) == {"result", "commit_sha"}:  # the Result envelope
        return _untyped(props["result"], components)
    if schema.get("type") == "object" and props is None:
        values = schema.get("additionalProperties", True)
        return values is True or _untyped(values, components)
    return False


def untyped_routes(spec: dict[str, Any]) -> set[str]:
    components = spec.get("components", {}).get("schemas", {})
    out = set()
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            for code, response in op.get("responses", {}).items():
                body = response.get("content", {}).get("application/json")
                if code.startswith("2") and body is not None and _untyped(body.get("schema"), components):
                    out.add(f"{method.upper()} {path}")
    return out


def _allowed() -> set[str]:
    return {ln.strip() for ln in ALLOWED.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")}


def test_every_json_response_has_a_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    untyped = untyped_routes(_openapi(tmp_path, monkeypatch))
    allowed = _allowed()
    assert sorted(untyped - allowed) == [], "declare a response model for these routes (or a response_class for a file)"
    assert sorted(allowed - untyped) == [], f"typed now (or gone): take them off {ALLOWED.name}"


def test_the_detector() -> None:
    comps = {"Free": {"type": "object", "additionalProperties": True}, "Named": {"type": "object", "properties": {"a": {}}}}
    assert _untyped({}, comps)
    assert _untyped({"type": "object"}, comps)
    assert _untyped({"type": "array", "items": {"$ref": "#/components/schemas/Free"}}, comps)
    assert _untyped({"type": "object", "additionalProperties": {"type": "object"}}, comps)
    assert _untyped({"properties": {"result": {"type": "object"}, "commit_sha": {}}}, comps)
    assert not _untyped({"$ref": "#/components/schemas/Named"}, comps)
    assert not _untyped({"type": "object", "additionalProperties": {"type": "number"}}, comps)  # dict[str, float]
    assert not _untyped({"type": "array", "items": {"type": "string"}}, comps)
    assert not _untyped({"properties": {"result": {"$ref": "#/components/schemas/Named"}, "commit_sha": {}}}, comps)
