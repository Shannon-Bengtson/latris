#!/usr/bin/env python3
"""How much of Latris the library of textbook models covers: the health report's "Library coverage".

The library (``src/latris/replications/``) is how Latris shows that its engines reproduce published
results. This measures how far that reaches, two ways:

1. **The capability map.** What each model type can do, and which library models check it against a
   published result. Nothing here is a hand-kept list: a model type's capabilities are its recorded
   analyses (``operations/formalisms``: every ``ResultKind``, one per method where an analysis offers
   several) and the measures a replication can read from the map itself (the members of
   ``schema/replication.ReplicationMeasure`` that name no analysis). A library model checks an analysis
   when one of its checks whose ``basis`` is ``published`` reads a result of that kind
   (``checks[].measure.analysis`` is an index into its ``spec.json``'s ``analyses``). A check whose
   expected value is ``exact`` or ``closed_form`` is worked out, not taken from a source, so it credits
   nothing here, and the parts of a result it reads count as unread.
2. **Code coverage of the library alone.** ``latris replicate check`` run under coverage, per module of
   ``operations/formalisms/`` and of the ``operations`` modules those import.

With the projects the run kept, the map also says which parts of each result the checks read and which
none does (the top-level keys of the recorded result), and the section names the analyses that are
checked only in part: a library model checks them, and their result holds figures no check reads.
Coverage is of statements: the share of a module's statements the library runs.

The section ends with who compared each expected value with its source (``checked``: a person, an AI,
nobody), per model type; ``scripts/library_spot_check.py`` asks a person about two of them a week.

Reported only: nothing here is a limit or a ratchet. ``scripts/health_report.py`` calls ``section``;
by hand: ``python scripts/library_coverage.py`` (add ``--no-run`` for the map alone, which is quick).
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import types
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, get_args

ANY_MAP = "any model map"  # where a map measure no library model uses is listed
RUN_TIMEOUT = 20 * 60

# The part of a recorded result each analysis-reading measure reads (``operations/replications._Reader``).
# ``result_value`` names its own, as the first key of its path. A test holds this to the measures.
READS = {
    "bn_probability": "posteriors",
    "sd_value": "scenarios",
    "sd_peak_time": "scenarios",
    "sd_peak_value": "scenarios",
    "sd_value_at_peak": "scenarios",
    "sd_cycle_mean": "scenarios",
}


@dataclass(frozen=True)
class Capability:
    """One thing a model type can do that a library model could check."""

    model_type: str
    key: str  # an analysis kind ("dt_analyse"), an analysis and method ("sd_gsa:morris"), or "map:<measure>"
    name: str  # in words, for the report


@dataclass
class Row:
    capability: Capability
    models: list[str] = field(default_factory=list)  # the library models that check it; empty: never checked
    read: list[str] = field(default_factory=list)  # parts of its result the checks read
    unread: list[str] = field(default_factory=list)  # parts of its result no check reads
    unread_figures: list[str] = field(default_factory=list)  # those of them that hold figures


@dataclass
class CapabilityMap:
    rows: list[Row]
    notes: list[str]  # what couldn't be placed, in words

    @property
    def never_checked(self) -> list[Row]:
        return [r for r in self.rows if not r.models]


def _words(title: str) -> str:
    """A result kind's title without the model type in front: "Decision tree: tornado" → "tornado"."""
    return title.split(": ", 1)[-1].strip()


def analysis_capabilities(owned: Iterable[tuple[str, Any]]) -> list[Capability]:
    """A capability for each recorded analysis of each model type, and one per method where it offers several.

    ``owned``: (model type, result kind) pairs, as ``operations.formalisms`` registers them; a result kind
    needs ``analysis``, ``title`` and ``methods``.
    """
    out: list[Capability] = []
    for model_type, kind in owned:
        methods = tuple(kind.methods)
        if len(methods) > 1:
            out += [Capability(model_type, f"{kind.analysis}:{m}", f"{_words(kind.title)} ({m})") for m in methods]
        else:
            out.append(Capability(model_type, kind.analysis, _words(kind.title)))
    return out


def _first_key(path: str) -> str:
    match = re.match(r"[^.\[]+", path)
    return match.group(0) if match else path


def _part_read(measure: Any) -> str | None:
    if measure.kind == "result_value":
        return _first_key(measure.path)
    return READS.get(measure.kind)


