"""What a person leaves out of a model type that keeps its own elements stays out of its check and its engine
(latris#492; ``operations/membership.py``; ARCHITECTURE.md → "Mapping registry").

Decision trees, Markov models, MCDA, ACH, fault trees, event trees, bow-ties, theories of change and argument
maps each keep their own elements (a node's type, a state, an option, an event), apart from the model map. For
each, one small complete model: leaving one of its elements out of the type shows what the check and the engine
then do, and putting it back gives the results it gave before. ``test_left_out_membership.py`` holds the same
rule for the types that read the whole map or join factors by their values.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from latris.operations import ach, mappings, markov, mcda, membership, toc
from latris.operations import argument_map as am
from latris.operations import bow_tie as bt
from latris.operations import decision_tree as dt
from latris.operations import event_tree as et
from latris.operations import fault_tree as ft
from latris.operations.checks.structure import structure
from latris.operations.edges import add_edge
from latris.operations.init import init_project
from latris.operations.nodes import add_node
from latris.operations.project import select_model_types
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model
from latris.schema import Substrate


def _project(base: Path, name: str, model_type: str, factors, links=(), *, kind: str = "variable",
             edge_kind: str | None = None) -> Path:
    root = base / name
    init_project(root, statement=f"A small {model_type} model.")
    for f in factors:
        add_node(f, kind=kind, root=root)
    for a, b in links:
        add_edge(a, b, **({"kind": edge_kind} if edge_kind else {}), root=root)
    select_model_types([model_type], root=root)
    return root


def _kinds(root: Path, model_type: str) -> set[str]:
    return {p.kind for p in structure(model_type, root=root).problems}


def _ready(root: Path, model_type: str) -> bool:
    return structure(model_type, root=root).ready


def _left_out_round_trip(root: Path, model_type: str, what: str, engine: Callable[[Path], Any],
                         while_out: Callable[[Any, set[str]], None]) -> None:
    """Complete before; ``while_out`` sees the engine's answer and the check's problem kinds with ``what`` left
    out, and ``what`` is out of ``membership.members``; put back, the check and the engine are as before."""
    assert _ready(root, model_type), structure(model_type, root=root).problems
    before = engine(root)

    entry, _ = mappings.leave_out(what, model_type, rationale="Not part of this model.", root=root)
    found = membership.members(ProjectPaths(root), model_type)
    assert found is not None and entry.l2_id not in found.ids
    while_out(engine(root), _kinds(root, model_type))

    mappings.map_to_view(what, model_type, root=root)
    assert _ready(root, model_type)
    assert engine(root) == before


# ── decision tree ────────────────────────────────────────────────────

DT_NODES = {"Strategy": "decision", "Demand": "chance", "High": "terminal", "Low": "terminal",
            "License": "terminal", "Do nothing": "terminal"}
DT_BRANCHES = [("Strategy", "Demand", "Launch", None), ("Strategy", "License", "License", None),
               ("Strategy", "Do nothing", "Do nothing", None), ("Demand", "High", "High", 0.4),
               ("Demand", "Low", "Low", 0.6)]
DT_PAYOFFS = {"High": 500, "Low": -200, "License": 60, "Do nothing": 0}


def _build_dt(base: Path) -> Path:
    root = _project(base, "dt", "decision_tree", DT_NODES, [(a, b) for a, b, _, _ in DT_BRANCHES],
                    edge_kind="conditional")
    for n, k in DT_NODES.items():
        dt.set_element(n, k, root=root)
    for a, b, label, p in DT_BRANCHES:
        dt.set_branch(f"{a} -> {b}", label=label, **({"probability": p} if p is not None else {}), root=root)
    for n, v in DT_PAYOFFS.items():
        dt.set_payoff(n, v, root=root)
    return root


def _dt_options(root: Path) -> dict[str, float]:
    p = dt.analyse(root=root)
    return {o["option"]: o["ev"] for o in p.get("options", [])}


def test_a_decision_tree_without_an_option_left_out(built_once, monkeypatch: pytest.MonkeyPatch) -> None:
    root = built_once(_build_dt)
    monkeypatch.chdir(root)
    assert _dt_options(root) == {"Launch": pytest.approx(80), "License": 60, "Do nothing": 0}

    def while_out(options: dict[str, float], kinds: set[str]) -> None:
        assert not kinds  # still a whole tree: two options
        assert options == {"Launch": pytest.approx(80), "License": 60}

    _left_out_round_trip(root, "decision_tree", "Do nothing", _dt_options, while_out)


def test_a_decision_tree_without_a_chance_branch_left_out(built_once, monkeypatch: pytest.MonkeyPatch) -> None:
    """A chance node whose branches no longer sum to one is reported, and nothing is computed from it."""
    root = built_once(_build_dt)
    monkeypatch.chdir(root)

    def while_out(options: dict[str, float], kinds: set[str]) -> None:
        assert "dt_probabilities_sum" in kinds
        assert options == {}

    _left_out_round_trip(root, "decision_tree", "Demand -> Low", _dt_options, while_out)


# ── Markov model ─────────────────────────────────────────────────────


def _build_markov(base: Path) -> Path:
    root = _project(base, "markov", "markov", ["Healthy", "Sick", "Dead"],
                    [("Healthy", "Sick"), ("Healthy", "Dead"), ("Sick", "Dead")])
    for s in ("Healthy", "Sick", "Dead"):
        markov.set_element(s, "state", root=root)
    markov.set_transition("Healthy -> Sick", 0.1, root=root)
    markov.set_transition("Healthy -> Dead", 0.05, root=root)
    markov.set_transition("Sick -> Dead", 0.2, root=root)
    markov.set_reward("Healthy", cost=100, utility=1, root=root)
    markov.set_reward("Sick", cost=500, utility=0.5, root=root)
    markov.set_start("Healthy", 1, root=root)
    markov.set_settings(num_cycles=3, discount_rate=0, half_cycle_correction=False, root=root)
    return root


def _markov_result(root: Path) -> dict[str, Any]:
    p = markov.analyse(root=root)
    return {"problems": [x["kind"] for x in p["problems"]], "states": p["states"],
            "results": p.get("results")}


@pytest.mark.parametrize("what", ["Sick", "Healthy -> Sick"])
def test_a_markov_transition_into_what_was_left_out_is_reported(
    built_once, monkeypatch: pytest.MonkeyPatch, what: str,
) -> None:
    """The cohort a transition moved into a state or along a link left out would otherwise stay where it is,
    quietly: the transition is reported and nothing is computed until it is removed or put back."""
    root = built_once(_build_markov)
    monkeypatch.chdir(root)

    def while_out(result: dict[str, Any], kinds: set[str]) -> None:
        assert "mk_transition_left_out" in kinds
        assert result["problems"] == ["mk_transition_left_out"] and result["results"] is None
        assert ("Sick" in result["states"]) == (what != "Sick")

    _left_out_round_trip(root, "markov", what, _markov_result, while_out)


def test_a_markov_model_runs_without_a_state_left_out_once_its_transitions_are_removed(
    built_once, monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = built_once(_build_markov)
    monkeypatch.chdir(root)
    mappings.leave_out("Sick", "markov", root=root)
    markov.remove_transition("Healthy -> Sick", root=root)

    assert _ready(root, "markov")
    result = _markov_result(root)
    assert result["states"] == ["Dead", "Healthy"]
    (run,) = result["results"]
    assert set(run["final"]) == {"Dead", "Healthy"}
    assert run["final"]["Dead"] == pytest.approx(1 - 0.95 ** 3)  # Sick's own transition went with it


# ── MCDA ─────────────────────────────────────────────────────────────

MCDA_SCORES = {"Site A": {"Cost": 40, "Capacity": 300}, "Site B": {"Cost": 55, "Capacity": 320},
               "Site C": {"Cost": 60, "Capacity": 250}}


def _build_mcda(base: Path) -> Path:
    root = _project(base, "mcda", "mcda", [*MCDA_SCORES, "Cost", "Capacity"])
    for o in MCDA_SCORES:
        mcda.set_element(o, "option", root=root)
    for c, w, d in (("Cost", 60, "lower"), ("Capacity", 40, "higher")):
        mcda.set_element(c, "criterion", root=root)
        mcda.set_criterion(c, weight=w, direction=d, root=root)
    for o, row in MCDA_SCORES.items():
        for c, x in row.items():
            mcda.set_score(o, c, x, root=root)
    return root


def _mcda_ranking(root: Path) -> list[tuple[str, float]]:
    return [(r["option"], r["total"]) for r in mcda.analyse(root=root)["ranking"]]


@pytest.mark.parametrize("what", ["Site C", "Capacity"])
def test_mcda_without_an_option_or_a_criterion_left_out(
    built_once, monkeypatch: pytest.MonkeyPatch, what: str,
) -> None:
    root = built_once(_build_mcda)
    monkeypatch.chdir(root)

    def while_out(ranking: list[tuple[str, float]], kinds: set[str]) -> None:
        assert not kinds
        if what == "Site C":  # local scales: cost 55→40, capacity 300→320
            assert ranking == [("Site A", pytest.approx(60)), ("Site B", pytest.approx(40))]
        else:  # cost alone, 60→40
            assert ranking == [("Site A", pytest.approx(100)), ("Site B", pytest.approx(25)),
                               ("Site C", pytest.approx(0))]

    _left_out_round_trip(root, "mcda", what, _mcda_ranking, while_out)


# ── ACH ──────────────────────────────────────────────────────────────

ACH_HYPS = ["Hardware failure", "Software bug", "Cyber attack"]
ACH_ITEMS = {"Outage began right after a deploy": ["I", "CC", "C"], "No unusual network traffic": ["C", "C", "II"]}


def _build_ach(base: Path) -> Path:
    root = _project(base, "ach", "ach", [*ACH_HYPS, *ACH_ITEMS])
    for h in ACH_HYPS:
        ach.set_element(h, "hypothesis", root=root)
    for item, ratings in ACH_ITEMS.items():
        ach.set_element(item, "evidence_item", root=root)
        ach.set_item(item, credibility="high", relevance="high", root=root)
        for h, r in zip(ACH_HYPS, ratings, strict=True):
            ach.set_rating(item, h, r, rationale="test", root=root)
    return root


def _ach_ranking(root: Path) -> dict[str, float]:
    return {r["hypothesis"]: r["inconsistency"] for r in ach.analyse(root=root)["ranking"]}


@pytest.mark.parametrize("what", ["Cyber attack", "No unusual network traffic"])
def test_ach_without_a_hypothesis_or_an_item_left_out(
    built_once, monkeypatch: pytest.MonkeyPatch, what: str,
) -> None:
    root = built_once(_build_ach)
    monkeypatch.chdir(root)
    assert _ach_ranking(root) == {"Hardware failure": pytest.approx(1.0), "Software bug": 0,
                                  "Cyber attack": pytest.approx(2.0)}

    def while_out(ranking: dict[str, float], kinds: set[str]) -> None:
        assert not kinds
        if what == "Cyber attack":
            assert ranking == {"Hardware failure": pytest.approx(1.0), "Software bug": 0}
        else:  # the only evidence against the attack is gone
            assert ranking == {"Hardware failure": pytest.approx(1.0), "Software bug": 0, "Cyber attack": 0}

    _left_out_round_trip(root, "ach", what, _ach_ranking, while_out)


# ── fault tree ───────────────────────────────────────────────────────

FT_EVENTS = {"Loss of cooling": "top_event", "Both pumps fail": "intermediate_event",
             "Power lost": "intermediate_event", "Pump A fails": "basic_event", "Pump B fails": "basic_event",
             "Supply 1 fails": "basic_event", "Supply 2 fails": "basic_event", "Supply 3 fails": "basic_event"}
FT_LINKS = [("Both pumps fail", "Loss of cooling"), ("Power lost", "Loss of cooling"),
            ("Pump A fails", "Both pumps fail"), ("Pump B fails", "Both pumps fail"),
            ("Supply 1 fails", "Power lost"), ("Supply 2 fails", "Power lost"), ("Supply 3 fails", "Power lost")]


def _build_ft(base: Path) -> Path:
    root = _project(base, "ft", "fault_tree", FT_EVENTS, FT_LINKS, kind="event", edge_kind="logical")
    for label, t in FT_EVENTS.items():
        ft.set_event(label, t, root=root)
    ft.set_gate("Loss of cooling", "or", root=root)
    ft.set_gate("Both pumps fail", "and", root=root)
    ft.set_gate("Power lost", "vote", k=2, root=root)
    for label, p in (("Pump A fails", 0.01), ("Pump B fails", 0.02), ("Supply 1 fails", 0.001),
                     ("Supply 2 fails", 0.001), ("Supply 3 fails", 0.001)):
        ft.set_probability(label, p, root=root)
    return root


def _cut_sets(root: Path) -> list[list[str]]:
    return [c["events"] for c in ft.analyse(root=root)["cut_sets"]]


@pytest.mark.parametrize(("what", "kinds_while_out"), [
    ("Supply 3 fails", {"ft_input_left_out"}),
    ("Supply 3 fails -> Power lost", {"ft_input_left_out", "ft_not_in_tree"}),  # the supply leads nowhere
    ("Power lost", {"ft_input_left_out", "ft_not_in_tree"}),  # and the supplies under it lead nowhere
])
def test_a_gate_with_an_input_left_out_is_reported_and_nothing_is_computed(
    built_once, monkeypatch: pytest.MonkeyPatch, what: str, kinds_while_out: set[str],
) -> None:
    """A gate was set over its inputs (two of three supplies): without one, what it computes is open, so it is
    reported and the tree isn't computed until the input is put back."""
    root = built_once(_build_ft)
    monkeypatch.chdir(root)

    def while_out(cut_sets: list[list[str]], kinds: set[str]) -> None:
        assert kinds == kinds_while_out
        assert cut_sets == []

    _left_out_round_trip(root, "fault_tree", what, _cut_sets, while_out)


