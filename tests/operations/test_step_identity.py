"""What ran: a step's four identities, its fingerprint, and reuse of stored results (#359; docs/engineering/DATA.md →
"What ran: four identities").

Each reuse test changes one thing and nothing else, and checks that the fingerprint changed, that the step ran
again, and that only the steps downstream of the change ran."""

from __future__ import annotations

import importlib
import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from latris.operations import recipes, step_identity
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import iter_jsonl, load_model
from latris.schema import StepRun
from latris.schema.recipes import CODE_NOTE, CodeIdentity, Environment, Recipe, Step, StepCheck

RAIN = "station,day,rain\na,1,2.0\na,2,\nb,1,5.5\nb,2,1.0\n"

RAIN_STEPS = '''
def fill(table, *, value=0.0):
    table["rain"] = table["rain"].fillna(value)
    return table


def totals(table):
    return table.groupby("station")["rain"].sum().to_frame("total")
'''

GROW_STEPS = '''
from amounts import FACTOR


def grow(table):
    table["rain"] = table["rain"] * FACTOR
    return table
'''


def _base(base: Path) -> Path:
    from latris.operations import datasets
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="How wet is each station?")
    csv = base / "rain.csv"
    csv.write_text(RAIN, encoding="utf-8")
    datasets.add_dataset(csv, name="rain", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "rain.py").write_text(RAIN_STEPS, encoding="utf-8")
    (steps / "grow.py").write_text(GROW_STEPS, encoding="utf-8")
    (steps / "amounts.py").write_text("FACTOR = 2.0\n", encoding="utf-8")
    recipes.create_recipe("chain", datasets={"rain": "rain"}, outputs=["totals", "grown"], root=root, steps=[
        {"name": "filled", "run": "steps/rain.py:fill", "inputs": {"table": "rain"}, "params": {"value": 0.0}},
        {"name": "totals", "run": "steps/rain.py:totals", "inputs": {"table": "filled"}},
        {"name": "grown", "run": "steps/grow.py:grow", "inputs": {"table": "rain"}},
    ])
    return root


@pytest.fixture
def root(built_once) -> Path:
    return built_once(_base)


def _records(root: Path) -> list[StepRun]:
    return list(iter_jsonl(StepRun, ProjectPaths(root).data_runs_jsonl))


def _first(root: Path) -> dict[str, StepRun]:
    outcome, _ = recipes.run("chain", root=root)
    assert outcome.succeeded and outcome.reused == []
    return {r.step: r for r in outcome.runs}


def _again(root: Path, before: dict[str, StepRun]) -> tuple[set[str], dict[str, StepRun]]:
    """Run the recipe again: the steps that ran (not reused), and each step's record."""
    count = len(_records(root))
    outcome, _ = recipes.run("chain", root=root)
    assert outcome.succeeded
    ran = {r.step for r in outcome.runs} - set(outcome.reused)
    assert len(_records(root)) == count + len(ran)  # a record for each step that ran, and none for a reused one
    after = {r.step: r for r in outcome.runs}
    for name in outcome.reused:
        assert after[name] == before[name]
    for name in ran:
        assert after[name].fingerprint != before[name].fingerprint
    return ran, after


def _set_params(root: Path, step: str, params: dict) -> None:
    file = ProjectPaths(root).data_recipe("chain")
    recipe = load_model(Recipe, file)
    for s in recipe.steps:
        if s.name == step:
            s.params = params
    from latris.repo.yaml_io import dump_model

    dump_model(recipe, file)


# ── Reuse ──────────────────────────────────────────────────────────────────────────────────────────────


def test_an_unchanged_rerun_runs_nothing(root: Path) -> None:
    before = _first(root)
    outcome, sha = recipes.run("chain", root=root)
    assert outcome.reused == ["filled", "totals", "grown"] and outcome.succeeded
    assert {r.step: r for r in outcome.runs} == before
    assert outcome.outputs == {"totals": before["totals"].output, "grown": before["grown"].output}
    assert sha is None and len(_records(root)) == 3


def test_a_changed_setting_runs_that_step_and_those_downstream(root: Path) -> None:
    before = _first(root)
    _set_params(root, "filled", {"value": 1.0})
    ran, after = _again(root, before)
    assert ran == {"filled", "totals"}
    assert after["filled"].params == {"value": 1.0}


def test_a_changed_line_of_the_steps_file(root: Path) -> None:
    before = _first(root)
    grow = ProjectPaths(root).data_steps_dir / "grow.py"
    grow.write_text(GROW_STEPS + "\n# a comment changes the code, and so what ran\n", encoding="utf-8")
    ran, after = _again(root, before)
    assert ran == {"grown"}
    assert after["grown"].output == before["grown"].output  # the same table: only the code's identity changed


def test_a_changed_line_of_a_helper_the_step_imports(root: Path) -> None:
    before = _first(root)
    (ProjectPaths(root).data_steps_dir / "amounts.py").write_text("FACTOR = 3.0\n", encoding="utf-8")
    ran, after = _again(root, before)
    assert ran == {"grown"} and after["grown"].output != before["grown"].output
    assert after["grown"].code is not None and "steps/amounts.py" in after["grown"].code.files


