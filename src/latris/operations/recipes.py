"""Recipes and the runner, for tables and grids (docs/engineering/DATA.md → "The recipe", "Running a recipe").

The runner doesn't tell one kind of data from another: for each input and each output it asks the kind
(``operations/data_kinds.py``, which has a place for each). What follows says what the kinds there are do.

A recipe (``data/recipes/<name>.yaml``) wires steps into a graph; a step is a plain Python function in a
file under ``data/steps/``. This module reads recipes, says whether one's wiring fits its functions
(``check``), and runs one (``run``): the steps an output needs, in dependency order, each handed its inputs
as pandas tables, its output stored as Parquet in the data store (``repo/store.py``) and a ``StepRun``
appended to ``data/runs.jsonl``.

**Grids.** A dataset of kind ``grid`` reaches a step as an ``xarray.Dataset``, lazily (``operations/_grids.py``),
and a step that returns a ``Dataset`` or a named ``DataArray`` made a grid: stored as Zarr, a tree in the
store, under the grid's own fingerprint (``operations/_grid_identity.py``). A grid that is still lazy
(dask-backed) when the step returns it is computed only when it is for something: the step is an output of
the recipe, is marked ``keep``, lists checks, or is the draft being tried. Otherwise it is handed on as it
is, its record says ``lazy`` and has no fingerprint or statistics, and a step that reads it records the
fingerprint of the run that made it. Such a step has nothing stored to reuse: when its fingerprint matches an
earlier run's it isn't run, unless a step that reads it has to run, and then it is called again without a
new record.

**The function's signature is the contract.** Its ordinary parameters are data inputs and its keyword-only
parameters are settings::

    def lag(table, *, column, periods=1): ...

``check`` reads a signature from the file's text and imports nothing, so it is safe where a project's code
must not run (a server). ``run`` imports the files, and holds each loaded function to the same wiring.

**A step asks for a large table lazily in the same place**, by annotating the data input as a pyarrow
dataset::

    def one_year(table: pyarrow.dataset.Dataset, *, year): ...

It is then handed a scan over the input's Parquet object in the store, and only the columns and row groups
its selections and filters need are read (``_asked``, ``data_kinds.TableKind``); for a registered dataset
that object is the Parquet copy of its table made when it was registered (``_asks`` says which sources a
step asks for lazily, so that only such a step has the copy fetched). An input with any other annotation,
or none, is a pandas table. What a run records is the same either way.

**Checks.** A step lists conditions held on every run's output (DATA.md → "Checks and tests"): built-in
ones by name (``operations/step_checks.py``) or a function under ``data/steps/`` that takes the output and
returns a list of problems. Each run records every check's result. A check that fails marks the output as
failed: the run stops there, the record says which checks and why, and nothing reads the output.

**Observed reads, and the read rule.** While a step's function runs the runner listens to Python's audit
events (``operations/_observe.py``) and records what it saw the step open, start or connect to beyond what it
was handed; a step that opens a file to read, connects or starts a process is stopped there, and its run
fails saying what to do instead (#395). Evidence, not a guarantee: DATA.md → "What a step read: observed, not
guaranteed" says what isn't seen, and so isn't stopped.

**What ran, and reuse.** Before a step runs, the runner works out its fingerprint: its data, settings,
code and environment (``operations/step_identity.py``; DATA.md → "What ran: four identities"). When an
earlier successful run of the same step has the same fingerprint and its output is still in the store,
unchanged, that output is reused: nothing runs and nothing is appended, and the run says the step was
reused. ``fresh`` runs every step regardless.

A recipe's datasets are read from the store through the one loader (``operations/data_access.py``). A recipe
is built by command, a change at a time, in ``operations/recipe_edit.py``; ``create_recipe`` writes a whole
one at once, for tests.
"""

from __future__ import annotations

import ast
import contextlib
import functools
import hashlib
import importlib.util
import inspect
import sys
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from latris.operations import (
    _actor,
    _observe,
    data_kinds,
    data_remote,
    pending_code,
    step_charts,
    step_checks,
    step_identity,
)
from latris.operations.commit import auto_commit
from latris.operations.data_kinds import (  # noqa: F401 - the names other modules read here
    ROW_GROUP_ROWS,
    _dataset_file,
    _dataset_table,
    _from_store,
    _scan,
    _to_store,
    summarise,
)
from latris.operations.data_kinds import Running as _Running
from latris.operations.errors import NotFoundError
from latris.repo import git, store
from latris.repo.layout import ProjectPaths, contained_path
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_jsonl_append, dump_model, iter_jsonl, load_model
from latris.schema import new_id
from latris.schema.common import default_provenance, now_utc
from latris.schema.recipes import (
    ChartRun,
    CheckResult,
    Observation,
    Recipe,
    Step,
    StepCheck,
    StepRun,
    valid_name,
)

if TYPE_CHECKING:
    import pandas as pd

# What a refusal is about; each ``Problem`` has one.
PROBLEM_KINDS = (
    "duplicate_step",  # a step name is used twice
    "ambiguous_name",  # a step and a dataset share a name
    "unknown_name",  # an input, an output or a dataset refers to nothing
    "cycle",  # the steps form a cycle
    "no_outputs",  # the recipe keeps nothing
    "step_file",  # the step's file or function can't be read
    "unknown_parameter",  # an input or a setting names no parameter of the function
    "wrong_kind",  # an input names a setting, or a setting a data input
    "missing_parameter",  # a required parameter is given nothing
    "check",  # a check the step lists can't run as written: its settings, or its function
    "chart",  # the step's own chart can't be called as written: its file, its function or its signature
)


@dataclass(frozen=True)
class Problem:
    """One reason a recipe is refused: which step (None: the recipe itself), its kind (one of
    ``PROBLEM_KINDS``) and, in words, what is wrong and what to change."""

    step: str | None
    kind: str
    message: str


class RecipeError(ValueError):
    """A recipe was refused before anything ran. ``problems`` says why, one per reason."""

    def __init__(self, recipe: str, problems: Sequence[Problem]) -> None:
        self.recipe = recipe
        self.problems = list(problems)
        lines = "".join(f"\n  - {p.message}" for p in self.problems)
        super().__init__(f"recipe {recipe!r} can't run:{lines}")


