"""The single chokepoint for all git operations.

Everything that runs ``subprocess`` against ``git`` goes through this module.
Centralising means: one place to add telemetry, one place to stub for tests,
one place to enforce cross-platform quoting rules.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from latris import caller

DEFAULT_BRANCH = "main"

# Bound network git operations (clone/fetch/push/pull) so a dead connection
# can't hang the server or CLI forever. Local ops (commit/status/log) are fast
# and left unbounded. Generous enough for slow links on text-sized projects.
NETWORK_TIMEOUT = 300.0

GENERIC_NAMES = frozenset({"", "root", "user", "admin", "guest", "you"})
GENERIC_EMAILS = frozenset(
    {
        "",
        "you@example.com",
        "user@example.com",
        "root@localhost",
        "admin@localhost",
    }
)


class GitError(RuntimeError):
    """Raised for any git-related failure."""


class IdentityError(GitError):
    """Git author/committer identity is missing or looks generic."""


def which_git() -> Path | None:
    path = shutil.which("git")
    return Path(path) if path else None


def ensure_git_available() -> Path:
    """Return the git binary path or raise ``GitError`` with a per-OS install hint."""
    git = which_git()
    if git is not None:
        return git
    if os.name == "nt":
        hint = "Install via `winget install --id Git.Git` or https://git-scm.com/"
    elif _is_macos():
        hint = "Install via `xcode-select --install` or `brew install git`."
    else:
        hint = "Install via your package manager (e.g. `apt install git`)."
    raise GitError(f"git binary not found on PATH. {hint}")


def _is_macos() -> bool:
    import sys

    return sys.platform == "darwin"


def run_git(
    args: list[str],
    *,
    cwd: Path | None = None,
    check: bool = True,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run ``git <args>`` and return the completed process.

    Always uses a list argument (never ``shell=True``). Text mode, UTF-8.

    ``GIT_TERMINAL_PROMPT=0`` is forced so git fails fast instead of blocking
    on an interactive credential/username prompt — under the server there is
    no terminal to answer one, so a prompt would hang forever. ``timeout``
    (seconds) bounds the call and surfaces as ``GitError`` on expiry; callers
    doing network I/O pass :data:`NETWORK_TIMEOUT`.

    When the request running now is from a person (:mod:`latris.caller`), git is told so for this one
    process, in the environment handed to it: whatever commit it makes (a change, a merge, a revert) has
    that person as author and committer. Nothing is written to this process's environment or to the
    project's git configuration, so another request, running at the same moment, is never affected.
    """
    ensure_git_available()
    cmd = ["git", *args]
    run_env = dict(env) if env is not None else os.environ.copy()
    run_env.setdefault("GIT_TERMINAL_PROMPT", "0")
    carried = caller.person()
    if carried is not None:
        name, email = carried
        run_env.update(
            GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=email, GIT_COMMITTER_NAME=name, GIT_COMMITTER_EMAIL=email
        )
    try:
        result = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd is not None else None,
            env=run_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise GitError(f"git {' '.join(args)} timed out after {timeout}s") from exc
    if check and result.returncode != 0:
        raise GitError(
            f"git {' '.join(args)} failed (exit {result.returncode}):\n"
            f"stdout: {result.stdout.strip()}\nstderr: {result.stderr.strip()}"
        )
    return result


def get_effective_identity(cwd: Path | None = None) -> tuple[str, str]:
    """Return the (name, email) git will actually use for a commit.

    The person the request running now is from comes first (:mod:`latris.caller`; :func:`run_git` hands
    git the same). Otherwise the resolution order matches git's own: env vars override config; config is
    read with local-repo precedence over global when ``cwd`` points inside a repo.
    """
    carried = caller.person()
    if carried is not None:
        return carried
    name = os.environ.get("GIT_AUTHOR_NAME") or os.environ.get("GIT_COMMITTER_NAME") or ""
    email = os.environ.get("GIT_AUTHOR_EMAIL") or os.environ.get("GIT_COMMITTER_EMAIL") or ""
    if name and email:
        return name, email

    try:
        if cwd is not None and (cwd / ".git").exists():
            got_name = run_git(["config", "user.name"], cwd=cwd, check=False).stdout.strip()
            got_email = run_git(["config", "user.email"], cwd=cwd, check=False).stdout.strip()
        else:
            got_name = run_git(["config", "--global", "user.name"], check=False).stdout.strip()
            got_email = run_git(["config", "--global", "user.email"], check=False).stdout.strip()
    except GitError:
        got_name = got_email = ""

    return name or got_name, email or got_email


