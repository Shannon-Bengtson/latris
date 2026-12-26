"""How propagate, drivers and paths read the links of system dynamics and a theory of change (latris#512,
the founder's answer): a simulation's stocks and flows as its loops read them, a theory of change's causal
links as its own check reads them. A bow-tie accepts none of the graph analyses."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import analysis, formalisms, toc
from latris.operations.edges import add_edge
from latris.operations.init import init_project
from latris.operations.nodes import add_node
from latris.operations.project import select_model_types
from latris.operations.targets import resolve_id


def _id(label: str, root: Path) -> str:
    return resolve_id(label, root=root)


def _labels(ids, root: Path) -> list[str]:
    from latris.repo.layout import ProjectPaths
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    label = {e.id: e.label for e in load_model(Substrate, ProjectPaths(root).conceptual_yaml).entities}
    return sorted(label[i] for i in ids)


# ── System dynamics: Tap → Inflow → Water → Outflow → Drain, with Inflow Rate and Drain Rate ─────────────


@pytest.fixture
def bathtub(sd_bathtub_root: Path) -> Path:
    select_model_types(["sd"], root=sd_bathtub_root)
    return sd_bathtub_root


def test_a_stock_is_driven_by_its_inflows_and_its_outflows(bathtub: Path) -> None:
    root = bathtub
    found = analysis.analyse_drivers(_id("Water", root), root, model_type="sd")
    # Read as drawn, the outflow (Water → Outflow) would make Water drive its outflow and not the reverse,
    # and the cloud's link into the inflow would count as a driver.
    assert _labels((d["id"] for d in found), root) == ["Drain Rate", "Inflow", "Inflow Rate", "Outflow"]


def test_propagate_crosses_a_stock_and_says_its_effect_is_on_the_rate_of_change(bathtub: Path) -> None:
    root = bathtub
    effects = {e.entity_id: e.effect for e in analysis.analyse_propagation(_id("Inflow Rate", root), root,
                                                                            model_type="sd")}
    assert effects[_id("Inflow", root)] == "+"
    assert effects[_id("Water", root)] == "+"  # through the inflow's flow link, which the causal links lack
    drained = {e.entity_id: e.effect for e in analysis.analyse_propagation(_id("Drain Rate", root), root,
                                                                            model_type="sd")}
    assert drained[_id("Water", root)] == "-"  # the outflow drains its stock

    from latris.operations.spec import OpContext
    from latris.operations.specs.analyse import PropagateInput, propagate

    answer = propagate(PropagateInput(target="Inflow Rate", model_type="sd"), OpContext(root=root))
    assert answer.note and "rate of change" in answer.note


def test_paths_reach_a_stock_through_its_flows(bathtub: Path) -> None:
    root = bathtub
    found = analysis.analyse_paths(_id("Inflow Rate", root), _id("Drain Rate", root), root, model_type="sd")
    assert len(found) == 1  # Inflow Rate → Inflow → Water → Outflow ← Drain Rate, each link walked once
    assert [n.entity_id for n in found[0].nodes][1:-1] == [_id(x, root) for x in ("Inflow", "Water", "Outflow")]


def test_the_independence_analyses_do_not_run_in_a_simulation(bathtub: Path) -> None:
    for name in ("d-sep", "blanket", "adjustment-sets"):
        assert "sd" not in formalisms.accepting(name)
    with pytest.raises(ValueError, match="doesn't run inside sd"):
        analysis.analyse_blanket(_id("Water", bathtub), bathtub, model_type="sd")


# ── Theory of change ─────────────────────────────────────────────────────────────────────────────────────


def _toc(base: Path) -> Path:
    root = base / "toc"
    init_project(root, statement="Does training raise incomes?")
    for label, level in (("Training", "activity"), ("Skills", "output"), ("Jobs", "short_term_outcome"),
                         ("Income", "impact"), ("Funding rule", "input")):
        add_node(label, kind="variable", root=root)
        toc.set_level(label, level, root=root)
    select_model_types(["theory_of_change"], root=root)
    for a, b in (("Training", "Skills"), ("Skills", "Jobs"), ("Jobs", "Income")):
        add_edge(a, b, kind="causal", root=root)
    add_edge("Funding rule", "Training", kind="governance", root=root)  # not a link the type reads
    return root


def test_drivers_in_a_theory_of_change_read_its_causal_links_alone(built_once) -> None:
    root = built_once(_toc)
    found = analysis.analyse_drivers(_id("Income", root), root, model_type="theory_of_change")
    assert _labels((d["id"] for d in found), root) == ["Jobs", "Skills", "Training"]
    # The same links the type's own check reads.
    result, _ = toc.load_analysis(root=root)
    assert {(lk.from_id, lk.to_id) for lk in result.links} >= {(_id("Jobs", root), _id("Income", root))}
    assert not any(lk.from_id == _id("Funding rule", root) for lk in result.links)


def test_paths_run_in_a_theory_of_change(built_once) -> None:
    root = built_once(_toc)
    assert len(analysis.analyse_paths(_id("Training", root), _id("Income", root), root,
                                      model_type="theory_of_change")) == 1


# ── Bow-tie ──────────────────────────────────────────────────────────────────────────────────────────────


def test_a_bow_tie_accepts_none_of_the_graph_analyses() -> None:
    assert formalisms.FORMALISMS["bow_tie"].graph_analyses == ()
