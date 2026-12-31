"""The test register: the tests of a model, their runs, and the rules that keep the record defensible.

- A test is added, run, confirmed, and (once it has runs) retired, never removed.
- A run is appended and never changed. A failure stays on the record: it is fixed (the model changes and
  the test passes) or a person accepts it, which is a decision about the test (a waiver).
- A test that failed or could not decide opens a question about it; latris answers the question when the
  test passes or its failure is accepted.
- Where a test stands is worked out from its runs, never stored: a run counts while the test and the model
  are as they were when it ran.
- Nothing is refused for want of a test.
- Verification tests (units, conservation, step size) need no criterion from a person: Latris adds them
  itself, for each model type that has the check, when the tests are run.

What each kind of test is and how it runs: ``operations/test_kinds``. Design:
``docs/engineering/MODEL_TESTING.md``.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from latris.operations import _actor, test_kinds
from latris.operations import provenance as _entries
from latris.operations.commit import auto_commit
from latris.operations.errors import NotFoundError
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_jsonl_append, dump_model, iter_jsonl, load_model_or_default
from latris.schema.ids import id_timestamp, new_id
from latris.schema.model_tests import (
    TEST_STATES,
    Change,
    Counterpart,
    Criterion,
    DataSetup,
    DataSplit,
    Independence,
    LibraryCheck,
    ModelTest,
    ModelTestRegister,
    ModelTestRun,
    Observation,
    Retirement,
    Setup,
    Sweep,
    TestState,
)
from latris.schema.provenance import Decision, Question

_MIN_PREFIX = 4
WAIVER = "failure"  # the attribute of a test that a decision accepting its failure is about


# ── reading ──────────────────────────────────────────────────────────


def load(paths: ProjectPaths) -> ModelTestRegister:
    """The register; empty for a project with no tests yet (the file is written with the first)."""
    return load_model_or_default(ModelTestRegister, paths.tests_yaml)


def runs(paths: ProjectPaths) -> list[ModelTestRun]:
    """Every run of every test, oldest first."""
    return list(iter_jsonl(ModelTestRun, paths.test_runs_jsonl)) if paths.test_runs_jsonl.exists() else []


def _find(ref: str, register: ModelTestRegister) -> ModelTest:
    """The test ``ref`` names: its ID or an unambiguous start of it."""
    ref = (ref or "").strip()
    exact = [t for t in register.tests if t.id == ref]
    if exact:
        return exact[0]
    found = [t for t in register.tests
             if ("_" in ref or len(ref) >= _MIN_PREFIX)
             and (t.id.startswith(ref) or t.id.partition("_")[2].startswith(ref))]
    if len(found) == 1:
        return found[0]
    if found:
        raise ValueError(f"{ref!r} could be any of: {', '.join(t.id for t in found)}")
    raise NotFoundError(f"no test's ID starts with {ref!r} (`latris test list` shows them)")


def definition(test: ModelTest) -> str:
    """A hash of what the test asks: its kind, setup, observation and criterion. A run records it, so a
    run made before the criterion changed doesn't count for the test as it is now."""
    # Unset fields are left out, so a field added to the schema later leaves every earlier run standing.
    def said(part: Any) -> Any:
        return part.model_dump(mode="json", exclude_none=True, exclude_defaults=True)

    asked = {"model_type": test.model_type, "kind": test.kind, "setup": said(test.setup),
             "observe": said(test.observe), "criterion": said(test.criterion)}
    if test.other is not None:
        asked["other"] = said(test.other)
    if test.data is not None:
        asked["data"] = said(test.data)
    if test.independence is not None:
        asked["independence"] = said(test.independence)
    if test.refutation is not None:
        asked["refutation"] = said(test.refutation)
    if test.library is not None:
        asked["library"] = said(test.library)
    if test.subject is not None:
        asked["subject"] = said(test.subject)
    return hashlib.sha256(json.dumps(asked, sort_keys=True).encode()).hexdigest()[:16]


def _model_fingerprint(test: ModelTest, paths: ProjectPaths) -> str:
    from latris.operations.analysis_results import fingerprint

    if test.subject is not None:  # a test of a step ran on the step's definition and what it was handed
        from latris.operations import step_tests

        return step_tests.fingerprint(test, paths)
    started: dict[str, str] = {}
    if test.setup.scenario:
        from latris.operations.scenarios import saved

        started = {s.name: s.id for _, s in saved(paths) if s.id == test.setup.scenario}
    # The scenario a test starts from is part of what it ran on (found by ID, so a rename ages nothing).
    mine = fingerprint(paths, test.model_type, scenarios=list(started) or None, scenario_ids=started or None)
    # A test of two model types is of both: a change to either makes its run one of an earlier model.
    also = test_kinds.kind(test.kind).also_reads
    mine += f"&{also(test, paths)}" if also is not None else ""
    return mine if test.other is None else f"{mine}+{fingerprint(paths, test.other.model_type)}"


@dataclass(frozen=True)
class Standing:
    """Where one test stands now, worked out from its runs."""

    test: ModelTest
    state: TestState
    run: ModelTestRun | None  # its latest run, whether or not it still counts
    stale: bool  # the latest run was of an earlier model, or of the test before it changed
    runs: int
    waiver: Decision | None  # the decision accepting its failure, when it is waived
    setup: str  # the setup and the criterion as a reader is shown them
    criterion: str
    # Set by a person, or confirmed by one, before its first run ("before"); confirmed only after ("after");
    # proposed by an AI and never confirmed ("never"); a check Latris itself makes ("latris").
    confirmed: str
    edited_after_run: bool = False  # what it asks was changed after it had run: its earlier runs were of another test

    @property
    def retired(self) -> bool:
        return self.test.retired is not None


def _confirmed(test: ModelTest, first: ModelTestRun | None) -> str:
    if test.origin == "computed":
        return "latris"  # a check Latris makes of every model of the type: nobody's expectation to confirm
    if test.origin != "ai-proposed":
        return "before"
    if test.checked is None:
        return "never"
    return "before" if first is None or test.checked.at <= first.at else "after"


