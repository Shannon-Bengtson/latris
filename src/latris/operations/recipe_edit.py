"""Building a recipe by command (docs/engineering/DATA.md → "The recipe", "Templates").

Nobody has to write a recipe's YAML by hand: the command line, the chat and an app build one through these
operations. Each reads the recipe, makes one change, holds the result to what ``data recipe check`` holds a
recipe to (``recipes.problems_of``) and writes and commits it only when the check finds nothing wrong: a step
whose wiring doesn't fit its function, a name that refers to nothing or to both a step and a dataset. The one
exception is a recipe that names no outputs yet, which is how every recipe starts.

**Templates** are the starter steps Latris ships (``latris.step_templates``). Using one copies its file into
``data/steps/`` when it isn't there, so the project holds every line it runs. ``step_show`` says where a step's
code came from by comparing its file with the template's text: unmodified, or edited, with the edit.

**Who made it.** A step carries the provenance fields. Changing a step (its settings, inputs, key, rationale
or name, or the name of a step it reads) clears a person's check of it, as changing anything does
(PROVENANCE.md → "One ladder"). One added or changed while an AI agent drives (``ai`` here) is also
``ai-proposed``; a person's keeps its origin. The commit is the person's either way
(CLAUDE.md → "Working principles": no AI-authored commits), with ``Provenance: ai-proposed`` when an agent
made the change.

Nothing here imports or runs a project's step: a step's file is read as text (``recipes.problems_of``), so
every operation has a route. Templates are Latris's own code and are imported to read their signatures.
"""

from __future__ import annotations

import contextlib
import difflib
import importlib
import inspect
import pkgutil
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from latris.operations import pending_code, recipes
from latris.operations._template_settings import Setting, read_settings
from latris.operations.commit import auto_commit
from latris.operations.errors import NotFoundError
from latris.repo.layout import ProjectPaths, contained_path
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_raw_text
from latris.schema import new_id
from latris.schema.common import default_provenance
from latris.schema.recipes import Recipe, Step, valid_name

TEMPLATES_PACKAGE = "latris.step_templates"


# ── Templates ──────────────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Template:
    """A template Latris ships: its name, version, function, data inputs, settings (each described as
    ``operations/_template_settings.py`` reads it from the file) and docstring, and the text of its file."""

    name: str
    version: int
    function: str
    inputs: list[str]
    settings: list[Setting]
    doc: str
    text: str = field(repr=False)

    @property
    def summary(self) -> str:
        """The docstring's first sentence or line."""
        first = self.doc.strip().split("\n\n")[0].replace("\n", " ")
        return first.split(". ")[0].rstrip(".") + "."


def _template_module(name: str) -> Any:
    return importlib.import_module(f"{TEMPLATES_PACKAGE}.{name}")


def _public_function(module: Any) -> Callable[..., Any]:
    found = [f for n, f in inspect.getmembers(module, inspect.isfunction)
             if f.__module__ == module.__name__ and not n.startswith("_")]
    if len(found) != 1:
        raise ValueError(f"template {module.__name__} has {len(found)} public functions, not one")
    return found[0]