def test_a_fault_tree_runs_without_a_branch_left_out_whole(built_once, monkeypatch: pytest.MonkeyPatch) -> None:
    """Leaving out an intermediate event and every event under it leaves a tree whose gates have all their
    inputs, except the top's: reported there, and only there."""
    root = built_once(_build_ft)
    monkeypatch.chdir(root)
    for label in ("Power lost", "Supply 1 fails", "Supply 2 fails", "Supply 3 fails"):
        mappings.leave_out(label, "fault_tree", root=root)
    assert [(p.label, p.kind) for p in structure("fault_tree", root=root).problems] == [
        ("Loss of cooling", "ft_input_left_out")]


# ── event tree ───────────────────────────────────────────────────────

ET_ELEMENTS = {"Gas release": "initiating_event", "Gas detected": "functional_event", "Ignition": "functional_event",
               "Contained release": "end_state", "Fire": "end_state", "Gas cloud dispersed": "end_state"}
ET_SEQUENCES = [("Contained release", ["Gas detected=yes"]), ("Fire", ["Gas detected=no", "Ignition=yes"]),
                ("Gas cloud dispersed", ["Gas detected=no", "Ignition=no"])]


def _build_et(base: Path) -> Path:
    root = _project(base, "et", "event_tree", ET_ELEMENTS, kind="event")
    for label, el in ET_ELEMENTS.items():
        et.set_element(label, el, root=root)
    et.set_order(["Gas detected", "Ignition"], root=root)
    for end, answers in ET_SEQUENCES:
        et.set_sequence(end, et.parse_answers(answers), root=root)
    et.set_probability("Gas detected", 0.9, root=root)
    et.set_probability("Ignition", 0.1, root=root)
    et.set_frequency("Gas release", 0.02, root=root)
    return root


