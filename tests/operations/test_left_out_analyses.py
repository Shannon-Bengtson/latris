"""The analyses that are given a model type read it without what a person left out of it (latris#484;
``operations/membership.py``; ARCHITECTURE.md → "Mapping registry").

Network measures and influence of a whole-map type, the independences a DAG implies, and an equation
model's check and engine. Each test leaves a factor and a link out and puts them back; with nothing left
out every one gives what it gave before.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from latris.operations import contract, mappings, predict
from latris.operations import equation_model as eq
from latris.operations.checks.structure import structure
from latris.operations.edges import add_edge
from latris.operations.init import init_project
from latris.operations.nodes import add_node
from latris.operations.project import select_model_types
from latris.repo.layout import ProjectPaths

# A → B → C → A, A → D and D → E: D is the only way to E.
LINKS = (("A", "B"), ("B", "C"), ("C", "A"), ("A", "D"), ("D", "E"))


def _build(base: Path) -> tuple[Path, dict[str, str]]:
    root = base / "map"
    init_project(root, statement="What drives what?")
    ids = {name: add_node(name, kind="variable", root=root)[0].id for name in "ABCDE"}
    for a, b in LINKS:
        ids[f"{a}->{b}"] = add_edge(ids[a], ids[b], kind="causal", root=root)[0].id
    return root, ids


@pytest.fixture
def chain(built_once, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, dict[str, str]]:
    root, ids = built_once(_build)
    monkeypatch.chdir(root)
    return root, ids


# ── Network measures and influence ─────────────────────────────────────────────────────────────────────


def _network(root: Path, model_type: str) -> dict:
    from latris.operations.formalisms import network_measures

    return network_measures.analyse(model_type, root=root)


def _influence(root: Path, model_type: str) -> dict:
    from latris.operations.formalisms import influence

    return influence.analyse(model_type, root=root)


def _rows(payload: dict) -> dict[str, dict]:
    return {r["label"]: r for r in payload["by_factor"]}


def _without(names: str, links: tuple[tuple[str, str], ...]) -> tuple[list[str], list[tuple[str, str]]]:
    """The map worked out by hand without some factors and links: what the analysis should have read."""
    kept = [n for n in "ABCDE" if n not in names]
    return kept, [(a, b) for a, b in LINKS if a in kept and b in kept and (a, b) not in links]


@pytest.mark.parametrize(("what", "gone", "cut"), [
    ("D", "D", ()),  # a factor: its links leave with it
    ("C->A", "", (("C", "A"),)),  # a link: both its ends stay
])
def test_network_measures_leave_out_what_was_left_out_of_their_type(
    chain: tuple[Path, dict[str, str]], what: str, gone: str, cut: tuple[tuple[str, str], ...],
) -> None:
    from latris.operations import network_measures as nm

    root, ids = chain
    select_model_types(["cld", "fcm"], root=root)
    before, other = _network(root, "cld"), _network(root, "fcm")
    assert (before["factors"], before["links"]) == (5, 5)

    mappings.leave_out(ids[what], "cld", root=root)

    kept, links = _without(gone, cut)
    expected = {r["id"]: r for r in nm.measures(kept, links)["by_factor"]}  # the kernel on the smaller map
    found = _network(root, "cld")
    assert (found["factors"], found["links"]) == (len(kept), len(links))
    rows = _rows(found)
    assert set(rows) == set(kept)
    for name, row in rows.items():
        for measure in ("in_degree", "out_degree", "betweenness", "closeness", "reach", "reached_by", "part"):
            assert row[measure] == expected[name][measure], (name, measure)
    assert _network(root, "fcm") == other  # the other type still reads all of it

    mappings.map_to_view(ids[what], "cld", root=root)
    assert _network(root, "cld") == before


@pytest.mark.parametrize(("what", "gone", "cut"), [("D", "D", ()), ("C->A", "", (("C", "A"),))])
def test_influence_leaves_out_what_was_left_out_of_its_type(
    chain: tuple[Path, dict[str, str]], what: str, gone: str, cut: tuple[tuple[str, str], ...],
) -> None:
    from latris.operations.influence import influence_dependence

    root, ids = chain
    select_model_types(["cld", "fcm"], root=root)
    before = _influence(root, "cld")
    assert set(_rows(before)) == set("ABCDE")

    mappings.leave_out(ids[what], "cld", root=root)

    kept, links = _without(gone, cut)
    expected = {r["id"]: r for r in influence_dependence(kept, links)["by_factor"]}
    rows = _rows(_influence(root, "cld"))
    assert set(rows) == set(kept)
    for name, row in rows.items():
        for measure in ("direct_influence", "direct_dependence", "influence", "dependence", "class"):
            assert row[measure] == expected[name][measure], (name, measure)
    if what == "C->A":  # with the loop cut, C acts on nothing: before, it reached every factor
        assert rows["C"]["direct_influence"] == 0 and _rows(before)["C"]["direct_influence"] == 1
    assert _influence(root, "fcm") == {**before, "model_type": "fcm"}

    mappings.map_to_view(ids[what], "cld", root=root)
    assert _influence(root, "cld") == before


def test_the_recorded_measures_are_of_the_type_without_what_was_left_out(chain: tuple[Path, dict[str, str]]) -> None:
    """Through the result kinds, as `latris analyse network --type` and `analyse influence` run them."""
    from latris.operations import formalisms
    from latris.operations.analysis_results import get_result

    root, ids = chain
    select_model_types(["cld"], root=root)
    mappings.leave_out(ids["E"], "cld", root=root)

    for kind in ("cld-network", "cld-influence"):
        result = next(k for k in formalisms.result_kinds() if k.kind == kind)
        _, payload = get_result(result.run(SimpleNamespace(power=None), root), root=root)
        assert payload is not None
        assert {r["label"] for r in payload["by_factor"]} == set("ABCD"), kind


def test_a_link_left_out_gives_no_weight_to_another_link_between_the_same_two_factors(
    chain: tuple[Path, dict[str, str]],
) -> None:
    """Two links A → B of different kinds, each with its own weight in the fuzzy cognitive map: with one
    left out, the weighted degrees are the other's, whichever of the two it is."""
    from latris.operations import view_attributes as va

    root, ids = chain
    select_model_types(["fcm"], root=root)
    second = add_edge(ids["A"], ids["B"], kind="temporal", root=root)[0].id
    va.set_view_attribute(ids["A->B"], "fcm", "weight", "0.2", root=root)
    va.set_view_attribute(second, "fcm", "weight", "0.9", root=root)

    for gone, kept, weight in ((second, ids["A->B"], 0.2), (ids["A->B"], second, 0.9)):
        mappings.leave_out(gone, "fcm", root=root)
        found = _network(root, "fcm")
        rows = _rows(found)
        assert found["links"] == 5 and found["weighted"]
        assert (rows["A"]["weighted_out"], rows["B"]["weighted_in"]) == (weight, weight), kept
        assert "A -> B" not in found["unweighted"]
        mappings.map_to_view(gone, "fcm", root=root)


