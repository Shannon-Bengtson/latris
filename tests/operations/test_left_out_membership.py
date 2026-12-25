"""What a person leaves out of a model type stays out of it, for every reader (latris#476;
``operations/membership.py``; ARCHITECTURE.md → "Mapping registry").

A loop A → B → C → A with A → D, every factor with states. Leaving factor C, or the link C → A, out of a
type that must be acyclic clears the cycle for that type, and putting it back restores it: for a Bayesian
network alone and sharing its map with a loop map, and for a DAG projected and never projected. A table
or an equation that still depends on what was left out is reported and nothing is computed from it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import bn, mappings, membership
from latris.operations.checks.structure import structure
from latris.operations.edges import add_edge
from latris.operations.init import init_project
from latris.operations.nodes import add_node
from latris.operations.project import select_model_types
from latris.operations.views import auto_project
from latris.repo.layout import ProjectPaths

LINKS = (("A", "B"), ("B", "C"), ("C", "A"), ("A", "D"))


def _build(base: Path) -> tuple[Path, dict[str, str]]:
    root = base / "loop"
    init_project(root, statement="Is there a loop?")
    ids = {name: add_node(name, kind="variable", root=root)[0].id for name in "ABCD"}
    for a, b in LINKS:
        ids[f"{a}->{b}"] = add_edge(ids[a], ids[b], kind="causal", root=root)[0].id
    for name in "ABCD":
        bn.set_state_space(name, ["low", "high"], root=root)
    return root, ids


@pytest.fixture
def loop(built_once, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, dict[str, str]]:
    root, ids = built_once(_build)
    monkeypatch.chdir(root)
    return root, ids


def _kinds(root: Path, model_type: str) -> set[str]:
    return {p.kind for p in structure(model_type, root=root).problems}


def _members(root: Path, model_type: str) -> tuple[set[str], set[str]]:
    found = membership.members(ProjectPaths(root), model_type)
    assert found is not None
    return set(found.entity_ids), set(found.edge_ids)


SETUPS = {
    "a Bayesian network alone": (["bn"], "bn", False),
    "a Bayesian network sharing its map with a loop map": (["cld", "bn"], "bn", False),
    "a DAG never projected": (["dag"], "dag", False),
    "a DAG with what it could hold mapped": (["dag"], "dag", True),
}


def _set_up(root: Path, ids: dict[str, str], setup: str) -> str:
    selected, model_type, mapped = SETUPS[setup]
    select_model_types(selected, root=root)
    if mapped:  # everything but the link that closes the loop, which a DAG's view refuses
        for name in ("A", "B", "C", "D", "A->B", "B->C", "A->D"):
            mappings.map_to_view(ids[name], model_type, root=root)
    return model_type


@pytest.mark.parametrize("setup", [s for s in SETUPS if "mapped" not in s])
@pytest.mark.parametrize("what", ["C", "C->A"])
def test_leaving_a_factor_or_a_link_out_clears_the_cycle_and_putting_it_back_restores_it(
    loop: tuple[Path, dict[str, str]], setup: str, what: str,
) -> None:
    root, ids = loop
    model_type = _set_up(root, ids, setup)
    paths = ProjectPaths(root)
    assert "cycle_detected" in _kinds(root, model_type)
    before = (membership.members(paths, model_type), membership.check_scope(paths, model_type))

    mappings.leave_out(ids[what], model_type, rationale="It closes a loop this type can't hold.", root=root)

    assert "cycle_detected" not in _kinds(root, model_type)
    factors, links = _members(root, model_type)
    gone = {ids["C"], ids["B->C"], ids["C->A"]} if what == "C" else {ids["C->A"]}
    everything = set(ids.values())
    assert factors | links == everything - gone  # a link goes with either of its ends
    scope = membership.check_scope(paths, model_type)
    assert scope is not None and set(scope.ids) == everything - gone  # the checks read the same set

    mappings.map_to_view(ids[what], model_type, root=root)  # put back

    assert "cycle_detected" in _kinds(root, model_type)
    if "Bayesian" in setup:  # a network is what holds states, mapped or not: as it was
        assert (membership.members(paths, model_type), membership.check_scope(paths, model_type)) == before


@pytest.mark.parametrize("what", ["A", "A->B"])
def test_a_projected_dag_loses_a_left_out_factors_links_too(loop: tuple[Path, dict[str, str]], what: str) -> None:
    """Mapped links used to stay among a DAG's members when an end of theirs was left out."""
    root, ids = loop
    model_type = _set_up(root, ids, "a DAG with what it could hold mapped")
    assert _members(root, model_type) == ({ids[n] for n in "ABCD"}, {ids["A->B"], ids["B->C"], ids["A->D"]})

    mappings.leave_out(ids[what], model_type, root=root)

    factors, links = _members(root, model_type)
    if what == "A":
        assert factors == {ids[n] for n in "BCD"} and links == {ids["B->C"]}
    else:
        assert factors == {ids[n] for n in "ABCD"} and links == {ids["B->C"], ids["A->D"]}
    mappings.map_to_view(ids[what], model_type, root=root)
    assert _members(root, model_type) == ({ids[n] for n in "ABCD"}, {ids["A->B"], ids["B->C"], ids["A->D"]})


