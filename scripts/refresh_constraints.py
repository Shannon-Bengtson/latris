#!/usr/bin/env python3
"""The versions CI installs for the tests, pinned in one committed file, and how that file moves.

CI used to install whatever versions of the dependencies were newest that minute, so a pull request was
tested against one set and the release, hours later, against another: a dependency's release could turn
a run red with no change of ours (#544, #545). So every install step of ``.github/workflows/ci.yml``
that feeds the tests names a constraints file (``pip install -c .github/ci-constraints.txt``), which
gives the exact version of everything those steps install: what ``pyproject.toml`` names and what those
packages need in turn, on every supported Python and system, and what pip installs to build the project
itself (``[build-system] requires``; a step sets ``PIP_BUILD_CONSTRAINT`` to the file so that pip's build
environments read it too). What people install doesn't change:
``pyproject.toml`` keeps its ranges, and the wheel carries no pins.

This script writes that file. It resolves the newest versions the project's own ranges allow and says
what moved:

    python scripts/refresh_constraints.py            # rewrite the file, and list what moved
    python scripts/refresh_constraints.py --check    # list what a refresh would move; change nothing
    python scripts/refresh_constraints.py --keep     # pin what is missing (a new dependency, a changed
                                                     # range); move nothing that still fits

``--check`` exits 0 when the file is the newest the ranges allow and 1 when something would move; 2
means it couldn't tell (no resolver, no index, ranges nothing satisfies). The weekly health agent runs
the refresh and hands the result over in its weekly piece, so a new release of a dependency is met in
a pull request's CI, on the whole matrix (docs/engineering/TESTING.md → "What CI installs").

The file is one resolution for every environment CI has: a package whose newest version differs by
Python, or that only one system installs, is a line with a marker (``numpy==… ; python_full_version <
'3.12'``), which ``pip install -c`` reads. The resolving is uv's (``uv pip compile --universal``): pip
resolves only for the Python and system it runs on. uv is needed only to run this script; installing
from the file is plain pip.

The file's first lines say how it was made (the day, the extras, and anything pinned beside them with
``--also``: a tool CI installs, or what a build needs that no metadata names, such as ``setuptools`` for
a dependency with no wheel), and a refresh reads them from there, so ``--file`` and ``--project`` are all another
project needs: ``--project ../app --file ../app/.github/ci-constraints.txt --extra dev`` the first
time, and no ``--extra`` after that.

``--without NAME`` leaves one package's own line out of the file, while what that package needs is still
pinned. It is for a package the project already holds to one exact version that something else moves (a
project that names ``latris==X`` and follows each release of it): a line for it in the file would
refuse the very install that moves it. The file's ``# without:`` line keeps the name, like the extras.
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import NamedTuple

DEFAULT_FILE = ".github/ci-constraints.txt"

HEADER = """\
# The exact versions CI installs for the tests: every install step of .github/workflows/ci.yml that
# feeds them names this file (`pip install -c`). One resolution for every supported Python and system;
# a line with a marker holds only where the marker does. pyproject.toml keeps the ranges people install
# from, and the built wheel is still tried against the newest versions.
#
# Written by scripts/refresh_constraints.py: don't edit it by hand. A new dependency or a changed
# range: `python scripts/refresh_constraints.py --keep`. Newer versions: the same with no option,
# which the weekly health agent runs (docs/engineering/TESTING.md, "What CI installs").
"""

_FIELD = re.compile(r"^# (refreshed|extras|also|without): ?(.*)$")
_PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;]+)\s*(?:;\s*(.+))?$")


class Problem(Exception):
    """The file can't be read, or the versions can't be resolved; the message says which."""


class Constraints(NamedTuple):
    refreshed: dt.date | None
    extras: tuple[str, ...]
    also: tuple[str, ...]
    pins: tuple[str, ...]  # each ``name==version`` line, with its marker when it has one
    without: tuple[str, ...] = ()  # packages whose own line is left out (the project pins them itself)


def today() -> dt.date:
    return dt.datetime.now(dt.UTC).date()


def name_of(pin: str) -> str:
    """The package a pin line names, as an index spells it (``Ruamel.YAML_clib`` is ``ruamel-yaml-clib``)."""
    match = _PIN.match(pin)
    if not match:
        raise Problem(f"not a pinned version: {pin!r}")
    return re.sub(r"[-_.]+", "-", match.group(1)).lower()


def parse(text: str) -> Constraints:
    fields: dict[str, str] = {}
    pins = []
    for raw in text.splitlines():
        line = raw.strip()
        field = _FIELD.match(line)
        if field:
            fields[field.group(1)] = field.group(2).strip()
        elif line and not line.startswith("#"):
            name_of(line)
            pins.append(line)
    try:
        refreshed = dt.date.fromisoformat(fields["refreshed"]) if fields.get("refreshed") else None
    except ValueError as exc:
        raise Problem(f"`# refreshed:` isn't a date: {fields['refreshed']!r}") from exc

    def names(key: str) -> tuple[str, ...]:
        return tuple(part.strip() for part in fields.get(key, "").split(",") if part.strip())

    return Constraints(refreshed, names("extras"), names("also"), tuple(pins), names("without"))


def render(found: Constraints) -> str:
    lines = [HEADER.rstrip("\n"), "#", f"# refreshed: {found.refreshed.isoformat() if found.refreshed else ''}",
             f"# extras: {', '.join(found.extras)}"]
    if found.also:
        lines.append(f"# also: {', '.join(found.also)}")
    if found.without:
        lines.append(f"# without: {', '.join(found.without)}")
    return "\n".join([*lines, "", *found.pins]) + "\n"


def oldest_python(project: Path) -> str:
    """The oldest Python the project supports: the resolution is for it and everything newer."""
    try:
        with (project / "pyproject.toml").open("rb") as fh:
            wanted = tomllib.load(fh)["project"]["requires-python"]
    except (OSError, KeyError, tomllib.TOMLDecodeError) as exc:
        raise Problem(f"{project / 'pyproject.toml'} doesn't say which Pythons it supports "
                      f"(`requires-python`): {exc}") from exc
    match = re.search(r">=\s*(\d+\.\d+)", wanted)
    if not match:
        raise Problem(f"`requires-python = {wanted!r}` has no oldest version (`>=3.11`)")
    return match.group(1)


def build_requires(project: Path) -> tuple[str, ...]:
    """What builds the project (``[build-system] requires``): pip installs it too, to install the project."""
    with (project / "pyproject.toml").open("rb") as fh:
        return tuple(tomllib.load(fh).get("build-system", {}).get("requires", ()))


def find_uv() -> str | None:
    """uv, from the PATH, or from the package of that name when it is installed for this Python."""
    found = shutil.which("uv")
    if found is None:
        try:
            from uv import find_uv_bin  # the `uv` package's own way to its program
            found = find_uv_bin()
        except (ImportError, FileNotFoundError):
            return None
    return found


def resolve(project: Path, extras: tuple[str, ...], also: tuple[str, ...], *, index: list[str],
            keep: tuple[str, ...] = (), without: tuple[str, ...] = ()) -> tuple[str, ...]:
    """The pins of the project's dependencies, those extras, what builds the project and those tools: the
    newest the ranges allow, or, given ``keep``, those pins wherever they still fit. A package named in
    ``without`` is resolved like any other, so what it needs is pinned, and has no line of its own."""
    uv = find_uv()
    if uv is None:
        raise Problem("uv isn't installed, and it does the resolving (`pip install uv`): pip resolves only "
                      "for the Python and system it runs on, and this file is for every one CI has")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "constraints.txt"
        sources = [str(project / "pyproject.toml")]
        python = oldest_python(project)
        beside = (*build_requires(project), *also)
        if beside:
            tools = Path(tmp) / "also.in"
            tools.write_text("\n".join(beside) + "\n", encoding="utf-8")
            sources.append(str(tools))
        if keep:
            # uv prefers the versions already in the file it writes to.
            out.write_text("\n".join(keep) + "\n", encoding="utf-8")
        cmd = [uv, "pip", "compile", *sources, *(arg for extra in extras for arg in ("--extra", extra)),
               "--universal", "--python-version", python, "--no-header", "--no-annotate",
               "--no-config", "--quiet", "--output-file", str(out), *([] if keep else ["--upgrade"]),
               *(arg for name in without for arg in ("--no-emit-package", name)), *index]
        done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)
        if done.returncode:
            raise Problem("the versions couldn't be resolved:\n" + (done.stderr or done.stdout).strip())
        pins = parse(out.read_text(encoding="utf-8")).pins
    return tuple(sorted(pins, key=lambda pin: (name_of(pin), pin)))


def moved(old: tuple[str, ...], new: tuple[str, ...]) -> list[str]:
    """What differs between two sets of pins, a line per package, in words."""

    def by_name(pins: tuple[str, ...]) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        for pin in pins:
            match = _PIN.match(pin)
            assert match, pin
            found.setdefault(name_of(pin), []).append(
                match.group(2) + (f" (where {match.group(3)})" if match.group(3) else ""))
        return {name: sorted(versions) for name, versions in found.items()}

    before, after = by_name(old), by_name(new)
    lines = []
    for name in sorted(before.keys() | after.keys()):
        was, now = before.get(name), after.get(name)
        if was == now:
            continue
        if was is None:
            lines.append(f"{name}: new, {', '.join(now or [])}")
        elif now is None:
            lines.append(f"{name}: no longer installed (was {', '.join(was)})")
        else:
            lines.append(f"{name}: {', '.join(was)} -> {', '.join(now)}")
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--check", action="store_true",
                    help="say whether the file is the newest the ranges allow and what would move; change nothing")
    ap.add_argument("--keep", action="store_true",
                    help="pin what the file lacks and move only what no longer fits the ranges")
    ap.add_argument("--project", default=".", help="the folder whose pyproject.toml gives the ranges")
    ap.add_argument("--file", default="", help=f"the constraints file (default: {DEFAULT_FILE} in the project)")
    ap.add_argument("--extra", action="append", default=[],
                    help="an extra of the project to pin (repeat); default: the ones the file names")
    ap.add_argument("--also", action="append", default=[],
                    help="a package CI installs beside the extras (a tool, a build's need), to pin as well "
                         "(repeat); default: the file's")
    ap.add_argument("--without", action="append", default=[],
                    help="a package the project holds to an exact version itself: pin what it needs, and leave "
                         "its own line out (repeat); default: the file's")
    ap.add_argument("--index-url", help="resolve against this index and not PyPI")
    ap.add_argument("--find-links", help="a folder of wheels to resolve from as well")
    ap.add_argument("--no-index", action="store_true", help="resolve from --find-links alone")
    args = ap.parse_args(argv)
    if args.check and args.keep:
        ap.error("--check asks what a refresh would move; it doesn't go with --keep")

    project = Path(args.project)
    path = Path(args.file) if args.file else project / DEFAULT_FILE
    index = [*(["--index-url", args.index_url] if args.index_url else []),
             *(["--find-links", args.find_links] if args.find_links else []),
             *(["--no-index"] if args.no_index else [])]
    try:
        old = parse(path.read_text(encoding="utf-8")) if path.exists() else Constraints(None, (), (), ())
        extras = tuple(args.extra) or old.extras
        also = tuple(args.also) or old.also
        if args.check and not path.exists():
            raise Problem(f"{path} isn't there: run this without --check to write it")
        without = tuple(args.without) or old.without
        new = resolve(project, extras, also, index=index, keep=old.pins if args.keep else (), without=without)
    except Problem as exc:
        print(f"refresh_constraints: {exc}", file=sys.stderr)
        return 2

    lines = moved(old.pins, new)
    age = f", refreshed {old.refreshed.isoformat()}" if old.refreshed else ""
    if args.check:
        if not lines:
            print(f"{path} is the newest the ranges allow ({len(new)} pins{age}).")
            return 0
        print(f"A refresh of {path} would move {len(lines)} package(s) (of {len(new)} pins{age}):")
        print("\n".join(f"- {line}" for line in lines))
        return 1
    if not lines and (extras, also, without) == (old.extras, old.also, old.without):
        print(f"{path}: nothing to move ({len(new)} pins{age}); left as it is.")
        return 0
    # --keep leaves the day alone: the day is when the newest versions were last asked for.
    day = old.refreshed if args.keep and old.refreshed else today()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(Constraints(day, extras, also, new, without)), encoding="utf-8", newline="\n")
    print(f"{path}: {len(lines)} package(s) moved ({len(new)} pins):")
    print("\n".join(f"- {line}" for line in lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
