"""``latris session …``: sessions with people, their activities and what was said. Built from the
operations' specs (``operations/specs/session/``), as the routes are.

Every operation of the group gets its command here, so a new session command needs no edit of this file:
how its result reads to a person is a function named for the command in a module of this package
(``start`` in any of them prints ``session start``'s result; a command with none prints its JSON, or a
line saying it is done)."""

from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Callable

import typer

from latris.cli._spec import command
from latris.operations.spec import load_group

app = typer.Typer(help="Sessions with people: workshops, interviews and elicitations, and what was said in them.",
                  no_args_is_help=True)

_humans: dict[str, Callable[..., None]] = {}
for _info in pkgutil.iter_modules(__path__):
    _module = importlib.import_module(f"{__name__}.{_info.name}")
    _humans.update({name: fn for name, fn in vars(_module).items() if callable(fn) and not name.startswith("_")
                    and getattr(fn, "__module__", None) == _module.__name__})

for _op in load_group("session"):
    command(app, _op.name, human=_humans.get(_op.cli[-1].replace("-", "_")))
