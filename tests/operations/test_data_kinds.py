"""A kind of data is one registration (#465; docs/engineering/DATA.md → "A kind of data").

The runner asks each input's and each output's kind what to do, so a kind it has never heard of runs through
a recipe: handed to a step, returned by one, stored, and reused on the next run. This file adds one and
touches nothing of ``operations/recipes.py``; if it fails, the runner has grown a test for a kind.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from latris.operations import data_kinds, datasets, recipes
from latris.operations.init import init_project
from latris.repo import store
from latris.repo.layout import ProjectPaths
from latris.schema import StepRun

STEPS = '''
def remarks(table):
    """A table in, a kind of the test's own out: a list of remarks."""
    return [f"{row.site} reached {row.level}" for row in table.itertuples()]


def counted(notes):
    """That kind in, a table out."""
    import pandas as pd

    assert isinstance(notes, list), type(notes)
    return pd.DataFrame({"remarks": [len(notes)], "longest": [max(len(n) for n in notes)]})


def worked_out_later(table):
    """That kind, not worked out yet: the runner's watch covers the reading it does then."""
    return lambda: [open("elsewhere.txt", encoding="utf-8").read()]


def reads_its_notes(notes: "as a file"):
    import pandas as pd

    with open(notes, encoding="utf-8") as handle:
        return pd.DataFrame({"characters": [len(handle.read())]})
