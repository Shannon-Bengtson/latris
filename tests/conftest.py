"""Test fixtures.

Hermetic git identity: tests that commit use env-var overrides so they don't
depend on the developer's global ``~/.gitconfig``. ``GIT_AUTHOR_*`` and
``GIT_COMMITTER_*`` are honoured by git directly, ahead of config. Commit
signing and git's background housekeeping are switched off for every test (see ``_hermetic_git_config``).

Shared template projects: ``init_project`` plus a handful of nodes/edges is
~1.5-2.5s of git work, repeated for every test in many files. The
``_template_*_root`` fixtures (session-scoped) build each common shape
once; the corresponding ``*_project_root`` fixtures (function-scoped)
``shutil.copytree`` the template into the test's ``tmp_path`` in tens of
milliseconds. Test files needing bespoke shapes can call
:func:`build_with_template_identity` directly in module-scoped fixtures.
"""

from __future__ import annotations

import copy
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

import pytest

from tests import machine, quiet_run

# CLI output is the same plain text on every machine. On GitHub Actions (``GITHUB_ACTIONS``) Typer forces
# Rich to colour its output, which splits an error such as "--weight must be" with escape codes, so a test
# passing locally fails in CI. Typer reads this when it is imported, so it is set before any test imports
# the CLI; xdist workers inherit it.
os.environ["_TYPER_FORCE_DISABLE_TERMINAL"] = "1"

# Every Python a test starts writes UTF-8, so the test that reads what it printed can name UTF-8. Left
# alone, a Python on Windows writes to a pipe in the machine's code page (TESTING.md -> "Every machine").
os.environ["PYTHONIOENCODING"] = "utf-8"

T = TypeVar("T")


def _hermetic_git_config() -> None:
    """Tests never sign their commits, whatever the machine's git config says.

    A test commit is throwaway, and a suite makes thousands. Where the global config signs commits
    (``commit.gpgsign``) each one calls out to the signing program; in a cloud agent's container that
    helper ran out of file handles part-way through a parallel run and every later commit failed
    ("failed to write commit object"). ``GIT_CONFIG_COUNT``/``KEY_n``/``VALUE_n`` is config git reads
    ahead of every config file, and it reaches every git a test starts, in this process or a child.

    The same config switches off git's automatic housekeeping (``gc.auto``, ``maintenance.auto``). Newer
    git starts it in the background after commits, and a detached ``git maintenance`` that outlives the
    command was still writing ``.git/objects/maintenance.lock`` while ``built_once`` copied the project.
    A throwaway repository never needs it.
    """
    n = int(os.environ.get("GIT_CONFIG_COUNT") or 0)
    have = {os.environ.get(f"GIT_CONFIG_KEY_{i}") for i in range(n)}
    for key, value in (("commit.gpgsign", "false"), ("tag.gpgsign", "false"),
                       ("gc.auto", "0"), ("maintenance.auto", "false")):
        if key not in have:  # xdist workers inherit the controller's environment
            os.environ[f"GIT_CONFIG_KEY_{n}"] = key
            os.environ[f"GIT_CONFIG_VALUE_{n}"] = value
            n += 1
    os.environ["GIT_CONFIG_COUNT"] = str(n)


