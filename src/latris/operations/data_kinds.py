"""The kinds of data a step is handed and returns: one place for each (docs/engineering/DATA.md → "Running a
recipe" → "A kind of data").

The runner (``operations/recipes.py``) doesn't know a table from a grid. For each thing a step reads or
returns it asks the kind: how a dataset or an earlier step's output is opened, handed over and
fingerprinted; which files the step may read because of it; and how what the step returned is recognised,
fingerprinted, stored, described in its record, held to checks, and verified before it is reused.

A kind's ``name`` is what a registered dataset says it is (``Dataset.kind``) and what a step's record says
it made (``StepRun.output_type``), so a new kind also adds its name to those two lists in ``schema/``. It
adds a ``Kind`` here (or in a module of its own) and calls ``register``; nothing in the runner changes.

How an input was asked for is the annotation on the step function's parameter, as the runner read it
(``asked``): the kind decides what an annotation means for it. A table asked for as a pyarrow dataset is
handed lazily; a grid asked for that way is refused.

A run fetches from the project's remote what isn't on this machine and keeps the local store under its
limit (``operations/data_remote.py``). A kind doesn't reach the remote: it says which stored things an input
or a reusable output needs (``Kind.dataset_stored``, ``Kind.output_stored``), the runner has them here
before the kind opens, scans or verifies them, and the kind says which objects it still reads from for the
rest of the run (``Kind.in_use``), so that making room never removes them.

What a kind keeps for the length of one run (tables it read, grids it opened) is its own, in
``running.state``; anything it opens that must be closed when the run ends goes on ``running.opened``.
"""

from __future__ import annotations

import ast
import contextlib
import io
import math
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from latris.operations import _grid_identity, _shapes_identity, data_access, step_checks
from latris.operations._table_identity import TableTypeError, as_table, column_type, table_fingerprint
from latris.repo import store
from latris.repo.layout import ProjectPaths
from latris.schema.datasets import Dataset
from latris.schema.grids import GridVariableSummary
from latris.schema.recipes import ColumnSummary, Environment, Recipe, ShapesSummary, Step, StepCheck, StepRun

if TYPE_CHECKING:
    import pandas as pd
    import pyarrow.dataset as pads

# How a step's function asks for a table lazily: this annotation on the parameter.
LAZY_ANNOTATION = "pyarrow.dataset.Dataset"
# What a step that asks for shapes as a pyarrow dataset is told: shapes are handed as a GeoDataFrame.
_SHAPES_NOT_SCANNED = ("{what} is shapes, and shapes can't be handed as a pyarrow dataset: leave the parameter "
                       "without that annotation (or annotate it as geopandas.GeoDataFrame)")
# What a step that asks for a grid as a pyarrow dataset is told: a grid is handed as an xarray dataset.
_GRID_NOT_SCANNED = ("{what} is a grid, and a grid can't be handed as a pyarrow dataset: leave the parameter "
                     "without that annotation (or annotate it as xarray.Dataset), and it is handed the grid lazily")


def asks_for_scan(asked: Any) -> bool:
    """Whether a parameter's annotation (*asked*) is a pyarrow dataset: the object itself, or its name
    written out in full where the step's file doesn't import it."""
    if asked is None:
        return False
    if isinstance(asked, str):
        return asked == LAZY_ANNOTATION
    import pyarrow.dataset as pads

    return asked is pads.Dataset