def ensure_identity(cwd: Path | None = None) -> tuple[str, str]:
    """Verify a usable identity is available. Raise ``IdentityError`` otherwise.

    The person a request carries is held to the same guard as a configured one."""
    name, email = get_effective_identity(cwd)
    if caller.person() is not None:
        return _ensure_carried(name, email)
    if not name:
        raise IdentityError('git user.name is not set. Run: git config --global user.name "Your Name"')
    if not email:
        raise IdentityError('git user.email is not set. Run: git config --global user.email "you@example.com"')
    if name.strip().lower() in GENERIC_NAMES:
        raise IdentityError(
            f"git user.name '{name}' looks generic. Set a real name: git config --global user.name \"Your Name\""
        )
    if email.strip().lower() in GENERIC_EMAILS:
        raise IdentityError(
            f"git user.email '{email}' looks generic. Set a real email: "
            'git config --global user.email "you@example.com"'
        )
    return name, email


def _ensure_carried(name: str, email: str) -> tuple[str, str]:
    """The guard, for the person a request says it is from: the same refusals, worded for whoever set the
    headers, since no ``git config`` would change them."""
    problem = None
    if not name.strip():
        problem = f"no name. Send it in the {caller.PERSON_NAME_HEADER} header"
    elif not email.strip():
        problem = f"no email. Send it in the {caller.PERSON_EMAIL_HEADER} header"
    elif name.strip().lower() in GENERIC_NAMES:
        problem = f"a name that looks generic ('{name}'). Send their own in the {caller.PERSON_NAME_HEADER} header"
    elif email.strip().lower() in GENERIC_EMAILS:
        problem = f"an email that looks generic ('{email}'). Send their own in the {caller.PERSON_EMAIL_HEADER} header"
    if problem:
        raise IdentityError(f"the person this request is from has {problem}.")
    return name, email


def set_local_identity(cwd: Path, name: str, email: str) -> None:
    """Set repo-local ``user.name``/``user.email`` (used per-clone for sync)."""
    run_git(["config", "user.name", name], cwd=cwd)
    run_git(["config", "user.email", email], cwd=cwd)


def get_config(cwd: Path, key: str) -> str | None:
    """Read a git config value, or ``None`` if unset."""
    res = run_git(["config", "--get", key], cwd=cwd, check=False)
    if res.returncode != 0:
        return None
    return res.stdout.strip() or None


def set_config(cwd: Path, key: str, value: str) -> None:
    run_git(["config", key, value], cwd=cwd)


def unset_config(cwd: Path, key: str) -> None:
    """Remove a git config value; a no-op if it isn't set."""
    run_git(["config", "--unset", key], cwd=cwd, check=False)


def init(cwd: Path) -> None:
    """Initialise a git repository at ``cwd`` with ``main`` as the default branch."""
    run_git(["init", f"--initial-branch={DEFAULT_BRANCH}"], cwd=cwd)


def add_all(cwd: Path) -> None:
    run_git(["add", "--all"], cwd=cwd)


def add(cwd: Path, paths: list[Path]) -> None:
    if not paths:
        return
    rel = [str(p.relative_to(cwd)) if p.is_absolute() else str(p) for p in paths]
    run_git(["add", "--", *rel], cwd=cwd)


def unstage(cwd: Path, paths: list[Path]) -> None:
    """Take *paths* out of the next commit, leaving the working tree as it is: the index holds each as HEAD
    has it again (not at all, for a file HEAD doesn't have). For undoing an ``add`` whose commit failed."""
    if not paths:
        return
    rel = [str(p.relative_to(cwd)) if p.is_absolute() else str(p) for p in paths]
    run_git(["reset", "-q", "--", *rel], cwd=cwd, check=False)


def has_staged_changes(cwd: Path) -> bool:
    """True when the index differs from HEAD — i.e. a commit would record something.

    Untracked and unstaged files don't count: they are not part of the next
    commit, so they must not make a no-op write look like a change.
    """
    return run_git(["diff", "--cached", "--quiet"], cwd=cwd, check=False).returncode != 0


