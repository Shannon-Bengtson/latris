"""The "Results" report section — recorded simulations, uncertainty runs, loop dominance, BN queries.

Reads :func:`latris.operations.analysis_results.report_results` (the latest
run of each analysis, minus hidden ones) and writes compact Markdown tables:
what a reader needs to see the numbers behind the answer. Results computed
before a later model change are marked out of date — or, for a reader
(``current_only``), left out, with one line saying how many there were.

With ``chart_markers=True`` (the hosted report and Word export pass it) each
result is preceded by a fenced ``latris-chart`` block naming the run and the
chart to draw; the app swaps those for SVG charts. Plain ``export md`` leaves
them out, so the Markdown stays clean.
"""

from __future__ import annotations

import json
from typing import Any

from latris.exporters import md
from latris.operations.carried_results import carried_note
from latris.repo.layout import ProjectPaths

# Where a reader is told the results they aren't shown live. The hosted report swaps this sentence for
# one that points into the app, so keep it a sentence of its own.
HISTORY_NOTE = "They're kept in the project's analysis history."
_MAX_ROWS, _esc, _f, _table, _grounding = md.MAX_ROWS, md.esc, md.fmt, md.table, md.grounding


def _marker(run_id: str, chart: str, **extra: Any) -> list[str]:
    return ["```latris-chart", json.dumps({"run": run_id, "chart": chart, **extra}), "```", ""]


def _run_date(run_id: str) -> str:
    from latris.schema.ids import id_timestamp

    try:
        return id_timestamp(run_id).strftime("%Y-%m-%d %H:%M UTC")
    except (ValueError, TypeError):
        return "date unknown"


def _stale_note(stale: bool, run_id: str, show_ids: bool) -> list[str]:
    if not stale:
        return []
    how = f" Re-run it, or hide it with `latris results hide {run_id}`." if show_ids else ""
    return [f"> **Out of date** — the model changed after this was computed.{how}", ""]


# ── per kind ─────────────────────────────────────────────────────────


def _heading(kind: str, title: str, p: dict[str, Any], plugin_kind: Any) -> str:
    world = p.get("world") if isinstance(p, dict) else None
    title = f"{title} (in every run: {'; '.join(world)})" if world else title
    try:
        sub = plugin_kind.subtitle(p) if plugin_kind is not None and plugin_kind.subtitle else ""
    except (KeyError, TypeError, ValueError, IndexError):
        sub = ""
    return f"{title}: {sub}" if sub else title


