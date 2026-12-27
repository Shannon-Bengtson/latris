"""A step's view as one self-contained page (#364): it shows what the view holds, labels exact and sampled,
and escapes everything that comes from the project."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from html.parser import HTMLParser

import numpy as np
import pandas as pd

from latris.exporters.step_view import number, to_html
from latris.operations import step_view
from latris.operations._table_identity import table_fingerprint
from latris.schema import new_id


def _view(before: pd.DataFrame, after: pd.DataFrame, key: list[str], *, sample: int = 2) -> step_view.StepView:
    """A view built from two tables as ``view_step`` builds one, without a project."""
    change = step_view._change("table", before, after, key, 10) if key else None
    return step_view.StepView(
        recipe="r<&>", step="s<script>alert(1)</script>", step_id=new_id("step"), run_id=new_id("data-run"),
        ran_at=datetime(2026, 1, 2, tzinfo=UTC), recipe_commit="", key=key,
        comparison="change" if key else "side_by_side", explanation="Because <b>reasons</b> & more.",
        output=step_view._table_view(after, table_fingerprint(after), sample),
        inputs=[step_view.InputView(argument="table", source="data", kind="dataset",
                                    fingerprint=table_fingerprint(before),
                                    table=step_view._table_view(before, table_fingerprint(before), sample))],
        change=change, whole_table=["output.rows"], sampled=["output.sample"],
    )


BEFORE = pd.DataFrame({"id": [1, 2, 3, 4], "value": [1.0, 2.0, 3.0, 4.0], "note": ["a", "<i>b</i>", "c", "d"]})
AFTER = pd.DataFrame({"id": [1, 2, 4, 5], "value": [1.0, 20.0, np.nan, 5.0], "note": ["a", "<i>b</i>", "d", "e&f"]})


class _Tags(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: set[str] = set()
        self.open: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.add(tag)
        if tag not in ("meta",):
            self.open.append(tag)

    def handle_endtag(self, tag: str) -> None:
        assert self.open.pop() == tag


def test_the_page_shows_the_change_and_closes_every_tag() -> None:
    html = to_html(_view(BEFORE, AFTER, ["id"]))
    parser = _Tags()
    parser.feed(html)
    assert parser.open == []
    assert parser.tags <= {"html", "head", "meta", "title", "style", "body", "h1", "h2", "h3", "p", "div", "table",
                           "thead", "tbody", "tr", "th", "td", "span", "code", "b"}
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    assert "4 rows before, 4 after: 1 added , 1 removed , 3 in both" in text
    assert "2 of 6 cells changed" in text
    assert "Largest changes" in text and "Other changes" in text and "Rows added: 1" in text and "Rows removed: 1" in text
    assert "Before and after" in text


def test_everything_from_the_project_is_escaped() -> None:
    html = to_html(_view(BEFORE, AFTER, ["id"]))
    assert "<script" not in html and "<i>" not in html and "<b>reasons" not in html
    assert "s&lt;script&gt;alert(1)&lt;/script&gt;" in html and "&lt;i&gt;b&lt;/i&gt;" in html
    assert "Because &lt;b&gt;reasons&lt;/b&gt; &amp; more." in html and "r&lt;&amp;&gt;" in html


def test_exact_and_sampled_are_labelled_apart() -> None:
    html = to_html(_view(BEFORE, AFTER, [], sample=2))
    assert "Input and output, side by side" in html and "What changed" not in html
    assert html.count('<span class="tag sample">a sample</span>') == 3  # the legend, and each table's rows
    assert "The first 2 of 4 rows" in html and "No count or statistic on this page is worked out from these" in html
    whole = to_html(_view(BEFORE, AFTER, [], sample=10))
    assert whole.count('<span class="tag sample">a sample</span>') == 1  # the legend alone: every row is shown
    assert "Every row (4)." in whole


def test_an_input_that_cannot_be_shown_says_why_and_a_later_failure_is_said() -> None:
    view = _view(BEFORE, AFTER, [])
    view.inputs[0].table, view.inputs[0].unavailable = None, "dataset 'data' has changed <since>"
    view.failed_since = "KeyError: 'x'"
    html = to_html(view)
    assert "dataset &#x27;data&#x27; has changed &lt;since&gt;" in html
    assert "A newer run of this step failed" in html and "KeyError: &#x27;x&#x27;" in html


def test_a_value_as_the_page_writes_it() -> None:
    assert [number(v) for v in (None, True, 3, 0.1 + 0.2, 1234567.891, "inf", "text")] == [
        "—", "true", "3", "0.3", "1.23457e+06", "inf", "text"]


def test_the_page_lists_the_runs_check_results_escaped() -> None:
    from latris.schema.recipes import CheckResult

    plain = to_html(_view(BEFORE, AFTER, ["id"]))
    assert "Checks on this run" not in plain  # a step that lists no check has no such part
    view = _view(BEFORE, AFTER, ["id"]).model_copy(update={"checks": [
        CheckResult(check="in-range", params={"column": "value", "minimum": 0}, passed=True),
        CheckResult(check="steps/c.py:<b>few</b>", passed=False, problems=["5 rows < 6", "too & few"]),
    ]})
    html = to_html(view)
    parser = _Tags()
    parser.feed(html)
    assert parser.open == []
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    assert "Checks on this run's output" in text
    assert "in-range (column=value, minimum=0): passed" in text.replace(" (", " (").replace("  ", " ")
    assert "&lt;b&gt;few&lt;/b&gt;" in html and "5 rows &lt; 6; too &amp; few" in html
