"""What ran: a step's four identities and its fingerprint (docs/engineering/DATA.md → "What ran: four identities").

A step run is identified by its **data** (each input's fingerprint), its **settings** (its ``params``, and
the checks it lists with theirs), its **code** (the step's file, its checks' files and every project file
they import, directly or through others) and its **environment** (Python, the platform, every installed
distribution and its version), with the version of these rules (``RULES``). Their **fingerprint** is the
SHA-256 of one canonical JSON text of them all, so key order and how a number was written in YAML can't
change it.

The code is found by reading each file's imports (``ast``), never by running anything: an import that
names a file or a package folder under ``data/steps/`` (where a running step's imports are looked up) is
followed; anything else is an installed package, covered by the environment. What this can't see, code
loaded by a name worked out while the step runs and compiled libraries, is written once, in
``schema/recipes.py::CODE_NOTE``, and every record carries it.

The project's commit, and whether the step's files were uncommitted, are recorded beside the code but are
not part of the fingerprint: the run's own record is committed, so the commit moves on every run.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.metadata
import json
import platform
import re
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from latris.operations import pending_code
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.schema.fingerprint import fingerprint_from_hex
from latris.schema.recipes import CodeIdentity, Environment, Step

# The version of the runner's rules: what a fingerprint covers and how it is computed, and anything else
# that would make a stored result differ from what the runner makes now. Raise it when they change; every
# result stored before is then run again once. 2: a step that opens a file it wasn't handed, connects or
# starts a process is stopped (#395), so a result stored before may be one the runner now refuses.
RULES = 2


def canonical(value: Any) -> str:
    """*value* as one JSON text: keys sorted, no spaces, every number as Python writes it (``1.0`` and
    ``1.00`` in YAML are the same float, so the same text). ``1`` and ``1.0`` stay apart: a function can
    tell them apart."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=True)


def settings_of(step: Step) -> dict[str, Any]:
    """What a step's settings identity covers: its params, and each check it lists with its own params
    (a check decides whether the output may be read)."""
    return {"params": step.params,
            "checks": [{"check": c.check, "run": c.run, "params": c.params} for c in step.checks]}


# ── Code ──────────────────────────────────────────────────────────────────────────────────────────────


def _text_fingerprint(file: Path) -> str:
    """A code file's fingerprint: of its bytes with Windows line endings read as ``\\n``, so a checkout on
    another system is the same code."""
    return fingerprint_from_hex(hashlib.sha256(pending_code.read_bytes(file).replace(b"\r\n", b"\n")).hexdigest())


def _module_files(steps_dir: Path, dotted: str) -> list[tuple[Path, str]]:
    """The project files an import of *dotted* would load from *steps_dir*: each package's ``__init__.py``
    on the way and the module itself, with the module name each is loaded as. Empty when *dotted* isn't
    there (an installed package)."""
    parts = dotted.split(".")
    out: list[tuple[Path, str]] = []
    for i in range(1, len(parts) + 1):
        base = steps_dir.joinpath(*parts[:i])
        name = ".".join(parts[:i])
        if pending_code.is_file(base.with_suffix(".py")):
            out.append((base.with_suffix(".py"), name))
            break  # a module, not a package: nothing can be inside it
        if not base.is_dir():
            return out if i > 1 else []
        if pending_code.is_file(base / "__init__.py"):
            out.append((base / "__init__.py", name))
    return out


def _imported(file: Path, module: str | None, steps_dir: Path) -> list[tuple[Path, str]]:
    """The project files *file* imports, anywhere in it (inside a function too), read without running it.
    *module* is the name it is loaded as (None for a step's own file, which has no package)."""
    try:
        tree = ast.parse(pending_code.read_bytes(file), filename=str(file))
    except (SyntaxError, ValueError):
        return []  # a file that can't be read can't run either; the run says why
    is_package = file.name == "__init__.py"
    package = (module if is_package else module.rpartition(".")[0]) if module else None
    out: list[tuple[Path, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.extend(_module_files(steps_dir, alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                if not package:
                    continue  # a relative import in a file with no package fails when it runs
                parts = package.split(".") if package else []
                up = node.level - 1
                if up > len(parts):
                    continue
                base = ".".join(parts[:len(parts) - up] if up else parts)
                target = ".".join(p for p in (base, node.module or "") if p)
            else:
                target = node.module or ""
            if target:
                out.extend(_module_files(steps_dir, target))
            for alias in node.names:  # ``from pkg import mod`` may name a module
                if alias.name != "*":
                    out.extend(_module_files(steps_dir, ".".join(p for p in (target, alias.name) if p)))
    return out


def code_files(paths: ProjectPaths, entry_files: Iterable[Path]) -> list[Path]:
    """*entry_files* (a step's file and its checks') and every project file they import, directly or
    through others, in a stable order."""
    steps_dir = paths.data_steps_dir.resolve()
    seen: dict[Path, None] = {}
    todo: list[tuple[Path, str | None]] = [(f.resolve(), None) for f in entry_files]
    while todo:
        file, module = todo.pop()
        if file in seen or not pending_code.is_file(file):
            continue
        seen[file] = None
        todo.extend((f.resolve(), name) for f, name in _imported(file, module, steps_dir))
    return sorted(seen, key=lambda f: f.as_posix())


def code_identity(paths: ProjectPaths, entry_files: Iterable[Path], commit: str) -> CodeIdentity:
    """The code identity of a step whose own files are *entry_files*: each file by its path from ``data/``,
    the project's *commit*, and whether any of them is uncommitted."""
    data_dir = paths.data_dir.resolve()
    root = paths.root.resolve()
    files = code_files(paths, entry_files)
    return CodeIdentity(
        files={f.relative_to(data_dir).as_posix(): _text_fingerprint(f) for f in files},
        commit=commit,
        uncommitted=not commit or git.paths_uncommitted(paths.root, [f.relative_to(root).as_posix() for f in files]),
    )


# ── Environment ───────────────────────────────────────────────────────────────────────────────────────


def _normalised(name: str) -> str:
    """A distribution's name as packaging normalises it (PEP 503): lower case, runs of ``-_.`` as ``-``."""
    return re.sub(r"[-_.]+", "-", name).lower()


def environment() -> Environment:
    """Where steps run now: Python, the platform, and every installed distribution with its version (the
    first found of each name, as an import would find it)."""
    packages: dict[str, str] = {}
    for dist in importlib.metadata.distributions():
        name = dist.metadata["Name"] if dist.metadata else None
        if name:
            packages.setdefault(_normalised(name), dist.version)
    return Environment(
        python=platform.python_version(), implementation=sys.implementation.name,
        platform=f"{sys.platform}-{platform.machine().lower()}", packages=dict(sorted(packages.items())),
    )


# ── The fingerprint ───────────────────────────────────────────────────────────────────────────────────


def fingerprint(step: Step, inputs: Mapping[str, str], code: CodeIdentity, env: Environment) -> str:
    """A step run's fingerprint: its four identities and ``RULES``, as one canonical text, hashed. The
    commit and whether anything was uncommitted aren't in it (the module says why). The rules of a
    table's fingerprint are in it too: a table fingerprinted by other rules is another identity."""
    from latris.operations._table_identity import RULES as table_rules

    identity = {
        "rules": RULES,
        "table_rules": table_rules.decode("utf-8"),
        "run": step.run,
        "data": dict(inputs),
        "settings": settings_of(step),
        "code": code.files,
        "environment": env.model_dump(mode="json"),
    }
    return fingerprint_from_hex(hashlib.sha256(canonical(identity).encode("utf-8")).hexdigest())