def capability_map(
    capabilities: list[Capability],
    map_measures: Iterable[str],
    models: Iterable[Any],
    analyses_of: Callable[[str], list[Mapping[str, Any]]],
    recorded: Mapping[str, set[str]] | None = None,
    figures: Mapping[str, set[str]] | None = None,
) -> CapabilityMap:
    """Each capability with the library models that check it.

    - ``capabilities``: the analyses (``analysis_capabilities``).
    - ``map_measures``: the kinds of measure that read the map itself, not an analysis's result.
    - ``models``: the library's models; each needs ``id``, ``model_type`` and ``checks`` (each with a
      ``basis`` and a ``measure`` that has ``kind`` and, when it reads an analysis, ``analysis``: its
      index). Only checks whose ``basis`` is ``published`` count.
    - ``analyses_of(id)``: the model's analyses in order, each a mapping with ``kind`` (and ``method``).
    - ``recorded``: capability key → the parts its recorded results hold, when the library was run.
    - ``figures``: capability key → those of the parts that hold figures (``recorded_parts``).

    A map measure belongs to no model type by registry, so it is listed under each model type whose
    library models read it in any check (never checked there when none of those is published), and
    under "any model map" when none does. An analysis that offers several methods is credited to the
    method the model's analysis names; one that names none is credited to no method, and noted. The
    parts of a result read and recorded are kept per capability, so one method's are never another's.
    """
    by_key = {c.key: c for c in capabilities}
    several = {c.key.split(":")[0] for c in capabilities if ":" in c.key}
    checked: dict[tuple[str, str], set[str]] = {}
    used_maps: set[tuple[str, str]] = set()  # (model type, map measure) a library model's check reads, of any basis
    read: dict[str, set[str]] = {}  # capability key → the parts of its result a published check reads
    notes: list[str] = []
    for model in models:
        analyses = analyses_of(model.id)
        for check in model.checks:
            published = check.basis == "published"  # an exact or closed-form value is worked out, not a source's
            measure = check.measure
            index = getattr(measure, "analysis", None)
            if index is None:
                used_maps.add((model.model_type, f"map:{measure.kind}"))
                if published:
                    checked.setdefault((model.model_type, f"map:{measure.kind}"), set()).add(model.id)
                continue
            if index >= len(analyses):
                notes.append(f"{model.id}: a check reads analysis {index}, which it doesn't have.")
                continue
            kind = analyses[index]["kind"]
            key = kind
            if kind in several:
                method = analyses[index].get("method")
                if not method:
                    notes.append(f"{model.id}: its `{kind}` analysis names no method, so it counts for none.")
                    continue
                key = f"{kind}:{method}"
            if key not in by_key:
                notes.append(f"{model.id}: a check reads `{key}`, which no model type registers.")
                continue
            if not published:
                continue
            checked.setdefault((by_key[key].model_type, key), set()).add(model.id)
            part = _part_read(measure)
            if part:
                read.setdefault(key, set()).add(part)

    def map_rows(model_type: str) -> list[Row]:
        return [
            Row(
                Capability(model_type, f"map:{m}", _measure_words(m)), sorted(checked.get((model_type, f"map:{m}"), ()))
            )
            for m in measures
            if (model_type, f"map:{m}") in used_maps
        ]

    rows: list[Row] = []
    measures = list(map_measures)
    for model_type in dict.fromkeys(c.model_type for c in capabilities):
        for cap in (c for c in capabilities if c.model_type == model_type):
            models_ = sorted(checked.get((model_type, cap.key), ()))
            parts = read.get(cap.key, set()) if models_ else set()
            held = (recorded or {}).get(cap.key, set()) if models_ else set()
            unread = held - parts
            rows.append(
                Row(cap, models_, sorted(parts), sorted(unread), sorted(unread & (figures or {}).get(cap.key, set())))
            )
        rows += map_rows(model_type)
    used = {key for _, key in used_maps}
    extra_types = sorted({mt for mt, _ in used_maps} - {c.model_type for c in capabilities})
    for model_type in extra_types:  # a model type with library models and no registered analysis
        rows += map_rows(model_type)
    rows += [Row(Capability(ANY_MAP, f"map:{m}", _measure_words(m))) for m in measures if f"map:{m}" not in used]
    return CapabilityMap(rows, list(dict.fromkeys(notes)))


