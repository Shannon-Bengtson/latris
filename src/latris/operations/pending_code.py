"""A step's code sent with a try, read in place of the project's file until the draft is kept
(docs/engineering/DATA.md → "A draft step", "Where it runs").

A client of a server whose host supplies a runner can try a step with new code: the text of the step's
file, sent with the try. That text goes to the runner in the run request and is kept with the draft
(``DraftStep.code``). **The project's file is written only when the draft is kept** (``write``, from
``recipe_drafts.keep_step``): until then the working tree holds what it held, and discarding the draft
leaves nothing behind.

So everything that reads a step's code as text (the recipe check, the code a run request carries, the
fingerprint a draft was tried against) must read the pending text where there is one. ``holding`` makes
it so for as long as it lasts, and ``is_file``, ``read_bytes`` and ``read_text`` are how those readers
read a code file. Nothing here runs or imports the text.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator, Mapping
from contextvars import ContextVar
from pathlib import Path
from types import MappingProxyType

from latris.repo.layout import ProjectPaths, contained_path
from latris.schema.hosted_runs import valid_code_path

# The most a code file sent with a try may hold, in bytes of UTF-8: a step's file is a function or a few.
MOST = 256 * 1024

# The pending texts in force, by the resolved path of the file each stands in for.
_PENDING: ContextVar[Mapping[Path, bytes]] = ContextVar("latris_pending_step_code",
                                                        default=MappingProxyType({}))


def checked(paths: ProjectPaths, code: Mapping[str, str]) -> dict[str, str]:
    """*code* (each file's path from ``data/`` and its text) as it may be tried: every path a Python file
    under ``steps/`` that stays inside the project's ``data/steps/``, every text within ``MOST``, with
    Windows line endings read as ``\\n``. ``ValueError`` says what to change."""
    out: dict[str, str] = {}
    for name, text in code.items():
        valid_code_path(name)
        target = paths.data_dir / name
        try:
            contained_path(paths.data_steps_dir, target)
        except ValueError:
            raise ValueError(f"code file {name!r} would be written outside data/steps/") from None
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise ValueError(f"data/{name} is a link or a folder, so the step's code can't be written there")
        text = text.replace("\r\n", "\n")
        try:
            size = len(text.encode("utf-8"))
        except UnicodeEncodeError:
            raise ValueError(f"the code sent for {name!r} isn't text that can be written as UTF-8") from None
        if size > MOST:
            raise ValueError(f"the code sent for {name!r} is {size} bytes: a step's file is at most {MOST}")
        out[name] = text
    return out


@contextlib.contextmanager
def holding(paths: ProjectPaths, code: Mapping[str, str] | None) -> Iterator[None]:
    """Read each file *code* names (by its path from ``data/``) as the text given, for as long as this
    lasts, wherever a step's code is read as text. With no code, nothing changes."""
    if not code:
        yield
        return
    texts = {**_PENDING.get(),
             **{(paths.data_dir / name).resolve(): text.encode("utf-8") for name, text in code.items()}}
    token = _PENDING.set(texts)
    try:
        yield
    finally:
        _PENDING.reset(token)


def _pending(file: Path) -> bytes | None:
    pending = _PENDING.get()
    return pending.get(file.resolve()) if pending else None


def is_file(file: Path) -> bool:
    """Whether *file* is a code file that can be read: one with a pending text, or one that is there."""
    return _pending(file) is not None or file.is_file()


def read_bytes(file: Path) -> bytes:
    """*file*'s bytes: its pending text when it has one, and otherwise what the project holds."""
    pending = _pending(file)
    return file.read_bytes() if pending is None else pending


def read_text(file: Path) -> str:
    """*file*'s text, read as UTF-8 (``UnicodeDecodeError`` when the project's file isn't)."""
    return read_bytes(file).decode("utf-8")


def under(folder: Path) -> list[Path]:
    """The files with a pending text inside *folder*, which the folder itself may not hold yet."""
    folder = folder.resolve()
    return [file for file in _PENDING.get() if folder in file.parents]


def write(paths: ProjectPaths, code: Mapping[str, str]) -> tuple[list[Path], dict[Path, bytes | None]]:
    """Write each of *code*'s texts to its file under ``data/``: the files written, and what each held
    before (None: it wasn't there), for ``restore``."""
    before: dict[Path, bytes | None] = {}
    written: list[Path] = []
    try:
        for name, text in checked(paths, code).items():
            target = paths.data_dir / name
            before[target] = target.read_bytes() if target.is_file() else None
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
            written.append(target)
    except BaseException:
        restore(before)
        raise
    return written, before


def restore(before: Mapping[Path, bytes | None]) -> None:
    """Put back what ``write`` found: each file as it was, and none where there was none."""
    for target, was in before.items():
        if was is None:
            target.unlink(missing_ok=True)
        else:
            target.write_bytes(was)
