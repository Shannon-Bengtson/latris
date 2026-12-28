"""Each setting of a step template is described precisely enough to draw a form field for it (#381):
its type, whether it is required, its default, its choices and a line of help, all read from the
template's own signature and docstring (``operations/_template_settings.py``), never from a list kept
beside it. These hold every shipped template to that, and the reader to refusing what it can't express.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import re
from pathlib import Path

import pytest

import latris.step_templates as package
from latris.operations import recipe_edit
from latris.operations._template_settings import SETTING_TYPES, read_settings, setting_items, setting_type
from tests.step_templates._inputs import data_arguments, handed, is_grid_template

FOLDER = Path(package.__file__).parent
NAMES = sorted(p.stem for p in FOLDER.glob("*.py") if p.stem != "__init__")


# ── every shipped template ──


@pytest.mark.parametrize("name", NAMES)
def test_every_setting_has_a_type_and_a_help_line(name: str) -> None:
    """Reading a template raises when a setting's annotation is none of the types, or it has no help."""
    template = recipe_edit.get_template(name)
    function = getattr(importlib.import_module(f"latris.step_templates.{name}"), name)
    keyword_only = [p.name for p in inspect.signature(function).parameters.values() if p.kind is p.KEYWORD_ONLY]
    assert [s.name for s in template.settings] == keyword_only
    for s in template.settings:
        assert s.type in SETTING_TYPES
        assert s.help and "\n" not in s.help and s.help.endswith("."), f"{name}.{s.name}: {s.help!r}"
        assert (s.choices is not None) == (s.type == "choice")
        if s.type == "choice":
            assert s.choices and len(set(s.choices)) == len(s.choices)
    assert template.inputs == data_arguments(function)
    assert template.inputs == ["table"] or is_grid_template(function)
    assert template.summary.endswith(".") and "\n" not in template.summary


@pytest.mark.parametrize("name", NAMES)
def test_a_required_setting_is_one_the_template_asks_for(name: str) -> None:
    """``(required)`` in the docstring is held to the code: such a setting defaults to None (so leaving it
    out is answered by the template), the file has the message that says to give it, and a template is
    refused with no settings exactly when it has a required one."""

    module = importlib.import_module(f"latris.step_templates.{name}")
    source = inspect.getsource(module)
    function = getattr(module, name)
    template = recipe_edit.get_template(name)
    required = [s.name for s in template.settings if s.required]
    for setting in required:
        assert inspect.signature(function).parameters[setting].default is None
        assert re.search(rf"[Gg]ive {setting}[:=]", source), f"{name}: nothing says to give {setting}"
    try:
        function(*handed(function))
    except ValueError:
        assert required, f"{name} refuses a call with no settings, and marks none required"
    else:
        assert not required, f"{name} runs with no settings, and marks {required} required"


@pytest.mark.parametrize("name", NAMES)
def test_a_default_is_what_the_function_takes(name: str) -> None:
    function = getattr(importlib.import_module(f"latris.step_templates.{name}"), name)
    parameters = inspect.signature(function).parameters
    for s in recipe_edit.get_template(name).settings:
        if s.required:
            assert s.default is None
        else:
            assert s.default == parameters[s.name].default and type(s.default) is type(parameters[s.name].default)
            if s.type == "choice" and s.default is not None:
                assert s.default in s.choices


@pytest.mark.parametrize("name", NAMES)
def test_a_choice_is_a_value_the_code_names(name: str) -> None:
    """Each value a ``Literal`` lists is written somewhere in the file besides the signature: a choice the
    code never mentions is one it can't be accepting."""
    text = (FOLDER / f"{name}.py").read_text(encoding="utf-8")
    tree = ast.parse(text)
    function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    in_signature = {id(n) for a in function.args.kwonlyargs if a.annotation for n in ast.walk(a.annotation)}
    in_signature |= {id(n) for d in function.args.kw_defaults if d is not None for n in ast.walk(d)}
    docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                  if isinstance(n, (ast.FunctionDef, ast.Module)) and n.body and isinstance(n.body[0], ast.Expr)}
    named = {n.value for n in ast.walk(tree)
             if isinstance(n, ast.Constant) and id(n) not in in_signature and id(n) not in docstrings}
    for s in recipe_edit.get_template(name).settings:
        for choice in s.choices or []:
            assert choice in named, f"{name}.{s.name}: the code never names the choice {choice!r}"


def test_the_types_are_all_in_use_and_value_is_the_exception() -> None:
    """``value`` is the field of last resort: most settings get a field of their own."""
    types = [s.type for t in recipe_edit.list_templates() for s in t.settings]
    assert set(types) == set(SETTING_TYPES)
    assert types.count("value") < len(types) / 5


def test_the_answer_names_the_same_types_as_the_reader() -> None:
    from typing import get_args

    from latris.operations.specs.data.templates import TemplateSetting

    assert get_args(TemplateSetting.model_fields["type"].annotation) == SETTING_TYPES


