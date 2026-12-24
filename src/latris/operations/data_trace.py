"""The trace from a factor back to its data (``latris data trace``; docs/engineering/DATA.md → "Binding
outputs to factors", "Trust").

For each bound factor it follows the chain a reader needs: the factor; the output and column it is bound
to, and whether that is accepted and by whom; each step that leads to it, from the step that makes the
output outward, with its docstring's first line, where its code came from, who wrote it, whether a person's
review of it stands and how it was made, its checks and its tests, and how its latest run was recorded; and
the datasets at the top, with where each came from and its fingerprint. A factor with no binding rests on
judgement alone. ``concerns`` names what in a chain is unreviewed, untested, never run, or whose latest run
failed.

It only reads: the bindings, the recipes, ``data/runs.jsonl``, the registrations, the tests and the
sign-offs. A step's file is read as text (``ast``), never imported, so the trace has a route. The report's
data section (``exporters/report/sections/evidence.py``) draws the same models.
"""

from __future__ import annotations

import ast
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field

from latris.schema._base import SchemaModel

if TYPE_CHECKING:
    from latris.operations.maturity import Ladder
    from latris.repo.layout import ProjectPaths
    from latris.schema.bindings import Binding
    from latris.schema.recipes import Recipe, Step, StepRun

# How a run's record came to be (DATA.md → "Trust", the execution row): ``isolated`` when whatever ran it
# had nothing but the declared data and no network; ``observed`` when Latris's runner listened to what the
# step read; ``unobserved`` when whatever wrote the record didn't listen. A dataset's own lineage is
# ``claimed``: Latris has the word of whoever registered it, not a record.
Recorded = Literal["isolated", "observed", "unobserved"]

RECORDED_WORDS = {
    "isolated": "run isolated (only its declared data, no network)",
    "observed": "run by Latris's runner, which recorded what it saw the step read",
    "unobserved": "recorded without observing what the step read",
}
CLAIMED_WORDS = "where it came from is claimed: registered with Latris, not recorded by it"


class _Shown(SchemaModel):
    """A response-only shape: strict, and its fields with a default are always sent."""


class DataTraceDataset(_Shown):
    """A dataset at the top of a chain: what it is, where it came from and its fingerprint. ``recorded`` is
    always ``claimed``: its lineage is its registrant's word (DATA.md → "Datasets")."""

    id: str
    name: str | None  # None when its registration is gone
    location: str = ""
    source_type: str = ""
    fingerprint: str | None = None
    retrieved_at: datetime | None = None
    origin: str = ""
    origin_words: str = ""
    checked: bool = False  # a person's check of it stands
    recorded: Literal["claimed"] = "claimed"


class DataTraceCheck(_Shown):
    """One check a step lists, and what it found on the step's latest run (``passed`` None: that run didn't
    hold it, or there is no run)."""

    check: str
    passed: bool | None = None
    problems: list[str] = Field(default_factory=list)


class DataTraceTest(_Shown):
    """A test of the step and where it stands (``state``: passed, failed, waived, inconclusive, not-run)."""

    id: str
    statement: str
    state: str
    words: str  # the state for a reader, "not run since the step or the test changed" saying why


class DataTraceRun(_Shown):
    """The step's latest run, whatever became of it."""

    id: str
    started_at: datetime
    succeeded: bool
    error: str | None = None
    recorded: Recorded
    failed_checks: list[str] = Field(default_factory=list)


class DataTraceStep(_Shown):
    """A step of the chain: what it is, where its code came from, who wrote it, its review, checks and tests,
    and its latest run."""

    id: str
    recipe: str
    name: str
    run: str  # FILE:FUNCTION, from data/
    summary: str  # the first line of its function's docstring; "" when it has none
    inputs: dict[str, str]  # each data argument → the step or dataset it reads, by the recipe's names
    code: str  # unmodified, edited, other-version, own or missing (`data step show`)
    code_words: str  # "from template `lag`, version 1, unmodified"
    origin: str
    origin_words: str
    reviewed: bool  # a person's review of its definition stands
    review: str  # who reviewed it, when and how; "" when nobody has, or it no longer stands
    checks: list[DataTraceCheck] = Field(default_factory=list)
    tests: list[DataTraceTest] = Field(default_factory=list)
    latest_run: DataTraceRun | None = None


class DataTraceBinding(_Shown):
    """One binding of the factor and the chain behind it: the steps, the one that makes the output first,
    and the datasets they start from. A binding of a dataset has no steps."""

    binding_id: str
    statement: str
    attribute: str | None = None
    data: str | None  # the dataset's name, or <recipe>/<output>; None when it is gone
    column: str
    units: str = ""
    column_present: bool | None = None
    accepted: bool  # a sign-off about the binding stands
    accepted_by: list[str] = Field(default_factory=list)  # "Name (role)", for each sign-off that stands
    steps: list[DataTraceStep] = Field(default_factory=list)
    datasets: list[DataTraceDataset] = Field(default_factory=list)


