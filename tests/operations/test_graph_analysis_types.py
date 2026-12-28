"""A graph analysis runs inside a model type that accepts it, never on the whole map (latris#491, the
founder's answer to latris#483; ARCHITECTURE.md → "Mapping registry").

The map is a loop A → B → C → A with A → D, every link ``+``. Each of the seven analyses
(``formalisms.GRAPH_ANALYSES``) is run inside each model type that accepts it: a factor and a link left
out of the type are not read, and are read again once put back; a project with no accepting type is
refused; a project with two is refused until one is named; and every answer says which type it read.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from latris.operations import analysis, bn, formalisms, mappings
from latris.operations.edges import add_edge
from latris.operations.init import init_project
from latris.operations.nodes import add_node
from latris.operations.project import select_model_types
from latris.operations.view_attributes import set_view_attribute
from latris.repo.layout import ProjectPaths
from latris.schema.model_types import list_model_types

LINKS = (("A", "B"), ("B", "C"), ("C", "A"), ("A", "D"))
Ids = dict[str, str]


def _build(base: Path) -> tuple[Path, Ids]:
    root = base / "loop"
    init_project(root, statement="Is there a loop?")
    ids = {name: add_node(name, kind="variable", root=root)[0].id for name in "ABCD"}
    for a, b in LINKS:
        ids[f"{a}->{b}"] = add_edge(ids[a], ids[b], kind="causal", root=root)[0].id
        set_view_attribute(ids[f"{a}->{b}"], formalisms.link_owner("polarity"), "polarity", "+", root=root)
    return root, ids


@pytest.fixture
def loop(built_once, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Ids]:
    root, ids = built_once(_build)
    monkeypatch.chdir(root)
    return root, ids


def _select(root: Path, model_types: list[str]) -> None:
    """Make the project these model types, each made of the whole loop: a network is the factors with states."""
    select_model_types(model_types, root=root)
    if any(formalisms.quantified(t) for t in model_types):
        for name in "ABCD":
            bn.set_state_space(name, ["low", "high"], root=root)


def _names(ids: Ids, found: Any) -> Any:
    back = {v: k for k, v in ids.items()}
    return sorted(back[i] for i in found)


# Each analysis as a function of (ids, root, model type), with what it gives on the whole loop, with the
# factor named left out of the type, and with the link named left out of it.
def _loops(ids: Ids, root: Path, mt: str | None) -> Any:
    return len(analysis.analyse_loops(root, model_type=mt))


def _propagate(ids: Ids, root: Path, mt: str | None) -> Any:
    return _names(ids, (e.entity_id for e in analysis.analyse_propagation(ids["B"], root, model_type=mt)))


def _drivers(ids: Ids, root: Path, mt: str | None) -> Any:
    return _names(ids, (d["id"] for d in analysis.analyse_drivers(ids["A"], root, model_type=mt)))


def _paths(ids: Ids, root: Path, mt: str | None) -> Any:
    return len(analysis.analyse_paths(ids["B"], ids["A"], root, model_type=mt))


def _blanket(ids: Ids, root: Path, mt: str | None) -> Any:
    return _names(ids, analysis.analyse_blanket(ids["A"], root, model_type=mt))


def _d_sep(ids: Ids, root: Path, mt: str | None) -> Any:
    return analysis.analyse_d_separation({ids["C"]}, {ids["D"]}, {ids["B"]}, root, model_type=mt)


def _adjustment(ids: Ids, root: Path, mt: str | None) -> Any:
    found = analysis.analyse_adjustment_search(ids["B"], ids["D"], root, model_type=mt)
    return [_names(ids, s) for s in found.sets]


# analysis → (how it is run, the whole loop, a factor to leave out and what is then found, a link and the same)
CASES: dict[str, tuple[Callable[[Ids, Path, str | None], Any], Any, str, Any, str, Any]] = {
    "loops": (_loops, 1, "C", 0, "C->A", 0),
    "propagate": (_propagate, ["A", "B", "C", "D"], "C", [], "C->A", ["C"]),
    "drivers": (_drivers, ["B", "C"], "C", [], "C->A", []),
    "paths": (_paths, 2, "C", 1, "C->A", 1),
    "blanket": (_blanket, ["B", "C", "D"], "C", ["B", "D"], "C->A", ["B", "D"]),
    # C and D given B: open along C → A → D until that route is gone.
    "d-sep": (_d_sep, False, "A", True, "C->A", True),
    # B on D: with the loop closed A descends from B and nothing is valid; without it, A is the confounder.
    "adjustment-sets": (_adjustment, [], "C", [["A"]], "C->A", [["A"]]),
}
RUNS = [(name, mt) for name in formalisms.GRAPH_ANALYSES for mt in formalisms.accepting(name)]


def test_every_graph_analysis_has_a_case() -> None:
    assert set(CASES) == set(formalisms.GRAPH_ANALYSES)


def test_the_mapping_is_the_one_the_founder_approved() -> None:
    """latris#491's table, with latris#512's rows for system dynamics, theory of change and bow-tie (a
    bow-tie accepts none). Changing which model type accepts an analysis changes what people can run: it
    is the founder's to decide, so this fails when the declarations move."""
    causal_graph = {"d-sep", "blanket", "adjustment-sets"}
    toc = {"drivers", "paths"}
    for name in formalisms.GRAPH_ANALYSES:
        want = {"dag", "bn"} if name in causal_graph else {"cld", "fcm", "dag", "bn", "sd"}
        want |= {"theory_of_change"} if name in toc else set()
        assert set(formalisms.accepting(name)) == want, name


