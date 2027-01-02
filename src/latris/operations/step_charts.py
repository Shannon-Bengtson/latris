"""A step's own chart (docs/engineering/DATA.md → "A step's own chart"; #401, decided in #537).

A step can name a chart function of the project (``Step.chart``, written as its ``run`` is): it takes the
step's output, and any of the step's inputs it names, and returns a Plotly figure. The runner calls it after
the step, under the step's read rule (``_observe``), and keeps the figure's JSON as an object in the data
store. Each drawing has a record of its own, a ``ChartRun`` appended to ``data/charts.jsonl``, so a step's
records mean what they always did: reusing a step still appends nothing for it.

A drawing has its own identity: the step's output and inputs, by fingerprint, and the chart function's code
(its file and every project file it imports, as a step's code is taken), with ``RULES``. Changing only the
chart draws again from the stored output, without running the step; an unchanged step and chart reuse the
stored figure, appending nothing. A chart that raises, returns something other than a figure, makes a figure
larger than ``MOST_BYTES`` or does what the read rule stops is recorded as failed, and the step's output
still stands. A failed drawing is never reused: the next run draws again, as a failed step runs again.

Only a step that made a table has a chart of its own drawn; one that made a grid or shapes has its drawing
recorded as failed, saying so. ``latris data chart <recipe> <step> --own`` gives the stored figure; nothing
there runs a function.
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from latris.operations import _observe, step_identity
from latris.repo import store
from latris.repo.layout import ProjectPaths, contained_path
from latris.repo.yaml_io import dump_jsonl_append, iter_jsonl
from latris.schema import new_id
from latris.schema._base import SchemaModel
from latris.schema.common import now_utc
from latris.schema.fingerprint import fingerprint_from_hex
from latris.schema.recipes import ChartRun, Step, StepRun, split_run

if TYPE_CHECKING:
    from latris.operations.data_kinds import Running

# The version of what a drawing's identity covers and how the runner draws: raise it when either changes,
# and every figure stored before is drawn again once.
RULES = 1

# The most bytes of Plotly JSON a figure may be. A figure is for looking at: one carrying a whole table is
# refused, saying to summarise before charting. About as much as a map preview may be (DATA.md → "Map
# previews").
MOST_BYTES = 1_000_000


@dataclass(frozen=True)
class ChartCode:
    """A step's chart function, seen as the code of a step is: the file and the function to read or load,
    under the step's name."""

    name: str
    run: str
    file: str
    function: str


def code_of(step: Step) -> ChartCode:
    """The chart *step* names (it must name one)."""
    assert step.chart is not None
    file, function = split_run(step.chart)
    return ChartCode(name=step.name, run=step.chart, file=file, function=function)


def _file(paths: ProjectPaths, step: Step) -> Path:
    code = code_of(step)
    try:
        return contained_path(paths.data_steps_dir, paths.data_dir / code.file)
    except ValueError:
        raise ValueError(f"step {step.name!r}: chart {code.file} isn't under data/steps/; move the file there and "
                         f"write chart as 'steps/<file>.py:{code.function}'") from None


# ── The recipe check ───────────────────────────────────────────────────────────────────────────────────


def _apart(step: Step, paths: ProjectPaths, file: Path) -> list[str]:
    """A chart is kept apart from the step's code: *file*, the chart's, may be none of the files the step's
    runs and its review identify it by (the step's file, its checks' files and every project file those
    import; ``step_identity.code_files``). In one of them, an edit of the chart alone would be an edit of the
    step's code: the step would run again and its review and sign-offs would be cleared, which a chart never
    does. The chart's file may import the step's, which changes nothing about the step."""
    code = code_of(step)
    step_file = paths.data_dir / step.file
    entries = [step_file, *(paths.data_dir / c.file for c in step.checks if c.file)]
    if file.resolve() not in step_identity.code_files(paths, entries):
        return []
    mine = file.resolve() == step_file.resolve()
    which = "the step's own file" if mine else "a file the step's code reads or imports"
    return [f"step {step.name!r}: its chart {code.function}() is in data/{code.file}, {which}, so changing the "
            "chart would run the step again and clear its review; move the chart to a file under data/steps/ that "
            f"the step's code doesn't import (it may import the step's) and write chart as "
            f"'steps/<file>.py:{code.function}'"]