# ── The independences a DAG implies ────────────────────────────────────────────────────────────────────


def test_the_implied_independences_leave_out_a_factor_and_a_link_and_take_them_back(
    chain: tuple[Path, dict[str, str]],
) -> None:
    from latris.operations.test_kinds import independence

    root, ids = chain
    select_model_types(["dag"], root=root)
    paths = ProjectPaths(root)
    with pytest.raises(ValueError):  # C → A closes a loop
        independence.implied_basis(paths, "dag")
    assert not independence.implied(paths, "dag", ids["C"], ids["E"], [ids["B"]])

    mappings.leave_out(ids["C->A"], "dag", root=root)  # a link: A → B → C, A → D → E

    assert independence.implied(paths, "dag", ids["C"], ids["E"], [ids["B"]])
    assert not independence.implied(paths, "dag", ids["A"], ids["E"], [])  # A → D → E is open
    with_d = independence.implied_basis(paths, "dag")
    assert (ids["E"], ids["A"], [ids["D"]]) in with_d

    mappings.leave_out(ids["D"], "dag", root=root)  # a factor: the only way from A to E goes with it

    assert independence.implied(paths, "dag", ids["A"], ids["E"], [])
    basis = independence.implied_basis(paths, "dag")
    assert basis == [(ids["C"], ids["A"], [ids["B"]])]  # A → B → C is all that is linked now
    assert not {ids["D"], ids["E"]} & {f for x, y, given in basis for f in (x, y, *given)}

    mappings.map_to_view(ids["D"], "dag", root=root)
    assert independence.implied_basis(paths, "dag") == with_d
    mappings.map_to_view(ids["C->A"], "dag", root=root)
    with pytest.raises(ValueError):
        independence.implied_basis(paths, "dag")
    assert not independence.implied(paths, "dag", ids["C"], ids["E"], [ids["B"]])