def test_a_formalism_cannot_declare_an_analysis_that_does_not_exist() -> None:
    from dataclasses import replace

    with pytest.raises(ValueError, match="no graph analysis shortest"):
        formalisms.register(replace(formalisms.FORMALISMS["dag"], model_type="made_up",
                                    graph_analyses=("shortest",), results=()))
    assert "made_up" not in formalisms.FORMALISMS
    with pytest.raises(KeyError):
        formalisms.accepting("shortest")


@pytest.mark.parametrize(("name", "model_type"), RUNS)
@pytest.mark.parametrize("what", ["factor", "link"])
def test_what_is_left_out_of_the_type_is_not_read_and_is_read_again_when_put_back(
    loop: tuple[Path, Ids], name: str, model_type: str, what: str,
) -> None:
    root, ids = loop
    _select(root, [model_type])
    run, whole, factor, without_factor, link, without_link = CASES[name]
    left, expected = (factor, without_factor) if what == "factor" else (link, without_link)
    assert run(ids, root, model_type) == whole

    mappings.leave_out(ids[left], model_type, rationale="Not part of this model type.", root=root)
    assert run(ids, root, model_type) == expected
    assert run(ids, root, None) == expected  # the project's only accepting type is the one read

    mappings.map_to_view(ids[left], model_type, root=root)  # put back
    assert run(ids, root, model_type) == whole


@pytest.mark.parametrize("name", formalisms.GRAPH_ANALYSES)
def test_what_is_left_out_of_another_type_is_still_read(loop: tuple[Path, Ids], name: str) -> None:
    """Left out of one type is left out of that type alone."""
    root, ids = loop
    first, other = formalisms.accepting(name)[:2]
    _select(root, [first, other])
    run, whole, _, _, link, without_link = CASES[name]
    mappings.leave_out(ids[link], other, root=root)
    assert run(ids, root, first) == whole
    assert run(ids, root, other) == without_link


@pytest.mark.parametrize("name", formalisms.GRAPH_ANALYSES)
def test_a_project_with_no_accepting_type_is_refused(loop: tuple[Path, Ids], name: str) -> None:
    root, ids = loop
    run = CASES[name][0]
    accept = formalisms.accepting(name)
    with pytest.raises(ValueError, match="it has no model type yet") as none:
        run(ids, root, None)
    assert ", ".join(accept) in str(none.value)  # it says which model types accept the analysis

    outside = next(t.id for t in list_model_types() if t.availability == "stable" and t.id not in accept)
    _select(root, [outside])
    with pytest.raises(ValueError, match="this project has none of them") as other:
        run(ids, root, None)
    assert ", ".join(accept) in str(other.value) and outside in str(other.value)
    with pytest.raises(ValueError, match=f"doesn't run inside {outside}"):  # naming it doesn't help
        run(ids, root, outside)
    with pytest.raises(ValueError, match=f"{accept[0]} isn't one of this project's model types"):
        run(ids, root, accept[0])  # nor does naming one the project doesn't have


@pytest.mark.parametrize("name", formalisms.GRAPH_ANALYSES)
def test_a_project_with_two_accepting_types_is_refused_until_one_is_named(loop: tuple[Path, Ids], name: str) -> None:
    root, ids = loop
    two = list(formalisms.accepting(name)[:2])
    _select(root, two)
    run, whole = CASES[name][:2]
    with pytest.raises(ValueError, match="name one with --type") as refused:
        run(ids, root, None)
    assert ", ".join(two) in str(refused.value)
    for model_type in two:
        assert run(ids, root, model_type) == whole
        assert analysis.reading_type(name, model_type, root=root) == model_type


