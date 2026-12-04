"""A causal loop diagram's direction test: the sign a change carries along the links."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import edges as edge_ops
from latris.operations import model_tests
from latris.operations import nodes as node_ops
from latris.operations.init import init_project
from latris.operations.project import update_selected_models
from latris.operations.view_attributes import set_view_attribute


@pytest.fixture(autouse=True)
def only_the_tests_written_here(monkeypatch) -> None:
    monkeypatch.setattr(model_tests, "_add_automatic", lambda paths, tests: [])


def _link(root: Path, a: str, b: str, sign: str) -> None:
    edge, _ = edge_ops.add_edge(a, b, root=root)
    set_view_attribute(edge.id, "cld", "polarity", sign, root=root)


@pytest.fixture
def fishery(tmp_path: Path, git_identity) -> Path:
    """Effort → catch (+) → stock (−) → catch (+); effort → cost (+); price stands alone."""
    root = tmp_path / "fishery"
    init_project(root, statement="Why do catches fall?")
    update_selected_models(["cld"], root=root)
    for label in ("Effort", "Catch", "Stock", "Cost", "Price"):
        node_ops.add_node(label, root=root)
    for a, b, sign in (("Effort", "Catch", "+"), ("Catch", "Stock", "-"), ("Stock", "Catch", "+"),
                       ("Effort", "Cost", "+")):
        _link(root, a, b, sign)
    return root


def _test(root: Path, read: str, expect: str, by: str = "+", moved: str = "Effort"):
    return model_tests.add_test("direction", observe={"target": read}, changes=[{"target": moved, "by": by}],
                                expect=expect, rationale="What the fishery's managers report.", root=root)[0]


def _run(root: Path, test) -> model_tests.Standing:
    [standing] = model_tests.run_tests([test.id], root=root)[0]
    return standing


def test_one_route_decides_and_the_test_says_so_in_words(fishery: Path) -> None:
    test = _test(fishery, "Cost", "increases")
    assert test.statement == "With Effort up: Cost increases"
    standing = _run(fishery, test)
    assert standing.state == "passed"
    assert standing.run.detail == "The diagram says it rises: the one route to it raises it."


def test_a_fall_in_the_factor_turns_the_sign_round(fishery: Path) -> None:
    assert _run(fishery, _test(fishery, "Cost", "decreases", by="-")).state == "passed"
    failed = _run(fishery, _test(fishery, "Cost", "increases", by="-"))
    assert failed.state == "failed" and failed.run.detail.endswith("the test expects that it increases.")


def test_routes_of_both_signs_leave_it_undecided(fishery: Path) -> None:
    standing = _run(fishery, _test(fishery, "Catch", "increases"))
    assert standing.state == "inconclusive"
    assert "Routes of both signs reach it" in standing.run.detail
    assert standing.run.detail.endswith("The shortest route raises it.")


def test_a_factor_no_route_reaches_does_not_move(fishery: Path) -> None:
    assert _run(fishery, _test(fishery, "Price", "unchanged")).state == "passed"
    assert _run(fishery, _test(fishery, "Price", "increases")).state == "failed"


def test_a_diagram_has_signs_not_amounts_and_no_other_behaviour_kind(fishery: Path) -> None:
    with pytest.raises(ValueError, match="signs, not amounts"):
        _test(fishery, "Cost", "increases", by="+20%")
    with pytest.raises(ValueError, match="the same one"):
        _test(fishery, "Effort", "increases")
    with pytest.raises(ValueError, match="names a factor and nothing more"):
        model_tests.add_test("direction", observe={"target": "Cost", "metric": "peak"},
                             changes=[{"target": "Effort", "by": "+"}], expect="increases", rationale="r",
                             root=fishery)
    with pytest.raises(ValueError, match="cld has no behaviour tests"):
        model_tests.add_test("magnitude", observe={"target": "Cost"}, minimum=0, rationale="r", root=fishery)


def test_a_changed_link_makes_the_run_one_of_an_earlier_model(fishery: Path) -> None:
    test = _test(fishery, "Cost", "increases")
    _run(fishery, test)
    _link(fishery, "Price", "Cost", "-")
    [standing] = model_tests.standings(root=fishery)
    assert standing.stale and standing.state == "not-run"
