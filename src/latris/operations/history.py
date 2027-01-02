"""Undo and redo, as steps through what a person did: each person steps through their own actions.

History is append-only: an undo is a new commit that reverts a person's action
(and the bookkeeping commits that followed from it); a redo is a new commit
that reverts that undo. Nothing is reset or rewritten.

Where the steps are is read from the log, so it needs no state of its own and
survives a restart:

- An **undo commit** carries ``Undo-Of: <sha>``; a **redo commit** carries
  ``Redo-Of: <undo sha>``.
- A **bookkeeping commit** (``Bookkeeping: derived`` — a view re-projected, the
  model's elements mapped into a model type when it opens) is never a step by
  itself: it belongs to the action before it and is undone with it.
- Any other commit is an action. A new action clears what could be redone.
- A merge, the commit that created an alternative, and the first commit are
  floors: undo doesn't go past them.

The steps are the caller's own (the person ``_actor.author`` names, told apart by
their email): another person's actions are skipped, and a new action by someone
else leaves the caller's redo as it was. Alone in a project, that is every action.
When a later change, by anyone, builds on the action to undo, undo refuses and
names who made it and what it was.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from latris.operations._actor import author as _author
from latris.operations.commit import BOOKKEEPING_TRAILER, auto_commit
from latris.repo import git
from latris.repo.project import require_project

UNDO_TRAILER = "Undo-Of"
REDO_TRAILER = "Redo-Of"
_WALK_LIMIT = 300
_SEP = "\x1f"
_END = "\x1e"


class NothingToUndo(ValueError):
    """There is no step to undo (or redo) from here."""


class CannotUndo(ValueError):
    """The step can't be reverted cleanly (later changes build on it)."""


@dataclass
class _Commit:
    sha: str
    parents: list[str]
    subject: str
    undo_of: str
    redo_of: str
    bookkeeping: bool
    author_name: str = ""
    author_email: str = ""


@dataclass
class _Step:
    sha: str
    subject: str
    bookkeeping: list[str] = field(default_factory=list)  # oldest first


@dataclass
class HistoryStatus:
    """What undo and redo would do next: the action's subject, or None when there is none."""

    undo: str | None
    redo: str | None


def _plain(subject: str) -> str:
    """The action's own subject, whatever undo/redo wrapped it in."""
    while True:
        for prefix in ("Undo: ", "Redo: "):
            if subject.startswith(prefix):
                subject = subject[len(prefix):]
                break
        else:
            return subject


def _log(root: Path) -> list[_Commit]:
    """The first-parent log from HEAD, newest first."""
    fmt = _SEP.join(
        [
            "%H",
            "%P",
            "%s",
            f"%(trailers:key={UNDO_TRAILER},valueonly,separator=%x20)",
            f"%(trailers:key={REDO_TRAILER},valueonly,separator=%x20)",
            f"%(trailers:key={BOOKKEEPING_TRAILER},valueonly,separator=%x20)",
            "%an",
            "%ae",
        ]
    ) + _END
    out = git.log_text(root, fmt, limit=_WALK_LIMIT, first_parent=True)
    commits: list[_Commit] = []
    for record in out.split(_END):
        record = record.strip("\n")
        if not record:
            continue
        sha, parents, subject, undo_of, redo_of, bookkeeping, name, email = record.split(_SEP)
        commits.append(
            _Commit(
                sha,
                parents.split(),
                subject,
                undo_of.strip(),
                redo_of.strip(),
                bool(bookkeeping.strip()),
                name.strip(),
                email.strip(),
            )
        )
    return commits


def _caller(root: Path) -> tuple[str, str]:
    """Who is asking: (name, email) of the responsible person, email lower-cased."""
    person = _author(root)
    return person.name.strip(), (person.email or "").strip().lower()


def _by(c: _Commit, caller: tuple[str, str]) -> bool:
    """Whether the caller made this commit: the same email, or the same name when the caller has none."""
    name, email = caller
    if email:
        return c.author_email.lower() == email
    return c.author_name == name