def test_asking_about_a_factor_left_out_of_the_type_is_refused(loop: tuple[Path, Ids]) -> None:
    root, ids = loop
    _select(root, ["dag"])
    mappings.leave_out(ids["C"], "dag", root=root)
    for name, ask in (("propagate", lambda: analysis.analyse_propagation(ids["C"], root)),
                      ("drivers", lambda: analysis.analyse_drivers(ids["C"], root)),
                      ("blanket", lambda: analysis.analyse_blanket(ids["C"], root)),
                      ("paths", lambda: analysis.analyse_paths(ids["C"], ids["A"], root)),
                      ("d-sep", lambda: analysis.analyse_d_separation({ids["A"]}, {ids["D"]}, {ids["C"]}, root)),
                      ("adjustment-sets", lambda: analysis.analyse_adjustment_search(ids["C"], ids["D"], root))):
        with pytest.raises(ValueError, match="C: .* reads dag, and this factor is left out of it"):
            ask()
        assert name in formalisms.GRAPH_ANALYSES


def test_a_network_sharing_its_map_is_read_as_what_has_joined_it(loop: tuple[Path, Ids]) -> None:
    """In a map a loop map shares, the network is the factors with states: an analysis inside it reads
    those and the links among them, and the loop map's reading is the whole map."""
    root, ids = loop
    select_model_types(["cld", "bn"], root=root)
    for name in "ABD":
        bn.set_state_space(name, ["low", "high"], root=root)
    assert _drivers(ids, root, "cld") == ["B", "C"]
    assert _drivers(ids, root, "bn") == []  # C has no states, so C → A isn't the network's
    assert _loops(ids, root, "cld") == 1 and _loops(ids, root, "bn") == 0
    with pytest.raises(ValueError, match="C: .* reads bn, and this factor is not part of it"):
        analysis.analyse_blanket(ids["C"], root, model_type="bn")


def test_a_network_alone_is_read_as_what_has_joined_it(loop: tuple[Path, Ids]) -> None:
    """latris#491 names ``membership.members``. A network that is the project's only type is the whole map
    until a factor has states, and from then on the factors with states and the links among them. (Its
    readiness check also looks at the factors still without states, as gaps to fill: that is
    ``check_scope``, which an analysis does not read.)"""
    root, ids = loop
    select_model_types(["bn"], root=root)
    assert _drivers(ids, root, "bn") == ["B", "C"]  # nothing has states yet: the whole map
    for name in "ABD":
        bn.set_state_space(name, ["low", "high"], root=root)
    assert _drivers(ids, root, None) == []  # C has no states: C → A isn't the network's
    assert _blanket(ids, root, None) == ["B", "D"] and _loops(ids, root, None) == 0
    with pytest.raises(ValueError, match="C: .* reads bn, and this factor is not part of it"):
        analysis.analyse_paths(ids["B"], ids["C"], root)
    bn.set_state_space("C", ["low", "high"], root=root)
    assert _drivers(ids, root, None) == ["B", "C"] and _loops(ids, root, None) == 1


def test_feedback_through_a_stock_is_read_only_inside_a_type_that_holds_the_stock(loop: tuple[Path, Ids]) -> None:
    """A simulation's stock-and-flow structure carries feedback (``operations/feedback.py``): a stock
    drives its drain, and the drain lowers the stock. Those links are read from the links of the type the
    loops are read inside, so a type the stock or the flow isn't part of never lists that loop."""
    from latris.operations import sd

    root, ids = loop
    select_model_types(["cld", "sd", "bn"], root=root)
    for name in ("Water", "Outflow"):
        ids[name] = add_node(name, kind="variable", root=root)[0].id
    ids["Water->Outflow"] = add_edge(ids["Water"], ids["Outflow"], kind="flow", root=root)[0].id
    sd.set_role("Water", "stock", root=root)
    sd.set_role("Outflow", "flow", root=root)
    for name in "ABCD":
        bn.set_state_space(name, ["low", "high"], root=root)

    def stock_loops(model_type: str) -> list[list[str]]:
        found = analysis.analyse_loops(root, model_type=model_type)
        return [_names(ids, lp.node_ids) for lp in found if ids["Water"] in lp.node_ids]

    assert stock_loops("cld") == [["Outflow", "Water"]]  # the loop map is the whole map: it has the drain loop
    assert len(analysis.analyse_loops(root, model_type="cld")) == 2
    network = analysis.analyse_loops(root, model_type="bn")  # the network is A to D: no stock, no drain loop
    assert [_names(ids, lp.node_ids) for lp in network] == [["A", "B", "C"]]

    mappings.leave_out(ids["Outflow"], "cld", root=root)  # left out of the loop map, the flow takes its loop with it
    assert stock_loops("cld") == []
    mappings.map_to_view(ids["Outflow"], "cld", root=root)
    mappings.leave_out(ids["Water->Outflow"], "cld", root=root)  # and so does the link the drain is read from
    assert stock_loops("cld") == []
    mappings.map_to_view(ids["Water->Outflow"], "cld", root=root)
    assert stock_loops("cld") == [["Outflow", "Water"]]