def _measure_words(kind: str) -> str:
    return kind.replace("_", " ") + " (read from the map)"


def gap_sentences(found: CapabilityMap) -> list[str]:
    """The gaps as plain sentences, one per model type: what is never checked, then what is checked in part."""
    out: list[str] = []
    for model_type in dict.fromkeys(r.capability.model_type for r in found.rows):
        rows = [r for r in found.rows if r.capability.model_type == model_type]
        missing = [f"{r.capability.name} (`{r.capability.key}`)" for r in rows if not r.models]
        if not missing:
            continue
        if len(missing) == len(rows) and model_type != ANY_MAP:
            out.append(f"**{model_type}**: nothing is checked: no library model checks any of its analyses.")
        else:
            out.append(f"**{model_type}**: {_listed(missing)} {'is' if len(missing) == 1 else 'are'} never checked.")
    return out


def part_sentences(found: CapabilityMap) -> list[str]:
    """The analyses a library model checks whose result holds figures no check reads, as plain sentences."""
    return [
        f"**{r.capability.model_type}**: {r.capability.name} (`{r.capability.key}`) is checked, but no check reads "
        f"{_listed([f'`{p}`' for p in r.unread_figures], 'or')} of its result."
        for r in found.rows
        if r.models and r.unread_figures
    ]


def _listed(items: list[str], last: str = "and") -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + f" {last} " + items[-1]


# ── The real registries ───────────────────────────────────────────────────────


def map_measure_kinds() -> list[str]:
    """The kinds of replication measure that read the map itself: the ones with no ``analysis`` to read."""
    from latris.schema.replication import ReplicationMeasure

    union = get_args(ReplicationMeasure)[0]
    kinds: list[str] = []
    for cls in get_args(union):
        if "analysis" not in cls.model_fields:
            kinds += list(get_args(cls.model_fields["kind"].annotation))
    return kinds


def analysis_measure_kinds() -> list[str]:
    """The kinds of replication measure that read an analysis's recorded result."""
    from latris.schema.replication import ReplicationMeasure

    union = get_args(ReplicationMeasure)[0]
    kinds: list[str] = []
    for cls in get_args(union):
        if "analysis" in cls.model_fields:
            kinds += list(get_args(cls.model_fields["kind"].annotation))
    return kinds