def _template(name: str) -> Template:
    module = _template_module(name)
    function = _public_function(module)
    signature = inspect.signature(function)
    inputs = [p.name for p in signature.parameters.values()
              if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    defaults = {p.name: p.default for p in signature.parameters.values()
                if p.kind == p.KEYWORD_ONLY and p.default is not p.empty}
    text = _lf(Path(module.__file__).read_text(encoding="utf-8"))
    doc = inspect.getdoc(function) or ""
    settings = read_settings(module.TEMPLATE, text, function.__name__, doc, defaults)
    return Template(name=module.TEMPLATE, version=module.VERSION, function=function.__name__, inputs=inputs,
                    settings=settings, doc=doc, text=text)


def template_names() -> list[str]:
    """The names of the templates Latris ships, sorted."""
    package = importlib.import_module(TEMPLATES_PACKAGE)
    return sorted(m.name for m in pkgutil.iter_modules(package.__path__) if not m.name.startswith("_"))


def list_templates() -> list[Template]:
    """Every template Latris ships, by name."""
    return [_template(name) for name in template_names()]


def get_template(name: str) -> Template:
    """A template by its name; ``NotFoundError`` listing them when there is none."""
    names = template_names()
    if name not in names:
        raise NotFoundError(f"no template {name!r} (templates: {', '.join(names)})")
    return _template(name)


def _lf(text: str) -> str:
    return text.replace("\r\n", "\n")


# ── Reading a change's options ─────────────────────────────────────────────────────────────────────────


def parse_pairs(pairs: Sequence[str], what: str) -> dict[str, str]:
    """``["table=survey", …]`` as a mapping; ``ValueError`` naming *what* for one without ``=``, or given twice."""
    out: dict[str, str] = {}
    for pair in pairs:
        name, sep, value = pair.partition("=")
        name = name.strip()
        if not sep or not name:
            raise ValueError(f"{what} {pair!r} isn't NAME=VALUE")
        if name in out:
            raise ValueError(f"{what} {name!r} is given twice")
        out[name] = value
    return out


def parse_settings(pairs: Sequence[str]) -> dict[str, Any]:
    """``["periods=3", "by=[station]", "gap=refuse"]`` as settings: each value read as YAML reads a value in a
    file, so ``3`` is a number, ``[a, b]`` a list, ``true`` true, ``'3'`` the text 3 and nothing at all
    null; a value holding ``: `` is refused unless it is quoted."""
    out: dict[str, Any] = {}
    for name, value in parse_pairs(pairs, "setting").items():
        try:
            out[name] = _plain(load_raw_text(f"value: {value}")["value"])  # as a value in a YAML file reads
        except Exception as exc:  # the YAML reader's own errors: say which setting
            raise ValueError(f"setting {name!r}: {value!r} can't be read ({exc})") from exc
    return out


def _plain(value: Any) -> Any:
    """What the YAML reader gives, as plain Python (lists, dicts, text)."""
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, str):
        return str(value)
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return float(value)
    return str(value)  # a date or another scalar YAML reads: kept as it was written


# ── Writing a change ───────────────────────────────────────────────────────────────────────────────────


def _origin(ai: bool) -> dict[str, Any]:
    """The provenance fields of something new: an agent's is ``ai-proposed``."""
    fields = default_provenance()
    if ai:
        fields["origin"] = "ai-proposed"
    return fields


def _what_changed(inputs: Mapping[str, str], params: Mapping[str, Any], unset: Sequence[str],
                  key: Sequence[str] | None, rationale: str | None, keep: bool | None,
                  chart: str | None) -> list[str]:
    """What a change to a step changed, a line each, for its commit's message."""
    return [*(f"input {k}={v}" for k, v in inputs.items()), *(f"set {k}" for k in params),
            *(f"unset {k}" for k in unset), *(["key"] if key is not None else []),
            *(["rationale"] if rationale is not None else []),
            *([f"keep: {str(keep).lower()}"] if keep is not None else []),
            *([chart] if chart is not None else [])]


def _chart_change(step: Step, chart: str | None, clear_chart: bool) -> bool:
    """Whether ``set_step`` was asked to change *step*'s own chart: name one (*chart*) or take it off
    (*clear_chart*). Refuses both at once, and taking off a chart the step doesn't have."""
    if chart is not None and clear_chart:
        raise ValueError("give --chart or --clear-chart, not both")
    if clear_chart and step.chart is None:
        raise ValueError(f"step {step.name!r} has no chart of its own to take off")
    return chart is not None or clear_chart


def _save(
    paths: ProjectPaths, after: Recipe, *, subject: str, body: str, ai: bool, files: Sequence[Path] = (),
) -> str:
    """Hold *after* to the recipe check, refusing it when anything but "no outputs yet" is wrong, then write
    and commit it."""
    wrong = [p for p in recipes.problems_of(after, paths) if p.kind != "no_outputs"]
    if wrong:
        raise recipes.RecipeError(after.name, wrong)
    target = paths.data_recipe(after.name)
    target.parent.mkdir(parents=True, exist_ok=True)
    dump_model(after, target)
    return auto_commit(paths.root, subject=subject, body=body, provenance="ai-proposed" if ai else "human-authored",
                       paths=[target, *files])