def _waiver(test: ModelTest, mine: list[ModelTestRun], decisions: list[Decision]) -> Decision | None:
    """The standing decision that accepts this failure: one made since the test began failing as it is
    failing now (the same test, on the same model). A failure on a changed model needs a fresh look."""
    latest = mine[-1]
    began = latest.at
    for run in reversed(mine):
        same = (run.definition, run.model_fingerprint) == (latest.definition, latest.model_fingerprint)
        if run.outcome != "failed" or not same:
            break
        began = run.at
    for d in reversed(decisions):
        if d.target_id == test.id and d.attribute == WAIVER and d.stands and id_timestamp(d.id) >= began:
            return d
    return None


def standings(*, include_retired: bool = False, root: Path | None = None) -> list[Standing]:
    """Every test with where it stands, in the order they were written."""
    from latris.operations.targets import names as target_names
    from latris.operations.test_kinds import behaviour

    paths = require_project(root)
    register = load(paths)
    if not register.tests:
        return []
    by_test: dict[str, list[ModelTestRun]] = {}
    for run in runs(paths):
        by_test.setdefault(run.test_id, []).append(run)
    decisions = _entries.load_entries(paths, Decision).entries
    shown = [t for t in register.tests if include_retired or t.retired is None]
    names = {**target_names(paths), **behaviour.cell_names(shown, paths)}
    fingerprints: dict[str, str] = {}
    out: list[Standing] = []
    for test in register.tests:
        if test.retired is not None and not include_retired:
            continue
        mine = by_test.get(test.id, [])
        latest = mine[-1] if mine else None
        stale, waiver = False, None
        state: TestState = "not-run"
        if latest is not None:
            of = test.model_type if test.other is None else f"{test.model_type}+{test.other.model_type}"
            of = f"step-test:{test.id}" if test.subject is not None else of
            of += f"@{test.setup.scenario}" if test.setup.scenario else ""
            of += f"&{test.kind}" if test_kinds.kind(test.kind).also_reads is not None else ""
            if of not in fingerprints:
                fingerprints[of] = _model_fingerprint(test, paths)
            stale = (latest.definition, latest.model_fingerprint) != (definition(test), fingerprints[of])
            if not stale:
                state = latest.outcome
                if state == "failed":
                    waiver = _waiver(test, mine, decisions)
                    state = "waived" if waiver else "failed"
        setup, criterion = _words(test, names)
        out.append(Standing(test, state, latest, stale, len(mine), waiver, setup, criterion,
                            _confirmed(test, mine[0] if mine else None),
                            edited_after_run=any(r.definition != definition(test) for r in mine)))
    return out


