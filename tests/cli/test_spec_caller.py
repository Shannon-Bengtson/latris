"""A command registered from an operation belongs to the module that registered it, found cheaply.

``cli/_spec.command`` gives the command's callback the caller's module. It read that with
``inspect.stack()``, which looks up the source of every frame on the stack: for the few hundred commands
that made importing the CLI take more than twice as long (#533). The caller's frame alone says it.
"""

from __future__ import annotations

import inspect

import pytest
import typer

from latris.cli import _spec


def test_a_command_is_of_the_module_that_registered_it_and_the_stack_is_not_walked(monkeypatch: pytest.MonkeyPatch):
    def walked(*args: object, **kwargs: object) -> None:
        raise AssertionError("registering a command walked the whole stack (inspect.stack)")

    monkeypatch.setattr(inspect, "stack", walked)
    app = typer.Typer()
    _spec.command(app, "node.list")
    (registered,) = app.registered_commands
    assert registered.callback is not None
    assert registered.callback.__module__ == __name__