@dataclass(frozen=True)
class RunOutcome:
    """What a run did: the record of each step it needed, in order (the last one failed when ``succeeded``
    is False), and the fingerprint of each output. ``reused`` names the steps whose stored output was
    reused: their record is the earlier run's, and nothing was appended for them. ``fetched`` names the
    stored objects that weren't on this machine and came from the remote, for a step that read one or
    was reused. ``charts`` are the drawings of the steps' own charts this run recorded, and ``charts_reused``
    names the steps whose stored figure was reused (``operations/step_charts.py``)."""

    recipe: Recipe
    runs: list[StepRun]
    outputs: dict[str, str]
    reused: list[str] = field(default_factory=list)
    fetched: list[str] = field(default_factory=list)
    charts: list[ChartRun] = field(default_factory=list)
    charts_reused: list[str] = field(default_factory=list)

    @property
    def succeeded(self) -> bool:
        return all(r.succeeded for r in self.runs)


# ── Reading and writing recipes ────────────────────────────────────────────────────────────────────────


def list_recipes(root: Path | None = None) -> list[Recipe]:
    """Every recipe in the project, by name."""
    paths = require_project(root)
    if not paths.data_recipes_dir.is_dir():
        return []
    recipes = [load_model(Recipe, file) for file in sorted(paths.data_recipes_dir.glob("*.yaml"))]
    return sorted(recipes, key=lambda r: r.name.lower())


def get_recipe(query: str, root: Path | None = None) -> Recipe:
    """A recipe by its name or its ID."""
    recipes = list_recipes(root)
    for match in (lambda r: r.id == query, lambda r: r.name == query, lambda r: r.name.lower() == query.lower()):
        found = [r for r in recipes if match(r)]
        if found:
            return found[0]
    names = ", ".join(r.name for r in recipes) or "none yet"
    raise NotFoundError(f"no recipe {query!r} (recipes: {names})")


def create_recipe(
    name: str,
    *,
    steps: Sequence[Mapping[str, Any]],
    datasets: Mapping[str, str] | None = None,
    outputs: Sequence[str] = (),
    root: Path | None = None,
) -> tuple[Recipe, str]:
    """Write a new recipe and commit it with the step files it names.

    ``datasets`` gives each dataset a local name: ``{"survey": "<a registered dataset's name or ID>"}``.
    Each step is its fields without an ID (``name``, ``run``, and any of ``inputs``, ``params``, ``key``,
    ``keep``, ``checks``, ``rationale``); it gets one here, and the origin of whoever is writing. The wiring isn't
    held to the functions here: ``check`` says whether it fits, and ``run`` refuses it when it doesn't.
    """
    from latris.operations import datasets as dataset_ops

    paths = require_project(root)
    valid_name(name, "recipe")
    target = paths.data_recipe(name)
    if target.exists() or any(r.name.lower() == name.lower() for r in list_recipes(paths.root)):
        raise ValueError(f"a recipe named {name!r} already exists")
    recipe = Recipe(
        id=new_id("recipe"),
        name=name,
        datasets={local: dataset_ops.get_dataset(query, root=paths.root).id
                  for local, query in (datasets or {}).items()},
        steps=[Step(id=new_id("step"), **{**default_provenance(), **dict(step)}) for step in steps],
        outputs=list(outputs),
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    dump_model(recipe, target)
    files = {paths.data_dir / step.file for step in recipe.steps}
    files |= {paths.data_dir / check.file for step in recipe.steps for check in step.checks if check.file}
    sha = auto_commit(
        paths.root,
        subject=f"Add recipe: {name}",
        body=f"id: {recipe.id}\nsteps: {', '.join(s.name for s in recipe.steps) or '(none)'}",
        paths=[target, *sorted(f for f in files if f.is_file())],
    )
    return recipe, sha


# ── The graph ──────────────────────────────────────────────────────────────────────────────────────────


def reads(recipe: Recipe, step: Step) -> list[str]:
    """The steps of *recipe* that *step* reads, by name, once each, in the order its inputs name them."""
    names = {s.name for s in recipe.steps}
    return list(dict.fromkeys(src for src in step.inputs.values() if src in names))


def ordered(recipe: Recipe) -> list[Step] | None:
    """The recipe's steps with each after everything it reads, otherwise as the file lists them; None when
    they form a cycle."""
    by_name = {s.name: s for s in recipe.steps}
    done: dict[str, Step] = {}
    waiting = list(by_name.values())
    while waiting:
        ready = [s for s in waiting if all(r in done for r in reads(recipe, s))]
        if not ready:
            return None
        done[ready[0].name] = ready[0]
        waiting.remove(ready[0])
    return list(done.values())


def _cycle(recipe: Recipe) -> list[str]:
    """The names of the steps no order can place: each reads, directly or through others, a step that reads it."""
    by_name = {s.name: s for s in recipe.steps}
    placed: set[str] = set()
    changed = True
    while changed:
        changed = False
        for step in by_name.values():
            if step.name not in placed and all(r in placed for r in reads(recipe, step)):
                placed.add(step.name)
                changed = True
    stuck = [n for n in by_name if n not in placed]
    # Of those, the ones on a cycle (a step downstream of a cycle is stuck too, and isn't the thing to change).
    return [n for n in stuck if n in _upstream(recipe, n, by_name)] or stuck


def _upstream(recipe: Recipe, name: str, by_name: Mapping[str, Step]) -> set[str]:
    """Every step *name* reads, directly or through others (itself included when it is on a cycle)."""
    seen: set[str] = set()
    todo = reads(recipe, by_name[name])
    while todo:
        current = todo.pop()
        if current not in seen:
            seen.add(current)
            todo.extend(reads(recipe, by_name[current]))
    return seen


def needed(recipe: Recipe, outputs: Iterable[str]) -> list[Step]:
    """The steps *outputs* need, themselves included, in running order. The recipe must have passed ``check``."""
    by_name = {s.name: s for s in recipe.steps}
    wanted: set[str] = set()
    for name in outputs:
        wanted |= {name} | _upstream(recipe, name, by_name)
    return [s for s in ordered(recipe) or [] if s.name in wanted]


# ── The contract: a function's signature ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Contract:
    """What a step's function takes: its data inputs (ordinary parameters) and its settings (keyword-only
    parameters), each with whether it must be given."""

    data: dict[str, bool] = field(default_factory=dict)  # name → required
    settings: dict[str, bool] = field(default_factory=dict)
    positional_only: tuple[str, ...] = ()


def _contract_from_text(node: ast.FunctionDef) -> Contract:
    args = node.args
    ordinary = [*args.posonlyargs, *args.args]
    optional_from = len(ordinary) - len(args.defaults)
    return Contract(
        data={a.arg: i < optional_from for i, a in enumerate(ordinary)},
        settings={a.arg: default is None for a, default in zip(args.kwonlyargs, args.kw_defaults, strict=True)},
        positional_only=tuple(a.arg for a in args.posonlyargs),
    )


def _contract_of(function: Callable[..., Any]) -> Contract:
    data: dict[str, bool] = {}
    settings: dict[str, bool] = {}
    positional_only: list[str] = []
    for p in inspect.signature(function).parameters.values():
        required = p.default is inspect.Parameter.empty
        if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD):
            data[p.name] = required
            if p.kind is p.POSITIONAL_ONLY:
                positional_only.append(p.name)
        elif p.kind is p.KEYWORD_ONLY:
            settings[p.name] = required
    return Contract(data=data, settings=settings, positional_only=tuple(positional_only))


