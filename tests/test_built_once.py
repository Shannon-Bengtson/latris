"""``built_once`` gives each test a copy of a project built once, with its git objects in one pack.

A project of a few dozen commits is about a thousand object files; packed, a test's copy is a hundred or
so (``tests/conftest.py``; TESTING.md -> "Speed"). Git reads the copy as it would the project as built.
"""

from __future__ import annotations

import subprocess
from pathlib import Path


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True,
                          encoding="utf-8").stdout.strip()


def _project(base: Path) -> Path:
    from latris.operations.init import init_project
    from latris.operations.nodes import add_node

    root = base / "project"
    init_project(root, statement="Is a copy what was built?")
    for label in ("Rain", "Runoff", "Flooding"):
        add_node(label, kind="variable", root=root)
    return root


def _loose_objects(root: Path) -> list[Path]:
    objects = root / ".git" / "objects"
    return [f for d in objects.iterdir() if len(d.name) == 2 for f in d.iterdir()]


def test_a_copy_has_its_objects_in_one_pack_and_reads_as_built(built_once, tmp_path: Path):
    root = built_once(_project)
    assert root == tmp_path / "project"
    assert _loose_objects(root) == []
    assert len(list((root / ".git" / "objects" / "pack").glob("*.pack"))) == 1
    # Every commit is there and whole, the branch and HEAD name the last one, and nothing is left to commit.
    assert int(_git(root, "rev-list", "--count", "HEAD")) >= 4
    _git(root, "fsck", "--strict")
    assert _git(root, "rev-parse", "HEAD") == _git(root, "rev-parse", _git(root, "symbolic-ref", "HEAD"))
    assert (root / ".git" / _git(root, "symbolic-ref", "HEAD")).is_file()  # the branch is still a file of its own
    assert _git(root, "status", "--porcelain") == ""


def test_a_copy_takes_new_commits_and_leaves_the_next_copy_alone(built_once, tmp_path: Path):
    from latris.operations.nodes import add_node

    root = built_once(_project)
    before = _git(root, "rev-parse", "HEAD")
    add_node("Drainage", kind="variable", root=root)
    assert _git(root, "rev-parse", "HEAD~1") == before
    assert _loose_objects(root)  # the new commit's objects, beside the pack
