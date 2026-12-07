"""A fuzzy cognitive map's inference settings are stored with the model (latris#194): ``fcm infer``,
``predict`` and the build spec all read them, so a map meant to run the rule with memory runs it everywhere."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import contract, fcm, predict
from latris.operations import edges as edge_ops
from latris.operations import nodes as node_ops
from latris.operations.analysis import fcm_steady_state, record_fcm
from latris.operations.init import init_project
from latris.repo.layout import ProjectPaths


def _build_town(base: Path) -> Path:
    from latris.operations import view_attributes as va
    from latris.operations.project import select_model_types

    root = base / "town"
    init_project(root, statement="What drives congestion?")
    select_model_types(["fcm"], root=root)
    for n in ("Fuel price", "Driving", "Congestion", "Bus use"):
        node_ops.add_node(n, root=root)
    for a, b, w in (("Fuel price", "Driving", -0.7), ("Driving", "Congestion", 0.9), ("Fuel price", "Bus use", 0.5),
                    ("Bus use", "Driving", -0.4)):
        edge, _ = edge_ops.add_edge(a, b, root=root)
        va.set_view_attribute(edge.id, "fcm", "weight", str(w), root=root)
    return root


@pytest.fixture
def town(built_once, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = built_once(_build_town)
    monkeypatch.chdir(root)
    return root


def _congestion(payload: dict) -> float:
    return next(a["activation"] for a in payload["activations"] if a["label"] == "Congestion")


def test_nothing_stored_is_the_defaults(town: Path):
    s = fcm.get_settings(root=town)
    assert (s.transfer_function, s.lambda_steepness, s.memory) == ("sigmoid", 1.0, False)
    assert fcm.differing(s) == {}
    assert not ProjectPaths(town).view_attribute_path("fcm", "settings").exists()
    assert fcm_steady_state(clamp={"Fuel price": 0.9}, root=town)["settings"] == {}


def test_only_what_is_given_changes_and_a_change_is_unchecked(town: Path):
    fcm.set_settings(root=town, memory=True)
    s, _ = fcm.set_settings(root=town, lambda_steepness=2.0)
    assert (s.memory, s.lambda_steepness, s.transfer_function) == (True, 2.0, "sigmoid")
    assert s.checked is None
    assert fcm.differing(fcm.get_settings(root=town)) == {"memory": True, "lambda_steepness": 2.0}
    with pytest.raises(ValueError):
        fcm.set_settings(root=town, transfer_function="relu")


def test_predict_and_infer_give_the_same_answer_under_the_memory_rule(town: Path):
    kosko = _congestion(fcm_steady_state(clamp={"Fuel price": 0.9}, root=town))
    fcm.set_settings(root=town, memory=True)
    contract.init("fcm", root=town)
    for price in (0.2, 0.9):
        inferred = fcm_steady_state(clamp={"Fuel price": price}, root=town)
        assert inferred["settings"] == {"memory": True}  # what it ran with, on the result
        predicted = predict.predict({"fuel_price_held_at": price}, root=town)["outputs"]["congestion"]["value"]
        assert predicted == pytest.approx(_congestion(inferred), abs=1e-4)
    with_memory = _congestion(fcm_steady_state(clamp={"Fuel price": 0.9}, root=town))
    assert abs(with_memory - kosko) > 0.01  # the rule matters: the two settle at different levels


def test_a_run_can_override_a_stored_setting(town: Path):
    fcm.set_settings(root=town, memory=True)
    stored = fcm_steady_state(clamp={"Fuel price": 0.9}, root=town)
    once = fcm_steady_state(clamp={"Fuel price": 0.9}, settings={"memory": False}, root=town)
    assert once["settings"] == {"memory": False}
    assert _congestion(once) != _congestion(stored)
    fcm.set_settings(root=town, memory=False)
    assert _congestion(fcm_steady_state(clamp={"Fuel price": 0.9}, root=town)) == _congestion(once)


def test_a_result_goes_out_of_date_when_the_settings_change(town: Path):
    from latris.operations.analysis_results import list_results

    record_fcm(fcm_steady_state(clamp={"Fuel price": 0.9}, root=town), root=town)
    assert [stale for run, _hidden, stale in list_results(root=town) if run.result_kind == "fcm-inference"] == [False]
    fcm.set_settings(root=town, memory=True)
    assert [stale for run, _hidden, stale in list_results(root=town) if run.result_kind == "fcm-inference"] == [True]


def test_the_settings_travel_in_a_build_spec(town: Path, tmp_path: Path):
    from latris.operations import build as build_ops
    from latris.operations.project import select_model_types
    from latris.operations.share_link import export_spec
    from latris.schema.build_spec import BuildSpec

    assert export_spec(root=town)[1].fcm is None  # the defaults: nothing to carry
    fcm.set_settings(root=town, memory=True, transfer_function="tanh")
    spec = export_spec(root=town)[1]
    assert spec.fcm.settings.model_dump(exclude_none=True) == {"transfer_function": "tanh", "memory": True}

    other = tmp_path / "other"
    init_project(other, statement="What drives congestion?")
    select_model_types(["fcm"], root=other)
    build_ops.build_from_spec(BuildSpec.model_validate(spec.model_dump()), root=other)
    assert fcm.differing(fcm.get_settings(root=other)) == {"transfer_function": "tanh", "memory": True}
    assert _congestion(fcm_steady_state(clamp={"Fuel price": 0.9}, root=other)) == pytest.approx(
        _congestion(fcm_steady_state(clamp={"Fuel price": 0.9}, root=town)))