def scans_asked_in_text(text: str, function: str) -> set[str]:
    """The data parameters of *function* in a step file's *text* that are annotated as a pyarrow dataset,
    read from the text alone: nothing is imported or run (a server makes a request with it).

    An annotation is read as the dotted name it writes (from a string too, as a quoted or postponed one
    is), its first part taken through the file's own imports at its top level (``import pyarrow.dataset as
    pads``, ``from pyarrow.dataset import Dataset``), and asks for a scan when that is ``LAZY_ANNOTATION``,
    as ``asks_for_scan`` reads it once the file is loaded. A file that doesn't parse, or has no such
    function, asks for nothing. It is a reading ahead of the run, which reads the loaded function again:
    a parameter read wrongly here only changes whether a run elsewhere is given the copy to scan, never
    what the run records."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return set()
    found = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == function]
    if not found:
        return set()
    names: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    names[alias.asname] = alias.name
                else:
                    head = alias.name.split(".")[0]
                    names[head] = head
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                names[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    args = found[-1].args
    return {a.arg for a in (*args.posonlyargs, *args.args) if _written_name(a.annotation, names) == LAZY_ANNOTATION}


def _written_name(node: ast.expr | None, names: dict[str, str], depth: int = 0) -> str | None:
    """The dotted name an annotation writes, its first part through *names*; None when it writes none."""
    if node is None or depth > 3:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            return _written_name(ast.parse(node.value.strip(), mode="eval").body, names, depth + 1)
        except SyntaxError:
            return None
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    return ".".join([names.get(node.id, node.id), *reversed(parts)])


# Rows in each row group of a stored table. A lazy read skips whole row groups, so this is the finest a
# filter can cut. It is pyarrow's own default, written out so that a stored table's bytes don't follow it.
ROW_GROUP_ROWS = 1024 * 1024


# ── A run in progress ───────────────────────────────────────────────────────────────────────────────


@dataclass
class Running:
    """A run in progress: what each dataset and each finished step holds."""

    paths: ProjectPaths
    recipe: Recipe
    commit: str
    author: Any
    environment: Environment
    fresh: bool = False
    record: bool = True  # False: a draft's run (``operations/recipe_drafts.py``), recorded nowhere in the project
    earlier: dict[tuple[str, str, str], StepRun] = field(default_factory=dict)  # (step ID, name, fingerprint) → newest
    reused: list[str] = field(default_factory=list)  # names of the steps whose stored output was reused
    fetched: list[str] = field(default_factory=list)  # the objects that came from the remote, in order
    made: dict[str, StepRun] = field(default_factory=dict)  # step name → its record
    compute: set[str] = field(default_factory=set)  # steps whose lazy output is computed whatever the recipe says
    live: dict[str, Any] = field(default_factory=dict)  # step name → the lazy output it returned, never stored
    state: dict[str, Any] = field(default_factory=dict)  # kind's name → what that kind keeps for this run
    registered: dict[str, Any] = field(default_factory=dict)  # dataset's local name → its registration
    lazily: set[str] = field(default_factory=set)  # the sources the step being prepared asks for as a scan
    again: Callable[[str], StepRun] | None = None  # calls a reused lazy step's function again, recording nothing
    opened: contextlib.ExitStack = field(default_factory=contextlib.ExitStack)  # what is open while the run lasts

    def computes(self, step: Step) -> bool:
        """Whether a lazy output *step* returns is computed and stored: it is for something (an output, marked
        ``keep``, held to checks, or the draft being tried)."""
        return bool(step.name in self.recipe.outputs or step.keep or step.checks or step.name in self.compute)

    def dataset(self, source: str) -> Any:
        """The registered dataset the recipe calls *source*."""
        from latris.operations import datasets as dataset_ops

        if source not in self.registered:
            self.registered[source] = dataset_ops.get_dataset(self.recipe.datasets[source], root=self.paths.root)
        return self.registered[source]

    def kind_of(self, source: str) -> Kind:
        """The kind of data *source* (a finished step's name, or a dataset's local name) gives."""
        if source in self.made:
            return of_record(self.made[source])
        return of(self.dataset(source).kind)

    def hand(self, source: str, asked: Any = None) -> tuple[Any, str]:
        """What *source* gives a step whose parameter is annotated *asked*, and its fingerprint: its kind
        says what (a table of the step's own to change as it likes, or a scan of it; a grid, lazily). The
        fingerprint is the same however it was asked for."""
        if source in self.made:
            return self.kind_of(source).hand_output(self, source, self.made[source], asked)
        return self.kind_of(source).hand_dataset(self, source, asked)

    def table(self, source: str) -> tuple[Any, str]:
        """``hand`` for an input asked for in the ordinary way."""
        return self.hand(source)


@dataclass(frozen=True)
class Stored:
    """Something in the data store that an input or a reusable output needs: one object, or a tree (its
    manifest, which names the files that are needed too)."""

    fingerprint: str
    tree: bool = False


# The runner's watch on what a step reads, held while a lazy output is computed: that is the step's own code
# running. It is given the empty folder the output is written into.
Watch = Callable[[Path], contextlib.AbstractContextManager[Any]]


@dataclass
class Output:
    """What a kind made of what a step returned: the fields of the step's record that describe it, and how
    to get the thing the step's checks are held on (opened only when the step lists checks)."""

    fields: dict[str, Any]
    held: Callable[[], contextlib.AbstractContextManager[Any]]


class Kind:
    """One kind of data. The methods are what the runner asks; a kind implements those it can be asked."""

    name: str
    said: str  # the kind as a sentence names it: "step X makes a grid", "dataset Y is shapes"
    view: str  # the command that shows a step's output of this kind (``latris <view> <recipe> <step>``)
    not_stored = ""  # what a run's commit says of an output of this kind that was made and not stored
    own: tuple[str, ...] = ()  # the fields of a step's record that only an output of this kind fills

    # ── In a line ───────────────────────────────────────────────────────────────────────────────────

    def registered(self, dataset: Dataset) -> str | None:
        """What a registered dataset of this kind holds, in a line, from its registration alone. None when
        only reading it says (a table's columns are read from its bytes)."""
        return None

    def recorded(self, record: StepRun) -> str:
        """What a run's record says its step made, in a line."""
        raise NotImplementedError

    # ── Inputs ──────────────────────────────────────────────────────────────────────────────────────

    def dataset_fingerprint(self, running: Running, source: str) -> str:
        """The fingerprint of the registered dataset the recipe calls *source*, as a step is handed it."""
        raise NotImplementedError

    def hand_dataset(self, running: Running, source: str, asked: Any) -> tuple[Any, str]:
        """What that dataset gives a step, and its fingerprint."""
        raise NotImplementedError

    def hand_output(self, running: Running, source: str, record: StepRun, asked: Any) -> tuple[Any, str]:
        """What the finished step *source* (its *record*) gives a step that reads it, and its fingerprint."""
        raise NotImplementedError

    def dataset_stored(self, running: Running, source: str) -> Iterable[Stored]:
        """What of the data store that dataset needs before it is opened or fingerprinted: the runner has it
        fetched from the project's remote when it isn't on this machine."""
        return ()

    def output_stored(self, record: StepRun) -> Iterable[Stored]:
        """What of the data store the output *record* stored needs before it is handed on, or verified to
        be reused."""
        return () if record.stored_as is None else (Stored(record.stored_as),)

    def in_use(self, running: Running) -> Iterable[str]:
        """The stored objects this kind still reads from for as long as the run lasts (a grid opened lazily
        reads its files as they are asked for): never removed to make room while it runs."""
        return ()

    def dataset_files(self, running: Running, source: str) -> Iterable[Path]:
        """The files a step may open because it was handed that dataset."""
        return ()

    def output_files(self, running: Running, source: str, record: StepRun) -> Iterable[Path]:
        """The files a step may open because it was handed that step's output."""
        return ()

    def facts(self, handed: Any, asked: Any, compared: bool) -> step_checks.InputFacts | None:
        """What a built-in check compares the step's output with, taken before the step has the input;
        None when this input has none to give. *compared*: a check of the step names this input."""
        return None

    # ── Outputs ─────────────────────────────────────────────────────────────────────────────────────

    def made(self, returned: Any) -> bool:
        """Whether what a step returned is of this kind."""
        raise NotImplementedError

    def output(self, running: Running, step: Step, returned: Any, watch: Watch) -> Output:
        """Fingerprint and store what *step* returned, and say what its record holds. A kind whose output can
        still be uncomputed computes it under *watch*, so that what it reads is held to the step's rule."""
        raise NotImplementedError

    def refuses(self, check: StepCheck) -> str | None:
        """Why a built-in check can't be held on an output of this kind; None when it can."""
        return None

    def verify(self, root: Path, record: StepRun) -> None:
        """Raise (``OSError`` or ``store.StoreError``) unless what *record* stored is there, unchanged."""
        raise NotImplementedError

    # ── A run handed to a host's runner (``operations/recipe_runner.py``) ─────────────────────────────

    def objects(self, root: Path, fingerprint: str) -> list[str]:
        """The objects of the store that hold what *fingerprint* names, it first: what a runner is handed
        of a dataset of this kind, and what is taken back of an output. The first must be in the store
        under *root* already; the rest are read from it."""
        return [fingerprint]

    def describes(self, record: StepRun) -> bool:
        """Whether a record that says it made an output of this kind describes one, whole: every field such
        an output has, set as this kind's own runs set them together. ``described`` asks it, having seen that
        the record fills no other kind's fields (``own``)."""
        raise NotImplementedError

    def accept(self, root: Path, step: Step, record: StepRun) -> dict[str, Any]:
        """Hold what the store under *root* holds as *record*'s ``stored_as`` (every one of its ``objects``,
        each already checked against its fingerprint) to what *record* says it is; ``ValueError`` saying
        why not. A runner's output is taken only once this passes. Returns the record's fields that describe
        the output, as worked out here from what came back: those are what is stored (``agrees`` says how far
        the record's own may differ from them)."""
        raise NotImplementedError


# ── Tables ──────────────────────────────────────────────────────────────────────────────────────────


def _to_store(root: Path, table: pd.DataFrame, fingerprint: str) -> str:
    """Store *table* as Parquet and return the object's fingerprint, having read it back: what the store
    gives the next step must be the table that was fingerprinted."""
    buffer = io.BytesIO()
    table.to_parquet(buffer, engine="pyarrow", index=False, row_group_size=ROW_GROUP_ROWS)
    stored_as = store.put_bytes(root, buffer.getvalue())
    back = _from_store(root, stored_as)
    if _fingerprint_or_none(back) != fingerprint:
        kinds = [(name, column_type(table[name]), _type_or_dtype(back[name])) for name in table.columns
                 if name in back.columns]
        changed = [f"{name} ({was} comes back as {now})" for name, was, now in kinds if was != now]
        raise ValueError("its table doesn't read back from the store as it was written: "
                         f"{', '.join(changed) or 'its values change'}. Give each such column a plain type in "
                         "the step (a category of numbers or of true and false isn't kept by Parquet)")
    return stored_as


def _fingerprint_or_none(table: pd.DataFrame) -> str | None:
    try:
        return table_fingerprint(table)
    except TableTypeError:
        return None


def _type_or_dtype(column: pd.Series) -> str:
    try:
        return column_type(column)
    except TableTypeError:
        return f"Python objects ({column.dtype})"


def _from_store(root: Path, stored_as: str) -> pd.DataFrame:
    """A stored table, its bytes checked against their fingerprint first: changed bytes are never used quietly."""
    import pandas as pd

    store.verify(root, stored_as)
    return as_table(pd.read_parquet(store.path(root, stored_as), engine="pyarrow"))


def _scan(root: Path, stored_as: str) -> pads.Dataset:
    """A stored table to read lazily: a scan over that one object, and nothing else in the store.

    Its bytes are checked against their fingerprint first, like any read from the store. The check streams
    the file in blocks and keeps none of it; the table's values are read only as the step asks for them,
    by column and by row group."""
    import pyarrow.dataset as pads

    store.verify(root, stored_as)
    return pads.dataset(str(store.path(root, stored_as)), format="parquet")


def _dataset_file(paths: ProjectPaths, dataset_id: str) -> Path:
    """Where a registered dataset's bytes are: its object in the store."""
    from latris.operations import datasets as dataset_ops

    return store.path(paths.root, dataset_ops.get_dataset(dataset_id, root=paths.root).fingerprint)


def _dataset_table(paths: ProjectPaths, dataset: str | Dataset) -> pd.DataFrame:
    """A registered dataset's table (by its ID, or its registration as a run has it), read from the store by
    the one loader (``operations/data_access.py``)."""
    if isinstance(dataset, str):
        return as_table(data_access.load(dataset, paths).table)
    source = data_access.Source(ref=dataset.id, name=dataset.name, dataset=dataset)
    return as_table(data_access.load_source(source, paths).table)


def _finite(value: Any) -> float | None:
    import math

    number = float(value)
    return number if math.isfinite(number) else None


def summarise(table: pd.DataFrame) -> list[ColumnSummary]:
    """Each column's statistics over every row (``schema/recipes.py::ColumnSummary`` says which apply)."""
    import numpy as np

    out: list[ColumnSummary] = []
    for name in table.columns:
        column = table[name]
        kind = column_type(column)
        present = column.dropna()
        summary = ColumnSummary(name=name, type=kind, missing=int(column.isna().sum()),
                                distinct=int(present.nunique()))
        inner = kind.removeprefix("category[").removesuffix("]")
        if kind == "bool" and len(present):
            summary.mean = _finite(present.astype("float64").mean())
        elif inner != "bool" and (inner.startswith(("int", "uint", "float"))) and len(present):
            numbers = present.astype("float64")
            summary.minimum, summary.maximum = _finite(numbers.min()), _finite(numbers.max())
            summary.mean = _finite(numbers.mean())
            with np.errstate(invalid="ignore"):  # an infinite value has no spread: None, without a warning
                summary.std = _finite(numbers.std()) if len(numbers) > 1 else None
        elif inner.startswith(("datetime", "timedelta")) and len(present):
            summary.minimum, summary.maximum = present.min().isoformat(), present.max().isoformat()
        elif inner == "string" and len(present):
            texts = present.astype("object")
            summary.minimum, summary.maximum = str(min(texts)), str(max(texts))
        out.append(summary)
    return out


@dataclass
class _Tables:
    read: dict[str, tuple[Any, str]] = field(default_factory=dict)  # dataset's local name → table, fingerprint
    stored: dict[str, str] = field(default_factory=dict)  # dataset's local name → its table's object in the store
    scanned: dict[str, str] = field(default_factory=dict)  # dataset's local name → its registration's copy, scanned


class TableKind(Kind):
    """A table: pandas to a step, Parquet in the store, fingerprinted by ``_table_identity``.

    Asked for as a pyarrow dataset, it is handed lazily: a scan over its object in the store. A step's
    output is in the store already. A dataset's own object is the bytes it was registered with, not a
    Parquet table; registering it also put a Parquet copy of its table in the store and recorded the
    table's fingerprint (``_table_copy.py``; ``Dataset.table_stored_as``, ``table_fingerprint``), so the
    scan is over that copy and the fingerprint is the registration's: no table is read to prepare it. A
    dataset registered before that has neither (and so has one whose copy is neither here nor on the
    remote): its table is read through the loader and put in the store first, once a run, and the scan is
    over that. Either copy isn't one of the step's own files: pyarrow's scan of it raises no event, so the
    scan isn't stopped, but the step opening the copy itself is."""

    name = "table"
    said = "a table"
    view = "data view"

    def recorded(self, record: StepRun) -> str:
        return f"{record.rows} rows; columns: " + ", ".join(f"{c.name} ({c.type})" for c in record.columns)
    own = ("rows", "columns")

    def _state(self, running: Running) -> _Tables:
        return running.state.setdefault(self.name, _Tables())  # type: ignore[no-any-return]

    def _dataset(self, running: Running, source: str) -> tuple[Any, str]:
        state = self._state(running)
        read = state.read
        if source not in read:
            table = _dataset_table(running.paths, running.dataset(source))  # as the run has it registered
            read[source] = (table, table_fingerprint(table))
        if source in state.scanned:  # a lazy step of this run recorded the registration's fingerprint
            self._one_fingerprint(running, source, read[source][1], running.dataset(source).table_fingerprint)
        return read[source]

    @staticmethod
    def _one_fingerprint(running: Running, source: str, read: str, copy: str | None) -> None:
        """Refuse a dataset whose table, read whole in this run, isn't the table its registration's copy
        was made from (another pandas can read a file's types differently): one run never gives one dataset
        two fingerprints. Registering the same file again where it is refused replaces the copy with the
        table as it reads there (``datasets.add_dataset``)."""
        if copy is not None and read != copy:
            name = running.dataset(source).name
            raise ValueError(f"dataset {name!r} reads here as a table with another fingerprint ({read}) than "
                             f"its registration records for the copy a lazy step scans ({copy}): register "
                             f"its file again, here (latris data add <the file> --name {name}), which "
                             "replaces that copy with the table as it reads here")

    def _copy(self, running: Running, source: str) -> tuple[str, str] | None:
        """The copy of the dataset's table its registration names, and the table's fingerprint: None when
        it names none, and when the copy isn't in the store (the runner asked the remote for it first)."""
        dataset = running.dataset(source)
        if dataset.table_stored_as is None or dataset.table_fingerprint is None:
            return None
        if not store.has(running.paths.root, dataset.table_stored_as):
            return None
        return dataset.table_stored_as, dataset.table_fingerprint

    def dataset_fingerprint(self, running: Running, source: str) -> str:
        # For a step that asks lazily, the registration's, when the copy it will scan is here: the same
        # fingerprint, without reading the table to find it. Any other step is handed the table whole, so
        # the table is read here as it always was (and a dataset that can't be read has no fingerprint).
        copy = self._copy(running, source) if source in running.lazily else None
        if copy is not None and source not in self._state(running).read:
            return copy[1]
        return str(self._dataset(running, source)[1])

    def hand_dataset(self, running: Running, source: str, asked: Any) -> tuple[Any, str]:
        if not asks_for_scan(asked):
            table, fingerprint = self._dataset(running, source)
            return table.copy(deep=True), fingerprint  # the step's own, to change as it likes
        state = self._state(running)
        copy = self._copy(running, source)
        if copy is not None:
            read = state.read.get(source)
            if read is not None:  # read whole earlier in this run
                self._one_fingerprint(running, source, read[1], copy[1])
            state.scanned[source] = copy[0]
            return _scan(running.paths.root, copy[0]), copy[1]
        state.scanned.pop(source, None)  # no copy of the registration's is here (any more) to read from
        table, fingerprint = self._dataset(running, source)
        stored = state.stored
        # Stored once a run; again if it was removed meanwhile to make room (it can go only when the
        # project's remote happens to hold the same bytes).
        if source not in stored or not store.has(running.paths.root, stored[source]):
            stored[source] = _to_store(running.paths.root, table, fingerprint)
        return _scan(running.paths.root, stored[source]), fingerprint

    def hand_output(self, running: Running, source: str, record: StepRun, asked: Any) -> tuple[Any, str]:
        assert record.stored_as is not None and record.output is not None
        if asks_for_scan(asked):
            return _scan(running.paths.root, record.stored_as), record.output
        return _from_store(running.paths.root, record.stored_as), record.output

    def dataset_stored(self, running: Running, source: str) -> Iterable[Stored]:
        # The bytes as they were registered; and for a step that asks for the dataset lazily, the copy of
        # its table that it scans (a step that doesn't ask has no use for it, so it isn't fetched for one).
        dataset = running.dataset(source)
        scans = dataset.table_stored_as is not None and source in running.lazily
        return (Stored(dataset.fingerprint), *((Stored(dataset.table_stored_as),) if scans else ()))

    def in_use(self, running: Running) -> Iterable[str]:
        # The copies a lazily handed dataset is scanned from: the registration's, or the one this run made.
        state = self._state(running)
        return (*state.scanned.values(), *state.stored.values())

    def dataset_files(self, running: Running, source: str) -> Iterable[Path]:
        with contextlib.suppress(store.StoreError):  # the bytes as they were registered
            return (store.path(running.paths.root, running.dataset(source).fingerprint),)
        return ()

    def output_files(self, running: Running, source: str, record: StepRun) -> Iterable[Path]:
        return () if record.stored_as is None else (store.path(running.paths.root, record.stored_as),)

    def facts(self, handed: Any, asked: Any, compared: bool) -> step_checks.InputFacts | None:
        # A table handed lazily is counted from its scan only when a check compares with it, so a step
        # that asked for one year of a large table doesn't have the whole of it counted for nothing.
        if asks_for_scan(asked):
            return step_checks.facts_of_scan(handed) if compared else None
        return step_checks.facts_of(handed)

    def made(self, returned: Any) -> bool:
        return True  # whatever no other kind recognises is held to being a table (``as_table`` refuses the rest)

    def output(self, running: Running, step: Step, returned: Any, watch: Watch) -> Output:
        table = as_table(returned)
        fingerprint = table_fingerprint(table)
        fields = {"stored_as": _to_store(running.paths.root, table, fingerprint), "output": fingerprint,
                  "output_type": self.name, "rows": len(table), "columns": summarise(table),
                  "succeeded": True}
        return Output(fields, lambda: contextlib.nullcontext(table))

    def verify(self, root: Path, record: StepRun) -> None:
        assert record.stored_as is not None
        store.verify(root, record.stored_as)

    def describes(self, record: StepRun) -> bool:
        return record.output is not None and record.stored_as is not None and record.rows is not None

    def accept(self, root: Path, step: Step, record: StepRun) -> dict[str, Any]:
        import pandas as pd

        assert record.stored_as is not None
        try:
            table = as_table(pd.read_parquet(store.path(root, record.stored_as), engine="pyarrow"))
            fingerprint = table_fingerprint(table)
            found: dict[str, Any] = {"rows": len(table), "columns": summarise(table)}
        except Exception as exc:  # noqa: BLE001 - bytes that aren't a table Latris can read
            raise ValueError(f"its output isn't a table ({type(exc).__name__}: {exc})") from None
        if fingerprint != record.output:
            raise ValueError(f"its output isn't the table its record names ({record.output})")
        # The record's description (its rows, and each column's name, type and statistics) is held to the
        # table that came back: a runner can't store a right table with a wrong account of it.
        if not agrees({name: getattr(record, name) for name in found}, found):
            raise ValueError("its output's rows and columns aren't those its record gives")
        lacking = [name for name in step.key if name not in table.columns]
        if lacking:
            raise ValueError(f"its output lacks the step's key ({', '.join(lacking)})")
        return found


# ── Grids ───────────────────────────────────────────────────────────────────────────────────────────


def _objects_of(root: Path, stored: Stored) -> tuple[str, ...]:
    """The objects a stored thing is: itself, and for a tree each file its manifest names."""
    return (stored.fingerprint, *(f.fingerprint for f in store.tree_files(root, stored.fingerprint))) \
        if stored.tree else (stored.fingerprint,)


@dataclass
class _Grids:
    opened: dict[str, Any] = field(default_factory=dict)  # dataset's local name or step's name → its grid
    files: dict[str, tuple[Path, ...]] = field(default_factory=dict)  # … → the files that grid is read from
    objects: dict[str, tuple[str, ...]] = field(default_factory=dict)  # … → the stored objects those files are


class GridKind(Kind):
    """A grid: an ``xarray.Dataset`` to a step, lazily; Zarr in the store, a tree of objects; fingerprinted
    by ``_grid_identity``.

    A grid that is still lazy (dask-backed) when a step returns it is computed only when it is for
    something (``running.computes``). Otherwise it is handed on as it is (``running.live``), its record
    says ``lazy`` and has no fingerprint or statistics, and a step that reads it records the fingerprint
    of the run that made it. A lazy grid an earlier step handed on is still read from what that step read."""

    name = "grid"
    said = "a grid"
    view = "data grid"

    @staticmethod
    def _line(grid: Any) -> str:
        over = ", ".join(f"{name} {size}" for name, size in grid.dimensions.items()) or "no dimensions"
        return (f"a grid (an xarray.Dataset) over {over}; variables: "
                + ", ".join(f"{v.name} ({', '.join(v.dimensions)}; {v.type})" for v in grid.variables))

    def registered(self, dataset: Dataset) -> str | None:
        return "a grid" if dataset.grid is None else self._line(dataset.grid)

    def recorded(self, record: StepRun) -> str:
        return "a grid" if record.grid is None else self._line(record.grid)
    not_stored = "a lazy grid, not computed"
    own = ("grid", "lazy")

    def _state(self, running: Running) -> _Grids:
        return running.state.setdefault(self.name, _Grids())  # type: ignore[no-any-return]

    def _opened(self, running: Running, source: str, stored_as: str, fmt: str, what: str, came_from: str) -> Any:
        """The grid *source* gives, opened once for the run from the store (lazily), its files noted."""
        from latris.operations import _grids

        state = self._state(running)
        if source not in state.opened:
            try:
                grid, files = running.opened.enter_context(_grids.from_store(running.paths.root, stored_as, fmt=fmt))
            except store.MissingObjectError as exc:
                raise data_access.MissingDataError(what, exc.fingerprint, came_from) from None
            except store.CorruptObjectError as exc:
                raise data_access.CorruptDataError(what, exc.fingerprint) from None
            state.opened[source], state.files[source] = grid, files
            state.objects[source] = _objects_of(running.paths.root, Stored(stored_as, tree=fmt == "zarr"))
        return state.opened[source]

    def _of_dataset(self, running: Running, source: str, dataset: Any) -> Any:
        return self._opened(running, source, dataset.fingerprint, dataset.format, f"dataset {dataset.name!r}",
                            dataset.location)

    def dataset_fingerprint(self, running: Running, source: str) -> str:
        """A grid dataset's own fingerprint: the one its registration recorded, when it was taken by the
        rules of now; otherwise taken again from its bytes."""
        dataset = running.dataset(source)
        if dataset.grid is not None and dataset.grid.rules == _grid_identity.RULES_TEXT:
            return str(dataset.grid.fingerprint)
        return _grid_identity.grid_fingerprint(self._of_dataset(running, source, dataset))

    def hand_dataset(self, running: Running, source: str, asked: Any) -> tuple[Any, str]:
        if asks_for_scan(asked):
            raise ValueError(_GRID_NOT_SCANNED.format(what=f"dataset {source!r}"))
        grid = self._of_dataset(running, source, running.dataset(source))
        return grid.copy(), self.dataset_fingerprint(running, source)  # a new view of it each time

    def hand_output(self, running: Running, source: str, record: StepRun, asked: Any) -> tuple[Any, str]:
        if asks_for_scan(asked):
            raise ValueError(_GRID_NOT_SCANNED.format(what=f"the output of step {source!r}"))
        if record.lazy:
            if source not in running.live:
                again = running.again(source) if running.again is not None else None
                if again is None or source not in running.live:
                    why = again.error if again is not None else "nothing can call it again here"
                    raise ValueError(f"step {source!r} returned a grid that wasn't kept, and it couldn't be "
                                     f"made again: {why}")
            assert record.fingerprint is not None
            return running.live[source].copy(), record.fingerprint
        assert record.stored_as is not None and record.output is not None
        grid = self._opened(running, source, record.stored_as, "zarr", f"the output of step {source!r}",
                            f"running recipe {running.recipe.name} (`latris data run`)")
        return grid.copy(), record.output

    def dataset_stored(self, running: Running, source: str) -> Iterable[Stored]:
        dataset = running.dataset(source)
        return (Stored(dataset.fingerprint, tree=dataset.format == "zarr"),)  # a NetCDF file is one object

    def output_stored(self, record: StepRun) -> Iterable[Stored]:
        return () if record.stored_as is None else (Stored(record.stored_as, tree=True),)  # a lazy one: nothing

    def in_use(self, running: Running) -> Iterable[str]:
        # Every grid opened in this run stays open until it ends, and a lazy grid made from one reads
        # its files whenever it is computed.
        return tuple(fp for objects in self._state(running).objects.values() for fp in objects)

    def dataset_files(self, running: Running, source: str) -> Iterable[Path]:
        files = self._state(running).files
        if source in files:
            return files[source]  # the files of its tree
        with contextlib.suppress(store.StoreError):
            return (store.path(running.paths.root, running.dataset(source).fingerprint),)
        return ()

    def output_files(self, running: Running, source: str, record: StepRun) -> Iterable[Path]:
        return self._state(running).files.get(source, ())

    def made(self, returned: Any) -> bool:
        return bool(_grid_identity.is_grid(returned))

    def output(self, running: Running, step: Step, returned: Any, watch: Watch) -> Output:
        """What a step's record says of the grid it returned, having stored it unless it is lazy and for
        nothing. A lazy grid is computed as it is written, under *watch*."""
        from latris.operations import _grids

        grid = _grid_identity.as_grid(returned)
        for name in grid.variables:
            _grid_identity.type_of(grid[name])  # a type no fingerprint covers is refused before anything is stored
        root = running.paths.root
        fields: dict[str, Any]
        if _grid_identity.is_lazy(grid) and not running.computes(step):
            running.live[step.name] = grid
            fields = {"output_type": self.name, "lazy": True, "grid": _grids.summarise(grid, computed=False),
                      "succeeded": True}
        elif _grid_identity.is_lazy(grid):
            # Computed once, as it is written; its fingerprint and statistics are then of what the store holds.
            stored_as = _grids.to_store(root, grid, watch=watch)
            with _grids.from_store(root, stored_as) as (back, _):
                fields = {"stored_as": stored_as, "output": _grid_identity.grid_fingerprint(back),
                          "output_type": self.name, "grid": _grids.summarise(back), "succeeded": True}
        else:
            fingerprint = _grid_identity.grid_fingerprint(grid)
            stored_as = _grids.to_store(root, grid)
            with _grids.from_store(root, stored_as) as (back, _):
                if _grid_identity.grid_fingerprint(back) != fingerprint:
                    said = _grid_identity.compare(grid, back, fingerprints=(fingerprint, None))
                    raise ValueError("its grid doesn't read back from the store as it was written: "
                                     f"{'; '.join(said.structure) or said.explanation}")
            fields = {"stored_as": stored_as, "output": fingerprint, "output_type": self.name,
                      "grid": _grids.summarise(grid), "succeeded": True}

        @contextlib.contextmanager
        def held() -> Iterator[Any]:  # checks are held on what the store holds
            with _grids.from_store(root, fields["stored_as"]) as (stored, _):
                yield stored

        return Output(fields, held)

    def refuses(self, check: StepCheck) -> str | None:
        return (f"{check.check} holds a table to something, and the step returned a grid: check a grid "
                "with a function of your own (under 'run'), which is handed the grid")

    def verify(self, root: Path, record: StepRun) -> None:
        assert record.stored_as is not None
        store.verify_tree(root, record.stored_as)

    def objects(self, root: Path, fingerprint: str) -> list[str]:
        """A Zarr folder's manifest and every file it lists; a NetCDF file is one object."""
        try:
            files = store.tree_files(root, fingerprint)
        except store.CorruptObjectError:  # not a manifest: a grid in one file
            return [fingerprint]
        return [fingerprint, *dict.fromkeys(f.fingerprint for f in files)]

    def describes(self, record: StepRun) -> bool:
        if record.grid is None:
            return False
        if record.lazy:
            # Handed on uncomputed: it names the run that made it, nothing of it is stored or taken back,
            # and nobody worked out its statistics.
            structure = [GridVariableSummary(name=v.name, dimensions=v.dimensions, type=v.type, units=v.units)
                         for v in record.grid.variables]
            return (record.fingerprint is not None and record.output is None and record.stored_as is None
                    and not record.grid.computed and record.grid.variables == structure)
        return record.output is not None and record.stored_as is not None and record.grid.computed

    def accept(self, root: Path, step: Step, record: StepRun) -> dict[str, Any]:
        from latris.operations import _grids

        assert record.stored_as is not None
        try:
            with _grids.from_store(root, record.stored_as) as (grid, _):
                fingerprint = _grid_identity.grid_fingerprint(grid)
                described = _grids.summarise(grid) if fingerprint == record.output else None
        except Exception as exc:  # noqa: BLE001 - objects that aren't a grid Latris can read
            raise ValueError(f"its output isn't a grid stored as Zarr ({type(exc).__name__}: {exc})") from None
        if fingerprint != record.output:
            raise ValueError(f"its output isn't the grid its record names ({record.output})")
        # The record's description (dimensions, coordinates, variables and their statistics) is held to the grid
        # that came back, as a table's rows and columns are: a runner can't store a right grid with a wrong one.
        if not agrees(record.grid, described):
            raise ValueError("its output's dimensions, coordinates and variables aren't those its record gives")
        return {"grid": described}


# ── Shapes ──────────────────────────────────────────────────────────────────────────────────────────


@dataclass
class _Shapes:
    read: dict[str, tuple[Any, str]] = field(default_factory=dict)  # dataset's local name → shapes, fingerprint


def summarise_shapes(shapes: Any) -> ShapesSummary:
    """What a step's record says of the shapes it made: the layer, and each attribute's statistics over every
    feature."""
    from latris.operations import _shapes

    facts, _ = _shapes.layer_facts(shapes)
    return ShapesSummary(**facts, columns=summarise(_shapes_identity.attributes(shapes)))


class ShapesKind(Kind):
    """Shapes: a ``geopandas.GeoDataFrame`` to a step, the step's own to change; GeoParquet in the store, one
    object; fingerprinted by ``_shapes_identity``.

    A dataset's object is the bytes it was registered with (a GeoPackage, GeoJSON, GeoParquet, a zipped
    shapefile), read by the one reader (``operations/_shapes.py``) once a run. Nothing here reprojects: shapes
    are handed, stored and described in the coordinate system they came in."""

    name = "shapes"
    said = "shapes"
    view = "data shapes"
    own = ("shapes",)

    @staticmethod
    def _line(layer: Any, columns: Iterable[tuple[str, str]]) -> str:
        types = ", ".join(f"{count} {name}" for name, count in layer.geometry_types.items()) or "no geometries"
        return (f"shapes (a geopandas.GeoDataFrame): {layer.features} features ({types}), coordinate system "
                f"{layer.coordinate_system_name or 'none'}, geometry column {layer.geometry_column}; attributes: "
                + (", ".join(f"{name} ({kind})" for name, kind in columns) or "none"))

    def registered(self, dataset: Dataset) -> str | None:
        if dataset.shapes is None:
            return "shapes"
        return self._line(dataset.shapes, [(c.name, c.type) for c in dataset.shapes.columns])

    def recorded(self, record: StepRun) -> str:
        if record.shapes is None:
            return "shapes"
        return self._line(record.shapes, [(c.name, c.type) for c in record.shapes.columns])

    def _state(self, running: Running) -> _Shapes:
        return running.state.setdefault(self.name, _Shapes())  # type: ignore[no-any-return]

    def _dataset(self, running: Running, source: str) -> tuple[Any, str]:
        from latris.operations import _shapes

        read = self._state(running).read
        if source not in read:
            dataset = running.dataset(source)
            where = data_access.dataset_bytes(dataset, running.paths)
            try:
                shapes, _ = _shapes.read_file(where, dataset.format)
            except ValueError as exc:
                raise ValueError(f"dataset {dataset.name!r}: {exc}") from None
            known = dataset.shapes
            taken = (known.fingerprint if known is not None and known.rules == _shapes_identity.RULES_TEXT
                     else _shapes_identity.shapes_fingerprint(shapes))
            read[source] = (shapes, str(taken))
        return read[source]

    def dataset_fingerprint(self, running: Running, source: str) -> str:
        """The shapes' own fingerprint: the one the registration recorded, when it was taken by the rules of
        now; otherwise taken again from the bytes."""
        known = running.dataset(source).shapes
        if known is not None and known.rules == _shapes_identity.RULES_TEXT:
            return str(known.fingerprint)
        return self._dataset(running, source)[1]

    def hand_dataset(self, running: Running, source: str, asked: Any) -> tuple[Any, str]:
        if asks_for_scan(asked):
            raise ValueError(_SHAPES_NOT_SCANNED.format(what=f"dataset {source!r}"))
        shapes, fingerprint = self._dataset(running, source)
        return shapes.copy(deep=True), fingerprint  # the step's own, to change as it likes

    def hand_output(self, running: Running, source: str, record: StepRun, asked: Any) -> tuple[Any, str]:
        from latris.operations import _shapes

        if asks_for_scan(asked):
            raise ValueError(_SHAPES_NOT_SCANNED.format(what=f"the output of step {source!r}"))
        assert record.stored_as is not None and record.output is not None
        return _shapes.from_store(running.paths.root, record.stored_as), record.output

    def dataset_stored(self, running: Running, source: str) -> Iterable[Stored]:
        return (Stored(running.dataset(source).fingerprint),)  # the bytes as they were registered

    def dataset_files(self, running: Running, source: str) -> Iterable[Path]:
        with contextlib.suppress(store.StoreError):
            return (store.path(running.paths.root, running.dataset(source).fingerprint),)
        return ()

    def output_files(self, running: Running, source: str, record: StepRun) -> Iterable[Path]:
        return () if record.stored_as is None else (store.path(running.paths.root, record.stored_as),)

    def made(self, returned: Any) -> bool:
        return _shapes_identity.is_shapes(returned)

    def output(self, running: Running, step: Step, returned: Any, watch: Watch) -> Output:
        from latris.operations import _shapes

        _shapes.require_shapes_libraries()
        shapes = _shapes_identity.as_shapes(returned)
        fingerprint = _shapes_identity.shapes_fingerprint(shapes)
        fields = {"stored_as": _shapes.to_store(running.paths.root, shapes, fingerprint), "output": fingerprint,
                  "output_type": self.name, "shapes": summarise_shapes(shapes), "succeeded": True}
        return Output(fields, lambda: contextlib.nullcontext(shapes))

    def refuses(self, check: StepCheck) -> str | None:
        return (f"{check.check} holds a table to something, and the step returned shapes: check shapes with "
                "a function of your own (under 'run'), which is handed the GeoDataFrame")

    def verify(self, root: Path, record: StepRun) -> None:
        assert record.stored_as is not None
        store.verify(root, record.stored_as)

    def describes(self, record: StepRun) -> bool:
        return record.shapes is not None and record.output is not None and record.stored_as is not None

    def accept(self, root: Path, step: Step, record: StepRun) -> dict[str, Any]:
        from latris.operations import _shapes

        assert record.stored_as is not None
        try:
            shapes = _shapes.from_store(root, record.stored_as)
            fingerprint = _shapes_identity.shapes_fingerprint(shapes)
            found = summarise_shapes(shapes)
        except Exception as exc:  # noqa: BLE001 - bytes that aren't shapes Latris can read
            raise ValueError(f"its output isn't shapes stored as GeoParquet ({type(exc).__name__}: {exc})") from None
        if fingerprint != record.output:
            raise ValueError(f"its output isn't the shapes its record names ({record.output})")
        # The record's description (features, geometry types, coordinate system, extent, each attribute's
        # statistics) is held to the shapes that came back, as a table's and a grid's are.
        if not agrees(record.shapes, found):
            raise ValueError("its output's features, coordinate system, extent and attributes aren't those its "
                             "record gives")
        lacking = [name for name in step.key if name not in shapes.columns]
        if lacking:
            raise ValueError(f"its output lacks the step's key ({', '.join(lacking)})")
        return {"shapes": found}


# ── The kinds there are ─────────────────────────────────────────────────────────────────────────────

TABLE = TableKind()
KINDS: dict[str, Kind] = {}


def register(kind: Kind) -> None:
    """Make *kind* one the runner asks, under its name."""
    KINDS[kind.name] = kind


register(TABLE)
register(GridKind())
register(ShapesKind())


def of(name: str | None) -> Kind:
    """The kind called *name*. None is a table: a record written before records said what they made."""
    try:
        return KINDS[name or TABLE.name]
    except KeyError:
        raise ValueError(f"{name!r} isn't a kind of data this Latris knows ({', '.join(sorted(KINDS))})") from None


def of_record(record: StepRun) -> Kind:
    """The kind of what a step's *record* says it made."""
    return of(record.output_type)


def of_returned(returned: Any) -> Kind:
    """The kind of what a step returned: the one that recognises it, or a table."""
    for kind in KINDS.values():
        if kind is not TABLE and kind.made(returned):
            return kind
    return TABLE


# ── What a record says it made ──────────────────────────────────────────────────────────────────────

# A mean or a spread is worked out by adding every value, and another machine may add them in another
# order: how far one may lie from the one worked out here, as a share of the size of the values.
ROUNDING = 1e-9
_ADDED_UP = ("mean", "std")


def _filled(record: StepRun, name: str) -> bool:
    return bool(getattr(record, name) != StepRun.model_fields[name].get_default(call_default_factory=True))


def described(record: StepRun) -> Kind | None:
    """The kind of output *record* describes: whole, and with nothing of another kind's (``Kind.own``). None
    for a record that describes no output at all (a step that raised before it made one). ``ValueError``,
    saying what the record does, for one that is neither: part of an output, an output of no kind, or of
    two.

    This is what a record a host's runner sends back is held to (``operations/recipe_runner.accept``), so
    that a record that is stored reads as one of Latris's own runs would have written it."""
    filled = {kind.name: [name for name in kind.own if _filled(record, name)] for kind in KINDS.values()}
    if record.output_type is None:
        if record.output is None and record.stored_as is None and not any(filled.values()):
            return None
        raise ValueError("describes an output of no kind")
    kind = of(record.output_type)
    other = sorted(name for owner, names in filled.items() if owner != kind.name for name in names)
    if other:
        raise ValueError(f"describes {kind.said} with what only another kind's record has ({', '.join(other)})")
    if not kind.describes(record):
        raise ValueError(f"doesn't describe {kind.said}")
    return kind


def agrees(said: Any, found: Any) -> bool:
    """Whether the description a runner gave of an output (*said*) is the one worked out here from what came
    back (*found*): the same throughout, except that a mean or a spread may differ by rounding (``ROUNDING``,
    against the largest of the values it summarises)."""
    if isinstance(found, BaseModel):
        if type(said) is not type(found):
            return False
        ends = [abs(end) for end in (getattr(found, "minimum", None), getattr(found, "maximum", None))
                if isinstance(end, int | float)]
        for name in type(found).model_fields:
            mine, theirs = getattr(found, name), getattr(said, name)
            if name in _ADDED_UP and isinstance(mine, float) and isinstance(theirs, int | float):
                size = max([abs(mine), *ends])
                if not math.isclose(theirs, mine, rel_tol=0.0, abs_tol=ROUNDING * size):
                    return False
            elif not agrees(theirs, mine):
                return False
        return True
    if isinstance(found, dict):  # in any order: a grid's dimensions are the same read back from a store
        return (isinstance(said, dict) and set(said) == set(found)
                and all(agrees(said[key], value) for key, value in found.items()))
    if isinstance(found, list):
        return (isinstance(said, list) and len(said) == len(found)
                and all(agrees(theirs, mine) for theirs, mine in zip(said, found, strict=True)))
    return bool(said == found)

