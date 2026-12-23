"""Each user-facing operation, described once: the CLI command, the server route and the chat tool are built
from the description (#155).

An operation is a function ``fn(inputs, ctx)`` with a declaration::

    @operation("interpret.show", cli="interpret show", route=("GET", "/api/interpret/sections/{section}"),
               step="interpret.interpretation", output=SectionView)
    def show(inp: ShowInput, ctx: OpContext) -> SectionView: ...

- ``inputs`` is a pydantic model, read from the function's first parameter: the one definition of the
  operation's options, their defaults, validation and help. A field's CLI form is declared on the field
  (``Arg`` for a positional argument, ``Opt`` for an option's flags); the route takes the fields named in its
  path from the path, the others from the query string (``GET``) or the JSON body.
- ``output`` is the one shape of its result. The CLI's ``--json`` prints ``{"result": …}`` (with
  ``"commit_sha"`` for a change); the route answers the result itself for a read, and
  ``{"result": …, "commit_sha": …}`` for a change. Both serialise it with ``to_json``, so they are the same
  (``tests/test_operation_parity.py``).
- ``ctx`` (``OpContext``) carries what the surface knows and the operation shouldn't look for itself: the
  project root, which surface called, and who is acting (a person, or an AI agent driving the CLI, and
  whether that agent says the person confirmed). Identity rules apply through it on every surface.
- ``step`` is the operation's place in the workflow (``schema/workflow.py``).

Specs live in ``operations/specs/<group>.py`` and import nothing heavy at module level, so building the CLI
stays quick. ``cli/_spec.py`` and ``server/routes/_spec.py`` are the two adapters; a group's CLI module keeps
only how a result reads to a person (``human``).
"""

from __future__ import annotations

import dataclasses
import datetime
import enum
import importlib
import inspect
import pkgutil
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Generic, Literal, TypeVar, get_type_hints

from pydantic import BaseModel, Field

from latris.operations import identity

T = TypeVar("T")

Method = Literal["GET", "POST", "PUT", "PATCH", "DELETE"]


@dataclass(frozen=True)
class OpContext:
    """What the surface knows about this call. ``agent`` is the AI agent driving the CLI (None for a person,
    and always None on the server: the app is used by a signed-in person)."""

    root: Path | None = None
    surface: Literal["cli", "server", "test"] = "test"
    agent: str | None = None
    confirmed_by_person: bool = False

    def by(self, value: str | None) -> str:
        """A ``by`` left unset: ``ai`` when an agent is acting, else ``human``."""
        return identity.default_by(value, self.agent, detect=False)

    def require_person(self, action: str) -> None:
        """Refuse ``action`` (it records a person's judgement) when an agent acts without the person's say."""
        identity.require_person(self.confirmed_by_person, action, self.agent, detect=False)


@dataclass(frozen=True)
class Done(Generic[T]):
    """What a change returns: its result and the commit it made (None when nothing changed)."""

    result: T
    commit_sha: str | None


@dataclass(frozen=True)
class Operation:
    name: str
    cli: tuple[str, ...]
    route: tuple[Method, str] | None
    step: str
    inputs: type[BaseModel]
    output: Any
    fn: Callable[[Any, OpContext], Any]
    mutates: bool
    summary: str
    help: str
    needs_project: bool = True
    person: bool = False  # it can record a person's judgement: the CLI offers --confirmed-by-person
    fails_when: Callable[[Any], int] | None = None  # the CLI's exit code for a result (0: success)
    # Inputs the parity test runs it with; a function giving them when they come from a registry.
    examples: tuple[Mapping[str, Any], ...] | Callable[[], Sequence[Mapping[str, Any]]] = ()
    path_params: tuple[str, ...] = field(default=())

    def example_inputs(self) -> list[Mapping[str, Any]]:
        return list(self.examples() if callable(self.examples) else self.examples)

    def call(self, inputs: Mapping[str, Any] | BaseModel, ctx: OpContext) -> Any:
        inp = inputs if isinstance(inputs, BaseModel) else self.inputs(**inputs)
        return self.fn(inp, ctx)


OPERATIONS: dict[str, Operation] = {}


