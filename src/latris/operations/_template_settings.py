"""What a step template says about each of its settings, read from the template's own file.

A screen that offers a template as a form draws one field per setting, so each setting is described
precisely enough to draw the right one (docs/engineering/DATA.md → "Templates"). Nothing here is kept by
hand beside the template: the description comes from the function's signature and its docstring.

- **type**, from the annotation, one of ``SETTING_TYPES``. ``_Column`` (the file's own name for ``str``) is
  a column of the table the step reads and ``list[_Column]`` (or ``_Column | list[_Column]``) several;
  ``typing.Literal[...]`` is a ``choice`` among the values it lists; ``bool``, ``int``, ``float`` and ``str``
  are ``boolean``, ``integer``, ``number`` and ``text``. Anything wider that the annotation still spells out
  (a list, a mapping, ``object``, or a setting that takes one of two kinds) is ``value``: whatever YAML can
  write, as ``--set KEY=VALUE`` reads one, with the help line saying what to give. ``| None`` says the
  setting can be left out and changes nothing here.
- **default**, the signature's, unless the setting is required.
- **required** and **help**, from the docstring's ``Settings:`` list, one item per setting::

      Settings:

      - ``column`` (required): the column to rank.
      - ``method``: how tied values are ranked.

An annotation outside these forms, a setting with no item, or an item for no setting is an error naming
the template and the setting, which ``tests/step_templates/test_settings.py`` raises for every template.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from typing import Any

# The fields a form can draw. ``value`` is the widest: anything YAML can write.
SETTING_TYPES = ("column", "columns", "integer", "number", "text", "boolean", "choice", "value")

_SCALARS = {"bool": "boolean", "int": "integer", "float": "number", "str": "text"}
_WIDE = {"object", "list", "dict"}  # spelled out, and too wide for one kind of field
_ITEM = re.compile(r"^- ``(?P<name>\w+)``(?P<required> \(required\))?: (?P<help>\S.*)$")
_PLAIN = (str, int, float, bool, type(None))


@dataclass(frozen=True)
class Setting:
    """One setting of a template. ``default`` means nothing when ``required``; ``choices`` is None unless
    ``type`` is ``choice``."""

    name: str
    type: str
    default: Any
    required: bool
    choices: list[Any] | None
    help: str


def _members(node: ast.expr) -> list[ast.expr]:
    """The alternatives of ``A | B | None``, without ``None``."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _members(node.left) + _members(node.right)
    if isinstance(node, ast.Constant) and node.value is None:
        return []
    return [node]


def _is_literal(node: ast.expr) -> bool:
    """``typing.Literal`` (a template imports the module, so that it offers no name but its own), or ``Literal``."""
    return ((isinstance(node, ast.Attribute) and node.attr == "Literal" and isinstance(node.value, ast.Name)
             and node.value.id == "typing") or (isinstance(node, ast.Name) and node.id == "Literal"))


def _kind(node: ast.expr) -> tuple[str, list[Any] | None]:
    """One alternative of an annotation as a kind (a type, ``wide``, or ``unknown``) and a choice's values."""
    if isinstance(node, ast.Name):
        if node.id == "_Column":
            return "column", None
        if node.id in _SCALARS:
            return _SCALARS[node.id], None
        return ("wide" if node.id in _WIDE else "unknown"), None
    if isinstance(node, ast.Subscript) and _is_literal(node.value):
        items = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        if items and all(isinstance(i, ast.Constant) and isinstance(i.value, (str, int)) for i in items):
            return "choice", [i.value for i in items]  # type: ignore[attr-defined]
        return "unknown", None
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
        if node.value.id == "list" and isinstance(node.slice, ast.Name) and node.slice.id == "_Column":
            return "columns", None
        if node.value.id in ("list", "dict"):
            return "wide", None
    return "unknown", None


def setting_type(annotation: ast.expr | None) -> tuple[str, list[Any] | None]:
    """The type an annotation says, and a choice's values. ``ValueError`` when it says none of them."""
    if annotation is None:
        raise ValueError("has no annotation")
    kinds = [_kind(m) for m in _members(annotation)]
    names = {k for k, _ in kinds}
    if not kinds or "unknown" in names:
        raise ValueError(f"is annotated `{ast.unparse(annotation)}`, which is none of the types a setting has "
                         f"({', '.join(SETTING_TYPES)})")
    if len(kinds) == 1 and kinds[0][0] != "wide":
        return kinds[0]
    if names == {"column", "columns"}:
        return "columns", None
    if names == {"integer", "number"}:
        return "number", None
    return "value", None


def setting_items(doc: str) -> dict[str, tuple[bool, str]]:
    """The docstring's ``Settings:`` list: each setting's name → whether it is required, and its help, on
    one line. The list ends at the first line that is neither an item nor the indented rest of one."""
    lines = doc.splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.strip() == "Settings:")
    except StopIteration:
        return {}
    items: dict[str, tuple[bool, str]] = {}
    current: str | None = None
    for line in lines[start + 1:]:
        if not line.strip():
            if current is not None:
                break  # a blank line after an item: the list is over
            continue
        found = _ITEM.match(line)
        if found is not None:
            current = found["name"]
            if current in items:
                raise ValueError(f"lists the setting `{current}` twice under Settings")
            items[current] = (found["required"] is not None, found["help"].strip())
        elif current is not None and line.startswith("  "):
            required, text = items[current]
            items[current] = (required, f"{text} {line.strip()}")
        else:
            break
    return items


def _function(text: str, name: str) -> ast.FunctionDef:
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise ValueError(f"has no function `{name}`")


def read_settings(template: str, text: str, function: str, doc: str, defaults: dict[str, Any]) -> list[Setting]:
    """The settings of *function* in a template's file *text*: its keyword-only parameters, in order.
    *defaults* holds the default of each that has one. ``ValueError``, naming the template and the setting,
    when one isn't described as the module's docstring says."""
    items = setting_items(doc)
    out: list[Setting] = []
    arguments = _function(text, function).args
    for argument in arguments.kwonlyargs:
        name = argument.arg
        where = f"template `{template}`: the setting `{name}`"
        try:
            kind, choices = setting_type(argument.annotation)
        except ValueError as exc:
            raise ValueError(f"{where} {exc}") from None
        if name not in items:
            raise ValueError(f"{where} has no item under `Settings:` in the docstring (- ``{name}``: what to give)")
        required, text_ = items[name]
        default = defaults.get(name)
        if required and default is not None:
            raise ValueError(f"{where} is marked required and has the default {default!r}")
        if name not in defaults and not required:
            raise ValueError(f"{where} has no default and isn't marked required")
        if not isinstance(default, _PLAIN):
            raise ValueError(f"{where} has a default that isn't a plain value: {default!r}")
        if kind == "choice" and not required and default is not None and default not in (choices or []):
            raise ValueError(f"{where} has the default {default!r}, which isn't one of its choices")
        out.append(Setting(name=name, type=kind, default=None if required else default, required=required,
                           choices=choices, help=text_))
    extra = sorted(set(items) - {a.arg for a in arguments.kwonlyargs})
    if extra:
        raise ValueError(f"template `{template}`: the docstring's Settings list names {extra}, which the "
                         f"function doesn't take")
    return out