def commit(cwd: Path, message: str, *, allow_empty: bool = False) -> str:
    """Create a commit with ``message``. Returns the new commit SHA."""
    run_git(["commit", *(["--allow-empty"] if allow_empty else []), "-m", message], cwd=cwd)
    return head_sha(cwd)


def commit_staged(cwd: Path, message: str, *, allow_empty: bool = False) -> str | None:
    """Commit what is staged and return the new SHA; ``None``, committing nothing, when nothing is.

    One process where :func:`has_staged_changes` then :func:`commit` is two: ``git commit`` exits
    non-zero when there is nothing to commit, and only then is the index checked, so a commit that
    fails for any other reason (a hook, a lock) still raises ``GitError``. No message text is read.
    """
    res = run_git(["commit", *(["--allow-empty"] if allow_empty else []), "-m", message], cwd=cwd, check=False)
    if res.returncode == 0:
        return head_sha(cwd)
    if not allow_empty and not has_staged_changes(cwd):
        return None
    raise GitError(
        f"git commit failed (exit {res.returncode}):\n"
        f"stdout: {res.stdout.strip()}\nstderr: {res.stderr.strip()}"
    )


_HEX = frozenset("0123456789abcdef")


def _head_sha_from_files(cwd: Path) -> str | None:
    """HEAD's commit SHA read straight from ``cwd/.git``, or ``None`` when only git can say.

    Every change is a commit, and the commit's SHA was a second ``git rev-parse`` process each
    time. A commit writes the branch's ref as a loose file (``.git/refs/heads/<branch>``), so that
    file holds the answer. Anything else returns ``None`` and :func:`head_sha` asks git: ``GIT_DIR``
    set, ``cwd`` not the top of the work tree or ``.git`` a file (a worktree, a submodule), a ref
    only in ``packed-refs``, the reftable format, an unborn branch, or contents that aren't a SHA.
    """
    if "GIT_DIR" in os.environ or "GIT_COMMON_DIR" in os.environ:
        return None
    gitdir = cwd / ".git"
    try:
        head = (gitdir / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref: "):
            ref = head[len("ref: "):]
            if not ref.startswith("refs/") or ".." in ref:
                return None
            sha = (gitdir / ref).read_text(encoding="utf-8").strip()
        else:
            sha = head  # detached HEAD
    except (OSError, UnicodeDecodeError):
        return None
    return sha if len(sha) in (40, 64) and set(sha) <= _HEX else None


def head_sha(cwd: Path) -> str:
    return _head_sha_from_files(cwd) or run_git(["rev-parse", "HEAD"], cwd=cwd).stdout.strip()


def head_author(cwd: Path) -> tuple[str, str]:
    """Return (name, email) of the HEAD commit's author."""
    fmt = "%an%n%ae"
    out = run_git(["log", "-1", f"--format={fmt}"], cwd=cwd).stdout.splitlines()
    if len(out) < 2:
        raise GitError("could not parse git log output for HEAD author")
    return out[0], out[1]


def is_repo(cwd: Path) -> bool:
    """True iff ``cwd`` is inside a git working tree."""
    if not cwd.exists():
        return False
    res = run_git(["rev-parse", "--is-inside-work-tree"], cwd=cwd, check=False)
    return res.returncode == 0 and res.stdout.strip() == "true"


# -- Branch operations (lineage) -----------------------------------------------


def current_branch(cwd: Path) -> str:
    """Return the name of the currently checked-out branch."""
    return run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=cwd).stdout.strip()


def list_branches(cwd: Path, *, pattern: str | None = None) -> list[str]:
    """List local branches, optionally filtered by glob pattern."""
    args = ["branch", "--list", "--format=%(refname:short)"]
    if pattern is not None:
        args.append(pattern)
    out = run_git(args, cwd=cwd).stdout
    return [b for b in out.splitlines() if b.strip()]


def create_branch(cwd: Path, name: str, *, start: str | None = None) -> None:
    """Create a new branch at *start* (default: HEAD). Does not checkout."""
    args = ["branch", name]
    if start is not None:
        args.append(start)
    run_git(args, cwd=cwd)


def checkout(cwd: Path, branch: str) -> None:
    """Switch the working tree to *branch*. Raises ``GitError`` on failure."""
    run_git(["checkout", branch], cwd=cwd)


