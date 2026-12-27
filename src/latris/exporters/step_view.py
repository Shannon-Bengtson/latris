"""A step's view as one self-contained HTML page (docs/engineering/DATA.md → "Seeing each step").

``to_html`` draws exactly what ``operations/step_view.py::view_step`` computed: it works nothing out, so
the page, the command's summary and the JSON say the same. The page needs nothing else to open: its style
is inside it, it has no script, and it fetches nothing. Every value from the project is escaped.
"""

from __future__ import annotations

from html import escape
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from latris.operations.step_view import CellChange, StepTable, StepView, TableChange
    from latris.schema.recipes import ColumnSummary

WHOLE = "every row"
SAMPLE = "a sample"

_STYLE = """
body{font:15px/1.45 system-ui,sans-serif;color:#1c1c1c;background:#fff;margin:2rem auto;max-width:72rem;padding:0 1rem}
h1{font-size:1.5rem;margin:0 0 .25rem}h2{font-size:1.15rem;margin:2rem 0 .25rem;border-bottom:1px solid #ccc}
h3{font-size:1rem;margin:1.25rem 0 .25rem}p{margin:.4rem 0}
.facts,.note{color:#555}.reason{background:#f4f4f4;border-left:4px solid #888;padding:.5rem .75rem}
.warn{background:#fff4e5;border-left:4px solid #b26a00;padding:.5rem .75rem}
.tag{font-size:.8rem;font-weight:600;border-radius:3px;padding:.05rem .4rem;margin-left:.5rem;white-space:nowrap}
.whole{background:#e3f1e5;color:#1d5a27}.sample{background:#fdeccf;color:#7a4a00}
.scroll{overflow-x:auto}table{border-collapse:collapse;margin:.4rem 0}
th,td{border:1px solid #ccc;padding:.2rem .5rem;text-align:left;vertical-align:top}
th{background:#f4f4f4}td.n{text-align:right;font-variant-numeric:tabular-nums}.none{color:#999}
.sides{display:flex;flex-wrap:wrap;gap:1.5rem}.sides>div{flex:1 1 28rem;min-width:0}
code{font-family:ui-monospace,monospace;font-size:.9em}
"""


def number(value: Any) -> str:
    """A value as the page and the command's summary write it: a missing one as a dash, a number plainly."""
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:.6g}"
    return str(value)


