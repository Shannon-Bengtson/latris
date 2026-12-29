#!/usr/bin/env python3
"""The weekly health report: the code-quality measurements that aren't run on every push.

CI already enforces the rules that matter per change (lint, the suite, the coverage floor, the
complexity, type and route guards). This report looks at the whole codebase from further back, the way
a periodic review would: known vulnerabilities in the dependencies, risky patterns, how complexity,
size, duplication, dead code (and code only the tests call) and type errors stand, how far each ratchet
list has shrunk, which
docs still call work planned or not built while naming a closed issue (`--docs`), which tests the
past week's CI runs on every branch show as flaky (`--ci-workflow`), and, where the
repository has a library of textbook models, how much of what Latris can do that library checks
(``scripts/library_coverage.py``), and how long the suite took in the past week's pull-request runs
of CI, against its limit (``--ci-suite-time``; the suite isn't timed where the report runs, since that
machine isn't CI's), and, where the repository pins the versions CI installs
(``.github/ci-constraints.txt``), how old the pins are and what a refresh would move
(``scripts/refresh_constraints.py --check``). A scheduled agent runs it weekly in its own session;
``.github/workflows/health.yml`` runs it when started by hand. It writes Markdown to stdout (and to the
job summary in a workflow), and exits 1 on a known vulnerability in a dependency, a test that fails with
today's releases of the dependencies, CI's suite over its limit at the median, or a section that crashed. Everything else is
information.

    python scripts/health_report.py --src src/latris --ratchet tests/complexity_exceptions.txt ...

Each section runs on its own: a tool that is missing or fails is reported as such and the rest go on.
``--only <section>`` (repeatable) runs just the named sections, to run one again after a retry or a fix.
The Latris app keeps a copy of this script (``scripts/health_report.py`` there); change both together.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import tomllib
from collections import Counter
from pathlib import Path
from typing import NamedTuple

ROOT = Path.cwd()


def run(cmd: list[str], *, cwd: Path | None = None, timeout: int = 1800,
        group: bool = False) -> subprocess.CompletedProcess:
    if not group or os.name != "posix":
        return subprocess.run(cmd, cwd=cwd or ROOT, capture_output=True, text=True, timeout=timeout, encoding="utf-8")
    # In a process group of its own, so that a timeout stops its children too: pytest's xdist workers keep
    # the output pipes open, and subprocess.run, having killed only pytest, would wait on them for ever.
    with subprocess.Popen(cmd, cwd=cwd or ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                          start_new_session=True, encoding="utf-8") as proc:
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            raise
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


# The suite's limit, inside the workflow's timeout-minutes so that a slow suite still leaves time
# for the other sections and the report is published: a run the job limit cancels reports nothing.
TEST_TIMEOUT = 40 * 60


def have(tool: str) -> bool:
    return shutil.which(tool) is not None


class Report:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.failed = False  # a known vulnerability, a failing or unfinished suite: the run goes red
        self.headline: list[str] = []  # one line per section, at the top

    def section(self, title: str) -> None:
        self.lines += ["", f"## {title}", ""]

    def add(self, *lines: str) -> None:
        self.lines += lines

    def table(self, header: list[str], rows: list[list[object]]) -> None:
        self.lines.append("| " + " | ".join(header) + " |")
        self.lines.append("|" + "|".join("---" for _ in header) + "|")
        for row in rows:
            self.lines.append("| " + " | ".join(str(c).replace("|", "\\|") for c in row) + " |")

    def note(self, label: str, value: str) -> None:
        self.headline.append(f"| {label} | {value} |")

    def markdown(self, title: str) -> str:
        head = [f"# {title}", "", "| Check | Result |", "|---|---|", *self.headline]
        return "\n".join(head + self.lines) + "\n"


# ── Dependencies ─────────────────────────────────────────────────────────────


def pip_dependencies(rep: Report) -> None:
    rep.section("Python dependencies: known vulnerabilities (pip-audit)")
    if not have("pip-audit"):
        rep.add("_pip-audit is not installed._")
        rep.note("Python dependencies", "not checked")
        return
    out = run(["pip-audit", "--format", "json", "--progress-spinner", "off", "--skip-editable"])
    try:
        deps = json.loads(out.stdout)["dependencies"]
    except (ValueError, KeyError):
        rep.add("_pip-audit didn't run:_", "", "```", (out.stderr or out.stdout)[-2000:], "```")
        rep.note("Python dependencies", "pip-audit failed")
        return
    found = [(d["name"], d["version"], v) for d in deps for v in d.get("vulns", [])]
    if not found:
        rep.add(f"No known vulnerabilities in {len(deps)} installed packages.")
        rep.note("Python dependencies", f"✅ none known ({len(deps)} packages)")
        return
    rep.failed = True
    rep.table(["Package", "Installed", "Advisory", "Fixed in"],
              [[n, ver, v["id"], ", ".join(v.get("fix_versions", [])) or "—"] for n, ver, v in found])
    rep.note("Python dependencies", f"❌ {len(found)} known vulnerabilit{'y' if len(found) == 1 else 'ies'}")


def npm_dependencies(rep: Report, package_dir: Path) -> None:
    rep.section(f"npm dependencies: known vulnerabilities ({package_dir})")
    if not have("npm"):
        rep.add("_npm is not installed._")
        rep.note("npm dependencies", "not checked")
        return
    counts = {}
    for label, extra in (("everything", []), ("what ships (runtime only)", ["--omit=dev"])):
        out = run(["npm", "audit", "--json", *extra], cwd=package_dir)
        try:
            data = json.loads(out.stdout)
        except ValueError:
            rep.add(f"_npm audit didn't run:_ {(out.stderr or out.stdout)[-500:]}")
            rep.note("npm dependencies", "npm audit failed")
            return
        counts[label] = data
    total = counts["everything"]["metadata"]["vulnerabilities"]
    shipped = counts["what ships (runtime only)"]["metadata"]["vulnerabilities"]
    rep.table(["Scope", "critical", "high", "moderate", "low"],
              [[label, d["metadata"]["vulnerabilities"]["critical"], d["metadata"]["vulnerabilities"]["high"],
                d["metadata"]["vulnerabilities"]["moderate"], d["metadata"]["vulnerabilities"]["low"]]
               for label, d in counts.items()])
    rows = []
    for name, v in sorted(counts["everything"]["vulnerabilities"].items(),
                          key=lambda kv: ("critical", "high", "moderate", "low", "info").index(kv[1]["severity"])):
        advisories = [x["title"] for x in v["via"] if isinstance(x, dict)]
        fix = v.get("fixAvailable")
        if isinstance(fix, dict):
            fix_text = f"{fix['name']}@{fix['version']}" + (" (major)" if fix.get("isSemVerMajor") else "")
        else:
            fix_text = "yes" if fix else "no"
        if advisories:
            rows.append([name, v["severity"], "; ".join(a[:70] for a in advisories[:2]), fix_text])
    if rows:
        rep.add("")
        rep.table(["Package", "Severity", "Advisory", "Fix"], rows)
    serious = total["critical"] + total["high"]
    if shipped["total"] or serious:
        rep.failed = True
        rep.note("npm dependencies", f"❌ {shipped['total']} in what ships, {serious} critical/high in tooling")
    else:
        rep.note("npm dependencies", f"✅ none in what ships; {total['total']} moderate/low in tooling")


# ── Code ─────────────────────────────────────────────────────────────────────


def security_patterns(rep: Report, srcs: list[str]) -> None:
    rep.section("Risky code patterns (bandit, medium and high)")
    if not have("bandit"):
        rep.add("_bandit is not installed._")
        return
    out = run(["bandit", "-r", *srcs, "-f", "json", "-q", "-ll"])
    try:
        data = json.loads(out.stdout)
    except ValueError:
        rep.add(f"_bandit didn't run:_ {out.stderr[-500:]}")
        return
    issues = data["results"]
    totals = data["metrics"]["_totals"]
    rep.add(f"High {totals['SEVERITY.HIGH']}, medium {totals['SEVERITY.MEDIUM']}, low {totals['SEVERITY.LOW']} "
            "(low not listed). Each needs a look, not necessarily a change: a flagged `exec` on a whitelisted "
            "AST, or SHA-1 used as a cache key, is fine.")
    if issues:
        rep.add("")
        rep.table(["Severity", "Where", "What"],
                  [[i["issue_severity"].lower(), f"`{i['filename']}:{i['line_number']}`", i["issue_text"][:90]]
                   for i in sorted(issues, key=lambda i: (i["issue_severity"] != "HIGH", i["filename"]))])
    rep.note("Risky patterns (bandit)", f"{totals['SEVERITY.HIGH']} high, {totals['SEVERITY.MEDIUM']} medium")


def complexity(rep: Report, srcs: list[str]) -> None:
    rep.section("Complexity (radon)")
    if not have("radon"):
        rep.add("_radon is not installed._")
        return
    out = run(["radon", "cc", *srcs, "-j"])
    try:
        data = json.loads(out.stdout)
    except ValueError:
        rep.add(f"_radon didn't run:_ {out.stderr[-500:]}")
        return
    blocks = [(b["complexity"], f, b.get("classname") or "", b["name"], b["rank"])
              for f, bs in data.items() if isinstance(bs, list) for b in bs if isinstance(b, dict)]
    grades = Counter(b[4] for b in blocks)
    mean = sum(b[0] for b in blocks) / len(blocks) if blocks else 0
    rep.add(f"{len(blocks)} functions and methods; mean cyclomatic complexity {mean:.1f}. By grade (A best, "
            "F worst; E and F are over 30, the complexity guard's limit):", "")
    rep.table(["A", "B", "C", "D", "E", "F"], [[grades.get(g, 0) for g in "ABCDEF"]])
    rep.add("", "The ten most complex:", "")
    worst = sorted(blocks, reverse=True)[:10]
    rep.table(["Complexity", "Function"],
              [[c, f"`{f}::{(cls + '.') if cls else ''}{name}`"] for c, f, cls, name, _ in worst])
    rep.note("Complexity", f"mean {mean:.1f}; {grades.get('E', 0) + grades.get('F', 0)} functions over 30")

    out = run(["radon", "mi", *srcs, "-j"])
    try:
        mi = json.loads(out.stdout)
    except ValueError:
        return
    low = sorted((v["mi"], f) for f, v in mi.items() if isinstance(v, dict) and v.get("rank") in ("B", "C"))
    rep.add("", f"Maintainability index: {len(mi) - len(low)} files rated A, {len(low)} rated B or C (lowest first):")
    if low:
        rep.add("", *[f"- `{f}` ({m:.0f})" for m, f in low[:12]])


def sizes(rep: Report, srcs: list[str]) -> None:
    rep.section("Size")
    files = [(sum(1 for _ in p.open(encoding="utf-8", errors="replace")), p)
             for s in srcs for p in Path(s).rglob("*.py")]
    total = sum(n for n, _ in files)
    big = sorted(files, reverse=True)
    rep.add(f"{len(files)} Python files, {total:,} lines. Over 1,000 lines: "
            f"{sum(1 for n, _ in files if n > 1000)}. The largest:", "")
    rep.table(["Lines", "File"], [[f"{n:,}", f"`{p.as_posix()}`"] for n, p in big[:8]])
    rep.note("Size", f"{total:,} lines; largest file {big[0][0]:,}" if big else "—")


def dead_code(rep: Report, srcs: list[str]) -> None:
    rep.section("Dead code (vulture, 80% confidence and over)")
    if not have("vulture"):
        rep.add("_vulture is not installed._")
        return
    out = run(["vulture", *srcs, "--min-confidence", "80"])
    found = [ln for ln in out.stdout.splitlines() if ln.strip()]
    rep.add(*(f"- `{ln}`" for ln in found[:30])) if found else rep.add("Nothing found.")
    rep.note("Dead code (vulture)", f"{len(found)} found")


def test_only_code(rep: Report, srcs: list[str], tests: str) -> None:
    """Functions and classes only the tests name: vulture can't see them, because a test imports them.

    A top-level, undecorated, public name that appears once in the source (its definition) and somewhere
    in the tests. One whose docstring says it is for tests (a test oracle) is left out. A name another
    repository uses is listed too: this script can't see it.
    """
    import ast

    rep.section("Code only the tests call")
    if not Path(tests).is_dir():
        rep.add(f"_No `{tests}` directory._")
        return
    word = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
    text = {p: p.read_text(encoding="utf-8", errors="replace") for s in srcs for p in Path(s).rglob("*.py")}
    used = Counter(w for t in text.values() for w in word.findall(t))
    in_tests = {w for p in Path(tests).rglob("*.py")
                for w in word.findall(p.read_text(encoding="utf-8", errors="replace"))}
    found = []
    for path, body in sorted(text.items()):
        for node in ast.parse(body).body:
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                continue
            doc = (ast.get_docstring(node) or "").lower()
            if (node.name.startswith("_") or node.decorator_list or used[node.name] > 1
                    or node.name not in in_tests or "for tests" in doc or "test oracle" in doc):
                continue
            found.append(f"- `{path.as_posix()}:{node.lineno}` `{node.name}`")
    rep.add(*found[:40]) if found else rep.add("Nothing found.")
    rep.note("Code only the tests call", f"{len(found)} found")


def lint_breadth(rep: Report, srcs: list[str]) -> None:
    rep.section("Lint beyond the project's rules (ruff, information only)")
    if not have("ruff"):
        rep.add("_ruff is not installed._")
        return
    out = run(["ruff", "check", *srcs, "--isolated", "--line-length", "120", "--statistics",
               "--select", "C90,PL,ARG,PERF,BLE,TRY,S", "--exit-zero"])
    rows = [ln.split(None, 2) for ln in out.stdout.splitlines() if re.match(r"\s*\d+\s+\w+", ln)]
    rep.add("Rule sets the project doesn't enforce, to see where the code leans. Most are style; "
            "`BLE001` (catching every exception) and `ARG` (unused arguments) are worth a look.", "")
    rep.table(["Count", "Rule", "What"], [[r[0], f"`{r[1]}`", r[2].replace("[*] ", "").replace("[ ] ", "").strip()]
                                         for r in rows[:12]])
    lazy = next((r[0] for r in rows if r[1] == "PLC0415"), "0")
    rep.note("Imports inside functions (PLC0415)", lazy)


def layering(rep: Report) -> None:
    """The import contracts (``[tool.importlinter]`` in pyproject.toml) and their listed exceptions."""
    rep.section("Layering (import-linter)")
    if not have("lint-imports") or not Path("pyproject.toml").is_file():
        rep.add("_import-linter is not installed, or there is no pyproject.toml here._")
        return
    out = run(["lint-imports", "--no-cache"])
    result = re.search(r"Contracts: (.+)", out.stdout)
    if result is None:
        rep.add("_No contracts are set._")
        return
    contracts = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["tool"]["importlinter"]["contracts"]
    ignored = sum(len(c.get("ignore_imports", [])) for c in contracts)
    rep.add(f"{result.group(1).rstrip('.')}; {ignored} listed exception(s):", "",
            *(f"- {c['name']}: {len(c.get('ignore_imports', []))}" for c in contracts),
            *(f"- `{ln.strip()}`" for ln in out.stdout.splitlines() if " -> " in ln))
    rep.note("Layering contracts", f"{result.group(1).rstrip('.')}; {ignored} exception(s)")


# Left out of the Python duplication measure: the step templates are copied into a project and import
# nothing of Latris, so each repeats what the others hold on purpose (docs/engineering/DATA.md →
# "Templates"); counted, they would hide real duplication elsewhere. The app's copy of this script
# measures a tree with no such folder, so the pattern matches nothing there.
PYTHON_DUPLICATION_IGNORE = "**/step_templates/**"
TYPESCRIPT_DUPLICATION_IGNORE = "**/generated/**,**/*.test.*,**/__tests__/**"


def duplication(rep: Report, label: str, src: str, ignore: str = "") -> None:
    if not have("npx"):
        return
    with tempfile.TemporaryDirectory() as out_dir:
        cmd = ["npx", "--yes", "jscpd@4.0.5", src, "--silent", "--min-tokens", "70", "--reporters", "json",
               "--output", out_dir]
        if ignore:
            cmd += ["--ignore", ignore]
        run(cmd, timeout=900)
        report = Path(out_dir) / "jscpd-report.json"
        if not report.exists():
            rep.add(f"- {label}: _jscpd didn't run_")
            return
        total = json.loads(report.read_text(encoding="utf-8"))["statistics"]["total"]
    left_out = f", leaving out {', '.join(f'`{g}`' for g in ignore.split(','))}" if ignore else ""
    rep.add(f"- {label} (`{src}`{left_out}): {total['percentage']}% duplicated, {total['clones']} clones")
    rep.note(f"Duplication ({label})", f"{total['percentage']}%")


# ── Tests and the ratchets ───────────────────────────────────────────────────


def tests_and_coverage(rep: Report, pytest_args: list[str]) -> None:
    rep.section("Tests and coverage (with today's dependency versions)")
    cov_json = ROOT / ".health-coverage.json"
    try:
        out = run([sys.executable, "-m", "pytest", *pytest_args, "-q", "-p", "no:cacheprovider", "--cov",
                   "--cov-report=term", f"--cov-report=json:{cov_json}", "--cov-fail-under=0",
                   "--durations=15", "--durations-min=1"],
                  timeout=TEST_TIMEOUT, group=True)
    except subprocess.TimeoutExpired:
        minutes = TEST_TIMEOUT // 60
        rep.add(f"**The suite didn't finish within {minutes} minutes**, so it was stopped and has no "
                "result or coverage this week. Find the slow tests (`pytest --durations=30`) and speed "
                "them up: a suite this slow also costs every pull request that runs it.")
        rep.failed = True
        rep.note("Tests", f"❌ didn't finish within {minutes} minutes")
        return
    summary = next((ln for ln in reversed(out.stdout.splitlines()) if re.search(r"\d+ (passed|failed)", ln)), "")
    total = next((ln.split()[-1] for ln in out.stdout.splitlines() if ln.startswith("TOTAL")), "?")
    failures = [ln for ln in out.stdout.splitlines() if ln.startswith(("FAILED", "ERROR"))]
    rep.add(f"`{summary.strip('= ')}`", "", f"Coverage: **{total}**.")
    if failures:
        rep.add("", "A failure here and not on the last push usually means a new release of a dependency "
                "changed something:", "", *(f"- `{f[:160]}`" for f in failures[:20]))
    least_covered(rep, cov_json)
    if failures or out.returncode:
        rep.failed = True
    rep.note("Tests", ("❌ " if failures or out.returncode else "✅ ") + f"{summary.strip('= ')}; coverage {total}")
    slowest_tests(rep, out.stdout)


def least_covered(rep: Report, cov_json: Path, *, count: int = 10, min_statements: int = 40) -> None:
    """The files with the lowest coverage (of those big enough to matter), so the trend shows week to week."""
    if not cov_json.exists():
        return
    try:
        files = json.loads(cov_json.read_text(encoding="utf-8"))["files"]
    finally:
        cov_json.unlink()
    rows = sorted(
        ([v["summary"]["percent_covered"], v["summary"]["num_statements"], v["summary"]["missing_lines"], name]
         for name, v in files.items() if v["summary"]["num_statements"] >= min_statements),
        key=lambda r: r[0],
    )[:count]
    if rows:
        rep.add("", f"The {len(rows)} least-covered files ({min_statements} statements and over):", "")
        rep.table(["Coverage", "Statements", "Missing", "File"],
                  [[f"{pct:.0f}%", n, miss, f"`{name}`"] for pct, n, miss, name in rows])


SLOWEST = re.compile(r"^\s*(\d+(?:\.\d+)?)s\s+(call|setup|teardown)\s+(\S+)")


def read_minutes_limit(name: str) -> float | None:
    """The number in a limit file (its first line that isn't blank or a comment), or None without a file."""
    path = Path(name) if name else None
    if path is None or not path.exists():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            return float(line.split()[0])
    return None


def slowest_tests(rep: Report, output: str) -> None:
    """The run's slowest tests, as pytest's ``--durations`` lists them. A suite gets slow one test at a time;
    how long the whole suite takes is read from CI's own runs (``ci_suite_time``), not timed here: the
    machine this runs on (an agent's container, or GitHub's) isn't the one CI's limit is about."""
    slowest = [found.groups() for found in map(SLOWEST.match, output.splitlines()) if found]
    if slowest:
        rep.add("", "The slowest tests (a second and over):", "")
        rows = [[secs, part, f"`{test[:140]}`"] for secs, part, test in slowest[:15]]
        rep.table(["Seconds", "Part", "Test"], rows)


def ratchets(rep: Report, files: list[str]) -> None:
    rep.section("Ratchet lists (they only shrink)")
    rows = []
    for name in files:
        path = Path(name)
        if not path.exists():
            continue
        if path.suffix == ".json":
            data = json.loads(path.read_text(encoding="utf-8"))
            count = len(data) if isinstance(data, list | dict) else "?"
        else:
            entries = [ln.split() for ln in path.read_text(encoding="utf-8").splitlines()
                       if ln.strip() and not ln.lstrip().startswith("#")]
            numeric = all(len(e) == 2 and e[1].isdigit() for e in entries) and name.endswith("type_errors.txt")
            count = f"{sum(int(e[1]) for e in entries)} errors in {len(entries)} files" if numeric else len(entries)
        rows.append([f"`{name}`", count])
    rep.table(["List", "Entries"], rows)


# ── Docs: status lines that outlived their issue ─────────────────────────────

STATUS_WORDS = re.compile(
    r"\b(not (?:yet )?(?:built|merged|deployed|done|shipped)|not yet|planned|proposed|on (?:its|a|the) branch"
    r"|outstanding|in progress|deferred|to do|todo|next:|open:)",
    re.I,
)
ISSUE_REF = re.compile(
    r"github\.com/([\w.-]+/[\w.-]+)/(?:issues|pull)/(\d+)|\b(latris(?:-app|-site|-examples)?)\s+#(\d+)|(?<![\w/])#(\d+)\b"
)


def _issue_refs(line: str, repo: str) -> list[tuple[str, int]]:
    owner = repo.split("/")[0]
    refs = []
    for url_repo, url_n, named, named_n, bare_n in ISSUE_REF.findall(line):
        if url_repo:
            refs.append((url_repo, int(url_n)))
        elif named:
            refs.append((f"{owner}/{named}", int(named_n)))
        else:
            refs.append((repo, int(bare_n)))
    return refs


def stale_status(rep: Report, docs: list[str], repo: str) -> None:
    """Lines that call work planned, proposed or not built while naming an issue or pull request that is
    closed: the work probably shipped and the line didn't follow. Needs the network and `gh`, so it runs
    here, weekly, and not in the hermetic suite. It reports; it never fails the run."""
    rep.section("Docs: status lines naming a closed issue")
    if not have("gh"):
        rep.add("_gh is not installed._")
        rep.note("Stale status lines", "not checked")
        return
    files = [f for d in docs for f in (sorted(Path(d).rglob("*.md")) if Path(d).is_dir() else [Path(d)])]
    states: dict[tuple[str, int], str] = {}
    rows = []
    for path in files:
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not STATUS_WORDS.search(line):
                continue
            for ref in _issue_refs(line, repo):
                if ref not in states:
                    out = run(["gh", "api", f"repos/{ref[0]}/issues/{ref[1]}", "--jq", ".state"], timeout=60)
                    states[ref] = out.stdout.strip() or "unknown"
                if states[ref] == "closed":
                    rows.append([f"`{path}:{i}`", f"{ref[0]}#{ref[1]}", STATUS_WORDS.search(line).group(0)])
    if rows:
        rep.table(["Line", "Closed", "Says"], rows)
    else:
        rep.add("None: every status line that names an issue names an open one.")
    rep.note("Stale status lines", f"{'⚠️ ' if rows else '✅ '}{len(rows)}")


# ── CI: tests that look flaky ────────────────────────────────────────────────
#
# The CI alarm (scripts/ci_alarm.py) sees a test that fails now and then only on the default branch,
# where a merged pull request's commit runs nothing. Nearly every failure happens on a pull request's
# or a batch's run instead, and nobody looks at it again once the branch is green. This reads the past
# week's CI runs on every branch through the API (the logs CI already wrote; nothing is run again) and
# lists the tests that look flaky, with the runs as evidence. Which of them are real is the weekly
# triage's to judge.

FLAKY_DAYS = 7
RED_RUN = ("failure", "timed_out")
FLAKY_PAGES = 10  # how many pages of a hundred runs are read; a busier week is cut short and says so
TOUCHED_MOST = 300  # GitHub's compare lists at most this many files: past it, a branch's changes are unknown
SAME_COMMIT = "failed and passed on the same commit"
UNRELATED = "failed on two or more branches whose own changes don't touch its file"
PYTEST_ID = re.compile(r"^`([^`]+)`")  # how release_report.failures writes a test pytest named


class Attempt(NamedTuple):
    """One attempt of one CI run: whether it passed, and the tests its failed jobs' logs name."""
    run: int
    attempt: int
    branch: str
    sha: str
    url: str
    passed: bool
    failed: tuple[str, ...] = ()


def _gh_api(path: str) -> object:
    return json.loads(subprocess.run(["gh", "api", path], check=True, capture_output=True, text=True,
                                     encoding="utf-8", timeout=120).stdout or "null")


def _failed_tests(repo: str, job: dict) -> list[str]:
    """The tests a failed job's log names, read with the CI alarm's own log reader."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import release_report  # noqa: PLC0415  (beside this file; scripts/ is not a package)
    found = release_report.failures(release_report.log_or_nothing(repo, job))
    return [named[1] for item in found if (named := PYTEST_ID.match(item))]


def ci_attempts(api, failed_tests, repo: str, workflow: str, since: str) -> tuple[list[Attempt], bool]:  # noqa: ANN001
    """Every finished attempt of the workflow's runs created since ``since`` (a date), on every branch of
    the repository; and whether the list was cut short. A cancelled or skipped attempt says nothing and is
    left out, and so is a run of a fork's pull request: the report is public, and what a fork's log says
    is nobody's to vouch for."""
    runs: list[dict] = []
    cut = False
    for page in range(1, FLAKY_PAGES + 1):
        reply = api(f"repos/{repo}/actions/workflows/{workflow}/runs?created=%3E%3D{since}&per_page=100&page={page}")
        batch = (reply or {}).get("workflow_runs", [])
        runs += batch
        if len(batch) < 100:
            break
    else:
        cut = True
    out = []
    for run in runs:
        if ((run.get("head_repository") or {}).get("full_name") or "").lower() != repo.lower():
            continue  # a fork's pull request: its logs are anyone's text, and its branch isn't this repository's
        latest = int(run.get("run_attempt") or 1)
        for n in range(1, latest + 1):
            conclusion = run.get("conclusion") if n == latest else \
                (api(f"repos/{repo}/actions/runs/{run['id']}/attempts/{n}") or {}).get("conclusion")
            url = f"{run.get('html_url', '')}/attempts/{n}" if latest > 1 else run.get("html_url", "")
            common = dict(run=run["id"], attempt=n, branch=run.get("head_branch") or "?", sha=run.get("head_sha", ""),
                          url=url)
            if conclusion == "success":
                out.append(Attempt(**common, passed=True))
            elif conclusion in RED_RUN:
                listed = api(f"repos/{repo}/actions/runs/{run['id']}/attempts/{n}/jobs?per_page=100") or {}
                jobs = listed.get("jobs", [])
                tests: list[str] = []
                for job in jobs:
                    if job.get("conclusion") in RED_RUN:
                        tests += [t for t in failed_tests(repo, job) if t not in tests]
                out.append(Attempt(**common, passed=False, failed=tuple(tests)))
    return out, cut


class Suspect(NamedTuple):
    test: str
    rules: list[str]
    evidence: list[Attempt]


def flaky_suspects(attempts: list[Attempt], touched, changed) -> list[Suspect]:  # noqa: ANN001
    """The tests that look flaky, by two rules:

    - **the same commit**: it failed in one attempt, and an attempt on the same commit passed (the
      run attempted again, or another run of the same head). Nothing changed, so the test did;
    - **unrelated branches**: it failed on two or more branches whose own changes don't touch its file.

    A failure that a later commit on the same branch fixed counts for neither: that was a real bug on that
    branch. It is fixed when the branch's next commit to pass (a later run on another commit) changed the
    test's own file since the failure; a later pass that didn't is the same test passing again, which is
    what a flake does. ``touched(sha, branch)`` is the set of files the branch's own changes touch at that
    commit, and ``changed(base, head)`` the files changed between two commits; either is ``None`` when it
    can't be told, and a failure that can't be told counts for nothing. Runs are in the order GitHub
    numbered them."""
    passed: dict[str, list[Attempt]] = {}
    for a in attempts:
        if a.passed:
            passed.setdefault(a.sha, []).append(a)
    failing: dict[str, list[Attempt]] = {}
    for a in attempts:
        for test in a.failed:
            failing.setdefault(test, []).append(a)
    found = []
    for test, fails in sorted(failing.items()):
        rules: list[str] = []
        evidence: list[Attempt] = []
        again = [a for a in fails if a.sha in passed]
        if again:
            rules.append(SAME_COMMIT)
            for a in again:
                evidence += [a, *passed[a.sha]]
        path = test.split("::")[0]
        unrelated = [a for a in fails if (files := touched(a.sha, a.branch)) is not None and path not in files
                     and not _fixed_later(a, path, attempts, changed)]
        if len({a.branch for a in unrelated}) >= 2:
            rules.append(UNRELATED)
            evidence += unrelated
        if rules:
            seen: list[Attempt] = []
            for a in sorted(evidence, key=lambda a: (a.branch, a.run, a.attempt)):
                if a not in seen:
                    seen.append(a)
            found.append(Suspect(test, rules, seen))
    return found


def _fixed_later(failed: Attempt, path: str, attempts: list[Attempt], changed) -> bool:  # noqa: ANN001
    """Whether a later commit on the failure's branch fixed it: the branch's next commit to pass changed the
    test's file since the failing one. A change that can't be read counts as fixed, so it counts for nothing."""
    later = sorted((a for a in attempts if a.passed and a.branch == failed.branch and a.sha != failed.sha
                    and a.run > failed.run), key=lambda a: (a.run, a.attempt))
    if not later:
        return False
    files = changed(failed.sha, later[0].sha)
    return files is None or path in files


def _files(reply: object) -> set[str] | None:
    files = (reply or {}).get("files", [])
    return None if len(files) >= TOUCHED_MOST else {f["filename"] for f in files}


def _compare_files(api, repo: str):  # noqa: ANN001, ANN202
    """``changed(base, head)``: the files changed between two commits, or ``None`` when that can't be told."""
    known: dict[tuple[str, str], set[str] | None] = {}

    def changed(base: str, head: str) -> set[str] | None:
        if (base, head) not in known:
            try:
                known[base, head] = _files(api(f"repos/{repo}/compare/{base}...{head}"))
            except (subprocess.CalledProcessError, OSError, ValueError):
                known[base, head] = None
        return known[base, head]
    return changed


def _touched_files(api, repo: str):  # noqa: ANN001, ANN202
    """``touched(sha, branch)``: the files a branch's own changes touch at that commit, or ``None`` when that
    can't be told. On the default branch they are the commit's own change. Elsewhere they are what the
    commit changes from the default branch; once the default branch holds the commit (the branch was merged
    with a merge commit), that compare is empty whatever the branch changed, so it can't be told."""
    default = (api(f"repos/{repo}") or {}).get("default_branch", "main")
    known: dict[tuple[str, bool], set[str] | None] = {}  # by commit, and whether it ran on the default branch

    def touched(sha: str, branch: str) -> set[str] | None:
        key = (sha, branch == default)
        if key not in known:
            try:
                if branch == default:
                    known[key] = _files(api(f"repos/{repo}/commits/{sha}"))
                else:
                    reply = api(f"repos/{repo}/compare/{default}...{sha}") or {}
                    known[key] = None if not reply.get("ahead_by") else _files(reply)
            except (subprocess.CalledProcessError, OSError, ValueError):
                known[key] = None
        return known[key]
    return touched


def flaky_tests(rep: Report, repo: str, workflow: str, *, now: dt.datetime | None = None,
                api=_gh_api, failed_tests=_failed_tests) -> None:  # noqa: ANN001
    """The section. It reports; it never fails the run, and a CI history it can't read is said so."""
    rep.section(f"Flaky test suspects (past {FLAKY_DAYS} days of CI)")
    now = now or dt.datetime.now(dt.UTC)
    since = (now - dt.timedelta(days=FLAKY_DAYS)).date().isoformat()
    try:
        attempts, cut = ci_attempts(api, failed_tests, repo, workflow, since)
        found = flaky_suspects(attempts, _touched_files(api, repo), _compare_files(api, repo))
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError, ValueError, KeyError) as err:
        rep.add(f"_Couldn't read the CI runs of `{workflow}`: {type(err).__name__}: {str(err)[:300]}_")
        rep.note("Flaky test suspects", "not checked")
        return
    red = sum(1 for a in attempts if not a.passed)
    rep.add(f"Read {len(attempts)} finished attempts of `{workflow}` since {since}, on every branch of this "
            f"repository ({red} failed; forks' pull requests are left out). "
            f"A test is a suspect when it {SAME_COMMIT} (a run attempted again, or two runs of one head), or "
            f"when it {UNRELATED} (a branch whose changes can't be read counts for neither). A failure that a "
            "later commit on the same branch fixed (its next commit to pass changed the test's file) meets "
            "neither rule. Whether a suspect is real is for the triage to judge.", "")
    if cut:
        rep.add(f"_More than {FLAKY_PAGES * 100} runs: only the newest were read._", "")
    if not found:
        rep.add("None.")
    else:
        rep.table(["Test", "Rule", "Runs"], [
            ["`" + s.test.replace("`", "'") + "`", "; ".join(s.rules),
             ", ".join(f"[{a.branch} @ {a.sha[:7]}{'' if a.passed else ' ✗'}]({a.url})" for a in s.evidence)]
            for s in found])
        rep.add("", "✗ marks an attempt it failed in; the others passed.")
    rep.note("Flaky test suspects", f"{'⚠️ ' if found else '✅ '}{len(found)}")



