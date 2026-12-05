from __future__ import annotations

from pathlib import Path

import pytest

from latris.repo import git


def test_ensure_git_available_returns_path() -> None:
    path = git.ensure_git_available()
    assert path.exists()


def test_ensure_identity_accepts_env(git_identity: tuple[str, str]) -> None:
    name, email = git.ensure_identity()
    assert name == git_identity[0]
    assert email == git_identity[1]


def test_ensure_identity_rejects_generic(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_AUTHOR_NAME", "root")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "you@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "root")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "you@example.com")
    with pytest.raises(git.IdentityError, match="generic"):
        git.ensure_identity()


def test_init_add_commit_roundtrip(tmp_path: Path, git_identity: tuple[str, str]) -> None:
    repo = tmp_path / "r"
    repo.mkdir()
    git.init(repo)
    assert (repo / ".git").is_dir()

    (repo / "hello.txt").write_text("hi\n", encoding="utf-8", newline="")
    git.add_all(repo)
    sha = git.commit(repo, "Add hello")
    assert len(sha) == 40  # full SHA-1
    assert git.head_sha(repo) == sha

    name, email = git.head_author(repo)
    assert name == git_identity[0]
    assert email == git_identity[1]


def test_is_repo_true_and_false(tmp_path: Path, git_identity: tuple[str, str]) -> None:
    assert git.is_repo(tmp_path / "missing") is False
    (tmp_path / ".gitkeep").touch()  # unrelated file
    git.init(tmp_path)
    assert git.is_repo(tmp_path) is True


def test_commit_timestamp_returns_aware_datetime(
    tmp_path: Path,
    git_identity: tuple[str, str],
) -> None:
    repo = tmp_path / "r"
    repo.mkdir()
    git.init(repo)
    (repo / "f.txt").write_text("x\n", encoding="utf-8", newline="")
    git.add_all(repo)
    sha = git.commit(repo, "Initial")

    ts = git.commit_timestamp(sha, repo)
    assert ts.tzinfo is not None


def test_commit_timestamp_many_batches(
    tmp_path: Path,
    git_identity: tuple[str, str],
) -> None:
    repo = tmp_path / "r"
    repo.mkdir()
    git.init(repo)
    shas: list[str] = []
    for i in range(3):
        (repo / f"f{i}.txt").write_text(str(i), encoding="utf-8", newline="")
        git.add_all(repo)
        shas.append(git.commit(repo, f"Commit {i}"))

    out = git.commit_timestamp_many(shas, repo)
    assert set(out) == set(shas)
    assert all(ts.tzinfo is not None for ts in out.values())
    # Empty input returns empty dict, not error.
    assert git.commit_timestamp_many([], repo) == {}


def _rev_parse(repo: Path) -> str:
    return git.run_git(["rev-parse", "HEAD"], cwd=repo).stdout.strip()


def test_head_sha_read_from_files_is_what_git_says(tmp_path: Path, git_identity: tuple[str, str]) -> None:
    """``head_sha`` reads the loose ref; wherever it can't, it asks git, and the answer is the same."""
    repo = tmp_path / "r"
    repo.mkdir()
    git.init(repo)
    with pytest.raises(git.GitError):  # an unborn branch has no HEAD commit
        git.head_sha(repo)
    assert git._head_sha_from_files(repo) is None

    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    git.add_all(repo)
    first = git.commit(repo, "a")
    assert git._head_sha_from_files(repo) == first == _rev_parse(repo)

    git.run_git(["pack-refs", "--all"], cwd=repo)  # the branch only in packed-refs: git answers
    assert not (repo / ".git" / "refs" / "heads" / "main").exists()
    assert git._head_sha_from_files(repo) is None and git.head_sha(repo) == first

    (repo / "b.txt").write_text("b\n", encoding="utf-8")
    git.add_all(repo)
    second = git.commit(repo, "b")  # a commit writes the loose ref again
    assert second != first and git._head_sha_from_files(repo) == second == _rev_parse(repo)

    git.run_git(["checkout", "-q", "--detach", first], cwd=repo)  # detached: HEAD holds the SHA
    assert git._head_sha_from_files(repo) == first == git.head_sha(repo)

    sub = repo / "sub"
    sub.mkdir()
    assert git._head_sha_from_files(sub) is None and git.head_sha(sub) == first  # not the top: git answers


def test_head_sha_asks_git_when_git_dir_is_set(
    tmp_path: Path, git_identity: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "r"
    repo.mkdir()
    git.init(repo)
    git.commit(repo, "empty", allow_empty=True)
    monkeypatch.setenv("GIT_DIR", str(repo / ".git"))
    assert git._head_sha_from_files(repo) is None and git.head_sha(repo) == _rev_parse(repo)


def test_commit_staged_commits_skips_or_raises(tmp_path: Path, git_identity: tuple[str, str]) -> None:
    """One ``git commit``: the new SHA, ``None`` with nothing staged, ``GitError`` when git refuses."""
    repo = tmp_path / "r"
    repo.mkdir()
    git.init(repo)
    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    git.add_all(repo)
    sha = git.commit_staged(repo, "a")
    assert sha == _rev_parse(repo)

    (repo / "untracked.txt").write_text("u\n", encoding="utf-8")  # not staged: not part of a commit
    assert git.commit_staged(repo, "nothing") is None and _rev_parse(repo) == sha
    assert git.commit_staged(repo, "empty on purpose", allow_empty=True) not in (None, sha)

    hook = repo / ".git" / "hooks" / "pre-commit"  # a commit refused with changes staged still fails
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    git.add_all(repo)
    with pytest.raises(git.GitError, match="git commit failed"):
        git.commit_staged(repo, "refused")
