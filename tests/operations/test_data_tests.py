"""Tests against data: an output held to observations the model was not fitted to
(docs/engineering/MODEL_TESTING.md → "Tests against data")."""

from __future__ import annotations

import math
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations import model_tests, ranges, sd_calibration, test_kinds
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
    assert kind.step == "test.data" and kind.unable("sd") is None and "sd" in kind.unable("cld")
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
    from latris.repo import store

    was = store.path(members, datasets.get_dataset("members", root=members).fingerprint)
    text = was.read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n").split("\n")
    month, value = text[-1].split(",")
    changed = members.parent / "members-changed.csv"
    changed.write_text("\n".join([*text[:-1], f"{month},{float(value) + 40}"]) + "\n", encoding="utf-8")
    datasets.add_dataset(changed, name="members", root=members)  # a new version of the dataset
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
    ({"measure": "r2"}, {"maximum": 0.5}, "are held above a threshold"),
    ({}, {"minimum": 1}, "are held above a threshold"),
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
    assert stray.exit_code != 0 and "a magnitude test doesn't take --time" in " ".join(stray.output.split())
    bad = CliRunner().invoke(app, ["test", "add", "held-out-fit", "--observe", "Members", "--dataset", "members",
                                   "--time", "month", "--fit-column", "Members", "--rationale", WHY])
    assert bad.exit_code != 0 and "Variable=column" in bad.output

    client = TestClient(create_app(project_root=members))
    resp = client.post("/api/tests", json={
        "kind": "held-out-fit", "observe": "Members", "rationale": WHY, "max": 10, "dataset": "members",
        "time": "month", "hold_out_after": 7, "fit": ["Referral rate", "Members"], "log_scale": True})
    assert resp.status_code == 200, resp.text
    assert resp.json()["result"]["data"]["split"]["design"] == "temporal"
    ran = client.post("/api/tests/run", json={}).json()["result"]
    assert [t["state"] for t in ran["ran"]] == ["passed", "passed"]
    assert math.isclose(ran["ran"][1]["last_run"]["measured"], 5.964, abs_tol=0.01)


# ── splits that hold rows out by sampling, or in turn ──────────────────────────────────────


def _observed(n: int = 10, groups: list[str] | None = None) -> data_kind.Observed:
    return data_kind.Observed(times=[float(i) for i in range(n)], values=[float(i) for i in range(n)], groups=groups)


def test_each_split_holds_out_the_rows_it_says() -> None:
    from latris.schema.model_tests import DataSplit

    observed = _observed()
    holdout = data_kind.folds(DataSplit(design="holdout", fraction=0.2, seed=1), observed)
    assert len(holdout) == 1 and sum(holdout[0]) == 2
    assert holdout == data_kind.folds(DataSplit(design="holdout", fraction=0.2, seed=1), observed)  # the seed's rows
    assert holdout != data_kind.folds(DataSplit(design="holdout", fraction=0.2, seed=2), observed)
    parts = data_kind.folds(DataSplit(design="k-fold", k=5, seed=1), observed)
    assert len(parts) == 5 and [sum(row[i] for row in parts) for i in range(10)] == [1] * 10  # each row once
    each = data_kind.folds(DataSplit(design="leave-one-out"), observed)
    assert len(each) == 10 and all(sum(row) == 1 for row in each)
    sites = data_kind.folds(DataSplit(design="grouped", group="site"), _observed(4, ["a", "b", "a", "b"]))
    assert sites == [[True, False, True, False], [False, True, False, True]]
    for design, missing in (("holdout", "fraction"), ("k-fold", "k"), ("grouped", "group")):
        with pytest.raises(ValueError, match=missing):
            DataSplit(design=design)


def test_probability_measures() -> None:
    found = data_kind.probability_measures([0, 1], [[0.8, 0.2], [0.4, 0.6]])
    assert found["log-loss"] == pytest.approx(-(math.log(0.8) + math.log(0.6)) / 2)
    assert found["brier"] == pytest.approx((0.04 + 0.04 + 0.16 + 0.16) / 2) and found["accuracy"] == 1.0
    assert data_kind.probability_measures([1], [[1.0, 0.0]])["log-loss"] > 20  # ruled out, and seen


