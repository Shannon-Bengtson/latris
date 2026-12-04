"""An import changes nothing: what a model says about where each thing came from, and who checked it,
is the same after it is brought into another project as it was in the one it was taken from.

Each example model is built by one person, who checks everything that can be checked. It is exported as a
build spec (what a share link carries and what ``latris export spec`` writes) and built again somewhere
else, by an AI agent's session under another name: the hardest case, since an agent's own work is
recorded as proposed and never as checked. Every thing must still say what it said: its origin, the person
who checked it and when, and for an entry the person responsible for it. A check that came this way says
which model it was made in.

``GAPS`` lists the files where that doesn't hold yet, each with why; the list only shrinks
(docs/engineering/PROVENANCE.md → "Taken from somewhere else", #147).
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from latris.operations import datasets, maturity
from latris.operations.build import build_from_spec, load_spec
from latris.operations.init import init_project
from latris.operations.project import update_selected_models
from latris.operations.share_link import export_spec
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model, load_raw
from latris.schema import ReferenceLibrary, Substrate
from latris.testing import EXAMPLES, EXAMPLES_DIR, example_spec_text

MADE_IN = "The maker's model (test)"

# Files whose blocks an import doesn't keep yet. Remove a line when it does; never add one.
GAPS: dict[str, str] = {}

# Not the model: what was run and recorded (re-run or carried on its own terms), the registered data, and
# the app's own state.
_NOT_COMPARED = ("analysis/", "ai/", "data/", "datasets/", ".graph-tooling/", "interpretation/", "findings")


def _as(monkeypatch: pytest.MonkeyPatch, name: str, *, agent: bool) -> None:
    for var in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(var, name)
    for var in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(var, f"{name.lower().replace(' ', '.')}@example.invalid")
    if agent:
        monkeypatch.setenv("LATRIS_DEFAULT_ORIGIN", "ai-proposed")
    else:
        monkeypatch.delenv("LATRIS_DEFAULT_ORIGIN", raising=False)


def _all_verified(model: Any) -> Any:
    """The spec with every value that can be marked verified marked so."""
    if isinstance(model, list):
        return [_all_verified(x) for x in model]
    if not isinstance(model, BaseModel):
        return model
    update = {name: _all_verified(getattr(model, name)) for name in type(model).model_fields}
    if "verified" in type(model).model_fields:
        update["verified"] = True
    return model.model_copy(update=update)


def _new_project(name: str, root: Path) -> None:
    example = EXAMPLES[name]
    init_project(root, statement=example.question, name=name)
    update_selected_models(list(example.model_types), root=root)
    for dataset, file in example.datasets.items():
        datasets.upload_dataset(EXAMPLES_DIR / file, name=dataset, root=root)


def _blocks(root: Path) -> dict[str, Counter]:
    """Per file, what each thing in it says of itself: origin, who checked it and when, who wrote it."""
    out: dict[str, Counter] = {}

    def walk(node: Any, found: Counter) -> None:
        if isinstance(node, dict):
            if "origin" in node:
                check = node.get("checked") or {}
                author = (node.get("author") or {}).get("name") if "statement" in node else None
                found[(node["origin"], (check.get("author") or {}).get("name"), str(check.get("at")), author)] += 1
            for value in node.values():
                walk(value, found)
        elif isinstance(node, list):
            for value in node:
                walk(value, found)

    for path in sorted(root.rglob("*.yaml")):
        rel = path.relative_to(root).as_posix()
        if rel.startswith((".git/", *_NOT_COMPARED)) or "/.git/" in rel:
            continue
        found: Counter = Counter()
        walk(load_raw(path), found)
        if found:
            out[rel] = found
    return out


def _where_checks_were_made(root: Path) -> set[str | None]:
    out: set[str | None] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("checked"), dict):
                out.add(node["checked"].get("given_in"))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for path in root.rglob("*.yaml"):
        if "/.git/" not in path.as_posix():
            walk(load_raw(path))
    return out


def _round_trip(name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    made, opened = tmp_path / "made", tmp_path / "opened"
    _as(monkeypatch, "Maker Person", agent=False)
    _new_project(name, made)
    build_from_spec(_all_verified(load_spec(example_spec_text(name))), run_analyses=False, root=made)
    paths = require_project(made)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    for thing in [*substrate.entities, *substrate.edges, *load_model(ReferenceLibrary, paths.references_yaml).entries]:
        maturity.mark_checked(thing.id, root=made)
    _, spec = export_spec(root=made)

    _as(monkeypatch, "Opening Agent", agent=True)
    _new_project(name, opened)
    build_from_spec(spec, verified_by="ai", run_analyses=False, checks_from=MADE_IN, root=opened)
    return made, opened


@pytest.mark.parametrize("name", sorted(EXAMPLES))
def test_an_import_changes_nothing(name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    made, opened = _round_trip(name, tmp_path, monkeypatch)
    before, after = _blocks(made), _blocks(opened)
    assert any(key[1] for found in before.values() for key in found), "the made model has no checks to keep"
    changed = {f: (dict(before.get(f, {})), dict(after.get(f, {})))
               for f in sorted(set(before) | set(after)) if before.get(f) != after.get(f) and f not in GAPS}
    assert not changed, f"the import changed what these say of themselves (was, is): {changed}"
    assert _where_checks_were_made(opened) == {MADE_IN}


def test_the_gap_list_only_shrinks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    still: set[str] = set()
    for name in sorted(EXAMPLES) if GAPS else ():
        made, opened = _round_trip(name, tmp_path / name, monkeypatch)
        before, after = _blocks(made), _blocks(opened)
        still |= {f for f in GAPS if before.get(f) != after.get(f)}
    assert set(GAPS) == still, f"these are kept now; take them off GAPS: {sorted(set(GAPS) - still)}"


def test_an_agents_own_build_brings_no_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without an import, an agent's build keeps none of the checks a spec states: it could state any."""
    _as(monkeypatch, "Maker Person", agent=False)
    _new_project("fault_tree", tmp_path / "made")
    build_from_spec(_all_verified(load_spec(example_spec_text("fault_tree"))), run_analyses=False,
                    root=tmp_path / "made")
    _, spec = export_spec(root=tmp_path / "made")
    _as(monkeypatch, "Opening Agent", agent=True)
    _new_project("fault_tree", tmp_path / "opened")
    built = build_from_spec(spec, verified_by="ai", run_analyses=False, root=tmp_path / "opened")
    assert _where_checks_were_made(tmp_path / "opened") == set()
    assert any("were not kept" in line for line in built.info)