def test_a_dag_that_could_not_be_projected_can_be_once_the_link_is_left_out(loop: tuple[Path, dict[str, str]]) -> None:
    root, ids = loop
    select_model_types(["dag"], root=root)
    with pytest.raises(ValueError, match="contains a cycle"):
        auto_project("dag", root=root)

    mappings.leave_out(ids["C->A"], "dag", root=root)
    auto_project("dag", root=root)

    assert "cycle_detected" not in _kinds(root, "dag")
    assert ids["C->A"] not in _members(root, "dag")[1]


@pytest.mark.parametrize("model_type", ["cld", "fcm", "sd", "equation_model", "dag", "bn"])
def test_what_is_left_out_of_one_type_is_out_of_that_type_only(loop: tuple[Path, dict[str, str]], model_type: str) -> None:
    root, ids = loop
    paths = ProjectPaths(root)
    others = [t for t in ("cld", "fcm", "dag", "bn") if t != model_type]
    before = {t: membership.members(paths, t) for t in others}

    mappings.leave_out(ids["C"], model_type, root=root)

    found = membership.members(paths, model_type)
    assert found is not None and ids["C"] not in found.ids
    assert not {ids["B->C"], ids["C->A"]} & found.edge_ids
    assert {t: membership.members(paths, t) for t in others} == before
    assert membership.left_out(paths, model_type) == {ids["C"]} and membership.left_out(paths, others[0]) == set()


def test_with_nothing_left_out_every_type_reads_what_it_read_before(loop: tuple[Path, dict[str, str]]) -> None:
    """The rule as it was: the whole map (``None``) for a type nothing is mapped to, a network's factors with
    states where it shares its map."""
    root, ids = loop
    paths = ProjectPaths(root)
    select_model_types(["bn"], root=root)
    assert membership.check_scope(paths, "bn") is None and membership.check_scope(paths, "dag") is None
    assert membership.members(paths, "dag") is None and membership.members(paths, "cld") is None
    assert _members(root, "bn") == ({ids[n] for n in "ABCD"}, {ids[f"{a}->{b}"] for a, b in LINKS})
    assert membership.members(paths, None) is None and membership.left_out(paths, None) == set()

    mappings.leave_out(ids["D"], "bn", root=root)
    mappings.map_to_view(ids["D"], "bn", root=root)  # out and back: a mapping more, nothing less

    assert _members(root, "bn") == ({ids[n] for n in "ABCD"}, {ids[f"{a}->{b}"] for a, b in LINKS})


# ── A table that depends on what was left out ──────────────────────────────────────────────────────────


@pytest.fixture
def network(loop: tuple[Path, dict[str, str]]) -> tuple[Path, dict[str, str]]:
    """The loop as a network that computes: C → A left out, and a table for every factor."""
    pytest.importorskip("pgmpy")
    root, ids = loop
    select_model_types(["bn"], root=root)
    mappings.leave_out(ids["C->A"], "bn", root=root)
    bn.set_cpt("A", [], [0.7, 0.3], root=root)
    bn.set_cpt("B", ["A"], [0.9, 0.1, 0.2, 0.8], root=root)
    bn.set_cpt("C", ["B"], [0.6, 0.4, 0.1, 0.9], root=root)
    bn.set_cpt("D", ["A"], [0.8, 0.2, 0.3, 0.7], root=root)
    assert structure("bn", root=root).problems == []
    return root, ids


def _marginals(root: Path) -> dict[str, dict[str, float]]:
    return {k: {s: round(p, 9) for s, p in v.items()} for k, v in bn.infer(root=root).marginals.items()}


