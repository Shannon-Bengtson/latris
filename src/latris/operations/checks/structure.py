"""The structure check: is each model type's structure complete?

A type's problems are what its formalism's validators report (``Formalism.validators`` over
``Formalism.structure_problems``, plus the two graph checks any type can name: acyclicity and feedback
loops present), the values its links must carry (``ModelTypeSpec.required_model_attributes``), and its
advisories (``Formalism.advisories``, which never block). The score (0–100) is derived from them: 0 on a
structural problem, else the share of links carrying their values. ``ready`` is a score of 100 for a stable
type.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import ConfigDict, with_config

from latris.operations.checks.problem import Problem
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model, load_model_or_default
from latris.schema import Substrate
from latris.schema.model_types import (
    ModelTypeSpec,
    get_model_type,
    list_model_types,
)
from latris.schema.roles import RoleSet

if TYPE_CHECKING:
    from latris.repo.layout import ProjectPaths


@with_config(ConfigDict(json_schema_serialization_defaults_required=True))  # every field is sent
@dataclass
class Structure:
    """One model type's structure check: its problems, the score derived from them, and whether it is ready."""

    model_type: str
    display_name: str
    short_name: str
    description: str
    availability: str  # "stable" | "planned"
    score: int  # 0–100
    ready: bool  # score 100 on a stable type
    problems: list[Problem] = field(default_factory=list)
    summary: str = ""

    @property
    def gaps(self) -> list[Problem]:
        """The problems that block (``severity == "gap"``)."""
        return [p for p in self.problems if p.severity == "gap"]


@dataclass(frozen=True)
class ValidationContext:
    """Everything a structural validator or readiness checker needs.

    Introduced so that future validators (algebraic-loop-free for SD,
    row-stochastic for Markov, etc.) can access roles, parameters, and
    settings without changing every call site.  Existing validators
    simply ignore the fields they don't need.
    """

    substrate: Substrate
    view_entity_ids: list[str]
    view_edge_ids: list[str]
    spec: ModelTypeSpec
    roles: RoleSet
    paths: ProjectPaths
    # Per-check memo: validators that share one expensive analysis (SD) compute it once.
    cache: dict = field(default_factory=dict, compare=False, hash=False)


_Validator = Callable[[ValidationContext], list[Problem]]


# ---------------------------------------------------------------------------
# Structural validators
# ---------------------------------------------------------------------------


def check_acyclicity(ctx: ValidationContext) -> list[Problem]:
    """Check for cycles in the given edges. Returns gaps if cycles exist.

    Filters to causal edges — non-causal kinds (decision_rule, governance,
    flow, ...) are not mechanism and don't count toward DAG acyclicity.
    """
    from latris.operations._graph_checks import find_cycle
    from latris.operations.graph_analysis import causal_edges

    edges_in_view = causal_edges(e for e in ctx.substrate.edges if e.id in ctx.view_edge_ids)
    has_cycle, node_id = find_cycle(edges_in_view)
    if has_cycle and node_id is not None:
        labels = {e.id: e.label for e in ctx.substrate.entities}
        return [
            Problem(
                target_id=node_id,
                label=labels.get(node_id, node_id),
                kind="cycle_detected",
                message="Graph contains a cycle. Remove or redirect edges to make it acyclic.",
            )
        ]
    return []


def check_loops_present(ctx: ValidationContext) -> list[Problem]:
    """Check that ≥1 feedback loop exists. Required for CLDs — loops are the
    defining feature of a Causal Loop Diagram, so an acyclic CLD is treated as
    incomplete.

    Filters to causal edges — a "loop" composed of decision_rule or
    governance edges is policy structure, not feedback mechanism, and
    does not satisfy the CLD readiness gate.
    """
    from latris.operations.feedback import feedback_edges
    from latris.operations.graph_analysis import has_loop

    edges_in_view = feedback_edges([e for e in ctx.substrate.edges if e.id in ctx.view_edge_ids], ctx.paths)
    if not has_loop(edges_in_view):  # one is enough: listing them all can take exponential time (#193)
        return [
            Problem(
                target_id=None,
                label="(model)",
                kind="no_loops",
                message=(
                    "CLD has no feedback loops. Loops are the defining feature "
                    "of CLDs — propose at least one reinforcing or balancing "
                    "loop, or reconsider whether DAG is the appropriate model "
                    "type."
                ),
            )
        ]
    return []