def _end_states(root: Path) -> dict[str, float]:
    return {e["end_state"]: e["probability"] for e in et.analyse(root=root)["end_states"]}


@pytest.mark.parametrize(("what", "reported"), [("Gas cloud dispersed", "et_bad_sequence"),
                                                ("Ignition", "et_bad_heading")])
def test_an_event_tree_without_an_end_state_or_a_heading_left_out(
    built_once, monkeypatch: pytest.MonkeyPatch, what: str, reported: str,
) -> None:
    """The sequences or the heading order still name it: reported, and nothing is computed until then."""
    root = built_once(_build_et)
    monkeypatch.chdir(root)
    assert _end_states(root) == {"Contained release": pytest.approx(0.9), "Fire": pytest.approx(0.01),
                                 "Gas cloud dispersed": pytest.approx(0.09)}

    def while_out(end_states: dict[str, float], kinds: set[str]) -> None:
        assert reported in kinds
        assert end_states == {}

    _left_out_round_trip(root, "event_tree", what, _end_states, while_out)


# ── bow-tie ──────────────────────────────────────────────────────────

BT_ELEMENTS = {"Gas under pressure": "hazard", "Loss of containment": "top_event", "Corrosion": "threat",
               "Impact": "threat", "Inspection": "barrier", "Detection": "barrier", "Fire": "consequence"}
