"""The run request, state and results handed to and from a host's runner (#397): they round-trip, and a
request that isn't whole is refused."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from latris.repo.yaml_io import dump_model, load_model
from latris.schema import new_id
from latris.schema.common import HumanActor
from latris.schema.hosted_runs import (
    ComparedRun,
    RefusedChart,
    RunInput,
    RunRequest,
    RunResults,
    RunState,
    SubmittedRun,
)
from latris.schema.recipes import Recipe, Step

FP = "sha256:" + "a" * 64


def _recipe() -> Recipe:
    step = Step(id=new_id("step"), name="long", run="steps/mine.py:keep", inputs={"table": "roster"})
    return Recipe(id=new_id("recipe"), name="weekly", datasets={"roster": new_id("dataset")}, steps=[step],
                  outputs=["long"])


def _request(**changes) -> RunRequest:
    recipe = changes.pop("recipe", None) or _recipe()
    given = {"recipe": recipe, "code": {"steps/mine.py": "def keep(table):\n    return table\n"},
             "inputs": {"roster": RunInput(dataset_id=recipe.datasets["roster"], fingerprint=FP, format="csv")},
             "outputs": ["long"], "author": HumanActor(name="Ada"), **changes}
    return RunRequest(**given)


def test_a_request_round_trips_as_json_and_as_a_stored_note(tmp_path) -> None:
    request = _request(uncommitted=["steps/mine.py"], recipe_commit="abc")
    assert RunRequest.model_validate_json(request.model_dump_json()) == request
    note = SubmittedRun(run_id="run-1", kind="run", request=request)
    dump_model(note, tmp_path / "run-1.yaml")
    assert load_model(SubmittedRun, tmp_path / "run-1.yaml") == note and not note.settled


def test_a_combine_is_noted_with_the_run_it_is_compared_with_and_nothing_else_is(tmp_path) -> None:
    recipe = _recipe()
    one = Step(id=new_id("step"), name="long", run="steps/mine.py:keep", inputs={"table": "roster"})
    request = _request(recipe=recipe, draft=one, replaces=recipe.steps[0].id)
    compared = ComparedRun(run_id="run-1", request=_request(recipe=recipe), steps=[recipe.steps[0].id],
                           names=["long"], basis=FP)
    note = SubmittedRun(run_id="run-2", kind="combine", request=request, compared=compared)
    dump_model(note, tmp_path / "run-2.yaml")
    assert load_model(SubmittedRun, tmp_path / "run-2.yaml") == note
    with pytest.raises(ValidationError, match="only a combine"):
        SubmittedRun(run_id="run-2", kind="combine", request=request)
    with pytest.raises(ValidationError, match="only a combine"):
        SubmittedRun(run_id="run-2", kind="try", request=request, compared=compared)
    with pytest.raises(ValidationError):
        ComparedRun(run_id="../x", request=request, steps=[], names=[], basis=FP)


def test_a_request_with_a_draft_runs_the_recipe_with_the_draft_in_it() -> None:
    recipe = _recipe()
    new = Step(id=new_id("step"), name="capped", run="steps/mine.py:keep", inputs={"table": "long"})
    added = _request(recipe=recipe, draft=new, outputs=["capped", "long"])
    assert [s.name for s in added.to_run.steps] == ["long", "capped"] and added.recipe == recipe
    version = recipe.steps[0].model_copy(update={"params": {"above": 1}})
    replaced = _request(recipe=recipe, draft=version, replaces=version.id)
    assert replaced.to_run.steps == [version]
    assert _request(recipe=recipe).to_run is recipe


@pytest.mark.parametrize("changes", [
    {"outputs": []},
    {"outputs": ["nothing"]},
    {"replaces": "step_01J0000000000000000000NONE"},
    {"code": {"../mine.py": ""}},
    {"code": {"steps/../../mine.py": ""}},
    {"code": {"other/mine.py": ""}},
    {"code": {"steps/mine.txt": ""}},
    {"code": {"steps\\mine.py": ""}},
    {"uncommitted": ["steps/other.py"]},
    {"inputs": {"other": RunInput(dataset_id=new_id("dataset"), fingerprint=FP, format="csv")}},
])
def test_a_request_that_is_not_whole_is_refused(changes) -> None:
    with pytest.raises(ValidationError):
        _request(**changes)


def test_an_input_names_a_dataset_a_fingerprint_and_a_format() -> None:
    for wrong in ({"fingerprint": "abc"}, {"format": "../csv"}, {"dataset_id": "roster"}):
        with pytest.raises(ValidationError):
            RunInput(**{"dataset_id": new_id("dataset"), "fingerprint": FP, "format": "csv", **wrong})


def test_a_run_id_is_never_a_path() -> None:
    assert RunState(run_id="run-1", state="queued", place=2).place == 2
    for wrong in ("../x", "a/b", "", ".hidden", "x" * 101, "a b"):
        with pytest.raises(ValidationError):
            RunState(run_id=wrong, state="queued")
        with pytest.raises(ValidationError):
            RunResults(run_id=wrong, isolated=True, steps=[])
    with pytest.raises(ValidationError):
        RunState(run_id="run-1", state="paused")


def test_a_request_names_the_charts_it_asks_for_and_holds_their_code(tmp_path) -> None:
    """(#550) ``charts`` names steps that have a chart of their own, whose code the request holds; while
    empty it isn't written, so a request that asks for none reads as it always did."""
    plain = _recipe()
    assert "charts" not in _request(recipe=plain).model_dump(mode="json")
    charted = plain.model_copy(update={"steps": [
        plain.steps[0].model_copy(update={"chart": "steps/look.py:drawn"})]})
    code = {"steps/mine.py": "def keep(table):\n    return table\n", "steps/look.py": "def drawn(output):\n    ...\n"}
    request = _request(recipe=charted, code=code, charts=["long"])
    assert request.model_dump(mode="json")["charts"] == ["long"]
    assert RunRequest.model_validate_json(request.model_dump_json()) == request
    note = SubmittedRun(run_id="run-1", kind="run", request=request,
                        charts_refused=[RefusedChart(step="long", error="its figure didn't come back")])
    dump_model(note, tmp_path / "run-1.yaml")
    assert load_model(SubmittedRun, tmp_path / "run-1.yaml") == note
    # A recipe whose step names a chart can still be run with none asked for (a try), its code left out.
    assert _request(recipe=charted).charts == []
    for wrong in (
        {"recipe": plain, "charts": ["long"]},  # the step names no chart
        {"recipe": charted, "code": code, "charts": ["other"]},  # no such step
        {"recipe": charted, "code": code, "charts": ["long", "long"]},
        {"recipe": charted, "charts": ["long"]},  # the chart's code isn't in the request
    ):
        with pytest.raises(ValidationError):
            _request(**wrong)
