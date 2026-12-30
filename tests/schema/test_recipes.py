"""Recipes, steps and step runs round-trip through their files, and refuse what isn't one (#358)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from latris.repo.yaml_io import dump_jsonl_append, dump_model, iter_jsonl, load_model
from latris.schema import ColumnSummary, HumanActor, Recipe, Step, StepRun, new_id
from latris.schema.fingerprint import fingerprint_of
from latris.schema.ids import parse_id
from latris.schema.recipes import split_run, valid_name


def _recipe() -> Recipe:
    return Recipe(
        id=new_id("recipe"),
        name="rain-by-station",
        datasets={"rain": new_id("dataset")},
        steps=[
            Step(id=new_id("step"), name="filled", run="steps/clean.py:fill", inputs={"table": "rain"},
                 params={"value": 0.0, "columns": ["rain"], "how": {"method": "constant", "limit": None}},
                 rationale="Gauges report nothing on dry days."),
            Step(id=new_id("step"), name="lag3", run="steps/sub/lag.py:lag", inputs={"table": "filled"},
                 params={"periods": 3, "strict": True}, key=["station", "day"], keep=True, origin="ai-proposed"),
        ],
        outputs=["lag3"],
    )


def test_the_new_id_kinds() -> None:
    for kind in ("recipe", "step", "data-run"):
        assert parse_id(new_id(kind))[0] == kind  # type: ignore[arg-type]


def test_a_recipe_round_trips_through_yaml(tmp_path: Path) -> None:
    recipe = _recipe()
    dump_model(recipe, tmp_path / "r.yaml")
    back = load_model(Recipe, tmp_path / "r.yaml")
    assert back == recipe
    # Settings come back as written: a whole number stays whole, a float a float, true stays true.
    assert back.steps[0].params["value"] == 0.0 and isinstance(back.steps[0].params["value"], float)
    assert back.steps[1].params == {"periods": 3, "strict": True}
    assert isinstance(back.steps[1].params["periods"], int) and back.steps[1].params["strict"] is True
    assert (back.steps[1].file, back.steps[1].function) == ("steps/sub/lag.py", "lag")
    assert back.steps[0].origin == "human-direct" and back.steps[1].origin == "ai-proposed"


def test_a_step_run_round_trips_through_jsonl(tmp_path: Path) -> None:
    ok = StepRun(
        id=new_id("data-run"), step_id=new_id("step"), step="filled", recipe_id=new_id("recipe"), recipe="r",
        recipe_commit="a" * 40, inputs={"table": fingerprint_of(b"in")}, params={"value": 0.5}, succeeded=True,
        output=fingerprint_of(b"out"), stored_as=fingerprint_of(b"parquet"), output_type="table", rows=4,
        columns=[ColumnSummary(name="rain", type="float64", missing=1, distinct=3, minimum=0.0, maximum=5.5,
                               mean=2.5, std=1.0),
                 ColumnSummary(name="station", type="string", missing=0, distinct=2, minimum="a", maximum="b")],
        author=HumanActor(name="Ana", email="ana@example.org"), duration_seconds=0.25,
    )
    failed = StepRun(
        id=new_id("data-run"), step_id=new_id("step"), step="lag3", recipe_id=ok.recipe_id, recipe="r",
        recipe_commit="", succeeded=False, error="KeyError: 'rain'", author=HumanActor(name="Ana"),
        duration_seconds=0.0,
    )
    for record in (ok, failed):
        dump_jsonl_append(record, tmp_path / "runs.jsonl")
    assert list(iter_jsonl(StepRun, tmp_path / "runs.jsonl")) == [ok, failed]


@pytest.mark.parametrize("change", [
    {"id": new_id("node")},  # another kind's ID
    {"name": "../escape"},
    {"name": "a/b"},
    {"name": ""},
    {"datasets": {"rain": "rain"}},  # a dataset is held by its ID
    {"datasets": {"bad name": new_id("dataset")}},
    {"surprise": 1},
])
def test_a_recipe_that_is_not_one_is_refused(change: dict) -> None:
    with pytest.raises(ValidationError):
        Recipe(**{**_recipe().model_dump(), **change})


@pytest.mark.parametrize("run", [
    "clean.fill", "steps/clean.py", "steps/clean.py:", "steps/clean.py:not a name", "steps/clean.txt:fill",
    "steps/../../x.py:fill", "steps\\clean.py:fill", "C:/steps/clean.py:fill", "steps/clean.py:a:b",
])
def test_run_names_a_file_and_a_function(run: str) -> None:
    with pytest.raises(ValueError, match="isn't '<file>:<function>'"):
        split_run(run)
    with pytest.raises(ValidationError):
        Step(id=new_id("step"), name="s", run=run)


def test_step_ids_and_names_are_held_to_their_kind() -> None:
    with pytest.raises(ValidationError):
        Step(id=new_id("recipe"), name="s", run="steps/a.py:f")
    with pytest.raises(ValidationError):
        Step(id=new_id("step"), name="two words", run="steps/a.py:f")
    with pytest.raises(ValidationError):
        Step(id=new_id("step"), name="s", run="steps/a.py:f", params={"when": object()})
    assert valid_name("regional_lag3", "step") == "regional_lag3"
    with pytest.raises(ValueError, match="can't be used as a name"):
        valid_name("a..b", "step")


# ── Checks and what the runner observed (#362) ─────────────────────────────────────────────────────────


def test_a_steps_checks_round_trip_through_yaml(tmp_path: Path) -> None:
    from latris.schema.recipes import StepCheck

    recipe = _recipe()
    recipe.steps[1].checks = [
        StepCheck(check="key-unique"),
        StepCheck(check="in-range", params={"column": "rain", "minimum": 0, "maximum": 400.5}),
        StepCheck(run="steps/checks.py:no_gaps", params={"by": ["station"], "strict": True}),
    ]
    dump_model(recipe, tmp_path / "r.yaml")
    back = load_model(Recipe, tmp_path / "r.yaml")
    assert back == recipe
    assert [c.name for c in back.steps[1].checks] == ["key-unique", "in-range", "steps/checks.py:no_gaps"]
    assert (back.steps[1].checks[2].file, back.steps[1].checks[2].function) == ("steps/checks.py", "no_gaps")
    assert back.steps[1].checks[0].file is None and back.steps[0].checks == []
    assert isinstance(back.steps[1].checks[1].params["minimum"], int)


@pytest.mark.parametrize("wrong", [
    {},
    {"check": "key-unique", "run": "steps/checks.py:f"},
    {"check": "keys-unique"},
    {"run": "steps/checks.py"},
    {"run": "../checks.py:f"},
    {"check": "key-unique", "settings": {}},
])
def test_a_check_that_is_not_one_is_refused(wrong: dict) -> None:
    from latris.schema.recipes import StepCheck

    with pytest.raises(ValidationError):
        StepCheck(**wrong)


def test_a_step_run_with_checks_and_what_was_observed_round_trips(tmp_path: Path) -> None:
    from latris.schema.recipes import OBSERVED_NOTE, CheckResult, Observation, Seen

    run = StepRun(
        id=new_id("data-run"), step_id=new_id("step"), step="filled", recipe_id=new_id("recipe"), recipe="r",
        recipe_commit="", inputs={"table": fingerprint_of(b"in")}, succeeded=False,
        error="1 check failed on the output: in-range",
        output=fingerprint_of(b"out"), stored_as=fingerprint_of(b"parquet"), output_type="table", rows=4,
        checks=[CheckResult(check="key-unique", passed=True),
                CheckResult(check="in-range", params={"column": "rain", "minimum": 0}, passed=False,
                            problems=["1 value of 'rain' is below 0; the lowest is -1.0"])],
        observed=Observation(seen=[Seen(kind="file", what="data/extra.csv", mode="read"),
                                   Seen(kind="file", what="notes.txt", mode="read", outside=True),
                                   Seen(kind="process", what="gdal_translate"),
                                   Seen(kind="network", what="example.org:443")], more=2),
        isolated=True,
        author=HumanActor(name="Ana", email="ana@example.org"), duration_seconds=0.25,
    )
    dump_jsonl_append(run, tmp_path / "runs.jsonl")
    (back,) = iter_jsonl(StepRun, tmp_path / "runs.jsonl")
    assert back == run
    assert [c.check for c in back.failed_checks] == ["in-range"]
    assert back.observed.note == OBSERVED_NOTE and back.isolated is True


def test_a_record_written_before_checks_still_reads(tmp_path: Path) -> None:
    """A line of ``data/runs.jsonl`` without the newer fields: no checks, nothing observed, not isolated."""
    import json

    run = StepRun(
        id=new_id("data-run"), step_id=new_id("step"), step="filled", recipe_id=new_id("recipe"), recipe="r",
        recipe_commit="", succeeded=True, author=HumanActor(name="Ana", email="ana@example.org"),
        duration_seconds=0.1,
    )
    line = json.loads(run.model_dump_json())
    for newer in ("checks", "observed", "isolated"):
        line.pop(newer, None)
    (tmp_path / "runs.jsonl").write_text(json.dumps(line) + "\n", encoding="utf-8")
    (back,) = iter_jsonl(StepRun, tmp_path / "runs.jsonl")
    assert back.checks == [] and back.observed is None and back.isolated is False


def test_a_thing_seen_is_a_file_a_process_or_a_connection() -> None:
    from latris.schema.recipes import Seen

    with pytest.raises(ValidationError):
        Seen(kind="thought", what="x")
    with pytest.raises(ValidationError):
        Seen(kind="file", what="x", mode="append")


def test_a_draft_step_round_trips_through_yaml(tmp_path: Path) -> None:
    from latris.schema.recipes import DraftStep

    step = Step(id=new_id("step"), name="capped", run="steps/mine.py:capped", inputs={"table": "long"},
                params={"most": 50}, key=["id"], origin="ai-proposed")
    run = StepRun(id=new_id("data-run"), step_id=step.id, step="capped", recipe_id=new_id("recipe"), recipe="r",
                  recipe_commit="", succeeded=True, output=fingerprint_of(b"out"), rows=2,
                  author=HumanActor(name="Ana"), duration_seconds=0.1)
    draft = DraftStep(id=new_id("draft"), recipe_id=run.recipe_id, recipe="r", step=step, replaces=step.id,
                      basis=fingerprint_of(b"basis"), copied=["steps/sort_rows.py"], run=run)
    dump_model(draft, tmp_path / "draft.yaml")
    assert load_model(DraftStep, tmp_path / "draft.yaml") == draft
    with pytest.raises(ValueError):
        DraftStep.model_validate({**draft.model_dump(), "id": new_id("step")})


def test_a_steps_own_chart_round_trips_and_is_left_out_of_the_file_when_there_is_none(tmp_path: Path) -> None:
    recipe = _recipe()
    plain = tmp_path / "plain.yaml"
    dump_model(recipe, plain)
    assert "chart" not in plain.read_text(encoding="utf-8")  # a recipe written before charts reads the same
    assert load_model(Recipe, plain) == recipe
    data = recipe.model_dump()
    data["steps"][0]["chart"] = "steps/charts.py:levels"
    charted = Recipe.model_validate(data)
    file = tmp_path / "charted.yaml"
    dump_model(charted, file)
    assert "chart: steps/charts.py:levels" in file.read_text(encoding="utf-8")
    assert load_model(Recipe, file) == charted
    data["steps"][0]["chart"] = "levels"
    with pytest.raises(ValidationError, match="isn't '<file>:<function>'"):
        Recipe.model_validate(data)