def _with(recipe: Recipe, **changes: Any) -> Recipe:
    return Recipe.model_validate({**recipe.model_dump(), **changes})


def _step(recipe: Recipe, query: str) -> Step:
    for match in (lambda s: s.id == query, lambda s: s.name == query, lambda s: s.name.lower() == query.lower()):
        found = [s for s in recipe.steps if match(s)]
        if found:
            return found[0]
    names = ", ".join(s.name for s in recipe.steps) or "none yet"
    raise NotFoundError(f"recipe {recipe.name!r} has no step {query!r} (steps: {names})")


def _name_free(recipe: Recipe, name: str, *, what: str, but: str | None = None) -> None:
    """Refuse *name* for a new or renamed step or dataset of *recipe* when a step (other than the one with ID
    *but*) or a dataset already has it, in any case: an input that names it must mean one thing."""
    taken = [f"step {s.name!r}" for s in recipe.steps if s.name.lower() == name.lower() and s.id != but]
    taken += [f"dataset {d!r}" for d in recipe.datasets if d.lower() == name.lower()]
    if taken:
        raise ValueError(f"recipe {recipe.name!r} already has {taken[0]}: give the {what} another name")


def _readers(recipe: Recipe, name: str) -> list[str]:
    """The steps of *recipe* that read the step or dataset called *name*."""
    return [s.name for s in recipe.steps if name in s.inputs.values()]


def new_recipe(name: str, *, ai: bool = False, root: Path | None = None) -> tuple[Recipe, str]:
    """A new recipe with no datasets, steps or outputs."""
    paths = require_project(root)
    valid_name(name, "recipe")
    taken = any(r.name.lower() == name.lower() for r in recipes.list_recipes(paths.root))
    if paths.data_recipe(name).exists() or taken:
        raise ValueError(f"a recipe named {name!r} already exists")
    recipe = Recipe(id=new_id("recipe"), name=name)
    sha = _save(paths, recipe, subject=f"Add recipe: {name}", body=f"id: {recipe.id}", ai=ai)
    return recipe, sha


def add_dataset(
    recipe_query: str, dataset: str, *, as_: str | None = None, ai: bool = False, root: Path | None = None,
) -> tuple[Recipe, str]:
    """Let *recipe* read a registered dataset, under its own name or *as_*."""
    from latris.operations import datasets as dataset_ops

    paths = require_project(root)
    recipe = recipes.get_recipe(recipe_query, paths.root)
    found = dataset_ops.get_dataset(dataset, root=paths.root)
    local = valid_name(as_ if as_ is not None else found.name, "dataset name")
    _name_free(recipe, local, what="dataset (--as)")
    if found.id in recipe.datasets.values():
        raise ValueError(f"recipe {recipe.name!r} already reads {found.name!r}, as "
                         f"{next(k for k, v in recipe.datasets.items() if v == found.id)!r}")
    after = _with(recipe, datasets={**recipe.datasets, local: found.id})
    sha = _save(paths, after, subject=f"Recipe {recipe.name}: read dataset {found.name}",
                body=f"as: {local}\ndataset: {found.id}", ai=ai)
    return after, sha


def _template_file(paths: ProjectPaths, template: Template) -> tuple[str, list[Path]]:
    """The ``run`` of a step using *template*, copying its file into ``data/steps/`` when it isn't there."""
    file = paths.data_steps_dir / f"{template.name}.py"
    copied: list[Path] = []
    if not file.exists():
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(template.text, encoding="utf-8", newline="\n")
        copied.append(file)
    return f"steps/{template.name}.py:{template.function}", copied