def show_file(cwd: Path, ref: str, path: str) -> str:
    """Read a file's contents from any ref without checkout.

    Raises ``GitError`` if the file does not exist at that ref.
    """
    # git requires forward slashes even on Windows.
    normalised = path.replace("\\", "/")
    return run_git(["show", f"{ref}:{normalised}"], cwd=cwd).stdout


def recent_commits(cwd: Path, limit: int = 20) -> list[dict[str, str]]:
    """Return the *limit* most recent commits as dicts.

    Each dict has keys: ``sha``, ``author_name``, ``author_email``,
    ``timestamp`` (ISO-8601), ``subject``.
    """
    sep = "%x00"  # NUL byte separator within a record
    fmt = f"%H{sep}%an{sep}%ae{sep}%aI{sep}%s"
    result = run_git(
        ["log", f"-{limit}", f"--format={fmt}"],
        cwd=cwd,
        check=False,
    )
    if result.returncode != 0 or not result.stdout.strip():
        return []
    entries: list[dict[str, str]] = []
    for line in result.stdout.strip().splitlines():
        parts = line.split("\x00")
        if len(parts) < 5:
            continue
        entries.append(
            {
                "sha": parts[0],
                "author_name": parts[1],
                "author_email": parts[2],
                "timestamp": parts[3],
                "subject": parts[4],
            }
        )
    return entries


def log_text(
    cwd: Path,
    fmt: str,
    *,
    limit: int,
    first_parent: bool = False,
    name_only: bool = False,
    follow: bool = False,
    paths: list[str] | None = None,
) -> str:
    """``git log`` in the caller's own format: the newest *limit* commits, optionally only those touching
    *paths*. The caller parses the text; raises ``GitError`` when git does."""
    args = ["log", f"-n{limit}", f"--format={fmt}"]
    args += ["--first-parent"] if first_parent else []
    args += ["--name-only"] if name_only else []
    args += ["--follow"] if follow else []
    args += ["--", *paths] if paths else []
    return run_git(args, cwd=cwd).stdout


def changed_between(cwd: Path, base: str, head: str) -> str:
    """What changed from *base* to *head*, as ``git diff --name-status -z`` writes it (NUL-separated)."""
    return run_git(["diff", "--name-status", "-z", f"{base}..{head}"], cwd=cwd).stdout


def status_text(cwd: Path) -> str:
    """The working tree and index against HEAD, untracked files included, as ``git status
    --porcelain=v1 -z`` writes it (NUL-separated)."""
    return run_git(["status", "--porcelain=v1", "-z", "--untracked-files=all"], cwd=cwd).stdout


def untracked_files(cwd: Path) -> set[str]:
    """Files git doesn't track and doesn't ignore, as paths relative to ``cwd``; empty outside a repository."""
    result = run_git(["ls-files", "--others", "--exclude-standard", "-z"], cwd=cwd, check=False)
    if result.returncode != 0:
        return set()
    return {f for f in result.stdout.split("\0") if f}


def has_uncommitted_changes(cwd: Path) -> bool:
    """True if the working tree or index has uncommitted changes."""
    out = run_git(["status", "--porcelain"], cwd=cwd).stdout
    return bool(out.strip())


def paths_uncommitted(cwd: Path, paths: list[str]) -> bool:
    """Whether any of *paths* (relative to *cwd*) differs from HEAD in the working tree or the index, or
    isn't tracked. True when there is no commit to compare with, or *cwd* isn't a repository."""
    if not paths:
        return False
    done = run_git(["status", "--porcelain=v1", "-z", "--untracked-files=all", "--", *paths], cwd=cwd, check=False)
    if done.returncode != 0 or not ref_exists(cwd, "HEAD"):
        return True
    return bool(done.stdout.strip("\0"))


def has_conflicts(cwd: Path) -> bool:
    """True if the working tree has unmerged (conflicted) paths."""
    out = run_git(["diff", "--name-only", "--diff-filter=U"], cwd=cwd).stdout
    return bool(out.strip())


# -- Remote operations (sync) -------------------------------------------------
#
# Every remote function accepts an optional ``env`` so callers can inject a
# credential-providing environment (e.g. ``GIT_ASKPASS`` + a one-shot token)
# at push/pull time without persisting secrets in the remote URL or git config.


def init_bare(path: Path) -> None:
    """Initialise a bare repository at *path* (a push/pull target)."""
    run_git(["init", "--bare", f"--initial-branch={DEFAULT_BRANCH}", str(path)])