def test_a_table_conditioned_on_a_factor_left_out_is_reported_and_nothing_is_computed_from_it(
    network: tuple[Path, dict[str, str]],
) -> None:
    root, ids = network
    before = _marginals(root)
    assert set(before) == {ids[n] for n in "ABCD"}
    assert before[ids["D"]]["low"] == pytest.approx(0.7 * 0.8 + 0.3 * 0.3)  # worked by hand

    mappings.leave_out(ids["A"], "bn", rationale="Not measured here.", root=root)

    found = [p for p in structure("bn", root=root).problems if p.kind == "cpt_parent_left_out"]
    assert [(p.target_id, p.label) for p in found] == [(ids["B"], "B"), (ids["D"], "D")]
    assert all("conditioned on A, left out of the Bayesian network" in p.message for p in found)
    assert all("redo the table without A, or put it back" in p.message for p in found)
    assert not structure("bn", root=root).ready
    assert {p.kind for p in bn.structure_problems(root=root)} >= {"cpt_parent_left_out"}
    with pytest.raises(ValueError, match="B: Its probability table is conditioned on A, left out"):
        bn.infer(root=root)
    with pytest.raises(ValueError, match="conditioned on A, left out"):
        bn.infer(query=["C"], evidence={"B": "low"}, root=root)
    stored = {e.target_id: e for e in bn.get_cpts(root=root).entries}
    assert stored[ids["B"]].parents == [ids["A"]] and ids["A"] in stored  # nothing was rewritten or removed

    mappings.map_to_view(ids["A"], "bn", root=root)  # put back: as it was

    assert structure("bn", root=root).problems == [] and _marginals(root) == before


def test_a_table_conditioned_along_a_link_left_out_is_reported_until_it_is_redone(
    network: tuple[Path, dict[str, str]],
) -> None:
    root, ids = network
    before = _marginals(root)

    mappings.leave_out(ids["A->D"], "bn", root=root)

    (found,) = [p for p in structure("bn", root=root).problems if p.kind == "cpt_parent_left_out"]
    assert found.target_id == ids["D"] and "conditioned on A" in found.message
    with pytest.raises(ValueError, match="D: Its probability table is conditioned on A"):
        bn.infer(root=root)

    bn.set_cpt("D", [], [0.25, 0.75], root=root)  # redone without it

    assert structure("bn", root=root).problems == []
    after = _marginals(root)
    assert after[ids["D"]] == {"low": 0.25, "high": 0.75}
    assert {k: v for k, v in after.items() if k != ids["D"]} == {k: v for k, v in before.items() if k != ids["D"]}


def test_a_factor_nothing_is_conditioned_on_is_left_out_of_what_is_computed_and_comes_back_whole(
    network: tuple[Path, dict[str, str]],
) -> None:
    root, ids = network
    before = _marginals(root)

    mappings.leave_out(ids["C"], "bn", root=root)

    assert structure("bn", root=root).problems == []
    after = _marginals(root)
    assert set(after) == {ids[n] for n in "ABD"} and all(after[k] == before[k] for k in after)
    with pytest.raises(ValueError):
        bn.infer(query=["C"], root=root)  # not in the network
    assert ids["C"] in {e.target_id for e in bn.get_cpts(root=root).entries}  # its table is kept

    mappings.map_to_view(ids["C"], "bn", root=root)

    assert _marginals(root) == before


def test_the_other_readers_of_the_network_refuse_it_too(network: tuple[Path, dict[str, str]]) -> None:
    from latris.operations import bn_sensitivity
    from latris.operations.predictors.bn import BNPredictor

    root, ids = network
    paths = ProjectPaths(root)
    assert BNPredictor(paths).problems == []
    mappings.leave_out(ids["A"], "bn", root=root)

    with pytest.raises(ValueError, match="conditioned on A, left out"):
        bn.explain(root=root)
    with pytest.raises(ValueError, match="conditioned on A, left out"):
        bn_sensitivity.sensitivity("D", "low", root=root)
    predictor = BNPredictor(paths)
    assert predictor.tables == {} and "conditioned on A, left out" in predictor.problems[0]
    assert bn.left_out_parents(paths, bn.load_model(bn.Substrate, paths.conceptual_yaml)) == {
        ids["B"]: [ids["A"]], ids["D"]: [ids["A"]]}