# ── How long CI's suite takes ────────────────────────────────────────────────
#
# The limit in tests/suite_minutes.txt is about how long CI takes on every pull request, so it is measured
# there: the time the test step took in the past week's pull-request runs (a batch's pull request among
# them) on GitHub's Linux machine, read through the API. A suite timed where this report runs (an agent's
# container, or the health workflow's machine) isn't comparable with that.

# Since #540 that job runs as two parts at once ("tests (ubuntu-latest, py3.14), part 1/2"), and a run's
# time is its slower part's: what a person waits for. A run from before then has one such job, the whole suite.
SUITE_JOB = re.compile(r"^tests \(ubuntu-latest\b")  # ci.yml's test jobs on Linux
SUITE_STEP = re.compile(r"^Run tests with coverage$")  # the step that runs pytest under coverage, on one of them
SUITE_WHERE = "the test step (`Run tests with coverage`) of the Linux test job (its slower part)"  # in words
SUITE_PAGES = 3  # pages of a hundred runs a week; a busier week is cut short and says so


class SuiteRun(NamedTuple):
    """One run's test step: when the run was created, how many minutes the step took, and where it is."""
    created: dt.datetime
    minutes: float
    branch: str
    url: str


def _when(stamp: str) -> dt.datetime:
    return dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def suite_runs(api, repo: str, workflow: str, since: str) -> tuple[list[SuiteRun], bool]:  # noqa: ANN001
    """The test step of each finished pull-request run of the workflow created since ``since`` (a date),
    where the step passed, timed by its slowest part when the job ran as parts; and whether the list was cut
    short. A step that failed or was cancelled says nothing about how long the suite takes (a run with a
    part that didn't pass is left out, since its other part isn't the suite's time), and a fork's pull
    request is left out, as in the flaky list."""
    runs: list[dict] = []
    cut = False
    ask = (f"repos/{repo}/actions/workflows/{workflow}/runs?event=pull_request&status=completed"
           f"&created=%3E%3D{since}")
    for page in range(1, SUITE_PAGES + 1):
        batch = (api(f"{ask}&per_page=100&page={page}") or {}).get("workflow_runs", [])
        runs += batch
        if len(batch) < 100:
            break
    else:  # every page was full: cut short only if there is a run after them
        cut = bool((api(f"{ask}&per_page=1&page={SUITE_PAGES * 100 + 1}") or {}).get("workflow_runs"))
    found: list[SuiteRun] = []
    for r in runs:
        if (r.get("head_repository") or {}).get("full_name") != repo:
            continue
        jobs = (api(f"repos/{repo}/actions/runs/{r['id']}/jobs?per_page=100") or {}).get("jobs", [])
        parts: list[float] = []
        passed = True
        for job in jobs:
            if not SUITE_JOB.match(job.get("name") or ""):
                continue
            for step in job.get("steps") or []:
                if not SUITE_STEP.match(step.get("name") or "") or step.get("conclusion") == "skipped":
                    continue
                if step.get("conclusion") == "success" and step.get("started_at") and step.get("completed_at"):
                    parts.append((_when(step["completed_at"]) - _when(step["started_at"])).total_seconds() / 60)
                else:
                    passed = False
        if parts and passed:
            found.append(SuiteRun(_when(r["created_at"]), max(parts), r.get("head_branch") or "?",
                                  r.get("html_url") or ""))
    return found, cut


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def ci_suite_time(rep: Report, repo: str, workflow: str, limit_file: str = "", *, now: dt.datetime | None = None,
                  api=_gh_api) -> None:  # noqa: ANN001
    """The section: the median and slowest suite time of the past week's pull-request runs, the trend against
    the week before, and the limit. Over the limit (the median, not one slow run) fails the report, as a slow
    suite costs every pull request; a CI history it can't read is said so and fails nothing."""
    rep.section(f"CI suite time (past {FLAKY_DAYS} days of pull-request runs)")
    now = now or dt.datetime.now(dt.UTC)
    week = dt.timedelta(days=FLAKY_DAYS)
    since = (now - 2 * week).date().isoformat()
    try:
        found, cut = suite_runs(api, repo, workflow, since)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError, ValueError, KeyError) as err:
        rep.add(f"_Couldn't read the CI runs of `{workflow}`, so the suite's time isn't known this week: "
                f"{type(err).__name__}: {str(err)[:300]}_")
        rep.note("CI suite time", "not checked: CI's runs couldn't be read")
        return
    this = [r for r in found if r.created >= now - week]
    before = [r.minutes for r in found if r.created < now - week]
    limit = read_minutes_limit(limit_file)
    if not this:
        rep.add(f"No pull-request run of `{workflow}` in the past {FLAKY_DAYS} days ran {SUITE_WHERE} to the end, "
                "so the suite's time isn't known this week.")
        rep.note("CI suite time", "not measured: no runs")
        return
    median = _median([r.minutes for r in this])
    slowest = max(this, key=lambda r: r.minutes)
    runs = f"{len(this)} pull-request run{'' if len(this) == 1 else 's'}"
    rep.add(f"{SUITE_WHERE[0].upper()}{SUITE_WHERE[1:]} in {runs} of `{workflow}` in the past "
            f"{FLAKY_DAYS} days took **{median:.1f} minutes** at the median; the slowest took {slowest.minutes:.1f} "
            f"([{slowest.branch}]({slowest.url})).")
    if before:
        was = _median(before)
        change = median - was
        rep.add("", f"The week before: {was:.1f} minutes at the median, over {len(before)} "
                f"run{'' if len(before) == 1 else 's'} ({'+' if change >= 0 else '−'}{abs(change):.1f}).")
    else:
        rep.add("", "The week before: no runs to compare with.")
    if cut:
        rep.add("", f"_More than {SUITE_PAGES * 100} runs in two weeks: only the newest were read._")
    over = limit is not None and median > limit
    if limit is not None:
        rep.add("", f"The limit is {limit:g} minutes (`{limit_file}`, a number that only goes down), for the median.")
        if over:
            rep.add("", "**Over the limit.** Speed up the slowest tests; don't raise the limit.")
            rep.failed = True
        elif median * 1.5 < limit:
            rep.add("", f"There is room to lower the limit to {math.ceil(median * 1.25)}.")
    trend = f", week before {_median(before):.1f}" if before else ""
    within = f" (limit {limit:g})" if limit is not None else ""
    rep.note("CI suite time", ("❌ " if over else "✅ ") +
             f"median {median:.1f} min, slowest {slowest.minutes:.1f}{trend}{within}")

