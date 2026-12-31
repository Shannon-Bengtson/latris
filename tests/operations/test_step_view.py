"""A view of what a step did, for tables (#364; docs/engineering/DATA.md → "Seeing each step").

Every expected number here is worked out from the table the test writes, not by the code under test.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from latris.operations import recipes, step_view
from latris.operations.errors import NotFoundError
from latris.operations.step_view import KeyNotUniqueError, view_step
from latris.repo import store
from latris.repo.layout import ProjectPaths
from tests.store_objects import remove_object

ROWS = 5000  # "a large table": far more rows than a sample shows

STEPS = '''
"""Steps for the readings table. Plain functions: nothing here knows about Latris."""
import pandas as pd


def by_value(table):
    """Largest value first."""
    return table.sort_values("value", ascending=False)


def alter(table, *, row, to):
    """One cell: the value of reading ``row`` becomes ``to``."""
    table.loc[table["id"] == row, "value"] = to
    return table


def twice(table):
    """The first two readings again, at the end."""
    return pd.concat([table, table.head(2)])


def reshape(table):
    """Drop readings 2 and 3, add reading 9001, blank one note, change one station, add a column."""
    out = table[~table["id"].isin([2, 3])].copy()
    out.loc[out["id"] == 10, "note"] = None
    out.loc[out["id"] == 11, "station"] = "z"
    out.loc[out["id"] == 12, "value"] = float("nan")
    extra = pd.DataFrame({"id": [9001], "station": ["new"], "value": [1.5], "note": ["added"]})
    out = pd.concat([out, extra], ignore_index=True)
    out["double"] = out["value"] * 2
    return out.drop(columns=["count"])


def renamed(table):
    return table.rename(columns={"id": "reading"})


def as_text(table):
    table["id"] = table["id"].astype(str)
    return table


def first_of_each(table):
    return table.drop_duplicates("station")


def joined(table, other):
    return table.merge(other[["id"]], on="id")


def made():
    return pd.DataFrame({"id": [1, 2], "value": [0.5, float("inf")]})


def counts_up(table, *, row):
    table.loc[table["id"] == row, "count"] += 1
    return table


def broken(table):
    raise KeyError("no column 'snow'")
'''


def _readings() -> pd.DataFrame:
    """Readings 1..ROWS: the station cycles a, b, c, d; the value is the id times 0.5; the count is big
    whole numbers, past where a float holds each one exactly."""
    ids = np.arange(1, ROWS + 1)
    return pd.DataFrame({
        "id": ids,
        "station": np.array(["a", "b", "c", "d"])[(ids - 1) % 4],
        "value": ids * 0.5,
        "note": ["n" + str(i) for i in ids],
        "count": 2**60 + ids,
    })


def _base(base: Path) -> Path:
    from latris.operations import datasets
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="What did each step do?")
    csv = base / "readings.csv"
    _readings().to_csv(csv, index=False)
    datasets.add_dataset(csv, name="readings", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "readings.py").write_text(STEPS, encoding="utf-8")
    return root


@pytest.fixture
def root(built_once) -> Path:
    return built_once(_base)


def _recipe(root: Path, name: str, *steps: dict[str, Any], output: str | None = None) -> None:
    recipes.create_recipe(name, datasets={"readings": "readings"}, outputs=[output or steps[-1]["name"]],
                          root=root, steps=list(steps))
    outcome, _ = recipes.run(name, root=root)
    assert outcome.succeeded, [r.error for r in outcome.runs]


def _one(root: Path, function: str, *, key: list[str] | None = None, **params: Any) -> step_view.StepView:
    _recipe(root, "r", {"name": "s", "run": f"steps/readings.py:{function}", "inputs": {"table": "readings"},
                        "params": params, "key": key or []})
    return view_step("r", "s", root=root)


# ── The output ─────────────────────────────────────────────────────────────────────────────────────────


def test_the_output_has_columns_types_rows_statistics_and_a_labelled_sample(root: Path) -> None:
    view = _one(root, "by_value")
    out = view.output
    assert out.rows == ROWS
    assert [(c.name, c.type) for c in out.columns] == [
        ("id", "int64"), ("station", "string"), ("value", "float64"), ("note", "string"), ("count", "int64")]
    value = next(c for c in out.columns if c.name == "value")
    # 0.5, 1.0, … 2500.0: the mean of 1..5000 is 2500.5, halved.
    assert (value.minimum, value.maximum, value.mean, value.missing, value.distinct) == (0.5, 2500.0, 1250.25, 0, ROWS)
    assert out.fingerprint.startswith("sha256:")
    sample = out.sample
    assert sample.sampled is True and (sample.shown, sample.of, sample.complete) == (10, ROWS, False)
    assert "first 10 of 5000 rows" in sample.how
    assert [row["id"] for row in sample.rows] == list(range(ROWS, ROWS - 10, -1))  # sorted: largest first
    assert sample.rows[0] == {"id": 5000, "station": "d", "value": 2500.0, "note": "n5000", "count": 2**60 + 5000}
    assert (view.run_id.startswith("data-run_"), view.step, view.recipe) == (True, "s", "r")


def test_a_sample_never_changes_a_count_or_a_statistic(root: Path) -> None:
    _recipe(root, "r", {"name": "s", "run": "steps/readings.py:alter", "inputs": {"table": "readings"},
                        "params": {"row": 4321, "to": -1.0}, "key": ["id"]})
    few = view_step("r", "s", sample=0, listed=1, root=root)
    many = view_step("r", "s", sample=1000, listed=1000, root=root)
    assert few.output.sample.rows == [] and len(many.output.sample.rows) == 1000
    assert few.output.columns == many.output.columns and few.output.rows == many.output.rows
    assert few.change is not None and many.change is not None
    counts = {"rows_added", "rows_removed", "rows_matched", "cells_changed", "cells_compared", "columns"}
    assert few.change.model_dump(include=counts) == many.change.model_dump(include=counts)
    assert few.change.largest == many.change.largest  # one change: the list of one holds it
    with pytest.raises(ValueError, match="sample is 1001"):
        view_step("r", "s", sample=1001, root=root)
    with pytest.raises(ValueError, match="listed is -1"):
        view_step("r", "s", listed=-1, root=root)


def test_it_says_which_parts_are_exact_and_which_a_sample(root: Path) -> None:
    view = _one(root, "alter", key=["id"], row=7, to=0.0)
    assert view.sampled == ["output.sample", "inputs[].table.sample"]
    assert {"output.rows", "output.columns", "change.cells_changed", "change.largest",
            "change.rows_added"} <= set(view.whole_table)
    assert not set(view.sampled) & set(view.whole_table)
    side = _one_more(root, "by_value")
    assert not [part for part in side.whole_table if part.startswith("change.")]


def _one_more(root: Path, function: str) -> step_view.StepView:
    recipes.create_recipe("r2", datasets={"readings": "readings"}, outputs=["s"], root=root, steps=[
        {"name": "s", "run": f"steps/readings.py:{function}", "inputs": {"table": "readings"}}])
    assert recipes.run("r2", root=root)[0].succeeded
    return view_step("r2", "s", root=root)


# ── Change, or side by side ────────────────────────────────────────────────────────────────────────────


def test_a_sorted_table_shows_no_change_with_a_key(root: Path) -> None:
    view = _one(root, "by_value", key=["id"])
    change = view.change
    assert view.comparison == "change" and change is not None
    assert (change.rows_added, change.rows_removed, change.cells_changed) == (0, 0, 0)
    assert (change.rows_before, change.rows_after, change.rows_matched) == (ROWS, ROWS, ROWS)
    assert change.cells_compared == ROWS * 4  # every column but the key
    assert change.largest == [] and change.other_changes == []
    assert change.row_order_changed is True  # every row moved, and that is all
    assert all(c.cells_changed == 0 and c.before == c.after for c in change.columns)


def test_a_sorted_table_is_side_by_side_without_a_key_and_not_called_a_change(root: Path) -> None:
    view = _one(root, "by_value")
    assert view.comparison == "side_by_side" and view.change is None
    assert "has no key" in view.explanation and "not a view of what changed" in view.explanation
    (only,) = view.inputs
    assert (only.argument, only.source, only.kind) == ("table", "readings", "dataset")
    assert only.table is not None and only.table.rows == view.output.rows == ROWS
    assert only.table.sample.rows[0]["id"] == 1 and view.output.sample.rows[0]["id"] == ROWS
    assert only.table.fingerprint != view.output.fingerprint  # same rows, another order: another table


def test_one_altered_cell_in_a_large_table_is_first_in_the_largest_changes(root: Path) -> None:
    # Reading 4321 is far past any sample; its value was 2160.5.
    view = _one(root, "alter", key=["id"], row=4321, to=-1.0)
    change = view.change
    assert change is not None
    assert (change.cells_changed, change.rows_added, change.rows_removed) == (1, 0, 0)
    first = change.largest[0]
    assert (first.key, first.column, first.before, first.after, first.difference) == (
        {"id": 4321}, "value", 2160.5, -1.0, -2161.5)
    assert len(change.largest) == 1
    assert {c.name: c.cells_changed for c in change.columns} == {
        "id": 0, "station": 0, "value": 1, "note": 0, "count": 0}
    assert 4321 not in [row["id"] for row in view.output.sample.rows]  # the sample would have missed it
    value = next(c for c in change.columns if c.name == "value")
    assert value.before is not None and value.after is not None
    assert (value.before.minimum, value.after.minimum) == (0.5, -1.0)
    assert change.row_order_changed is False


def test_the_largest_changes_are_ranked_over_the_whole_table(root: Path) -> None:
    _recipe(root, "r",
            {"name": "one", "run": "steps/readings.py:alter", "inputs": {"table": "readings"},
             "params": {"row": 5, "to": 3.5}},  # was 2.5: a change of 1
            {"name": "two", "run": "steps/readings.py:alter", "inputs": {"table": "one"},
             "params": {"row": 4000, "to": 0.0}},  # was 2000: a change of 2000
            {"name": "three", "run": "steps/readings.py:alter", "inputs": {"table": "two"},
             "params": {"row": 2000, "to": 1100.0}, "key": ["id"]})  # was 1000: a change of 100
    last = view_step("r", "three", root=root).change
    assert last is not None and [c.key for c in last.largest] == [{"id": 2000}]  # against its own input alone
    assert view_step("r", "three", root=root).inputs[0].kind == "step"
    recipes.create_recipe("whole", datasets={"readings": "readings"}, outputs=["all"], root=root, steps=[
        {"name": "all", "run": "steps/readings.py:reshape", "inputs": {"table": "readings"}, "key": ["id"]}])
    assert recipes.run("whole", root=root)[0].succeeded
    listed = view_step("whole", "all", listed=1, root=root).change
    assert listed is not None and listed.cells_changed == 3 and len(listed.other_changes) == 1


def test_rows_added_and_removed_columns_and_changes_with_no_size(root: Path) -> None:
    change = _one(root, "reshape", key=["id"]).change
    assert change is not None
    assert (change.rows_before, change.rows_after) == (ROWS, ROWS - 1)
    assert (change.rows_added, change.rows_removed, change.rows_matched) == (1, 2, ROWS - 2)
    assert change.added_keys == [{"id": 9001}] and change.removed_keys == [{"id": 2}, {"id": 3}]
    assert change.cells_compared == (ROWS - 2) * 3  # station, value, note: in both, and not the key
    assert change.cells_changed == 3
    assert change.largest == []  # a value that went missing has no size
    assert [(c.key, c.column, c.before, c.after, c.difference) for c in change.other_changes] == [
        ({"id": 10}, "note", "n10", None, None),
        ({"id": 11}, "station", "c", "z", None),
        ({"id": 12}, "value", 6.0, None, None),
    ]
    by_name = {c.name: c for c in change.columns}
    assert (by_name["double"].status, by_name["double"].cells_changed, by_name["double"].before) == ("added", None, None)
    assert (by_name["count"].status, by_name["count"].after) == ("removed", None)
    assert by_name["id"].is_key and by_name["id"].cells_changed == 0
    assert by_name["value"].after is not None and by_name["value"].after.missing == 1


def test_a_whole_number_past_what_a_float_holds_is_compared_exactly(root: Path) -> None:
    change = _one(root, "counts_up", key=["id"], row=77).change
    assert change is not None and change.cells_changed == 1
    (only,) = change.largest
    assert (only.key, only.before, only.after, only.difference) == ({"id": 77}, 2**60 + 77, 2**60 + 78, 1)


def test_whole_numbers_a_float_cannot_tell_apart_are_ranked_exactly() -> None:
    # 2**60, 2**60 + 1 and 2**60 + 2 are one float: ranked through floats, every size here would be 0 and
    # the first row would win. The larger change is in the later row, and in the later column.
    big = 2**60
    before = pd.DataFrame({"k": [1, 2, 3], "n": [big, big, big], "u": pd.array([big] * 3, dtype="uint64")})
    after = pd.DataFrame({"k": [1, 2, 3], "n": [big + 1, big + 2, big - 3],
                          "u": pd.array([big, big + 4, big], dtype="uint64")})
    assert float(big) == float(big + 1) == float(big + 2)
    first = step_view._change("table", before, after, ["k"], 1)
    assert [(c.key["k"], c.column, c.difference) for c in first.largest] == [(2, "u", 4)]
    assert first.cells_changed == 4
    every = step_view._change("table", before, after, ["k"], 10)
    assert [(c.key["k"], c.column, c.difference) for c in every.largest] == [
        (2, "u", 4), (3, "n", -3), (2, "n", 2), (1, "n", 1)]
    # At the ends of the type, where a difference doesn't fit the type itself.
    low, high = -2**63, 2**63 - 1
    ends = step_view._change("table", pd.DataFrame({"k": [1, 2], "n": [low, 0]}),
                             pd.DataFrame({"k": [1, 2], "n": [high, 5]}), ["k"], 1)
    assert [(c.key["k"], c.difference) for c in ends.largest] == [(1, 2**64 - 1)]


def test_a_whole_number_and_a_fraction_are_ranked_by_the_difference_shown() -> None:
    before = pd.DataFrame({"k": [1, 2, 3], "n": [10, 20, 30], "x": [1.0, 2.0, 3.0]})
    after = pd.DataFrame({"k": [1, 2, 3], "n": [10.5, 20.0, 27.0], "x": [1.0, 2.25, 3.0]})
    change = step_view._change("table", before, after, ["k"], 10)
    assert [(c.key["k"], c.column, c.difference) for c in change.largest] == [(3, "n", -3.0), (1, "n", 0.5),
                                                                             (2, "x", 0.25)]
    sizes = [abs(c.difference) for c in change.largest if c.difference is not None]
    assert sizes == sorted(sizes, reverse=True)


# ── A key that doesn't fit ─────────────────────────────────────────────────────────────────────────────


def test_a_key_that_is_not_unique_is_refused_with_the_duplicates_named(root: Path) -> None:
    _recipe(root, "r", {"name": "s", "run": "steps/readings.py:twice", "inputs": {"table": "readings"},
                        "key": ["id"]})
    with pytest.raises(KeyNotUniqueError) as refused:
        view_step("r", "s", root=root)
    assert refused.value.duplicates == [({"id": 1}, 2), ({"id": 2}, 2)]
    said = str(refused.value)
    assert "doesn't identify a row of the step's output" in said
    assert "id=1 (2 rows); id=2 (2 rows)" in said


def test_a_key_of_several_columns_names_each_duplicate_once(root: Path) -> None:
    _recipe(root, "r", {"name": "s", "run": "steps/readings.py:twice", "inputs": {"table": "readings"},
                        "key": ["station", "value"]})
    with pytest.raises(KeyNotUniqueError, match=r"station='a', value=0\.5 \(2 rows\); station='b', value=1\.0"):
        view_step("r", "s", root=root)


def test_a_key_the_output_does_not_have_is_refused(root: Path) -> None:
    _recipe(root, "r", {"name": "s", "run": "steps/readings.py:by_value", "inputs": {"table": "readings"},
                        "key": ["reading"]})
    with pytest.raises(ValueError, match="the key names 'reading', which the step's output doesn't have"):
        view_step("r", "s", root=root)


@pytest.mark.parametrize(("function", "key", "why"), [
    ("renamed", "reading", "the input has no column 'reading'"),
    ("as_text", "id", "the key's type differs between input and output: id (int64 in the input, string in the"),
    ("first_of_each", "station", "doesn't identify a row of the input: more than one row has station='a' (1250 rows)"),
])
def test_a_key_that_cannot_match_the_input_is_side_by_side_saying_why(root: Path, function: str, key: str,
                                                                    why: str) -> None:
    view = _one(root, function, key=[key])
    assert view.comparison == "side_by_side" and view.change is None
    assert why in view.explanation and "rows not matched" in view.explanation


def test_a_missing_key_value_matches_a_missing_one() -> None:
    before = pd.DataFrame({"k": ["a", None, "c"], "v": [1.0, 2.0, 3.0]})
    after = pd.DataFrame({"k": [None, "c", "d"], "v": [2.0, 30.0, 4.0]})
    change = step_view._change("table", before, after, ["k"], 10)
    assert (change.rows_matched, change.rows_added, change.rows_removed, change.cells_changed) == (2, 1, 1, 1)
    assert [(c.key, c.difference) for c in change.largest] == [({"k": "c"}, 27.0)]
    assert change.added_keys == [{"k": "d"}] and change.removed_keys == [{"k": "a"}]


def test_values_are_compared_as_values_whatever_holds_them() -> None:
    before = pd.DataFrame({
        "k": [1, 2, 3, 4],
        "n": pd.array([1, 2, None, 4], dtype="Int64"),
        "f": [1.0, np.nan, np.inf, 4.0],
        "c": pd.Categorical(["u", "v", "u", "v"]),
        "t": pd.to_datetime(["2020-01-01", "2020-01-02", "2020-01-03", None]),
        "b": [True, False, True, False],
    })
    after = pd.DataFrame({
        "k": [1, 2, 3, 4],
        "n": [1.0, 2.5, np.nan, 4.0],  # whole numbers became fractions: 2 → 2.5 is the one change
        "f": [1.0, np.nan, -np.inf, 5.0],
        "c": ["u", "v", "w", "v"],  # a category is its value
        "t": pd.to_datetime(["2020-01-01", "2020-01-02", "2021-01-03", None]),
        "b": [True, False, False, False],
    })
    change = step_view._change("table", before, after, ["k"], 10)
    assert {c.name: c.cells_changed for c in change.columns} == {"k": 0, "n": 1, "f": 2, "c": 1, "t": 1, "b": 1}
    assert {c.name: (c.type_before, c.type_after) for c in change.columns}["c"] == ("category[string]", "string")
    # f: 4 → 5 has a size; +inf → -inf is infinitely far, so it is first, with no finite difference to give.
    assert [(c.key["k"], c.column, c.before, c.after, c.difference) for c in change.largest] == [
        (3, "f", "inf", "-inf", None), (4, "f", 4.0, 5.0, 1.0), (2, "n", 2, 2.5, 0.5)]
    assert [(c.key["k"], c.column) for c in change.other_changes] == [(3, "c"), (3, "t"), (3, "b")]
    assert change.other_changes[1].before == "2020-01-03T00:00:00"


# ── Other shapes of step ───────────────────────────────────────────────────────────────────────────────


def test_a_step_reading_two_tables_is_side_by_side_with_both(root: Path) -> None:
    _recipe(root, "r",
            {"name": "sorted", "run": "steps/readings.py:by_value", "inputs": {"table": "readings"}},
            {"name": "both", "run": "steps/readings.py:joined", "inputs": {"table": "readings", "other": "sorted"},
             "key": ["id"]})
    view = view_step("r", "both", root=root)
    assert view.comparison == "side_by_side" and view.change is None and "reads 2 tables" in view.explanation
    assert [(i.argument, i.kind, i.table is not None) for i in view.inputs] == [
        ("table", "dataset", True), ("other", "step", True)]


def test_a_step_reading_nothing_shows_its_output_alone(root: Path) -> None:
    recipes.create_recipe("r", outputs=["s"], root=root, steps=[{"name": "s", "run": "steps/readings.py:made"}])
    assert recipes.run("r", root=root)[0].succeeded
    view = view_step("r", "s", root=root)
    assert view.comparison == "output_only" and view.inputs == [] and view.change is None
    assert view.output.sample.complete and view.output.sample.how == "every row (2)"
    assert view.output.sample.rows == [{"id": 1, "value": 0.5}, {"id": 2, "value": "inf"}]  # not a missing value


def test_a_step_is_found_by_its_id_and_an_unknown_one_says_what_there_is(root: Path) -> None:
    view = _one(root, "by_value")
    assert view_step("r", view.step_id, root=root).run_id == view.run_id
    with pytest.raises(NotFoundError, match=r"recipe 'r' has no step 'nope' \(steps: s\)"):
        view_step("r", "nope", root=root)
    with pytest.raises(NotFoundError, match="no recipe 'nope'"):
        view_step("nope", "s", root=root)


# ── Which run, and when its tables aren't there ────────────────────────────────────────────────────────


def test_a_step_that_never_ran_says_to_run_the_recipe(root: Path) -> None:
    recipes.create_recipe("r", datasets={"readings": "readings"}, outputs=["s"], root=root, steps=[
        {"name": "s", "run": "steps/readings.py:broken", "inputs": {"table": "readings"}}])
    with pytest.raises(ValueError, match=r"has no run to show: run the recipe first \(latris data run r\)"):
        view_step("r", "s", root=root)
    assert not recipes.run("r", root=root)[0].succeeded
    with pytest.raises(ValueError, match=r"has no run to show \(its last run failed: KeyError"):
        view_step("r", "s", root=root)


def test_the_newest_successful_run_is_shown_and_a_later_failure_is_said(root: Path) -> None:
    first = _one(root, "alter", key=["id"], row=1, to=9.0)
    assert first.failed_since is None
    assert recipes.run("r", root=root, fresh=True)[0].succeeded  # a newer run, not a reuse of the first
    second = view_step("r", "s", root=root)
    assert second.run_id != first.run_id and second.ran_at >= first.ran_at
    file = ProjectPaths(root).data_steps_dir / "readings.py"
    file.write_text(file.read_text(encoding="utf-8").replace('table["id"] == row, "value"', 'table["idd"] == row, "v"'),
                    encoding="utf-8")
    assert not recipes.run("r", root=root)[0].succeeded
    after = view_step("r", "s", root=root)
    assert after.run_id == second.run_id and after.failed_since == "KeyError: 'idd'"


def test_a_dataset_changed_since_the_run_is_not_passed_off_as_what_the_step_read(root: Path) -> None:
    from latris.operations import datasets

    view = _one(root, "alter", key=["id"], row=1, to=9.0)
    assert view.comparison == "change"
    was = store.path(root, datasets.get_dataset("readings", root=root).fingerprint).read_text(encoding="utf-8")
    changed = root.parent / "readings-changed.csv"
    changed.write_text(was.replace("n5000", "edited"), encoding="utf-8")
    datasets.add_dataset(changed, name="readings", root=root)  # a new version of the dataset
    after = view_step("r", "s", root=root)
    assert after.comparison == "output_only" and after.change is None
    assert "has changed since this run" in after.explanation
    assert after.inputs[0].table is None and "has changed since this run" in (after.inputs[0].unavailable or "")
    assert after.output == view.output


def test_an_output_the_store_does_not_hold_or_no_longer_matches_is_refused(root: Path) -> None:
    _one(root, "by_value")
    stored_as = recipes.list_runs(root=root)[-1].stored_as
    assert stored_as is not None
    target = store.path(root, stored_as)
    kept = target.read_bytes()
    target.chmod(0o644)
    target.write_bytes(kept[:-1] + bytes([kept[-1] ^ 1]))
    with pytest.raises(ValueError, match="no longer match their fingerprint"):
        view_step("r", "s", root=root)
    remove_object(root, stored_as)
    with pytest.raises(ValueError, match=r"the data store doesn't hold it .* Run the recipe again \(latris data run r\)"):
        view_step("r", "s", root=root)


def test_a_view_runs_no_step_and_changes_nothing(root: Path) -> None:
    import subprocess

    _one(root, "alter", key=["id"], row=1, to=9.0)
    file = ProjectPaths(root).data_steps_dir / "readings.py"
    file.write_text("raise SystemExit('a view must not import a step')\n", encoding="utf-8")
    subprocess.run(["git", "commit", "-qam", "break the step"], cwd=root, check=True)
    before = (len(recipes.list_runs(root=root)), store.status(root).objects)
    view = view_step("r", "s", root=root)
    assert view.comparison == "change"
    assert (len(recipes.list_runs(root=root)), store.status(root).objects) == before
    status = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, encoding="utf-8", check=True)
    assert status.stdout == ""


# ── A property: the change agrees with a row-by-row reading ────────────────────────────────────────────

from hypothesis import given  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from tests.properties import PROPERTY  # noqa: E402

_VALUE = st.one_of(st.none(), st.sampled_from([0.0, 1.0, -2.5, 1e12, float("inf")]))
_TEXT = st.one_of(st.none(), st.sampled_from(["a", "b", ""]))
_ROW = st.tuples(_VALUE, _TEXT)
_WHOLE = st.one_of(st.integers(-3, 3), st.integers(2**60 - 3, 2**60 + 3), st.sampled_from([-2**63, 2**63 - 1]))


@PROPERTY
@given(before=st.lists(_WHOLE, min_size=1, max_size=8), after=st.lists(_WHOLE, min_size=1, max_size=8),
       listed=st.integers(1, 8))
def test_whole_number_changes_are_listed_in_the_order_of_their_exact_differences(
        before: list[int], after: list[int], listed: int) -> None:
    """Whatever the whole numbers, near zero, past where a float tells them apart or at the ends of the
    type: the changes listed are the largest by Python's own exact arithmetic, the earlier row first among
    equals."""
    n = min(len(before), len(after))
    was = pd.DataFrame({"k": range(n), "n": pd.array(before[:n], dtype="int64")})
    now = pd.DataFrame({"k": range(n), "n": pd.array(after[:n], dtype="int64")})
    change = step_view._change("table", was, now, ["k"], listed)
    expected = sorted(((abs(after[k] - before[k]), k) for k in range(n) if after[k] != before[k]),
                      key=lambda pair: (-pair[0], pair[1]))[:listed]
    assert [(abs(c.difference or 0), c.key["k"]) for c in change.largest] == expected
    assert [c.difference for c in change.largest] == [after[k] - before[k] for _, k in expected]
    assert change.cells_changed == sum(after[k] != before[k] for k in range(n))


@PROPERTY
@given(before=st.dictionaries(st.integers(0, 12), _ROW, max_size=10),
       after=st.dictionaries(st.integers(0, 12), _ROW, max_size=10), seed=st.integers(0, 5))
def test_the_change_agrees_with_reading_the_two_tables_row_by_row(
        before: dict[int, tuple[float | None, str | None]], after: dict[int, tuple[float | None, str | None]],
        seed: int) -> None:
    """Whatever the rows and their order: the counts are those of a plain loop over the keys, and the
    largest changes are in order of size."""
    def table(rows: dict[int, tuple[float | None, str | None]], order: int) -> pd.DataFrame:
        keys = sorted(rows, key=lambda k: (k * (order + 1)) % 7)  # some other order each time
        return pd.DataFrame({"k": pd.array(keys, dtype="int64"),
                             "v": pd.array([rows[k][0] for k in keys], dtype="float64"),
                             "t": pd.array([rows[k][1] for k in keys], dtype="object")})

    change = step_view._change("table", table(before, seed), table(after, seed + 1), ["k"], 1000)
    both = sorted(set(before) & set(after))
    assert (change.rows_added, change.rows_removed, change.rows_matched) == (
        len(set(after) - set(before)), len(set(before) - set(after)), len(both))
    changed_v = [k for k in both if before[k][0] != after[k][0]]
    changed_t = [k for k in both if before[k][1] != after[k][1]]
    assert {c.name: c.cells_changed for c in change.columns} == {"k": 0, "v": len(changed_v), "t": len(changed_t)}
    assert change.cells_changed == len(changed_v) + len(changed_t) and change.cells_compared == 2 * len(both)
    sized = [k for k in changed_v if before[k][0] is not None and after[k][0] is not None]
    assert sorted(c.key["k"] for c in change.largest) == sorted(sized)
    sizes = [abs(after[c.key["k"]][0] - before[c.key["k"]][0]) for c in change.largest]  # type: ignore[operator]
    assert sizes == sorted(sizes, reverse=True)
    assert len(change.largest) + len(change.other_changes) == change.cells_changed
    assert sorted(k["k"] for k in change.added_keys) == sorted(set(after) - set(before))


# ── The step's own chart (#551) ────────────────────────────────────────────────────────────────────────

OWN_CHART = '''
import plotly.graph_objects as go


def total(output):
    return go.Figure([go.Bar(x=["value"], y=[float(output["value"].sum())])])


def broken(output):
    raise RuntimeError("no chart today")
'''


def _charted(root: Path, chart: str | None) -> None:
    (ProjectPaths(root).data_steps_dir / "charts.py").write_text(OWN_CHART, encoding="utf-8")
    step: dict[str, Any] = {"name": "s", "run": "steps/readings.py:by_value", "inputs": {"table": "readings"}}
    if chart is not None:
        step["chart"] = f"steps/charts.py:{chart}"
    _recipe(root, "r", step)


def test_a_step_with_no_chart_of_its_own_lists_none(root: Path) -> None:
    _charted(root, None)
    assert view_step("r", "s", root=root).own_chart is None


def test_a_made_chart_is_listed_with_its_figure_and_size(root: Path) -> None:
    from latris.operations import step_charts

    _charted(root, "total")
    [drawing] = step_charts.list_drawings(ProjectPaths(root))
    own = view_step("r", "s", root=root).own_chart
    assert own is not None
    assert (own.chart, own.state, own.current, own.stored_here) == ("steps/charts.py:total", "made", True, True)
    assert (own.chart_run_id, own.figure, own.size, own.error) == (drawing.id, drawing.figure, drawing.size, None)
    assert drawing.figure is not None and own.size == len(store.path(root, drawing.figure).read_bytes())
    remove_object(root, drawing.figure)
    assert view_step("r", "s", root=root).own_chart.stored_here is False  # type: ignore[union-attr]


def test_a_chart_changed_since_it_was_drawn_is_listed_as_not_current(root: Path) -> None:
    _charted(root, "total")
    charts_py = ProjectPaths(root).data_steps_dir / "charts.py"
    charts_py.write_text(OWN_CHART + "\n# changed\n", encoding="utf-8")
    own = view_step("r", "s", root=root).own_chart
    assert own is not None and (own.state, own.current) == ("made", False)


def test_a_failed_chart_is_listed_with_why_and_no_figure(root: Path) -> None:
    _charted(root, "broken")
    own = view_step("r", "s", root=root).own_chart
    assert own is not None and (own.state, own.figure, own.size, own.stored_here) == ("failed", None, None, False)
    assert own.error is not None and "no chart today" in own.error
    assert own.current is True


def test_a_chart_named_and_not_yet_run_is_listed_as_not_drawn(root: Path) -> None:
    from latris.operations import recipe_edit

    _charted(root, None)
    recipe_edit.set_step("r", "s", chart="steps/charts.py:total", root=root)
    own = view_step("r", "s", root=root).own_chart
    assert own is not None
    assert (own.chart, own.state, own.current, own.chart_run_id, own.figure) == (
        "steps/charts.py:total", "not_drawn", False, None, None)


def test_the_view_names_the_drawing_data_chart_own_gives_when_an_earlier_run_is_reused(
        root: Path, tmp_path: Path) -> None:
    """The data goes back to what it was: the recipe reuses the first run, not the newest, and the view's
    chart is the one ``data chart --own`` gives, of that run."""
    from latris.operations import charts, datasets

    _charted(root, "total")
    first = recipes.list_runs(root=root)[-1]
    original = tmp_path / "readings.csv"
    _readings().to_csv(original, index=False)
    changed = tmp_path / "changed" / "readings.csv"
    changed.parent.mkdir()
    _readings().assign(value=lambda t: t["value"] + 1).to_csv(changed, index=False)
    datasets.add_dataset(changed, name="readings", root=root)
    assert recipes.run("r", root=root)[0].succeeded
    datasets.add_dataset(original, name="readings", root=root)
    assert recipes.run("r", root=root)[0].succeeded
    newest = recipes.list_runs(root=root)[-1]
    assert newest.id != first.id  # the newest run is of the changed data; the first is reused now

    own = view_step("r", "s", root=root).own_chart
    given = charts.own_step_chart("r", "s", root=root)
    assert own is not None and given.own is not None
    assert (own.run_id, own.chart_run_id, own.state, own.current) == (first.id, given.own.chart_run_id, "made", True)
    assert view_step("r", "s", root=root).run_id == newest.id


# ── Inputs of another kind of data (#558) ──────────────────────────────────────────────────────────────

KINDS_STEPS = '''
"""Steps from a grid and shapes to a table. Plain functions: nothing here knows about Latris."""
import pandas as pd


def same(field):
    return field


def computed(field):
    return field.load()


def mean_by_time(field):
    return field["tas"].mean(["lat", "lon"]).to_dataframe().reset_index()


def per_region(regions):
    return pd.DataFrame({"id": regions["id"], "population": regions["population"]})
'''


def _kinds_base(base: Path) -> Path:
    from latris.operations import datasets
    from latris.operations.init import init_project
    from tests.operations.test_grid_view import field
    from tests.operations.test_shapes import regions, write

    root = base / "proj"
    init_project(root, statement="How warm is each region?")
    field().to_netcdf(base / "tas.nc", engine="h5netcdf")
    datasets.add_dataset(base / "tas.nc", name="tas", root=root)
    datasets.add_dataset(write(regions(), base, "gpkg"), name="regions", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "kinds.py").write_text(KINDS_STEPS, encoding="utf-8")

    def step(name: str, function: str, inputs: dict[str, str]) -> dict[str, Any]:
        return {"name": name, "run": f"steps/kinds.py:{function}", "inputs": inputs}

    recipes.create_recipe(
        "k", datasets={"tas": "tas", "regions": "regions"}, root=root,
        outputs=["from_lazy", "from_kept", "from_grid", "from_shapes", "from_made_shapes"], steps=[
            step("passed", "same", {"field": "tas"}),  # not an output, not kept: a lazy grid, never computed
            step("from_lazy", "mean_by_time", {"field": "passed"}),
            step("kept", "computed", {"field": "tas"}),  # computed, but neither an output nor kept: still stored
            step("from_kept", "mean_by_time", {"field": "kept"}),
            step("from_grid", "mean_by_time", {"field": "tas"}),
            step("from_shapes", "per_region", {"regions": "regions"}),
            step("shaped", "same", {"field": "regions"}),  # shapes, neither an output nor kept: still stored
            step("from_made_shapes", "per_region", {"regions": "shaped"}),
        ])
    outcome, _ = recipes.run("k", root=root)
    assert outcome.succeeded, [r.error for r in outcome.runs]
    return root


@pytest.fixture
def kinds(built_once) -> Path:
    return built_once(_kinds_base)


def _unavailable(root: Path, step: str) -> str:
    view = view_step("k", step, root=root)
    assert view.comparison == "output_only" and view.change is None and len(view.inputs) == 1
    assert view.inputs[0].table is None
    return view.inputs[0].unavailable or ""


def test_a_table_read_from_an_unkept_lazy_grid_says_it_was_never_computed(kinds: Path) -> None:
    from latris.operations import recipes as recipe_ops

    lazy = [r for r in recipe_ops.list_runs(root=kinds) if r.step == "passed"]
    assert lazy and lazy[-1].lazy  # what the test is about: the step handed on a grid it never computed
    why = _unavailable(kinds, "from_lazy")
    assert "step 'passed' handed on a lazy grid, not computed, so nothing of it is stored" in why
    assert "latris data step set k passed --keep" in why and "latris data grid k passed" in why
    assert "no record" not in why
    view = view_step("k", "from_lazy", root=kinds)
    assert view.explanation.startswith("What the step read can't be shown: step 'passed' handed on")


@pytest.mark.parametrize(("step", "made", "said", "view"), [("from_kept", "kept", "a grid", "data grid"),
                                                            ("from_made_shapes", "shaped", "shapes", "data shapes")])
def test_a_table_read_from_a_steps_grid_or_shapes_names_the_view_that_shows_it(
        kinds: Path, step: str, made: str, said: str, view: str) -> None:
    from latris.operations import recipes as recipe_ops

    # Neither an output nor kept, and computed: a grid or shapes made this way is stored all the same, so the
    # command named shows it.
    record = [r for r in recipe_ops.list_runs(root=kinds) if r.step == made][-1]
    assert record.stored_as and not record.lazy and made not in recipe_ops.get_recipe("k", kinds).outputs
    why = _unavailable(kinds, step)
    assert why == f"step {made!r} made {said}, which a table's view doesn't show: latris {view} k {made}"


@pytest.mark.parametrize(("step", "dataset", "said"), [("from_grid", "tas", "a grid"), ("from_shapes", "regions", "shapes")])
def test_a_table_read_from_a_grid_or_shapes_dataset_names_its_kind_and_its_command(
        kinds: Path, step: str, dataset: str, said: str) -> None:
    why = _unavailable(kinds, step)
    assert why == f"dataset {dataset!r} is {said}, which a table's view doesn't show: latris data show {dataset}"
    assert "add a step" not in why and "turns it into a table" not in why
