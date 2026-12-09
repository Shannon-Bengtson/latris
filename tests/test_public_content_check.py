"""The public-content scanner (``scripts/check_public_content.py``): it finds a listed term in the
lines a change adds, in a file's name and in a commit message, and never prints the term."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_public_content.py"


@pytest.fixture(scope="module")
def scanner() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_public_content", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


def test_self_test(scanner: ModuleType) -> None:
    assert scanner.self_test() == 0


def test_a_bad_expression_names_its_line_not_its_text(scanner: ModuleType) -> None:
    with pytest.raises(SystemExit) as stop:
        scanner.parse_terms("fine\nre:(unclosed-secret\n")
    assert "line 2" in str(stop.value)
    assert "unclosed-secret" not in str(stop.value)


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def test_a_branch_is_scanned_and_the_term_stays_out_of_the_output(
    tmp_path: Path, git_identity: tuple[str, str]
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    listed = tmp_path / "list.txt"
    listed.write_text("# private\nAcme Widgets\n203.0.113.7\n", encoding="utf-8")
    _git(repo, "init", "-q", "-b", "main")
    (repo / "notes.md").write_text("hello\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "work")
    (repo / "notes.md").write_text("hello\nthe box is 203.0.113.7\n", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "a call with Acme Widgets")

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--denylist", str(listed), *args], cwd=repo, capture_output=True, text=True,
            encoding="utf-8",
        )

    found = run("--base", "main")
    assert found.returncode == 1
    assert "notes.md:2: matches line 3 of the private list" in found.stdout
    assert "its message or author): matches line 2 of the private list" in found.stdout
    assert "203.0.113.7" not in found.stdout and "Acme" not in found.stdout

    assert run("--base", "main", "--head", "main").returncode == 0
    assert run("--all").returncode == 1  # the file as it stands