def list_remotes(cwd: Path) -> dict[str, str]:
    """Return a mapping of remote name → fetch URL."""
    out = run_git(["remote", "-v"], cwd=cwd).stdout
    remotes: dict[str, str] = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[-1] == "(fetch)":
            remotes[parts[0]] = parts[1]
    return remotes


def has_remote(cwd: Path, name: str = "origin") -> bool:
    return name in list_remotes(cwd)


def remote_add(cwd: Path, name: str, url: str) -> None:
    """Add a remote named *name* pointing at *url*."""
    run_git(["remote", "add", name, url], cwd=cwd)


def remote_set_url(cwd: Path, name: str, url: str) -> None:
    """Point an existing remote at a new URL."""
    run_git(["remote", "set-url", name, url], cwd=cwd)


def clone(url: str, dest: Path, *, env: dict[str, str] | None = None) -> None:
    """Clone *url* into *dest* (which must not already exist)."""
    run_git(["clone", url, str(dest)], env=env, timeout=NETWORK_TIMEOUT)


def resolve_commit(cwd: Path, ref: str) -> str:
    """The full sha of the commit *ref* names (a sha, a prefix, a branch or a tag). Raises ``GitError``."""
    return run_git(["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], cwd=cwd).stdout.strip()


def ref_exists(cwd: Path, ref: str) -> bool:
    """Whether *ref* names a commit here (a branch, ``remote/branch``, a tag or a sha)."""
    return run_git(["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], cwd=cwd, check=False).returncode == 0


def first_commit(cwd: Path) -> str:
    """The sha of the oldest commit HEAD descends from. Raises ``GitError`` when there is none."""
    found = run_git(["rev-list", "--max-parents=0", "HEAD"], cwd=cwd).stdout.split()
    if not found:
        raise GitError("no commits yet")
    return found[0]


def discard_changes(cwd: Path) -> None:
    """Put every tracked file back as HEAD has it (untracked files stay). Never raises."""
    run_git(["checkout", "--", "."], cwd=cwd, check=False)


def revert_staged(cwd: Path, shas: list[str]) -> None:
    """Stage the reverse of *shas*, newest first, without committing. On a conflict, puts the tree back
    and raises ``GitError``. The caller commits, then calls :func:`revert_done`."""
    try:
        run_git(["revert", "--no-commit", *shas], cwd=cwd)
    except GitError:
        run_git(["revert", "--abort"], cwd=cwd, check=False)
        raise


def revert_done(cwd: Path) -> None:
    """Clear the state :func:`revert_staged` leaves, once its change is committed (or abandoned)."""
    run_git(["revert", "--quit"], cwd=cwd, check=False)


def export_commit(cwd: Path, sha: str, dest: Path) -> None:
    """Write the files of commit *sha* into *dest* (which must not exist), without touching *cwd*.

    A local clone with no checkout, then a detached checkout of the commit: nothing is written to the
    source repository (a worktree would register itself there). *dest* keeps no ``.git``.
    """
    run_git(["clone", "--quiet", "--no-checkout", str(cwd), str(dest)])
    run_git(["-c", "advice.detachedHead=false", "checkout", "--quiet", "--detach", sha], cwd=dest)
    remove_tree(dest / ".git")


def remove_tree(path: Path) -> None:
    """Delete *path* recursively, best effort — including git's read-only object files.

    On Windows git writes its objects read-only and a plain ``shutil.rmtree`` fails on them
    (silently, with ``ignore_errors``); clear the bit and retry each one. The write bit is added
    to what the path has, not put in its place: on Linux and macOS a folder left with only it
    can't be read or entered, so whatever couldn't be deleted would be locked away.
    """
    import stat
    import sys

    def _retry(func, p, _exc):  # noqa: ANN001 — shutil's callback signature
        try:
            os.chmod(p, os.lstat(p).st_mode | stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    if not path.exists():
        return
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_retry)
    else:
        shutil.rmtree(path, onerror=_retry)


def list_files(cwd: Path, ref: str, paths: list[str]) -> list[str]:
    """The files under *paths* at *ref*, as repository-relative paths. Empty when there are none."""
    done = run_git(["ls-tree", "-r", "--name-only", ref, "--", *paths], cwd=cwd, check=False)
    return [ln for ln in done.stdout.splitlines() if ln.strip()] if done.returncode == 0 else []


def is_dirty(cwd: Path) -> bool:
    """Does the working tree differ from HEAD (uncommitted or untracked files)? False outside a repository."""
    done = run_git(["status", "--porcelain"], cwd=cwd, check=False)
    return done.returncode == 0 and bool(done.stdout.strip())


def changed_paths(cwd: Path, base: str, head: str, paths: list[str]) -> list[str]:
    """The files under *paths* that differ between two commits."""
    out = run_git(["diff", "--name-only", base, head, "--", *paths], cwd=cwd).stdout
    return [ln for ln in out.splitlines() if ln.strip()]


def fetch(cwd: Path, remote: str = "origin", *, env: dict[str, str] | None = None) -> None:
    run_git(["fetch", remote], cwd=cwd, env=env, timeout=NETWORK_TIMEOUT)


def fetch_branch(
    cwd: Path,
    remote: str,
    refspec: str,
    *,
    env: dict[str, str] | None = None,
) -> None:
    """Fetch a single *refspec* from *remote* (e.g. ``"lineage/X:lineage/X"``).

    Used to fast-forward or materialise a non-checked-out local branch without
    touching the working tree. A bare ``src:dst`` refspec only updates ``dst``
    if it can fast-forward; git refuses a non-ff update unless forced.
    """
    run_git(["fetch", remote, refspec], cwd=cwd, env=env, timeout=NETWORK_TIMEOUT)


def list_remote_branches(
    cwd: Path,
    remote: str = "origin",
    *,
    pattern: str | None = None,
) -> list[str]:
    """List remote-tracking branches for *remote* as short names.

    Reads ``refs/remotes/<remote>/*`` from the local ref store — reflects the
    last fetch, no network. Returns short names (``main``, ``lineage/<ULID>``);
    excludes the symbolic ``HEAD`` ref. *pattern* is a trailing glob applied to
    the short name.
    """
    base = f"refs/remotes/{remote}/"
    args = ["for-each-ref", "--format=%(refname:short)", base + (pattern or "")]
    out = run_git(args, cwd=cwd).stdout
    prefix = f"{remote}/"
    names: list[str] = []
    for line in out.splitlines():
        short = line.strip()
        if not short or short == f"{remote}/HEAD":
            continue
        names.append(short[len(prefix):] if short.startswith(prefix) else short)
    return names


def push(
    cwd: Path,
    remote: str = "origin",
    branch: str | None = None,
    *,
    set_upstream: bool = False,
    env: dict[str, str] | None = None,
) -> None:
    args = ["push"]
    if set_upstream:
        args.append("--set-upstream")
    args.append(remote)
    if branch:
        args.append(branch)
    run_git(args, cwd=cwd, env=env, timeout=NETWORK_TIMEOUT)


def pull(
    cwd: Path,
    remote: str = "origin",
    branch: str | None = None,
    *,
    env: dict[str, str] | None = None,
) -> None:
    """Fetch and merge from *remote* (never rebases — preserves shared history)."""
    args = ["pull", "--no-rebase", remote]
    if branch:
        args.append(branch)
    run_git(args, cwd=cwd, env=env, timeout=NETWORK_TIMEOUT)


def complete_merge_with(cwd: Path, side: str) -> str:
    """Finish a conflicted merge by taking one side wholesale.

    *side* is ``"ours"`` (keep local) or ``"theirs"`` (keep remote). Resolves
    every conflicted path to that side, stages, and commits the merge. Returns
    the new HEAD sha.
    """
    if side not in ("ours", "theirs"):
        raise GitError(f"merge side must be 'ours' or 'theirs', got {side!r}")
    run_git(["checkout", f"--{side}", "--", "."], cwd=cwd)
    run_git(["add", "--all"], cwd=cwd)
    run_git(["commit", "--no-edit"], cwd=cwd)
    return head_sha(cwd)


def abort_merge(cwd: Path) -> None:
    """Abort an in-progress merge, restoring the pre-merge state."""
    run_git(["merge", "--abort"], cwd=cwd)


def merge_ours(cwd: Path, ref: str, *, env: dict[str, str] | None = None) -> str:
    """Merge *ref* into the current branch keeping our tree entirely (``-s ours``).

    Records *ref* as a merged ancestor without changing a single file, so a
    later push fast-forwards the remote while the working tree stays as-is.
    Returns the new HEAD sha. Used by Reconcile (keep mine).
    """
    run_git(["merge", "-s", "ours", "--no-edit", ref], cwd=cwd, env=env)
    return head_sha(cwd)


def reset_hard(cwd: Path, ref: str) -> str:
    """Move the current branch (and working tree) to *ref* (``reset --hard``).

    Destructive to the current branch's tip, so callers must snapshot anything
    worth keeping onto another branch first. Returns the new HEAD sha. Used by
    Reconcile (keep theirs), after the local line is preserved on an archived
    branch.
    """
    run_git(["reset", "--hard", ref], cwd=cwd)
    return head_sha(cwd)


def restore_to(cwd: Path, ref: str) -> None:
    """Put the working tree back to commit *ref*, removing the commits after it and the files they or the
    working tree added (untracked, not ignored). Only for undoing an operation that started from a clean
    tree, so nobody's own work is lost: the library's load into a project, when it fails part-way."""
    run_git(["reset", "--hard", ref], cwd=cwd)
    run_git(["clean", "-fd"], cwd=cwd)


def _count_left_right(cwd: Path, range_expr: str) -> tuple[int, int] | None:
    """Parse ``rev-list --left-right --count <range>`` into ``(ahead, behind)``.

    The range is ``<left>...<right>``; git prints ``<behind> <ahead>`` (left
    count, right count). ``None`` if the command fails or output is malformed.
    """
    res = run_git(["rev-list", "--left-right", "--count", range_expr], cwd=cwd, check=False)
    if res.returncode != 0:
        return None
    parts = res.stdout.split()
    if len(parts) != 2:
        return None
    behind, ahead = int(parts[0]), int(parts[1])
    return ahead, behind


def ahead_behind(cwd: Path, upstream: str | None = None) -> tuple[int, int] | None:
    """Return ``(ahead, behind)`` commit counts vs *upstream*, or ``None``.

    ``None`` means no upstream is configured (or the ref is unknown). Counts
    reflect the last fetch — this does not touch the network.
    """
    ref = upstream or "@{upstream}"
    return _count_left_right(cwd, f"{ref}...HEAD")


def branch_ahead_behind(cwd: Path, branch: str, upstream: str) -> tuple[int, int] | None:
    """Return ``(ahead, behind)`` of *branch* vs *upstream*, or ``None``.

    Unlike :func:`ahead_behind` (which is hard-wired to ``HEAD``), this compares
    any local *branch* against any *upstream* ref (typically
    ``origin/<branch>``) without a checkout. Counts reflect the last fetch — no
    network. ``None`` if either ref is unknown.
    """
    return _count_left_right(cwd, f"{upstream}...{branch}")


# -- Commit metadata (for ULID-redundant timestamp replacement) ---------------


@lru_cache(maxsize=4096)
def _commit_timestamp_cached(cwd_str: str, sha: str) -> datetime:
    iso = run_git(["log", "-1", "--format=%aI", sha], cwd=Path(cwd_str)).stdout.strip()
    return datetime.fromisoformat(iso)


def commit_timestamp(sha: str, cwd: Path) -> datetime:
    """Return the author timestamp of *sha* as a timezone-aware datetime.

    Commits are immutable, so the result is LRU-cached per (cwd, sha).
    """
    return _commit_timestamp_cached(str(cwd), sha)


def commit_timestamp_many(shas: list[str], cwd: Path) -> dict[str, datetime]:
    """Batch variant of :func:`commit_timestamp` — one git invocation for many shas.

    Useful for Milestone log renders where every milestone references a sha.
    Cache-warms ``_commit_timestamp_cached`` for subsequent single lookups.
    """
    if not shas:
        return {}
    result: dict[str, datetime] = {}
    uncached: list[str] = []
    for sha in shas:
        try:
            result[sha] = _commit_timestamp_cached(str(cwd), sha)
        except (GitError, ValueError):
            uncached.append(sha)
    if uncached:
        out = run_git(
            ["log", "--no-walk", "--format=%H %aI", *uncached],
            cwd=cwd,
        ).stdout
        for line in out.splitlines():
            sha, _, iso = line.partition(" ")
            if sha and iso:
                result[sha] = datetime.fromisoformat(iso)
    return result
