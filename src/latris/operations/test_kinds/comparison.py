"""Comparison tests: the model's result against a result from somewhere else.

``published-value`` holds an output to a value a source reports. The source is a reference in the project's
library, cited as evidence on the test's criterion (``operations/model_tests.add_test(source=…)``), so the
citation is shown, checked and carried like any other. Design: ``docs/engineering/MODEL_TESTING.md`` →
"Comparison tests".

``agreement`` holds two model types of one project to agree. Every type is drawn from one model map, so
the same question can be asked of two of them: each side says what to change and what to read in its own
terms (``ModelTest.other``), and the test holds the two outputs to move the same way, or, with a
tolerance, to take the same value. When what each side reads is a choice (a decision tree's best option, a
Markov model's best strategy, an MCDA's top option), it holds them to the same ranking: the two choose the
same option, by its name.
"""

from __future__ import annotations

from latris.operations.test_kinds import Kind, Measured, Options, register
from latris.operations.test_kinds import behaviour as b
from latris.repo.layout import ProjectPaths
from latris.schema.model_tests import Criterion, ModelTest, Setup

STEP = "test.comparison"


def _prepare(test: ModelTest, paths: ProjectPaths) -> b._Reader:
    c = test.criterion
    if c.equals is None:
        raise ValueError("a published value test says the value the source reports")
    if c.tolerance is None:
        raise ValueError("a published value test says how close counts: a tolerance, as an amount (0.5) or a "
                         "share of the value (1%)")
    if c.tolerance_relative and c.equals == 0:
        raise ValueError("a tolerance that is a share of zero allows nothing: give it as an amount")
    return b._prepare(test, paths, uses=("equals", "tolerance"))


def _check(test: ModelTest, paths: ProjectPaths) -> None:
    _prepare(test, paths)


def _run(test: ModelTest, paths: ProjectPaths) -> Measured:
    changed = bool(test.setup.changes)
    try:
        reader = _prepare(test, paths)
        got = reader.read(changed=changed)
    except ValueError as exc:
        return b._could_not_run(exc)
    want = test.criterion.equals
    assert want is not None
    held = abs(got - want) <= b._allowed(test)
    detail = (f"It is {reader.shown(got)}; the source reports {reader.shown(want)}"
              f"{b._tolerance(test, reader.units)}.")
    return Measured("passed" if held else "failed", detail, got, None, reader.units,
                    series=reader.series(changed=changed))