def problems(step: Step, paths: ProjectPaths) -> list[str]:
    """Where the chart *step* names can't be called as written, read from its file's text without importing
    anything: the file, the function, and its signature. A chart function takes the step's output as its
    first parameter; each other ordinary parameter names one of the step's inputs (it is handed that input)
    or has a default; it has no keyword-only parameter without a default."""
    if step.chart is None:
        return []
    from latris.operations import pending_code

    code = code_of(step)
    try:
        file = _file(paths, step)
    except ValueError as exc:
        return [str(exc)]
    where = f"chart {code.function}() in data/{code.file}"
    if not pending_code.is_file(file):
        return [f"step {step.name!r}: there is no file data/{code.file} for its chart; write the function there, "
                "or correct chart"]
    out = _apart(step, paths, file)
    try:
        tree = ast.parse(pending_code.read_text(file), filename=str(file))
    except (SyntaxError, UnicodeDecodeError) as exc:
        return [*out, f"step {step.name!r}: data/{code.file}, its chart's file, isn't valid Python: "
                      f"{getattr(exc, 'msg', None) or exc}"]
    found = [n for n in tree.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name == code.function]
    if not found:
        return [*out, f"step {step.name!r}: data/{code.file} defines no function {code.function} for its chart"]
    node = found[-1]
    if isinstance(node, ast.AsyncFunctionDef):
        return [*out, f"step {step.name!r}: {where} is async; a chart is a plain function (def, not async def)"]
    args = node.args
    ordinary = [*args.posonlyargs, *args.args]
    if not ordinary:
        out.append(f"step {step.name!r}: {where} must take the step's output as its first parameter")
    optional_from = len(ordinary) - len(args.defaults)
    for i, a in enumerate(ordinary[1:], start=1):
        if a.arg not in step.inputs and i < optional_from:
            out.append(f"step {step.name!r}: {where} takes {a.arg!r}, which is none of the step's inputs "
                       f"({', '.join(step.inputs) or 'none'}); name an input, or give the parameter a default")
    for a, default in zip(args.kwonlyargs, args.kw_defaults, strict=True):
        if default is None:
            out.append(f"step {step.name!r}: {where} has the keyword-only parameter {a.arg!r} with no default; a "
                       "chart has no settings")
    return out


# ── Identity ───────────────────────────────────────────────────────────────────────────────────────────


def identity(paths: ProjectPaths, step: Step, record: StepRun, commit: str) -> tuple[Any, str]:
    """The code of *step*'s chart and the fingerprint of drawing it of *record*'s output: the output's and the
    inputs' fingerprints, the function as named, its code's files, and ``RULES``."""
    code = step_identity.code_identity(paths, [_file(paths, step)], commit)
    assert record.output is not None and step.chart is not None
    return code, drawing_fingerprint(step.chart, record.output, record.inputs, code.files)


def drawing_fingerprint(chart: str, output: str, inputs: Mapping[str, str], files: Mapping[str, str]) -> str:
    """The fingerprint of drawing *chart* (the function as the recipe names it) of a step's *output*, by
    fingerprint, the step having been handed *inputs*, with the chart's code *files* (each by its path from
    ``data/`` and its fingerprint), under ``RULES``."""
    whole = {"rules": RULES, "chart": chart, "output": output, "inputs": dict(inputs), "code": dict(files)}
    digest = hashlib.sha256(step_identity.canonical(whole).encode("utf-8")).hexdigest()
    return fingerprint_from_hex(digest)


def list_drawings(paths: ProjectPaths) -> list[ChartRun]:
    """Every recorded drawing, oldest first."""
    return list(iter_jsonl(ChartRun, paths.data_charts_jsonl))


def _earlier(paths: ProjectPaths) -> dict[tuple[str, str], ChartRun]:
    """Each step's newest successful drawing by its fingerprint: what a run may reuse."""
    out: dict[tuple[str, str], ChartRun] = {}
    for drawing in list_drawings(paths):
        if drawing.succeeded and drawing.figure is not None:
            out[(drawing.step_id, drawing.fingerprint)] = drawing
    return out


# ── Drawing ────────────────────────────────────────────────────────────────────────────────────────────


@dataclass
class Drawn:
    """What a run did about the steps' own charts: the drawings it recorded, and the steps whose stored
    figure it reused (appending nothing)."""

    drawings: list[ChartRun]
    reused: list[str]