# ── A system dynamics model ────────────────────────────────────────────────────────────────────────────

SD_SPEC = """
model_type: sd
factors: [{label: Population}, {label: Growth}, {label: Growth rate}, {label: Crowding}]
links:
  - {from: Growth, to: Population, kind: flow}
  - {from: Population, to: Growth}
  - {from: Growth rate, to: Growth}
  - {from: Population, to: Crowding}
sd:
  settings: {time_units: year, initial_time: 0, final_time: 10, dt: 0.25, saveper: 1, integration_method: rk4}
  roles:
    - {node: Population, role: stock}
    - {node: Growth, role: flow}
    - {node: Growth rate, role: constant}
    - {node: Crowding, role: auxiliary}
  stocks: [{node: Population, value: 40, units: person}]
  constants: [{node: Growth rate, value: 0.1, units: 1/year}]
  equations:
    - {node: Growth, expression: growth_rate * population, units: person/year}
    - {node: Crowding, expression: population / 100, units: person}
"""


def _build_growth(base: Path) -> Path:
    from latris.operations.build import build_from_spec, load_spec

    root = base / "growth"
    init_project(root, statement="How fast does it grow?")
    build_from_spec(load_spec(SD_SPEC), root=root)
    return root


@pytest.fixture
def growth(built_once, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, dict[str, str]]:
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    root = built_once(_build_growth)
    monkeypatch.chdir(root)
    substrate = load_model(Substrate, ProjectPaths(root).conceptual_yaml)
    ids = {e.label: e.id for e in substrate.entities}
    ids.update({f"{a}->{b}": e.id for e in substrate.edges
                for a in [k for k, v in ids.items() if v == e.from_id] for b in [k for k, v in ids.items() if v == e.to_id]})
    return root, ids


def _series(root: Path) -> dict[str, list[float]]:
    from latris.operations import sd

    return {k: [round(x, 9) for x in v] for k, v in sd.simulate(root=root).series.items()}


def test_an_equation_that_names_a_factor_left_out_is_reported_and_the_simulation_is_refused(
    growth: tuple[Path, dict[str, str]],
) -> None:
    from latris.operations import sd
    from latris.operations.sd_inference import EquationError

    root, ids = growth
    before = _series(root)
    assert structure("sd", root=root).ready

    mappings.leave_out("Growth rate", "sd", rationale="Not this model's to set.", root=root)

    checked = structure("sd", root=root)
    (found,) = [p for p in checked.problems if p.kind == "reference_left_out"]
    assert (found.target_id, found.label) == (ids["Growth"], "Growth")
    assert "'growth_rate', and Growth rate is left out of the simulation: put Growth rate back" in found.message
    assert not checked.ready and "unknown_reference" not in {p.kind for p in checked.problems}
    (advisory,) = [p for p in checked.problems if p.kind == "outside_link"]
    assert "Growth rate is left out of the simulation" in advisory.message
    with pytest.raises(EquationError, match="Growth rate is left out of the simulation"):
        sd.simulate(root=root)
    factors, links = _members(root, "sd")
    assert ids["Growth rate"] not in factors and ids["Growth rate->Growth"] not in links

    mappings.map_to_view("Growth rate", "sd", root=root)  # put back, with the value it held

    assert structure("sd", root=root).ready and _series(root) == before


def test_a_factor_no_equation_needs_is_left_out_of_the_run_and_the_rest_is_unchanged(
    growth: tuple[Path, dict[str, str]],
) -> None:
    root, ids = growth
    before = _series(root)

    mappings.leave_out("Crowding", "sd", root=root)

    assert structure("sd", root=root).ready
    after = _series(root)
    assert set(before) - set(after) == {ids["Crowding"]} and all(after[k] == before[k] for k in after)
    factors, links = _members(root, "sd")
    assert ids["Crowding"] not in factors and ids["Population->Crowding"] not in links

    mappings.map_to_view("Crowding", "sd", root=root)
    assert _series(root) == before


@pytest.mark.parametrize(("link", "kind"), [("Growth rate->Growth", "missing_information_link"),
                                            ("Growth->Population", "flow_not_connected")])
