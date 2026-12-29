"""A new model type is one module plus the central entries, and nothing else (latris#153).

ARCHITECTURE.md → "Adding a formalism" says a type plugs in through one module in
``operations/formalisms/`` and a few central entries, with no shared file edited. This holds the claim:
it copies the package, adds a small type to the copy *only* through those places, and then, in a fresh
interpreter on the copy,

- uses the type the whole way through the commands every type shares (capabilities, the surface
  manifest, selecting it, roles, the structure check, a range, global sensitivity and the tornado it
  gets for declaring an uncertainty problem, the report);
- runs the wiring guards against the copy (every type fully wired, in the help, no type named in shared
  code).

If this fails after a change to shared code, that code has grown a per-type table: move it onto
``Formalism`` or derive it from the registry. If it fails because a type now needs a new central
entry, add the entry to ``ENTRIES`` here and to the list in ARCHITECTURE.md in the same change.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

# ── the type's own module ────────────────────────────────────────────

TOY = '''"""A tally: factors marked as parts, each worth 1, and their total. The smallest type with a result."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations.checks.problem import Problem
from latris.operations.formalisms import Formalism, register
from latris.operations.uncertainty_problem import Problem as UncertaintyProblem
from latris.operations.uncertainty_problem import ProblemSource

CELL = "toy:value"


def _parts(paths) -> dict[str, str]:
    from latris.repo.yaml_io import load_model, load_model_or_default
    from latris.schema import Substrate
    from latris.schema.roles import RoleSet

    labels = {e.id: e.label for e in load_model(Substrate, paths.conceptual_yaml).entities}
    roles = load_model_or_default(RoleSet, paths.role_path("toy"))
    return {e.target_id: labels[e.target_id] for e in roles.entries if e.value == "part" and e.target_id in labels}


def _problems(root: Path) -> list[Problem]:
    from latris.repo.layout import ProjectPaths

    if _parts(ProjectPaths(root)):
        return []
    return [Problem(None, "toy_no_parts", "The tally has no parts yet.")]


def _problem(paths, _options) -> UncertaintyProblem:
    from latris.operations import ranges

    parts = _parts(paths)
    given = {k: v for k, v in ranges.by_key("toy", paths).items() if k.split("|")[0] in parts}
    keys = sorted(given)
    points = {f"{i}|{CELL}": 1.0 for i in parts}

    def evaluate(x: dict[str, Any]) -> dict[str, Any]:
        return {"Total": sum({**points, **x}.values())}

    return UncertaintyProblem(keys, {k: parts[k.split("|")[0]] for k in keys}, given, {k: 1.0 for k in keys},
                              evaluate, "Total", sorted(parts[k.split("|")[0]] for k in points if k not in given))


def _range_slot(paths, target: str, _options):
    from latris.operations._resolve import resolve_entity
    from latris.operations.ranges import InputSlot
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    entity = resolve_entity(target, load_model(Substrate, paths.conceptual_yaml).entities)
    if entity.id not in _parts(paths):
        raise ValueError(f"{entity.label} isn't a part of the tally")
    return InputSlot(entity.id, entity.label, CELL, 1.0)


