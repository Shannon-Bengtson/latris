#!/usr/bin/env python3
"""The weekly mutation report: do the tests notice when the numeric code is wrong?

Coverage says a line was run; it doesn't say anything checked what the line computed. Mutation testing
does: ``mutmut`` changes the code one small way at a time (a ``<`` to ``<=``, a ``+`` to ``-``, an
argument to ``None``) and runs the tests that reach the changed function. A change the tests catch is
"killed"; one they pass with is a "survivor": a behaviour nothing holds in place.

This script runs mutmut with the settings in ``pyproject.toml`` (``[tool.mutmut]``: which modules are
changed, which tests judge them) and writes the result as Markdown: the score per module and each
survivor's diff. It runs from ``.github/workflows/mutation.yml`` (weekly, and on demand) and exits 1
only when mutmut itself could not run: it failed or was stopped by ``--timeout``, and judged none of the
mutants asked for in this run.
Survivors are information, like the health report's measurements: read them, and where one shows a
missing check, write the test (or open an issue).

    python scripts/mutation_report.py                                   # every configured module
    python scripts/mutation_report.py "latris.operations._ft_engine*"   # one module's mutants
    python scripts/mutation_report.py --report-only                     # write up the last run again

A mutant's name is its module and function (``latris.operations._ft_engine.x_quantify__mutmut_3``), so a
glob on the module picks its mutants. To try another module or other tests, edit ``[tool.mutmut]``
(``only_mutate``, ``pytest_add_cli_args_test_selection``) and run again; mutmut works in ``mutants/``
(ignored by git), and keeps what it has already judged between runs. Not every survivor is a gap: some
changes leave the behaviour the same (a different error message, an equal bound).
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path.cwd()
# How a finished mutant is described by ``mutmut results --all true``.
_RESULT = re.compile(r"^\s*(?P<name>\S+): (?P<status>[a-z_ ]+)$")
_NAME = re.compile(r"^(?P<module>.+)\.x(?:ǁ(?P<cls>[^ǁ]+)ǁ|_)(?P<func>.+)__mutmut_\d+$")
CAUGHT = ("killed", "timeout")
MISSED = ("survived", "no tests")


def mutmut(*args: str, timeout: int | None = None) -> subprocess.CompletedProcess:
    # mutmut runs the tests inside its own process, which the test suite can't start again with the
    # encoding warning switched on (tests/conftest.py refuses to run without it; TESTING.md -> "Every
    # machine"), so mutmut is started with it.
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONWARNDEFAULTENCODING": "1"}
    return subprocess.run([sys.executable, "-m", "mutmut", *args], cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, env=env)


def _tail(text: str | bytes | None, n: int = 4000) -> str:
    """The end of what mutmut printed (a stopped run's output can come back as bytes, or not at all)."""
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    return (text or "")[-n:]


def results() -> dict[str, str]:
    out = mutmut("results", "--all", "true").stdout
    return {m["name"]: m["status"].strip() for m in map(_RESULT.match, out.splitlines()) if m}


def judged(found: dict[str, str]) -> dict[str, str]:
    """The mutants the tests have been run against: caught or not, leaving out those never checked."""
    return {n: s for n, s in found.items() if s in CAUGHT + MISSED}


def where(name: str) -> tuple[str, str]:
    """A mutant's module and function, from its name."""
    m = _NAME.match(name)
    if not m:
        return name.rsplit(".", 1)[0], name
    return m["module"], f"{m['cls']}.{m['func']}" if m["cls"] else m["func"]


def diff(name: str) -> str:
    """The lines a mutant changes, without the file header."""
    shown = mutmut("show", name).stdout.splitlines()
    return "\n".join(ln for ln in shown if ln[:1] in "+-" and not ln.startswith(("+++", "---")))


def write_up(found: dict[str, str], *, title: str, max_diffs: int) -> str:
    done = judged(found)
    lines = [f"# {title}", ""]
    if not done:
        return "\n".join([*lines, "No mutants were judged: nothing matched, or the run didn't finish.", ""])
    caught = sum(s in CAUGHT for s in done.values())
    lines += [
        f"**{caught} of {len(done)} changes to the code were caught by the tests "
        f"({100 * caught / len(done):.1f}%); {len(done) - caught} were not.**",
        "",
        "A change that isn't caught is behaviour no test holds in place. Some are harmless (the change "
        "leaves the result the same); the rest are missing checks.",
        "",
        "| Module | Changes | Caught | Not caught | Score |",
        "|---|---|---|---|---|",
    ]
    by_module: dict[str, Counter[str]] = defaultdict(Counter)
    for name, status in done.items():
        by_module[where(name)[0]]["caught" if status in CAUGHT else "missed"] += 1
    for module in sorted(by_module):
        c, m = by_module[module]["caught"], by_module[module]["missed"]
        lines.append(f"| `{module}` | {c + m} | {c} | {m} | {100 * c / (c + m):.0f}% |")
    other = Counter(s for s in found.values() if s not in CAUGHT + MISSED)
    if other:
        lines += ["", "Not judged: " + ", ".join(f"{n} {status}" for status, n in sorted(other.items())) + "."]

    missed = sorted(n for n, s in done.items() if s in MISSED)
    if missed:
        lines += ["", "## Not caught", "",
                  "By function. Reproduce one with `python -m mutmut show <name>`; `python -m mutmut apply "
                  "<name>` writes it into the source so you can watch a new test fail on it (then `git "
                  "checkout` the file)."]
        by_func: dict[tuple[str, str], list[str]] = defaultdict(list)
        for name in missed:
            by_func[where(name)].append(name)
        shown = 0
        for (module, func), names in sorted(by_func.items()):
            lines += ["", f"### `{module}` · `{func}` ({len(names)})", ""]
            for name in names:
                if shown >= max_diffs:
                    lines.append(f"- `{name}`")
                    continue
                shown += 1
                lines += [f"`{name}`", "", "```diff", diff(name), "```", ""]
        if shown < len(missed):
            lines += ["", f"The first {shown} are shown with their change; `python -m mutmut show <name>` "
                          "gives any other."]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mutants", nargs="*", help="globs on mutant names, e.g. 'latris.operations._ft_engine*' "
                                               "(default: every module in [tool.mutmut] only_mutate)")
    ap.add_argument("--title", default="latris mutation report")
    ap.add_argument("--out", type=Path, help="also write the report to this file")
    ap.add_argument("--max-diffs", type=int, default=60, help="how many surviving changes to show in full")
    ap.add_argument("--max-children", type=int, help="mutants judged at once (default: mutmut's, one per CPU)")
    ap.add_argument("--timeout", type=int, default=3000, help="seconds before the run is stopped and what is "
                                                              "judged so far reported")
    ap.add_argument("--report-only", action="store_true", help="write up the last run without running again")
    args = ap.parse_args()

    def asked_for(found: dict[str, str]) -> dict[str, str]:
        """What mutmut has on file, narrowed to the mutants asked for (all of them, with no glob)."""
        import fnmatch
        return {n: s for n, s in found.items() if not args.mutants or any(fnmatch.fnmatch(n, g) for g in args.mutants)}

    note, before = "", {}
    failed, output = None, ""  # how this run failed, if it did, and what mutmut said
    if not args.report_only:
        before = asked_for(results())  # what earlier runs left on file, to tell this run's work from theirs
        run_args = ["run", *([f"--max-children={args.max_children}"] if args.max_children else []), *args.mutants]
        try:
            run = mutmut(*run_args, timeout=args.timeout)
            if run.returncode != 0:
                failed, output = f"exit code {run.returncode}", _tail(run.stdout) + _tail(run.stderr)
        except subprocess.TimeoutExpired as stopped:
            failed, output = f"the timeout at {args.timeout}s", _tail(stopped.stdout) + _tail(stopped.stderr)

    found = asked_for(results())  # a report of what was asked for, not of everything mutmut has on file
    if failed:
        # mutmut exits non-zero when its first, unchanged run of the tests fails, and a run stopped by the
        # timeout may not have judged anything yet; either leaves on file what earlier runs judged, so a
        # failed run is told by this run having judged nothing new.
        new = {n for n, s in judged(found).items() if before.get(n) != s}
        if not new:
            sys.stderr.write(output)
            print(f"\nmutmut could not run: it stopped ({failed}) before it judged any mutant. When the "
                  "tests fail on the unchanged code, they must pass first; when it was the timeout, raise "
                  "--timeout or narrow the run to one module", file=sys.stderr)
            return 1
        note += (f"\nmutmut stopped ({failed}) after judging {len(new)} of these in this run; the rest are "
                 "from earlier runs. Run it again to carry on from there, or narrow it to one module.\n")
    report = write_up(found, title=args.title, max_diffs=args.max_diffs) + note
    print(report)
    if args.out:
        args.out.write_text(report, encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