class FactorTrace(_Shown):
    """A factor and what it rests on: ``data`` when it is bound, ``judgement`` alone when it isn't.
    ``concerns`` names, in words, what in its chains is unreviewed, untested, never run or failed."""

    factor_id: str
    factor: str
    rests_on: Literal["data", "judgement"]
    bindings: list[DataTraceBinding] = Field(default_factory=list)
    concerns: list[str] = Field(default_factory=list)


# ── reading ──────────────────────────────────────────────────────────


def summary_line(paths: ProjectPaths, step: Step) -> str:
    """The first line of the docstring of the function *step* runs, read from its file's text; "" when the
    file or the function isn't there, or it has no docstring."""
    file = paths.data_dir / step.file
    try:
        tree = ast.parse(file.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return ""
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == step.function:
            doc = ast.get_docstring(node) or ""
            return doc.strip().splitlines()[0].strip() if doc.strip() else ""
    return ""


def _recorded(run: StepRun) -> Recorded:
    if run.isolated:
        return "isolated"
    return "observed" if run.observed is not None else "unobserved"


def _review_words(step: Step) -> str:
    from latris.operations.provenance_view import check_words

    review = step.checked
    if review is None:
        return ""
    how = {"code": "by reading its code", "behaviour": "by what a run of it did"}.get(review.how or "", "")
    return " ".join(w for w in (check_words(review).replace("checked by", "reviewed by", 1), how) if w)


class _Project:
    """The project read once, for tracing many factors."""

    def __init__(self, paths: ProjectPaths) -> None:
        from latris.operations import model_tests, recipes
        from latris.operations._bindings import factor_labels, load
        from latris.operations.maturity import Ladder
        from latris.repo.yaml_io import iter_jsonl, load_model
        from latris.schema import DatasetLibrary
        from latris.schema.recipes import StepRun

        self.paths = paths
        self.labels = factor_labels(paths)
        self.bindings = load(paths)
        self.ladder: Ladder = Ladder(paths)
        self.recipes: dict[str, Recipe] = {r.id: r for r in recipes.list_recipes(paths.root)}
        self.datasets = ({d.id: d for d in load_model(DatasetLibrary, paths.data_datasets_yaml).entries}
                         if paths.data_datasets_yaml.exists() else {})
        self.latest: dict[tuple[str, str], StepRun] = {}
        if paths.data_runs_jsonl.exists():
            for run in iter_jsonl(StepRun, paths.data_runs_jsonl):
                self.latest[(run.recipe_id, run.step_id)] = run
        self.tests: dict[tuple[str, str], list[Any]] = {}
        for s in model_tests.standings(root=paths.root):
            subject = s.test.subject
            if subject is not None:
                self.tests.setdefault((subject.recipe_id, subject.step_id), []).append(s)

    def dataset(self, dataset_id: str) -> DataTraceDataset:
        from latris.schema.origins import ORIGIN_WORDS

        d = self.datasets.get(dataset_id)
        if d is None:
            return DataTraceDataset(id=dataset_id, name=None)
        return DataTraceDataset(id=d.id, name=d.name, location=d.location, source_type=d.source_type,
                            fingerprint=d.fingerprint, retrieved_at=d.retrieved_at, origin=d.origin,
                            origin_words=ORIGIN_WORDS.get(d.origin, d.origin),
                            checked=self.ladder.check_stands(d))

    def step(self, recipe: Recipe, step: Step) -> DataTraceStep:
        from latris.operations import model_tests
        from latris.operations.recipe_edit import code_origin
        from latris.schema.origins import ORIGIN_WORDS

        code = code_origin(self.paths, step)
        reviewed = self.ladder.check_stands(step)
        run = self.latest.get((recipe.id, step.id))
        results = {c.check: c for c in run.checks} if run is not None else {}
        checks = [DataTraceCheck(check=c.name, passed=results[c.name].passed if c.name in results else None,
                             problems=results[c.name].problems if c.name in results else [])
                  for c in step.checks]
        tests = [DataTraceTest(id=s.test.id, statement=s.test.statement, state=s.state,
                               words=model_tests.state_words(s))
                 for s in self.tests.get((recipe.id, step.id), [])]
        latest = None if run is None else DataTraceRun(
            id=run.id, started_at=run.started_at, succeeded=run.succeeded, error=run.error,
            recorded=_recorded(run), failed_checks=[c.check for c in run.failed_checks])
        return DataTraceStep(
            id=step.id, recipe=recipe.name, name=step.name, run=step.run, summary=summary_line(self.paths, step),
            inputs=dict(sorted(step.inputs.items())), code=code.status, code_words=code.sentence,
            origin=step.origin, origin_words=ORIGIN_WORDS.get(step.origin, step.origin), reviewed=reviewed,
            review=_review_words(step) if reviewed else "", checks=checks, tests=tests, latest_run=latest)

    def binding(self, binding: Binding) -> DataTraceBinding:
        from latris.operations import bindings as binding_ops
        from latris.operations._bindings import steps_behind

        described = binding_ops.describe(binding, self.paths, labels=self.labels, ladder=self.ladder)
        standing = self.ladder.standing(binding)
        steps: list[DataTraceStep] = []
        datasets: list[DataTraceDataset] = []
        recipe_id, sep, step_id = binding.dataset_id.partition("/")
        if not sep:
            datasets = [self.dataset(binding.dataset_id)]
        elif recipe_id in self.recipes:
            recipe = self.recipes[recipe_id]
            behind, dataset_ids = steps_behind(recipe, step_id)
            steps = [self.step(recipe, s) for s in behind]
            datasets = [self.dataset(d) for d in dataset_ids]
        return DataTraceBinding(
            binding_id=binding.id, statement=described["statement"], attribute=binding.attribute,
            data=described["dataset"], column=binding.column, units=binding.units,
            column_present=described["column_present"], accepted=bool(standing),
            accepted_by=[f"{s.author.name} ({s.role})" for s in standing], steps=steps, datasets=datasets)

    def trace(self, factor_id: str) -> FactorTrace:
        chains = [self.binding(b) for b in self.bindings if b.factor_id == factor_id]
        return FactorTrace(factor_id=factor_id, factor=self.labels.get(factor_id, factor_id),
                           rests_on="data" if chains else "judgement", bindings=chains,
                           concerns=[c for chain in chains for c in concerns(chain)])


def concerns(chain: DataTraceBinding) -> list[str]:
    """What in one chain a reader should know before relying on it, in words: the binding not accepted or
    its data gone, and each step unreviewed, untested, never run, or whose latest run failed (a check that
    didn't hold named), and each dataset unchecked or gone."""
    of = chain.statement
    said: list[str] = []
    if chain.data is None:
        said.append(f"{of}: its data is no longer there")
    elif chain.column_present is False:
        said.append(f"{of}: the data no longer has column {chain.column}")
    if not chain.accepted:
        said.append(f"{of}: not accepted (no sign-off about the binding stands)")
    for s in chain.steps:
        step = f"step {s.recipe}/{s.name}"
        if not s.reviewed:
            said.append(f"{step} is unreviewed")
        if not s.tests:
            said.append(f"{step} is untested")
        else:
            said += [f"{step}: test \"{t.statement}\" {t.words}" for t in s.tests if t.state != "passed"]
        run = s.latest_run
        if run is None:
            said.append(f"{step} has never run")
        elif run.failed_checks:
            said.append(f"{step}: its latest run failed {'checks' if len(run.failed_checks) > 1 else 'check'} "
                        f"{', '.join(run.failed_checks)}")
        elif not run.succeeded:
            said.append(f"{step}: its latest run failed ({run.error or 'no reason recorded'})")
    for d in chain.datasets:
        if d.name is None:
            said.append(f"dataset {d.id} is no longer registered")
        elif not d.checked:
            said.append(f"dataset {d.name} is unchecked")
    return said


def _factor_id(paths: ProjectPaths, factor: str) -> str:
    from latris.operations._resolve import ResolveError, resolve_entity
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    try:
        return resolve_entity((factor or "").strip(), load_model(Substrate, paths.conceptual_yaml).entities).id
    except ResolveError as exc:
        raise ResolveError(f"a trace is of a factor of the model, and {factor!r} isn't one: {exc}") from exc


def trace(factor: str, *, root: Path | None = None) -> FactorTrace:
    """The trace of one factor, by its label or ID: what it rests on, each binding's chain back to its
    datasets, and the concerns. A factor with no binding rests on judgement alone, and its trace says so."""
    from latris.repo.project import require_project

    paths = require_project(root)
    return _Project(paths).trace(_factor_id(paths, factor))


def traces(paths: ProjectPaths) -> list[FactorTrace]:
    """The trace of every factor of the model map, in the model's order: the report's data section, and what
    an app draws it from. Empty when nothing is bound, since then every factor rests on judgement alone."""
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    project = _Project(paths)
    if not project.bindings:
        return []
    return [project.trace(e.id) for e in load_model(Substrate, paths.conceptual_yaml).entities]
