"""The CLI adapter: a Typer command built from an operation's spec (``operations/spec.py``).

``command(app, "interpret.show", human=render)`` registers the operation's command on ``app`` (the group's
Typer app). Its options and arguments come from the operation's inputs model; ``--json`` prints
``{"result": …, "commit_sha": …}`` from ``spec.to_json``, otherwise ``human(result)`` prints it for a person
(no ``human``: the result as indented JSON, or a one-line note of a change).
"""

from __future__ import annotations

import inspect
import json
import sys
import types
import typing
from collections.abc import Callable
from enum import Enum
from pathlib import Path
from typing import Any, Literal, get_args, get_origin

import typer
from rich.console import Console

from latris.cli._errors import handle_cli_errors
from latris.cli._output import json_mode, write_json
from latris.operations import identity
from latris.operations.spec import OPERATIONS, OpContext, Operation, cli_form, load_group, to_json, unpack

console = Console()

_SCALARS = (str, int, float, bool, Path)


def _unwrap_optional(annotation: Any) -> Any:
    if get_origin(annotation) in (typing.Union, types.UnionType):
        rest = [a for a in get_args(annotation) if a is not type(None)]
        if len(rest) == 1:
            return rest[0]
    return annotation


def _choices(values: tuple[Any, ...]) -> type[Enum]:
    """A ``Literal``'s values as the Enum Typer offers as choices (its members are turned back into the values
    before the inputs model sees them)."""
    return Enum("Choice", {str(v): str(v) for v in values}, type=str)  # type: ignore[return-value]