@contextlib.contextmanager
def template_tests(paths: ProjectPaths, recipe: Recipe, step: Step, template: str | None) -> Iterator[list[Path]]:
    """Inside, the tests *template* ships are in the test register as tests of *step* (DATA.md →
    "Templates": a template comes with its tests), and what is yielded is the file to commit with the step
    (nothing when there is no template, or it ships no tests). A fixture file those tests name is copied
    into the project first, when none of that name is there, and is yielded too. A change refused inside
    leaves the register as it was and no fixture behind."""
    from latris.operations import model_tests, step_tests

    fixtures: list[Path] = []
    for rel, data in (step_tests.template_fixtures(template) if template else {}).items():
        file = contained_path(paths.root, paths.root / rel)
        if not file.exists():
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
            fixtures.append(file)
    before = paths.tests_yaml.read_bytes() if paths.tests_yaml.exists() else None
    try:
        register = model_tests.with_template_tests(paths, recipe, step, template) if template else None
        if register is None:
            yield []
            return
        yield [*fixtures, model_tests.save(paths, register)]
    except BaseException:
        for file in fixtures:
            file.unlink(missing_ok=True)
        if before is None:
            paths.tests_yaml.unlink(missing_ok=True)
        else:
            paths.tests_yaml.write_bytes(before)
        raise


def _run_of(paths: ProjectPaths, run: str) -> str:
    """A step's ``run`` as the recipe writes it: ``steps/clean.py:tidy``; ``clean.py:tidy`` is read as the same
    when there is a ``data/steps/clean.py``."""
    file, _, function = run.partition(":")
    if not file.startswith("steps/") and pending_code.is_file(paths.data_steps_dir / file):
        return f"steps/{file}:{function}"
    return run


def add_step(
    recipe_query: str, name: str, *, template: str | None = None, run: str | None = None,
    inputs: Mapping[str, str] | None = None, params: Mapping[str, Any] | None = None,
    key: Sequence[str] = (), rationale: str = "", keep: bool = False, ai: bool = False,
    root: Path | None = None,
) -> tuple[Step, str]:
    """Add a step to *recipe*: from a template (its file copied into ``data/steps/`` when it isn't there) or
    from a function already under ``data/steps/`` (``run``). *keep* marks it as one whose result is stored
    though it is no output (a lazy grid it returns is then computed)."""
    paths = require_project(root)
    recipe = recipes.get_recipe(recipe_query, paths.root)
    if (template is None) == (run is None):
        raise ValueError("give the step's code: --template NAME (a template Latris ships) or --run FILE:FUNCTION "
                         "(a function under data/steps/), and not both")
    valid_name(name, "step")
    _name_free(recipe, name, what="step")
    copied: list[Path] = []
    if template is not None:
        run, copied = _template_file(paths, get_template(template))
    else:
        run = _run_of(paths, str(run))
    step = Step(id=new_id("step"), name=name, run=run, inputs=dict(inputs or {}), params=dict(params or {}),
                key=list(key), keep=keep, **{**_origin(ai), "rationale": rationale})
    after = _with(recipe, steps=[*(s.model_dump() for s in recipe.steps), step.model_dump()])
    try:
        with template_tests(paths, after, step, template) as tests:
            sha = _save(paths, after, subject=f"Recipe {recipe.name}: add step {name}",
                        body=f"step: {step.id}\nrun: {run}" + (f"\ntemplate: {template}" if template else ""),
                        ai=ai, files=[*copied, *tests])
    except ValueError:
        for file in copied:  # nothing is kept of a refused change
            file.unlink(missing_ok=True)
        raise
    return step, sha