def _stand_in(where: Path, version: str) -> None:
    """A distribution installed nowhere but *where*, at *version*: what importlib.metadata finds."""
    for old in where.glob("latris_stand_in-*.dist-info"):
        shutil.rmtree(old)
    info = where / f"latris_stand_in-{version}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: latris-stand-in\nVersion: {version}\n",
                                   encoding="utf-8")
    importlib.invalidate_caches()


def test_a_changed_version_of_an_installed_package(root: Path, tmp_path: Path, monkeypatch) -> None:
    site = tmp_path / "site"
    _stand_in(site, "1.0")
    monkeypatch.syspath_prepend(str(site))
    before = _first(root)
    assert before["grown"].environment is not None
    assert before["grown"].environment.packages["latris-stand-in"] == "1.0"
    _stand_in(site, "1.1")
    ran, after = _again(root, before)
    assert ran == {"filled", "totals", "grown"}  # every step ran where the package changed
    assert after["grown"].environment.packages["latris-stand-in"] == "1.1"  # type: ignore[union-attr]
    assert after["grown"].output == before["grown"].output


def test_a_changed_input(root: Path) -> None:
    from latris.operations import datasets

    before = _first(root)
    changed = root.parent / "rain-changed.csv"
    changed.write_text(RAIN.replace("b,2,1.0", "b,2,9.0"), encoding="utf-8")
    datasets.add_dataset(changed, name="rain", root=root)  # a new version: new bytes in the store
    ran, after = _again(root, before)
    assert ran == {"filled", "totals", "grown"}  # all read the dataset, directly or through filled
    assert after["filled"].inputs != before["filled"].inputs


def test_a_step_whose_input_comes_back_the_same_is_reused(root: Path) -> None:
    """Downstream of a change means downstream of a changed output: a setting that changes nothing in the
    table runs its step, and the steps after it are handed the same table, so they are reused."""
    before = _first(root)
    _set_params(root, "filled", {"value": 0})  # an int where it was a float: another setting, the same table
    ran, after = _again(root, before)
    assert ran == {"filled"} and after["filled"].output == before["filled"].output


def test_a_changed_check_runs_the_step_again(root: Path) -> None:
    before = _first(root)
    file = ProjectPaths(root).data_recipe("chain")
    text = file.read_text(encoding="utf-8")
    recipe = load_model(Recipe, file)
    recipe.steps[1].checks = [StepCheck(check="columns-present", params={"columns": ["total"]})]
    from latris.repo.yaml_io import dump_model

    dump_model(recipe, file)
    assert file.read_text(encoding="utf-8") != text
    ran, _ = _again(root, before)
    assert ran == {"totals"}


def test_fresh_runs_every_step(root: Path) -> None:
    before = _first(root)
    outcome, sha = recipes.run("chain", fresh=True, root=root)
    assert outcome.reused == [] and len(_records(root)) == 6 and sha
    assert [r.fingerprint for r in outcome.runs] == [before[r.step].fingerprint for r in outcome.runs]


def test_a_record_with_no_fingerprint_is_never_reused(root: Path) -> None:
    """A record whose writer couldn't establish what ran (DATA.md → "The record": another writer says what
    it could and couldn't establish) has no fingerprint to match."""
    _first(root)
    file = ProjectPaths(root).data_runs_jsonl
    lines = [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()]
    for line in lines:
        for name in ("fingerprint", "code", "environment", "rules"):
            line.pop(name)
    file.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    outcome, _ = recipes.run("chain", root=root)
    assert outcome.reused == []


def test_a_stored_output_that_is_gone_is_made_again(root: Path) -> None:
    from latris.repo import store

    before = _first(root)
    gone = store.path(root, before["grown"].stored_as)  # type: ignore[arg-type]
    os.chmod(gone, stat.S_IRUSR | stat.S_IWUSR)  # a stored object is read-only, and Windows won't delete one
    gone.unlink()
    outcome, _ = recipes.run("chain", root=root)
    assert outcome.reused == ["filled", "totals"]
    assert store.path(root, before["grown"].stored_as).is_file()  # type: ignore[arg-type]


def test_a_renamed_step_runs_again_and_is_named_as_it_is_now(root: Path) -> None:
    from latris.repo.yaml_io import dump_model

    _first(root)
    file = ProjectPaths(root).data_recipe("chain")
    recipe = load_model(Recipe, file)
    recipe.steps[2].name = "doubled"  # the same step (its ID), the same code, data and settings
    recipe.outputs = ["totals", "doubled"]
    dump_model(recipe, file)
    outcome, sha = recipes.run("chain", root=root)
    assert outcome.reused == ["filled", "totals"] and sha
    assert [r.step for r in outcome.runs] == ["filled", "totals", "doubled"]
    assert set(outcome.outputs) == {"totals", "doubled"}
    again, sha = recipes.run("chain", root=root)
    assert again.reused == ["filled", "totals", "doubled"] and sha is None