BT_LINKS = [("Gas under pressure", "Loss of containment"), ("Corrosion", "Inspection"),
            ("Inspection", "Loss of containment"), ("Impact", "Loss of containment"),
            ("Loss of containment", "Detection"), ("Detection", "Fire")]


def _build_bt(base: Path) -> Path:
    root = _project(base, "bt", "bow_tie", BT_ELEMENTS, BT_LINKS, kind="event")
    for label, el in BT_ELEMENTS.items():
        bt.set_element(label, el, root=root)
    return root


def _lines(root: Path) -> list[tuple[str, str, tuple[str, ...]]]:
    return [(x["from"], x["to"], tuple(x["barriers"])) for x in bt.analyse(root=root)["lines"]]


@pytest.mark.parametrize("what", ["Impact", "Inspection"])
def test_a_bow_tie_without_a_threat_or_a_barrier_left_out(
    built_once, monkeypatch: pytest.MonkeyPatch, what: str,
) -> None:
    root = built_once(_build_bt)
    monkeypatch.chdir(root)

    def while_out(lines: list[tuple[str, str, tuple[str, ...]]], kinds: set[str]) -> None:
        if what == "Impact":
            assert not kinds
            assert lines == [("Corrosion", "Loss of containment", ("Inspection",)),
                             ("Loss of containment", "Fire", ("Detection",))]
        else:  # the threat's line is broken where its barrier was: it no longer reaches the top event
            assert kinds
            assert ("Corrosion", "Loss of containment", ("Inspection",)) not in lines

    _left_out_round_trip(root, "bow_tie", what, _lines, while_out)