def test_the_implied_independences_are_listed_with_no_type_named(loop: tuple[Path, Ids]) -> None:
    """The listing resolves its type first (``active_model_type``), so the type the structure is read
    inside is never ``None``."""
    from latris.operations import model_tests

    root, ids = loop
    select_model_types(["dag"], root=root)
    mappings.leave_out(ids["C->A"], "dag", root=root)  # the DAG is now A → B → C, A → D
    said = {r["statement"] for r in model_tests.implied_independences(root=root)}
    assert "C is independent of A given B" in said
    assert said == {r["statement"] for r in model_tests.implied_independences("dag", root=root)}


# ── The commands and routes ───────────────────────────────────────────────────────────────────────────

ARGS = {"loops": [], "propagate": ["B"], "drivers": ["A"], "paths": ["B", "A"], "blanket": ["A"],
        "d-sep": ["C", "D", "--given", "B"], "adjustment-sets": ["B", "D"]}
ROUTES: dict[str, tuple[str, dict[str, Any]]] = {
    "loops": ("/api/analysis/loops", {}),
    "propagate": ("/api/analysis/propagate/B", {}),
    "drivers": ("/api/analysis/drivers/A", {}),
    "paths": ("/api/analysis/paths", {"from_node": "B", "to_node": "A"}),
    "blanket": ("/api/analysis/blanket/A", {}),
    "d-sep": ("/api/analysis/d-separation", {"x": "C", "y": "D", "given": "B"}),
    "adjustment-sets": ("/api/analysis/adjustment-sets", {"treatment": "B", "outcome": "D"}),
}


@pytest.mark.parametrize("name", formalisms.GRAPH_ANALYSES)
def test_the_command_and_its_route_say_which_type_they_read(loop: tuple[Path, Ids], name: str) -> None:
    from fastapi.testclient import TestClient

    from latris.cli.app import app
    from latris.server.app import create_app

    root, _ = loop
    runner, client = CliRunner(), TestClient(create_app(project_root=root))
    one, two = formalisms.accepting(name)[:2]
    url, params = ROUTES[name]

    refused = runner.invoke(app, ["analyse", name, *ARGS[name]])  # no model type yet
    assert refused.exit_code != 0 and "has no model type yet" in " ".join(refused.output.split())
    assert client.get(url, params=params).status_code == 422

    _select(root, [one])
    said = runner.invoke(app, ["--json", "analyse", name, *ARGS[name]])
    assert said.exit_code == 0, said.output
    result = json.loads(said.stdout.strip().splitlines()[-1])["result"]
    assert result["model_type"] == one
    served = client.get(url, params=params)
    assert served.status_code == 200 and served.json() == result  # the same answer, type included
    printed = runner.invoke(app, ["analyse", name, *ARGS[name]])
    assert printed.exit_code == 0 and f"Model type read: {one}" in printed.output

    _select(root, [one, two])
    unnamed = runner.invoke(app, ["analyse", name, *ARGS[name]])
    assert unnamed.exit_code != 0 and "name one with --type" in " ".join(unnamed.output.split())
    assert client.get(url, params=params).status_code == 422
    named = runner.invoke(app, ["--json", "analyse", name, *ARGS[name], "--type", two])
    assert named.exit_code == 0, named.output
    assert json.loads(named.stdout.strip().splitlines()[-1])["result"]["model_type"] == two
    assert client.get(url, params={**params, "model_type": two}).json()["model_type"] == two


@pytest.mark.parametrize("name", formalisms.GRAPH_ANALYSES)
def test_the_commands_help_names_the_types_that_accept_it(name: str) -> None:
    from latris.cli.app import app

    shown = CliRunner().invoke(app, ["analyse", name, "--help"], terminal_width=200).output
    shown = " ".join(shown.replace("│", " ").split())  # the help's box wraps a long list of types
    assert ", ".join(formalisms.accepting(name)) in shown


# ── The other callers inside latris name the type they run for ────────────────────────────────────────


def test_the_implied_independences_are_the_types_own(loop: tuple[Path, Ids]) -> None:
    from latris.operations.test_kinds import independence

    root, ids = loop
    _select(root, ["dag"])
    paths = ProjectPaths(root)
    with pytest.raises(ValueError):  # the links form a loop
        independence.implied_basis(paths, "dag")
    assert not independence.implied(paths, "dag", ids["C"], ids["D"], [ids["B"]])

    mappings.leave_out(ids["C->A"], "dag", root=root)  # the DAG is now A → B → C, A → D

    assert independence.implied(paths, "dag", ids["C"], ids["D"], [ids["B"]])
    basis = independence.implied_basis(paths, "dag")
    assert (ids["C"], ids["A"], [ids["B"]]) in basis  # C is independent of A given its direct cause