def _formalism_validator(model_type: str, kinds: tuple[str, ...]) -> _Validator:
    """A structural validator for a registered formalism: its problems of these kinds.

    The formalism's structure is analysed once per readiness check (ctx.cache) however many of its
    validators run.
    """
    from latris.operations import formalisms

    plugin = formalisms.get(model_type)

    def check(ctx: ValidationContext) -> list[Problem]:
        if plugin is None or plugin.structure_problems is None:
            raise ValueError(f"{model_type!r} declares validators but no structure_problems")
        key = f"{model_type}_problems"
        if key not in ctx.cache:
            ctx.cache[key] = plugin.structure_problems(ctx.paths.root)
        labels = formalisms.problem_labels(ctx.substrate)
        return [
            Problem(p.target_id, p.kind, p.message, p.severity,
                    label=p.label or labels.get(p.target_id or "", plugin.whole_label), fix=p.fix)
            for p in ctx.cache[key]
            if p.kind in kinds
        ]

    return check


def _formalism_validators() -> dict[str, _Validator]:
    from latris.operations import formalisms

    return {
        name: _formalism_validator(f.model_type, kinds)
        for f in formalisms.all_formalisms()
        for name, kinds in f.validators.items()
    }


# The two graph checks any type can name (``ModelTypeSpec.structural_validators``); every other validator is
# declared by a type's formalism (``Formalism.validators``).
STRUCTURAL_VALIDATORS: dict[str, _Validator] = {
    "acyclicity": check_acyclicity,
    "loops_present": check_loops_present,
}
STRUCTURAL_VALIDATORS.update(_formalism_validators())


# ---------------------------------------------------------------------------
# Attribute checkers
# ---------------------------------------------------------------------------


def _check_model_attributes(
    spec: ModelTypeSpec,
    paths: ProjectPaths,
    edge_ids: set[str],
    entity_ids: set[str],
    substrate: Substrate,
    *,
    attribute_names: tuple[str, ...] | None = None,
) -> tuple[int, int, list[Problem]]:
    """Check model-specific attributes. Returns (met, total, gaps).

    When *attribute_names* is ``None`` (default) the check uses
    ``spec.required_model_attributes`` (Build→Analyse gate).  Callers
    that need a stricter check (e.g. Analyse→Interpret) pass
    ``spec.model_attributes`` explicitly.
    """
    attrs_to_check = attribute_names if attribute_names is not None else spec.required_model_attributes
    if not attrs_to_check:
        return 0, 0, []

    from latris.operations import formalisms

    labels = {e.id: e.label for e in substrate.entities}
    labels.update({e.id: f"{e.from_id[:8]}→{e.to_id[:8]}" for e in substrate.edges})

    total = 0
    met = 0
    gaps: list[Problem] = []

    for attr_name in attrs_to_check:
        kept = formalisms.link_store(attr_name)
        if kept is None:
            continue
        model_cls = kept.set_model

        file_path = paths.view_attribute_path(spec.id, attr_name)
        store = model_cls() if not file_path.exists() else load_model(model_cls, file_path)
        has_attr = {e.target_id for e in store.entries if e.attribute == attr_name}

        # All current model attributes (polarity, weight) apply to edges.
        target_ids = edge_ids
        for tid in target_ids:
            total += 1
            if tid in has_attr:
                met += 1
            else:
                gaps.append(
                    Problem(
                        target_id=tid,
                        label=labels.get(tid, tid),
                        kind=f"missing_{attr_name}",
                        message=f"Missing {attr_name} attribute.",
                    )
                )

    return met, total, gaps


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def structure(model_type: str, *, root: Path | None = None) -> Structure:
    """One model type's structure check."""
    from latris.operations import formalisms
    from latris.operations.membership import check_scope

    spec = get_model_type(model_type)

    def result(score: int, problems: list[Problem], summary: str) -> Structure:
        return Structure(
            model_type=spec.id, display_name=spec.display_name, short_name=spec.short_name,
            description=spec.description, availability=spec.availability, score=score,
            ready=score == 100 and spec.availability == "stable", problems=problems, summary=summary,
        )

    if spec.availability == "planned":
        return result(0, [], "Planned for a future release.")

    paths = require_project(root)
    substrate = load_model(Substrate, paths.conceptual_yaml)

    # What this model type is made of (operations/membership.py) — so a loop map's feedback
    # loops don't count as cycles in a network that shares its map.
    scope = check_scope(paths, spec.id)
    if scope is None:
        entity_ids = {e.id for e in substrate.entities}
        edge_ids = {e.id for e in substrate.edges}
    else:
        entity_ids, edge_ids = set(scope.entity_ids), set(scope.edge_ids)

    ctx = ValidationContext(
        substrate=substrate,
        # in the map's order, so what a check names first (the factor a cycle is reported at) is the same
        # on every run
        view_entity_ids=[e.id for e in substrate.entities if e.id in entity_ids],
        view_edge_ids=[e.id for e in substrate.edges if e.id in edge_ids],
        spec=spec,
        roles=load_model_or_default(RoleSet, paths.role_path(spec.id)),
        paths=paths,
    )

    # 1. Structural validators
    problems: list[Problem] = []
    for validator_name in spec.structural_validators:
        validator_fn = STRUCTURAL_VALIDATORS.get(validator_name)
        if validator_fn is not None:
            problems.extend(validator_fn(ctx))
    plugin = formalisms.get(spec.id)
    if scope is not None and plugin and plugin.empty_scope_gap and not scope.entity_ids:
        kind, message = plugin.empty_scope_gap
        problems.append(Problem(None, kind, message, label="(model)"))
    structural_ok = not problems

    # 2. The values its links must carry
    attr_met, attr_total, attr_problems = _check_model_attributes(spec, paths, edge_ids, entity_ids, substrate)
    problems.extend(attr_problems)

    # 3. What is worth knowing and never blocks
    if plugin and plugin.advisories:
        problems.extend(plugin.advisories(paths.root))

    if not structural_ok:
        score = 0  # a structural problem is 0 whatever the links carry
    elif attr_total == 0:
        score = 100
    else:
        score = int(100 * attr_met / attr_total)

    if score == 100 and spec.availability == "stable":
        summary = f"Ready: the {spec.display_name} structure is complete."
    else:
        parts = []
        if not structural_ok:
            parts.append("structural constraint violation")
        if attr_problems:
            parts.append(f"{len(attr_problems)} element(s) missing required attributes")
        summary = f"Not complete: {'; '.join(parts)}." if parts else "Not complete."
    return result(score, problems, summary)


