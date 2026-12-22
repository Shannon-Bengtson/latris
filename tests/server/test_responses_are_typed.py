"""Guard: every route says what its JSON response is.

Typed clients (the Latris app's API types) are generated from the OpenAPI document, so a route whose 2xx JSON
response is only "an object" (a ``dict[str, Any]``, or a list of them) leaves its callers to guess the shape,
and a guess can drift from what the route sends. A route that returns a file or text says so with its
``response_class``; every other route declares a response model.

Routes untyped when this guard arrived are listed in ``untyped_responses.txt``; the list only shrinks, as
``untested_routes.txt`` does. Inside a typed response, a field that is still free-form is listed in
``free_form_fields.txt`` (``Schema.field``): most are arbitrary by nature (an AI proposal, an analysis's
``result``), and that list only shrinks too (#191).

A response model's field with a default is still always sent, so the OpenAPI document must mark it required,
or a typed client has to handle ``undefined`` for a value that is always there. A model only responses use says
so with ``json_schema_serialization_defaults_required`` (``model_config``, or ``with_config`` on a dataclass).
A model requests use too keeps one schema instead (the flag would split it into ``-Input`` and ``-Output``,
renaming the type clients use); so does a model that leaves fields out (``AsGiven``) and a route that sends
only the fields it set. See docs/engineering/TESTING.md.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from latris.server import app as app_module
from latris.server.app import create_app

ALLOWED = Path(__file__).with_name("untyped_responses.txt")
FREE_FORM = Path(__file__).with_name("free_form_fields.txt")

# Response-only schemas whose fields with a default may be left out, each with why.
MAY_LEAVE_OUT = {
    "GotLatest": "POST /api/lineage/get-latest sends only the fields it set (no head on a conflict)",
    "SuggestedColumnStats": "GET /api/compose/suggest-nodes sends only the fields it set (no mean on text)",
    "SpecJson": "export spec writes a build spec without its defaults, as a person would write it",
    "TemplateSetting": "GET /api/data/templates leaves out a required setting's default and, unless it is a choice, "
                       "its choices (latris#381)",
}


def _openapi(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    # latris's own routes only: an installed plugin (the Latris app's) brings routes this repo doesn't own.
    monkeypatch.setattr(app_module, "_register_plugins", lambda app: None)
    return create_app(project_root=tmp_path).openapi()


def _untyped(schema: dict[str, Any] | None, components: dict[str, Any], seen: frozenset[str] = frozenset()) -> bool:
    """Whether ``schema`` says no more than "some JSON": empty, a free-form object, or a list or envelope of one.

    A named schema that refers to itself (a value that is a number, text, or a list or mapping of such
    values) is followed once: meeting it again inside itself adds nothing free-form."""
    while isinstance(schema, dict) and "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        if name in seen:
            return False
        seen = seen | {name}
        schema = components[name]
    if not schema:
        return True
    if "anyOf" in schema:
        return any(_untyped(s, components, seen) for s in schema["anyOf"] if s.get("type") != "null")
    if schema.get("type") == "array":
        return _untyped(schema.get("items"), components, seen)
    props = schema.get("properties")
    if props is not None and set(props) == {"result", "commit_sha"}:  # the Result envelope
        return _untyped(props["result"], components, seen)
    if schema.get("type") == "object" and props is None:
        values = schema.get("additionalProperties", True)
        return values is True or _untyped(values, components, seen)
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


def _listed(path: Path) -> set[str]:
    return {ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")}


def _allowed() -> set[str]:
    return _listed(ALLOWED)


def _refs(node: Any, out: set[str]) -> set[str]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$ref" and isinstance(value, str):
                out.add(value.rsplit("/", 1)[-1])
            else:
                _refs(value, out)
    elif isinstance(node, list):
        for value in node:
            _refs(value, out)
    return out


def _reachable(seeds: set[str], components: dict[str, Any]) -> set[str]:
    seen: set[str] = set()
    todo = list(seeds)
    while todo:
        name = todo.pop()
        if name not in seen:
            seen.add(name)
            todo.extend(_refs(components[name], set()))
    return seen


def response_and_request_schemas(spec: dict[str, Any]) -> tuple[set[str], set[str]]:
    """The component schemas a 2xx response reaches, and those a request (body or parameter) reaches."""
    components = spec.get("components", {}).get("schemas", {})
    responses: set[str] = set()
    requests: set[str] = set()
    for ops in spec["paths"].values():
        for op in ops.values():
            for code, response in op.get("responses", {}).items():
                if code.startswith("2"):
                    _refs(response, responses)
            _refs(op.get("requestBody", {}), requests)
            _refs(op.get("parameters", []), requests)
    return _reachable(responses, components), _reachable(requests, components)


def _as_given() -> set[str]:
    """The models that leave out a field the analysis didn't give (``AsGiven``), by schema name."""
    from latris.operations.specs._formalism import AsGiven

    out, todo = set(), list(AsGiven.__subclasses__())
    while todo:
        cls = todo.pop()
        out.add(cls.__name__)
        todo.extend(cls.__subclasses__())
    return out