def _step_file(paths: ProjectPaths, step: Step) -> Path:
    """The step's file, which must be under ``data/steps/``: a recipe is a committed file a collaborator
    can push, and must not name code anywhere else."""
    try:
        return contained_path(paths.data_steps_dir, paths.data_dir / step.file)
    except ValueError:
        raise ValueError(
            f"step {step.name!r}: {step.file} isn't under data/steps/; move the file there and write "
            f"run as 'steps/<file>.py:{step.function}'"
        ) from None


def _read_contract(paths: ProjectPaths, step: Step) -> Contract:
    """The contract of the step's function, read from its file's text. ``ValueError`` says what to change."""
    file = _step_file(paths, step)
    if not pending_code.is_file(file):
        raise ValueError(f"step {step.name!r}: there is no file data/{step.file}; write the step there, "
                         "or correct its run")
    try:  # the text sent with a try stands in for the file until the draft is kept (``pending_code``)
        tree = ast.parse(pending_code.read_text(file), filename=str(file))
    except (SyntaxError, UnicodeDecodeError) as exc:
        where = f" (line {exc.lineno})" if isinstance(exc, SyntaxError) and exc.lineno else ""
        raise ValueError(f"step {step.name!r}: data/{step.file} isn't valid Python{where}: "
                         f"{getattr(exc, 'msg', None) or exc}") from None
    found = [n for n in tree.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name == step.function]
    if not found:
        written = ", ".join(n.name for n in tree.body if isinstance(n, ast.FunctionDef)) or "none"
        raise ValueError(
            f"step {step.name!r}: data/{step.file} defines no function {step.function} (it defines: {written}); "
            "a step is a function written in its file with def"
        )
    if isinstance(found[-1], ast.AsyncFunctionDef):
        raise ValueError(f"step {step.name!r}: {step.function} in data/{step.file} is async; a step is a "
                         "plain function (def, not async def)")
    return _contract_from_text(found[-1])


def _listed(names: Iterable[str]) -> str:
    return ", ".join(names) or "none"


def _wiring(step: Step, contract: Contract) -> list[Problem]:
    """Where the step's inputs and settings don't fit its function."""
    where = f"{step.function}() in data/{step.file}"
    out: list[Problem] = []

    def add(kind: str, message: str) -> None:
        out.append(Problem(step.name, kind, f"step {step.name!r}: {message}"))

    for name in step.inputs:
        if name in contract.settings:
            add("wrong_kind", f"input {name!r} is a setting of {where} (a keyword-only parameter); move it to "
                              "params, or make it an ordinary parameter")
        elif name not in contract.data:
            add("unknown_parameter", f"input {name!r} names no parameter of {where}; its data inputs are: "
                                     f"{_listed(contract.data)}")
    for name in step.params:
        if name in contract.data:
            add("wrong_kind", f"setting {name!r} is a data input of {where} (an ordinary parameter); wire it "
                              "under inputs, or make it keyword-only (after a * in the signature)")
        elif name not in contract.settings:
            add("unknown_parameter", f"setting {name!r} names no parameter of {where}; its settings are: "
                                     f"{_listed(contract.settings)}")
    for name, required in contract.data.items():
        if required and name not in step.inputs:
            add("missing_parameter", f"{where} needs data for {name!r}; add it under inputs (a dataset's name "
                                     "or a step's), or give the parameter a default")
    for name, required in contract.settings.items():
        if required and name not in step.params:
            add("missing_parameter", f"{where} needs the setting {name!r}; add it under params, or give the "
                                     "parameter a default")
    given = [name in step.inputs for name in contract.positional_only]
    if any(later and not earlier for earlier, later in zip(given, given[1:], strict=False)):
        add("missing_parameter", f"the positional-only parameters of {where} can't be skipped: give each one "
                                 "before the last that has an input")
    return out


# ── A step's checks ────────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class _CheckCode:
    """A function check, seen as the code of a step is: the file and the function to read or load, under
    the step's name."""

    name: str
    run: str
    file: str
    function: str


def _check_code(step: Step, check: StepCheck) -> _CheckCode:
    assert check.run is not None and check.file is not None and check.function is not None
    return _CheckCode(name=step.name, run=check.run, file=check.file, function=check.function)


def _check_wiring(step: Step, check: StepCheck, contract: Contract) -> list[str]:
    """Where a function check's settings don't fit its function, which takes the output as its one ordinary
    parameter and its settings as keyword-only ones."""
    where = f"{check.function}() in data/{check.file}"
    out: list[str] = []
    if len(contract.data) != 1:
        out.append(f"{where} must take the step's output as its one ordinary parameter (it takes: "
                   f"{_listed(contract.data)}); settings are keyword-only, after a *")
    for name in check.params:
        if name not in contract.settings:
            out.append(f"setting {name!r} names no keyword-only parameter of {where}; its settings are: "
                       f"{_listed(contract.settings)}")
    for name, required in contract.settings.items():
        if required and name not in check.params:
            out.append(f"{where} needs the setting {name!r}; add it under the check's params, or give the "
                       "parameter a default")
    return out


def _check_problems(step: Step, paths: ProjectPaths) -> list[Problem]:
    """Each check of *step* that can't run as written, read without importing anything."""
    out: list[Problem] = []
    for check in step.checks:
        if check.check is not None:
            wrong = [f"step {step.name!r}: check {check.check!r} {w}"
                     for w in step_checks.settings_problems(check, step)]
        else:
            try:
                contract = _read_contract(paths, _check_code(step, check))  # type: ignore[arg-type]
            except ValueError as exc:
                wrong = [str(exc).replace(f"step {step.name!r}: ", f"step {step.name!r}: check {check.run!r}: ", 1)]
            else:
                wrong = [f"step {step.name!r}: check {check.run!r}: {w}" for w in _check_wiring(step, check, contract)]
        out.extend(Problem(step.name, "check", message) for message in wrong)
    return out


