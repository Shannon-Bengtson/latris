"""Checks and gates (#152): each module imports on its own, nothing reaches into another's private names, and
only surfaces and checkpoints read gates."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "latris"

MODULES = [
    "latris.operations.checks.structure",
    "latris.operations.checks.integrity",
    "latris.operations.checks.coherence",
    "latris.operations.gates",
    "latris.operations.gates.communicate",
    "latris.operations.gates.stages",
    "latris.operations.interpret",
    "latris.operations.completeness",
    "latris.operations.checkpoints",
]


@pytest.mark.parametrize("module", MODULES)
def test_each_module_imports_alone(module: str) -> None:
    """No import cycle: each imports in a fresh interpreter, first."""
    out = subprocess.run([sys.executable, "-c", f"import {module}"], capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr


def _imports(path: Path) -> list[tuple[str, str]]:
    """(module, name) for every ``from latris... import name`` in a file, at any depth."""
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("latris"):
            found += [(node.module, a.name) for a in node.names]
    return found


def _module_of(path: Path) -> str:
    rel = path.relative_to(SRC.parent).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


WATCHED = ("latris.operations.checks", "latris.operations.gates", "latris.operations.interpret",
           "latris.operations.completeness")


def test_no_private_imports_across_checks_gates_and_interpret() -> None:
    """Nothing imports a private name (``_x``) of the checks, the gates, interpret or completeness from
    outside its own module."""
    bad = []
    for path in SRC.rglob("*.py"):
        here = _module_of(path)
        for module, name in _imports(path):
            if module.startswith(WATCHED) and name.startswith("_") and module != here:
                bad.append(f"{here}: from {module} import {name}")
    assert bad == []


def test_only_surfaces_and_checkpoints_read_gates() -> None:
    """Gates read checks and the interpretation; nothing below them reads gates back, except prose generation's
    refusal (``interpret.generate_prose`` calls ``gates.enforce``) and the completeness item source."""
    # operations.specs.gate declares the gate's command and route: a surface too.
    allowed = ("latris.cli.", "latris.server.", "latris.operations.specs.gate", "latris.operations.gates",
               "latris.operations.checkpoints",
               "latris.operations.interpret", "latris.operations.completeness")
    readers = {
        _module_of(path)
        for path in SRC.rglob("*.py")
        for module, _name in _imports(path)
        if module.startswith("latris.operations.gates") or (module == "latris.operations" and _name == "gates")
    }
    assert {m for m in readers if not m.startswith(allowed)} == set()


def test_no_readiness_module() -> None:
    """Three concepts: checks, gates and the ladder. The old readiness module is gone."""
    assert not (SRC / "operations" / "readiness.py").exists()
    assert not (SRC / "operations" / "handover.py").exists()