def test_a_persons_build_keeps_them_as_made_in_the_spec(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _as(monkeypatch, "Maker Person", agent=False)
    _new_project("fault_tree", tmp_path / "made")
    build_from_spec(_all_verified(load_spec(example_spec_text("fault_tree"))), run_analyses=False,
                    root=tmp_path / "made")
    _, spec = export_spec(root=tmp_path / "made")
    _as(monkeypatch, "Second Person", agent=False)
    _new_project("fault_tree", tmp_path / "opened")
    build_from_spec(spec, run_analyses=False, root=tmp_path / "opened")
    assert _where_checks_were_made(tmp_path / "opened") == {"fault_tree"}
    names = {key[1] for found in _blocks(tmp_path / "opened").values() for key in found if key[1]}
    assert names == {"Maker Person"}


def _made_with_closures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN202
    """A fault tree a person built, with a withdrawn assumption, an answered question, two sign-offs
    (one since withdrawn) and one gate marked as an AI's proposal."""
    from latris.operations import fault_tree, provenance
    from latris.schema.common import stamped_as

    made = tmp_path / "made"
    _as(monkeypatch, "Maker Person", agent=False)
    _new_project("fault_tree", made)
    build_from_spec(load_spec(example_spec_text("fault_tree")), run_analyses=False, root=made)
    paths = require_project(made)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    gate = next(iter(load_raw(paths.root / "views/parameters/fault_tree-gate.yaml")["entries"]))
    label = next(e.label for e in substrate.entities if e.id == gate["target_id"])
    a, _ = provenance.add_assumption("Pumps fail independently.", "No shared supply.", root=made)
    provenance.close_entry(a.id, rationale="They share a supply.", root=made)
    q, _ = provenance.add_question("Is the valve tested yearly?", root=made)
    provenance.close_entry(q.id, outcome="answered", rationale="Yes, per the log.", root=made)
    other = next(e for e in substrate.entities if e.id != gate["target_id"])
    maturity.approve(other.id, role="Engineer", root=made)
    maturity.approve(gate["target_id"], root=made)
    with stamped_as("ai-proposed"):
        fault_tree.set_gate(label, "and" if gate["gate"] == "or" else "or", root=made)
    maturity.propose(gate["target_id"], root=made)  # withdraws the second sign-off
    return made, label, other.label


def _said(root: Path) -> dict[str, Any]:
    from latris.operations import provenance
    from latris.schema import Assumption, Question, Signoff

    paths = require_project(root)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    labels = {e.id: e.label for e in substrate.entities}

    def closed(e: Any) -> Any:
        return e.closed and (e.closed.outcome, e.closed.rationale, e.closed.author.name, e.closed.at)

    return {
        "assumptions": [(e.statement, e.author.name, closed(e)) for e in provenance.load_entries(paths, Assumption).entries],
        "questions": [(e.statement, closed(e)) for e in provenance.load_entries(paths, Question).entries],
        "signoffs": sorted((labels.get(s.target_id), s.role, s.author.name, s.signed_at,
                            closed(s) and closed(s)[0],
                            s.closed is None and s.fingerprint == maturity.signoff_fingerprint(s.target_id, paths))
                           for s in provenance.load_entries(paths, Signoff).entries),
        "gates": [(labels[g["target_id"]], g["origin"])
                  for g in load_raw(paths.root / "views/parameters/fault_tree-gate.yaml")["entries"]],
    }


def test_closed_entries_signoffs_and_a_gates_own_origin_travel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    made, gate, other = _made_with_closures(tmp_path, monkeypatch)
    before = _said(made)
    assert any(c for _, _, c in before["assumptions"]) and len(before["signoffs"]) == 2
    assert {o for _, o in before["gates"]} == {"human-direct", "ai-proposed"}
    assert sorted(s[-1] for s in before["signoffs"]) == [False, True]
    _, spec = export_spec(root=made)
    assert [(o.target, o.origin) for o in spec.origins if o.attribute == "gate"] == [(gate, "ai-proposed")]

    _as(monkeypatch, "Opening Agent", agent=True)
    _new_project("fault_tree", tmp_path / "opened")
    build_from_spec(spec, verified_by="ai", run_analyses=False, checks_from=MADE_IN, root=tmp_path / "opened")
    assert _said(tmp_path / "opened") == before
    assert maturity.rung(other, root=tmp_path / "opened") == "signed-off"
    assert maturity.rung(gate, root=tmp_path / "opened") != "signed-off"


def test_an_agents_own_build_keeps_no_closure_and_no_signoff(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    made, _, _ = _made_with_closures(tmp_path, monkeypatch)
    _, spec = export_spec(root=made)
    _as(monkeypatch, "Opening Agent", agent=True)
    _new_project("fault_tree", tmp_path / "opened")
    built = build_from_spec(spec, verified_by="ai", run_analyses=False, root=tmp_path / "opened")
    said = _said(tmp_path / "opened")
    assert said["signoffs"] == [] and not any(c for _, _, c in said["assumptions"])
    assert not any(c for _, c in said["questions"])
    assert any("were left out" in line for line in built.info)


def test_every_spec_value_is_checked_through_the_one_function() -> None:
    """A carried check lasts until the next item is written, so every ``checked=`` a model type's spec
    code passes must come from ``spec_checked`` (or the local ``checked`` that wraps it)."""
    wrong: list[str] = []
    folder = Path(__file__).parents[2] / "src" / "latris" / "operations" / "formalisms"
    for path in sorted(folder.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            for kw in getattr(node, "keywords", []) if isinstance(node, ast.Call) else []:
                if kw.arg != "checked":
                    continue
                value = kw.value
                name = value.func.id if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) else None
                if name not in {"spec_checked", "checked", "spec_check_of"}:
                    wrong.append(f"{path.name}:{kw.value.lineno}")
    assert not wrong, f"pass checked=spec_checked(item, verified_by): {wrong}"