def unset_values(model_type: str, *, root: Path | None = None) -> list[Problem]:
    """Every link value the type can carry that isn't set (a CLD's polarity, an FCM's weight): what the gate
    into Analyse asks for, beyond the values the structure check requires."""
    spec = get_model_type(model_type)
    paths = require_project(root)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    _met, _total, problems = _check_model_attributes(
        spec, paths, {e.id for e in substrate.edges}, {e.id for e in substrate.entities}, substrate,
        attribute_names=spec.model_attributes,
    )
    return problems


def structures(model_type: str | None = None, *, root: Path | None = None) -> list[Structure]:
    """The structure check of ``model_type``, or of every model type the project is (none: a model map)."""
    if model_type:
        return [structure(model_type, root=root)]
    from latris.schema import ProjectFoundation

    paths = require_project(root)
    selected = load_model(ProjectFoundation, paths.project_yaml).selected_model_types
    return [structure(t, root=paths.root) for t in selected]


def all_structures(*, root: Path | None = None, include_planned: bool = True) -> list[Structure]:
    """Every registered model type's structure check."""
    return [structure(spec.id, root=root) for spec in list_model_types(include_planned=include_planned)]


def project_summary(*, root: Path | None = None) -> dict:
    """The project-wide summary behind ``GET /api/checks``.

    Two type-free scores (workshop: every factor described; report: every element cited), every model
    type's readiness, and the project-wide gaps. What a type needs of its links (a CLD's polarity, an
    FCM's weight) is that type's own readiness, under ``model_types``, never a score of its own here.
    """
    from dataclasses import asdict

    from latris.schema import ChallengeLog, DescriptionSet, EvidenceLog, QuestionLog

    paths = require_project(root)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    descriptions = load_model(DescriptionSet, paths.descriptions_yaml)
    evidence = load_model(EvidenceLog, paths.evidence_yaml)
    challenges = load_model(ChallengeLog, paths.challenges_yaml)
    questions = load_model(QuestionLog, paths.questions_yaml)

    entity_ids = {e.id for e in substrate.entities}
    all_ids = entity_ids | {e.id for e in substrate.edges}
    desc_ids = {e.target_id for e in descriptions.entries}
    evidence_ids = {e.target_id for e in evidence.entries}

    return {
        "scores": {
            "workshop": int(100 * len(desc_ids & entity_ids) / max(len(entity_ids), 1)),
            "report": int(100 * len(evidence_ids & all_ids) / max(len(all_ids), 1)),
        },
        "model_types": [asdict(r) for r in all_structures(root=paths.root)],
        "gaps": {
            "nodes_without_description": [
                {"id": e.id, "label": e.label} for e in substrate.entities if e.id not in desc_ids
            ],
            "open_challenges": sum(1 for c in challenges.entries if c.state == "open"),
            "open_questions": sum(1 for q in questions.entries if q.stands),
            "elements_without_evidence": len(all_ids - evidence_ids),
        },
    }