def test_a_step_whose_input_cannot_be_read_still_records_its_code_and_environment(root: Path) -> None:
    from latris.operations import datasets
    from latris.repo import store

    gone = store.path(root, datasets.get_dataset("rain", root=root).fingerprint)
    gone.chmod(0o644)
    gone.unlink()  # its bytes aren't in the store
    outcome, _ = recipes.run("chain", root=root)
    failed = outcome.runs[0]
    assert not failed.succeeded and failed.error
    assert failed.fingerprint is None  # nothing to fingerprint the data by
    assert failed.code is not None and failed.environment is not None and failed.rules == step_identity.RULES


# ── What a record says ─────────────────────────────────────────────────────────────────────────────────


def test_a_record_holds_the_four_identities(root: Path) -> None:
    grown = _first(root)["grown"]
    assert grown.rules == step_identity.RULES and grown.fingerprint
    assert grown.inputs and grown.params == {}
    assert grown.code is not None
    assert sorted(grown.code.files) == ["steps/amounts.py", "steps/grow.py"]  # pandas is the environment's
    assert grown.code.note == CODE_NOTE and "loaded dynamically" in CODE_NOTE and "compiled" in CODE_NOTE
    env = grown.environment
    assert env is not None and env.python and env.platform and env.implementation
    assert "pandas" in env.packages and "latris" in env.packages


def test_the_commit_and_whether_the_code_was_uncommitted(root: Path) -> None:
    first = _first(root)["grown"]
    assert first.code is not None and first.code.uncommitted  # the step files were never committed
    subprocess.run(["git", "add", "data/steps"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-q", "-m", "steps"], cwd=root, check=True, capture_output=True)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True,
                          text=True, encoding="utf-8").stdout.strip()
    outcome, _ = recipes.run("chain", fresh=True, root=root)
    grown = {r.step: r for r in outcome.runs}["grown"]
    assert grown.code is not None and not grown.code.uncommitted and grown.code.commit == head
    assert grown.fingerprint == first.fingerprint  # the commit is recorded, not part of the identity


def test_settings_are_canonical() -> None:
    import yaml

    def step(params: dict) -> Step:
        return Step(id="step_01JABCDEFGHJKMNPQRSTVWXYZ0", name="s", run="steps/a.py:f", params=params)

    code = CodeIdentity(files={})
    env = Environment(python="3", implementation="cpython", platform="p")
    one = step_identity.fingerprint(step(yaml.safe_load("a: 1.0\nb: [1, 2]\n")), {}, code, env)
    assert one == step_identity.fingerprint(step(yaml.safe_load("b: [1, 2]\na: 1.00\n")), {}, code, env)
    assert one != step_identity.fingerprint(step(yaml.safe_load("a: 1.5\nb: [1, 2]\n")), {}, code, env)
    assert one != step_identity.fingerprint(step(yaml.safe_load("a: 1.0\nb: [2, 1]\n")), {}, code, env)


def test_the_code_followed_through_imports(tmp_path: Path) -> None:
    """Imports anywhere in a file, through packages and relative imports; never an installed package."""
    root = tmp_path / "p"
    steps = root / "data" / "steps"
    (steps / "pkg" / "inner").mkdir(parents=True)
    (steps / "step.py").write_text(
        "import pandas\nfrom pkg import tools\n\n\ndef f(t):\n    import later\n    return t\n", encoding="utf-8")
    (steps / "later.py").write_text("X = 1\n", encoding="utf-8")
    (steps / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (steps / "pkg" / "tools.py").write_text("from .inner.deep import Y\nfrom . import sibling\n", encoding="utf-8")
    (steps / "pkg" / "sibling.py").write_text("import pkg.tools\n", encoding="utf-8")  # a cycle, followed once
    (steps / "pkg" / "inner" / "deep.py").write_text("Y = 2\n", encoding="utf-8")
    (steps / "unused.py").write_text("Z = 3\n", encoding="utf-8")
    found = step_identity.code_files(ProjectPaths(root), [steps / "step.py"])
    assert [f.relative_to(steps.resolve()).as_posix() for f in found] == [
        "later.py", "pkg/__init__.py", "pkg/inner/deep.py", "pkg/sibling.py", "pkg/tools.py", "step.py"]


def test_line_endings_do_not_change_the_code(tmp_path: Path) -> None:
    root = tmp_path / "p"
    steps = root / "data" / "steps"
    steps.mkdir(parents=True)
    (steps / "a.py").write_bytes(b"X = 1\nY = 2\n")
    (steps / "b.py").write_bytes(b"X = 1\r\nY = 2\r\n")
    paths = ProjectPaths(root)
    a = step_identity.code_identity(paths, [steps / "a.py"], "").files["steps/a.py"]
    b = step_identity.code_identity(paths, [steps / "b.py"], "").files["steps/b.py"]
    assert a == b