# ── theory of change ─────────────────────────────────────────────────

TOC_LEVELS = {"Training": "activity", "Skills": "output", "Jobs": "short_term_outcome", "Income": "impact",
              "Mentoring": "activity"}
TOC_LINKS = [("Training", "Skills"), ("Skills", "Jobs"), ("Jobs", "Income"), ("Mentoring", "Jobs")]


def _build_toc(base: Path) -> Path:
    root = _project(base, "toc", "theory_of_change", TOC_LEVELS, TOC_LINKS)
    for n, level in TOC_LEVELS.items():
        toc.set_level(n, level, root=root)
    return root


def _pathways(root: Path) -> dict[str, Any]:
    p, _ = toc.pathways(record=False, root=root)
    return {"pathways": [x["path"] for x in p["pathways"]], "levels": p["levels"], "counts": p["counts"]}


@pytest.mark.parametrize("what", ["Mentoring", "Jobs"])
def test_a_theory_of_change_without_a_factor_left_out(
    built_once, monkeypatch: pytest.MonkeyPatch, what: str,
) -> None:
    root = built_once(_build_toc)
    monkeypatch.chdir(root)
    assert sorted(_pathways(root)["pathways"]) == [["Mentoring", "Jobs", "Income"],
                                                   ["Training", "Skills", "Jobs", "Income"]]

    def while_out(result: dict[str, Any], kinds: set[str]) -> None:
        assert what not in result["levels"]
        if what == "Mentoring":
            assert not kinds
            assert result["pathways"] == [["Training", "Skills", "Jobs", "Income"]]
            assert result["counts"]["activity"] == 1
        else:  # nothing leads on to the impact any more
            assert {"toc_dead_end", "toc_unreached_impact"} <= kinds
            assert result["pathways"] == []

    _left_out_round_trip(root, "theory_of_change", what, _pathways, while_out)


# ── argument map ─────────────────────────────────────────────────────