# ── An equation model ──────────────────────────────────────────────────────────────────────────────────

AREA = 1.2 * 8.0


def _build_channel(base: Path) -> Path:
    """Area = depth × width; Discharge = area × speed. Tide is a quantity no formula reads."""
    root = base / "channel"
    init_project(root, statement="How much water does the channel carry?")
    for label in ("Depth", "Width", "Speed", "Tide", "Area", "Discharge"):
        add_node(label, root=root)
    eq.set_value("Depth", 1.2, "m", role="input", root=root)
    eq.set_value("Width", 8, "m", role="input", root=root)
    eq.set_value("Speed", 0.5, "m/s", role="parameter", root=root)
    eq.set_value("Tide", 0.3, "m", role="input", root=root)
    eq.set_formula("Area", "depth * width", "m**2", role="computed", root=root)
    eq.set_formula("Discharge", "area * speed", "m**3/s", role="output", root=root)
    contract.init("equation_model", root=root)  # so `predict` can be asked
    return root


@pytest.fixture
def channel(built_once, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, dict[str, str]]:
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    root = built_once(_build_channel)
    monkeypatch.chdir(root)
    substrate = load_model(Substrate, ProjectPaths(root).conceptual_yaml)
    ids = {e.label: e.id for e in substrate.entities}
    label = {v: k for k, v in ids.items()}
    ids.update({f"{label[e.from_id]}->{label[e.to_id]}": e.id for e in substrate.edges})
    return root, ids


def _values(root: Path) -> dict[str, float]:
    m = eq.load(root=root)
    assert not m.problems, [p.message for p in m.problems]
    return {m.labels[i]: v for i, v in eq.compute(m).items()}


def _evaluated(root: Path) -> dict[str, float]:
    (arm,) = eq.evaluate(root=root)["arms"]
    return dict(arm["values"])


def _predicted(root: Path) -> float:
    """Discharge at a depth of 2 m, through `latris predict`'s operation."""
    answer = predict.predict({"depth": 2}, model_type="equation_model", root=root)
    return answer["outputs"]["discharge"]["value"]


def _nothing_is_computed(root: Path, why: str) -> None:
    """Every analysis of the equation model stops at the problem: no values, no sweep, no draws, no
    prediction."""
    payload = eq.evaluate(root=root)
    assert "arms" not in payload and "quantities" not in payload
    assert any(why in p["message"] for p in payload["problems"])
    for run in (lambda: eq.sweep(input="Depth", low=1, high=2, root=root),
                lambda: eq.monte_carlo(runs=10, root=root),
                lambda: predict.predict({"depth": 2}, model_type="equation_model", root=root)):
        with pytest.raises(ValueError, match=why):
            run()


def test_a_quantity_left_out_of_an_equation_model_is_not_computed(channel: tuple[Path, dict[str, str]]) -> None:
    root, ids = channel
    before, shown = _values(root), _evaluated(root)
    assert set(before) == {"Depth", "Width", "Speed", "Tide", "Area", "Discharge"}
    assert before["Discharge"] == pytest.approx(AREA * 0.5)

    mappings.leave_out("Tide", "equation_model", rationale="The reach is above the tide.", root=root)

    assert structure("equation_model", root=root).ready  # no formula needs it, so nothing is wrong
    after = _values(root)
    assert "Tide" not in after and after == {k: v for k, v in before.items() if k != "Tide"}
    assert "Tide" not in _evaluated(root)
    assert "Tide" not in {q["quantity"] for q in eq.snapshot(root=root)["quantities"]}
    assert eq.get_roles(root=root)[ids["Tide"]] == "input"  # its role and value are kept for when it is back

    mappings.map_to_view("Tide", "equation_model", root=root)
    assert _values(root) == before and _evaluated(root) == shown


