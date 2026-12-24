"""A person's review of a step: what it covers, and whether it still stands
(docs/engineering/DATA.md → "Trust"; docs/engineering/PROVENANCE.md → "One ladder").

A step's ``checked`` is a review of its **definition**: its code (the step's file, its checks' files and
every project file they import, as ``operations/step_identity.py`` identifies a step's code; a function's
docstring is part of its file), its settings, its checks and its key. ``definition`` is the fingerprint of
those. A review records it, and stands while the step still has it: an edit to the code in an editor
clears the review exactly as ``latris data step set`` does, though nothing ran in between.

The environment is not part of it, or every upgrade would clear every review. A review made with a run of
the step at hand names that run, whose record holds the versions; when the step's latest run used others,
``versions_note`` says which, and the review stands.

This module says what a review is and reads one. The rung a step is on is ``operations/maturity.py``'s to
work out, as for everything else, and it asks here.
"""

from __future__ import annotations

import contextlib
import hashlib
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Literal

from latris.operations import _actor, step_identity
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import iter_jsonl
from latris.schema.fingerprint import fingerprint_from_hex
from latris.schema.recipes import CodeIdentity, Environment, Review, Step, StepRun

How = Literal["code", "behaviour"]
HOW_WORDS = {"code": "by reading its code", "behaviour": "by its behaviour"}
_LISTED = 3  # how many differing packages a note names before it counts the rest


def _code(paths: ProjectPaths, step: Step) -> dict[str, str]:
    """The step's code as its runs identify it: each file by its path from ``data/`` and its fingerprint."""
    entries = [paths.data_dir / step.file, *(paths.data_dir / c.file for c in step.checks if c.file)]
    return dict(step_identity.code_identity(paths, [e for e in entries if e.is_file()], "").files)


def definition(paths: ProjectPaths, step: Step, *, ref: str | None = None) -> str:
    """The fingerprint of what a review of *step* covers: the function it runs and its code, its settings
    (its ``params``, and each check it lists with its own), and its key. Not its name, what it reads, its
    provenance or the environment.

    With *ref*, of the step's code as committed there, read without a checkout: *step* is then the step as
    that commit's recipe has it, so a ladder read at another version says how the step stood there."""
    if ref is not None:
        with _code_at(paths, ref) as there:
            return definition(there, step)
    text = step_identity.canonical({
        "run": step.run, "key": list(step.key), **step_identity.settings_of(step), "code": _code(paths, step),
    })
    return fingerprint_from_hex(hashlib.sha256(text.encode("utf-8")).hexdigest())


@contextlib.contextmanager
def _code_at(paths: ProjectPaths, ref: str) -> Iterator[ProjectPaths]:
    """The project's step code as committed at *ref*, written to a temporary folder laid out as a project's
    is, so a step's code is found and its imports followed there exactly as they are in the working files."""
    steps = paths.data_steps_dir.relative_to(paths.root).as_posix()
    with tempfile.TemporaryDirectory() as held:
        there = Path(held)
        for rel in git.list_files(paths.root, ref, [steps]):
            file = there / rel
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(git.show_file(paths.root, ref, rel), encoding="utf-8", newline="")
        yield ProjectPaths(there)


def _runs(paths: ProjectPaths, step: Step) -> list[StepRun]:
    """The step's recorded runs, oldest first."""
    return [run for run in iter_jsonl(StepRun, paths.data_runs_jsonl) if run.step_id == step.id]


def _ran_as_defined(paths: ProjectPaths, step: Step, run: StepRun) -> bool:
    """Whether *run* ran the step as it is defined now: the same function, settings, checks and code.

    Told by the run's own fingerprint (``step_identity.fingerprint``), worked out again for the step as it
    is now with the data and the environment that run had: it matches only when everything else it covers
    (the function named, the settings, each check with its own, every code file) is what ran. A step's key
    isn't in it and needn't be: a run doesn't read the key, which only tells a view which row is which."""
    if not run.succeeded or run.fingerprint is None or run.environment is None:
        return False
    now = step_identity.fingerprint(step, run.inputs, CodeIdentity(files=_code(paths, step)), run.environment)
    return now == run.fingerprint


