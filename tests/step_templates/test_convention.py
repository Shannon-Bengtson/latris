"""Every step template follows the convention its package states (``latris/step_templates/__init__.py``).

A template is copied into people's projects, so each file must stand alone: one public function named
as the file, ``TEMPLATE`` and ``VERSION``, no import of ``latris``, settings keyword-only.
"""

from __future__ import annotations

import ast
import importlib
import inspect
from pathlib import Path

import pytest

import latris.step_templates as package
from tests.step_templates._inputs import handed, is_grid_template

FOLDER = Path(package.__file__).parent
NAMES = sorted(p.stem for p in FOLDER.glob("*.py") if p.stem != "__init__")


def test_there_are_templates():
    assert NAMES


@pytest.mark.parametrize("name", NAMES)
def test_a_template_stands_alone(name: str):
    tree = ast.parse((FOLDER / f"{name}.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{name} imports from its package: a copied template can't"
            assert not (node.module or "").startswith("latris"), f"{name} imports latris"
        elif isinstance(node, ast.Import):
            assert not any(a.name.startswith("latris") for a in node.names), f"{name} imports latris"
    imported = {
        (n.module or "").split(".")[0] if isinstance(n, ast.ImportFrom) else a.name.split(".")[0]
        for n in ast.walk(tree)
        if isinstance(n, (ast.Import, ast.ImportFrom))
        for a in (n.names if isinstance(n, ast.Import) else [n])
    }
    # pandas, and of Python's own library only what a signature or a number needs; and shapely, which a
    # template that is handed shapes works with, imported inside its function, so that listing the templates
    # needs no shapes library (latris#372)
    at_top = {
        (n.module or "").split(".")[0] if isinstance(n, ast.ImportFrom) else a.name.split(".")[0]
        for n in tree.body
        if isinstance(n, (ast.Import, ast.ImportFrom))
        for a in (n.names if isinstance(n, ast.Import) else [n])
    }
    assert imported <= {"__future__", "numbers", "math", "typing", "pandas", "shapely"}, \
        f"{name} imports {imported}: pandas only"
    assert "shapely" not in at_top, f"{name} imports shapely at its top: import it inside the function"


@pytest.mark.parametrize("name", NAMES)
def test_a_template_is_one_function_with_its_name_and_version(name: str):
    module = importlib.import_module(f"latris.step_templates.{name}")
    assert name == module.TEMPLATE
    assert isinstance(module.VERSION, int) and not isinstance(module.VERSION, bool) and module.VERSION >= 1
    public = [
        n
        for n, v in vars(module).items()
        if inspect.isfunction(v) and v.__module__ == module.__name__ and not n.startswith("_")
    ]
    assert public == [name]
    function = getattr(module, name)
    assert function.__doc__, f"{name} must say what it does and every choice it makes"
    params = list(inspect.signature(function).parameters.values())
    data = [p for p in params if p.kind is not inspect.Parameter.KEYWORD_ONLY]
    assert data and all(p.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD for p in data)  # the table, or grids
    assert params[:len(data)] == data, f"{name}: data arguments come first"
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in params[len(data):]), \
        f"{name}: settings are keyword-only"
    assert len(data) == 1 or is_grid_template(function), f"{name}: a table template takes one table"


@pytest.mark.parametrize("name", NAMES)
def test_a_missing_setting_is_answered_with_what_to_give(name: str):
    """Left out, a required setting is a ValueError saying what to give, never Python's TypeError."""

    function = getattr(importlib.import_module(f"latris.step_templates.{name}"), name)
    given = handed(function)
    try:
        out = function(*given)
    except ValueError as exc:
        assert "give" in str(exc).lower(), exc
    else:
        assert isinstance(out, type(given[0]))  # every setting has a default


@pytest.mark.parametrize("name", [n for n in NAMES if is_grid_template(
    getattr(importlib.import_module(f"latris.step_templates.{n}"), n))])
def test_a_grid_template_refuses_a_table_saying_to_give_a_grid(name: str):
    import pandas as pd

    function = getattr(importlib.import_module(f"latris.step_templates.{name}"), name)
    tables = [pd.DataFrame({"a": [1.0]}) for _ in handed(function)]
    with pytest.raises(ValueError, match="as a grid"):
        function(*tables, first_year=2000, last_year=2000) if name == "climatology" else function(*tables)


# The words the founder settled for the templates' settings (latris#357, 2026-12-18): the library's
# one vocabulary, so a template never brings in a second word for something the library already names.
RETIRED = {"target": "into", "reason": "rationale", "func": "statistic", "aggregate": "statistic"}


@pytest.mark.parametrize("name", NAMES)
def test_a_template_uses_the_library_words(name: str):
    assert not name.startswith("drop_"), f"{name}: the library says remove_, never drop_"
    function = getattr(importlib.import_module(f"latris.step_templates.{name}"), name)
    params = inspect.signature(function).parameters
    for old, new in RETIRED.items():
        assert old not in params, f"{name}: the setting {old!r} is {new!r}"
    if "into" in params:
        assert "overwrite" in params, f"{name}: a template that adds a column takes into and overwrite together"


@pytest.mark.parametrize("name", NAMES)
def test_a_true_or_false_setting_is_checked(name: str):
    """A setting whose default is true or false is refused unless it is one of the two: ``"no"`` and
    ``1`` are truthy, and a template that read them as true would overwrite a column it was told not to."""
    module = importlib.import_module(f"latris.step_templates.{name}")
    source = inspect.getsource(module)
    for setting, param in inspect.signature(getattr(module, name)).parameters.items():
        if isinstance(param.default, bool):
            assert f"isinstance({setting}, bool)" in source, f"{name}: {setting} is never checked to be True or False"