def optional_in_responses(spec: dict[str, Any]) -> dict[str, list[str]]:
    """Response-only schemas with a field not marked required (a field with a default, without the flag)."""
    components = spec.get("components", {}).get("schemas", {})
    responses, requests = response_and_request_schemas(spec)
    exempt = _as_given() | set(MAY_LEAVE_OUT)
    out = {}
    for name in sorted(responses - requests - exempt):
        schema = components[name]
        missing = sorted(set(schema.get("properties", {})) - set(schema.get("required", [])))
        if missing:
            out[name] = missing
    return out


def free_form_fields(spec: dict[str, Any]) -> set[str]:
    """``Schema.field`` for each field of a response schema that says no more than "some JSON"."""
    components = spec.get("components", {}).get("schemas", {})
    responses, _ = response_and_request_schemas(spec)
    return {f"{name}.{field}" for name in responses
            for field, prop in components[name].get("properties", {}).items() if _untyped(prop, components)}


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
    # A schema that refers to itself is followed once: typed when what it says outside the loop is, and not otherwise.
    value = {"anyOf": [{"type": "number"}, {"type": "array", "items": {"$ref": "#/components/schemas/Value"}},
                       {"type": "object", "additionalProperties": {"$ref": "#/components/schemas/Value"}}]}
    loose = {"anyOf": [{"type": "object"}, {"type": "array", "items": {"$ref": "#/components/schemas/Loose"}}]}
    comps = {**comps, "Value": value, "Loose": loose}
    assert not _untyped({"type": "object", "additionalProperties": {"$ref": "#/components/schemas/Value"}}, comps)
    assert _untyped({"type": "object", "additionalProperties": {"$ref": "#/components/schemas/Loose"}}, comps)


def test_response_fields_with_defaults_are_required(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    optional = optional_in_responses(_openapi(tmp_path, monkeypatch))
    assert optional == {}, ("always sent, so mark them required: json_schema_serialization_defaults_required on the "
                            f"model (with_config on a dataclass), or MAY_LEAVE_OUT with why: {optional}")


def test_shared_models_keep_one_schema(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The models requests and responses share that have a field with a default stay one schema: those below."""
    spec = _openapi(tmp_path, monkeypatch)
    components = spec["components"]["schemas"]
    responses, requests = response_and_request_schemas(spec)
    shared_optional = {n for n in responses & requests if not n.endswith(("-Input", "-Output"))
                       and set(components[n].get("properties", {})) - set(components[n].get("required", []))}
    # The canvas layout is saved by PUT and read by GET; the flag would rename its types for clients.
    assert shared_optional == {"CanvasLayout", "NodeLayout", "EdgeLayout"}


def test_nested_free_form_fields_only_shrink(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    found = free_form_fields(_openapi(tmp_path, monkeypatch))
    allowed = _listed(FREE_FORM)
    assert sorted(found - allowed) == [], f"type these fields (or, if free-form by nature, say why in {FREE_FORM.name})"
    assert sorted(allowed - found) == [], f"typed now (or gone): take them off {FREE_FORM.name}"


def test_the_flag_detector() -> None:
    spec = {
        "paths": {"/a": {"get": {"responses": {"200": {"content": {"application/json": {
            "schema": {"$ref": "#/components/schemas/Out"}}}}}}},
                  "/b": {"post": {"requestBody": {"content": {"application/json": {
                      "schema": {"$ref": "#/components/schemas/Both"}}}},
                      "responses": {"200": {"content": {"application/json": {
                          "schema": {"$ref": "#/components/schemas/Both"}}}}}}}},
        "components": {"schemas": {
            "Out": {"properties": {"a": {}, "b": {"default": 1}, "inner": {"$ref": "#/components/schemas/Inner"}},
                    "required": ["a", "inner"]},
            "Inner": {"properties": {"c": {"default": []}}},
            "Both": {"properties": {"d": {"default": 0}}},
        }},
    }
    assert optional_in_responses(spec) == {"Out": ["b"], "Inner": ["c"]}
    assert free_form_fields(spec) == {"Out.a"}  # a field with any schema at all is typed