def _stacks(root: Path) -> tuple[list[_Step], list[_Step]]:
    """(what the caller can undo, what the caller can redo), each with the next step last.

    Only the caller's own actions are steps. Another person's action doesn't clear the caller's redo, and
    bookkeeping belongs to the action before it only when that action is the caller's.
    """
    caller = _caller(root)
    log = _log(root)
    on_alternative = git.current_branch(root) != git.DEFAULT_BRANCH
    since_floor: list[_Commit] = []
    for c in log:
        if len(c.parents) != 1 or (on_alternative and c.subject.startswith("Created alternative:")):
            break
        since_floor.append(c)
    undo: list[_Step] = []
    redo: list[_Step] = []
    mine = False  # whether the last commit that wasn't bookkeeping was the caller's
    for c in reversed(since_floor):
        if c.bookkeeping:
            if mine and undo:
                undo[-1].bookkeeping.append(c.sha)
            continue
        mine = _by(c, caller)
        if not mine:
            # Someone else's step. Only when it undid or redid one of the caller's (history written before
            # undo was per person) does it change the caller's stacks: that step is no longer there to take.
            if c.undo_of:
                undo[:] = [s for s in undo if s.sha != c.undo_of]
            elif c.redo_of:
                redo[:] = [s for s in redo if s.sha != c.redo_of]
            continue
        if c.undo_of:
            if undo:
                undo.pop()
            redo.append(_Step(c.sha, _plain(c.subject)))
        elif c.redo_of:
            if redo:
                redo.pop()
            undo.append(_Step(c.sha, _plain(c.subject)))
        else:
            undo.append(_Step(c.sha, c.subject))
            redo.clear()
    return undo, redo


def status(root: Path | None = None) -> HistoryStatus:
    paths = require_project(root)
    undo, redo = _stacks(paths.root)
    return HistoryStatus(undo=undo[-1].subject if undo else None, redo=redo[-1].subject if redo else None)


def _in_the_way(root: Path, shas: list[str]) -> _Commit | None:
    """The newest later commit on this version's line that changed a file one of ``shas`` changed: the
    change that keeps them from being reverted. None when there is none to name."""
    fmt = _END + _SEP.join(["%H", "%an", "%s"])  # the names follow each record, so it starts with the mark
    out = git.log_text(root, fmt, limit=_WALK_LIMIT, first_parent=True, name_only=True)
    records: list[tuple[str, str, str, set[str]]] = []  # newest first
    for record in out.split(_END):
        head, _, names = record.strip("\n").partition("\n")
        parts = head.split(_SEP)
        if len(parts) == 3:
            records.append((*parts, {n.strip() for n in names.splitlines() if n.strip()}))  # type: ignore[arg-type]
    wanted = set(shas)
    later = []
    touched: set[str] = set()
    for sha, name, subject, files in records:
        if sha in wanted:
            touched |= files
            wanted.discard(sha)
            if not wanted:
                break
        elif wanted == set(shas):  # still above the newest of them
            later.append((sha, name, subject, files))
    for sha, name, subject, files in later:
        if files & touched:
            return _Commit(sha, [], subject, "", "", False, name, "")
    return None


def _revert(root: Path, shas: list[str], *, subject: str, trailer: str) -> str:
    """Revert ``shas`` (given newest first) as one commit."""
    try:
        git.revert_staged(root, shas)
    except git.GitError as exc:
        blocker = _in_the_way(root, shas)
        if blocker is None:
            message = "This change can't be taken back by itself: later changes build on it."
        else:
            message = (
                "This change can't be taken back by itself: a later change builds on it "
                f'({blocker.author_name}: "{_plain(blocker.subject)}").'
            )
        raise CannotUndo(message) from exc
    try:
        return auto_commit(root, subject=subject, paths=[], trailers=[trailer], allow_empty=True)
    finally:
        # ``revert --no-commit`` leaves a sequencer state behind; the commit above ends it.
        git.revert_done(root)


def undo(root: Path | None = None) -> tuple[str, str]:
    """Take back the last action. Returns (new commit sha, the action's subject)."""
    paths = require_project(root)
    steps, _ = _stacks(paths.root)
    if not steps:
        raise NothingToUndo("Nothing more to undo on this version.")
    step = steps[-1]
    sha = _revert(
        paths.root,
        [*reversed(step.bookkeeping), step.sha],
        subject=f"Undo: {step.subject}",
        trailer=f"{UNDO_TRAILER}: {step.sha}",
    )
    return sha, step.subject


def redo(root: Path | None = None) -> tuple[str, str]:
    """Put back the last action undone. Returns (new commit sha, the action's subject)."""
    paths = require_project(root)
    _, steps = _stacks(paths.root)
    if not steps:
        raise NothingToUndo("Nothing to redo.")
    step = steps[-1]
    sha = _revert(
        paths.root,
        [step.sha],
        subject=f"Redo: {step.subject}",
        trailer=f"{REDO_TRAILER}: {step.sha}",
    )
    return sha, step.subject
