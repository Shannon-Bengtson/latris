"""The layering is held, not only described (latris#159).

ARCHITECTURE.md gives the layers: ``cli`` and ``server`` on top, neither importing the other; then
``operations`` with ``ai``, ``diff`` and ``exporters`` beside it; then ``repo``; then ``schema``. Three
things keep them:

- the import contracts in ``pyproject.toml`` (``[tool.importlinter]``), which see an import inside a
  function too;
- no module imports another package's private name (``from latris.x.y import _name``; inside one
  package is fine);
- git commands are written in ``repo/`` only: nothing outside it calls ``run_git``.

The last two have exceptions, counted per file in ``layering_exceptions.txt``. The counts only go down:
a file may not gain one, and when one goes the list is lowered in the same change. The same file holds
how many imports the contract against cycles in ``operations`` ignores (``acyclic``), which only goes
down too.
"""

from __future__ import annotations

import ast
import tomllib
from collections import Counter
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src" / "latris"
LIST = Path(__file__).with_name("layering_exceptions.txt")


def test_the_import_contracts_hold(capsys: pytest.CaptureFixture[str]):
    from importlinter import cli

    code = cli.lint_imports(config_filename=str(REPO / "pyproject.toml"), no_cache=True, no_logo=True)
    assert code == 0, capsys.readouterr().out[-4000:]


def test_a_stale_exception_fails_its_contract():
    """An ignored import that no longer exists is an error, so its entry goes with it (never hides a cycle)."""
    config = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    loose = [c["name"] for c in config["tool"]["importlinter"]["contracts"]
             if c.get("ignore_imports") and c.get("unmatched_ignore_imports_alerting") != "error"]
    assert loose == [], "set unmatched_ignore_imports_alerting = \"error\" on: " + ", ".join(loose)


def _package(path: Path) -> str:
    parts = path.relative_to(SRC.parent).with_suffix("").parts
    return ".".join(parts[:-1])


def _counts() -> dict[str, Counter[str]]:
    """Per rule, how many times each file breaks it."""
    private: Counter[str] = Counter()
    raw_git: Counter[str] = Counter()
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.level == 0 and (node.module or "").startswith("latris"):
                module = node.module or ""
                home = (module, module.rpartition(".")[0])  # `from pkg import _mod` and `from pkg.mod import _name`
                if _package(path) not in home:
                    private[rel] += sum(a.name.startswith("_") and not a.name.startswith("__") for a in node.names)
            elif (isinstance(node, ast.Attribute) and node.attr == "run_git" or
                  isinstance(node, ast.Name) and node.id == "run_git") and not rel.startswith("repo/"):
                raw_git[rel] += 1
    return {"private": +private, "run_git": +raw_git, "acyclic": _acyclic_ignores()}


def _acyclic_ignores() -> Counter[str]:
    """Per package an acyclic contract covers, how many imports it ignores (pyproject.toml)."""
    config = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    out: Counter[str] = Counter()
    for contract in config["tool"]["importlinter"]["contracts"]:
        if contract["type"] == "acyclic_siblings":
            for ancestor in contract["ancestors"]:
                out[ancestor.removeprefix("latris.").replace(".", "/")] += len(contract.get("ignore_imports", []))
    return +out


def _listed() -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {"private": {}, "run_git": {}, "acyclic": {}}
    for line in LIST.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            rule, rel, n = line.split()
            out[rule][rel] = int(n)
    return out


@pytest.mark.parametrize("rule, fix", [
    ("private", "make the name public where it lives, or move the code to it"),
    ("run_git", "add a function to repo/git.py that says what is wanted, and call that"),
    ("acyclic", "don't ignore a new cycle in pyproject.toml: import the shared code from a module both can use"),
])
def test_the_exceptions_only_go_down(rule: str, fix: str):
    counts, listed = _counts()[rule], _listed()[rule]
    more = sorted(f"{rel} {n} (listed at {listed.get(rel, 0)})" for rel, n in counts.items() if n > listed.get(rel, 0))
    assert more == [], f"{rule}: {fix}:\n" + "\n".join(more)
    fewer = sorted(f"{rel} {counts.get(rel, 0)} (listed at {n})" for rel, n in listed.items() if counts.get(rel, 0) < n)
    assert fewer == [], f"{rule}: fewer now, lower these in {LIST.name} (or take a file at 0 off):\n" + "\n".join(fewer)


def test_the_state_folder_is_named_in_one_place():
    """``.graph-tooling`` as a path is ``repo/layout.py``'s; elsewhere it appears only in prose."""
    found = []
    for path in sorted(SRC.rglob("*.py")):
        if path.relative_to(SRC).as_posix() == "repo/layout.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        prose = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose
                    and node.value.startswith(".graph-tooling") and "\n" not in node.value):
                found.append(f"{path.relative_to(SRC).as_posix()}:{node.lineno} {node.value!r}")
    assert found == [], "use repo/layout.py's STATE_DIR_NAME or a ProjectPaths property:\n" + "\n".join(found)