def _run_checks(
    step: Step, table: pd.DataFrame, inputs: Mapping[str, step_checks.InputFacts],
    functions: Mapping[str, Callable[..., Any]], kind: data_kinds.Kind = data_kinds.TABLE,
) -> list[CheckResult]:
    """The result of each check *step* lists, on its output *table* (of *kind*; a built-in check holds a
    table to something, and another kind says why it can't be held to one). A function check is handed a
    copy, so it can't change what is stored; one that raises, or returns something other than a list of
    problems in words, has failed and says so."""
    results: list[CheckResult] = []
    for check in step.checks:
        refused = kind.refuses(check) if check.check is not None else None
        if refused is not None:
            problems = [refused]
        elif check.check is not None:
            problems = step_checks.run_built_in(check, table, inputs, step)
        else:
            try:
                found = functions[str(check.run)](table.copy(deep=True), **check.params)
            except Exception as exc:  # noqa: BLE001 - whatever a project's check raises is its failure
                problems = [f"the check raised {type(exc).__name__}: {exc}"]
            else:
                if isinstance(found, list) and all(isinstance(item, str) for item in found):
                    problems = list(found)
                else:
                    what = ("nothing" if found is None else "a list that isn't all text" if isinstance(found, list)
                            else f"a {type(found).__name__}")
                    problems = [f"the check returned {what}, not a list of problems in words (an empty list "
                                "when it holds)"]
        results.append(CheckResult(check=check.name, params=dict(check.params), passed=not problems,
                                   problems=problems))
    return results


# ── Check ──────────────────────────────────────────────────────────────────────────────────────────────


def check(query: str, root: Path | None = None) -> tuple[Recipe, list[Problem]]:
    """Whether the recipe can run: its problems, none when it can. Runs nothing and imports no step's file."""
    paths = require_project(root)
    recipe = get_recipe(query, paths.root)
    return recipe, problems_of(recipe, paths)


def problems_of(recipe: Recipe, paths: ProjectPaths, contracts: Mapping[str, Contract] | None = None) -> list[Problem]:
    """Every reason *recipe* is refused. ``contracts`` (by step name) stands in for reading each step's file."""
    out = _name_problems(recipe, paths)
    twice = {p.step for p in out if p.kind == "duplicate_step"}
    for step in recipe.steps:
        if step.name in twice and step is not next(s for s in recipe.steps if s.name == step.name):
            continue  # said once, on the name
        out.extend(_step_problems(recipe, step, paths, contracts))
    out.extend(_shadowing(paths))
    if not twice:
        stuck = _cycle(recipe) if ordered(recipe) is None else []
        if stuck:
            out.append(Problem(None, "cycle", f"steps {_listed(stuck)} form a cycle: each reads, directly or "
                                              "through the others, its own output; change one's inputs"))
    return out


def _shadowing(paths: ProjectPaths) -> list[Problem]:
    """Files under ``data/steps/`` named like a module Python already has here.

    While a recipe runs, ``data/steps/`` is importable so that a step's file can import a helper beside it.
    A helper named like a module that is installed or already loaded can't be told from it: the step would
    get the other module, or other code would get the helper. Neither is run; the file is renamed."""
    steps_dir = paths.data_steps_dir.resolve()
    # What an import could name there: a file, or a folder holding Python files at any depth (a folder
    # needs no __init__.py to be imported); and a file sent with a try, which isn't written yet.
    names = {Path(p.relative_to(steps_dir).parts[0]).stem for p in pending_code.under(steps_dir)}
    if steps_dir.is_dir():
        names |= {p.stem for p in steps_dir.glob("*.py")}
        names |= {p.relative_to(steps_dir).parts[0] for p in steps_dir.glob("*/**/*.py")}
    return [
        Problem(None, "step_file", f"data/steps/ has a file or folder named {name}, the name of a module Python "
                                   "already has here: an import of it couldn't tell the two apart; rename it "
                                   "(and what imports it)")
        for name in sorted(names) if name.isidentifier() and _known_elsewhere(name, steps_dir)
    ]


def _known_elsewhere(name: str, steps_dir: Path) -> bool:
    """Whether Python already has a module called *name*, or one inside it, that isn't under *steps_dir*:
    loaded already, or findable where modules are installed."""
    def elsewhere(module: Any) -> bool:
        places = [getattr(module, "__file__", None), *(getattr(module, "__path__", None) or [])]
        return not any(place and Path(place).resolve().is_relative_to(steps_dir) for place in places)

    loaded = [module for key, module in list(sys.modules.items()) if key == name or key.startswith(f"{name}.")]
    if loaded:
        return any(elsewhere(module) for module in loaded)
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError):
        return False
    if spec is None:
        return False
    places = [spec.origin, *(spec.submodule_search_locations or [])]
    return not any(place and Path(place).resolve().is_relative_to(steps_dir) for place in places)


def _name_problems(recipe: Recipe, paths: ProjectPaths) -> list[Problem]:
    from latris.operations import datasets as dataset_ops

    out: list[Problem] = []
    names = [s.name for s in recipe.steps]
    for name in dict.fromkeys(n for n in names if names.count(n) > 1):
        out.append(Problem(name, "duplicate_step", f"step name {name!r} is used {names.count(name)} times; "
                                                   "give each step its own name (one function can serve several)"))
    for name in dict.fromkeys(n for n in names if n in recipe.datasets):
        out.append(Problem(name, "ambiguous_name", f"{name!r} names both a step and a dataset; rename one, "
                                                   "so an input that says it means one thing"))
    registered = {d.id for d in dataset_ops.list_datasets(paths.root)}
    for local, dataset_id in recipe.datasets.items():
        if dataset_id not in registered:
            out.append(Problem(None, "unknown_name", f"dataset {local!r} is {dataset_id}, which isn't registered "
                                                     "in this project; register it (latris data add) or correct it"))
    for name in recipe.outputs:
        if name not in names:
            out.append(Problem(None, "unknown_name", f"output {name!r} is no step of the recipe (steps: "
                                                     f"{_listed(dict.fromkeys(names))}); correct it or take it out"))
    if not recipe.outputs:
        out.append(Problem(None, "no_outputs", "the recipe names no outputs, so a run would keep nothing; "
                                               "list under outputs the steps whose results it is for"))
    return out