def make(paths: ProjectPaths, step: Step, how: str | None, *, recipe: str = "") -> Review:
    """The review a person makes of *step* now. *how* is ``code`` (they read it) or ``behaviour`` (they
    looked at what a run of it did), and a review by behaviour needs a successful run of the step as it is
    defined now. Only a person reviews (``_actor.check`` refuses a session an AI agent drives)."""
    if how not in HOW_WORDS:
        raise ValueError(
            "say how you reviewed the step: `--how code` (you read its code) or `--how behaviour` "
            "(you looked at what a run of it did: `latris data view`)"
        )
    current = [run for run in _runs(paths, step) if _ran_as_defined(paths, step, run)]
    if how == "behaviour" and not current:
        raise ValueError(
            f"step {step.name!r} has no successful run as it is defined now, so there is no behaviour to have "
            f"reviewed: run it first (`latris data run {recipe or '<recipe>'}`), look at what it did "
            f"(`latris data view {recipe or '<recipe>'} {step.name}`), then review it"
        )
    made = _actor.check(paths.root)
    assert made is not None
    return Review(author=made.author, at=made.at, given_in=made.given_in, how=how,  # type: ignore[arg-type]
                  definition=definition(paths, step), run_id=current[-1].id if current else None)


def stands(paths: ProjectPaths, step: Step, *, ref: str | None = None) -> bool:
    """Whether the step's review still covers it: there is one, and the definition is the one reviewed.
    With *ref*, whether it covered the step as committed there (``definition``)."""
    return step.checked is not None and step.checked.definition == definition(paths, step, ref=ref)


def _differences(then: Environment, now: Environment) -> tuple[list[tuple[str, str, str]], list[tuple[str, str, str]]]:
    """(what, its version then, its version now) for each part of the environment that differs: Python and
    the platform, then the packages by name."""
    base = [(what, a, b) for what, a, b in (("Python", then.python, now.python),
                                            ("the platform", then.platform, now.platform)) if a != b]
    packages = []
    for name in sorted(then.packages.keys() | now.packages.keys()):
        a, b = then.packages.get(name), now.packages.get(name)
        if a != b:
            packages.append((name, a or "not installed", b or "not installed"))
    return base, packages


def versions_note(paths: ProjectPaths, step: Step) -> str:
    """What to say when the step's latest run used other versions than the run it was reviewed with;
    nothing when they are the same, or when either isn't on record."""
    review = step.checked
    if review is None or review.run_id is None:
        return ""
    runs = _runs(paths, step)
    reviewed = next((run for run in runs if run.id == review.run_id), None)
    latest = runs[-1] if runs else None
    if reviewed is None or latest is None or reviewed.environment is None or latest.environment is None:
        return ""
    base, packages = _differences(reviewed.environment, latest.environment)
    if not base and not packages:
        return ""
    # Python and the platform are always named; then the first packages, and how many more there are.
    named = "; ".join(f"{what} {a} then, {b} in its latest run" for what, a, b in [*base, *packages[:_LISTED]])
    more = len(packages) - _LISTED
    return (f"reviewed under other versions than its latest run used ({named}"
            + (f"; and {more} more package{'' if more == 1 else 's'}" if more > 0 else "") + ")")


def words(paths: ProjectPaths, step: Step, base: str) -> str:
    """A step's review for a reader. *base* is the check as every thing words it ("checked by R. Haddad on
    2026-12-04"); this adds how it was made, that it no longer stands when the step has changed since, and
    the versions when the latest run used others."""
    review = step.checked
    if review is None:
        return base
    said = f"{base}, {HOW_WORDS[review.how]}" if review.how in HOW_WORDS else base
    if not stands(paths, step):
        return f"{said}; the step has changed since, so the check no longer stands"
    note = versions_note(paths, step)
    return f"{said}; {note}" if note else said