def _td(value: Any) -> str:
    if value is None:
        return '<td class="none">—</td>'
    numeric = isinstance(value, int | float) and not isinstance(value, bool)
    css = ' class="n"' if numeric else ""
    return f"<td{css}>{escape(number(value))}</td>"


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(_td(v) for v in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _tag(sampled: bool) -> str:
    return f'<span class="tag {"sample" if sampled else "whole"}">{SAMPLE if sampled else WHOLE}</span>'


_STATS = ["Column", "Type", "Missing", "Distinct", "Smallest", "Largest", "Mean", "Spread"]


def _stats_row(c: ColumnSummary) -> list[Any]:
    return [c.name, c.type, c.missing, c.distinct, c.minimum, c.maximum, c.mean, c.std]


def _table_section(title: str, table: StepTable) -> str:
    names = [c.name for c in table.columns]
    sample = table.sample
    return (
        f"<h3>{escape(title)}: {table.rows} rows, {len(names)} columns{_tag(False)}</h3>"
        f'<p class="facts"><code>{escape(table.fingerprint)}</code></p>'
        + _table(_STATS, [_stats_row(c) for c in table.columns])
        + f"<h3>Rows{_tag(not sample.complete)}</h3><p class=\"note\">{escape(sample.how.capitalize())}."
        + ("" if sample.complete else " No count or statistic on this page is worked out from these rows.")
        + "</p>"
        + (_table(names, [[row.get(n) for n in names] for row in sample.rows]) if sample.rows else "")
    )


def _cells(title: str, cells: list[CellChange], key: list[str], note: str) -> str:
    if not cells:
        return ""
    rows = [[*(c.key.get(k) for k in key), c.column, c.before, c.after, c.difference] for c in cells]
    return (f"<h3>{escape(title)}{_tag(False)}</h3><p class=\"note\">{escape(note)}</p>"
            + _table([*key, "Column", "Before", "After", "Difference"], rows))


def _change_section(change: TableChange) -> str:
    key = change.key
    order = " The rows in both are in a different order." if change.row_order_changed else ""
    out = [
        f"<h2>What changed{_tag(False)}</h2>",
        f"<p>{change.rows_before} rows before, {change.rows_after} after: <b>{change.rows_added} added</b>, "
        f"<b>{change.rows_removed} removed</b>, {change.rows_matched} in both. <b>{change.cells_changed} of "
        f"{change.cells_compared} cells changed</b> in the rows in both.{order}</p>",
        _cells("Largest changes", change.largest, key,
               f"Changes between two numbers, the largest first: the first {len(change.largest)}, found among "
               "every changed cell of the whole table."),
        _cells("Other changes", change.other_changes, key,
               f"The first {len(change.other_changes)} changes with no size (to or from a missing value, "
               "text, dates), in the output's row order."),
        f"<h3>Columns{_tag(False)}</h3>",
    ]
    rows: list[list[Any]] = []
    for c in change.columns:
        what = {"added": "added", "removed": "removed"}.get(c.status, "key" if c.is_key else "")
        kind = c.type_after if c.type_before in (None, c.type_after) else f"{c.type_before} → {c.type_after or '—'}"
        b, a = c.before, c.after
        rows.append([c.name, what, kind or c.type_before, c.cells_changed,
                     *(v for pair in ((getattr(b, f, None), getattr(a, f, None))
                                      for f in ("missing", "distinct", "minimum", "maximum", "mean", "std"))
                       for v in pair)])
    headers = ["Column", "", "Type", "Cells changed"]
    for label in ("Missing", "Distinct", "Smallest", "Largest", "Mean", "Spread"):
        headers += [f"{label} before", f"{label} after"]
    out.append(_table(headers, rows))
    for title, keys, count in (("Rows added", change.added_keys, change.rows_added),
                               ("Rows removed", change.removed_keys, change.rows_removed)):
        if keys:
            out.append(f"<h3>{title}: {count}{_tag(False)}</h3><p class=\"note\">The first {len(keys)}, by key.</p>"
                       + _table(key, [[k.get(n) for n in key] for k in keys]))
    return "".join(out)


def to_html(view: StepView) -> str:
    """The view as one HTML page."""
    title = f"{view.step} — {view.recipe}"
    parts = [
        f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>{escape(title)}</title>"
        f"<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><style>{_STYLE}</style></head><body>",
        f"<h1>Step {escape(view.step)}</h1>",
        f'<p class="facts">Recipe {escape(view.recipe)} · run <code>{escape(view.run_id)}</code> · '
        f"{escape(view.ran_at.isoformat())}"
        + (f" · key: {escape(', '.join(view.key))}" if view.key else " · no key") + "</p>",
        f'<p class="reason">{escape(view.explanation)}</p>',
    ]
    if view.failed_since:
        parts.append('<p class="warn">A newer run of this step failed, so this is the run before it. The error: '
                     f"{escape(view.failed_since)}</p>")
    if view.checks:
        parts.append("<h2>Checks on this run's output</h2><ul>" + "".join(
            f"<li><code>{escape(c.check)}</code>"
            + (f" ({escape(', '.join(f'{k}={v}' for k, v in c.params.items()))})" if c.params else "")
            + (": passed" if c.passed else f": failed. {escape('; '.join(c.problems))}") + "</li>"
            for c in view.checks) + "</ul>")
    parts.append(f'<p class="note">{_tag(False)} is worked out from every row of the table. {_tag(True)} is some '
                 "rows to look at, and nothing is worked out from them.</p>")
    if view.change is not None:
        parts.append(_change_section(view.change))
    parts.append("<h2>" + ("Input and output, side by side" if view.comparison == "side_by_side"
                           else "Before and after" if view.change is not None else "The output") + "</h2>")
    sides = [f"<div>{_table_section(f'Input {i.argument} (from {i.kind} {i.source})', i.table)}</div>"
             if i.table is not None else
             f"<div><h3>Input {escape(i.argument)}</h3><p class=\"warn\">{escape(i.unavailable or '')}</p></div>"
             for i in view.inputs]
    sides.append(f"<div>{_table_section('Output', view.output)}</div>")
    parts.append(f'<div class="sides">{"".join(sides)}</div></body></html>\n')
    return "".join(parts)