def set_step(
    recipe_query: str, step_query: str, *, inputs: Mapping[str, str] | None = None,
    params: Mapping[str, Any] | None = None, unset: Sequence[str] = (), key: Sequence[str] | None = None,
    rationale: str | None = None, keep: bool | None = None, chart: str | None = None, clear_chart: bool = False,
    ai: bool = False, root: Path | None = None,
) -> tuple[Step, str]:
    """Change a step: set inputs and settings (adding or replacing each named), take settings out (*unset*),
    replace its key or its rationale, say whether its result is kept though it is no output (*keep*), or
    name its own chart (*chart*, a function written as ``run`` is; *clear_chart* takes it off).
    A change an agent makes leaves the step ``ai-proposed`` and unchecked.

    The chart is the exception to both: it is a way of looking at the step, no part of what a review of it
    covers (``step_review.definition``; DATA.md → "Trust"). A change of the chart alone leaves the step's
    ``checked`` and its ``origin`` as they were, whoever makes it; made with another change, that other
    change clears the check as it always does."""
    paths = require_project(root)
    recipe = recipes.get_recipe(recipe_query, paths.root)
    step = _step(recipe, step_query)
    missing = [u for u in unset if u not in step.params]
    if missing:
        raise ValueError(f"step {step.name!r} has no setting {', '.join(map(repr, missing))} to take out "
                         f"(settings: {', '.join(step.params) or 'none'})")
    reviewed = bool(inputs or params or unset or key is not None or rationale is not None or keep is not None)
    charted = _chart_change(step, chart, clear_chart)
    if not (reviewed or charted):
        raise ValueError("nothing to change: give --input, --set, --unset, --key, --rationale, --keep, --chart "
                         "or --clear-chart")
    new_params = {k: v for k, v in step.params.items() if k not in unset}
    new_params.update(params or {})
    changed = step.model_dump()
    changed.update(inputs={**step.inputs, **(inputs or {})}, params=new_params)
    if key is not None:
        changed["key"] = list(key)
    if rationale is not None:
        changed["rationale"] = rationale
    if keep is not None:
        changed["keep"] = keep
    if charted:
        changed["chart"] = chart
    if reviewed:  # not a change of the chart alone: a chart is no part of what a review covers
        changed["checked"] = None  # changing a thing clears a person's check of it (PROVENANCE.md → "One ladder")
        if ai:
            changed["origin"] = "ai-proposed"
    new_step = Step.model_validate(changed)
    after = _with(recipe, steps=[new_step.model_dump() if s.id == step.id else s.model_dump() for s in recipe.steps])
    what = _what_changed(inputs or {}, params or {}, unset, key, rationale, keep,
                         (f"chart: {chart}" if chart is not None else "chart taken off") if charted else None)
    sha = _save(paths, after, subject=f"Recipe {recipe.name}: change step {step.name}",
                body=f"step: {step.id}\n" + "\n".join(what), ai=ai)
    return new_step, sha


def rename_step(
    recipe_query: str, step_query: str, new_name: str, *, ai: bool = False, root: Path | None = None,
) -> tuple[Step, str]:
    """Rename a step, and every input and output that names it."""
    paths = require_project(root)
    recipe = recipes.get_recipe(recipe_query, paths.root)
    step = _step(recipe, step_query)
    valid_name(new_name, "step")
    if new_name == step.name:
        raise ValueError(f"step {step.name!r} already has that name")
    _name_free(recipe, new_name, what="step", but=step.id)
    old = step.name

    def renamed(s: Step) -> dict[str, Any]:
        data = s.model_dump()
        data["inputs"] = {a: new_name if src == old else src for a, src in s.inputs.items()}
        if s.id == step.id:
            data["name"] = new_name
        if s.id == step.id or data["inputs"] != s.inputs:  # a step this changed: a person's check of it clears
            data["checked"] = None
            if ai:
                data["origin"] = "ai-proposed"
        return data

    after = _with(recipe, steps=[renamed(s) for s in recipe.steps],
                  outputs=[new_name if o == old else o for o in recipe.outputs])
    sha = _save(paths, after, subject=f"Recipe {recipe.name}: rename step {old} to {new_name}",
                body=f"step: {step.id}", ai=ai)
    return _step(after, step.id), sha


def remove_step(recipe_query: str, step_query: str, *, ai: bool = False, root: Path | None = None) -> tuple[Step, str]:
    """Take a step out of a recipe, and out of its outputs. Refused, naming them, while other steps read it.
    Its file stays: other steps, or another recipe, may run it. The evidence about the step goes with it;
    what was argued about it (a decision, a challenge, a sign-off) stays, as about a step since removed
    (PROVENANCE.md → "Removal")."""
    paths = require_project(root)
    recipe = recipes.get_recipe(recipe_query, paths.root)
    step = _step(recipe, step_query)
    readers = _readers(recipe, step.name)
    if readers:
        raise ValueError(f"step {step.name!r} is read by {', '.join(map(repr, readers))}: change what they read "
                         "(data step set … --input) or remove them first")
    after = _with(recipe, steps=[s.model_dump() for s in recipe.steps if s.id != step.id],
                  outputs=[o for o in recipe.outputs if o != step.name])
    from latris.operations.provenance import drop_evidence_about

    evidence_file, _ = drop_evidence_about(paths, {step.id})
    sha = _save(paths, after, subject=f"Recipe {recipe.name}: remove step {step.name}",
                body=f"step: {step.id}", ai=ai, files=[evidence_file] if evidence_file is not None else [])
    return step, sha