'''


class Notes(data_kinds.Kind):
    """A list of remarks, stored as JSON. Asked for ``as a file``, it is handed as the path of its object."""

    name = "notes"

    def made(self, returned: Any) -> bool:
        return callable(returned) or isinstance(returned, list) and all(isinstance(item, str) for item in returned)

    def output(self, running: data_kinds.Running, step: Any, returned: Any,
               watch: data_kinds.Watch) -> data_kinds.Output:
        if callable(returned):  # still to be worked out, which is the step's own code running
            with store.scratch_folder(running.paths.root) as folder, watch(folder):
                returned = returned()
        data = json.dumps(returned).encode("utf-8")
        fields = {"stored_as": store.put_bytes(running.paths.root, data), "output_type": self.name,
                  "output": "sha256:" + hashlib.sha256("\n".join(returned).encode("utf-8")).hexdigest(),
                  "rows": len(returned), "succeeded": True}
        return data_kinds.Output(fields, lambda: contextlib.nullcontext(returned))

    def hand_output(self, running: data_kinds.Running, source: str, record: StepRun, asked: Any) -> tuple[Any, str]:
        assert record.stored_as is not None and record.output is not None
        place = store.path(running.paths.root, record.stored_as)
        if asked == "as a file":
            return str(place), record.output
        return json.loads(place.read_text(encoding="utf-8")), record.output

    def output_files(self, running: data_kinds.Running, source: str, record: StepRun) -> tuple[Path, ...]:
        assert record.stored_as is not None
        return (store.path(running.paths.root, record.stored_as),)

    def verify(self, root: Path, record: StepRun) -> None:
        assert record.stored_as is not None
        store.verify(root, record.stored_as)


@pytest.fixture
def notes(monkeypatch) -> Iterator[Notes]:
    """The kind, registered for one test. A record names its kind from a closed list (``schema/recipes.py``:
    a real kind adds its name there), so the list is opened for the test and closed again after it."""
    field = StepRun.model_fields["output_type"]
    closed = field.annotation
    field.annotation = str | None  # type: ignore[assignment]
    StepRun.model_rebuild(force=True)
    kind = Notes()
    monkeypatch.setitem(data_kinds.KINDS, kind.name, kind)
    try:
        yield kind
    finally:
        field.annotation = closed
        StepRun.model_rebuild(force=True)


@pytest.fixture
def root(tmp_path: Path, git_identity) -> Path:
    root = tmp_path / "proj"
    init_project(root, statement="How high does the river get?")
    csv = tmp_path / "readings.csv"
    pd.DataFrame({"site": ["a", "b", "c"], "level": [1.5, 2.5, 4.0]}).to_csv(csv, index=False)
    datasets.add_dataset(csv, name="readings", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "river.py").write_text(STEPS, encoding="utf-8")
    return root


def _recipe(root: Path, last: str = "steps/river.py:counted") -> None:
    recipes.create_recipe("river", datasets={"readings": "readings"}, outputs=["counted"], root=root, steps=[
        {"name": "remarks", "run": "steps/river.py:remarks", "inputs": {"table": "readings"}},
        {"name": "counted", "run": last, "inputs": {"notes": "remarks"}},
    ])


def test_a_kind_the_runner_has_never_heard_of_is_returned_stored_and_handed_on(root: Path, notes: Notes) -> None:
    _recipe(root)
    outcome, _ = recipes.run("river", root=root)
    assert outcome.succeeded, [r.error for r in outcome.runs]
    made, counted = outcome.runs
    assert (made.output_type, made.rows) == ("notes", 3)
    assert json.loads(store.path(root, made.stored_as).read_text(encoding="utf-8")) == [
        "a reached 1.5", "b reached 2.5", "c reached 4.0"]
    # The step that read it records the kind's own fingerprint of it, and got it as the kind hands it.
    assert counted.inputs == {"notes": made.output}
    assert counted.output_type == "table"
    table = recipes._from_store(root, counted.stored_as)
    assert table.to_dict("records") == [{"remarks": 3, "longest": 13}]


def test_its_output_is_reused_while_the_store_has_it_and_made_again_when_it_does_not(root: Path, notes: Notes) -> None:
    _recipe(root)
    first, _ = recipes.run("river", root=root)
    second, sha = recipes.run("river", root=root)
    assert second.reused == ["remarks", "counted"] and sha is None
    assert [r.id for r in second.runs] == [r.id for r in first.runs]

    gone = store.path(root, first.runs[0].stored_as)
    gone.chmod(0o644)  # a stored object is read-only, and Windows won't delete one
    gone.unlink()  # the kind's own check finds it gone
    third, _ = recipes.run("river", root=root)
    assert third.reused == ["counted"]
    assert third.runs[0].id != first.runs[0].id and third.runs[0].output == first.runs[0].output


def test_the_kind_says_what_an_annotation_asks_for_and_which_files_the_step_may_read(root: Path, notes: Notes) -> None:
    _recipe(root, last="steps/river.py:reads_its_notes")
    outcome, _ = recipes.run("river", root=root)
    assert outcome.succeeded, [r.error for r in outcome.runs]
    made, read = outcome.runs
    assert recipes._from_store(root, read.stored_as).to_dict("records") == [
        {"characters": len(store.path(root, made.stored_as).read_text(encoding="utf-8"))}]
    assert read.inputs == {"notes": made.output}  # the same fingerprint however it was asked for


def test_what_a_kind_works_out_after_the_step_returned_is_held_to_what_the_step_may_read(
    root: Path, notes: Notes, monkeypatch,
) -> None:
    (root / "elsewhere.txt").write_text("not handed to the step", encoding="utf-8")
    monkeypatch.chdir(root)
    recipes.create_recipe("river", datasets={"readings": "readings"}, outputs=["later"], root=root, steps=[
        {"name": "later", "run": "steps/river.py:worked_out_later", "inputs": {"table": "readings"}}])
    outcome, _ = recipes.run("river", root=root)
    record = outcome.runs[-1]
    assert not record.succeeded and record.stored_as is None
    assert "elsewhere.txt" in record.error


def test_a_kind_that_is_not_registered_is_not_reused_and_not_read(root: Path, notes: Notes) -> None:
    _recipe(root)
    recipes.run("river", root=root)
    del data_kinds.KINDS["notes"]  # as a Latris without the kind reads the same records
    outcome, _ = recipes.run("river", root=root, fresh=False)
    assert not outcome.succeeded  # the step returns a list again, which this Latris holds to being a table
    assert outcome.reused == [] and outcome.runs[-1].step == "remarks"


def test_every_kind_a_record_or_a_dataset_can_name_is_registered() -> None:
    from typing import get_args

    from latris.schema.datasets import DatasetKind
    from latris.schema.recipes import DataType

    assert set(get_args(DataType)) == set(data_kinds.KINDS) == set(get_args(DatasetKind))


# ── What a record says it made (a host's runner's records are held to it) ───────────────────────────


def _record(**fields: Any) -> StepRun:
    from latris.schema import new_id
    from latris.schema.common import HumanActor

    return StepRun(id=new_id("data-run"), step_id=new_id("step"), step="s", recipe_id=new_id("recipe"), recipe="r",
                   recipe_commit="", succeeded=True, author=HumanActor(name="A"), duration_seconds=0.0, **fields)


def test_a_record_describes_one_output_of_one_kind_or_none() -> None:
    from latris.schema.grids import GridSummary, GridVariableSummary

    made, held = "sha256:" + "a" * 64, "sha256:" + "b" * 64
    table = {"output_type": "table", "output": made, "stored_as": held, "rows": 2}
    assert data_kinds.described(_record()) is None  # a step that raised before it made anything
    assert data_kinds.described(_record(**table)) is data_kinds.TABLE
    variable = GridVariableSummary(name="tas", dimensions=["time"], type="float32", units="K")
    computed = GridSummary(dimensions={"time": 2}, variables=[variable.model_copy(update={"cells": 2, "mean": 1.0})])
    grid = {"output_type": "grid", "output": made, "stored_as": held, "grid": computed}
    assert data_kinds.described(_record(**grid)).name == "grid"
    lazy = {"output_type": "grid", "lazy": True, "fingerprint": made,
            "grid": GridSummary(dimensions={"time": 2}, variables=[variable], computed=False)}
    assert data_kinds.described(_record(**lazy)).name == "grid"
    for fields, why in (
        ({"output": made}, "describes an output of no kind"),
        ({"stored_as": held}, "describes an output of no kind"),
        ({"rows": 2}, "describes an output of no kind"),
        ({"lazy": True}, "describes an output of no kind"),
        ({**table, "rows": None}, "doesn't describe a table"),
        ({**table, "stored_as": None}, "doesn't describe a table"),
        ({**table, "grid": computed}, "what only another kind's record has (grid)"),
        ({**grid, "rows": 2}, "what only another kind's record has (rows)"),
        ({**grid, "grid": None}, "doesn't describe a grid"),
        ({**grid, "stored_as": None}, "doesn't describe a grid"),
        ({**lazy, "stored_as": held}, "doesn't describe a grid"),
        ({**lazy, "output": made}, "doesn't describe a grid"),
        ({**lazy, "fingerprint": None}, "doesn't describe a grid"),
        ({**lazy, "grid": computed}, "doesn't describe a grid"),  # statistics nobody worked out
    ):
        with pytest.raises(ValueError, match=why.replace("(", r"\(").replace(")", r"\)")):
            data_kinds.described(_record(**fields))


def test_a_description_agrees_when_only_a_sum_was_rounded_another_way() -> None:
    from latris.schema.grids import GridSummary, GridVariableSummary
    from latris.schema.recipes import ColumnSummary

    found = ColumnSummary(name="hours", type="float64", missing=0, distinct=3, minimum=-2000.0, maximum=1000.0,
                          mean=100.0, std=3.0)
    assert data_kinds.agrees(found, found)
    near = data_kinds.ROUNDING * 2000.0  # the rounding allowed, against the largest value summarised
    assert data_kinds.agrees(found.model_copy(update={"mean": 100.0 + near * 0.9, "std": 3.0 - near * 0.9}), found)
    assert not data_kinds.agrees(found.model_copy(update={"mean": 100.0 + near * 1.1}), found)
    assert not data_kinds.agrees(found.model_copy(update={"std": 3.0 - near * 1.1}), found)
    # Nothing else may differ at all: a smallest or largest value is one of the values, not a sum.
    for other in ({"minimum": -2000.0 + near / 2}, {"maximum": 1000.0 - near / 2}, {"missing": 1}, {"distinct": 2},
                  {"type": "int64"}, {"name": "Hours"}, {"mean": None}, {"std": None}):
        assert not data_kinds.agrees(found.model_copy(update=other), found), other
    assert not data_kinds.agrees(found.model_copy(update={"mean": 100.0}), found.model_copy(update={"mean": None}))
    # Text and dates have no sum: they are the same or they aren't.
    text = ColumnSummary(name="team", type="string", missing=0, distinct=2, minimum="blue", maximum="red")
    assert data_kinds.agrees(text, text) and not data_kinds.agrees(text.model_copy(update={"maximum": "rod"}), text)
    # All zeros: nothing to round.
    zero = found.model_copy(update={"minimum": 0.0, "maximum": 0.0, "mean": 0.0, "std": 0.0})
    assert data_kinds.agrees(zero, zero) and not data_kinds.agrees(zero.model_copy(update={"mean": 1e-300}), zero)
    # A list is the same things in the same order; a mapping the same things in any order.
    assert data_kinds.agrees({"rows": 2, "columns": [found, text]}, {"columns": [found, text], "rows": 2})
    assert not data_kinds.agrees({"rows": 2, "columns": [text, found]}, {"rows": 2, "columns": [found, text]})
    assert not data_kinds.agrees({"rows": 2, "columns": [found]}, {"rows": 2, "columns": [found, text]})
    assert not data_kinds.agrees({"rows": 2}, {"rows": 2, "columns": []})
    assert not data_kinds.agrees({"rows": 3, "columns": []}, {"rows": 2, "columns": []})
    assert not data_kinds.agrees([found], {"rows": 2}) and not data_kinds.agrees({"rows": 2}, [found])
    # One kind's description is never another's, and nothing at all isn't a description.
    variable = GridVariableSummary(name="hours", type="float64", minimum=-2000.0, maximum=1000.0, mean=100.0, std=3.0)
    grid = GridSummary(dimensions={"time": 2, "lat": 3}, coordinates=["lat", "time"], variables=[variable])
    assert not data_kinds.agrees(found, variable) and not data_kinds.agrees(None, grid)
    assert data_kinds.agrees(grid.model_copy(update={"dimensions": {"lat": 3, "time": 2}, "variables": [
        variable.model_copy(update={"mean": 100.0 + near / 2})]}), grid)
    assert not data_kinds.agrees(grid.model_copy(update={"dimensions": {"lat": 3, "time": 3}}), grid)
    assert not data_kinds.agrees(grid.model_copy(update={"coordinates": ["time", "lat"]}), grid)
    assert not data_kinds.agrees(grid.model_copy(update={"computed": False}), grid)