class Charting:
    """The steps' own charts of one run: what may be reused, and what was drawn."""

    def __init__(self, running: Running, load: Callable[[Any], Callable[..., Any]], *, clock: Callable[[], float],
                 have: Callable[[Running, list[Any]], list[str]]) -> None:
        self.running = running
        self.load = load
        self.clock = clock  # the runner's stopwatch
        self.have = have  # the runner's way to have stored objects here, fetched from the remote first
        self.earlier = {} if running.fresh else _earlier(running.paths)
        self.done = Drawn(drawings=[], reused=[])

    def after(self, step: Step, record: StepRun, own: Callable[[], tuple[Path, ...]]) -> None:
        """Draw *step*'s own chart of *record*, the run of the step this run ran or reused, unless an
        unchanged drawing is stored. *own* gives the files the step's inputs may be read from (asked only
        when the chart is drawn: a stored object a step reused may have been removed to make room since)."""
        if step.chart is None or not record.succeeded or record.output is None:
            return
        running = self.running
        code, fingerprint = identity(running.paths, step, record, running.commit)
        earlier = self.earlier.get((step.id, fingerprint))
        if earlier is not None and earlier.figure is not None:
            from latris.operations import data_kinds

            # Fetched from the remote when it isn't here: reuse still means the figure is in the store, unchanged.
            with contextlib.suppress(OSError, ValueError, store.StoreError):
                self.have(running, [data_kinds.Stored(earlier.figure)])
                store.verify(running.paths.root, earlier.figure)
                self.done.reused.append(step.name)
                return
        drawing = self._draw(step, record, code, fingerprint, own)
        if running.record:
            dump_jsonl_append(drawing, running.paths.data_charts_jsonl)
        self.done.drawings.append(drawing)

    def _draw(self, step: Step, record: StepRun, code: Any, fingerprint: str,
              own: Callable[[], tuple[Path, ...]]) -> ChartRun:
        running = self.running
        root = running.paths.root
        started_at, started = now_utc(), self.clock()
        fields: dict[str, Any] = {"succeeded": False}
        try:
            if record.output_type != "table":
                raise _Refused(f"a step's own chart is drawn only of a table; step {step.name!r} made "
                               f"{record.output_type or 'nothing'}")
            function = self.load(code_of(step))
            handed = self._handed(step, function)
            allowed = (*own(), *running.kind_of(step.name).output_files(running, step.name, record))
            with _observe.listening(root, step=step.name, allowed=allowed,
                                    store=root / store.location()) as observed:
                try:
                    returned = _call(function, handed)
                except Exception:
                    if observed.stopped is None:
                        raise
                finally:
                    fields["observed"] = observed()
            if observed.stopped is not None:  # even when the chart caught it and went on
                raise _Refused(observed.stopped)
            text = _figure_json(step, returned)
            data = text.encode("utf-8")
            if len(data) > MOST_BYTES:
                raise _Refused(f"the figure is {len(data):,} bytes of JSON, over the {MOST_BYTES:,} a chart may be: "
                               "summarise the table in the chart function before charting it")
            fields.update(succeeded=True, figure=store.put_bytes(root, data), size=len(data))
        except _Refused as exc:
            fields["error"] = str(exc)
        except Exception as exc:  # noqa: BLE001 - whatever a project's chart raises is its drawing's error
            fields["error"] = f"{type(exc).__name__}: {exc}"
        assert record.output is not None
        return ChartRun(
            id=new_id("chart-run"), step_id=step.id, step=step.name, recipe_id=running.recipe.id,
            recipe=running.recipe.name, recipe_commit=running.commit, run_id=record.id, chart=str(step.chart),
            inputs=dict(record.inputs),
            output=record.output, fingerprint=fingerprint, code=code, environment=running.environment, rules=RULES,
            author=running.author,
            started_at=started_at, duration_seconds=round(self.clock() - started, 3), **fields,
        )

    def _handed(self, step: Step, function: Callable[..., Any]) -> dict[str, Any]:
        """What the chart is handed: the step's output under its first parameter, and each input it names,
        each a copy of its own, as the step was handed them (whole)."""
        import inspect

        running = self.running
        parameters = [p for p in inspect.signature(function).parameters.values()
                      if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
        if not parameters:
            raise _Refused(f"chart {step.chart} must take the step's output as its first parameter")
        handed: dict[str, Any] = {parameters[0].name: running.hand(step.name)[0]}
        for p in parameters[1:]:
            if p.name in step.inputs:
                handed[p.name] = running.hand(step.inputs[p.name])[0]
        return handed


class _Refused(Exception):
    """The drawing failed for a reason of the runner's: its record's error is the reason alone."""


def _call(function: Callable[..., Any], handed: Mapping[str, Any]) -> Any:
    import inspect

    # A positional-only parameter is handed by its place: one the chart isn't handed that stands before one
    # it is takes its own default, so each value reaches the parameter that names it.
    positional = [p for p in inspect.signature(function).parameters.values() if p.kind is p.POSITIONAL_ONLY]
    last = max((i for i, p in enumerate(positional) if p.name in handed), default=-1)
    by_place = [handed.get(p.name, p.default) for p in positional[:last + 1]]
    names = {p.name for p in positional}
    return function(*by_place, **{n: v for n, v in handed.items() if n not in names})


def _figure_json(step: Step, returned: Any) -> str:
    """Plotly's JSON for what the chart returned, which must be a Plotly figure."""
    import plotly.graph_objects as go

    if not isinstance(returned, go.Figure):
        raise _Refused(f"chart {step.chart} returned {type(returned).__name__}, not a Plotly figure "
                       "(plotly.graph_objects.Figure)")
    return str(returned.to_json())


# ── Reading the stored figure ──────────────────────────────────────────────────────────────────────────


class OwnChart(SchemaModel):
    """Which drawing a step's own chart is given from: the chart function as the recipe names it
    (``chart``), the drawing's record in ``data/charts.jsonl`` (``chart_run_id``), when it was drawn and
    the bytes of its figure's JSON."""

    chart: str
    chart_run_id: str
    drawn_at: datetime
    size: int


def drawing_of(paths: ProjectPaths, step: Step, run: StepRun, *,
               by_identity: bool = True) -> tuple[ChartRun | None, bool]:
    """The drawing of *step*'s own chart that stands for *run*, and whether it is current: drawn with the
    identity a run of *run*'s output would look for now (the chart's code as it is now). Runs nothing.

    With *by_identity*, that is the newest drawing with that identity. Where none has it (the chart was
    edited and the recipe not run since, or its file can't be read), or without *by_identity*, it is the
    newest drawing of *run*'s output by the chart the step names now, which isn't current. None: the step
    names no chart, or its chart hasn't been drawn of that output."""
    if step.chart is None:
        return None, False
    mine = [d for d in list_drawings(paths) if d.step_id == step.id]
    if by_identity and run.output is not None:
        with contextlib.suppress(OSError, ValueError):  # the chart's file can't be read: the newest drawing
            _, fingerprint = identity(paths, step, run, "")
            same = [d for d in mine if d.fingerprint == fingerprint]
            if same:
                return same[-1], True
    drawings = [d for d in mine if d.output == run.output and d.chart == step.chart]
    return (drawings[-1] if drawings else None), False


def own_chart(paths: ProjectPaths, recipe: Any, step: Step, run: StepRun, *,
              standing: bool = False) -> tuple[ChartRun, str]:
    """*step*'s own chart of *run*, and its figure (Plotly's JSON as text) read from the store. Runs nothing.

    With *standing*, *run* is the run the recipe would reuse now (``recipes.standing_run``), and the drawing
    is the newest one with the identity a run would look for: that run's output and inputs and the chart's
    code as it is now. That is the drawing the last run made or reused, which need not be the newest in the
    log: after the chart's code, or an input the output doesn't depend on, goes back to what it was, the
    earlier figure is reused and nothing is appended. Where no drawing has that identity (the chart was
    edited and the recipe not run since), and without *standing* (the step itself would run again), it is
    the newest drawing of *run*'s output by the chart the step names now.

    Refused, saying what to do, when the step names no chart, the chart hasn't been drawn of that output,
    the drawing failed (with why) or the figure isn't in the store here."""
    if step.chart is None:
        raise ValueError(f"step {step.name!r} names no chart of its own: give it one (latris data step set "
                         f"{recipe.name} {step.name} --chart steps/<file>.py:<function>)")
    newest, _ = drawing_of(paths, step, run, by_identity=standing)
    if newest is None:
        raise ValueError(f"step {step.name!r}'s own chart hasn't been drawn of its newest run: run the recipe "
                         f"(latris data run {recipe.name})")
    if not newest.succeeded or newest.figure is None:
        raise ValueError(f"step {step.name!r}'s own chart ({newest.chart}) failed when it was last drawn, on "
                         f"{newest.started_at:%Y-%m-%d %H:%M}: {newest.error}. Correct the chart and run the "
                         f"recipe again (latris data run {recipe.name}): the step itself isn't run again")
    try:
        store.verify(paths.root, newest.figure)
        figure = store.path(paths.root, newest.figure).read_text(encoding="utf-8")
    except (OSError, store.StoreError):
        raise ValueError(f"step {step.name!r}'s own chart isn't in the store here: fetch it "
                         f"(latris data pull) or run the recipe again (latris data run {recipe.name})") from None
    return newest, figure