# ── the reader ──


def _annotation(text: str) -> ast.expr:
    return ast.parse(text, mode="eval").body


@pytest.mark.parametrize(("annotation", "expected"), [
    ("_Column | None", ("column", None)),
    ("list[_Column]", ("columns", None)),
    ("_Column | list[_Column] | None", ("columns", None)),
    ("bool", ("boolean", None)),
    ("int | None", ("integer", None)),
    ("float", ("number", None)),
    ("int | float", ("number", None)),
    ("str | None", ("text", None)),
    ('Literal["first", "last"]', ("choice", ["first", "last"])),
    ('Literal["a"] | None', ("choice", ["a"])),
    ('typing.Literal["a", "b"] | None', ("choice", ["a", "b"])),
    ("Literal[1, 2]", ("choice", [1, 2])),
    ("object", ("value", None)),
    ("list | None", ("value", None)),
    ("list[str] | None", ("value", None)),
    ("dict[str, str]", ("value", None)),
    ("bool | list[bool]", ("value", None)),
    ("str | float", ("value", None)),
    ('list[Literal["year", "month"]] | None', ("value", None)),
])
def test_an_annotation_says_one_type(annotation: str, expected: tuple) -> None:
    assert setting_type(_annotation(annotation)) == expected


@pytest.mark.parametrize("annotation", ["pd.Series", "Any", "Series | None", "None", "Literal[x]", "Literal[1.5]",
                                        "tuple[str, str]", "Optional[str]", "Column", "other.Literal[1]"])
def test_an_annotation_outside_the_types_is_refused(annotation: str) -> None:
    with pytest.raises(ValueError, match="none of the types a setting has"):
        setting_type(_annotation(annotation))
    with pytest.raises(ValueError, match="no annotation"):
        setting_type(None)


def test_the_settings_list_is_read_from_the_docstring() -> None:
    doc = ("Do a thing.\n\nSettings:\n\n- ``column`` (required): the column\n  to work on, a long\n  line.\n"
           "- ``how``: the way.\n\nNot part of it:\n- ``later``: no.\n")
    assert setting_items(doc) == {"column": (True, "the column to work on, a long line."), "how": (False, "the way.")}
    assert setting_items("Do a thing, with no list.") == {}
    with pytest.raises(ValueError, match="twice"):
        setting_items("Settings:\n\n- ``a``: one.\n- ``a``: two.\n")


TEXT = '''
def made_up(table, *, column: _Column | None = None, how: {how} = "x", flag: bool = False):
    """Do."""
'''
DOC = "Do.\n\nSettings:\n\n- ``column`` (required): the column.\n- ``how``: the way.\n- ``flag``: yes or no.\n"
DEFAULTS = {"column": None, "how": "x", "flag": False}


def _read(text: str = TEXT.format(how='Literal["x", "y"]'), doc: str = DOC, defaults: dict | None = None):
    return read_settings("made_up", text, "made_up", doc, DEFAULTS if defaults is None else defaults)


def test_a_made_up_template_is_read() -> None:
    column, how, flag = _read()
    assert (column.name, column.type, column.required, column.default, column.choices) == (
        "column", "column", True, None, None)
    assert (how.type, how.required, how.default, how.choices, how.help) == ("choice", False, "x", ["x", "y"], "the way.")
    assert (flag.type, flag.default) == ("boolean", False)


def test_a_setting_the_types_cannot_express_fails_naming_it() -> None:
    with pytest.raises(ValueError, match=r"template `made_up`: the setting `how` is annotated `pd.Series`"):
        _read(TEXT.format(how="pd.Series"))
    with pytest.raises(ValueError, match=r"the setting `flag` has no annotation"):
        _read(TEXT.format(how="str").replace("flag: bool", "flag"))


def test_a_setting_with_no_help_line_fails_naming_it() -> None:
    with pytest.raises(ValueError, match=r"the setting `flag` has no item under `Settings:`"):
        _read(doc=DOC.replace("- ``flag``: yes or no.\n", ""))
    with pytest.raises(ValueError, match=r"the setting `column` has no item"):
        _read(doc="Do.")
    with pytest.raises(ValueError, match=r"names \['gone'\], which the function doesn't take"):
        _read(doc=DOC + "- ``gone``: not a setting.\n")


def test_required_and_default_must_agree() -> None:
    with pytest.raises(ValueError, match="`how` is marked required and has the default 'x'"):
        _read(doc=DOC.replace("- ``how``:", "- ``how`` (required):"))
    with pytest.raises(ValueError, match="`flag` has no default and isn't marked required"):
        _read(defaults={"column": None, "how": "x"})
    with pytest.raises(ValueError, match="`how` has the default 'z', which isn't one of its choices"):
        _read(defaults={**DEFAULTS, "how": "z"})
    with pytest.raises(ValueError, match="`flag` has a default that isn't a plain value"):
        _read(defaults={**DEFAULTS, "flag": []})