def _step_problems(
    recipe: Recipe, step: Step, paths: ProjectPaths, contracts: Mapping[str, Contract] | None,
) -> list[Problem]:
    out: list[Problem] = []
    known = {*recipe.datasets, *(s.name for s in recipe.steps)}
    for argument, source in step.inputs.items():
        if source not in known:
            out.append(Problem(step.name, "unknown_name",
                               f"step {step.name!r}: input {argument!r} reads {source!r}, which is neither a "
                               f"dataset of the recipe ({_listed(recipe.datasets)}) nor one of its steps"))
    try:
        contract = contracts[step.name] if contracts is not None else _read_contract(paths, step)
    except ValueError as exc:
        return [*out, Problem(step.name, "step_file", str(exc)), *_check_problems(step, paths),
                *_chart_problems(step, paths)]
    return [*out, *_wiring(step, contract), *_check_problems(step, paths), *_chart_problems(step, paths)]


def _chart_problems(step: Step, paths: ProjectPaths) -> list[Problem]:
    """Where the step's own chart can't be called as written, read without importing anything."""
    return [Problem(step.name, "chart", message) for message in step_charts.problems(step, paths)]


# ── Run ────────────────────────────────────────────────────────────────────────────────────────────────


def _clock() -> float:
    return time.perf_counter()