def _plain(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def _typer_type(annotation: Any) -> tuple[Any, dict[str, Any]]:
    """(the annotation Typer is given, extra keyword arguments for its parameter)."""
    ann = _unwrap_optional(annotation)
    origin = get_origin(ann)
    if origin is Literal:
        return _choices(get_args(ann)), {}
    if origin is dict:
        return list[str], {}  # 'key=value', repeated; the inputs model's validator makes the dict
    if origin in (list, tuple, set):
        (inner,) = get_args(ann)[:1] or (str,)
        inner = _unwrap_optional(inner)
        if get_origin(inner) is Literal:
            return list[_choices(get_args(inner))], {}  # type: ignore[misc]
        # As text: the inputs model converts it, and a field may take a text form ("0.1,0.9", "x:y").
        return list[str], {}
    if isinstance(ann, type) and issubclass(ann, Enum):
        return ann, {}
    if ann in _SCALARS:
        return ann, {}
    return str, {}


def _flag_names(name: str, form: dict[str, Any]) -> list[str]:
    return list(form.get("flags") or []) or ["--" + name.replace("_", "-")]


def _parameters(op: Operation) -> list[inspect.Parameter]:
    params: list[inspect.Parameter] = []
    for name, info in op.inputs.model_fields.items():
        form = cli_form(info)
        if form.get("route_only"):
            continue
        ann, extra = _typer_type(info.annotation)
        required = info.is_required()
        default: Any = ... if required else info.get_default(call_default_factory=True)
        if isinstance(default, Enum):
            default = default.value
        if isinstance(default, list | tuple | set | dict) and not default:
            default = None
        help_text = info.description or ""
        if form.get("arg"):
            param = typer.Argument(default, help=help_text, metavar=form.get("metavar") or name.upper(),
                                   show_default=not required,
                                   **extra)
        else:
            param = typer.Option(default, *_flag_names(name, form), help=help_text, hidden=bool(form.get("hidden")),
                                 **extra)
        params.append(inspect.Parameter(name, inspect.Parameter.KEYWORD_ONLY, default=param, annotation=ann))
    if op.person:
        params.append(inspect.Parameter(
            "confirmed_by_person", inspect.Parameter.KEYWORD_ONLY, annotation=bool,
            default=typer.Option(False, "--confirmed-by-person",
                                 help="For AI agents: the person reviewed this themselves and asked you to record "
                                 "it. Not needed when a person runs the command."),
        ))
    return params


def _default_human(result: Any, sha: str | None) -> None:
    if sha is not None:
        console.print(f"[green]done[/green] · commit [cyan]{sha[:10]}[/cyan]")
        return
    console.print(json.dumps(to_json(result), indent=2, ensure_ascii=False), markup=False, highlight=False)


def invoke(op: Operation, given: dict[str, Any], *, human: Callable[..., None] | None,
           confirmed_by_person: bool = False) -> None:
    """Run ``op`` with ``given`` from the command line and print what it gave: ``--json``, or ``human``."""
    takes_sha = human is not None and len(inspect.signature(human).parameters) > 1
    ctx = OpContext(root=None, surface="cli", agent=identity.detected_agent(),
                    confirmed_by_person=confirmed_by_person)
    result, sha, changed = unpack(op.call(given, ctx))
    if json_mode():
        payload: dict[str, Any] = {"result": to_json(result)}
        if changed:
            payload["commit_sha"] = sha
        write_json(payload)
    elif human is None:
        _default_human(result, sha if changed else None)
    elif takes_sha:
        human(result, sha)
    else:
        human(result)
    code = op.fails_when(result) if op.fails_when else 0
    if code:
        raise typer.Exit(code=code)


def build(op: Operation, *, human: Callable[..., None] | None, module: str) -> Callable[..., None]:
    """The command's callback: parse, one call, one print."""

    def callback(**kwargs: Any) -> None:
        confirmed = bool(kwargs.pop("confirmed_by_person", False))
        given = {k: _plain(v) for k, v in kwargs.items() if v is not None}
        invoke(op, given, human=human, confirmed_by_person=confirmed)

    callback.__signature__ = inspect.Signature(_parameters(op))  # type: ignore[attr-defined]
    callback.__name__ = op.name.split(".", 1)[-1].replace("-", "_").replace(".", "_")  # a top-level one: its name
    callback.__qualname__ = callback.__name__
    callback.__module__ = module
    callback.__doc__ = op.help
    callback.__latris_place__ = op.step  # type: ignore[attr-defined]
    callback.__latris_operation__ = op.name  # type: ignore[attr-defined]
    return callback


def build_with_file(op: Operation, *, human: Callable[..., None] | None, module: str, field: str,
                    file: Any, name_field: str | None = None) -> Callable[..., None]:
    """``build``, plus a file the command reads into the operation's ``field`` ('-' reads stdin): a route
    has no file to read, so the operation takes the text. ``file`` is the ``typer.Option`` or
    ``typer.Argument`` that names it; ``name_field`` is the input that takes the file's name when not given."""
    base = build(op, human=human, module=module)
    from_file = inspect.Parameter("from_file", inspect.Parameter.KEYWORD_ONLY, annotation=str, default=file)

    def callback(**kwargs: Any) -> None:
        confirmed = bool(kwargs.pop("confirmed_by_person", False))
        path = kwargs.pop("from_file", None)
        given = {k: _plain(v) for k, v in kwargs.items() if v is not None}
        if path:
            given[field] = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
            if name_field and path != "-":
                given.setdefault(name_field, Path(path).name)
        invoke(op, given, human=human, confirmed_by_person=confirmed)

    params = list(base.__signature__.parameters.values())  # type: ignore[attr-defined]
    callback.__signature__ = inspect.Signature([from_file, *params])  # type: ignore[attr-defined]
    for attr in ("__name__", "__qualname__", "__module__", "__doc__", "__latris_place__", "__latris_operation__"):
        setattr(callback, attr, getattr(base, attr))
    return callback


def command(app: typer.Typer, name: str, *, human: Callable[..., None] | None = None, hidden: bool = False) -> None:
    """Register operation ``name``'s command on ``app`` (its group's Typer app; the command's name is the
    last word of the operation's ``cli``). ``human(result)`` or ``human(result, commit_sha)`` prints it for a
    person."""
    if name not in OPERATIONS:
        load_group(name.split(".")[0])
    op = OPERATIONS[name]
    # The caller's module, read from its frame alone: inspect.stack() looks up every frame's source file too,
    # which made importing the CLI several times slower (#533).
    module = sys._getframe(1).f_globals.get("__name__", __name__)
    app.command(op.cli[-1], hidden=hidden)(handle_cli_errors(build(op, human=human, module=module)))


def argv(op: Operation, inputs: dict[str, Any]) -> list[str]:
    """The command line that calls ``op`` with ``inputs`` (without ``latris``): its words, then its
    arguments in field order, then its options. What the parity test and the docs' examples use."""
    out = list(op.cli)
    fields = op.inputs.model_fields
    for name, info in fields.items():
        if cli_form(info).get("arg") and name in inputs:
            value = inputs[name]
            out += [str(v) for v in value] if isinstance(value, list | tuple) else [str(value)]
    for name, info in fields.items():
        form = cli_form(info)
        if form.get("arg") or name not in inputs or inputs[name] is None:
            continue
        flag = _flag_names(name, form)[0]
        value = inputs[name]
        if isinstance(value, bool):
            on, _, off = flag.partition("/")
            if value:
                out.append(on)
            elif off:
                out.append(off)
        elif isinstance(value, dict):
            for k, v in value.items():
                out += [flag, f"{k}={v}"]
        elif isinstance(value, list | tuple):
            for v in value:
                out += [flag, str(v)]
        else:
            out += [flag, str(value)]
    return out
