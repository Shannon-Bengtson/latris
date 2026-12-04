"""Tests against data: an output held to observations the model was not fitted to
(docs/engineering/MODEL_TESTING.md → "Tests against data")."""

from __future__ import annotations

import math
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations import model_tests, sd_calibration, test_kinds
from latris.operations.test_kinds import data as data_kind
from latris.repo.layout import ProjectPaths
from latris.testing import build_example

WHY = "Growth by referral should carry on as it began."


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    """Membership growing by referral, with thirteen monthly counts registered as the dataset `members`."""
    with pytest.MonkeyPatch.context() as mp:
        for who in ("AUTHOR", "COMMITTER"):
            mp.setenv(f"GIT_{who}_NAME", "Test Runner")
            mp.setenv(f"GIT_{who}_EMAIL", "test-runner@example.invalid")
        return build_example("sd_calibration", tmp_path_factory.mktemp("data") / "members")


@pytest.fixture
def members(built: Path, tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = tmp_path / "members"
    shutil.copytree(built, root)
    monkeypatch.chdir(root)
    monkeypatch.setattr(model_tests, "_add_automatic", lambda paths, register: [])
    return root


def _add(root: Path, *, data: dict | None = None, **kwargs) -> model_tests.ModelTest:
    said = {"dataset": "members", "time": "month", **(data or {})}
    test, _ = model_tests.add_test("held-out-fit", observe={"target": "Members"}, data=said,
                                   rationale=kwargs.pop("rationale", WHY), root=root, **kwargs)
    return test


FITTED = {"after": 7, "fit": ["Referral rate", "Members"], "scale": "log"}


def test_the_measures() -> None:
    found = data_kind.measures([10, 20, 30], [12, 22, 32], reference=5)
    assert found["rmse"] == pytest.approx(2) and found["mae"] == pytest.approx(2) and found["bias"] == pytest.approx(2)
    assert found["r2"] == pytest.approx(1 - 12 / (25 + 225 + 625))
    # A constant offset is all bias (Theil): the dynamics are right and the level is not.
    assert (found["theil_bias"], found["theil_variation"]) == (pytest.approx(1), pytest.approx(0))
    flat = data_kind.measures([10, 20, 30], [20, 20, 20], reference=20)
    assert flat["bias"] == pytest.approx(0) and flat["theil_variation"] == pytest.approx(1)
    assert flat["r2"] == pytest.approx(0)
    assert data_kind.measures([5, 5], [5, 6], reference=5)["r2"] is None  # nothing to explain


def test_a_model_fitted_on_the_past_is_tested_on_rows_it_never_saw(members: Path) -> None:
    kind = test_kinds.kind("held-out-fit")
    assert kind.step == "test.data" and kind.unable("sd") is None and "sd" in kind.unable("bn")
    test = _add(members, data=FITTED)
    assert test.data.split.design == "temporal" and len(test.data.split.fit) == 2 and test.observe.metric is None
    assert test.statement == ("With members (Members), rows after month 7 held out; Referral rate, Members fitted "
                              "on the rows before: Members: RMSE better than a naive forecast's")
    [s], _ = model_tests.run_tests(root=members)
    detail = s.run.detail
    assert s.state == "passed", detail
    assert detail.startswith("RMSE 5.96") and "on 5 held-out rows after month 7, against 66.1" in detail
    assert "for the last value before the split; no threshold was set" in detail
    assert "out-of-sample R² 0.99" in detail and "unequal covariation (Theil)" in detail
    assert "Fitted on the 8 training rows: Referral rate 0.0878" in detail
    assert "Not out of sample" not in detail and "evaluated" not in detail
    assert s.run.measured == pytest.approx(5.964, abs=0.01) and s.run.baseline == pytest.approx(66.13, abs=0.01)
    assert s.run.units == "people"

    # Nothing was written: the fitted values exist for the test and are gone after it.
    from latris.operations import sd

    assert [c.value for c in sd.get_constants(root=members).entries] == [0.05]


def test_the_fit_sees_the_training_rows_only(members: Path) -> None:
    all_rows = sd_calibration.calibrate("members", time="month", fit=["Referral rate", "Members"], scale="log",
                                        root=members)
    early = sd_calibration.calibrate("members", time="month", fit=["Referral rate", "Members"], scale="log",
                                     until=7, root=members)
    assert (all_rows["n"], early["n"]) == (13, 8)
    assert early["parameters"][0]["estimate"] != pytest.approx(all_rows["parameters"][0]["estimate"], rel=1e-6)


def test_a_threshold_is_the_persons_and_the_model_as_it_stands_can_be_tested_on_every_row(members: Path) -> None:
    loose = _add(members, maximum=100, rationale="Within a hundred members is near enough for the hall booking.")
    tight = _add(members, maximum=5)
    r2 = _add(members, data={"measure": "r2"}, minimum=0.9)
    assert "every row (the model's values did not come from it)" in loose.statement
    assert loose.statement.endswith("Members: RMSE at most 100") and r2.statement.endswith("Members: R² at least 0.9")
    found, _ = model_tests.run_tests(root=members)
    by_id = {s.test.id: s for s in found}
    assert [by_id[t.id].state for t in (loose, tight, r2)] == ["passed", "failed", "failed"]
    detail = by_id[tight.id].run.detail
    assert detail.startswith("RMSE 76.4") and "on 13 rows, against 65.0" in detail
    assert "for the mean of the observations; the test requires RMSE of at most 5." in detail
    assert by_id[r2.id].run.units is None and by_id[r2.id].run.detail.startswith("R² -0.38")


def test_values_fitted_to_the_same_data_outside_the_test_are_named(members: Path) -> None:
    sd_calibration.run("members", time="month", fit=["Referral rate", "Members"], scale="log", apply=True,
                       root=members)
    as_it_stands = _add(members)
    refit = _add(members, data=FITTED)
    found, _ = model_tests.run_tests(root=members)
    by_id = {s.test.id: s for s in found}
    said = by_id[as_it_stands.id].run.detail
    assert "Not out of sample: " in said and "were fitted to this dataset outside the test" in said
    assert "Referral rate" in said and "Members" in said
    assert "Not out of sample" not in by_id[refit.id].run.detail  # what it fits again, it fits on the past only


def test_every_look_at_the_held_out_rows_is_counted(members: Path) -> None:
    test = _add(members, data=FITTED)
    model_tests.run_tests(root=members)
    [again], _ = model_tests.run_tests([test.id], root=members)
    assert "These rows have now been evaluated 2 times" in again.run.detail


def test_a_dataset_that_changed_under_the_test_makes_it_inconclusive(members: Path) -> None:
    from latris.operations import datasets

    test = _add(members, data=FITTED)
    file = members / datasets.get_dataset("members", root=members).location
    text = file.read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n").split("\n")
    month, value = text[-1].split(",")
    file.write_text("\n".join([*text[:-1], f"{month},{float(value) + 40}"]) + "\n", encoding="utf-8")
    [s], _ = model_tests.run_tests([test.id], root=members)
    assert s.state == "inconclusive" and "the dataset has changed" in s.run.detail


@pytest.mark.parametrize(("data", "kwargs", "message"), [
    (None, {}, "names the dataset"),
    ({"dataset": "nope"}, {}, "nope"),
    ({"time": "week"}, {}, "no column 'week'"),
    ({"column": "Leavers"}, {}, "no column 'Leavers'"),
    ({"fit": ["Referral rate"]}, {}, "needs rows held out"),
    ({"after": 12}, {}, "holds out 0 rows"),
    ({"after": -1}, {}, "no rows to learn from"),
    ({"after": 1, "fit": ["Referral rate", "Members"]}, {}, "too few to fit"),
    ({"after": 7, "fit": ["Referrals"]}, {}, "neither a constant nor a stock"),
    ({"measure": "r2"}, {"maximum": 0.5}, "R² is held above a threshold"),
    ({}, {"minimum": 1}, "R² is held above a threshold"),
    ({}, {"expect": "increases"}, "holds a measure to a threshold"),
    ({}, {"changes": [{"target": "Referral rate", "by": "+10%"}]}, "changes no input"),
    ({"measure": "auc"}, {}, "measure"),
])
def test_a_data_test_that_cannot_run_as_written_is_refused(members: Path, data, kwargs, message) -> None:
    with pytest.raises(ValueError, match=message):
        if data is None:
            model_tests.add_test("held-out-fit", observe={"target": "Members"}, rationale=WHY, root=members)
        else:
            _add(members, data=data, **kwargs)
    assert model_tests.load(ProjectPaths(members)).tests == []


def test_a_test_against_data_stays_behind_in_a_spec_and_shows_in_the_report(members: Path) -> None:
    from latris.exporters import markdown
    from latris.operations.share_link import export_spec

    _add(members, data=FITTED)
    model_tests.run_tests(root=members)
    _, spec = export_spec(root=members)
    assert spec.tests == []
    report = markdown.render(ProjectPaths(members), pack="audit", ai=False)
    section = report[report.index("## Model testing"):]
    assert "### Tests against data" in section and "RMSE 5.96" in section


def test_from_the_command_line_and_over_http(members: Path) -> None:
    from fastapi.testclient import TestClient

    from latris.server.app import create_app

    made = CliRunner().invoke(app, [
        "test", "add", "held-out-fit", "--observe", "Members", "--dataset", "members", "--time", "month",
        "--hold-out-after", "7", "--fit", "Referral rate", "--fit", "Members", "--log", "--rationale", WHY])
    assert made.exit_code == 0, made.output
    stray = CliRunner().invoke(app, ["test", "add", "magnitude", "--observe", "Members", "--max", "500",
                                     "--time", "month", "--rationale", WHY])
    assert stray.exit_code != 0 and "name the dataset with --dataset" in stray.output.replace("\n", " ")
    bad = CliRunner().invoke(app, ["test", "add", "held-out-fit", "--observe", "Members", "--dataset", "members",
                                   "--time", "month", "--fit-column", "Members", "--rationale", WHY])
    assert bad.exit_code != 0 and "Variable=column" in bad.output

    client = TestClient(create_app(project_root=members))
    resp = client.post("/api/tests", json={
        "kind": "held-out-fit", "observe": {"target": "Members"}, "rationale": WHY, "max": 10,
        "data": {"dataset": "members", "time": "month", "after": 7, "fit": ["Referral rate", "Members"],
                 "scale": "log"}})
    assert resp.status_code == 201, resp.text
    assert resp.json()["result"]["data"]["split"]["design"] == "temporal"
    ran = client.post("/api/tests/run", json={}).json()["result"]
    assert [t["state"] for t in ran["ran"]] == ["passed", "passed"]
    assert math.isclose(ran["ran"][1]["last_run"]["measured"], 5.964, abs_tol=0.01)
