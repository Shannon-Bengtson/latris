"""Chart summaries of a table (#400; docs/engineering/DATA.md → "Seeing each step").

The numbers are checked against what is computed here without Latris: counts by numpy over every row, the
largest point of a series, a sample drawn twice.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.io as pio
import pytest

from latris.operations import charts

KINDS_OF_COLUMN = {
    "number": pd.Series([1.5, 2.5, 3.0, 4.0]),
    "whole": pd.Series([1, 2, 3, 4], dtype="int64"),
    "category": pd.Series(["a", "b", "a", "c"]),
    "flag": pd.Series([True, False, True, True]),
    "time": pd.Series(pd.date_range("2024-01-01", periods=4, freq="D")),
}


def _table() -> pd.DataFrame:
    return pd.DataFrame(KINDS_OF_COLUMN)


def _figure_reads_back(chart: charts.Chart) -> None:
    pio.from_json(chart.figure)  # raises on anything that isn't a valid Plotly figure


def _figure(chart: charts.Chart) -> dict:
    return json.loads(chart.figure)


# ── The suggestion ───────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("columns", "kind"), [
    (["number"], "histogram"),
    (["whole"], "histogram"),
    (["category"], "bar"),
    (["flag"], "bar"),  # true or false is a category, not a number
    (["time"], "bar"),
    (["time", "number"], "line"),
    (["number", "time"], "line"),  # whichever order: the time goes along the bottom
    (["time", "number", "whole"], "line"),
    (["number", "whole"], "scatter"),
    (["category", "number"], None),
    (["category", "time"], None),
    (["time", "time"], None),
    (["flag", "number"], None),
    (["number", "whole", "number"], None),  # named twice: refused below, not suggested
])
def test_the_suggestion_for_each_pair_of_column_types(columns: list[str], kind: str | None) -> None:
    table = _table()
    if len(set(columns)) != len(columns):
        with pytest.raises(ValueError, match="named twice"):
            charts.suggest(table, columns)
        return
    assert charts.suggest(table, columns) == kind


def test_columns_no_kind_is_suggested_for_are_refused_in_words() -> None:
    with pytest.raises(ValueError, match="no chart is suggested.*'category' \\(a category\\), 'number' \\(a number\\)"):
        charts.chart_table(_table(), ["category", "number"])


def test_a_line_puts_the_time_along_the_bottom_whatever_the_order() -> None:
    chart, suggested = charts.chart_table(_table(), ["number", "time"])
    assert suggested == "line" and chart.columns == ["time", "number"]


@pytest.mark.parametrize(("kind", "columns", "words"), [
    ("histogram", ["category"], "a histogram needs a number"),
    ("histogram", ["number", "whole"], "a histogram is of one column"),
    ("scatter", ["number"], "a scatter is of two columns"),
    ("scatter", ["number", "category"], "a scatter needs two numbers"),
    ("line", ["time", "category"], "a line draws numbers"),
    ("line", ["number"], "a line needs a time or ordered column"),
])
def test_a_kind_that_does_not_fit_is_refused(kind: str, columns: list[str], words: str) -> None:
    with pytest.raises(ValueError, match=words):
        charts.chart_table(_table(), columns, kind=kind)  # type: ignore[arg-type]


def test_another_kind_where_it_fits() -> None:
    # A bar of a number's values, and a line against a number rather than a time.
    bar, suggested = charts.chart_table(_table(), ["whole"], kind="bar")
    assert suggested == "histogram" and bar.kind == "bar" and bar.categories == ["1", "2", "3", "4"]
    line, _ = charts.chart_table(_table(), ["whole", "number"], kind="line")
    assert line.columns == ["whole", "number"]


# ── Histogram ────────────────────────────────────────────────────────────────────────────────────────────


def test_a_histograms_counts_sum_to_the_rows_that_are_not_missing() -> None:
    rng = np.random.default_rng(400)
    values = rng.gamma(2.0, size=10_000)
    values[rng.choice(values.size, 37, replace=False)] = np.nan
    chart = charts.histogram(pd.DataFrame({"x": values}), "x")
    [series] = chart.series
    assert sum(series.counts or []) == 10_000 - 37
    assert series.missing == 37 and series.left_out == 37 and chart.how == "exact"
    assert 1 <= len(chart.edges or []) - 1 <= charts.MAX_BINS
    # The counts are numpy's, over every row, on the edges the chart gives.
    expected = np.histogram(values[~np.isnan(values)], np.array(chart.edges))[0]
    assert series.counts == expected.tolist()
    _figure_reads_back(chart)


def test_at_most_fifty_bins() -> None:
    # Freedman–Diaconis would give thousands of bins to a narrow middle with far tails.
    values = np.concatenate([np.zeros(100_000), np.linspace(-1e6, 1e6, 50)])
    chart = charts.histogram(pd.DataFrame({"x": values}), "x")
    assert len(chart.edges or []) - 1 == charts.MAX_BINS
    assert sum(chart.series[0].counts or []) == values.size


def test_input_and_output_histograms_share_their_edges() -> None:
    rng = np.random.default_rng(1)
    before = pd.DataFrame({"x": rng.normal(0, 1, 5000)})
    after = pd.DataFrame({"x": rng.normal(3, 2, 4000)})
    chart = charts.histogram(after, "x", input=before)
    inp, out = chart.series
    assert (inp.table, out.table) == ("input", "output")
    edges = np.array(chart.edges)
    # One set of edges, covering both tables, and each counted on it over every row.
    assert edges[0] <= min(before.x.min(), after.x.min()) and edges[-1] >= max(before.x.max(), after.x.max())
    assert inp.counts == np.histogram(before.x, edges)[0].tolist()
    assert out.counts == np.histogram(after.x, edges)[0].tolist()
    # Drawn in one figure, on the same bars, the input in grey.
    first, second = _figure(chart)["data"]
    assert first["x"] == second["x"]
    assert first["marker"]["color"] == charts.INPUT_COLOUR and "color" not in second.get("marker", {})
    _figure_reads_back(chart)


def test_infinite_numbers_are_left_out_of_a_histogram_and_said() -> None:
    chart = charts.histogram(pd.DataFrame({"x": [1.0, 2.0, np.inf, None]}), "x")
    [series] = chart.series
    assert sum(series.counts or []) == 2 and series.missing == 1 and series.left_out == 2
    assert "left out" in chart.note


def test_an_empty_column_gives_an_empty_histogram() -> None:
    chart = charts.histogram(pd.DataFrame({"x": pd.Series([None, None], dtype="float64")}), "x")
    assert chart.edges == [] and chart.series[0].counts == [] and chart.series[0].missing == 2
    _figure_reads_back(chart)


# ── Bar ─────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_category_beyond_the_thirty_largest_lands_in_other() -> None:
    # Category i has 100 - i rows: c00 the most, c39 the fewest.
    values = [f"c{i:02d}" for i in range(40) for _ in range(100 - i)] + [None] * 3
    chart = charts.bar(pd.DataFrame({"kind": values}), "kind")
    [series] = chart.series
    assert chart.categories == [f"c{i:02d}" for i in range(30)]
    assert chart.folded == 10
    assert series.other == sum(100 - i for i in range(30, 40))
    assert series.counts == [100 - i for i in range(30)]
    assert sum(series.counts or []) + (series.other or 0) + series.missing == len(values)
    assert _figure(chart)["data"][0]["x"][-1] == "other (10 categories)"
    _figure_reads_back(chart)


def test_values_with_the_same_text_are_counted_apart_and_named_with_their_kind() -> None:
    column = pd.Series([1, "1", "1", True, "True", pd.Timestamp("2024-01-01"), "2024-01-01T00:00:00", "x"],
                       dtype=object)
    chart = charts.bar(pd.DataFrame({"v": column}), "v")
    counts = dict(zip(chart.categories or [], chart.series[0].counts or [], strict=True))
    assert counts == {"1 (text)": 2, "1 (number)": 1, "True (text)": 1, "True (true or false)": 1,
                      "2024-01-01T00:00:00 (text)": 1, "2024-01-01T00:00:00 (time)": 1, "x": 1}
    assert sum(counts.values()) == len(column)


def test_every_bar_has_its_own_name_even_when_a_text_reads_like_another_name() -> None:
    # The number 1, the text "1" and the text "1 (number)", which reads like the number's name with its kind.
    column = pd.Series([1, "1", "1 (number)", "1 (number)"], dtype=object)
    chart = charts.bar(pd.DataFrame({"v": column}), "v")
    names = chart.categories or []
    assert len(set(names)) == len(names) == 3
    counts = dict(zip(names, chart.series[0].counts or [], strict=True))
    assert counts["1 (number)"] == 1 and counts["1 (text)"] == 1 and counts["1 (number) (text)"] == 2
    bars = _figure(chart)["data"][0]
    assert bars["x"] == names and bars["y"] == chart.series[0].counts


def test_a_category_named_like_other_doesnt_share_its_bar() -> None:
    values = ["other (2 categories)"] * 5 + [f"c{i:02d}" for i in range(charts.MAX_BARS - 1) for _ in range(3)]
    values += ["z1", "z2"]  # the two smallest: folded into "other"
    chart = charts.bar(pd.DataFrame({"v": values}), "v")
    assert chart.folded == 2 and chart.series[0].other == 2
    names = chart.categories or []
    assert "other (2 categories)" not in names and "other (2 categories) (text)" in names
    bars = _figure(chart)["data"][0]
    assert len(set(bars["x"])) == len(bars["x"]) == charts.MAX_BARS + 1
    assert dict(zip(bars["x"], bars["y"], strict=True))["other (2 categories)"] == 2
    assert dict(zip(bars["x"], bars["y"], strict=True))["other (2 categories) (text)"] == 5


def test_input_and_output_bars_share_their_categories() -> None:
    before = pd.DataFrame({"kind": ["a"] * 5 + ["b"] * 3 + ["gone"] * 2})
    after = pd.DataFrame({"kind": ["a"] * 4 + ["b"] * 6 + ["new"]})
    chart = charts.bar(after, "kind", input=before)
    # Ranked by the output's count, then the input's: a category only one table has still has its bar.
    assert chart.categories == ["b", "a", "new", "gone"]
    inp, out = chart.series
    assert inp.counts == [3, 5, 0, 2] and out.counts == [6, 4, 1, 0]
    _figure_reads_back(chart)


# ── Line ────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_line_of_a_million_points_thinned_under_the_cap_keeps_its_highest_spike() -> None:
    rng = np.random.default_rng(7)
    n = 1_000_000
    level = rng.normal(size=n)
    spike = 612_345
    level[spike] = 50.0  # one point, far above every other
    level[10] = -40.0  # and one dip
    table = pd.DataFrame({"when": pd.date_range("2000-01-01", periods=n, freq="min"), "level": level})
    chart = charts.line(table.sample(frac=1, random_state=1), "when", ["level"])  # out of order: sorted by time
    [series] = chart.series
    assert chart.how == "thinned" and "Thinned" in chart.note
    assert (series.shown or 0) <= charts.LINE_POINTS and series.of == n
    assert max(series.y or []) == 50.0 and min(series.y or []) == -40.0
    assert series.x[(series.y or []).index(50.0)] == table["when"][spike].isoformat()  # type: ignore[index]
    assert series.x == sorted(series.x)  # type: ignore[type-var]
    _figure_reads_back(chart)


def test_a_short_line_is_every_point_in_order() -> None:
    table = pd.DataFrame({"t": [3, 1, 2], "a": [30.0, 10.0, None], "b": [3.0, 1.0, 2.0]})
    chart = charts.line(table, "t", ["a", "b"])
    a, b = chart.series
    assert chart.how == "exact"
    assert (a.x, a.y, a.left_out) == ([1, 3], [10.0, 30.0], 1)
    assert (b.x, b.y) == ([1, 2, 3], [1.0, 2.0, 3.0])
    assert [t["name"] for t in _figure(chart)["data"]] == ["a", "b"]
    _figure_reads_back(chart)


# ── Scatter ─────────────────────────────────────────────────────────────────────────────────────────────


def test_a_scatter_sample_is_the_same_on_a_second_run() -> None:
    rng = np.random.default_rng(3)
    table = pd.DataFrame({"x": rng.normal(size=20_000), "y": rng.normal(size=20_000)})
    first, second = charts.scatter(table, "x", "y"), charts.scatter(table, "x", "y")
    assert first.how == "sampled" and first.note.startswith("Sample of 5,000 of 20,000 rows")
    assert first.series[0].x == second.series[0].x and first.series[0].y == second.series[0].y
    assert first.series[0].shown == charts.SCATTER_POINTS
    # The sample is of real rows, in the table's order.
    rows = set(zip(table.x, table.y, strict=True))
    assert all(p in rows for p in zip(first.series[0].x or [], first.series[0].y or [], strict=True))
    _figure_reads_back(first)


def test_an_exact_side_beside_a_sampled_one_is_labelled_exact() -> None:
    rng = np.random.default_rng(5)
    before = pd.DataFrame({"x": rng.normal(size=10_000), "y": rng.normal(size=10_000)})
    after = before.head(10)
    chart = charts.scatter(after, "x", "y", input=before)
    inp, out = chart.series
    assert (inp.shown, inp.of, out.shown, out.of) == (5000, 10_000, 10, 10)
    assert chart.how == "sampled"
    assert chart.note == "Sample of 5,000 of 10,000 rows (input); Every row, 10 (output)"


def test_a_line_says_which_series_were_thinned() -> None:
    long = pd.DataFrame({"t": np.arange(5000), "a": np.sin(np.arange(5000.0))})
    chart = charts.line(long.head(100), "t", ["a"], input=long)
    assert chart.how == "thinned"
    assert chart.note.endswith("a (input) 2,000 of 5,000 points; a (output) every point")


def test_a_small_scatter_is_every_row() -> None:
    table = pd.DataFrame({"x": [1.0, 2.0, None], "y": [4.0, 5.0, 6.0]})
    chart = charts.scatter(table, "x", "y")
    assert chart.how == "exact" and chart.series[0].x == [1.0, 2.0] and chart.series[0].left_out == 1


# ── The figure ──────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("columns", [["number"], ["category"], ["time", "number"], ["number", "whole"]])
def test_each_figure_is_plain_plotly_json_with_its_note(columns: list[str]) -> None:
    chart, _ = charts.chart_table(_table(), columns)
    _figure_reads_back(chart)
    layout = _figure(chart)["layout"]
    assert layout["annotations"][0]["text"] == chart.note
    assert layout["xaxis"]["title"]["text"] == chart.columns[0]
    # No look of its own: an empty template, and no colour on an output.
    assert layout["template"] == {"data": {"scatter": [{"type": "scatter"}]}} or not layout["template"].get("layout")
    assert all("color" not in (t.get("marker") or {}) and "color" not in (t.get("line") or {})
               for t in _figure(chart)["data"])
    # Plain numbers and text, not encoded arrays an app would have to decode.
    assert "bdata" not in chart.figure


# ── A step's chart ──────────────────────────────────────────────────────────────────────────────────────


STEPS = '''
def doubled(table):
    table["level"] = table["level"] * 2
    return table


def joined(table, other):
    return table
'''


def _base(base: Path) -> Path:
    from latris.operations import datasets, recipes
    from latris.operations.init import init_project
    from latris.repo.layout import ProjectPaths

    root = base / "proj"
    init_project(root, statement="How high does the river get?")
    csv = base / "levels.csv"
    pd.DataFrame({"day": pd.date_range("2024-01-01", periods=50).strftime("%Y-%m-%d"),
                  "site": ["a", "b"] * 25, "level": np.arange(50, dtype="float64")}).to_csv(csv, index=False)
    datasets.upload_dataset(csv, name="levels", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "river.py").write_text(STEPS, encoding="utf-8")
    recipes.create_recipe("river", datasets={"levels": "levels"}, outputs=["doubled", "joined"], root=root, steps=[
        {"name": "doubled", "run": "steps/river.py:doubled", "inputs": {"table": "levels"}},
        {"name": "joined", "run": "steps/river.py:joined", "inputs": {"table": "levels", "other": "doubled"}},
    ])
    assert recipes.run("river", root=root)[0].succeeded
    return root


@pytest.fixture
def root(built_once) -> Path:
    return built_once(_base)


def test_a_steps_output_beside_its_input(root: Path) -> None:
    shown = charts.chart_step("river", "doubled", ["level"], with_input=True, root=root)
    assert shown.input == "table" and shown.suggested == "histogram" and shown.chart.kind == "histogram"
    inp, out = shown.chart.series
    assert inp.rows == out.rows == 50
    edges = np.array(shown.chart.edges)
    assert edges[0] == 0.0 and edges[-1] == 98.0  # over both: the input's 0..49 and the output's 0..98
    assert inp.counts == np.histogram(np.arange(50.0), edges)[0].tolist()
    assert out.counts == np.histogram(np.arange(50.0) * 2, edges)[0].tolist()


def test_a_steps_output_alone_of_another_kind(root: Path) -> None:
    shown = charts.chart_step("river", "doubled", ["site"], root=root)
    assert shown.input is None and shown.chart.kind == "bar" and shown.chart.series[0].counts == [25, 25]


def test_an_input_beside_a_step_that_reads_two_tables_is_refused(root: Path) -> None:
    with pytest.raises(ValueError, match="reads 2 tables"):
        charts.chart_step("river", "joined", ["level"], with_input=True, root=root)


def test_a_column_the_output_lacks_is_refused_naming_its_columns(root: Path) -> None:
    with pytest.raises(ValueError, match="the output has no column 'depth' \\(its columns: day, site, level\\)"):
        charts.chart_step("river", "doubled", ["depth"], root=root)


def test_the_command_prints_the_numbers(root: Path, monkeypatch) -> None:
    from typer.testing import CliRunner

    from latris.cli.app import app

    monkeypatch.chdir(root)
    result = CliRunner().invoke(app, ["data", "chart", "river", "doubled", "site", "--input"])
    assert result.exit_code == 0, result.output
    assert "bar of site" in result.output and "Rows (input)" in result.output and "Exact" in result.output
    as_json = CliRunner().invoke(app, ["--json", "data", "chart", "river", "doubled", "level"])
    assert as_json.exit_code == 0, as_json.output
    _figure_reads_back(charts.Chart.model_validate(json.loads(as_json.output)["result"]["chart"]))


def test_a_figure_plotly_cant_build_is_refused_saying_why(root: Path, monkeypatch) -> None:
    # The nightly batch of 2026-12-20 saw `latris data chart` exit 1 and print nothing when plotly failed (a
    # warning made an error): a chart that fails says so, with plotly's own reason.
    import plotly.graph_objects as go
    from typer.testing import CliRunner

    from latris.cli.app import app

    def broken(*args, **kwargs):
        raise EncodingWarning("'encoding' argument not specified")

    monkeypatch.setattr(go, "Figure", broken)
    with pytest.raises(ValueError, match=r"the histogram of number was worked out, but plotly \S+ couldn't build "
                                         r"its figure: EncodingWarning: 'encoding' argument not specified"):
        charts.chart_table(_table(), ["number"])
    monkeypatch.chdir(root)
    result = CliRunner().invoke(app, ["data", "chart", "river", "doubled", "level"])
    assert result.exit_code == 2
    assert "couldn't build its figure: EncodingWarning" in " ".join(result.output.split())


# ── Since the second review of 2026-12-21 ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("kind", "columns"), [("histogram", ["z"]), ("line", ["time", "z"]), ("scatter", ["z", "number"])])
def test_complex_numbers_are_refused_not_charted_by_their_real_part(kind: str, columns: list[str]) -> None:
    table = _table().assign(z=[complex(i, 1) for i in range(len(_table()))])
    with pytest.raises(ValueError, match="'z' of the output is complex numbers"):
        charts.chart_table(table, columns, kind=kind)


def test_a_line_against_an_ordered_category_keeps_its_order_and_every_category() -> None:
    order = ["low", "medium", "high", "extreme"]
    band = pd.Categorical(["high", "low", "medium", "high"], categories=order, ordered=True)
    output = pd.DataFrame({"band": band, "level": [3.0, 1.0, 2.0, 4.0]})
    before = pd.DataFrame({"band": pd.Categorical(["extreme", "low"], categories=order, ordered=True),
                           "level": [9.0, 0.5]})
    chart, suggested = charts.chart_table(output, ["band", "level"], kind="line", input=before)
    assert suggested is None and chart.kind == "line" and chart.columns == ["band", "level"]
    inp, out = chart.series
    assert out.x == ["low", "medium", "high", "high"] and out.y == [1.0, 2.0, 3.0, 4.0]
    assert inp.x == ["low", "extreme"] and inp.y == [0.5, 9.0]
    xaxis = _figure(chart)["layout"]["xaxis"]
    assert xaxis["categoryorder"] == "array" and xaxis["categoryarray"] == order
    _figure_reads_back(chart)


@pytest.mark.parametrize("input_first", [True, False])
def test_a_line_merges_two_ordered_categories_that_agree(input_first: bool) -> None:
    short = pd.Categorical(["low", "high"], categories=["low", "high"], ordered=True)
    full = pd.Categorical(["low", "medium", "high"], categories=["low", "medium", "high"], ordered=True)
    small, large = pd.DataFrame({"band": short, "level": [1.0, 3.0]}), pd.DataFrame({"band": full,
                                                                                     "level": [1.0, 2.0, 3.0]})
    output, before = (large, small) if input_first else (small, large)
    chart, _ = charts.chart_table(output, ["band", "level"], kind="line", input=before)
    assert _figure(chart)["layout"]["xaxis"]["categoryarray"] == ["low", "medium", "high"]


def test_a_line_against_ordered_numbers_draws_them_as_categories_in_their_order_with_every_one() -> None:
    # Whole numbers as an ordered category, in an order that isn't theirs, and one (4) no row has.
    band = pd.Categorical([3, 1, 2], categories=[3, 1, 2, 4], ordered=True)
    chart, _ = charts.chart_table(pd.DataFrame({"band": band, "level": [1.0, 2.0, 3.0]}), ["band", "level"],
                                  kind="line")
    figure = _figure(chart)
    axis = figure["layout"]["xaxis"]
    assert axis["type"] == "category" and axis["categoryarray"] == ["3", "1", "2", "4"]
    line, every = figure["data"]
    assert line["x"] == ["3", "1", "2"] and line["y"] == [1.0, 2.0, 3.0]  # in the category's order
    assert every["x"] == ["3", "1", "2", "4"] and every["showlegend"] is False  # every category on the axis
    assert chart.series[0].x == [3, 1, 2]  # the numbers beside the figure keep their values
    _figure_reads_back(chart)


def test_a_line_against_an_ordered_category_with_no_numbers_still_lists_every_category() -> None:
    band = pd.Categorical(["low", "high"], categories=["low", "medium", "high"], ordered=True)
    chart, _ = charts.chart_table(pd.DataFrame({"band": band, "level": [np.nan, np.nan]}), ["band", "level"],
                                  kind="line")
    figure = _figure(chart)
    assert chart.series[0].shown == 0 and figure["data"][0]["x"] == []
    assert figure["data"][1]["x"] == ["low", "medium", "high"]
    assert figure["layout"]["xaxis"]["categoryarray"] == ["low", "medium", "high"]


def test_a_line_refuses_two_ordered_categories_that_disagree() -> None:
    up = pd.Categorical(["low", "high"], categories=["low", "high"], ordered=True)
    down = pd.Categorical(["low", "high"], categories=["high", "low"], ordered=True)
    with pytest.raises(ValueError, match="orders its categories differently in the input .'high' before 'low'. "
                                         "and the output .'low' before 'high'."):
        charts.chart_table(pd.DataFrame({"band": up, "level": [1.0, 2.0]}), ["band", "level"], kind="line",
                           input=pd.DataFrame({"band": down, "level": [1.0, 2.0]}))


def test_a_line_refuses_an_input_whose_axis_is_another_kind_of_column() -> None:
    numbers = pd.DataFrame({"x": [1, 2], "level": [1.0, 2.0]})
    times = pd.DataFrame({"x": pd.to_datetime(["2024-01-01", "2024-01-02"]), "level": [1.0, 2.0]})
    with pytest.raises(ValueError, match="column 'x' is a time in the input and a number in the output"):
        charts.chart_table(numbers, ["x", "level"], kind="line", input=times)
    with pytest.raises(ValueError, match="column 'x' is a number in the input and a time in the output"):
        charts.chart_table(times, ["x", "level"], kind="line", input=numbers)


def test_a_chart_without_plotly_says_how_to_install_it(root: Path, monkeypatch) -> None:
    import importlib.util

    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    from latris.cli.app import app as cli
    from latris.server.app import create_app

    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: None if name == "plotly" else real(name, *a))
    with pytest.raises(ValueError, match=r"a chart needs plotly, which isn't installed here: pip install"):
        charts.chart_table(_table(), ["number"])
    monkeypatch.chdir(root)
    printed = CliRunner().invoke(cli, ["data", "chart", "river", "doubled", "level"])
    flat = " ".join(printed.output.split())
    assert printed.exit_code == 2 and "error: a chart needs plotly, which isn't installed here: pip install 'latris[data]'" in flat
    assert "Traceback" not in flat
    r = TestClient(create_app(project_root=root)).get("/api/data/recipes/river/steps/doubled/chart",
                                                      params={"columns": ["level"]})
    assert r.status_code == 422 and "pip install 'latris[data]'" in r.json()["detail"]


def test_a_line_against_an_unordered_category_is_refused() -> None:
    with pytest.raises(ValueError, match="a line needs a time, a number or an ordered category to draw against; "
                                         "column 'category' of the output is a category"):
        charts.chart_table(_table(), ["category", "number"], kind="line")


def test_the_route_answers_a_figure_plotly_cant_build_with_its_reason(root: Path, monkeypatch) -> None:
    import plotly.graph_objects as go
    from fastapi.testclient import TestClient

    from latris.server.app import create_app

    def broken(*args, **kwargs):
        raise EncodingWarning("'encoding' argument not specified")

    monkeypatch.setattr(go, "Figure", broken)
    r = TestClient(create_app(project_root=root)).get("/api/data/recipes/river/steps/doubled/chart",
                                                      params={"columns": ["level"]})
    assert r.status_code == 422, r.text
    assert "couldn't build its figure: EncodingWarning: 'encoding' argument not specified" in r.json()["detail"]
    assert "plotly " in r.json()["detail"]