_hermetic_git_config()


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register --slow flag to opt in to slow tests."""
    parser.addoption(
        "--slow",
        action="store_true",
        default=False,
        help="include tests marked @pytest.mark.slow",
    )
    parser.addoption(
        "--part",
        default="",
        metavar="I/N",
        help="run part I of N of the tests (CI runs Windows as several parts at once); every test is in one part",
    )


_ENCODING_RESTART = "_LATRIS_ENCODING_RESTART"


def started_from_the_command_line(argv0: str) -> bool:
    """True when this process is ``pytest ...`` or ``python -m pytest ...``: a run that can be started again
    with the same arguments. Not a run inside another program (``pytest.main`` from an editor, a script)."""
    path = Path(argv0)
    if path.name == "__main__.py":
        return path.parent.name == "pytest"
    return path.name.removesuffix(".exe") in ("pytest", "py.test")


def restart_command(executable: str, orig_argv: list[str], argv: list[str]) -> list[str]:
    """The command that starts this run again with the encoding switch on: the same interpreter options,
    entry point and arguments. ``sys.orig_argv`` holds them when it names the entry point (``python -m
    pytest ...``, or a console script the system started as ``python /venv/bin/pytest ...``); a launcher
    that starts the interpreter some other way gets ``python -m pytest`` with this run's arguments, so the
    restart never loses pytest itself."""
    rest = list(orig_argv[1:])
    if (Path(argv[0]).name == "__main__.py" and "pytest" in rest) or argv[0] in rest:
        return [executable, "-X", "warn_default_encoding", *rest]
    return [executable, "-X", "warn_default_encoding", "-m", "pytest", *argv[1:]]


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    """Every run warns where text is read or written with no encoding named, as CI's does.

    CI sets ``PYTHONWARNDEFAULTENCODING=1`` and ``pyproject.toml`` turns the warning into an error, so a
    ``path.read_text()`` with no encoding fails there. Python reads that switch only as it starts, so a run
    without it is started again here, with it, before any test runs: the same command, the same
    arguments, and its exit code is this run's. A run inside another program can't be started again and
    stops with what to do instead. TESTING.md -> "Every machine".

    Where ``LATRIS_TEST_QUIET_LIMIT`` is set (CI), the run also watches itself for going quiet
    (``tests/quiet_run.py``).
    """
    try:
        quiet_run.part(config.getoption("--part"))
    except ValueError as err:
        raise pytest.UsageError(str(err)) from None
    quiet_run.start()
    from tests import store_objects

    store_objects.guard()  # a test removes a store object only through store_objects.remove_object
    if sys.flags.warn_default_encoding or hasattr(config, "workerinput"):
        return
    if os.environ.get(_ENCODING_RESTART) or not started_from_the_command_line(sys.argv[0]):
        raise pytest.UsageError(
            "Run the tests with PYTHONWARNDEFAULTENCODING=1 set (or python -X warn_default_encoding): CI "
            "does, and text read or written with no encoding named fails there. TESTING.md -> "
            '"Every machine".')
    capture = config.pluginmanager.getplugin("capturemanager")
    if capture is not None:
        capture.stop_global_capturing()
    sys.stdout.flush()
    sys.stderr.flush()
    env = dict(os.environ, PYTHONWARNDEFAULTENCODING="1", **{_ENCODING_RESTART: "1"})
    args = restart_command(sys.executable, sys.orig_argv, sys.argv)
    if os.name == "posix":
        os.execve(sys.executable, args, env)
    os._exit(subprocess.call(args, env=env))  # Windows: exec starts a new process and returns at once


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter, config: pytest.Config) -> None:
    """End the run's log with the machine it ran on (``tests/machine.py``): CI's machines differ in speed,
    and the line says which kind a slow run had."""
    if hasattr(config, "workerinput"):
        return
    workers = getattr(config.option, "numprocesses", None)
    terminalreporter.write_line(machine.line(workers if isinstance(workers, int) else None))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item: pytest.Item, nextitem: pytest.Item | None):  # type: ignore[no-untyped-def]
    """On Windows, make a test's temporary folder removable before pytest removes it.

    pytest removes a passing test's ``tmp_path`` with ``shutil.rmtree(..., ignore_errors=True)``, which on
    Windows leaves every read-only file (a store object, a git object) and says nothing, so the folders
    filled the disk (#481, #548). Clearing the flag first lets the removal finish.
    """
    if sys.platform == "win32":
        folder = getattr(item, "funcargs", {}).get("tmp_path")
        if isinstance(folder, Path):
            from tests import store_objects

            store_objects.writable_tree(folder)
    return (yield)


def pytest_runtest_logstart(nodeid: str, location: tuple[str, int | None, str]) -> None:
    quiet_run.heard()


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    quiet_run.heard()


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Keep the tests of the part asked for (``--part``), group tests marked ``xdist_group``, and skip
    tests marked @pytest.mark.slow unless --slow is given."""
    part = quiet_run.part(config.getoption("--part"))
    if part:
        kept = [item for item in items if quiet_run.in_part(item.nodeid, *part)]
        config.hook.pytest_deselected(items=[item for item in items if item not in kept])
        items[:] = kept
    _xdist_groups(config, items)
    if config.getoption("--slow"):
        return
    skip_slow = pytest.mark.skip(reason="use --slow to run")
    for item in items:
        if "slow" in item.keywords:
            item.add_marker(skip_slow)


def _xdist_groups(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Make ``@pytest.mark.xdist_group`` work under pytest 9.

    ``--dist loadgroup`` (the default here) sends every test of a group to one worker, so a costly
    module fixture is built once per run rather than once per worker. xdist does that by adding
    ``@<group>`` to each marked test's ID on the worker, but xdist 3.8 writes the ID to an attribute
    pytest 9 no longer reads (``Node._nodeid``; the ID is now ``Node._id``), so every group was
    silently ignored. This adds the suffix where xdist didn't. Nothing changes when the test ID already
    carries one (an xdist that works again), on a pytest without structured IDs, or without loadgroup.
    ``test_examples.py::test_its_tests_share_one_worker`` fails if grouping stops working.
    """
    if not getattr(config.option, "loadgroup", False):
        return
    try:
        from _pytest.nodeid import NodeId
    except ImportError:  # pytest < 9: xdist's own suffix works
        return
    for item in items:
        names = sorted({str(m.args[0] if m.args else m.kwargs.get("name", "default"))
                        for m in item.iter_markers("xdist_group")})
        if names and "@" not in item.nodeid and isinstance(getattr(item, "_id", None), NodeId):
            item._id = NodeId.parse(f"{item.nodeid}@{'_'.join(names)}")


@pytest.fixture(autouse=True, scope="session")
def _pinned_cache_in_tmp(tmp_path_factory: pytest.TempPathFactory) -> None:
    """Exported copies of pinned versions (``latris predict --ref``) go to a temporary folder, never the
    user's cache."""
    import os

    os.environ["LATRIS_CACHE_DIR"] = str(tmp_path_factory.mktemp("latris-cache"))


_AGENT_ENV_VARS = (
    "LATRIS_AGENT",
    "AI_AGENT",
    "CLAUDECODE",
    "LATRIS_RECORDED_BY_AGENT",
    "LATRIS_FOR_PERSON",
    "LATRIS_DEFAULT_ORIGIN",
)


@pytest.fixture(autouse=True)
def _no_agent_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run every test as a person, even when the suite runs inside an AI agent's shell.

    The CLI's agent detection (``latris.cli._agent``) reads and *sets* these
    variables; setenv-then-delenv makes monkeypatch restore them to absent
    afterwards, so one test's CLI call can't leak agent mode into the next.
    Tests that exercise agent behaviour set them explicitly.
    """
    for var in _AGENT_ENV_VARS:
        monkeypatch.setenv(var, "")
        monkeypatch.delenv(var)


@pytest.fixture
def git_identity(monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    """Provide a usable git identity via env vars; yields (name, email)."""
    name = "Test Runner"
    email = "test-runner@example.invalid"
    monkeypatch.setenv("GIT_AUTHOR_NAME", name)
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", email)
    monkeypatch.setenv("GIT_COMMITTER_NAME", name)
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", email)
    return name, email


@pytest.fixture
def no_git_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Force-clear any inherited identity so the guard can be exercised."""
    for var in (
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
    ):
        monkeypatch.delenv(var, raising=False)


# ── Template projects ────────────────────────────────────────────────


def build_with_template_identity(builder: Callable[[], T]) -> T:
    """Run ``builder`` with a fixed git identity in env vars.

    Session-scoped template fixtures can't depend on the function-scoped
    ``git_identity`` fixture, so they call this helper to set the env vars
    inline for the duration of the build. Per-test commits made later use
    the test's own ``git_identity`` fixture (because the function-scoped
    clone fixtures depend on it).
    """
    saved: dict[str, str | None] = {}
    for var, val in [
        ("GIT_AUTHOR_NAME", "Template Builder"),
        ("GIT_AUTHOR_EMAIL", "template@example.invalid"),
        ("GIT_COMMITTER_NAME", "Template Builder"),
        ("GIT_COMMITTER_EMAIL", "template@example.invalid"),
    ]:
        saved[var] = os.environ.get(var)
        os.environ[var] = val
    try:
        return builder()
    finally:
        for var, prev in saved.items():
            if prev is None:
                os.environ.pop(var, None)
            else:
                os.environ[var] = prev


def clone_project(template: Path, dest: Path) -> Path:
    """Copy a template project to ``dest`` and return ``dest``."""
    shutil.copytree(template, dest)
    return dest


@pytest.fixture(scope="session")
def _template_empty_project_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Bare initialised project. Statement ``"Q?"``, dir name ``"proj"``."""
    from latris.operations.init import init_project

    def build() -> Path:
        root = tmp_path_factory.mktemp("tpl_empty") / "proj"
        init_project(root, statement="Q?")
        return root

    return build_with_template_identity(build)


@pytest.fixture(scope="session")
def _template_two_node_project_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """init + Price + Demand + (Price → Demand). Statement ``"Q?"``, dir ``"proj"``."""
    from latris.operations.edges import add_edge
    from latris.operations.init import init_project
    from latris.operations.nodes import add_node

    def build() -> Path:
        root = tmp_path_factory.mktemp("tpl_2n1e") / "proj"
        init_project(root, statement="Q?")
        a, _ = add_node("Price", kind="variable", root=root)
        b, _ = add_node("Demand", kind="variable", root=root)
        add_edge(a.id, b.id, kind="causal", root=root)
        return root

    return build_with_template_identity(build)


@pytest.fixture(scope="session")
def _template_triangle_project_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """init + Variable A,B,C + (A→B, B→C, C→A). Statement ``"Test Q?"``, dir ``"proj"``."""
    from latris.operations.edges import add_edge
    from latris.operations.init import init_project
    from latris.operations.nodes import add_node

    def build() -> Path:
        root = tmp_path_factory.mktemp("tpl_triangle") / "proj"
        init_project(root, statement="Test Q?")
        a, _ = add_node("Variable A", kind="variable", root=root)
        b, _ = add_node("Variable B", kind="variable", root=root)
        c, _ = add_node("Variable C", kind="variable", root=root)
        add_edge(a.id, b.id, kind="causal", root=root)
        add_edge(b.id, c.id, kind="causal", root=root)
        add_edge(c.id, a.id, kind="causal", root=root)
        return root

    return build_with_template_identity(build)


@pytest.fixture
def empty_project_root(_template_empty_project_root: Path, tmp_path: Path, git_identity) -> Path:
    """Function-scoped clone of an empty initialised project."""
    return clone_project(_template_empty_project_root, tmp_path / "proj")


@pytest.fixture
def two_node_project_root(_template_two_node_project_root: Path, tmp_path: Path, git_identity) -> Path:
    """Function-scoped clone with Price + Demand + (Price → Demand)."""
    return clone_project(_template_two_node_project_root, tmp_path / "proj")


@pytest.fixture
def triangle_project_root(_template_triangle_project_root: Path, tmp_path: Path, git_identity) -> Path:
    """Function-scoped clone with three nodes + three edges forming a triangle."""
    return clone_project(_template_triangle_project_root, tmp_path / "proj")


# ── Projects built once per worker ──────────────────────────────────


def _rebase(value: T, old: Path, new: Path) -> T:
    """``value`` with every path under ``old`` moved to the same place under ``new``."""
    if isinstance(value, Path):
        return new / value.relative_to(old) if value.is_relative_to(old) else value  # type: ignore[return-value]
    if isinstance(value, tuple):
        return type(value)(*(_rebase(v, old, new) for v in value)) if hasattr(value, "_fields") else tuple(  # type: ignore[return-value]
            _rebase(v, old, new) for v in value)
    if isinstance(value, list):
        return [_rebase(v, old, new) for v in value]  # type: ignore[return-value]
    if isinstance(value, dict):
        return {k: _rebase(v, old, new) for k, v in value.items()}  # type: ignore[return-value]
    return value


@pytest.fixture(scope="session")
def _built_projects() -> dict[tuple[str, str], tuple[Path, object]]:
    return {}


def _pack_git_objects(base: Path) -> None:
    """Put the objects of every git repository under ``base`` into one pack.

    A project built with a few dozen commits holds about a thousand object files, one per object, and
    every test that starts from it copies each of them and deletes each again. Packed, they are one
    file: the copy of such a project went from 35 ms to 5 ms, and deleting it from 28 ms to 6 ms, for
    every one of the thousands of tests that start from a built project (#533). Git reads a packed
    object as it reads a loose one, and nothing else changes: branches and HEAD stay files of their
    own. TESTING.md -> "Speed".
    """
    for objects in base.glob("**/.git/objects"):
        subprocess.run(["git", "-C", str(objects.parent.parent), "repack", "-a", "-d", "-q"],
                       check=True, capture_output=True)


@pytest.fixture
def built_once(_built_projects, tmp_path_factory: pytest.TempPathFactory, tmp_path: Path, git_identity):
    """``built_once(build)``: what ``build(base)`` made, copied into this test's ``tmp_path``.

    A fixture that builds a project with a dozen operations costs a second or so of git work per test;
    this runs ``build`` once per xdist worker, in a fresh directory ``base`` standing in for
    ``tmp_path``, and gives each test a copy of everything in it (projects are relocatable: nothing in
    one records its own path). ``build`` returns what the fixture would have (a root, or a root and the
    IDs it made); paths in it under ``base`` come back under ``tmp_path``, and the rest is a deep copy,
    so a test can't change what the next one gets. What is copied has its git objects in one pack
    (``_pack_git_objects``), so a copy is a hundred or so files and not a thousand. The build runs as the same person ``git_identity``
    sets, so authorship is what building in the test would give. Keep ``build`` a module-level function
    of its inputs alone: it runs under whichever test asks first, and its name is the cache key.
    """
    def get(build: Callable[[Path], T]) -> T:
        key = (build.__module__, build.__qualname__)
        if key not in _built_projects:
            base = tmp_path_factory.mktemp("built")
            value = build(base)
            _pack_git_objects(base)
            _built_projects[key] = (base, value)
        base, value = _built_projects[key]
        for child in base.iterdir():
            if child.is_dir():
                shutil.copytree(child, tmp_path / child.name)
            else:
                shutil.copy2(child, tmp_path / child.name)
        return _rebase(copy.deepcopy(value), base, tmp_path)  # type: ignore[return-value]

    return get


# ── System Dynamics bathtub ──────────────────────────────────────────

SD_BATHTUB_ROLES = [
    ("Water", "stock"), ("Inflow", "flow"), ("Outflow", "flow"), ("Inflow Rate", "constant"),
    ("Drain Rate", "constant"), ("Tap", "source_sink"), ("Drain", "source_sink"),
]


def build_sd_bathtub(root: Path, *, parameterised: bool = True) -> Path:
    """Tap → Inflow → Water → Outflow → Drain, with Inflow Rate / Drain Rate constants.

    ``parameterised=False`` stops after the diagram (nodes + flow/causal edges),
    before any SD roles or parameters. Equilibrium = inflow_rate / drain_rate = 50 L.
    """
    from latris.operations import sd as sd_ops
    from latris.operations.edges import add_edge
    from latris.operations.init import init_project
    from latris.operations.nodes import add_node

    init_project(root, statement="How full does the bathtub get?")
    ids = {}
    for label, _ in SD_BATHTUB_ROLES:
        node, _ = add_node(label, kind="variable", root=root)
        ids[label] = node.id
    for a, b, kind in [
        ("Tap", "Inflow", "flow"), ("Inflow", "Water", "flow"), ("Water", "Outflow", "flow"),
        ("Outflow", "Drain", "flow"), ("Inflow Rate", "Inflow", "causal"), ("Drain Rate", "Outflow", "causal"),
    ]:
        add_edge(ids[a], ids[b], kind=kind, root=root)
    if not parameterised:
        return root
    for label, role in SD_BATHTUB_ROLES:
        sd_ops.set_role(label, role, root=root)
    sd_ops.set_initial_value("Water", 100, "liter", root=root)
    sd_ops.set_constant("Inflow Rate", 5, "liter/year", root=root)
    sd_ops.set_constant("Drain Rate", 0.1, "1/year", root=root)
    sd_ops.set_equation("Inflow", "inflow_rate", "liter/year", root=root)
    sd_ops.set_equation("Outflow", "water * drain_rate", "liter/year", root=root)
    return root


@pytest.fixture(scope="session")
def _template_sd_diagram_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_with_template_identity(
        lambda: build_sd_bathtub(tmp_path_factory.mktemp("tpl_sd_diagram") / "proj", parameterised=False)
    )


@pytest.fixture(scope="session")
def _template_sd_bathtub_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_with_template_identity(
        lambda: build_sd_bathtub(tmp_path_factory.mktemp("tpl_sd_bathtub") / "proj")
    )


@pytest.fixture
def sd_diagram_root(_template_sd_diagram_root: Path, tmp_path: Path, git_identity) -> Path:
    """Bathtub stock-and-flow diagram with no SD roles or parameters yet."""
    return clone_project(_template_sd_diagram_root, tmp_path / "proj")


@pytest.fixture
def sd_bathtub_root(_template_sd_bathtub_root: Path, tmp_path: Path, git_identity) -> Path:
    """Fully classified + parameterised bathtub, ready to simulate."""
    return clone_project(_template_sd_bathtub_root, tmp_path / "proj")