def set_output(
    recipe_query: str, step_query: str, *, remove: bool = False, ai: bool = False, root: Path | None = None,
) -> tuple[Recipe, str]:
    """Make a step one of the recipe's outputs, the results a full run keeps; or, with *remove*, not."""
    paths = require_project(root)
    recipe = recipes.get_recipe(recipe_query, paths.root)
    step = _step(recipe, step_query)
    if remove:
        if step.name not in recipe.outputs:
            raise ValueError(f"step {step.name!r} isn't an output of recipe {recipe.name!r}")
        outputs = [o for o in recipe.outputs if o != step.name]
    else:
        if step.name in recipe.outputs:
            raise ValueError(f"step {step.name!r} is already an output of recipe {recipe.name!r}")
        outputs = [*recipe.outputs, step.name]
    after = _with(recipe, outputs=outputs)
    sha = _save(paths, after, ai=ai, body=f"step: {step.id}",
                subject=f"Recipe {recipe.name}: {'no longer keep' if remove else 'keep'} {step.name}")
    return after, sha


# ── Where a step's code came from ──────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class CodeOrigin:
    """Where a step's code came from. ``template`` is the template its file is a copy of (None: none);
    ``status`` is ``unmodified``, ``edited`` (``edit`` is the difference from the template's text),
    ``other-version`` (the file says another version of the template than this Latris ships, so an edit
    can't be told from the template's own change), ``own`` (no template) or ``missing`` (no file).
    ``sentence`` says it in words. ``text`` is the file's text as it is now (empty when there is no file),
    read and never imported or run; its line ends are ``\n`` whatever the file's are, and a byte that isn't
    UTF-8 reads as the replacement character."""

    template: str | None
    version: int | None
    status: str
    sentence: str
    edit: str = ""
    text: str = ""


def _file_version(text: str) -> int | None:
    import ast

    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == "VERSION" and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, int)):
            return node.value.value
    return None


def code_origin(paths: ProjectPaths, step: Step) -> CodeOrigin:
    """Where *step*'s code came from: a template's file unmodified, edited from one, or the project's own."""
    file = paths.data_dir / step.file
    if not file.is_file():
        return CodeOrigin(None, None, "missing", f"its file data/{step.file} isn't there")
    stem = Path(step.file).stem
    if Path(step.file).parent.as_posix() != "steps" or stem not in template_names():
        return CodeOrigin(None, None, "own", "the project's own code, from no template", text=_shown_text(file))
    template = _template(stem)
    if step.function != template.function:
        return CodeOrigin(None, None, "own", "the project's own code, from no template", text=_shown_text(file))
    text = _lf(file.read_text(encoding="utf-8"))
    version = _file_version(text)
    if text == template.text:
        return CodeOrigin(template.name, template.version, "unmodified",
                          f"from template `{template.name}`, version {template.version}, unmodified", text=text)
    if version is not None and version != template.version:
        return CodeOrigin(template.name, version, "other-version",
                          f"from template `{template.name}`, version {version}; this Latris ships version "
                          f"{template.version}, so an edit can't be told from the template's own change",
                          text=text)
    edit = "".join(difflib.unified_diff(template.text.splitlines(keepends=True), text.splitlines(keepends=True),
                                        f"template {template.name} (version {template.version})",
                                        f"data/{step.file}"))
    return CodeOrigin(template.name, template.version, "edited",
                      f"edited from template `{template.name}`, version {template.version}", edit, text)


def _shown_text(file: Path) -> str:
    """The text of a step's own file, to show: a file that isn't UTF-8 throughout is still shown."""
    return _lf(file.read_text(encoding="utf-8", errors="replace"))


def show_step(recipe_query: str, step_query: str, root: Path | None = None) -> tuple[Recipe, Step, CodeOrigin]:
    """A step of a recipe, and where its code came from. Reads files; runs nothing."""
    paths = require_project(root)
    recipe = recipes.get_recipe(recipe_query, paths.root)
    step = _step(recipe, step_query)
    return recipe, step, code_origin(paths, step)
