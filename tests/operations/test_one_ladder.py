"""Guard: one ladder.

How far a thing has been accepted is one of three rungs (proposed, checked, signed off), read from
its ``checked`` field and the sign-offs about it by ``operations/maturity.py``, and stored nowhere.
Design: docs/engineering/PROVENANCE.md → "One ladder" and "Guards".
"""

from __future__ import annotations

import ast
import importlib
import inspect
import pkgutil
from pathlib import Path

import pytest
from pydantic import BaseModel

import latris
import latris.schema
from latris.operations import evidence as evidence_ops
from latris.operations import references as ref_ops
from latris.operations.init import init_project
from latris.operations.nodes import add_node
from latris.schema import Check, HumanActor
from latris.schema.maturity import MATURITY_ORDER

PACKAGE = Path(latris.__file__).parent

# A stored field that would say a second time how far a thing has been accepted.
SECOND_LADDERS = {"maturity", "verification", "status", "approved", "approval", "verified", "reviewed", "signed_off"}

# Fields with one of those names that say something else, with what they say. This list only shrinks.
NOT_A_RUNG = {
    "bow_tie.BTBarrierEntry": "status: whether a barrier is in place, degraded or missing",
}


def _stored_models() -> dict[str, type[BaseModel]]:
    found = {}
    for info in pkgutil.iter_modules(latris.schema.__path__):
        if info.name == "build_spec":  # what a person or an agent writes, not what is stored
            continue
        module = importlib.import_module(f"latris.schema.{info.name}")
        for name, obj in vars(module).items():
            if inspect.isclass(obj) and issubclass(obj, BaseModel) and obj.__module__ == module.__name__:
                found[f"{info.name}.{name}"] = obj
    return found


def test_nothing_stores_a_rung_or_an_approval_flag() -> None:
    storing = {name for name, model in _stored_models().items() if SECOND_LADDERS & set(model.model_fields)}
    assert storing == set(NOT_A_RUNG), (
        "the rung is read from `checked` and the sign-offs (operations/maturity.py), never stored; "
        "NOT_A_RUNG only shrinks"
    )


def test_only_a_person_checks() -> None:
    assert Check.model_fields["author"].annotation is HumanActor


# ── Only operations/maturity.py computes a rung ─────────────────────────


def _is_rung(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value in MATURITY_ORDER


def _yields_a_rung(tree: ast.AST) -> list[int]:
    """Lines where a rung is worked out: a choice between two rungs' names, or the top rung produced as
    a value (returned or assigned). Comparing with a rung, or using one as a key or a default, is
    reading it. "checked" and "proposed" alone are ordinary words, so they are not looked for."""
    lines = []
    for node in ast.walk(tree):
        if isinstance(node, ast.IfExp) and _is_rung(node.body) and _is_rung(node.orelse) or (
            isinstance(node, ast.Return | ast.Assign)
            and isinstance(node.value, ast.Constant)
            and node.value.value == MATURITY_ORDER[-1]
        ):
            lines.append(node.lineno)
    return sorted(set(lines))


# Modules that produce a rung's name themselves, with the reason. This list only shrinks.
RUNGS_ELSEWHERE: dict[str, str] = {}


def test_only_the_ladder_module_computes_a_rung() -> None:
    found = {}
    for path in sorted(PACKAGE.rglob("*.py")):
        rel = path.relative_to(PACKAGE).as_posix()
        if rel == "operations/maturity.py" or rel.startswith("schema/"):
            continue
        lines = _yields_a_rung(ast.parse(path.read_text(encoding="utf-8")))
        if lines:
            found[rel] = lines
    assert set(found) == set(RUNGS_ELSEWHERE), (
        f"ask operations/maturity.py for a thing's rung (Ladder.rung, rungs, describe); found: {found}"
    )


def test_the_guard_tells_computing_a_rung_from_reading_one() -> None:
    computing = ast.parse("def f(t):\n    return 'checked' if t.checked else 'proposed'")
    assigning = ast.parse("rung = 'signed-off'")
    reading = ast.parse(
        "if rung == 'signed-off':\n    colour = STYLE['checked']\nok = at_least(rung, 'checked')\n"
        "word = 'checked' if row['checked'] else 'not checked'\nstatus = 'checked'"
    )
    assert _yields_a_rung(computing) and _yields_a_rung(assigning)
    assert _yields_a_rung(reading) == []


# ── Evidence: the citation check is the check ───────────────────────────


@pytest.fixture
def cited(tmp_path: Path, git_identity: None) -> tuple[Path, str]:
    paths = init_project(tmp_path / "demo", statement="A demo.")
    node, _ = add_node("Price", root=paths.root)
    ref_ops.add_reference("smith2020", title="Prices", root=paths.root)
    evidence_ops.add_evidence(node.id, "existence", "smith2020", notes="The headline estimate.", root=paths.root)
    return paths.root, node.id


def _check(root: Path, node_id: str, verdict: str, **kw):
    link, _ = evidence_ops.set_evidence_support_verdict(
        node_id, "existence", "smith2020", new_verdict=verdict, rationale=kw.pop("rationale", "read it"),
        root=root, **kw,
    )
    return link


def test_a_citation_starts_unchecked(cited) -> None:
    root, node_id = cited
    (link,) = [e for e in evidence_ops._entries.load_entries(_paths(root), evidence_ops.Evidence).entries]
    assert link.id.startswith("evidence_") and link.author.name
    assert (link.statement, link.rationale, link.checked) == ("The headline estimate.", "", None)


def test_a_persons_citation_check_is_the_check(cited) -> None:
    root, node_id = cited
    link = _check(root, node_id, "supports", checked_by="human", rationale="section 3 says so")
    assert link.checked is not None and link.checked.author.name == link.author.name
    assert link.statement == "The headline estimate."  # the citer's note is left as written
    assert link.rationale == "verdict unverified → supports (checked by a person): section 3 says so"


def test_an_ais_check_is_not_a_persons(cited) -> None:
    root, node_id = cited
    link = _check(root, node_id, "orthogonal", checked_by="ai")
    assert link.support_verdict == "orthogonal" and link.checked is None


def test_changing_the_verdict_clears_a_persons_check(cited) -> None:
    root, node_id = cited
    assert _check(root, node_id, "supports", checked_by="human").checked is not None
    link = _check(root, node_id, "orthogonal", checked_by="ai", rationale="on a second read")
    assert link.checked is None
    assert link.rationale.splitlines() == [
        "verdict unverified → supports (checked by a person): read it",
        "verdict supports → orthogonal (checked by an AI): on a second read",
    ]
    # Taking the verdict back is not a check either.
    assert _check(root, node_id, "unverified", checked_by="human").checked is None


def test_an_ai_confirming_a_persons_verdict_leaves_their_check(cited) -> None:
    root, node_id = cited
    ref_ops.set_source_snapshot(
        "smith2020", retrieval_url="https://example.org/prices",
        extract="Across forty markets, higher prices were followed by lower demand within a quarter.", root=root,
    )
    mine = _check(root, node_id, "supports", checked_by="human").checked
    link = _check(
        root, node_id, "supports", checked_by="ai", rationale="found the passage",
        quote="higher prices were followed by lower demand",
    )
    assert link.quote_verified is True and link.checked == mine
    assert len(link.rationale.splitlines()) == 2


def _paths(root: Path):
    from latris.repo.layout import ProjectPaths

    return ProjectPaths(root)