def test_a_formula_that_names_a_quantity_left_out_is_reported_and_nothing_is_computed(
    channel: tuple[Path, dict[str, str]],
) -> None:
    root, ids = channel
    before = _values(root)

    mappings.leave_out("Speed", "equation_model", root=root)

    checked = structure("equation_model", root=root)
    (found,) = [p for p in checked.problems if p.kind == "eq_reference_left_out"]
    assert (found.target_id, found.label) == (ids["Discharge"], "Discharge")
    assert "'speed', and Speed is left out of the equation model: put Speed back" in found.message
    kinds = {p.kind for p in checked.problems}
    assert not checked.ready and not kinds & {"eq_unknown_reference", "eq_unclassified", "eq_missing_link"}
    m = eq.load(root=root)
    assert ids["Speed"] not in m.roles and ids["Discharge"] not in m.order  # neither is computed
    _nothing_is_computed(root, "Speed is left out of the equation model")

    eq.set_formula("Discharge", "area * 0.5", "m**2", role="output", root=root)  # changed: it needs no Speed
    assert structure("equation_model", root=root).ready
    assert _values(root)["Discharge"] == pytest.approx(AREA * 0.5)

    eq.set_formula("Discharge", "area * speed", "m**3/s", role="output", root=root)
    assert "eq_reference_left_out" in {p.kind for p in structure("equation_model", root=root).problems}
    mappings.map_to_view("Speed", "equation_model", root=root)  # put back, with the value it held
    assert structure("equation_model", root=root).ready and _values(root) == before
    assert _predicted(root) == pytest.approx(2 * 8.0 * 0.5)


def test_a_formula_that_reads_along_a_link_left_out_is_reported_and_nothing_is_computed(
    channel: tuple[Path, dict[str, str]],
) -> None:
    root, ids = channel
    before = _values(root)

    mappings.leave_out(ids["Speed->Discharge"], "equation_model", root=root)

    checked = structure("equation_model", root=root)
    (found,) = [p for p in checked.problems if p.kind == "eq_reference_left_out"]
    assert found.target_id == ids["Discharge"]
    assert "the link Speed → Discharge is left out of the equation model" in found.message
    assert not checked.ready and "eq_missing_link" not in {p.kind for p in checked.problems}
    _nothing_is_computed(root, "Speed → Discharge is left out of the equation model")
    assert set(eq.compute(eq.load(root=root, check_units=False))) >= {ids["Speed"], ids["Area"]}  # both ends stay

    mappings.map_to_view(ids["Speed->Discharge"], "equation_model", root=root)
    assert structure("equation_model", root=root).ready and _values(root) == before
    assert _predicted(root) == pytest.approx(2 * 8.0 * 0.5)


def test_a_scenario_that_changes_a_quantity_left_out_says_so(channel: tuple[Path, dict[str, str]]) -> None:
    root, _ = channel
    eq.set_scenario("High tide", ["Tide=0.9"], root=root)
    mappings.leave_out("Tide", "equation_model", root=root)

    (found,) = [p for p in structure("equation_model", root=root).problems if p.kind == "eq_scenario_invalid"]
    assert "changes Tide, which is left out of the equation model" in found.message


def test_with_nothing_left_out_these_analyses_read_the_whole_map(chain: tuple[Path, dict[str, str]]) -> None:
    from latris.operations import network_measures as nm
    from latris.operations.influence import influence_dependence

    root, _ = chain
    select_model_types(["cld"], root=root)
    names, links = _without("", ())
    by_id = {r["id"]: r for r in nm.measures(names, links)["by_factor"]}
    for name, row in _rows(_network(root, "cld")).items():
        assert row["betweenness"] == by_id[name]["betweenness"] and row["reach"] == by_id[name]["reach"]
    by_id = {r["id"]: r for r in influence_dependence(names, links)["by_factor"]}
    for name, row in _rows(_influence(root, "cld")).items():
        assert row["influence"] == by_id[name]["influence"] and row["class"] == by_id[name]["class"]