def test_a_link_left_out_of_the_simulation_is_not_read_by_it(
    growth: tuple[Path, dict[str, str]], link: str, kind: str,
) -> None:
    from latris.operations import sd
    from latris.operations.sd_inference import EquationError

    root, ids = growth
    before = _series(root)

    mappings.leave_out(ids[link], "sd", root=root)

    assert ids[link] not in _members(root, "sd")[1]
    assert kind in {p.kind for p in structure("sd", root=root).problems}  # the model no longer holds together
    with pytest.raises(EquationError):
        sd.simulate(root=root)

    mappings.map_to_view(ids[link], "sd", root=root)
    assert structure("sd", root=root).ready and _series(root) == before


# ── The analyses that read the whole map for a type ────────────────────────────────────────────────────


def test_a_loop_broken_for_a_type_by_leaving_a_link_out_is_not_said_to_lie_in_it(
    loop: tuple[Path, dict[str, str]],
) -> None:
    from latris.operations import analysis

    root, ids = loop
    select_model_types(["cld", "bn"], root=root)
    (found,) = analysis.analyse_loops(root=root, model_type="cld")
    assert analysis.loop_model_types([found], root=root) == [["cld", "bn"]]
    assert len(analysis.analyse_loops(root=root, model_type="bn")) == 1

    mappings.leave_out(ids["C->A"], "bn", root=root)

    (found,) = analysis.analyse_loops(root=root, model_type="cld")  # the loop map still has it
    assert analysis.loop_model_types([found], root=root) == [["cld"]]
    assert not analysis.analyse_loops(root=root, model_type="bn")  # read inside the network, it is gone


def test_a_fuzzy_cognitive_map_runs_without_a_factor_left_out_of_it(loop: tuple[Path, dict[str, str]]) -> None:
    from latris.operations import analysis

    root, ids = loop
    select_model_types(["fcm"], root=root)
    assert set(analysis.infer_fcm(root).activations) == {ids[n] for n in "ABCD"}

    mappings.leave_out(ids["D"], "fcm", root=root)

    assert set(analysis.infer_fcm(root).activations) == {ids[n] for n in "ABC"}
    with pytest.raises(Exception, match="D"):
        analysis.fcm_steady_state(clamp={"D": 1.0}, root=root)
    mappings.map_to_view(ids["D"], "fcm", root=root)
    assert set(analysis.infer_fcm(root).activations) == {ids[n] for n in "ABCD"}


def test_leaving_something_out_ages_that_types_results_and_putting_it_back_does_not(
    loop: tuple[Path, dict[str, str]],
) -> None:
    """A result is fingerprinted on what its type is made of, so it reads the same set as the checks."""
    from latris.operations.analysis_results import fingerprint

    root, ids = loop
    paths = ProjectPaths(root)
    select_model_types(["cld", "bn"], root=root)
    before = {t: fingerprint(paths, t) for t in ("bn", "cld", "dag")}

    mappings.leave_out(ids["C->A"], "bn", root=root)

    after = {t: fingerprint(paths, t) for t in ("bn", "cld", "dag")}
    assert after["bn"] != before["bn"] and (after["cld"], after["dag"]) == (before["cld"], before["dag"])
    mappings.map_to_view(ids["C->A"], "bn", root=root)
    assert fingerprint(paths, "bn") == before["bn"]


def test_an_effect_is_estimated_on_the_dag_without_the_link_left_out_of_it(
    loop: tuple[Path, dict[str, str]], tmp_path: Path,
) -> None:
    import numpy as np
    import pandas as pd

    from latris.operations import estimation as est
    from latris.operations.datasets import add_dataset

    root, ids = loop
    select_model_types(["dag"], root=root)
    rng = np.random.default_rng(3)
    a = rng.normal(size=400)
    frame = pd.DataFrame({"A": a, "B": a + rng.normal(size=400), "C": rng.normal(size=400),
                          "D": 2.0 * a + rng.normal(scale=0.1, size=400)})
    csv = tmp_path / "cases.csv"
    frame.to_csv(csv, index=False)
    add_dataset(csv, name="cases", root=root)
    with pytest.raises(est.EstimationError):  # the map has a loop
        est.estimate("A", "D", "cases", root=root)

    mappings.leave_out(ids["C->A"], "dag", root=root)

    said = est.estimate("A", "D", "cases", root=root)
    assert said["effect"]["estimate"] == pytest.approx(2.0, abs=0.05)

    # A factor left out of the DAG is not estimated on a graph that has lost its links.
    from latris.operations import estimation_brief

    mappings.leave_out(ids["D"], "dag", root=root)
    for run in (lambda: est.estimate("A", "D", "cases", root=root),
                lambda: est.estimate("D", "B", "cases", root=root),
                lambda: estimation_brief.brief("A", "D", dataset="cases", root=root)):
        with pytest.raises(est.EstimationError, match="D is left out of the DAG.*put it back"):
            run()
    mappings.map_to_view(ids["D"], "dag", root=root)
    assert est.estimate("A", "D", "cases", root=root)["effect"]["estimate"] == pytest.approx(2.0, abs=0.05)