@pytest.mark.parametrize("data, turns, words", [
    ({"split": "holdout", "fraction": 0.3, "seed": 3}, None, "30% of rows held out (seed 3)"),
    ({"split": "k-fold", "k": 4}, 4, "each of 4 parts held out in turn (seed 1)"),
    ({"split": "leave-one-out"}, 13, "each row held out in turn"),
])
def test_a_fit_is_tested_on_rows_sampled_or_held_out_in_turn(members: Path, data, turns, words) -> None:
    test = _add(members, data={**data, "fit": ["Referral rate"], "scale": "log"})
    assert words in test.statement and "fitted on the training rows" in test.statement
    [s], _ = model_tests.run_tests(root=members)
    detail = s.run.detail
    assert s.state in ("passed", "failed"), detail
    assert "for the mean of the training rows" in detail
    assert ("95% interval" in detail) == (data["split"] != "holdout")  # four rows are too few to resample
    assert (f"held out in {turns} turns" in detail) == (turns is not None)
    if data["split"] == "leave-one-out":
        assert "on 13 held-out rows" in detail and "misses by most when it is left out is at month" in detail
    # The rows are the test's own: another seed is another test, and the same seed the same rows.
    again = _add(members, data={**data, "fit": ["Referral rate"], "scale": "log"})
    assert again.data.held_out == test.data.held_out


def test_a_grouped_split_holds_out_each_group_in_turn(members: Path) -> None:

    from latris.operations import data_access, datasets

    df = data_access.load("members", members).table
    df["season"] = ["early" if m < 6 else "late" for m in df["month"]]
    out = members / "by_season.csv"
    df.to_csv(out, index=False)
    datasets.add_dataset(out, name="by season", root=members)
    test = _add(members, data={"dataset": "by season", "split": "grouped", "group": "season",
                               "fit": ["Referral rate"], "scale": "log"})
    assert "each season held out in turn" in test.statement
    [s], _ = model_tests.run_tests(root=members)
    assert "held out in 2 turns" in s.run.detail and "on 13 held-out rows" in s.run.detail
    with pytest.raises(ValueError, match="no column 'site'"):
        _add(members, data={"dataset": "by season", "split": "grouped", "group": "site"})


def test_too_few_held_out_rows_decide_nothing(members: Path) -> None:
    test = _add(members, data={**FITTED, "min_rows": 20})
    assert test.criterion.min_rows == 20 and "on at least 20 rows" in test.statement
    [s], _ = model_tests.run_tests(root=members)
    assert s.state == "inconclusive" and "asks for at least 20 held-out rows, and the split holds out 5" in s.run.detail


def test_coverage_of_the_models_interval(members: Path) -> None:

    with pytest.raises(ValueError, match="no naive forecast to beat"):
        _add(members, data={"measure": "coverage"})
    test = _add(members, data={"measure": "coverage"}, minimum=0.8)
    [s], _ = model_tests.run_tests([test.id], root=members)
    assert s.state == "inconclusive" and "no uncertain values to sample" in s.run.detail
    ranges.set_range("sd", "Referral rate", "uniform", {"min": 0.01, "max": 0.6}, root=members)
    [s], _ = model_tests.run_tests([test.id], root=members)
    detail = s.run.detail
    assert s.state in ("passed", "failed"), detail
    assert detail.startswith("Coverage of the 90% interval") and "The 50% interval holds" in detail
    assert 0 <= s.run.measured <= 1 and "at least 0.8" in detail


def test_a_coverage_test_past_the_end_of_the_run_says_to_lengthen_it(members: Path) -> None:
    from latris.operations import sd

    test = _add(members, data={"measure": "coverage"}, minimum=0.8)
    ranges.set_range("sd", "Referral rate", "uniform", {"min": 0.01, "max": 0.6}, root=members)
    sd.set_settings(final_time=6, root=members)
    [s], _ = model_tests.run_tests([test.id], root=members)
    assert "the model's run ends at 6, before the held-out rows do (12)" in s.run.detail, s.run.detail
    assert "lengthen the run" in s.run.detail


def test_rows_the_model_was_fitted_to_outside_the_test_mark_the_run(members: Path) -> None:
    clean = _add(members, data=FITTED)
    [s], _ = model_tests.run_tests(root=members)
    assert not s.run.contaminated
    sd_calibration.run("members", time="month", fit=["Referral rate"], scale="log", apply=True, root=members)
    _add(members)
    found, _ = model_tests.run_tests(root=members)
    by_id = {s.test.id: s for s in found}
    assert [s.run.contaminated for s in found if s.test.id != clean.id] == [True]
    assert model_tests.describe(by_id[clean.id])["last_run"]["contaminated"] is False


# ── a Bayesian network: a probability over states ──────────────────────────────────────────