register(Formalism(
    model_type="toy",
    outcome_role=None,
    outcome_refusal="A tally has no single outcome: its result is the total of its parts.",
    outcome_ids=lambda paths: set(),
    structure_problems=_problems,
    validators={"toy_has_parts": ("toy_no_parts",)},
    whole_label="(tally)",
    centrality=False,
    connected_structure=False,
    source_label="Tally",
    problem=ProblemSource(_problem, "latris range set", short="toy", noun="Toy tally"),
    range_slot=_range_slot,
))
'''

# ── the central entries: (file, text to find, what it becomes) ───────

SPEC = '''
register_model_type(
    ModelTypeSpec(
        id="toy",
        values=("value",),
        display_name="Toy Tally",
        short_name="Toy",
        description="Factors marked as parts, and their total.",
        family="decisions",
        summary="A tally of parts.",
        answers="How many parts are there?",
        best_for="Tests.",
        key_features=("Parts", "A total"),
        roadmap="built",
        availability="stable",
        structural_validators=("toy_has_parts",),
        allowed_roles=("part",),
        required_roles=("part",),
    )
)
'''

FOUNDATION = '''_WRITTEN: tuple[Foundation, ...] = (
    Foundation(
        id="toy-tally",
        applies_to=("toy",),
        method="Counting",
        citation="None: a type made for a test.",
        used_for="the total of the parts",
        limits="Each part counts 1.",
    ),
'''

HELP = """---
title: Toy Tally
summary: Factors marked as parts, and their total.
place: frame.model_type
---

## What a toy tally represents

Factors marked as parts (`latris view role toy <factor> part`), each worth 1, and their total.
"""

ENTRIES: tuple[tuple[str, str, str], ...] = (
    # 1. the registry: its ModelTypeSpec
    ("schema/model_types.py", "\n\ndef list_model_types(", SPEC + "\n\ndef list_model_types("),
    # 2. its foundations entry
    ("operations/foundations.py", "_WRITTEN: tuple[Foundation, ...] = (\n", FOUNDATION),
    # 3. its help topic: the file (written below), its place in the order and its line in the overview
    ("server/help_topics/_order.txt", "model-type-ach\n", "model-type-ach\nmodel-type-toy\n"),
    ("server/help_topics/model-types-overview.md", "- **ACH:**", "- **Toy Tally:** best for tests.\n- **ACH:**"),
    # 4. the build spec: the analysis kinds its results are recorded under (a static pydantic field)
    ("schema/build_spec.py", '"bn_gsa"]', '"bn_gsa", "toy_gsa"]'),
    ("schema/build_spec.py", '"markov_tornado"]', '"markov_tornado", "toy_tornado"]'),
    # 5. the import list that fixes the order types register in
    ("operations/formalisms/_order.py", '"survival", "causal",', '"survival", "toy", "causal",'),
)
GUARDS = ("tests/operations/test_formalisms.py", "tests/test_help_covers_model_types.py",
          "tests/test_no_type_tables.py", "tests/test_no_type_branches.py",
          "tests/operations/test_no_type_branches.py")

# What the new type does through the commands every type shares, run on the copy.
USE = '''
import json, os

from typer.testing import CliRunner

from latris.cli.app import app

def latris(*args, ok=True):
    r = CliRunner().invoke(app, list(args))
    if ok and r.exit_code:
        raise SystemExit(f"latris {' '.join(args)} failed:\\n{r.output}")
    return r

latris("init", "proj", "--question", "How many parts?")
os.chdir("proj")
assert "toy" in [t["id"] for t in json.loads(latris("capabilities", "--json").stdout)["model_types"]]
surface = json.loads(latris("capabilities", "--surface", "-m", "toy").stdout)
latris("project", "select-models", "toy")
for name in ("Wheel", "Axle"):
    latris("node", "add", name)
assert latris("check", "structure", "--type", "toy", ok=False).exit_code == 1  # no parts yet
for name in ("Wheel", "Axle"):
    latris("view", "role", "toy", name, "part")
latris("check", "structure", "--type", "toy")
for name in ("Wheel", "Axle"):
    latris("range", "set", name, "uniform", "--min", "0.5", "--max", "1.5", "--type", "toy")
latris("analyse", "sensitivity", "--type", "toy", "--method", "tornado")
latris("analyse", "sensitivity", "--type", "toy", "--method", "morris", "-n", "8")
report = latris("export", "md", "--no-ai").stdout
print(json.dumps({"surface": surface, "report": report}))
'''


def _copy(tmp_path: Path) -> Path:
    """The package and the guards, with the type added through its module and the central entries alone."""
    root = tmp_path / "copy"
    shutil.copytree(REPO / "src" / "latris", root / "src" / "latris", ignore=shutil.ignore_patterns("__pycache__"))
    package = root / "src" / "latris"
    (package / "operations" / "formalisms" / "toy.py").write_text(TOY, encoding="utf-8")
    (package / "server" / "help_topics" / "model-type-toy.md").write_text(HELP, encoding="utf-8")
    for rel, find, becomes in ENTRIES:
        path = package / rel
        text = path.read_text(encoding="utf-8")
        assert text.count(find) == 1, f"{rel}: the place a new type is entered moved ({find!r})"
        path.write_text(text.replace(find, becomes), encoding="utf-8")
    for rel in (*GUARDS, "tests/__init__.py", "tests/operations/__init__.py", "tests/conftest.py",
                "tests/quiet_run.py", "tests/machine.py", "tests/store_objects.py", "tests/type_literals.txt", "tests/properties.py", "pyproject.toml"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / rel, root / rel)
    return root


def _run(args: list[str], root: Path, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONPATH": str(root / "src"), "LATRIS_AI_MOCK": "1",
           "GIT_AUTHOR_NAME": "Test Runner", "GIT_AUTHOR_EMAIL": "test-runner@example.invalid",
           "GIT_COMMITTER_NAME": "Test Runner", "GIT_COMMITTER_EMAIL": "test-runner@example.invalid"}
    return subprocess.run([sys.executable, *args], capture_output=True, text=True, cwd=cwd, env=env, timeout=600, encoding="utf-8")


@pytest.fixture(scope="module")
def copy(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _copy(tmp_path_factory.mktemp("new-formalism"))


@pytest.mark.xdist_group("new-formalism")
def test_a_new_type_works_through_the_shared_commands(copy: Path, tmp_path: Path):
    done = _run(["-c", USE], copy, tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    out = json.loads(done.stdout.splitlines()[-1])
    kinds = {r["kind"] for t in out["surface"]["model_types"] for r in t["results"]}
    assert {"toy-gsa", "toy-tornado"} <= kinds  # the analyses a type gets for declaring a problem
    for heading in ("### Toy Tally", "Toy tally: global sensitivity of Total", "Toy Tally: tornado of Total"):
        assert heading in out["report"], heading


@pytest.mark.xdist_group("new-formalism")
def test_the_wiring_guards_pass_with_the_new_type(copy: Path):
    done = _run(["-m", "pytest", *GUARDS, "-q", "-n0", "-p", "no:cacheprovider"], copy, copy)
    assert done.returncode == 0, done.stdout[-6000:] + done.stderr[-2000:]