def result_charts(kind: str, payload: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """The ``latris-chart`` markers for one result: its result kind's ``charts`` hook. Public: a surface
    drawing one result's charts (the app's results panel) draws the same ones the report marks."""
    from latris.operations import formalisms

    found = formalisms.result_kind(kind)
    return found[1].charts(payload) if found and found[1].charts else []


def render_results(
    paths: ProjectPaths,
    *,
    model_types: list[str] | None = None,
    chart_markers: bool = False,
    show_ids: bool = True,
    current_only: bool = False,
) -> list[str]:
    """The Results section's lines, or ``[]`` when nothing has been recorded.

    ``current_only`` (reader packs): results computed on an earlier version of the model are left out, and
    so is a repeat of a result already shown (the same question asked again); one line says how many
    earlier results there are.
    """
    return _render_results(paths, model_types=model_types, chart_markers=chart_markers, show_ids=show_ids,
                           current_only=current_only, in_words=False, reader_form=False)[0]


# The heading of the results a reader's report keeps for its appendix.
MODELLER_RESULTS = "Results for the modeller"


def render_results_for_reader(
    paths: ProjectPaths,
    *,
    model_types: list[str] | None = None,
    chart_markers: bool = False,
    show_ids: bool = True,
    reader_form: bool = False,
    technical_kept: bool = True,
) -> tuple[list[str], list[str]]:
    """The Results section for a reader outside the modelling work, and what it keeps for the appendix.

    A result only a modeller reads (its kind sets ``ResultKind.in_words``) is said in a sentence where it
    would have been, under its step's heading, and is given in full in the second list, under
    ``MODELLER_RESULTS``. With ``reader_form``, so is every result whose kind has a reader's form
    (``ResultKind.reader_summary``; docs/engineering/REPORT-SURFACE.md → "The reader's form"): its heading and
    its summary in words where it is, its tables in the second list. Every other result is where
    :func:`render_results` puts it. ``technical_kept=False``: the report keeps no technical form (it has no
    appendix for it), so the section doesn't say it does; the second list is the caller's to drop."""
    return _render_results(paths, model_types=model_types, chart_markers=chart_markers, show_ids=show_ids,
                           current_only=True, in_words=True, reader_form=reader_form,
                           technical_kept=technical_kept)


def _in_words(kind: str, p: dict[str, Any]) -> str | None:
    """A result's sentence for a reader, or ``None`` when its kind is shown to every reader as it is."""
    from latris.operations import formalisms

    found = formalisms.result_kind(kind)
    if not found or found[1].in_words is None:
        return None
    try:
        return found[1].in_words(p)
    except (KeyError, TypeError, ValueError, IndexError):
        return ""


def _reader_summary(kind: str, p: dict[str, Any]) -> str | None:
    """A result's summary in its reader's form, or ``None`` when its kind has none yet (or the payload can't
    be worded), so the result is shown in its technical form."""
    from latris.operations.result_claims import reader_for

    summary, _ = reader_for(kind, p)
    return summary or None


def _render_results(
    paths: ProjectPaths,
    *,
    model_types: list[str] | None,
    chart_markers: bool,
    show_ids: bool,
    current_only: bool,
    in_words: bool,
    reader_form: bool,
    technical_kept: bool = True,
) -> tuple[list[str], list[str]]:
    from latris.operations import reader

    with reader.using(reader.for_project(paths.root)):  # every word on the project's scale
        return _render_results_on_scale(paths, model_types=model_types, chart_markers=chart_markers,
                                        show_ids=show_ids, current_only=current_only, in_words=in_words,
                                        reader_form=reader_form, technical_kept=technical_kept)


def _thresholds_now(paths: ProjectPaths, results: list[Any]) -> tuple[list[Any], dict[str, list[str]]]:
    """Each result with its statements against decision thresholds that changed since taken out, and, by
    run, the lines saying they are out of date (``operations/threshold_results.current_payload``)."""
    from dataclasses import replace

    from latris.operations.threshold_results import current_payload

    kept, notes = [], {}
    for res in results:
        payload, stale = current_payload(res.payload, paths) if res.payload else (res.payload, [])
        kept.append(replace(res, payload=payload))
        if stale:
            notes[res.run.id] = [*(f"_{md.esc(line)}_" for line in stale), ""]
    return kept, notes


def _render_results_on_scale(
    paths: ProjectPaths,
    *,
    model_types: list[str] | None,
    chart_markers: bool,
    show_ids: bool,
    current_only: bool,
    in_words: bool,
    reader_form: bool,
    technical_kept: bool = True,
) -> tuple[list[str], list[str]]:
    from latris.operations.analysis_results import report_results

    results, outdated = _thresholds_now(paths, report_results(model_types=model_types, root=paths.root))
    if not results:
        return [], []
    earlier = 0
    if current_only:
        shown, seen = [], set()
        for res in results:  # newest first within each kind
            if res.stale:
                earlier += 1
                continue
            key = (res.run.result_kind, result_heading(res.run.result_kind, res.payload))
            if key not in seen:
                seen.add(key)
                shown.append(res)
        results = shown
    out = ["## Results", ""]
    detail: list[str] = []
    if not results:
        return out + [
            "_These results were computed on an earlier version of the model and haven't been re-run "
            f"yet. {HISTORY_NOTE}_",
            "",
        ], detail
    out += [
        ("The latest run of each analysis on this model, by the kind of analysis, each said in words"
         + ("; the figures behind it are kept for the modeller." if technical_kept else ".")) if reader_form else
        "The latest run of each analysis on this model, by the kind of analysis. Every value a run changed or "
        "sampled is listed with where it came from.",
        "",
    ]
    step, above, lead = None, 0, 0  # ``lead``: where the step's next sentence for a reader goes
    for res in results:
        this = _step_of(res.run.result_kind)
        said = _in_words(res.run.result_kind, res.payload) if in_words else None
        if said is not None:
            detail += render_result(res.run, res.payload, stale=res.stale, chart_markers=chart_markers,
                                    show_ids=show_ids, level=3) + outdated.get(res.run.id, [])
            if not said:
                continue
        worded = _reader_summary(res.run.result_kind, res.payload) if reader_form and said is None else None
        if worded is not None:
            # Its charts are drawn once, beside its reader's form.
            detail += render_result(res.run, res.payload, stale=res.stale, chart_markers=False,
                                    show_ids=show_ids, level=3) + outdated.get(res.run.id, [])
        if this != step:
            step = this
            out += [f"### {_step_name(step)}", ""]
            lead = len(out)
        above += 1
        if said:
            # Under the step's heading, ahead of its results: after one, it would read as part of it.
            out[lead:lead] = [said, ""]
            lead += 2
            continue
        if worded is not None:
            out += render_worded(res.run, res.payload, worded, chart_markers=chart_markers, level=4) + outdated.get(
                res.run.id, [])
            continue
        out += render_result(res.run, res.payload, stale=res.stale, chart_markers=chart_markers,
                             show_ids=show_ids, level=4) + outdated.get(res.run.id, [])
    if earlier:
        were = "results from earlier versions of this model aren't" if earlier != 1 else (
            "result from an earlier version of this model isn't")
        out += [f"_{earlier} {were} shown. {HISTORY_NOTE}_", ""]
    if detail:
        detail = [f"## {MODELLER_RESULTS}", "", *detail]
        if not above and not earlier:
            out = []  # every result is in the appendix, and none has a sentence for this reader
    return out, detail


def _step_of(kind: str) -> str | None:
    from latris.operations import formalisms

    found = formalisms.result_kind(kind)
    return found[1].step if found else None


def _step_name(step: str | None) -> str:
    """The heading of a group of results: the workflow step's name (``schema/workflow.py``)."""
    from latris.schema.workflow import step as workflow_step

    return workflow_step(step).name if step else "Other results"


def result_heading(kind: str, p: dict[str, Any]) -> str:
    """The heading a report gives one recorded result (its title, and what it was of): public, so a surface
    that lists results (the app's results panel) names them as the report does."""
    from latris.operations import formalisms

    found = formalisms.result_kind(kind)
    plugin_kind = found[1] if found else None
    title = kind
    if plugin_kind:
        title = plugin_kind.title_for(p) if plugin_kind.title_for else plugin_kind.title
    return _heading(kind, title, p, plugin_kind)


def render_result(run: Any, p: dict[str, Any], *, stale: bool = False, chart_markers: bool = False,
                  show_ids: bool = True, level: int = 3) -> list[str]:
    """One result's section of the report: heading (at ``level``; the report nests results under their
    workflow step, so it passes 4), date, notes, chart markers and its table."""
    kind = run.result_kind
    out = [f"{'#' * level} {result_heading(kind, p)}", "", f"_Run {_run_date(run.id)}._", ""]
    out += _stale_note(stale, run.id, show_ids)
    out += carried_note(run.hyperparameters)
    out += imported_note(run)
    if chart_markers:
        for chart, extra in result_charts(kind, p):
            out += _marker(run.id, chart, **extra)
    try:
        out += result_body(kind, p)
    except (KeyError, TypeError, ValueError, IndexError):
        out += [f"_This result couldn't be shown ({run.output_summary})._", ""]
    return out


def render_worded(run: Any, p: dict[str, Any], summary: str, *, chart_markers: bool = False,
                  level: int = 4) -> list[str]:
    """One result in its reader's form: its heading, its charts' markers and its summary in words
    (``ResultKind.reader_summary``). Its tables, its run's date and its notes are the technical form's
    (:func:`render_result`), which a report that words results for a reader keeps for its appendix. A report
    for a reader shows only current results, so there is no out-of-date note to give."""
    out = [f"{'#' * level} {result_heading(run.result_kind, p)}", ""]
    out += imported_note(run)
    if chart_markers:
        for chart, extra in result_charts(run.result_kind, p):
            out += _marker(run.id, chart, **extra)
    return out + [summary, ""]


def imported_note(run: Any) -> list[str]:
    """Whether a person has checked a result made outside Latris: its check on the ladder
    (``latris mature review``), said once here for every kind of result."""
    if run.origin != "imported":
        return []
    if run.checked is None:
        return ["_Made outside Latris; not yet checked by a person._", ""]
    return [f"_Made outside Latris; checked by {run.checked.author.name} on {run.checked.at:%Y-%m-%d}._", ""]


def result_body(kind: str, p: dict[str, Any]) -> list[str]:
    """One result's tables and notes as the report renders them (no heading, date or chart markers)."""
    from latris.operations import formalisms

    found = formalisms.result_kind(kind)
    return found[1].render(p) if found else []