@contextlib.contextmanager
def _step_code(paths: ProjectPaths) -> Iterator[Callable[[Step], Callable[..., Any]]]:
    """Load step functions from their files by path, the project not being installed.

    Inside, ``data/steps/`` is importable, so a step's file can import a helper beside it. Afterwards the
    modules loaded from there are forgotten: the next run reads the files as they are then. No bytecode is
    written into the project."""
    steps_dir = str(paths.data_steps_dir.resolve())
    before = set(sys.modules)
    wrote_bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    sys.path.insert(0, steps_dir)
    loaded: dict[Path, Any] = {}

    def load(step: Step) -> Callable[..., Any]:
        file = _step_file(paths, step).resolve()
        if file not in loaded:
            name = "latris_step_" + hashlib.sha256(str(file).encode("utf-8")).hexdigest()[:16]
            spec = importlib.util.spec_from_file_location(name, file)
            if spec is None or spec.loader is None:  # pragma: no cover - a .py file always has a loader
                raise ImportError(f"can't load {file}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            loaded[file] = module
        function = getattr(loaded[file], step.function, None)
        if not callable(function):
            raise ImportError(f"data/{step.file} has no function {step.function} once loaded")
        return function

    try:
        yield load
    finally:
        with contextlib.suppress(ValueError):
            sys.path.remove(steps_dir)
        sys.dont_write_bytecode = wrote_bytecode
        for name in set(sys.modules) - before:
            module = sys.modules[name]
            # A folder with no __init__.py has no file of its own: its place is its path.
            places = [getattr(module, "__file__", None), *(getattr(module, "__path__", None) or [])]
            if name.startswith("latris_step_") or any(p and str(p).startswith(steps_dir) for p in places):
                del sys.modules[name]


def _load_functions(
    recipe: Recipe, steps: Sequence[Step], load: Callable[[Step], Callable[..., Any]], paths: ProjectPaths,
) -> tuple[dict[str, Callable[..., Any]], dict[str, dict[str, Callable[..., Any]]]]:
    """Each step's function, and each step's function checks (by the check's ``run``), loaded; refuses the
    recipe when a file can't be loaded, or a loaded function takes something other than its file's text
    says (a decorator changed it)."""
    functions: dict[str, Callable[..., Any]] = {}
    checks: dict[str, dict[str, Callable[..., Any]]] = {}
    problems: list[Problem] = []
    for step in steps:
        try:
            functions[step.name] = load(step)
        except Exception as exc:  # noqa: BLE001 - whatever a project's file raises while loading
            problems.append(Problem(step.name, "step_file", f"step {step.name!r}: data/{step.file} couldn't be "
                                                            f"loaded ({type(exc).__name__}: {exc})"))
        else:
            problems.extend(_wiring(step, _contract_of(functions[step.name])))
        checks[step.name] = {}
        for check in step.checks:
            if check.run is None:
                continue
            try:
                loaded = load(_check_code(step, check))  # type: ignore[arg-type]
            except Exception as exc:  # noqa: BLE001 - as above
                problems.append(Problem(step.name, "check", f"step {step.name!r}: check {check.run!r}: "
                                                            f"data/{check.file} couldn't be loaded "
                                                            f"({type(exc).__name__}: {exc})"))
                continue
            checks[step.name][check.run] = loaded
            problems.extend(Problem(step.name, "check", f"step {step.name!r}: check {check.run!r}: {wrong}")
                            for wrong in _check_wiring(step, check, _contract_of(loaded)))
    if problems:
        raise RecipeError(recipe.name, problems)
    return functions, checks


def _asked(function: Callable[..., Any]) -> dict[str, Any]:
    """How *function* asks for each of its data inputs: the annotation on the parameter, which the input's
    kind reads (``data_kinds``: a table annotated as a pyarrow dataset, ``LAZY_ANNOTATION``, is handed
    lazily), whatever name the file imported it under. None for a parameter with no annotation.

    An annotation written as text (``from __future__ import annotations``, in quotes, or both) is read in
    the file's own names; one that names nothing there (an import under ``TYPE_CHECKING``) is given as the
    text it was written as."""
    try:
        written = dict(inspect.get_annotations(function))
    except Exception:  # noqa: BLE001 - an annotation that can't be evaluated asks for nothing
        return {}
    names = dict(getattr(function, "__globals__", {}))
    return {name: _resolved(written.get(name), names) for name in _contract_of(function).data}


def _resolved(annotation: Any, names: dict[str, Any]) -> Any:
    """What *annotation* stands for: text is read in *names* until it is text no longer (a quoted
    annotation in a file with postponed annotations is text twice over)."""
    for _ in range(4):  # as written, postponed, quoted, and one to spare; never a loop on text naming itself
        if not isinstance(annotation, str):
            return annotation
        text = annotation.strip()
        try:
            annotation = eval(text, dict(names))  # noqa: S307 - the step's own code, which is about to run
        except Exception:  # noqa: BLE001 - names nothing in the file
            return text
    return None


def _facts(running: _Running, step: Step, handed: Mapping[str, Any],
           asked: Mapping[str, Any]) -> dict[str, step_checks.InputFacts]:
    """What the step's checks compare its output with: each input's facts, before the step has it, as its
    kind gives them (``Kind.facts``)."""
    if not step.checks:
        return {}
    compared = step_checks.compared(step)
    out: dict[str, step_checks.InputFacts] = {}
    for argument, thing in handed.items():
        facts = running.kind_of(step.inputs[argument]).facts(thing, asked.get(argument), argument in compared)
        if facts is not None:
            out[argument] = facts
    return out


def _call(function: Callable[..., Any], step: Step, tables: Mapping[str, Any]) -> Any:
    positional = [n for n, p in inspect.signature(function).parameters.items() if p.kind is p.POSITIONAL_ONLY]
    args = [tables[n] for n in positional if n in tables]
    kwargs = {n: t for n, t in tables.items() if n not in positional}
    return function(*args, **kwargs, **step.params)


def _earlier_runs(paths: ProjectPaths) -> dict[tuple[str, str, str], StepRun]:
    """Each step's newest successful run by its fingerprint, under the name it ran as: what a run may
    reuse. A step renamed since runs again, so a reused record always names the step as it is now."""
    out: dict[tuple[str, str, str], StepRun] = {}
    for record in iter_jsonl(StepRun, paths.data_runs_jsonl):
        if record.succeeded and record.fingerprint is not None:
            out[(record.step_id, record.step, record.fingerprint)] = record
    return out


def _code_and_environment(running: _Running, step: Step) -> dict[str, Any]:
    """The parts of a step's identity that don't depend on its inputs: its code, the environment and the
    rules. Recorded for every run, even one whose inputs can't be read."""
    entry = [_step_file(running.paths, step)]
    entry += [_step_file(running.paths, _check_code(step, c)) for c in step.checks if c.run is not None]  # type: ignore[arg-type]
    return {"code": step_identity.code_identity(running.paths, entry, running.commit),
            "environment": running.environment, "rules": step_identity.RULES}


def _identity(running: _Running, step: Step, known: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """What a step's record says it is, before it runs: its inputs' fingerprints, its code, its
    environment, the rules and the fingerprint over them. Raises when an input can't be read."""
    known = dict(known or _code_and_environment(running, step))
    inputs = {argument: _fingerprint_of(running, source) for argument, source in step.inputs.items()}
    return {**known, "inputs": inputs,
            "fingerprint": step_identity.fingerprint(step, inputs, known["code"], running.environment)}


def _asks(running: _Running, step: Step, function: Callable[..., Any]) -> dict[str, Any]:
    """What each of the step's parameters is annotated as (``_asked``), having told the run which of the
    step's sources it asks for lazily: a kind names the stored things an input needs by how it is asked for
    (a dataset's table is scanned from a copy that a step reading it whole has no use for). Called before
    the step's inputs are fingerprinted or fetched."""
    asked = _asked(function)
    running.lazily = {source for argument, source in step.inputs.items()
                      if data_kinds.asks_for_scan(asked.get(argument))}
    return asked


def _fingerprint_of(running: _Running, source: str) -> str:
    """The fingerprint of what *source* gives a step, without reading a stored output to find it."""
    if source in running.made:
        made = running.made[source]
        output = made.fingerprint if made.lazy else made.output  # a lazy output: the run that made it
        if output is None:
            raise ValueError(f"step {source!r} left nothing to read")
        return output
    kind = running.kind_of(source)
    _have(running, kind.dataset_stored(running, source))  # its bytes are here before the kind reads them
    return kind.dataset_fingerprint(running, source)


def _reusable(running: _Running, step: Step, fingerprint: str) -> StepRun | None:
    """The newest earlier run of *step* with this *fingerprint* whose output may be reused: it succeeded,
    and what it stored is in the store, unchanged (as its kind verifies it), fetched from the remote first
    when it isn't here and the remote holds it."""
    if running.fresh:
        return None
    earlier = running.earlier.get((step.id, step.name, fingerprint))
    if earlier is not None and earlier.lazy:
        # Nothing was stored and nothing has to be: the step is called again only if a step that reads it runs.
        return None if running.computes(step) else earlier
    if earlier is None or earlier.stored_as is None or earlier.output is None:
        return None
    try:
        # What isn't here is fetched from the remote, checked as it arrives: reuse still means the output
        # is in the store, unchanged.
        kind = data_kinds.of_record(earlier)
        _have(running, kind.output_stored(earlier))
        kind.verify(running.paths.root, earlier)
    except (OSError, ValueError, store.StoreError):
        # Gone (here and on the remote), changed, of a kind this Latris doesn't know, or the remote can't
        # give it: run the step again.
        return None
    return earlier


class _Stopped(Exception):
    """The step did what a step may not (``_observe.StepStopped``): its record's error is the reason alone."""


def _in_use(running: _Running) -> list[str]:
    """The stored objects the run still reads from, as each kind says (``Kind.in_use``): making room never
    removes one."""
    return [fp for kind in data_kinds.KINDS.values() for fp in kind.in_use(running)]


def _have(running: _Running, needs: Iterable[data_kinds.Stored]) -> list[str]:
    """Have each stored thing in *needs* in the local store before its kind opens it, fetched from the
    project's remote when it isn't here (``data_remote.ensure``: checked as it arrives, a tree with every
    file its manifest names); return the objects they are. Only a run comes here: nothing reached through a
    route makes the server reach a remote (#403).

    One that is neither here nor on the remote is left to whoever reads it, which stops the read as it
    always did, naming what is missing (a dataset with where it came from: ``data_access.MissingDataError``).
    A remote that can't be used, or bytes that arrive changed, stop the step here."""
    root = running.paths.root
    here: list[str] = []
    for need in needs:
        with contextlib.suppress(store.MissingObjectError):
            running.fetched.extend(data_remote.ensure(
                root, () if need.tree else (need.fingerprint,), trees=(need.fingerprint,) if need.tree else (),
                keep=[*here, *_in_use(running)]))
        here.append(need.fingerprint)
        if need.tree:
            with contextlib.suppress(store.StoreError):  # no manifest here: the read says so
                here.extend(f.fingerprint for f in store.tree_files(root, need.fingerprint))
    return here


def _needs(running: _Running, step: Step) -> list[data_kinds.Stored]:
    """The stored things a step reads, as each input's kind names them (``Kind.output_stored``,
    ``Kind.dataset_stored``): the outputs of the earlier steps it takes as inputs and the bytes of the
    datasets it takes. A lazy output an earlier step handed on is still read from what that step read, so
    those are the step's too."""
    by_name = {s.name: s for s in running.recipe.steps}
    out: list[data_kinds.Stored] = []
    seen: set[str] = set()
    todo = list(step.inputs.values())
    while todo:
        source = todo.pop(0)
        if source in seen:
            continue
        seen.add(source)
        record = running.made.get(source)
        if record is not None:
            out.extend(running.kind_of(source).output_stored(record))
            if record.lazy and source in by_name:
                todo.extend(by_name[source].inputs.values())
        elif source in running.recipe.datasets:
            out.extend(running.kind_of(source).dataset_stored(running, source))
    return list(dict.fromkeys(out))


def _own_objects(running: _Running, step: Step) -> tuple[Path, ...]:
    """The files a step may open while it runs: those of its own declared inputs, by their exact paths, as
    each input's kind names them (``Kind.dataset_files``, ``Kind.output_files``). A lazy output an earlier
    step handed on is still read from what that step read, so those files are the step's too. Called once
    the inputs are handed over. Nothing else of the store or the project is."""
    by_name = {s.name: s for s in running.recipe.steps}
    out: list[Path] = []
    seen: set[str] = set()
    todo = list(step.inputs.values())
    while todo:
        source = todo.pop(0)
        if source in seen:
            continue
        seen.add(source)
        record = running.made.get(source)
        if record is not None:
            out.extend(running.kind_of(source).output_files(running, source, record))
            if record.lazy and source in by_name:
                todo.extend(by_name[source].inputs.values())
        elif source in running.recipe.datasets:
            out.extend(running.kind_of(source).dataset_files(running, source))
    return tuple(out)


def _joined(first: Observation | None, second: Observation) -> Observation:
    """What was seen while the step ran and while its lazy output was computed, each thing once."""
    if first is None:
        return second
    seen = list(first.seen) + [s for s in second.seen if s not in first.seen]
    return first.model_copy(update={"seen": seen, "more": first.more + second.more})


def _run_step(
    running: _Running, step: Step, function: Callable[..., Any],
    check_functions: Mapping[str, Callable[..., Any]] | None = None, identity: Mapping[str, Any] | None = None,
    *, append: bool = True,
) -> StepRun:
    """Run one step and append its record (unless the run records nothing), whether it succeeded, raised or
    failed a check. *identity* is what ``_identity`` worked out for it, when the caller has it already.

    The runner listens for what the step reads only while its function runs, and while a lazy output it
    returned is computed as it is written: not while its module and its inputs are loaded, its output put in
    the store or its checks run. A step that opens a file it wasn't handed, connects or starts a process is
    stopped there (DATA.md → "What a step read: observed, not guaranteed"):
    its record's error says what it did and what to do instead, and the run stops."""
    started_at, started = now_utc(), _clock()
    record: dict[str, Any] = {"inputs": {}}
    known = identity or _code_and_environment(running, step)
    record.update(known)
    try:
        asked = _asks(running, step, function)
        if identity is None:  # an input couldn't be read: this raises, and the record says why
            record.update(_identity(running, step, known))
        # Everything in the store the step reads is here before any of it is opened: fetched from the
        # remote when it isn't. Then the store is brought under its limit, if it has one, keeping what
        # this step reads and what the run still has open.
        reads = _have(running, _needs(running, step))
        data_remote.make_room(running.paths.root, keep=[*reads, *_in_use(running)])
        tables: dict[str, Any] = {}
        for argument, source in step.inputs.items():
            tables[argument], record["inputs"][argument] = running.hand(source, asked.get(argument))
        # Taken before the step has its inputs: it may change them.
        facts = _facts(running, step, tables, asked)
        allowed = _own_objects(running, step)

        @contextlib.contextmanager
        def watching(folder: Path) -> Iterator[None]:
            """The same watch again, while a lazy output the step returned is computed: what it reads then is
            added to what the step was seen to read, and what it may not do stops the step. *folder* is the
            empty one it is written into."""
            with _observe.listening(running.paths.root, step=step.name, allowed=allowed,
                                    store=running.paths.root / store.location(), writing=(folder,)) as again:
                try:
                    yield
                except Exception:
                    if again.stopped is None:
                        raise
                finally:
                    record["observed"] = _joined(record.get("observed"), again())
            if again.stopped is not None:
                raise _Stopped(again.stopped)

        with _observe.listening(running.paths.root, step=step.name, allowed=allowed,
                                store=running.paths.root / store.location()) as observed:
            try:
                returned = _call(function, step, tables)
            except Exception:
                if observed.stopped is None:
                    raise
            finally:
                record["observed"] = observed()
        if observed.stopped is not None:  # even when the step caught it and went on
            raise _Stopped(observed.stopped)
        kind = data_kinds.of_returned(returned)
        made = kind.output(running, step, returned, watching)
        record.update(made.fields)
        if step.checks:
            with made.held() as held:
                record["checks"] = _run_checks(step, held, facts, check_functions or {}, kind)
        failed = [c.check for c in record.get("checks", []) if not c.passed]
        if failed:
            record.update(succeeded=False, error=f"{len(failed)} check{'' if len(failed) == 1 else 's'} failed "
                                                 f"on the output: {', '.join(failed)}")
    except _Stopped as exc:
        record.update(succeeded=False, error=str(exc))
    except Exception as exc:  # noqa: BLE001 - whatever a project's step raises is its run's error
        record.update(succeeded=False, error=f"{type(exc).__name__}: {exc}")
    run = StepRun(
        id=new_id("data-run"), step_id=step.id, step=step.name, recipe_id=running.recipe.id,
        recipe=running.recipe.name, recipe_commit=running.commit, params=dict(step.params),
        author=running.author, started_at=started_at, duration_seconds=round(_clock() - started, 3), **record,
    )
    if running.record and append:
        dump_jsonl_append(run, running.paths.data_runs_jsonl)
    return run


def standing_run(recipe: Recipe, step: Step, paths: ProjectPaths) -> StepRun | None:
    """The run of *step* that a run of *recipe* would reuse as the project stands now: the newest successful
    run whose fingerprint is the step's present one (its inputs as they are now, each step before it taken the
    same way, its settings, code and environment). It need not be the step's newest run: a step whose code or
    data went back to what it was is reused from the earlier run, and nothing is appended for it.

    Reads the records and the registrations; it runs and loads no function, fetches nothing, and doesn't
    look whether the output is still in the store. None when the step, or a step before it, would run
    again, and when that can't be told here (a file is missing, a dataset can't be read)."""
    try:
        running = _Running(paths=paths, recipe=recipe, commit="", author=None,
                           environment=step_identity.environment(), earlier=_earlier_runs(paths))
        with running.opened:
            for each in needed(recipe, [step.name]):
                # A dataset's table goes by the fingerprint its registration records, where it records one:
                # the same fingerprint a run gives it, without reading the table.
                running.lazily = set(each.inputs.values())
                inputs: dict[str, str] = {}
                for argument, source in each.inputs.items():
                    if source in running.made:
                        made = running.made[source]
                        output = made.fingerprint if made.lazy else made.output
                        if output is None:
                            return None
                        inputs[argument] = output
                    else:
                        inputs[argument] = running.kind_of(source).dataset_fingerprint(running, source)
                code = _code_and_environment(running, each)["code"]
                fingerprint = step_identity.fingerprint(each, inputs, code, running.environment)
                earlier = running.earlier.get((each.id, each.name, fingerprint))
                if earlier is None:
                    return None
                running.made[each.name] = earlier
        return running.made.get(step.name)
    except Exception:  # noqa: BLE001 - whatever stops the step's identity being read: it can't be told here
        return None


def calling_again(
    running: _Running, functions: Mapping[str, Callable[..., Any]],
    check_functions: Mapping[str, Mapping[str, Callable[..., Any]]],
) -> Callable[[str], StepRun]:
    """How a run gets a lazy grid whose step was reused (nothing of it is stored): the step's function is
    called again, under the same watch, and nothing is recorded for it."""
    by_name = {s.name: s for s in running.recipe.steps}

    def again(name: str) -> StepRun:
        return _run_step(running, by_name[name], functions[name], check_functions.get(name), append=False)

    return again


def _require_table_libraries() -> None:
    missing = [name for name in ("pandas", "pyarrow") if importlib.util.find_spec(name) is None]
    if missing:
        raise ImportError(f"running a recipe needs {' and '.join(missing)}: pip install 'latris[data]'")


def _head(root: Path) -> str:
    try:
        return git.head_sha(root)
    except (git.GitError, OSError):
        return ""


def run(
    query: str, *, output: str | None = None, fresh: bool = False, root: Path | None = None,
) -> tuple[RunOutcome, str | None]:
    """Run a recipe: the steps its outputs need (or the one *output*), in dependency order.

    A step whose fingerprint (its data, settings, code and environment) matches an earlier successful run
    whose output is still in the store is reused: it doesn't run, and nothing is appended for it. *fresh*
    runs every step regardless.

    A recipe whose wiring doesn't fit its functions is refused before anything runs (``RecipeError``).
    Each step is handed its inputs as pandas tables (one it asked for lazily, as a scan over its stored
    object: ``_asked``; a grid as an ``xarray.Dataset``); its output is stored in the data store (a
    table as Parquet, a grid as Zarr; a lazy grid that is for nothing isn't) and
    its ``StepRun`` appended to ``data/runs.jsonl``, with the result of each check the step lists and what
    the runner saw the step read beyond what it was handed. A step that raises, or whose output fails a
    check, stops the run: its record says so, the steps after it don't run, and the steps before it keep
    theirs. The records are committed; the stored tables are outside git.
    """
    paths = require_project(root)
    recipe = get_recipe(query, paths.root)
    problems = problems_of(recipe, paths)
    if problems:
        raise RecipeError(recipe.name, problems)
    _require_table_libraries()
    data_remote.store_limit()  # a limit that can't be read is refused before anything runs
    if output is not None and output not in recipe.outputs:
        raise ValueError(f"{output!r} isn't an output of recipe {recipe.name!r} (outputs: {_listed(recipe.outputs)})")
    steps = needed(recipe, [output] if output is not None else recipe.outputs)
    running = _Running(paths=paths, recipe=recipe, commit=_head(paths.root), author=_actor.author(paths.root),
                       environment=step_identity.environment(), fresh=fresh,
                       earlier={} if fresh else _earlier_runs(paths))
    with _step_code(paths) as load, running.opened:
        functions, check_functions = _load_functions(recipe, steps, load, paths)
        running.again = calling_again(running, functions, check_functions)
        charting = step_charts.Charting(running, load, clock=_clock, have=_have)
        for step in steps:
            try:
                _asks(running, step, functions[step.name])
                identity: dict[str, Any] | None = _identity(running, step)
            except Exception:  # noqa: BLE001 - an input that can't be read: the step's run says why
                identity = None
            earlier = _reusable(running, step, identity["fingerprint"]) if identity else None
            if earlier is not None:
                running.made[step.name] = earlier
                running.reused.append(step.name)
                charting.after(step, earlier, functools.partial(_own_objects, running, step))
                continue
            record = _run_step(running, step, functions[step.name], check_functions[step.name], identity)
            running.made[step.name] = record
            if not record.succeeded:
                break
            charting.after(step, record, functools.partial(_own_objects, running, step))
    data_remote.make_room(paths.root)  # what this run stored counts towards the store's limit
    runs = list(running.made.values())
    drawn = charting.done.drawings
    sha = _commit_run(running, runs, drawn)
    outputs = {r.step: r.output for r in runs if r.succeeded and r.step in recipe.outputs and r.output}
    return RunOutcome(recipe=recipe, runs=runs, outputs=outputs, reused=list(running.reused),
                      fetched=list(running.fetched), charts=drawn, charts_reused=charting.done.reused), sha or None


def _commit_run(running: _Running, runs: list[StepRun], drawn: list[ChartRun]) -> str:
    """Commit what a run appended: the records of the steps that ran, and of the charts drawn. Nothing when
    every step and every chart was reused."""
    paths, recipe = running.paths, running.recipe
    ran = [r for r in runs if r.step not in running.reused]
    if not (ran or drawn):
        return ""
    failed = "" if runs[-1].succeeded else f", stopped at {runs[-1].step}"
    reused = f", {len(running.reused)} reused" if running.reused else ""
    charted = f", {len(drawn)} chart{'' if len(drawn) == 1 else 's'} drawn" if drawn else ""
    return auto_commit(
        paths.root,
        subject=f"Data run: {recipe.name} ({len(ran)} step{'' if len(ran) == 1 else 's'} ran{reused}{charted}{failed})",
        body="\n".join([*(f"{r.step}: {(r.output or data_kinds.of_record(r).not_stored) if r.succeeded else r.error}"
                           for r in ran),
                         *(f"{d.step} (its chart): {d.figure if d.succeeded else d.error}" for d in drawn)]),
        paths=[paths.data_runs_jsonl, *([paths.data_charts_jsonl] if drawn else [])],
    )


def list_runs(*, recipe: str | None = None, root: Path | None = None) -> list[StepRun]:
    """The recorded step runs, oldest first; of one recipe (by name or ID) when given."""
    paths = require_project(root)
    runs = list(iter_jsonl(StepRun, paths.data_runs_jsonl))
    if recipe is None:
        return runs
    wanted = get_recipe(recipe, paths.root).id
    return [r for r in runs if r.recipe_id == wanted]