def operation(
    name: str,
    *,
    cli: str,
    route: tuple[Method, str] | None,
    step: str,
    output: Any = None,
    mutates: bool = False,
    needs_project: bool = True,
    person: bool = False,
    fails_when: Callable[[Any], int] | None = None,
    examples: Sequence[Mapping[str, Any]] | Callable[[], Sequence[Mapping[str, Any]]] = (),
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Declare an operation (see the module's docstring). The function's first parameter's annotation is its
    inputs model; its docstring's first paragraph is its summary, the whole its help."""

    def register(fn: Callable[..., Any]) -> Callable[..., Any]:
        hints = get_type_hints(fn)
        first = next(iter(inspect.signature(fn).parameters))
        inputs = hints[first]
        if not (isinstance(inputs, type) and issubclass(inputs, BaseModel)):
            raise TypeError(f"{name}: the first parameter must be annotated with a pydantic model")
        if name in OPERATIONS:
            raise ValueError(f"operation {name!r} is declared twice")
        doc = inspect.cleandoc(fn.__doc__ or "")
        path_params = tuple(re.findall(r"{(\w+)}", route[1])) if route else ()
        for p in path_params:
            if p not in inputs.model_fields:
                raise ValueError(f"{name}: the route's {{{p}}} is not one of its inputs")
        OPERATIONS[name] = Operation(
            name=name, cli=tuple(cli.split()), route=route, step=step, inputs=inputs,
            output=output if output is not None else hints.get("return", Any), fn=fn, mutates=mutates,
            summary=doc.split("\n\n")[0].replace("\n", " "), help=doc, needs_project=needs_project,
            person=person, fails_when=fails_when, examples=examples if callable(examples) else tuple(examples),
            path_params=path_params,
        )
        return fn

    return register


def load_all() -> dict[str, Operation]:
    """Every operation: imports each module in ``operations/specs``.

    For tests (the parity guard).
    """
    from latris.operations import specs

    for info in pkgutil.iter_modules(specs.__path__):
        importlib.import_module(f"{specs.__name__}.{info.name}")
    return OPERATIONS


def load_group(group: str) -> list[Operation]:
    """The operations of one group (``interpret``), in the order they are declared."""
    importlib.import_module(f"latris.operations.specs.{group}")
    return [op for op in OPERATIONS.values() if op.name.split(".")[0] == group]


# ── A field's CLI form ─────────────────────────────────────────────────────────────────────────────────


def Arg(default: Any = ..., *, help: str = "", metavar: str | None = None, **kw: Any) -> Any:  # noqa: A002, N802
    """A field the CLI takes as a positional argument."""
    return Field(default, description=help, json_schema_extra={"cli": {"arg": True, "metavar": metavar}}, **kw)


def Opt(default: Any = None, *flags: str, help: str = "", hidden: bool = False, **kw: Any) -> Any:  # noqa: A002, N802
    """A field the CLI takes as an option. ``flags`` are its names (default: ``--field-name``)."""
    return Field(default, description=help,
                 json_schema_extra={"cli": {"flags": list(flags), "hidden": hidden}}, **kw)


def RouteOnly(default: Any = None, *, help: str = "", **kw: Any) -> Any:  # noqa: A002, N802
    """A field only the route's body or query carries: the command has no option for it. For a field a route
    goes on accepting after the command dropped its option."""
    return Field(default, description=help, json_schema_extra={"cli": {"route_only": True}}, **kw)


def cli_form(info: Any) -> dict[str, Any]:
    extra = info.json_schema_extra if isinstance(info.json_schema_extra, dict) else {}
    return dict(extra.get("cli") or {})


class NoInput(BaseModel):
    """An operation that takes nothing."""


# ── The text forms the CLI gives ───────────────────────────────────────────────────────────────────────
# A CLI option gives text; the route gives JSON. A field's before-validator accepts both, so the inputs model
# stays the one definition. These are the forms more than one group uses.


def split_commas(value: Any) -> Any:
    """``"a,b"`` or ``["a,b", "c"]`` as ``["a", "b", "c"]``; anything else passes through."""
    if isinstance(value, str):
        value = [value]
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return [p.strip() for v in value for p in v.split(",") if p.strip()]
    return value


def name_equals(value: Any, what: str = "each") -> Any:
    """``["Name=value", …]`` (a repeated option) as ``{"Name": "value"}``; a dict passes through. The last
    ``=`` splits, so a name may hold one."""
    if not isinstance(value, list):
        return value
    out: dict[str, str] = {}
    for item in value:
        if "=" not in str(item):
            raise ValueError(f"{what} must be 'Name=value', got {item!r}")
        k, v = str(item).rsplit("=", 1)
        out[k.strip()] = v.strip()
    return out


# ── One serialiser for both surfaces ──────────────────────────────────────────────────────────────────


def to_json(value: Any) -> Any:
    """``value`` as JSON-ready data: what the CLI's ``--json`` prints and the route answers."""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return to_json({f.name: getattr(value, f.name) for f in dataclasses.fields(value)})
    if isinstance(value, list | tuple):
        return [to_json(v) for v in value]
    if isinstance(value, dict):
        return {str(k): to_json(v) for k, v in value.items()}
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, enum.Enum):
        return to_json(value.value)
    if isinstance(value, datetime.datetime | datetime.date):
        return value.isoformat()
    if isinstance(value, set | frozenset):
        return [to_json(v) for v in sorted(value, key=str)]
    return value


def unpack(out: Any) -> tuple[Any, str | None, bool]:
    """(result, commit_sha, is_change) of what an operation returned."""
    if isinstance(out, Done):
        return out.result, out.commit_sha, True
    return out, None, False
