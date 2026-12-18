"""Checks: is the model well-formed? Each model type's structure, references between the project's files (and
putting right what can be), and stores that contradict each other (``latris check …``, ``/api/checks``).
Facts, with no stage: what a stage asks before the model moves on is ``latris gate``."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from latris.operations.checks.coherence import CoherenceFinding
from latris.operations.checks.integrity import IntegrityProblem
from latris.operations.checks.structure import Structure
from latris.operations.spec import Done, NoInput, OpContext, Opt, operation

STEP = "checks"


class Scores(BaseModel):
    """The two type-free scores, out of 100: factors described (``workshop``), elements cited (``report``)."""

    workshop: int
    report: int


class UndescribedFactor(BaseModel):
    """A factor with no description."""

    id: str
    label: str


class Gaps(BaseModel):
    """The project-wide gaps: the factors with no description, and how many challenges and questions are open
    and how many factors and links cite no source."""

    nodes_without_description: list[UndescribedFactor]
    open_challenges: int
    open_questions: int
    elements_without_evidence: int


class CheckSummary(BaseModel):
    """The two type-free scores, every model type's structure check, and the project-wide gaps."""

    scores: Scores
    model_types: list[Structure]
    gaps: Gaps


@operation("check.summary", cli="check summary", route=("GET", "/api/checks"), step=STEP, output=CheckSummary,
           examples=[{}])
def summary(inp: NoInput, ctx: OpContext) -> CheckSummary:
    """Two type-free scores (workshop: every factor described; report: every element cited), every model
    type's structure check, and the project-wide gaps."""
    from latris.operations.checks.structure import project_summary

    return CheckSummary.model_validate(project_summary(root=ctx.root))


class CheckStructureInput(BaseModel):
    model_type: str | None = Opt(None, "--type", "-t", help="Model type to check (default: every model type the "
                                                             "project is).")
    every_type: bool = Opt(False, "--all", help="Every registered model type, not only the project's.")


def _not_ready(found: list[Structure]) -> int:
    return 0 if all(s.ready for s in found) else 1


def _structure_examples() -> list[dict[str, Any]]:
    from latris.schema.model_types import list_model_types

    return [{}, {"model_type": next(t.id for t in list_model_types() if t.availability == "stable")},
            {"every_type": True}]


@operation("check.structure", cli="check structure", route=("GET", "/api/checks/structure"), step=STEP,
           output=list[Structure], fails_when=_not_ready, examples=_structure_examples)
def structure(inp: CheckStructureInput, ctx: OpContext) -> list[Structure]:
    """Is each model type's structure complete? Lists its problems (gaps block; advisories never do) and its
    score. A project with no type chosen is a model map, with no structure of a type to check.

    Exits 1 while a type checked isn't ready.
    """
    from latris.operations.checks.structure import all_structures, structures

    if inp.every_type and not inp.model_type:
        return list(all_structures(root=ctx.root))
    return list(structures(inp.model_type, root=ctx.root))


class CheckIntegrityInput(BaseModel):
    with_history: bool = Opt(False, "--all", help="Also list history (challenges, findings, signoffs) about "
                                                  "removed elements.")


class CheckIntegrity(BaseModel):
    """Whether every reference resolves (``ok``: no errors), the problems, and how many notes about history
    on removed elements were left out (``hidden``; ``--all`` lists them)."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    ok: bool
    problems: list[IntegrityProblem]
    hidden: int = 0


@operation("check.integrity", cli="check integrity", route=("GET", "/api/checks/integrity"), step=STEP,
           output=CheckIntegrity, fails_when=lambda r: 0 if r.ok else 1, examples=[{}, {"with_history": True}])
def integrity(inp: CheckIntegrityInput, ctx: OpContext) -> CheckIntegrity:
    """Does every reference between the project's files resolve?

    Errors: a link to a missing node, a row about a missing node or link, a citation of a source not in the
    library, a dataset that isn't registered, two nodes with one label, duplicate links, malformed IDs, a
    record about something that was never in the model. Warnings: a source_id that doesn't match its origin
    or doesn't resolve, an over-long stored extract. Exits 1 if there are errors. `latris check fix` puts
    right what can be.
    """
    from latris.operations.checks.integrity import check_integrity

    report = check_integrity(root=ctx.root)
    shown = [p for p in report.problems if inp.with_history or p.severity != "info"]
    return CheckIntegrity(ok=report.ok, problems=shown, hidden=len(report.problems) - len(shown))


class CheckIntegrityFix(BaseModel):
    """``removed``: rows about factors and links that no longer exist; ``resolved``: records whose target was
    kept as text, now pointed at the factor or link it names; ``remaining``: what's still broken (it needs a
    person: a duplicate label, an unknown source…)."""

    removed: int
    resolved: int
    remaining: list[IntegrityProblem]


@operation("check.fix", cli="check fix", route=("POST", "/api/checks/integrity/fix"), step=STEP, mutates=True,
           output=CheckIntegrityFix, examples=[{}])
def fix(inp: NoInput, ctx: OpContext) -> Done[CheckIntegrityFix]:
    """Put right what can be: remove the rows left behind by deleted factors and links (history kept), and
    point records whose target was kept as text at the factor or link it names. Says what's still broken."""
    from latris.operations.checks.integrity import check_integrity, remove_dangling_rows, resolve_unknown_targets

    removed, sha = remove_dangling_rows(root=ctx.root)
    resolved, resolved_sha = resolve_unknown_targets(root=ctx.root)
    return Done(CheckIntegrityFix(removed=removed, resolved=resolved, remaining=check_integrity(root=ctx.root).errors),
                resolved_sha or sha or None)


def _likely(found: list[CoherenceFinding]) -> int:
    return 1 if any(f.severity == "likely" for f in found) else 0


@operation("check.coherence", cli="check coherence", route=("GET", "/api/checks/coherence"), step=STEP,
           output=list[CoherenceFinding], fails_when=_likely, examples=[{}])
def coherence(inp: NoInput, ctx: OpContext) -> list[CoherenceFinding]:
    """Links whose polarity contradicts their description or a simulation's equation. Exits 1 when one likely
    does."""
    from latris.operations.analysis import run_coherence_check

    return list(run_coherence_check(root=ctx.root))