def _words(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    """The setup and the criterion as a reader is shown them: the kind's words, or a step test's."""
    if test.subject is not None:
        from latris.operations import step_tests

        return step_tests.words(test, names)
    return test_kinds.kind(test.kind).words(test, names)


def _prepare(test: ModelTest, paths: ProjectPaths) -> None:
    """Refuse a test its kind can't hold as written."""
    if test.subject is not None:
        from latris.operations import step_tests

        step_tests.prepare(test, paths)
    else:
        test_kinds.kind(test.kind).prepare(test, paths)


def standing(ref: str, *, root: Path | None = None) -> Standing:
    paths = require_project(root)
    test = _find(ref, load(paths))
    return next(s for s in standings(include_retired=True, root=paths.root) if s.test.id == test.id)


_STATE_WORDS = {"passed": "passed", "failed": "failed", "waived": "failed and accepted (waived)",
                "inconclusive": "inconclusive", "not-run": "not run"}


def state_words(s: Standing) -> str:
    """A test's state for a reader: "not run since the model changed" says why."""
    if s.state == "not-run" and s.stale:
        return f"not run since the {'model' if s.test.subject is None else 'step'} or the test changed"
    return _STATE_WORDS[s.state]


def summary(found: list[Standing]) -> str:
    """The line every surface leads with: "3 tests: 2 passed, 1 failed", or that there are none. Latris
    never calls a model valid: it says what was tested and what happened."""
    active = [s for s in found if not s.retired]
    if not active:
        return "No tests recorded."
    counts = {state: sum(1 for s in active if s.state == state) for state in TEST_STATES}
    short = {"waived": "waived", "not-run": "not run"}
    parts = [f"{n} {short.get(state, state)}" for state, n in counts.items() if n]
    n = len(active)
    return f"{n} test{'s' if n != 1 else ''}: {', '.join(parts)}."


def describe(s: Standing) -> dict[str, Any]:
    """A test with where it stands, as surfaces receive it (the CLI's ``--json``, ``/api/tests``)."""
    return {
        **s.test.model_dump(mode="json"),
        "step": test_kinds.kind(s.test.kind).step,
        "state": s.state, "state_words": state_words(s), "stale": s.stale, "runs": s.runs,
        "setup_words": s.setup, "criterion_words": s.criterion, "confirmed": s.confirmed,
        "edited_after_run": s.edited_after_run,
        "last_run": s.run.model_dump(mode="json") if s.run else None,
        "waiver": s.waiver.id if s.waiver else None,
    }


# ── writing ──────────────────────────────────────────────────────────


def _save(paths: ProjectPaths, register: ModelTestRegister) -> Path:
    paths.tests_dir.mkdir(parents=True, exist_ok=True)
    dump_model(register, paths.tests_yaml)
    return paths.tests_yaml


def _candidate(paths: ProjectPaths, model_type: str, named: dict[str, Any], *, output: bool) -> Any:
    """The input or output of the model a person named (a factor's label or ID; ``cell`` when it holds
    several)."""
    from latris.operations import contract as contract_ops
    from latris.operations.test_kinds import behaviour

    target = str(named.get("target") or "").strip()
    if not target:
        raise ValueError("say what the test reads (a factor of the model)" if output
                         else "a change names the input it changes")
    if behaviour.by_sign(model_type):
        return behaviour.sign_candidate(paths, target, named)
    predictor = contract_ops.predictor_for(model_type, paths)
    pool = predictor.outputs() if output else predictor.inputs()
    return contract_ops._candidate(paths, target, pool, "read by a test" if output else "changed by a test",
                                   named.get("cell") or None)


def written_for_them(test: ModelTest, paths: ProjectPaths) -> bool:
    """Whether the test's statement is the one latris writes when a person gives none."""
    return test.statement == _statement(test_kinds.kind(test.kind), test, paths)


def _statement(kind: test_kinds.Kind, test: ModelTest, paths: ProjectPaths) -> str:
    from latris.operations.targets import names
    from latris.operations.test_kinds import behaviour

    setup, criterion = _words(test, {**names(paths), **behaviour.cell_names([test], paths)})
    return f"With {setup}: {criterion}" if setup else criterion[:1].upper() + criterion[1:]


def _tolerance(given: float | str | None) -> tuple[float | None, bool]:
    """``0.5`` → (0.5, an amount); ``"1%"`` → (0.01, a share of the value)."""
    if given is None or given == "":
        return None, False
    text = str(given).strip()
    relative = text.endswith("%")
    try:
        amount = float(text[:-1] if relative else text)
    except ValueError as exc:
        raise ValueError(f"a tolerance is an amount (0.5) or a share of the value (1%), got {given!r}") from exc
    return (amount / 100 if relative else amount), relative


def _observation(paths: ProjectPaths, model_type: str, named: dict[str, Any]) -> Observation:
    out = _candidate(paths, model_type, named, output=True)
    # A time series is read as one number: its last value, unless the test says which.
    return Observation(target_id=out.target_id, cell=out.cell,
                       metric=named.get("metric") or ("final" if out.needs_metric else None),
                       state=named.get("state") or None)


def _criterion(paths: ProjectPaths, model_type: str, said: dict[str, Any]) -> Criterion:
    """A criterion from what a caller gave: ``expect``, ``min``, ``max``, ``equals``, ``tolerance``
    (an amount, or "1%"), ``rank`` with ``than`` (an output, named as ``observe`` is)."""
    tolerance, relative = _tolerance(said.get("tolerance"))
    than = said.get("than")
    return Criterion(
        expect=said.get("expect") or None, min=said.get("min"), max=said.get("max"), equals=said.get("equals"),
        tolerance=tolerance, tolerance_relative=relative, rank=said.get("rank") or None,
        choice=(said.get("choice") or "").strip() or None, min_rows=said.get("min_rows"),
        than=_observation(paths, model_type, than) if than else None,
    )


def _moved(paths: ProjectPaths, model_type: str, changes: list[dict[str, Any]] | None) -> list[Change]:
    out = []
    for named in changes or []:
        c = _candidate(paths, model_type, named, output=False)
        out.append(Change(target_id=c.target_id, cell=c.cell, to=named.get("to"), by=named.get("by"),
                          mode=named.get("mode") or None))
    return out


def _counterpart(paths: ProjectPaths, other: dict[str, Any] | None) -> Counterpart | None:
    """The other model type's side of an agreement test, its factors named as that type has them."""
    if not other:
        return None
    from latris.operations.project import active_model_type

    named = str(other.get("model_type") or "").strip()
    if not named:
        raise ValueError("say which other model type the test reads")
    model_type = active_model_type(named, root=paths.root)
    why_not = test_kinds.kind("agreement").unable(model_type)
    if why_not:
        raise ValueError(why_not)
    if not other.get("observe"):
        raise ValueError(f"say what the test reads in {model_type}")
    return Counterpart(model_type=model_type, changes=_moved(paths, model_type, other.get("changes")),
                       observe=_observation(paths, model_type, other["observe"]))


def _choice_on_both_sides(paths: ProjectPaths, model_type: str, observe: dict[str, Any],
                          other: dict[str, Any] | None) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """An agreement test that reads a choice on one side reads the choice on the other: when that side names
    a factor (or "model") that makes one choice, its cell is filled in, as a choice test's is."""
    from latris.operations.project import active_model_type
    from latris.operations.test_kinds import behaviour

    theirs = (other or {}).get("observe")
    if not other or not theirs or not other.get("model_type"):
        return observe, other
    try:
        other_type = active_model_type(str(other["model_type"]).strip(), root=paths.root)
        if behaviour.unable(other_type):
            return observe, other
        if behaviour.is_choice(paths, model_type, observe):
            theirs = behaviour.choice_named(paths, other_type, theirs)
        elif behaviour.is_choice(paths, other_type, theirs):
            observe = behaviour.choice_named(paths, model_type, observe)
    except ValueError:  # what is wrong is said where the test is made
        return observe, other
    return observe, {**other, "observe": theirs}


def _observed_column(paths: ProjectPaths, dataset_id: str, column: str, target_id: str,
                     entities: list[Any]) -> tuple[str, str | None]:
    """The column a test against data compares its output with, and the binding it came from when it did:
    the one named, or else the one the output's factor is bound to in this data, or else one named like
    the factor."""
    if column:
        return column, None
    from latris.operations import _bindings

    binding = _bindings.bound(paths, dataset_id).get(target_id)
    if binding is not None:
        return binding.column, binding.id
    return next(e.label for e in entities if e.id == target_id), None


def _data_setup(paths: ProjectPaths, model_type: str, observe: dict[str, Any],
                data: dict[str, Any] | None) -> DataSetup | None:
    """What a test against data reads, from what a caller named: the dataset as it is now, the split, and a
    hash of the rows the split holds out."""
    if not data:
        return None
    from latris.operations import data_access
    from latris.operations._resolve import resolve_entity
    from latris.operations.test_kinds import data as data_kind
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    tester = data_kind._tester(model_type)
    time, column = str(data.get("time") or "").strip(), str(data.get("column") or "").strip()
    if not data.get("dataset") or not (time or getattr(tester, "TIMELESS", False)):
        raise ValueError("a test against data names the dataset and its time column")
    read = data_access.load(str(data["dataset"]), paths)
    entities = load_model(Substrate, paths.conceptual_yaml).entities
    target = _observation(paths, model_type, observe)
    after, fit = data.get("after"), [resolve_entity(name, entities).id for name in data.get("fit") or []]
    design = data.get("split") or ("none" if after is None else "temporal")
    if fit and design == "none":
        raise ValueError("fitting for a test needs rows held out: say the split (the time after which rows are "
                         "held out, or --split), and the model is fitted on the other rows")
    sampled = design in ("holdout", "k-fold")
    column, binding_id = _observed_column(paths, read.ref, column, target.target_id, entities)
    setup = DataSetup(
        dataset_id=read.ref, dataset_fingerprint=read.fingerprint, time=time, column=column, binding_id=binding_id,
        also={resolve_entity(name, entities).id: col for name, col in (data.get("also") or {}).items()},
        where={str(k): str(v) for k, v in (data.get("where") or {}).items()},
        split=DataSplit(
            design=design, after=after, fit=fit, scale=data.get("scale") or "linear",
            fraction=(data.get("fraction") or data_kind.HOLDOUT_FRACTION) if design == "holdout" else None,
            k=(data.get("k") or data_kind.FOLDS) if design == "k-fold" else None,
            seed=(data_kind.SEED if data.get("seed") is None else data["seed"]) if sampled else None,
            group=data.get("group") if design == "grouped" else None),
        held_out="-", measure=data.get("measure") or tester.MEASURES[0],
    )
    cell = {"cell": target.cell} if getattr(tester, "WANTS_CELL", False) else {}
    setup.held_out = data_kind.held_hash(setup.split, tester.observations(paths, setup, target.target_id, **cell))
    return setup


def _independence(paths: ProjectPaths, observe: dict[str, Any],
                  said: dict[str, Any]) -> tuple[Observation, Independence]:
    """What an implied-independence test reads, from what a caller named: the two factors, the ones held
    fixed, the dataset as it is now and which of its columns holds each factor."""
    from latris.operations import data_access
    from latris.operations._resolve import resolve_entity
    from latris.operations.estimation import _map_columns
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    entities = load_model(Substrate, paths.conceptual_yaml).entities
    if not observe.get("target") or not said.get("of"):
        raise ValueError("an independence is between two factors: say both")
    if not said.get("dataset"):
        raise ValueError("an implied-independence test names the dataset it is tested against")
    x, y = resolve_entity(str(observe["target"]), entities), resolve_entity(str(said["of"]), entities)
    given = [resolve_entity(str(name), entities) for name in said.get("given") or []]
    read = data_access.load(str(said["dataset"]), paths)
    overrides = {resolve_entity(name, entities).id: col for name, col in (said.get("columns") or {}).items()}
    from latris.operations import _bindings as binding_ops

    bound = {f: b for f, b in binding_ops.bound(paths, read.ref).items() if f not in overrides}
    columns = _map_columns(read.table, [x, y, *given], overrides, bound)
    missing = [e.label for e in (x, y, *given) if e.id not in columns]
    if missing:
        raise ValueError(f"the dataset has no column named like {', '.join(missing)}: say which column holds "
                         "each (factor=column)")
    return Observation(target_id=x.id), Independence(
        dataset_id=read.ref, dataset_fingerprint=read.fingerprint, of=y.id,
        given=[e.id for e in given], columns=columns, measure=said.get("measure") or "linear",
        bindings={e.id: bound[e.id].id for e in (x, y, *given) if e.id in bound})


def _structure(k: test_kinds.Kind, paths: ProjectPaths, observe: dict[str, Any],
               independence: dict[str, Any] | None, refutation: dict[str, Any] | None,
               ) -> tuple[Observation | None, Independence | None, Any]:
    """What a test of the structure reads (the factor, and the independence or the refutation it names);
    nothing for a test of an output."""
    if k.structural != bool(independence or refutation):
        raise ValueError(f"a {k.name} test names the dataset, the other factor and the factors held fixed"
                         if k.structural else
                         f"a {k.name} test reads an output of the model, not the structure between factors")
    if independence:
        return (*_independence(paths, observe, independence), None)
    if refutation:
        from latris.operations.test_kinds.refutation import setup_from

        reads, refuted = setup_from(paths, observe, refutation)
        return reads, None, refuted
    return None, None, None


def add_test(
    kind: str,
    statement: str | None = None,
    *,
    observe: dict[str, Any],
    changes: list[dict[str, Any]] | None = None,
    sweep: dict[str, Any] | None = None,
    scenario: str | None = None,
    expect: str | None = None,
    minimum: float | None = None,
    maximum: float | None = None,
    equals: float | None = None,
    tolerance: float | str | None = None,
    rank: str | None = None,
    than: dict[str, Any] | None = None,
    choice: str | None = None,
    other: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
    independence: dict[str, Any] | None = None,
    refutation: dict[str, Any] | None = None,
    source: str | None = None,
    rationale: str | None = None,
    model_type: str | None = None,
    step: dict[str, Any] | None = None,
    checked: bool = False,
    root: Path | None = None,
) -> tuple[ModelTest, str]:
    """Record a test. ``observe`` is ``{target, cell, metric, state}`` and each of ``changes``
    ``{target, cell, to | by, mode}``, naming the model's factors as a person does; ``sweep`` is
    ``{target, cell, low, high, points}`` and ``than`` an output named as ``observe`` is. The rationale is
    why the model must behave this way; a test with none says nothing a reader can weigh.

    ``scenario`` is a saved scenario (its name or ID) the test starts from: its values are in place before
    the test's changes, and a change is measured from them.

    ``other`` is the other model type's side of an agreement test: ``{model_type, observe, changes}``,
    its output and inputs named as that type has them.

    ``data`` is what a test against data reads: ``{dataset, time, column, after, fit, also, scale,
    measure}``. Rows later than ``after`` are held out and ``fit`` (factors, by label) is fitted on the
    rows before; with no ``after`` every row tests the model as it stands.

    ``independence`` is what an implied-independence test reads: ``{dataset, of, given, columns,
    measure}``. The factor ``observe`` names and ``of`` are held independent given ``given`` (factors, by
    label); ``columns`` says which column holds a factor (label → column) where it isn't named like it;
    ``measure`` is ``linear`` (default) or ``rank``.

    ``refutation`` is what a refutation test reads: ``{dataset, treatment, refuter, seed, share,
    control_column, adjust, columns}``. The effect of ``treatment`` on the factor ``observe`` names is
    estimated again under the refuter (``operations/test_kinds/refutation``).

    ``source`` is a reference's key: where the criterion comes from, cited as evidence on the test's
    criterion in the same commit. A kind whose criterion is a source's result needs one.

    ``step`` makes it a test of a step of a recipe, not of a model: ``{step, inputs, changes, sweep, column,
    where, statistic}`` (``operations/step_tests.subject_from`` says what each is). ``observe`` and the
    model's own options are then left out.

    A test written by an AI agent is recorded as AI-proposed and unconfirmed (``confirm_test``).
    ``checked``: the test arrives already confirmed (a build spec carrying a person's check).
    """
    from latris.operations.project import active_model_type
    from latris.operations.test_kinds import behaviour

    paths = require_project(root)
    k = test_kinds.kind(kind)
    if step:
        of_a_model = [changes, sweep, scenario, rank, than, choice, other, data, independence, refutation,
                      model_type, *((observe or {}).get(x) for x in ("target", "cell", "metric", "state"))]
        return _add_step_test(paths, k, statement, step, source=source, rationale=rationale, checked=checked,
                              of_a_model=any(of_a_model),
                              criterion={"expect": expect, "min": minimum, "max": maximum, "equals": equals,
                                         "tolerance": tolerance})
    model_type = active_model_type(model_type, root=paths.root)
    why_not = k.unable(model_type)
    if why_not:
        raise ValueError(why_not)
    if k.automatic:
        raise ValueError(f"nobody writes a {k.name} test: Latris makes this check itself when the tests are run "
                         "(`latris test run`)")
    if k.comes_with:
        raise ValueError(f"nobody writes a {k.name} test: {k.comes_with}")
    rationale = (rationale or "").strip()
    if not rationale:
        raise ValueError("a test needs a rationale: why must the model behave this way?")
    source = (source or "").strip() or None
    if k.cites and source is None:
        raise ValueError(f"a {k.name.replace('-', ' ')} test names the source that reports the value: add the "
                         "reference (`latris ref add`) and give its key")
    moved = _moved(paths, model_type, changes)
    across = None
    if sweep:
        c = _candidate(paths, model_type, sweep, output=False)
        if sweep.get("low") is None or sweep.get("high") is None:
            raise ValueError("a range has two ends: say where it starts and where it stops")
        across = Sweep(target_id=c.target_id, cell=c.cell, low=sweep["low"], high=sweep["high"],
                       **({"points": sweep["points"]} if sweep.get("points") else {}))
    reads, claim, refuted = _structure(k, paths, observe, independence, refutation)
    if choice:
        observe = behaviour.choice_named(paths, model_type, observe)
    observe, other = _choice_on_both_sides(paths, model_type, observe, other)
    starts = None
    if scenario and scenario.strip():
        from latris.operations import scenarios

        if independence or refutation or data or behaviour.by_sign(model_type):
            raise ValueError("this test doesn't run the model from set inputs, so it has no scenario to start from")
        starts = scenarios.find(model_type, scenario, paths).id
    test = ModelTest(
        id=new_id("test"), model_type=model_type, kind=k.name, statement="-",
        setup=Setup(scenario=starts, changes=moved, sweep=across),
        observe=reads or _observation(paths, model_type, observe), other=_counterpart(paths, other),
        data=_data_setup(paths, model_type, observe, data), independence=claim, refutation=refuted,
        criterion=_criterion(paths, model_type, {
            "expect": expect, "min": minimum, "max": maximum, "equals": equals, "tolerance": tolerance,
            "rank": rank, "than": than, "choice": choice, "min_rows": (data or {}).get("min_rows")}),
        rationale=rationale, checked=_actor.check(paths.root, checked), **_actor.written_by(paths.root),
    )
    if test.data is not None:
        test.observe.metric = None  # the whole series is compared, not one number of it
    k.prepare(test, paths)
    test.statement = (statement or "").strip() or _statement(k, test, paths)
    return _record(paths, test, source)


def _add_step_test(paths: ProjectPaths, k: test_kinds.Kind, statement: str | None, said: dict[str, Any], *,
                   criterion: dict[str, Any], source: str | None, rationale: str | None,
                   checked: bool, of_a_model: bool = False) -> tuple[ModelTest, str]:
    """Record a test of a step (``add_test(step=…)``). *of_a_model*: the caller also said something only
    a model's test says, which is refused."""
    from latris.operations import step_tests

    if of_a_model:
        raise ValueError("a test of a step says what the step is given and what is read from its output "
                         "(--input, --column, --where, --statistic); it reads no factor of a model and "
                         "belongs to no model type")
    why_not = step_tests.why_not(k.name)
    if why_not:
        raise ValueError(why_not)
    rationale = (rationale or "").strip()
    if not rationale:
        raise ValueError("a test needs a rationale: why must the step behave this way?")
    subject, reads = step_tests.subject_from(paths, said)
    test = ModelTest(
        id=new_id("test"), model_type="", kind=k.name, statement="-", observe=reads, subject=subject,
        criterion=_criterion(paths, "", criterion), rationale=rationale,
        checked=_actor.check(paths.root, checked), **_actor.written_by(paths.root),
    )
    step_tests.prepare(test, paths)
    test.statement = (statement or "").strip() or _statement(k, test, paths)
    return _record(paths, test, (source or "").strip() or None)


def with_template_tests(paths: ProjectPaths, recipe: Any, step: Any, template: str) -> ModelTestRegister | None:
    """The register with the tests *template* ships added as tests of *step* (of *recipe*, which need not
    be written yet): what the caller that adds the step writes and commits with it (``save``). None when
    the template ships none. They are imported, not anyone's expectation here, and nothing runs until the
    tests are run."""
    from latris.operations import step_tests

    shipped = step_tests.template_tests(template)
    if not shipped:
        return None
    register = load(paths)
    author = _actor.author(paths.root)
    for said in shipped:
        k = test_kinds.kind(said["kind"])
        subject, reads = step_tests.subject_from(paths, {
            **{key: said.get(key) for key in ("inputs", "changes", "sweep", "column", "where", "statistic")},
            "params": said.get("params") or {}, "template": template}, of=(recipe, step))
        test = ModelTest(
            id=new_id("test"), model_type="", kind=k.name, statement=said["statement"], observe=reads,
            subject=subject, rationale=said["rationale"], origin="imported", author=author,
            criterion=_criterion(paths, "", {key: said.get(key) for key in ("expect", "min", "max", "equals",
                                                                             "tolerance")}))
        step_tests.prepare(test, paths)
        register.tests.append(test)
    return register


def save(paths: ProjectPaths, register: ModelTestRegister) -> Path:
    """Write the register and return its file, for a caller that commits it with something else."""
    return _save(paths, register)


def _record(paths: ProjectPaths, test: ModelTest, source: str | None) -> tuple[ModelTest, str]:
    """Add *test* to the register and commit it, citing *source* on its criterion when one is given."""
    k, rationale = test_kinds.kind(test.kind), test.rationale
    register = load(paths)
    register.tests.append(test)
    subject = f"Test added ({k.name}): {test.statement[:60]}"
    if source is None:
        sha = auto_commit(paths.root, subject=subject, body=f"id: {test.id}\nrationale: {rationale}",
                          paths=[_save(paths, register)])
        return test, sha
    from latris.operations.batch import batch, get_active_batch
    from latris.operations.evidence import add_evidence

    def cited() -> None:
        auto_commit(paths.root, subject=subject, paths=[_save(paths, register)])
        add_evidence(test.id, "criterion", source, origin="ai-proposed" if _actor.agent() else None,
                     root=paths.root)

    if get_active_batch() is not None:
        cited()
    else:
        with batch(paths.root, subject=subject):
            cited()
    return test, git.head_sha(paths.root)


def implied_independences(model_type: str | None = None, *, root: Path | None = None) -> list[dict[str, Any]]:
    """The independences the model's structure implies, as a person reads them, and the test that holds
    each against data when there is one: what there is to test before an effect is read from the structure."""
    from latris.operations.project import active_model_type
    from latris.operations.targets import names as target_names
    from latris.operations.test_kinds import independence

    paths = require_project(root)
    model_type = active_model_type(model_type, root=paths.root)
    why_not = independence.unable(model_type)
    if why_not:
        raise ValueError(why_not)
    names = target_names(paths)
    tested = {}
    for t in load(paths).tests:
        if t.independence is not None and t.retired is None and t.model_type == model_type:
            tested[(frozenset((t.observe.target_id, t.independence.of)), frozenset(t.independence.given))] = t.id
    out = []
    for x, y, given in independence.implied_basis(paths, model_type):
        words = f"{names.get(x, x)} is independent of {names.get(y, y)}"
        if given:
            words += f" given {', '.join(names.get(i, i) for i in given)}"
        out.append({"factor": x, "of": y, "given": given, "statement": words,
                    "labels": {i: names.get(i, i) for i in (x, y, *given)},
                    "test_id": tested.get((frozenset((x, y)), frozenset(given)))})
    return out


def add_implied_tests(
    dataset: str,
    *,
    maximum: float | None = None,
    measure: str | None = None,
    columns: dict[str, str] | None = None,
    rationale: str | None = None,
    model_type: str | None = None,
    root: Path | None = None,
) -> tuple[list[ModelTest], list[dict[str, str]], str | None]:
    """Write a test for each independence the structure implies that has none yet, all against one
    dataset and held to one threshold, in one commit. Returns the tests, what was skipped with why (a
    factor the dataset has no column for, a column that can't be measured), and the commit."""
    from latris.operations.batch import batch

    paths = require_project(root)
    todo = [r for r in implied_independences(model_type, root=paths.root) if not r["test_id"]]
    if maximum is None or not (rationale or "").strip():
        raise ValueError("say how large a partial correlation still counts as none (--max) and why "
                         "(--rationale): Latris sets no threshold")
    added: list[ModelTest] = []
    skipped: list[dict[str, str]] = []
    if not todo:
        return added, skipped, None
    before = git.head_sha(paths.root)
    with batch(paths.root, subject=f"Tests added: the independences the structure implies, against {dataset[:40]}"):
        for r in todo:
            try:
                test, _ = add_test(
                    "implied-independence", observe={"target": r["factor"]}, maximum=maximum, rationale=rationale,
                    independence={"dataset": dataset, "of": r["of"], "given": r["given"], "columns": columns or {},
                                  "measure": measure}, model_type=model_type, root=paths.root)
            except ValueError as exc:
                skipped.append({"statement": r["statement"], "why": str(exc)})
                continue
            added.append(test)
    after = git.head_sha(paths.root)
    return added, skipped, after if after != before else None


def add_library_checks(model_type: str, checks: list[tuple[LibraryCheck, str, str]],
                       root: Path | None = None) -> tuple[list[ModelTest], str | None]:
    """Record the checks a library model came with as tests of the project started from it, and run them:
    each ``(check, statement, rationale)``. They are imported, not anyone's expectation here: the library
    says what the source reports, and the project keeps being held to it as it is changed."""
    from latris.operations.predictors import MODEL

    paths = require_project(root)
    if not checks:
        return [], None
    register = load(paths)
    author = _actor.author(paths.root)
    added = [ModelTest(id=new_id("test"), model_type=model_type, kind="library-check", statement=statement,
                       observe=Observation(target_id=MODEL), criterion=Criterion(), rationale=rationale,
                       library=check, origin="imported", author=author)
             for check, statement, rationale in checks]
    register.tests.extend(added)
    auto_commit(paths.root, subject=f"Tests added: {len(added)} check{'s' if len(added) != 1 else ''} from the "
                f"library model {checks[0][0].library_id}", paths=[_save(paths, register)])
    _, sha = run_tests([t.id for t in added], root=paths.root)
    return added, sha


def _add_automatic(paths: ProjectPaths, register: ModelTestRegister) -> list[ModelTest]:
    """Add the verification tests this model can have and doesn't yet: one per kind and model type, when
    the type declares the check and this model has something for it to hold. One that was retired stays
    retired."""
    from latris.operations.predictors import MODEL
    from latris.operations.test_kinds import verification
    from latris.repo.yaml_io import load_model
    from latris.schema.project import ProjectFoundation

    have = {(t.model_type, t.kind) for t in register.tests}
    author = _actor.author(paths.root)
    added: list[ModelTest] = []
    for model_type in load_model(ProjectFoundation, paths.project_yaml).selected_model_types:
        for k in test_kinds.kinds():
            check = verification.declared(model_type, k.name) if k.automatic else None
            if check is None or (model_type, k.name) in have:
                continue
            if check.applies is not None and not check.applies(paths):
                continue
            added.append(ModelTest(
                id=new_id("test"), model_type=model_type, kind=k.name, statement=k.holds,
                observe=Observation(target_id=MODEL), criterion=Criterion(),
                rationale="Latris checks this of every model of the type that has it.",
                origin="computed", author=author,
            ))
    register.tests.extend(added)
    return added


_CRITERION_WORDS = ("expect", "min", "max", "equals", "tolerance", "rank", "than", "choice")


def edit_test(
    ref: str,
    *,
    statement: str | None = None,
    rationale: str | None = None,
    criterion: dict[str, Any] | None = None,
    root: Path | None = None,
) -> tuple[ModelTest, str]:
    """Change a test's statement, its rationale, or what its criterion says (``criterion``: any of
    ``expect``, ``min``, ``max``, ``equals``, ``tolerance``, ``rank``, ``than``, ``choice``; a key given as None is
    cleared, one left out is kept).

    A changed criterion is a different test: its earlier runs stop counting (it reads as not run, and the
    record says it was edited after a run), and a person's confirmation of it lapses, since what they
    confirmed is no longer what it says. When an AI agent changes it, the test is the agent's proposal
    from then on. What the test changes and reads isn't edited: write another test.
    """
    paths = require_project(root)
    register = load(paths)
    test = _find(ref, register)
    if test.retired is not None:
        raise ValueError(f"{test.id} is retired: a retired test isn't edited")
    if test_kinds.kind(test.kind).automatic:
        raise ValueError(f"a {test.kind} test is Latris's own check: there is nothing in it to edit (retire it "
                         "if it doesn't apply)")
    if test.library is not None and criterion:
        raise ValueError("this test is the library model's check: what it holds is the source's result, which "
                         "isn't edited here (retire it if the project no longer models the source)")
    if statement is None and rationale is None and not criterion:
        raise ValueError("say what to change: the statement, the rationale, or the criterion")
    unknown = sorted(set(criterion or {}) - set(_CRITERION_WORDS))
    if unknown:
        raise ValueError(f"a criterion has no {unknown[0]!r}; it can say: {', '.join(_CRITERION_WORDS)}")
    was, changed = definition(test), []
    generated = written_for_them(test, paths)
    if criterion:
        now: dict[str, Any] = {"expect": test.criterion.expect, "min": test.criterion.min,
                               "max": test.criterion.max, "equals": test.criterion.equals,
                               "rank": test.criterion.rank, "choice": test.criterion.choice}
        kept_than, kept_tolerance = "than" not in criterion, "tolerance" not in criterion
        now.update({k: v for k, v in criterion.items() if k not in ("than", "tolerance")})
        fresh = _criterion(paths, test.model_type, {**now, "tolerance": criterion.get("tolerance"),
                                                    "than": criterion.get("than")})
        if kept_than:
            fresh = fresh.model_copy(update={"than": test.criterion.than})
        if kept_tolerance:
            fresh = fresh.model_copy(update={"tolerance": test.criterion.tolerance,
                                             "tolerance_relative": test.criterion.tolerance_relative})
        test.criterion = Criterion.model_validate(fresh.model_dump())
        _prepare(test, paths)
    if definition(test) != was:
        changed.append("criterion")
        test.checked = None  # what a person confirmed is no longer what the test says
        if _actor.agent() is not None:  # an agent's criterion is an agent's proposal, whoever wrote the test
            stamp = _actor.written_by(paths.root)
            test.origin, test.source_id, test.agent = stamp["origin"], stamp.get("source_id"), stamp["agent"]
        if generated and statement is None:
            test.statement = _statement(test_kinds.kind(test.kind), test, paths)
    if statement is not None:
        if not statement.strip():
            raise ValueError("a test's statement can't be empty")
        test.statement = statement.strip()
        changed.append("statement")
    if rationale is not None:
        if not rationale.strip():
            raise ValueError("a test needs a rationale: why must the model behave this way?")
        test.rationale = rationale.strip()
        changed.append("rationale")
    if not changed:
        raise ValueError("nothing to change: the test already says that")
    sha = auto_commit(paths.root, subject=f"Test edited ({', '.join(changed)}): {test.statement[:50]}",
                      body=f"id: {test.id}", paths=[_save(paths, register)])
    return test, sha


def _questions_after(paths: ProjectPaths, results: list[tuple[ModelTest, ModelTestRun]]) -> Path | None:
    """Keep the questions latris raises about tests in step with their runs: one is opened when a test
    fails or can't decide, and answered when it passes."""
    log = _entries.load_entries(paths, Question)
    changed = False
    for test, run in results:
        open_ones = [q for q in log.entries
                     if q.target_id == test.id and q.concerns == "test_outcome" and q.stands]
        if run.outcome == "passed":
            for q in open_ones:
                q.closed = _actor.closure(paths.root, "answered", "The test passed when it was run again.")
                changed = True
        elif not open_ones:
            verb = "failed" if run.outcome == "failed" else "could not decide"
            log.entries.append(_entries.new_entry(
                Question, paths,
                statement=f"The test “{test.statement}” {verb}. {run.detail} Change the "
                          f"{'model' if test.subject is None else 'step'}, or accept the failure with a reason "
                          "(`latris test waive`).",
                target_id=test.id, origin="computed", source_id=None, agent=None,  # latris raised it
                concerns="test_outcome",
            ))
            changed = True
    return _entries.save_entries(paths, Question, log) if changed else None


def run_tests(
    refs: list[str] | None = None, *, stale_only: bool = False, steps: bool = False, root: Path | None = None
) -> tuple[list[Standing], str | None]:
    """Run the tests named (every active test when none is), or only those not run since something they
    read changed. Each run is recorded with the model it ran on. Returns where each test now stands and
    the commit (None when there was nothing to run). Anyone may run a test, an AI agent included.

    A test of a step runs the project's own step code, which only the command line does
    (docs/engineering/DATA.md → "Where it runs"): *steps* says the caller may, and only `latris test run`
    on the command line passes it. Without it (a route, a build, any other caller) a step test that is named
    is refused, and running every test leaves the step tests as they stand."""
    import latris

    paths = require_project(root)
    if not refs:
        # Running every test is when Latris looks things over for itself: has a library model this
        # project was started from changed since? Each difference becomes one open question, once.
        from latris.operations.imports import ask_about_changes

        ask_about_changes(root=paths.root)
    register = load(paths)
    try:  # the model as it is before this run writes anything
        commit, dirty = git.head_sha(paths.root), git.is_dirty(paths.root)
    except git.GitError:
        commit, dirty = None, False
    automatic = _add_automatic(paths, register) if not refs else []
    if automatic:
        _save(paths, register)
    chosen = _chosen(paths, register, refs, stale_only=stale_only, steps=steps)
    if not chosen:
        return [], None
    author, agent = _actor.author(paths.root), _actor.agent()
    paths.tests_dir.mkdir(parents=True, exist_ok=True)
    results: list[tuple[ModelTest, ModelTestRun]] = []
    for test in chosen:
        found = _run(test, paths)
        run = ModelTestRun(
            id=new_id("test-run"), test_id=test.id, outcome=found.outcome, measured=found.measured,
            baseline=found.baseline, units=found.units, series=found.series,
            baseline_series=found.baseline_series, detail=found.detail, contaminated=found.contaminated,
            definition=definition(test),
            model_fingerprint=_model_fingerprint(test, paths), commit=commit, uncommitted_changes=dirty,
            latris_version=latris.__version__, author=author, agent=agent,
        )
        # A series is written only when the run kept one: a run of a single value, or of a kind that keeps
        # none, is the line it was before runs kept a series.
        absent = {k for k in ("series", "baseline_series") if getattr(run, k) is None}
        dump_jsonl_append(run, paths.test_runs_jsonl, exclude=absent)
        results.append((test, run))
    touched = [paths.test_runs_jsonl] + ([paths.tests_yaml] if automatic else [])
    questions = _questions_after(paths, results)
    if questions is not None:
        touched.append(questions)
    counts = {o: sum(1 for _, r in results if r.outcome == o) for o in ("passed", "failed", "inconclusive")}
    said = ", ".join(f"{n} {o}" for o, n in counts.items() if n)
    sha = auto_commit(paths.root, subject=f"Tests run: {said}",
                      body="\n".join(f"{r.id}: {t.id} {r.outcome}" for t, r in results), paths=touched)
    ran = {t.id for t, _ in results}
    return [s for s in standings(root=paths.root) if s.test.id in ran], sha


def _chosen(paths: ProjectPaths, register: ModelTestRegister, refs: list[str] | None, *, stale_only: bool,
            steps: bool) -> list[ModelTest]:
    """The tests a run is of: those named (every active one when none is), without the step tests unless
    the caller may run a step's code, and only those waiting to be run when *stale_only*."""
    chosen = [_find(r, register) for r in refs] if refs else [t for t in register.tests if t.retired is None]
    retired = [t for t in chosen if t.retired is not None]
    if retired:
        raise ValueError(f"{retired[0].id} is retired: a retired test isn't run")
    if not steps:
        named = [t for t in chosen if t.subject is not None] if refs else []
        if named:
            raise ValueError(f"{named[0].id} is a test of a step: running it runs the project's own step code, "
                             f"which is done from the command line (`latris test run {named[0].id}`)")
        chosen = [t for t in chosen if t.subject is None]
    if stale_only:
        waiting = {s.test.id for s in standings(root=paths.root) if s.state == "not-run"}
        chosen = [t for t in chosen if t.id in waiting]
    return chosen


def _run(test: ModelTest, paths: ProjectPaths) -> test_kinds.Measured:
    if test.subject is not None:
        from latris.operations import step_tests

        return step_tests.run(test, paths)
    return test_kinds.kind(test.kind).run(test, paths)


def confirm_test(ref: str, *, root: Path | None = None) -> tuple[ModelTest, str]:
    """A person confirms a test: the second rung of the one ladder, as for anything else. An AI can
    propose a test, never confirm one."""
    from latris.operations.maturity import mark_checked

    paths = require_project(root)
    test = _find(ref, load(paths))
    _, sha = mark_checked(test.id, root=paths.root)
    return _find(test.id, load(paths)), sha


def waive_test(ref: str, rationale: str, *, root: Path | None = None) -> tuple[Decision, str]:
    """A person accepts a failure, with the reason: a decision about the test, shown beside the failure.
    The failure stays on the record. An AI can't waive."""
    _actor.require_person("Accepting a failed test")
    paths = require_project(root)
    s = standing(ref, root=paths.root)
    if s.state == "waived":
        raise ValueError(f"this failure is already accepted ({s.waiver.id})")  # type: ignore[union-attr]
    if s.state != "failed":
        raise ValueError(f"there is no failure to accept: the test is {state_words(s)}")
    decision, sha = _entries.add_entry(
        "decision", f"Accepted the failure of the test “{s.test.statement}”", rationale=rationale,
        target=s.test.id, attribute=WAIVER, root=paths.root,
    )
    log = _entries.load_entries(paths, Question)
    open_ones = [q for q in log.entries if q.target_id == s.test.id and q.concerns == "test_outcome" and q.stands]
    if open_ones:
        for q in open_ones:
            q.closed = _actor.closure(paths.root, "answered", f"The failure was accepted: {decision.rationale}")
        sha = auto_commit(paths.root, subject="Answered the question a failed test raised",
                          body=f"waiver: {decision.id}", paths=[_entries.save_entries(paths, Question, log)])
    return decision, sha


def retire_test(ref: str, rationale: str, *, root: Path | None = None) -> tuple[ModelTest, str]:
    """Take a test off the active list. It stays on the record with its runs."""
    paths = require_project(root)
    register = load(paths)
    test = _find(ref, register)
    if test.retired is not None:
        raise ValueError(f"{test.id} is already retired")
    rationale = (rationale or "").strip()
    if not rationale:
        raise ValueError("retiring a test needs a rationale: why does it no longer apply?")
    test.retired = Retirement(rationale=rationale, author=_actor.author(paths.root))
    sha = auto_commit(paths.root, subject=f"Test retired: {test.statement[:60]}",
                      body=f"id: {test.id}\nrationale: {rationale}", paths=[_save(paths, register)])
    return test, sha


def remove_test(ref: str, *, root: Path | None = None) -> tuple[ModelTest, str]:
    """Take a test that has never run off the record: a mistake, such as a test of the wrong factor. One
    that has run is retired instead, so its runs keep what they were runs of."""
    paths = require_project(root)
    register = load(paths)
    test = _find(ref, register)
    if any(r.test_id == test.id for r in runs(paths)):
        raise ValueError(f"{test.id} has been run, so it stays on the record: retire it "
                         f"(`latris test retire {test.id} --rationale \"...\"`)")
    register.tests = [t for t in register.tests if t.id != test.id]
    touched = [_save(paths, register)]
    # Evidence about the test describes it and goes with it; what was argued about it stays.
    evidence_file, _ = _entries.drop_evidence_about(paths, {test.id})
    if evidence_file is not None:
        touched.append(evidence_file)
    sha = auto_commit(paths.root, subject=f"Test removed: {test.statement[:60]}", body=f"id: {test.id}",
                      paths=touched)
    return test, sha


__all__ = [
    "Standing",
    "with_template_tests",
    "add_test",
    "confirm_test",
    "definition",
    "describe",
    "edit_test",
    "load",
    "remove_test",
    "retire_test",
    "run_tests",
    "runs",
    "standing",
    "standings",
    "state_words",
    "summary",
    "waive_test",
]