@pytest.mark.parametrize("ai_proposed", [False, True])
def test_the_mappings_that_put_a_whole_map_type_back_are_as_the_one_that_asked_for_them(
    loop: tuple[Path, dict[str, str]], ai_proposed: bool,
) -> None:
    """Putting an element back into a type that reads the whole map maps the rest with it. When an AI
    proposes the put-back, none of those mappings may say a person checked it."""
    root, ids = loop
    select_model_types(["dag"], root=root)
    mappings.leave_out(ids["C->A"], "dag", root=root)

    mappings.map_to_view(ids["C->A"], "dag", ai_proposed=ai_proposed, root=root)

    written = mappings.list_mappings("dag", root=root)
    assert {m.l2_id for m in written} == set(ids.values())  # the whole map again
    if ai_proposed:
        assert all(m.origin == "ai-proposed" and m.checked is None for m in written)
    else:
        assert all(m.origin == "human-direct" and m.checked is not None for m in written)


def test_a_type_emptied_by_leaving_everything_out_is_drawn_empty_not_as_the_whole_map(
    loop: tuple[Path, dict[str, str]],
) -> None:
    from latris.exporters import mermaid
    from latris.exporters._scope import view_member_ids

    root, ids = loop
    paths = ProjectPaths(root)
    select_model_types(["cld", "dag"], root=root)
    assert view_member_ids(paths, "dag") is None  # nothing mapped, nothing left out: the whole map
    whole = mermaid.render(paths, model_type="dag")
    assert all(name in whole for name in ('"A"', '"B"', '"C"', '"D"'))

    for name in "ABCD":
        mappings.leave_out(ids[name], "dag", root=root)

    assert view_member_ids(paths, "dag") == set()
    entities, edges, _ = mermaid._scoped(paths, "dag")
    assert entities == [] and edges == []
    assert view_member_ids(paths, "cld") is None  # the loop map still draws everything

    mappings.leave_out(ids["A"], "cld", root=root)
    drawn, links, _ = mermaid._scoped(paths, "cld")
    assert {e.id for e in drawn} == {ids[n] for n in "BCD"} and {e.id for e in links} == {ids["B->C"]}


def test_cycle_detection_names_the_same_factor_under_every_hash_seed() -> None:
    """It used to walk a set of factor ids, so the factor a cycle was reported at moved with the
    interpreter's hash seed. Run in fresh interpreters with different seeds: always the first link's."""
    import os
    import subprocess
    import sys

    code = ("from collections import namedtuple\n"
            "from latris.operations._graph_checks import find_cycle\n"
            "E = namedtuple('E', 'from_id to_id')\n"
            "pairs = [('node_k', 'node_c'), ('node_c', 'node_k'), ('node_a', 'node_z'), ('node_z', 'node_a'),\n"
            "         ('node_m', 'node_b'), ('node_b', 'node_m'), ('node_q', 'node_d'), ('node_d', 'node_q')]\n"
            "print(find_cycle([E(a, b) for a, b in pairs])[1])\n")
    named = set()
    for seed in ("0", "1", "2", "3", "4", "5", "6", "7"):
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, encoding="utf-8",
                              env={**os.environ, "PYTHONHASHSEED": seed})
        named.add(done.stdout.strip())
    assert named == {"node_k"}


def test_a_cycle_is_reported_at_the_same_factor_whatever_order_a_set_comes_in(
    loop: tuple[Path, dict[str, str]],
) -> None:
    """With something left out, a type's members are a set; the check reads them in the map's order, so
    the worked example's transcript says the same on every run."""
    root, ids = loop
    select_model_types(["dag"], root=root)
    mappings.leave_out(ids["D"], "dag", root=root)

    (found,) = [p for p in structure("dag", root=root).problems if p.kind == "cycle_detected"]

    assert found.target_id == ids["A"]  # the first factor of the map on the loop