def _holds_figures(value: Any) -> bool:
    """Whether a part of a result holds a figure: a decimal number, anywhere inside it. Text, true/false and
    whole numbers alone (a seed, a count of runs) are settings and notes more often than results."""
    if isinstance(value, float):
        return True
    if isinstance(value, Mapping):
        return any(_holds_figures(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_holds_figures(v) for v in value)
    return False


def recorded_parts(kept: Path, model_ids: Iterable[str]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """(capability key → the top-level keys of the results the kept projects recorded for it,
    capability key → those of them that hold figures). The key is the analysis kind, with the result's
    ``method`` after a colon where the analysis offers several (``tree_gsa:sobol``); such a result that
    names no method is placed nowhere."""
    from latris.operations import formalisms
    from latris.operations.analysis_results import list_results, load_payload

    parts: dict[str, set[str]] = {}
    figures: dict[str, set[str]] = {}
    for model_id in model_ids:
        root = kept / model_id
        if not (root / "project.yaml").exists():
            continue
        for run, _, _ in list_results(root=root):
            owner = formalisms.result_kind(run.result_kind)
            payload = load_payload(run, root=root)
            if owner and isinstance(payload, dict):
                key = owner[1].analysis
                if len(owner[1].methods) > 1:  # one capability per method: the result says which it is
                    if not payload.get("method"):
                        continue
                    key = f"{key}:{payload['method']}"
                parts.setdefault(key, set()).update(payload)
                figures.setdefault(key, set()).update(k for k, v in payload.items() if _holds_figures(v))
    return parts, figures


def library_map(kept: Path | None = None) -> CapabilityMap:
    """The capability map of the library as it is installed; with ``kept``, also what each result holds."""
    from latris.operations import formalisms
    from latris.operations.replications import list_replications, spec_path

    models = list_replications()

    def analyses_of(model_id: str) -> list[Mapping[str, Any]]:
        return json.loads(spec_path(model_id).read_text(encoding="utf-8")).get("analyses") or []

    owned = [(f.model_type, r) for f in formalisms.all_formalisms() for r in formalisms.results_of(f.model_type)]
    owned = list(dict.fromkeys(owned))
    parts, figures = recorded_parts(kept, [m.id for m in models]) if kept else (None, None)
    found = capability_map(analysis_capabilities(owned), map_measure_kinds(), models, analyses_of, parts, figures)
    have = {m.model_type for m in models}
    found.notes += [
        f"{f.model_type}: no library model of this type."
        for f in formalisms.all_formalisms()
        if f.model_type not in have
    ]
    return found


# ── Code coverage of the library alone ────────────────────────────────────────


def formalism_modules(operations: Path) -> tuple[list[str], list[str]]:
    """(the formalism modules, the ``operations`` modules they import), as paths relative to ``operations``."""
    own = sorted(p for p in (operations / "formalisms").glob("*.py"))
    called: set[Path] = set()
    for path in own:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            targets: list[Path] = []
            if isinstance(node, ast.ImportFrom):
                if node.level:  # relative: from the importing module's package, one package up per extra dot
                    base = path.parent
                    for _ in range(node.level - 1):
                        base = base.parent
                else:
                    base = _absolute(operations, node.module or "")
                if base is not None:
                    base = base.joinpath(*(node.module or "").split(".")) if node.level and node.module else base
                    targets = [base, *(base / a.name for a in node.names)]
            elif isinstance(node, ast.Import):
                targets = [t for t in (_absolute(operations, a.name) for a in node.names) if t is not None]
            for target in (t for t in targets if t != operations):  # the package itself isn't a module called
                for found in (target.with_suffix(".py"), target / "__init__.py"):
                    inside = operations in found.parents and operations / "formalisms" not in found.parents
                    if inside and found.exists():
                        called.add(found)
    rel = lambda p: p.relative_to(operations).as_posix()  # noqa: E731
    return [rel(p) for p in own], sorted(rel(p) for p in called)


def _absolute(operations: Path, module: str) -> Path | None:
    """Where ``latris.operations.<…>`` is under ``operations``; None for any other module."""
    parts = module.split(".")
    return operations.joinpath(*parts[2:]) if parts[:2] == ["latris", "operations"] else None


def _run_env() -> dict[str, str]:
    """The environment ``latris replicate check`` needs anywhere: no real AI, a git identity, no signing."""
    env = dict(os.environ)
    env.setdefault("LATRIS_AI_MOCK", "1")
    for who in ("AUTHOR", "COMMITTER"):
        env.setdefault(f"GIT_{who}_NAME", "Latris health report")
        env.setdefault(f"GIT_{who}_EMAIL", "health-report@example.invalid")
    n = int(env.get("GIT_CONFIG_COUNT") or 0)
    env[f"GIT_CONFIG_KEY_{n}"], env[f"GIT_CONFIG_VALUE_{n}"] = "commit.gpgsign", "false"
    env["GIT_CONFIG_COUNT"] = str(n + 1)
    return env


def run_library(
    kept: Path, cov_json: Path, *, root: Path, ids: Iterable[str] = (), timeout: int = RUN_TIMEOUT
) -> subprocess.CompletedProcess:
    """``latris replicate check --keep`` under coverage (every model, or ``ids``); the per-file figures go
    to ``cov_json``."""
    data = kept.parent / ".coverage-library"
    base = [sys.executable, "-m", "coverage"]
    out = subprocess.run(
        [*base, "run", f"--data-file={data}", "--source=src/latris", "-m", "latris", "replicate", "check",
         "--keep", str(kept), *ids],
        cwd=root, env=_run_env(), capture_output=True, text=True, timeout=timeout, encoding="utf-8",
    )  # fmt: skip
    if data.exists():
        subprocess.run([*base, "json", f"--data-file={data}", "-o", str(cov_json), "-q"], cwd=root,
                       capture_output=True, text=True, timeout=300, encoding="utf-8")  # fmt: skip
    return out


@dataclass
class ModuleCoverage:
    module: str
    formalism: bool  # a formalism module; otherwise one a formalism module imports
    statements: int
    missing: int
    percent: float


def module_coverage(files: Mapping[str, Any], own: list[str], called: list[str]) -> list[ModuleCoverage]:
    """The coverage of each formalism module and each module they import, least covered first.

    ``files``: coverage's JSON report, ``files`` (path → ``summary``).
    """
    by_tail = {name.replace("\\", "/"): v["summary"] for name, v in files.items()}
    out: list[ModuleCoverage] = []
    for module, formalism in [*((m, True) for m in own), *((m, False) for m in called)]:
        summary = next((s for name, s in by_tail.items() if name.endswith("operations/" + module)), None)
        if summary and summary["num_statements"]:
            n, missing = summary["num_statements"], summary["missing_lines"]
            out.append(ModuleCoverage(module, formalism, n, missing, 100 * (n - missing) / n))
    return sorted(out, key=lambda m: (m.percent, m.module))


def overall(modules: list[ModuleCoverage]) -> float | None:
    """The share of statements run, over ``modules`` together."""
    statements = sum(m.statements for m in modules)
    return None if not statements else 100 * (statements - sum(m.missing for m in modules)) / statements


# ── Who checked the expected values ───────────────────────────────────────────

WHO = ("person", "ai", "no")  # ``schema/replication.ReplicationChecked``; a test holds this to it


def checked_counts(models: Iterable[Any]) -> dict[str, dict[str, int]]:
    """Model type → how many of its library models' expected values are ``checked`` by each of ``WHO``."""
    counts: dict[str, dict[str, int]] = {}
    for model in models:
        row = counts.setdefault(model.model_type, dict.fromkeys(WHO, 0))
        for check in model.checks:
            row[check.checked] = row.get(check.checked, 0) + 1
    return dict(sorted(counts.items()))


def write_checked(rep: Any, counts: Mapping[str, Mapping[str, int]]) -> tuple[int, int]:
    """The table of who compared each expected value with its source; returns (by a person, all)."""
    total = {who: sum(row.get(who, 0) for row in counts.values()) for who in WHO}
    every = sum(total.values())
    rep.add("", f"**{total['person']} of {every} expected values have been compared with their source by a "
            "person**; an AI read the source for the others marked `ai`, and nobody has for those marked `no`. "
            "Each week's spot-check issue asks a person about two of the published ones "
            "(`scripts/library_spot_check.py`).", "")  # fmt: skip
    rep.table(
        ["Model type", "Expected values", "`person`", "`ai`", "`no`"],
        [*([model_type, sum(row.values()), *(row.get(who, 0) for who in WHO)] for model_type, row in counts.items()),
         ["**All**", every, *(total[who] for who in WHO)]],
    )  # fmt: skip
    return total["person"], every


# ── The section ───────────────────────────────────────────────────────────────


def write_map(rep: Any, found: CapabilityMap) -> None:
    never = found.never_checked
    rep.add(f"**{len(never)} of {len(found.rows)} capabilities are never checked** against a published result. "
            "A capability is an analysis a model type records (one per method where it offers several), or a "
            "measure a library model reads from the map itself; a library model checks an analysis when one "
            "of its checks against a published value reads a result of that kind (a check whose value is "
            "exact or worked out in closed form doesn't count).")  # fmt: skip
    gaps = gap_sentences(found)
    if gaps:
        rep.add("", *(f"- {g}" for g in gaps))
    parts = part_sentences(found)
    if parts:
        rep.add("", f"**{len(parts)} more are checked only in part**: a library model checks the analysis, and its "
                "result holds figures no check reads (a part of a result counts as holding figures when there "
                "is a decimal number in it, so a few of these are settings, such as a time step):",
                "", *(f"- {p}" for p in parts))  # fmt: skip
    if found.notes:
        rep.add("", *(f"- {n}" for n in found.notes))
    rep.add("", "<details><summary>The whole map</summary>", "",
            "The last two columns are the parts of each recorded result (its top-level keys) that the checks "
            "read, and that none reads. A result also holds settings and notes, so an unread part isn't always "
            "a figure to check; it is where to look for one (a decision tree's `evpi`, say).", "")  # fmt: skip
    rep.table(
        ["Model type", "Capability", "Checked by", "Parts read", "Parts no check reads"],
        [[r.capability.model_type, f"{r.capability.name} (`{r.capability.key}`)",
          ", ".join(r.models) or "**never checked**", ", ".join(f"`{p}`" for p in r.read),
          ", ".join(f"`{p}`" for p in r.unread)]
         for r in found.rows],
    )  # fmt: skip
    rep.add("", "</details>")


def write_coverage(rep: Any, modules: list[ModuleCoverage], *, called_shown: int = 15) -> None:
    own = [m for m in modules if m.formalism]
    called = [m for m in modules if not m.formalism]
    rep.add("", f"Run alone, the library (`latris replicate check`) covers **{_pct(overall(own))}** of the "
            f"formalism modules, and {_pct(overall(modules))} of those together with the `operations` modules "
            "they import. Least covered first:", "")  # fmt: skip
    rep.table(
        ["Coverage", "Statements", "Missing", "Module"],
        [[f"{m.percent:.0f}%", m.statements, m.missing, f"`operations/{m.module}`"] for m in own],
    )
    if called:
        shown = called[:called_shown]
        rep.add("", f"The {len(shown)} least covered of the {len(called)} modules they import:", "")
        rep.table(
            ["Coverage", "Statements", "Missing", "Module"],
            [[f"{m.percent:.0f}%", m.statements, m.missing, f"`operations/{m.module}`"] for m in shown],
        )


def _pct(value: float | None) -> str:
    return "?" if value is None else f"{value:.0f}%"


def section(rep: Any, *, root: Path, run: bool = True) -> None:
    """Write "Library coverage" to ``rep`` (``health_report.Report``). Reported only: it sets no failure."""
    rep.section("Library coverage (the textbook models alone)")
    modules: list[ModuleCoverage] = []
    ran = ""
    with tempfile.TemporaryDirectory(prefix="latris-library-coverage-") as tmp:
        kept = Path(tmp) / "projects"
        cov_json = Path(tmp) / "coverage.json"
        if run:
            try:
                out = run_library(kept, cov_json, root=root)
                if out.returncode:
                    tail = (out.stdout + out.stderr).strip().splitlines()[-1:] or [""]
                    ran = (f"`latris replicate check` ended with exit code {out.returncode} (`{tail[0][:160]}`): "
                           "a model failed or couldn't be built, so the figures below leave it out.")  # fmt: skip
            except subprocess.TimeoutExpired:
                ran = f"`latris replicate check` didn't finish within {RUN_TIMEOUT // 60} minutes."
        found = library_map(kept if kept.is_dir() else None)
        write_map(rep, found)
        if ran:
            rep.add("", f"_{ran}_")
        if cov_json.exists():
            own, called = formalism_modules(root / "src" / "latris" / "operations")
            modules = module_coverage(json.loads(cov_json.read_text(encoding="utf-8"))["files"], own, called)
            write_coverage(rep, modules)
        elif run:
            rep.add("", "_No coverage was measured for the library this time._")
    from latris.operations.replications import list_replications

    by_person, values = write_checked(rep, checked_counts(list_replications()))
    never = f"{len(found.never_checked)} of {len(found.rows)} capabilities never checked"
    in_part = len(part_sentences(found))
    if in_part:
        never += f", {in_part} checked only in part"
    own_cover = overall([m for m in modules if m.formalism])
    covers = f"; the library alone covers {_pct(own_cover)} of the formalism modules" if modules else ""
    rep.note("Library coverage", f"{never}{covers}; {by_person} of {values} expected values checked by a person")


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--no-run", action="store_true", help="the capability map alone: don't run the library")
    args = ap.parse_args()
    rep = types.SimpleNamespace(lines=[], headline=[])
    rep.section = lambda title: rep.lines.extend(["", f"## {title}", ""])
    rep.add = lambda *lines: rep.lines.extend(lines)
    rep.note = lambda label, value: rep.headline.append(f"{label}: {value}")

    def table(header: list[str], rows: list[list[object]]) -> None:
        rep.lines.append("| " + " | ".join(header) + " |")
        rep.lines.append("|" + "|".join("---" for _ in header) + "|")
        rep.lines.extend("| " + " | ".join(str(c).replace("|", "\\|") for c in row) + " |" for row in rows)

    rep.table = table
    section(rep, root=Path.cwd(), run=not args.no_run)
    print("\n".join([*rep.headline, *rep.lines]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
