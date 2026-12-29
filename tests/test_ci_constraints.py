"""CI installs the versions one committed file pins (``.github/ci-constraints.txt``; #545).

A run should go red because a change of ours is wrong, never because a dependency released a version
between the pull request's run and the release's. So every install step of ``ci.yml`` that feeds the
tests names the constraints file, the file pins everything ``pyproject.toml`` names for the extras CI
installs and to build the project, in each environment CI has, and every pin is a version ``pyproject.toml`` allows: the file
narrows what CI installs, never what people may install. The job that builds the wheel stays unpinned on
purpose, so the newest versions are still tried there.

The checks read the workflow, the file and ``pyproject.toml``; nothing is installed. Each workflow check
is also tried on a copy with the thing taken away, so a check that stopped looking would fail here too.
``scripts/refresh_constraints.py`` writes the file; its own tests are in ``test_refresh_constraints.py``.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from packaging.markers import Marker, default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from ruamel.yaml import YAML

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
NAME = ".github/ci-constraints.txt"
CONSTRAINTS = ROOT / NAME
# The one job that installs today's newest versions: it builds the wheel and tries it as people get it.
UNPINNED_JOB = "build"
INSTALL = re.compile(r'\bpip"? install\b')  # `python -m pip install`, and a venv's `".../bin/pip" install`
MATRIX_ENTRY = re.compile(r'\{"os":"(ubuntu|macos|windows)-latest","python-version":"(\d+\.\d+)"')
SYSTEMS = {
    "ubuntu": {"sys_platform": "linux", "os_name": "posix", "platform_system": "Linux", "platform_machine": "x86_64"},
    "macos": {"sys_platform": "darwin", "os_name": "posix", "platform_system": "Darwin", "platform_machine": "arm64"},
    "windows": {"sys_platform": "win32", "os_name": "nt", "platform_system": "Windows", "platform_machine": "AMD64"},
}
# The extras the tests need (#545): the workflow installs at least these, and the file pins them, whatever
# either says of itself.
REQUIRED_EXTRAS = {"server", "data", "dev"}
# What a build needs that no metadata names: hatchling asks for `editables` when the project is installed
# with `-e`, and pip builds a dependency that has no wheel and no build system of its own with setuptools.
BUILD_NEEDS = ("editables", "setuptools")
FIX = "run `python scripts/refresh_constraints.py --keep` and commit the file"


def _steps(text: str) -> list[tuple[str, dict]]:
    return [(name, step) for name, job in YAML(typ="safe").load(text)["jobs"].items() for step in job.get("steps", [])]


def _installs(text: str) -> list[tuple[str, str]]:
    """Every ``pip install`` line of the workflow, with the job it is in."""
    jobs = YAML(typ="safe").load(text)["jobs"]
    return [(name, line.strip()) for name, job in jobs.items() for step in job.get("steps", [])
            for line in str(step.get("run", "")).splitlines() if INSTALL.search(line)]


def _installed_extras(text: str) -> set[str]:
    """The extras of the project the pinned installs name (``-e ".[server,data,dev]"``)."""
    found: set[str] = set()
    for job, line in _installs(text):
        if job != UNPINNED_JOB:
            for extras in re.findall(r'-e\s+"?\.\[([^\]]+)\]', line):
                found.update(part.strip() for part in extras.split(","))
    return found


def workflow_problems(text: str) -> list[str]:
    out = []
    installs = _installs(text)
    if not any(job != UNPINNED_JOB for job, _ in installs):
        out.append("no job installs the project for the tests")
    for job, line in installs:
        pinned = f"-c {NAME}" in line
        if job == UNPINNED_JOB and pinned:
            out.append(f"the `{UNPINNED_JOB}` job pins what it installs: the wheel is tried against the newest "
                       f"versions there (`{line}`)")
        if job != UNPINNED_JOB and not pinned:
            out.append(f"the `{job}` job installs without the constraints file (`{line}`): add `-c {NAME}`")
    # pip builds the project (and a dependency with no wheel) in an environment of its own, which reads
    # the file only from PIP_BUILD_CONSTRAINT: `-c` doesn't reach it (nor, since pip 25.3, does PIP_CONSTRAINT).
    for job, step in _steps(text):
        if job != UNPINNED_JOB and re.search(r'pip install .*-e\s+"?\.', str(step.get("run", ""))) \
                and not str((step.get("env") or {}).get("PIP_BUILD_CONSTRAINT", "")).endswith("/" + NAME):
            out.append(f"the `{job}` job builds the project without the constraints file: set PIP_BUILD_CONSTRAINT "
                       "on the step that installs it")
    # A cache made with other versions is not restored: pip's, and mypy's (whose answer depends on the
    # dependencies' own type information).
    for name, job in YAML(typ="safe").load(text)["jobs"].items():
        for step in job.get("steps", []):
            given = step.get("with") or {}
            if given.get("cache") == "pip" and NAME not in str(given.get("cache-dependency-path", "")):
                out.append(f"the `{name}` job's pip cache doesn't take the constraints file into its key")
            if ".mypy_cache" in str(given.get("path", "")):
                for key in (given.get("key", ""), given.get("restore-keys", "")):
                    if f"'{NAME}'" not in re.sub(r"hashFiles\(([^)]*)\)", r"\1", str(key)):
                        out.append(f"the `{name}` job's mypy cache key doesn't take the constraints file's hash")
    return out


def _pins() -> list[tuple[str, str, Marker | None]]:
    out = []
    for raw in CONSTRAINTS.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            req = Requirement(line)
            (spec,) = req.specifier  # one `==` each
            assert spec.operator == "==", line
            assert not req.extras, f"pip refuses a constraint with extras: {line}"
            out.append((canonicalize_name(req.name), spec.version, req.marker))
    return out


def _header(field: str) -> list[str]:
    match = re.search(rf"^# {field}: (.*)$", CONSTRAINTS.read_text(encoding="utf-8"), re.M)
    return [part.strip() for part in match.group(1).split(",") if part.strip()] if match else []


def _named(extras: list[str]) -> list[Requirement]:
    """What ``pyproject.toml`` names for the core install and those extras, and to build the project."""
    with (ROOT / "pyproject.toml").open("rb") as fh:
        whole = tomllib.load(fh)
    project = whole["project"]
    lines = list(project["dependencies"]) + list(whole["build-system"]["requires"])
    for extra in extras:
        lines += project["optional-dependencies"][extra]
    return [Requirement(line) for line in lines]


def _environments() -> list[dict[str, str]]:
    """Each system and Python a job of the workflow runs the tests on, as the markers see it."""
    text = WORKFLOW.read_text(encoding="utf-8")
    pairs = set(MATRIX_ENTRY.findall(text))
    jobs = YAML(typ="safe").load(text)["jobs"]
    for job in jobs.values():  # a job with a Python of its own (the worked example)
        for step in job.get("steps", []):
            version = str((step.get("with") or {}).get("python-version", ""))
            if re.fullmatch(r"\d+\.\d+", version) and "ubuntu" in str(job.get("runs-on", "")):
                pairs.add(("ubuntu", version))
    assert {system for system, _ in pairs} == set(SYSTEMS), pairs
    assert len({version for _, version in pairs}) >= 3, pairs
    return [{**default_environment(), **SYSTEMS[system], "python_version": version,
             "python_full_version": f"{version}.0", "implementation_name": "cpython",
             "platform_python_implementation": "CPython", "extra": ""} for system, version in sorted(pairs)]


def _where(env: dict[str, str]) -> str:
    return f"Python {env['python_version']} on {env['platform_system']}"


def test_every_install_for_the_tests_names_the_constraints_file() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert workflow_problems(text) == []
    assert len([job for job, _ in _installs(text) if job != UNPINNED_JOB]) >= 3  # tests, coverage, worked example


def test_an_install_without_the_file_is_caught() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    for job, line in _installs(text):
        if job == UNPINNED_JOB:
            continue
        bare = text.replace(line, line.replace(f" -c {NAME}", ""))
        assert bare != text
        assert any("installs without the constraints file" in p for p in workflow_problems(bare)), line


def test_the_job_that_tries_the_wheel_stays_unpinned() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    lines = [line for job, line in _installs(text) if job == UNPINNED_JOB]
    assert any("dist/latris-" in line for line in lines), "the wheel is no longer installed in the build job"
    wheel = next(line for line in lines if "dist/latris-" in line)
    pinned = text.replace(wheel, wheel.replace(" install ", f" install -c {NAME} "))
    assert any("pins what it installs" in p for p in workflow_problems(pinned))


def test_the_caches_take_the_constraints_file_into_their_keys() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert text.count(f"            {NAME}\n") >= 2  # each `cache: pip`
    without_pip = text.replace(f"            {NAME}\n", "")
    assert any("pip cache" in p for p in workflow_problems(without_pip))
    without_mypy = text.replace(f", '{NAME}'", "")
    assert without_mypy != text
    assert any("mypy cache key" in p for p in workflow_problems(without_mypy))


def test_an_install_of_the_project_that_builds_it_unpinned_is_caught() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert text.count("PIP_BUILD_CONSTRAINT: ") == 2  # the tests' install, and the worked example's
    without = re.sub(r"\n +env:\n +PIP_BUILD_CONSTRAINT: [^\n]+", "", text)
    assert "PIP_BUILD_CONSTRAINT: " not in without
    found = [p for p in workflow_problems(without) if "builds the project without" in p]
    assert len(found) == 2


def test_the_file_is_for_the_extras_ci_installs() -> None:
    installed = _installed_extras(WORKFLOW.read_text(encoding="utf-8"))
    assert installed >= REQUIRED_EXTRAS, f"ci.yml no longer installs {sorted(REQUIRED_EXTRAS - installed)}"
    assert set(_header("extras")) == installed
    # A tool an install step names beside the project is pinned too, and the file says so.
    pinned = {name for name, _, _ in _pins()}
    for job, line in _installs(WORKFLOW.read_text(encoding="utf-8")):
        if job == UNPINNED_JOB:
            continue
        words = line.split("pip install", 1)[1].replace(f"-c {NAME}", "").split()
        tools = [w for w in words if not w.startswith("-") and not w.startswith(('".', "."))]
        for tool in tools:
            assert canonicalize_name(tool) in pinned, f"`{tool}` in `{line}` has no pin: add `--also {tool}`"


def test_every_named_package_has_one_pin_inside_its_range_wherever_ci_runs() -> None:
    pins = _pins()
    named = _named(sorted(REQUIRED_EXTRAS | set(_header("extras"))))
    named += [Requirement(name) for name in (*_header("also"), *BUILD_NEEDS)]
    assert len(named) > 30
    for env in _environments():
        for req in named:
            if req.marker is not None and not req.marker.evaluate(env):
                continue
            name = canonicalize_name(req.name)
            here = [version for pinned, version, marker in pins
                    if pinned == name and (marker is None or marker.evaluate(env))]
            assert len(here) == 1, f"{req.name} has {len(here)} pins for {_where(env)}, not one: {FIX}"
            assert req.specifier.contains(here[0], prereleases=True), (
                f"{req.name}=={here[0]} is outside `{req}` in pyproject.toml ({_where(env)}): {FIX}")


def test_no_package_has_two_pins_in_one_environment() -> None:
    """Two pins that both hold would be a conflict pip stops on, on that system alone."""
    pins = _pins()
    assert len(pins) > 100  # what the named packages need in turn is pinned as well
    for env in _environments():
        seen: dict[str, str] = {}
        for name, version, marker in pins:
            if marker is None or marker.evaluate(env):
                assert name not in seen, f"{name} is pinned to {seen[name]} and {version} for {_where(env)}"
                seen[name] = version


def test_the_file_says_when_it_was_refreshed() -> None:
    (day,) = _header("refreshed")
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", day)