def _words(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    c = test.criterion
    want = b.number(c.equals) if c.equals is not None else ""
    return b._changes(test, names), f"{b._observed(test, names)} is {want}, as the source reports{b._tolerance(test)}"


PUBLISHED_VALUE = register(Kind(
    name="published-value", step=STEP, title="Published value",
    holds="An output is within a stated tolerance of a value a source reports.",
    unable=b.unable, prepare=_check, run=_run, words=_words, cites=True,
    options=Options(required=("observe", "equals", "tolerance", "source"), optional=(*b.READS, *b.SETUP),
                    edits=("equals", "tolerance")),
))


# ── agreement between two model types ────────────────────────────────


def _type_name(model_type: str) -> str:
    from latris.schema.model_types import get_model_type

    try:
        return get_model_type(model_type).display_name
    except (KeyError, ValueError):
        return model_type


def _sides(test: ModelTest) -> tuple[ModelTest, ModelTest]:
    """The test as two tests of one model type each: this one's side, and the other's."""
    o = test.other
    assert o is not None
    bare = Criterion()
    return (test.model_copy(update={"other": None, "criterion": bare}),
            test.model_copy(update={"model_type": o.model_type, "setup": Setup(changes=o.changes),
                                    "observe": o.observe, "other": None, "criterion": bare}))


def _prepare_agreement(test: ModelTest, paths: ProjectPaths) -> tuple[b._Reader, b._Reader]:
    c, o = test.criterion, test.other
    if o is None:
        raise ValueError("an agreement test names the other model type and what to read there")
    if o.model_type == test.model_type:
        raise ValueError("an agreement test is between two model types: this names the same one twice")
    why_not = b.unable(o.model_type)
    if why_not:
        raise ValueError(why_not)
    b._refuse(test, uses=("tolerance",))  # what the kind has no use for
    mine, theirs = _sides(test)
    here, there = b._Reader(mine, paths, choice=None), b._Reader(theirs, paths, choice=None)
    if here.choice or there.choice:
        _prepare_same_choice(test, here, there)
    elif c.same_choice:
        raise ValueError("neither output is a choice any more, so the two can't choose the same option")
    elif c.tolerance is None and not (test.setup.changes and o.changes):
        raise ValueError("an agreement test says what must agree: change an input on each side (the two "
                         "outputs must then move the same way), give a tolerance (they must take the "
                         "same value), or read a choice on each side (they must choose the same option)")
    return here, there


def _prepare_same_choice(test: ModelTest, here: b._Reader, there: b._Reader) -> None:
    """Refuse two choices that can't be held to the same option."""
    a, z = _names(test)
    if not (here.choice and there.choice):
        number, option = (z, a) if here.choice else (a, z)
        raise ValueError(f"the output read in {option} is the option it chooses and the one read in {number} is "
                         "a number: read the choice on both sides, or a number on both")
    if test.criterion.tolerance is not None:
        raise ValueError("two choices are the same option or they aren't: a tolerance has nothing to allow")
    mine, theirs = b._options(here), b._options(there)
    if mine and theirs and not any(b._same(m, t) for m in mine for t in theirs):
        raise ValueError(f"the two model types name no option alike ({a}: {', '.join(mine)}; {z}: "
                         f"{', '.join(theirs)}), so they could never choose the same one: give the options the "
                         "same names in both")


def _check_agreement(test: ModelTest, paths: ProjectPaths) -> None:
    here, there = _prepare_agreement(test, paths)
    differ = _different_units(here, there) if test.criterion.tolerance is not None else None
    if differ:
        raise ValueError(differ)
    # The words are written without the model, so the test itself says which agreement it is.
    test.criterion.same_choice = bool(here.choice)


def _different_units(here: b._Reader, there: b._Reader) -> str | None:
    def plain(units: str | None) -> str:
        return "" if (units or "") == "dimensionless" else units or ""  # a probability is a pure number too

    if plain(here.units) == plain(there.units):
        return None
    return (f"the two outputs are in different units ({here.units or 'none'} and {there.units or 'none'}): "
            "they can move the same way, but not take the same value")


def _run_agreement(test: ModelTest, paths: ProjectPaths) -> Measured:
    try:
        here, there = _prepare_agreement(test, paths)
        if here.choice:
            return _same_choice(test, here, there)
        return _same_value(test, here, there) if test.criterion.tolerance is not None \
            else _same_way(test, here, there)
    except ValueError as exc:
        return b._could_not_run(exc)


def _names(test: ModelTest) -> tuple[str, str]:
    assert test.other is not None
    return _type_name(test.model_type), _type_name(test.other.model_type)


def _same_choice(test: ModelTest, here: b._Reader, there: b._Reader) -> Measured:
    a, z = _names(test)
    mine, theirs = here.chosen(), there.chosen()
    if b._same(mine, theirs):
        return Measured("passed", f"{a} and {z} both choose {mine}.")
    return Measured("failed", f"{a} chooses {mine}; {z} chooses {theirs}.")


def _same_way(test: ModelTest, here: b._Reader, there: b._Reader) -> Measured:
    a, z = _names(test)
    before = here.read(changed=False), there.read(changed=False)
    after = here.read(changed=True), there.read(changed=True)
    moved = b._moved(before[0], after[0]), b._moved(before[1], after[1])
    detail = (f"In {a} it {b._MOVED[moved[0]]} ({here.shown(before[0])} to {here.shown(after[0])}); "
              f"in {z} it {b._MOVED[moved[1]]} ({there.shown(before[1])} to {there.shown(after[1])}).")
    return Measured("passed" if moved[0] == moved[1] else "failed", detail, after[0], after[1], here.units)


def _same_value(test: ModelTest, here: b._Reader, there: b._Reader) -> Measured:
    c, o = test.criterion, test.other
    assert c.tolerance is not None and o is not None
    differ = _different_units(here, there)
    if differ:
        raise ValueError(differ)
    a, z = _names(test)
    mine, other = here.read(changed=bool(test.setup.changes)), there.read(changed=bool(o.changes))
    allowed = c.tolerance * max(abs(mine), abs(other)) if c.tolerance_relative else c.tolerance
    detail = (f"It is {here.shown(mine)} in {a} and {there.shown(other)} in {z}: "
              f"{b.number(abs(mine - other))} apart{_within(test, here.units)}.")
    return Measured("passed" if abs(mine - other) <= allowed else "failed", detail, mine, other, here.units)


def _within(test: ModelTest, units: str | None = None) -> str:
    c = test.criterion
    if c.tolerance is None:
        return ""
    if c.tolerance_relative:
        return f" (within {b.number(c.tolerance * 100)}% of the larger)"
    return b._tolerance(test, units)


def _words_agreement(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    o = test.other
    if o is None:
        return b._changes(test, names), b._observed(test, names)
    mine, theirs = _sides(test)
    a, z = _type_name(test.model_type), _type_name(o.model_type)
    setup = "; ".join(f"{b._changes(side, names)} in {name}"
                      for side, name in ((mine, a), (theirs, z)) if side.setup.changes)
    if test.criterion.same_choice:
        how = "are the same option"
    else:
        how = "move the same way" if test.criterion.tolerance is None else f"take the same value{_within(test)}"
    return setup, f"{b._observed(mine, names)} in {a} and {b._observed(theirs, names)} in {z} {how}"


AGREEMENT = register(Kind(
    name="agreement", step=STEP, title="Agreement between model types",
    holds="Two model types of the project say the same: two outputs move the same way, take the same value, "
          "or (two choices) are the same option.",
    unable=b.unable, prepare=_check_agreement, run=_run_agreement, words=_words_agreement,
    # Whether it also needs a tolerance, or a change on each side, depends on what each side reads (two choices
    # need neither), so neither is required here; the test is refused when it can't hold as written.
    options=Options(required=("observe", "with_type"),
                    note="What must agree depends on what each side reads: two choices need nothing more; two "
                         "numbers in the same units take the same value within a tolerance, or move the same way "
                         "when an input is changed on each side.",
                    optional=(*b.READS, *b.SETUP, "with_observe", "with_cell", "with_metric", "with_state",
                              "with_change", "with_set", "with_do", "tolerance"),
                    edits=("tolerance", "clear")),
))