AM_CLAIMS = ["Fund the drug", "The drug works", "We can afford it", "The budget is overspent"]
AM_LINKS = [("The drug works", "Fund the drug", "supports"), ("We can afford it", "Fund the drug", "supports"),
            ("The budget is overspent", "We can afford it", "attacks")]


def _build_am(base: Path) -> Path:
    root = _project(base, "am", "argument_map", AM_CLAIMS, [(a, b) for a, b, _ in AM_LINKS])
    am.set_element("Fund the drug", "conclusion", root=root)
    for c in AM_CLAIMS[1:]:
        am.set_element(c, "claim", root=root)
    for a, b, rel in AM_LINKS:
        am.set_link(f"{a} -> {b}", relation=rel, root=root)
    return root


def _claims(root: Path) -> dict[str, str]:
    return {c["claim"]: c["status"] for c in am.analyse(root=root)["claims"]}


@pytest.mark.parametrize("what", ["The budget is overspent", "The budget is overspent -> We can afford it"])
def test_an_argument_map_without_an_objection_or_its_link_left_out(
    built_once, monkeypatch: pytest.MonkeyPatch, what: str,
) -> None:
    root = built_once(_build_am)
    monkeypatch.chdir(root)
    assert _claims(root)["We can afford it"] == "out"

    def while_out(claims: dict[str, str], kinds: set[str]) -> None:
        assert not kinds
        assert claims["We can afford it"] == "in"  # nothing objects to it any more
        assert "The budget is overspent" not in claims  # a claim left out, or with no link to the argument

    _left_out_round_trip(root, "argument_map", what, _claims, while_out)


# ── the outcome a type names ─────────────────────────────────────────


@pytest.mark.parametrize(("build", "model_type", "outcome"), [
    (_build_ft, "fault_tree", "Loss of cooling"), (_build_bt, "bow_tie", "Loss of containment"),
    (_build_et, "event_tree", "Fire"), (_build_am, "argument_map", "Fund the drug"),
    (_build_toc, "theory_of_change", "Income"),
], ids=lambda x: x if isinstance(x, str) and "_" in x else None)
def test_an_outcome_left_out_is_not_named_as_the_types_outcome(
    built_once, monkeypatch: pytest.MonkeyPatch, build, model_type: str, outcome: str,
) -> None:
    from latris.operations import formalisms

    root = built_once(build)
    monkeypatch.chdir(root)
    paths, plugin = ProjectPaths(root), formalisms.get(model_type)
    assert plugin is not None
    target = next(e.id for e in load_model(Substrate, paths.conceptual_yaml).entities if e.label == outcome)
    before = plugin.outcome_ids(paths)
    assert target in before

    mappings.leave_out(outcome, model_type, root=root)
    assert plugin.outcome_ids(paths) == before - {target}
    mappings.map_to_view(outcome, model_type, root=root)
    assert plugin.outcome_ids(paths) == before


# ── nothing left out ─────────────────────────────────────────────────


@pytest.mark.parametrize(("build", "model_type", "engine"), [
    (_build_dt, "decision_tree", _dt_options), (_build_markov, "markov", _markov_result),
    (_build_mcda, "mcda", _mcda_ranking), (_build_ach, "ach", _ach_ranking), (_build_ft, "fault_tree", _cut_sets),
    (_build_et, "event_tree", _end_states), (_build_bt, "bow_tie", _lines),
    (_build_toc, "theory_of_change", _pathways), (_build_am, "argument_map", _claims),
], ids=lambda x: x if isinstance(x, str) else None)
def test_leaving_something_out_of_another_type_changes_nothing_here(
    built_once, monkeypatch: pytest.MonkeyPatch, build, model_type: str, engine,
) -> None:
    """What is left out of one type is out of that type only: a model map with a loop map beside it."""
    root = built_once(build)
    monkeypatch.chdir(root)
    before, kinds = engine(root), _kinds(root, model_type)
    select_model_types([model_type, "cld"], root=root)
    entity = load_model(Substrate, ProjectPaths(root).conceptual_yaml).entities[0]
    mappings.leave_out(entity.id, "cld", root=root)
    assert engine(root) == before and _kinds(root, model_type) == kinds