LIBRARY = "src/latris/replications"  # the library of textbook models, where a repository has one


def library_coverage(rep: Report) -> None:
    """How much of Latris the library of textbook models covers; reported only (``library_coverage.py``)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("library_coverage", Path(__file__).with_name("library_coverage.py"))
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up while it is being loaded
    spec.loader.exec_module(module)
    module.section(rep, root=ROOT)


CONSTRAINTS = ".github/ci-constraints.txt"  # the versions CI installs, where a repository pins them
STALE_CONSTRAINTS = 7  # days: a refresh is at most a week behind


def _refresh_script() -> Path | None:
    """``refresh_constraints.py``: beside this script, or in a latris checkout beside this repository."""
    for path in (Path(__file__).with_name("refresh_constraints.py"),
                 ROOT.parent / "latris" / "scripts" / "refresh_constraints.py"):
        if path.is_file():
            return path
    return None


def ci_constraints(rep: Report, *, today: dt.date | None = None) -> None:
    """How old the versions CI installs are, and what a refresh would move; reported only (#545)."""
    rep.section("CI constraints: the versions CI installs")
    today = today or dt.datetime.now(dt.UTC).date()
    stamp = re.search(r"^# refreshed: (\d{4}-\d\d-\d\d)\s*$", (ROOT / CONSTRAINTS).read_text(encoding="utf-8"), re.M)
    days = (today - dt.date.fromisoformat(stamp.group(1))).days if stamp else None
    age = "its file doesn't say when" if days is None else "today" if days == 0 else \
        f"{days} day{'' if days == 1 else 's'} ago"
    rep.add(f"`{CONSTRAINTS}` was last refreshed {age}"
            + (f" ({stamp.group(1)})." if stamp and days else "."))
    script = _refresh_script()
    out = run([sys.executable, str(script), "--check", "--project", str(ROOT)], timeout=600) if script else None
    if out is None or out.returncode not in (0, 1):
        why = (out.stderr or out.stdout).strip()[-1500:] if out else "scripts/refresh_constraints.py isn't here"
        rep.add("", "_What a refresh would move couldn't be checked:_", "", "```", why, "```")
        rep.note("CI constraints", f"not checked (refreshed {age})")
        return
    rep.add("", *out.stdout.strip().splitlines())
    if out.returncode == 0:
        rep.note("CI constraints", f"✅ the newest the ranges allow (refreshed {age})")
        return
    moves = sum(1 for line in out.stdout.splitlines() if line.startswith("- "))
    late = days is None or days > STALE_CONSTRAINTS
    rep.add("", "Refresh it with `python scripts/refresh_constraints.py` and hand the file over in the week's "
            "piece: the new versions are then met in a pull request's CI, on every machine."
            + (" **It is more than a week behind.**" if late else ""))
    rep.note("CI constraints", ("⚠️ more than a week behind: " if late else "") +
             f"a refresh would move {moves} package{'' if moves == 1 else 's'} (refreshed {age})")


# The sections, by the names ``--only`` takes. Each runs on its own; one that needs an option it wasn't given
# (``--npm``, ``--docs`` and ``--repo``, ``--ci-workflow`` and ``--repo``), or a file the repository doesn't
# have (the library, the constraints file), is left out of a full run.
SECTIONS = ("Python dependencies", "npm dependencies", "Tests and coverage", "Library coverage", "Security",
            "Complexity", "Size", "Dead code", "Test-only code", "Duplication", "Lint", "Layering", "Ratchets",
            "Stale status lines", "Flaky test suspects", "CI suite time", "CI constraints")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--title", default="Health report")
    ap.add_argument("--src", action="append", required=True, help="a Python source folder (repeat)")
    ap.add_argument("--ratchet", action="append", default=[], help="a list that only shrinks (repeat)")
    ap.add_argument("--npm", help="a folder with package.json to audit")
    ap.add_argument("--js-src", help="a JS/TS source folder to measure duplication in")
    ap.add_argument("--pytest-args", default="", help="arguments for the test run, e.g. 'tests -n auto'")
    ap.add_argument("--suite-minutes", default="",
                    help="a file holding the most minutes CI's suite may take at the median (--ci-suite-time); "
                         "the number only goes down")
    ap.add_argument("--skip-tests", action="store_true", help="leave out the test run (quicker, for trying it)")
    ap.add_argument("--skip-library", action="store_true",
                    help="leave out the library coverage (it builds every textbook model)")
    ap.add_argument("--tests", default="tests", help="the tests folder, for the code only the tests call")
    ap.add_argument("--docs", action="append", default=[], help="docs to check status lines in (repeat)")
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""), help="owner/name, for a bare #123")
    ap.add_argument("--ci-workflow", default="",
                    help="the CI workflow's file (e.g. ci.yml): list the tests its past week's runs show as flaky")
    ap.add_argument("--ci-suite-time", action="store_true",
                    help="how long the suite took in the past week's pull-request runs of --ci-workflow, against "
                         "--suite-minutes")
    ap.add_argument("--only", action="append", default=[], metavar="SECTION",
                    help="run only this section (repeat); one of: " + ", ".join(SECTIONS))
    ap.add_argument("--out", help="also write the report here")
    args = ap.parse_args()

    by_name = {name.lower(): name for name in SECTIONS}
    unknown = [name for name in args.only if name.strip().lower() not in by_name]
    if unknown:
        ap.error(f"no section named {', '.join(map(repr, unknown))}; the sections are: {', '.join(SECTIONS)}")
    only = {by_name[name.strip().lower()] for name in args.only}

    rep = Report()

    def dup() -> None:
        rep.section("Duplication (jscpd, 70 tokens and over)")
        for s in args.src:
            duplication(rep, "Python", s, PYTHON_DUPLICATION_IGNORE)
        if args.js_src:
            duplication(rep, "TypeScript", args.js_src, TYPESCRIPT_DUPLICATION_IGNORE)

    # (name, what it needs that wasn't given, or "" when it can run, the section)
    ci = "" if args.ci_workflow and args.repo else "--ci-workflow and --repo"
    sections = [
        ("Python dependencies", "", lambda: pip_dependencies(rep)),
        ("npm dependencies", "" if args.npm else "--npm", lambda: npm_dependencies(rep, Path(args.npm))),
        ("Tests and coverage", "", lambda: tests_and_coverage(rep, args.pytest_args.split())),
        ("Library coverage", "" if (ROOT / LIBRARY).is_dir() else f"a library of textbook models ({LIBRARY})",
         lambda: library_coverage(rep)),
        ("Security", "", lambda: security_patterns(rep, args.src)),
        ("Complexity", "", lambda: complexity(rep, args.src)),
        ("Size", "", lambda: sizes(rep, args.src)),
        ("Dead code", "", lambda: dead_code(rep, args.src)),
        ("Test-only code", "", lambda: test_only_code(rep, args.src, args.tests)),
        ("Duplication", "", dup),
        ("Lint", "", lambda: lint_breadth(rep, args.src)),
        ("Layering", "", lambda: layering(rep)),
        ("Ratchets", "", lambda: ratchets(rep, args.ratchet)),
        ("Stale status lines", "" if args.docs and args.repo else "--docs and --repo",
         lambda: stale_status(rep, args.docs, args.repo)),
        ("Flaky test suspects", ci, lambda: flaky_tests(rep, args.repo, args.ci_workflow)),
        ("CI suite time", ci, lambda: ci_suite_time(rep, args.repo, args.ci_workflow, args.suite_minutes)),
        ("CI constraints", "" if (ROOT / CONSTRAINTS).is_file() else f"a constraints file ({CONSTRAINTS})",
         lambda: ci_constraints(rep)),
    ]
    assert tuple(name for name, _, _ in sections) == SECTIONS
    skipped = {"Tests and coverage": args.skip_tests, "Library coverage": args.skip_library,
               "CI suite time": not args.ci_suite_time}
    if only:
        lacking = [f"{name} needs {needs}" for name, needs, _ in sections if name in only and needs]
        if lacking:
            ap.error("; ".join(lacking))
        steps = [step for name, _, step in sections if name in only]
    else:
        steps = [step for name, needs, step in sections if not needs and not skipped.get(name)]
    for step in steps:
        try:
            step()
        except Exception as exc:  # noqa: BLE001 — one tool's failure is reported, and the rest still run
            rep.add("", f"_This section failed: {type(exc).__name__}: {exc}_")
            rep.failed = True

    text = rep.markdown(args.title)
    print(text)
    for target in filter(None, (args.out, os.environ.get("GITHUB_STEP_SUMMARY"))):
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(text)
    return 1 if rep.failed else 0


if __name__ == "__main__":
    sys.exit(main())