@pytest.fixture
def asia(tmp_path: Path, git_identity, monkeypatch) -> Path:
    """The Asia network from the library, with 300 cases sampled from it registered as `cases`."""
    from latris.operations import _bn_engine, bn, datasets, library
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    root = tmp_path / "asia"
    library.new_project("asia", root)
    monkeypatch.chdir(root)
    monkeypatch.setattr(model_tests, "_add_automatic", lambda paths, register: [])
    paths = ProjectPaths(root)
    labels = {e.id: e.label for e in load_model(Substrate, paths.conceptual_yaml).entities}
    states = {e.target_id: list(e.states) for e in bn.get_state_spaces(root=root).entries}
    network = _bn_engine.build_network(states, bn.effective_cpts(root=root))
    cases = network.simulate(n_samples=300, seed=7, show_progress=False).rename(columns=labels)
    cases["ward"] = ["north", "south", "east"] * 100
    file = tmp_path / "cases.csv"
    cases.to_csv(file, index=False)
    datasets.add_dataset(file, name="cases", root=root)
    return root


def _asia_test(root: Path, target: str, *, data: dict | None = None, **kwargs) -> model_tests.ModelTest:
    test, _ = model_tests.add_test("held-out-fit", observe={"target": target}, model_type="bn",
                                   data={"dataset": "cases", **(data or {})},
                                   rationale="The network should tell who has the disease.", root=root, **kwargs)
    return test


def test_a_network_is_scored_on_the_states_the_rows_show(asia: Path) -> None:
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    target = next(e.label for e in load_model(Substrate, ProjectPaths(asia).conceptual_yaml).entities
                  if "bronch" in e.label.lower())
    as_it_stands = _asia_test(asia, target)
    assert as_it_stands.data.measure == "log-loss" and as_it_stands.data.time == ""
    learned = _asia_test(asia, target, data={"split": "k-fold", "k": 3, "fit": [target], "measure": "accuracy"},
                         minimum=0.6)
    by_ward = _asia_test(asia, target, data={"split": "grouped", "group": "ward", "measure": "brier"})
    found, _ = model_tests.run_tests(root=asia)
    by_id = {s.test.id: s for s in found}
    first = by_id[as_it_stands.id].run.detail
    assert by_id[as_it_stands.id].state == "passed", first  # the cases were drawn from this network
    assert first.startswith("Log loss ") and "on 300 rows, against" in first
    assert "for how often each state is seen in these rows" in first and "Also: Brier score" in first
    second = by_id[learned.id].run.detail
    assert by_id[learned.id].state == "passed", second
    assert "Accuracy " in second and "held out in 3 turns" in second and f"{target}'s table" in second
    assert "how often each state was seen in the training rows" in second
    assert "held out in 3 turns" in by_id[by_ward.id].run.detail
    with pytest.raises(ValueError, match="rows are cases, not times"):
        _asia_test(asia, target, data={"time": "ward", "after": 1})
    with pytest.raises(ValueError, match="measured against data by log-loss, brier, accuracy"):
        _asia_test(asia, target, data={"measure": "rmse"})


# ── a Markov model: time to an event ────────────────────────────────────────────────────────


def test_a_markov_models_survival_is_held_to_the_observed_curve(tmp_path: Path, git_identity, monkeypatch) -> None:
    from latris.operations import markov
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    root = build_example("markov_survival", tmp_path / "trial")
    monkeypatch.setattr(model_tests, "_add_automatic", lambda paths, register: [])
    labels = {e.label: e.id for e in load_model(Substrate, ProjectPaths(root).conceptual_yaml).entities}
    cell = f"markov:trace:{labels['Progression-free']}"

    def add(**data) -> model_tests.ModelTest:
        return model_tests.add_test(
            "held-out-fit", observe={"target": "New drug", "cell": cell}, maximum=0.15,
            data={"dataset": "trial", "time": "years", "column": "progressed", "where": {"arm": "drug"}, **data},
            rationale="The model's progression-free curve should follow the trial's.", root=root)[0]

    test = add()
    assert test.data.measure == "mae" and test.data.where == {"arm": "drug"}
    assert "trial (progressed, arm drug), every row" in test.statement
    [s], _ = model_tests.run_tests(root=root)
    assert s.state in ("passed", "failed"), s.run.detail
    assert s.run.detail.startswith("Mean absolute error ") and 0 <= s.run.measured < 1
    horizon = markov.get_settings(root=root).num_cycles
    assert all(t <= horizon for t in data_kind._tester("markov").observations(
        ProjectPaths(root), test.data, test.observe.target_id, cell=cell).times)
    with pytest.raises(ValueError, match="fitting a survival curve inside the test is not built"):
        add(split="holdout")
    with pytest.raises(ValueError, match="no row has arm 'placebo'"):
        add(where={"arm": "placebo"})
    with pytest.raises(ValueError, match="share of a strategy's cohort still in a state"):
        model_tests.add_test("held-out-fit", observe={"target": "New drug", "cell": "markov:cost"},
                             data={"dataset": "trial", "time": "years", "column": "progressed"},
                             rationale="x", root=root)
