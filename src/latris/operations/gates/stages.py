"""Each gate: what moving from one stage to the next asks of the model.

One function per gate, keyed by the stage it leads into. Each composes the checks (``operations/checks``)
with what the stage before it should have left behind: a question, a connected map, values, recorded
results, tests, an interpretation.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from latris.operations.gates.item import Gate, GateItem, light_of
from latris.repo.yaml_io import load_model
from latris.schema import Substrate

if TYPE_CHECKING:
    from latris.repo.layout import ProjectPaths

_MIN_FACTORS = 3


def _selected(paths: ProjectPaths) -> list[str]:
    from latris.schema import ProjectFoundation

    return list(load_model(ProjectFoundation, paths.project_yaml).selected_model_types)


def into_build(paths: ProjectPaths, model_type: str | None = None) -> Gate:
    """Frame → Build: a modelling question is set."""
    from latris.schema import ProjectFoundation

    foundation = load_model(ProjectFoundation, paths.project_yaml)
    if not (foundation.statement and foundation.statement.strip()):
        return Gate("frame", "build", "red", "Define a modelling question to begin.", [GateItem(
            "no_question", "No modelling question is set.", fix="Set the modelling question in Frame.",
            command='latris project set-question "…"', area="frame", blocks=True,
        )])
    return Gate("frame", "build", "green", "Ready to build.")


def into_formalise(paths: ProjectPaths, model_type: str | None = None) -> Gate:
    """Build → Formalise: a minimal, connected model map.

    At least ``_MIN_FACTORS`` factors in one weakly-connected network (no orphans, no separate groups), unless
    every selected model type is one without links (MCDA, ACH, event tree) or one whose links come from its
    own values (an equation model's formulas add them in Formalise). Factors with a role in a selected formal
    type are left out of the network check.
    """
    from latris.operations import formalisms
    from latris.operations.graph_analysis import weakly_connected_components

    def gate(light: str, summary: str, items: list[GateItem] | None = None) -> Gate:
        return Gate("build", "formalise", light, summary, items or [])  # type: ignore[arg-type]

    substrate = load_model(Substrate, paths.conceptual_yaml)
    n = len(substrate.entities)
    if n < _MIN_FACTORS:
        return gate("red", "Build a minimal model map before formalising.", [GateItem(
            "too_few_factors", f"Add at least {_MIN_FACTORS} factors (currently {n}).",
            fix="Add factors to the model map.", command='latris node add "…"', area="links", blocks=True,
        )])

    selected = _selected(paths)
    link_free = [t for t in selected if (f := formalisms.get(t)) is not None
                 and (not f.connected_structure or f.links_from_values)]
    if selected and len(link_free) == len(selected):
        return gate("green", "Ready to formalise (these model types don't need links drawn between factors first).")

    # A factor with a role in a selected formal type isn't an orphan of the Build network: a link-free
    # type's elements (an MCDA option, an event tree's heading) are unlinked by nature, and a factor
    # being formalised (an SD stock just added in Formalise) has its missing links reported by that
    # type's own structure check. Only the causal maps' roles ("outcome") leave a factor in the network check.
    claimed = [t for t in selected if not ((f := formalisms.get(t)) and f.whole_map)]
    elements: set[str] = set()
    if claimed:
        from latris.schema.roles import RoleSet

        elements = {
            r.target_id
            for t in claimed
            if paths.role_path(t).exists()
            for r in load_model(RoleSet, paths.role_path(t)).entries
        }

    label = {e.id: e.label for e in substrate.entities}
    # Connectivity is read on the whole map, then a group made only of such elements is set aside. Taking
    # the elements (and their links) out first would cut a connected map in two wherever one of them sat
    # between two other factors.
    components = [
        c for c in weakly_connected_components([e.id for e in substrate.entities], substrate.edges)
        if not all(nid in elements for nid in c)
    ]
    if len(components) > 1:
        if all(len(c) == 1 for c in components):
            return gate("red", "Connect your factors into a single network before formalising.", [GateItem(
                "not_linked", "No factors are linked yet.", fix="Add links between the factors.",
                command='latris edge add "A" "B"', area="links", blocks=True,
            )])
        _main, *rest = sorted(components, key=len, reverse=True)
        orphans = [nid for comp in rest for nid in comp]
        names = [label.get(nid, nid) for nid in orphans]
        return gate("red", "Connect all factors into a single network before formalising.", [GateItem(
            "unconnected", f"Not connected to the main network: {', '.join(names)}",
            fix="Link each to the rest of the map, or remove it.", command='latris edge add "A" "B"',
            area="links", count=len(orphans), examples=names[:5], target_ids=orphans, blocks=True,
        )])
    return gate("green", "Structure is connected — ready to formalise.")


def into_analyse(paths: ProjectPaths, model_type: str | None = None) -> Gate:
    """Formalise → Analyse: at least one selected model type is complete — its structure check passes and
    every value its links can carry is set (polarity on every CLD link)."""
    from latris.operations.checks.structure import structure, unset_values
    from latris.schema.model_types import get_model_type

    selected = [model_type] if model_type else _selected(paths)
    if not selected:
        return Gate("formalise", "analyse", "red", "Select and parameterise at least one model type.", [GateItem(
            "no_model_type", "No model types selected.", fix="Choose the model types this model is.",
            command="latris project choose <type>", area="approach", blocks=True,
        )])

    ready: list[str] = []
    items: list[GateItem] = []
    for mid in selected:
        spec = get_model_type(mid)
        if spec.availability == "planned":
            continue
        checked = structure(mid, root=paths.root)
        values = {f"missing_{a}" for a in spec.model_attributes}
        structural = [p for p in checked.gaps if p.kind not in values]
        unset = unset_values(mid, root=paths.root)
        if not structural and not unset:
            ready.append(spec.short_name)
            continue
        command = f"latris check structure --type {mid}"
        if structural:
            items.append(GateItem(
                "model_incomplete", f"{spec.short_name}: structural constraint violation.",
                fix=structural[0].message, command=command, model_type=mid, count=len(structural),
                examples=[p.label for p in structural[:5] if p.label],
                target_ids=[p.target_id for p in structural if p.target_id],
            ))
        if unset:
            items.append(GateItem(
                "model_incomplete", f"{spec.short_name}: {len(unset)} link(s) missing values.",
                fix=f"Set the {', '.join(spec.model_attributes)} on every link.", command=command, model_type=mid,
                count=len(unset), examples=[p.label for p in unset[:5]],
                target_ids=[p.target_id for p in unset if p.target_id],
            ))
    if not ready:
        for i in items:
            i.blocks = True
        return Gate("formalise", "analyse", "red", "Parameterise a model before analysing.", items, selected)
    if items:
        return Gate("formalise", "analyse", "yellow",
                    f"Ready ({', '.join(ready)}); gaps in {', '.join(sorted({i.model_type or '' for i in items}))}.",
                    items, selected)
    return Gate("formalise", "analyse", "green", "Model fully parameterised — ready to analyse.", [], selected)


def into_test(paths: ProjectPaths, model_type: str | None = None) -> Gate:
    """Analyse → Test: never blocks; yellow while nothing from Analyse is kept (no recorded finding and no
    recorded result)."""
    from latris.operations.analysis_results import list_results
    from latris.operations.findings import iter_findings

    if next(iter(iter_findings(root=paths.root)), None) is None and not list_results(root=paths.root):
        return Gate("analyse", "test", "yellow", "Nothing from the analysis has been recorded yet.", [GateItem(
            "nothing_recorded", "Nothing from the analysis has been recorded yet.",
            fix="Record what the analysis showed, or run a recorded analysis, so the interpretation has "
                "something to stand on.",
            command="latris finding add", area="findings",
        )])
    return Gate("analyse", "test", "green", "Ready to test.")


def into_interpret(paths: ProjectPaths, model_type: str | None = None) -> Gate:
    """Test → Interpret: the tests (never blocking: yellow says what the report will say) and the variables
    the completeness check found missing (blocking where the project's ``completeness_gate_blocking`` is set).
    Prose generation refuses while this gate has a blocking item (``operations.interpret.generate_prose``)."""
    from latris.operations import model_tests
    from latris.operations.completeness import gate_items

    found = model_tests.standings(root=paths.root)
    count = {state: sum(1 for s in found if s.state == state) for state in ("failed", "inconclusive", "not-run")}
    items: list[GateItem] = []
    if not found:
        items.append(GateItem("no_tests", "No tests are recorded, and the report will say so.",
                          fix="Record what the model must do (`latris test kinds` lists the kinds).",
                          command="latris test add", area="tests"))
    if count["failed"]:
        items.append(GateItem("failed_tests", f"{count['failed']} test(s) failed and nobody has accepted the failure.",
                          fix="Change the model, or accept the failure with a reason.",
                          command="latris test waive", area="tests", count=count["failed"]))
    if count["inconclusive"]:
        items.append(GateItem("inconclusive_tests", f"{count['inconclusive']} test(s) could not decide.",
                          fix="Look at what each found.", command="latris test list", area="tests",
                          count=count["inconclusive"]))
    if count["not-run"]:
        items.append(GateItem("stale_tests", f"{count['not-run']} test(s) have not run on the model as it is.",
                          fix="Run them again.", command="latris test run --stale", area="tests",
                          count=count["not-run"]))
    types = [model_type] if model_type else _selected(paths)
    items += gate_items(types, root=paths.root)
    summary = model_tests.summary(found) if found else "No tests recorded."
    return Gate("test", "interpret", light_of(items), summary, items, types)


def into_communicate(paths: ProjectPaths, model_type: str | None = None) -> Gate:
    """Interpret → Communicate: a structural summary with claims (blocking), then everything left before the
    model is ready to share (``gates/communicate.py``: unsourced links, unchecked citations, stale prose…)."""
    from latris.operations.gates.communicate import items as communicate_items
    from latris.operations.interpret import load_interpretation

    populated = {"claims_only", "generated", "edited"}
    sections = load_interpretation(root=paths.root).sections
    types = [model_type] if model_type else _selected(paths)
    items = communicate_items(paths, types)
    if not any(s.section_type == "structural_summary" and s.generation_state in populated for s in sections):
        items.insert(0, GateItem(
            "no_structural_summary", "No structural summary with claims yet: the report has nothing to open with.",
            fix="Set up the interpretation.", command="latris interpret initialise", area="interpretation",
            blocks=True,
        ))
        return Gate("interpret", "communicate", "red", "Generate a structural summary before communicating.",
                    items, types)
    if items:
        n = len(items)
        return Gate("interpret", "communicate", "yellow",
                    f"Not ready to share yet: {n} thing{'s' if n != 1 else ''} to do.", items, types)
    return Gate("interpret", "communicate", "green", "Ready to share.", [], types)


# The gates, keyed by the stage each leads into, in stage order.
GATES: dict[str, Callable[[ProjectPaths, str | None], Gate]] = {
    "build": into_build,
    "formalise": into_formalise,
    "analyse": into_analyse,
    "test": into_test,
    "interpret": into_interpret,
    "communicate": into_communicate,
}
