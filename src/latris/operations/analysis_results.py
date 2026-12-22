"""Recorded analysis results — what the reports show, and whether it's still current.

A *result* is an :class:`~latris.schema.AnalysisRun` whose artifact
(``analysis/outputs/<run_id>.json``) holds the numbers a reader needs: a
simulation's series, a Monte Carlo's bands, a BN query's posteriors. Three
fields on the run make reports work:

- ``result_kind`` — what the artifact holds (``sd-simulation``, ``bn-query``, ...);
- ``analysis_key`` — which runs are "the same analysis"; reports show only the
  latest run of each;
- ``model_fingerprint`` — a hash of the model the run used. When the model
  changes afterwards the result is *stale*: still shown, marked out of date.

``analysis/report.yaml`` lists results hidden from reports; the run log itself
stays append-only.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from latris.operations import formalisms
from latris.operations.analysis_runs import RunPurpose, iter_runs, record_run
from latris.operations.commit import auto_commit
from latris.operations.errors import NotFoundError
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model, load_model_or_default
from latris.schema import AnalysisRun, ReportSelection, Substrate, new_id
from latris.schema.common import Check


@dataclass(frozen=True)
class ResultSurface:
    """What a surface (report, share link, app) needs to know about one result kind, without running it."""

    kind: str  # ``AnalysisRun.result_kind``
    model_type: str
    title: str  # the Results heading
    analysis: str  # the build-spec ``SpecAnalysis.kind`` that runs it
    chart_kinds: tuple[str, ...]  # every ``latris-chart`` kind its results may carry
    needs_dataset: bool  # reads a dataset, so a share link can't re-run it
    step: str = ""  # its place in the workflow: one of Analyse's steps (``schema/workflow.py``)


def result_surfaces() -> list[ResultSurface]:
    """Every result kind reports can show, in report order: by workflow step (``schema/workflow.py``, the
    Analyse stage's steps in order), then in registration order within a step."""
    from latris.schema.workflow import step_ids

    order = {s: i for i, s in enumerate(step_ids("analyse"))}
    owned = formalisms.kind_model_types()
    kinds = sorted(formalisms.result_kinds(), key=lambda r: order[r.step])  # stable: registration order within
    return [ResultSurface(r.kind, owned[r.kind], r.title, r.analysis, r.chart_kinds, r.needs_dataset, r.step)
            for r in kinds]


# Order results appear in reports (by workflow step, then registration order), and the most of each kind a
# client report shows.
KIND_ORDER: tuple[str, ...] = tuple(r.kind for r in result_surfaces())
REPORT_LIMIT: dict[str, int] = {
    r.kind: r.report_limit for r in formalisms.result_kinds() if r.report_limit is not None
}
_DEFAULT_LIMIT = 4

KIND_MODEL_TYPE = {r.kind: r.model_type for r in result_surfaces()}


def base_kind(model_type: str) -> str | None:
    """The result kind that is ``model_type``'s base case, which a decision threshold is read against
    (``operations/threshold_base.py``): its first in the base-case step, or for a type whose main analysis
    compares options (a decision tree, a Markov model), its first there. None for a type with neither."""
    kinds = [r for r in formalisms.result_kinds() if formalisms.kind_model_types().get(r.kind) == model_type]
    for step in ("analyse.base_case", "analyse.options"):
        for r in kinds:
            if r.step == step:
                return r.kind
    return None


# ── fingerprints ─────────────────────────────────────────────────────


# 2: hash only the model type's own factors and links (operations/membership.py); 1 hashed the whole map.
FINGERPRINT_VERSION = 2


def _file_text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def fingerprint(
    paths: ProjectPaths,
    model_type: str,
    *,
    scenarios: list[str] | None = None,
    uncertainty: bool = False,
    fitted: dict[str, list[str]] | None = None,
    version: int = 0,
    scenario_ids: dict[str, str] | None = None,
) -> str:
    """Hash of everything a ``model_type`` result depends on.

    The model's structure (entities, edges), its roles and parameter files.
    Scenario and uncertainty definitions count only when the run used them, so
    adding a scenario doesn't make an earlier baseline run out of date. ``scenario_ids`` (name → ID, as
    the run recorded them) has a scenario found by its ID and hashed without its name, so renaming a
    scenario doesn't age the results that ran it.

    Version 2 hashes only the factors and links ``model_type`` is made of
    (``operations/membership.py``), so editing the loop map doesn't age a
    simulation or network result sharing its map. Version 1 (runs recorded
    before) hashed the whole map; a run is judged by the version it recorded.

    ``fitted`` (parameter attribute → target ids) names the values an estimate fits: their entries are left
    out, so writing the fit into the model doesn't make it out of date by its own writing. The result is then
    fingerprinted on what it reads (the dataset, the structure, the values it held fixed).
    """
    version = version or FINGERPRINT_VERSION
    h = hashlib.sha256()
    if paths.conceptual_yaml.exists():
        sub = load_model(Substrate, paths.conceptual_yaml)
        scope = None
        if version >= 2:
            from latris.operations.membership import members

            scope = members(paths, model_type)
        for e in sorted(sub.entities, key=lambda x: x.id):
            if scope is not None and e.id not in scope.entity_ids:
                continue
            h.update(f"n|{e.id}|{e.label}|{e.kind}\n".encode())
        for ed in sorted(sub.edges, key=lambda x: x.id):
            if scope is not None and ed.id not in scope.edge_ids:
                continue
            h.update(f"e|{ed.id}|{ed.from_id}|{ed.to_id}|{ed.kind}\n".encode())
    h.update(_file_text(paths.role_path(model_type)).encode())
    # Inputs beyond structure, roles and parameters that this model type's results read (evidence, datasets…).
    for f in formalisms.fingerprint_files(model_type, paths):
        h.update(f.name.encode() + b"\n" + (f.read_bytes() if f.exists() else b""))
    scenario_file = paths.view_attribute_path(model_type, "scenarios")
    if paths.parameters_dir.exists():
        for f in sorted(paths.parameters_dir.glob(f"{model_type}-*.yaml")):
            if f == scenario_file:
                continue
            ids = (fitted or {}).get(f.stem[len(model_type) + 1:])
            h.update(_without(f, ids) if ids else f.name.encode() + b"\n" + f.read_bytes())
    if scenarios:
        h.update(json.dumps(_scenario_defs(model_type, scenarios, paths, scenario_ids or {}),
                            sort_keys=True).encode())
    if uncertainty:
        # Only this model type's ranges (cells "sd:..." / "bn:..."), so a BN range doesn't age an SD run.
        from latris.operations import uncertainty as unc

        store = unc.load(paths)
        own = [e.model_dump(mode="json") for e in store.entries
               if (e.parameter_cell_id or "").startswith(f"{model_type}:")]
        h.update(json.dumps(own, sort_keys=True).encode())
        # Correlations between this type's ranges count too; with none, the hash is as before they existed.
        tied = [c.model_dump(mode="json") for c in store.correlations if f"|{model_type}:" in c.a]
        if tied:
            h.update(json.dumps(tied, sort_keys=True).encode())
    return h.hexdigest()[:16]


def _without(path: Path, target_ids: list[str]) -> bytes:
    """A parameter file's hash input without the entries on ``target_ids``; nothing if none remain, so the file
    hashes alike whether the fitted value was never written or has been."""
    from latris.repo.yaml_io import load_raw

    data = dict(load_raw(path) or {})
    drop = set(target_ids)
    data["entries"] = [e for e in data.get("entries") or [] if e.get("target_id") not in drop]
    if not any(data.values()):
        return b""
    return path.name.encode() + b"\n" + json.dumps(data, sort_keys=True, default=str).encode()


# What a scenario found by its ID is hashed without: what it is called, and whether it has been checked.
_NOT_WHAT_IT_CHANGES = {"name", "extends", "checked"}


def _scenario_defs(model_type: str, names: list[str], paths: ProjectPaths, ids: dict[str, str]) -> dict[str, Any]:
    """Each named scenario's definition with every scenario it extends, so a change to a parent ages the
    results of the scenarios built on it. A name no longer saved hashes as None (the result goes stale).
    A scenario the run recorded the ID of is found by it, whatever it is called now."""
    import importlib

    plugin = formalisms.get(model_type)
    store = importlib.import_module(plugin.scenario_store if plugin and plugin.scenario_store
                                    else "latris.operations.sd_scenarios")
    def dump(s: Any) -> dict[str, Any]:
        # Without ``extends`` a scenario dumps exactly as before the field existed, so results recorded
        # earlier keep their fingerprint.
        return s.model_dump(mode="json", exclude={"extends"} if s.extends is None else None)

    saved = store.load(paths).scenarios
    now_called = {s.id: s.name for s in saved}
    out: dict[str, Any] = {}
    for n in sorted(names):
        by_id = ids.get(n)
        if by_id is not None:
            try:
                links = store.chain(now_called[by_id], saved)
            except (KeyError, ValueError):
                out[by_id] = None
                continue
            out[by_id] = [s.model_dump(mode="json", exclude=_NOT_WHAT_IT_CHANGES) for s in links]
            continue
        try:
            links = store.chain(n, saved)
        except ValueError:
            out[n] = None
            continue
        out[n] = dump(links[0]) if len(links) == 1 else [dump(s) for s in links]
    return out


def analysis_identity(run: AnalysisRun) -> tuple[str, str]:
    """What makes two runs the same analysis: the kind and the key, with each scenario the run recorded
    the ID of named by that ID, so a run made after a rename is still a run of the same analysis."""
    ids = _fingerprint_inputs(run).get("scenario_ids") or {}
    key = run.analysis_key
    head, sep, rest = key.partition("|")
    try:
        names = json.loads(rest) if sep else None
    except ValueError:
        names = None
    if isinstance(names, list):
        return run.result_kind or "", head + sep + json.dumps(sorted(ids.get(str(n), str(n)) for n in names))
    for name in sorted(ids, key=len, reverse=True):
        key = key.replace(name, ids[name])
    return run.result_kind or "", key


def _fingerprint_inputs(run: AnalysisRun) -> dict[str, Any]:
    return dict(run.hyperparameters.get("fingerprint_inputs") or {})


def is_stale(run: AnalysisRun, paths: ProjectPaths) -> bool:
    """Out of date: the model has changed since the run, or an input it read is no longer what it read (a
    dataset registered with new bytes, a recipe output run again with a different result, either removed)."""
    if not run.model_fingerprint:
        return True
    if run.input_fingerprints:
        from latris.operations import data_access

        if any(data_access.current_fingerprint(ref, paths) != fingerprint
               for ref, fingerprint in run.input_fingerprints.items()):
            return True
    inputs = _fingerprint_inputs(run)
    model_type = inputs.get("model_type") or KIND_MODEL_TYPE.get(run.result_kind, run.target_view or "")
    current = fingerprint(
        paths, model_type, scenarios=inputs.get("scenarios") or None, uncertainty=bool(inputs.get("uncertainty")),
        fitted=inputs.get("fitted") or None, version=int(inputs.get("version") or 1),
        scenario_ids=inputs.get("scenario_ids") or None,
    )
    return current != run.model_fingerprint


# ── recording ────────────────────────────────────────────────────────


class Computed(Exception):  # noqa: N818 — a result handed back, not an error
    """What an analysis would have recorded, when it was run only to be read (``computing``)."""

    def __init__(self, kind: str, key: str, payload: dict[str, Any]) -> None:
        super().__init__(kind)
        self.kind, self.key, self.payload = kind, key, payload


_COMPUTING: ContextVar[bool] = ContextVar("latris_computing_only", default=False)


@contextmanager
def computing() -> Iterator[None]:
    """Inside, an analysis that reaches ``record_result`` records nothing: it raises ``Computed`` with the
    result it had. How a test re-runs an analysis without adding a result to the record."""
    token = _COMPUTING.set(True)
    try:
        yield
    finally:
        _COMPUTING.reset(token)


def record_result(
    *,
    kind: str,
    key: str,
    payload: dict[str, Any],
    purpose: RunPurpose,
    algorithm: str,
    library_version: str,
    summary: str,
    model_type: str,
    hyperparameters: dict | None = None,
    scenarios: list[str] | None = None,
    uncertainty: bool = False,
    fitted: dict[str, list[str]] | None = None,
    seed: int | None = None,
    input_dataset_ids: list[str] | None = None,
    input_fingerprints: dict[str, str] | None = None,
    metrics: dict | None = None,
    affected_target_ids: list[str] | None = None,
    duration_seconds: float | None = None,
    commit_subject: str | None = None,
    model_fingerprint: str | None = None,
    imported: bool = False,
    checked: Check | None = None,
    root: Path | None = None,
) -> tuple[str, AnalysisRun]:
    """Write ``payload`` to ``analysis/outputs/<run_id>.json``, log the run, commit both.

    ``fitted`` (parameter attribute → target ids, e.g. ``{"constant": [...]}``) names the values an estimate
    fits, which its fingerprint leaves out (see :func:`fingerprint`). ``model_fingerprint`` records the
    fingerprint of an earlier state of the model instead of the current one: a result computed elsewhere from
    that state (an external estimate answering a brief) is then out of date if the model has changed since.
    ``imported`` says the result was computed elsewhere, and ``checked`` carries a person's check of it.
    ``input_fingerprints`` says what each input was when it was read; a payload whose ``dataset`` is what the
    loader described (``data_access.Loaded.described``) gives it, so the result goes out of date when that
    input changes (:func:`is_stale`). Returns (commit_sha, run).
    """
    paths = require_project(root)
    if not imported and kind == base_kind(model_type):  # it says where it stands against each threshold
        from latris.operations.threshold_base import attach_base

        summary = attach_base(payload, model_type, paths, summary)
    if _COMPUTING.get():
        raise Computed(kind, key, payload)
    read = payload.get("dataset")
    if input_fingerprints is None and isinstance(read, dict) and read.get("fingerprint") and read.get("id"):
        # What the loader said it read, unless the caller says what was read here (a carried result: nothing).
        input_dataset_ids = input_dataset_ids or [str(read["id"])]
        input_fingerprints = {str(read["id"]): str(read["fingerprint"])}
    run_id = new_id("analysis-run")
    paths.analysis_outputs_dir.mkdir(parents=True, exist_ok=True)
    artifact = paths.analysis_outputs_dir / f"{run_id}.json"
    artifact.write_text(json.dumps({"kind": kind, "result": payload}, indent=1, default=str), encoding="utf-8")
    rel = artifact.relative_to(paths.root).as_posix()
    inputs: dict[str, Any] = {"model_type": model_type, "scenarios": sorted(scenarios or []),
                              "uncertainty": uncertainty, "version": FINGERPRINT_VERSION}
    from latris.operations.scenarios import ids_of

    scenario_ids = ids_of(model_type, inputs["scenarios"], paths)
    if scenario_ids:
        inputs["scenario_ids"] = scenario_ids
    if fitted:
        fitted = {a: sorted(set(ids)) for a, ids in sorted(fitted.items()) if ids}
        inputs["fitted"] = fitted
    run, _ = record_run(
        run_id=run_id,
        purpose=purpose,
        algorithm=algorithm,
        library_version=library_version,
        hyperparameters={**(hyperparameters or {}), "fingerprint_inputs": inputs},
        seed=seed,
        input_dataset_ids=input_dataset_ids,
        input_fingerprints=input_fingerprints,
        target_view=model_type,
        output_summary=summary,
        output_artifacts=[rel],
        metrics=metrics,
        affected_target_ids=affected_target_ids,
        duration_seconds=duration_seconds,
        result_kind=kind,
        analysis_key=key,
        model_fingerprint=model_fingerprint or fingerprint(paths, model_type, scenarios=scenarios,
                                                           uncertainty=uncertainty, fitted=fitted,
                                                           scenario_ids=scenario_ids),
        imported=imported,
        checked=checked,
        commit=False,
        root=paths.root,
    )
    sha = auto_commit(
        paths.root,
        subject=commit_subject or f"Analysis: {kind} ({algorithm})",
        body=f"run: {run.id}\nartifact: {rel}\n{summary}"[:2000],
        paths=[artifact, paths.analysis_runs_jsonl],
    )
    return sha, run


def load_payload(run: AnalysisRun, *, root: Path | None = None) -> dict[str, Any] | None:
    """The result an artifact holds, or ``None`` if it's missing or unreadable."""
    paths = require_project(root)
    for rel in run.output_artifacts:
        path = paths.root / rel
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data.get("result", data) if isinstance(data, dict) else None
    return None


# ── selection ────────────────────────────────────────────────────────


def _selection(paths: ProjectPaths) -> ReportSelection:
    p = paths.analysis_report_yaml
    return load_model_or_default(ReportSelection, p)


@dataclass(frozen=True)
class ReportResult:
    run: AnalysisRun
    payload: dict[str, Any]
    stale: bool


def _scope(run: AnalysisRun) -> frozenset[str]:
    """The scenarios a simulation compared, each by its ID where the run recorded one (so a renamed
    scenario is the same scenario): a JSON list since 0.9.1, comma-separated before."""
    rest = analysis_identity(run)[1].split("|", 1)[-1]
    try:
        names = json.loads(rest)
        if isinstance(names, list):
            return frozenset(str(n) for n in names)
    except ValueError:
        pass
    return frozenset(s for s in rest.split(",") if s)


def report_results(
    *,
    model_types: list[str] | None = None,
    include_hidden: bool = False,
    root: Path | None = None,
) -> list[ReportResult]:
    """The results reports show: the latest run of each analysis, oldest kind first.

    A simulation whose scenarios are all covered by a later simulation is
    superseded by it. Hidden runs are left out unless ``include_hidden``.
    """
    paths = require_project(root)
    hidden = set(_selection(paths).hidden)
    latest: dict[tuple[str, str], AnalysisRun] = {}
    for run in iter_runs(root=paths.root):
        if not run.result_kind or run.result_kind not in KIND_ORDER:
            continue
        if model_types is not None and KIND_MODEL_TYPE[run.result_kind] not in model_types:
            continue
        if run.id in hidden and not include_hidden:
            continue
        latest[analysis_identity(run)] = run  # file order is chronological

    runs = list(latest.values())
    # A newer run of a kind that a wider run supersedes (a simulation of the whole model) replaces it.
    from latris.operations import formalisms

    wider = {r.kind for r in formalisms.result_kinds() if r.superseded_by_wider}
    runs = [
        r for r in runs
        if r.result_kind not in wider
        or not any(o is not r and o.result_kind == r.result_kind and o.id > r.id and _scope(r) <= _scope(o)
                   for o in runs)
    ]
    out: list[ReportResult] = []
    for kind in KIND_ORDER:
        of_kind = sorted((r for r in runs if r.result_kind == kind), key=lambda r: r.id, reverse=True)
        for run in of_kind[: REPORT_LIMIT.get(kind, _DEFAULT_LIMIT)]:
            payload = load_payload(run, root=paths.root)
            if payload is None:
                continue
            out.append(ReportResult(run=run, payload=payload, stale=is_stale(run, paths)))
    return out


def list_results(*, root: Path | None = None) -> list[tuple[AnalysisRun, bool, bool]]:
    """Every recorded result, newest first, as (run, hidden, stale)."""
    paths = require_project(root)
    hidden = set(_selection(paths).hidden)
    runs = [r for r in iter_runs(root=paths.root) if r.result_kind]
    runs.reverse()
    return [(r, r.id in hidden, is_stale(r, paths)) for r in runs]


def _find(run_ref: str, paths: ProjectPaths) -> AnalysisRun:
    runs = [r for r in iter_runs(root=paths.root) if r.result_kind]
    exact = [r for r in runs if r.id == run_ref]
    matches = exact or [r for r in runs if r.id.startswith(run_ref) or r.id.split("_", 1)[-1].startswith(run_ref)]
    if not matches:
        raise NotFoundError(f"no recorded result {run_ref!r}; see `latris results list`")
    if len(matches) > 1:
        raise ValueError(f"{run_ref!r} matches {len(matches)} results; give more of the id")
    return matches[0]


def get_result(run_ref: str, *, root: Path | None = None) -> tuple[AnalysisRun, dict[str, Any] | None]:
    paths = require_project(root)
    run = _find(run_ref, paths)
    return run, load_payload(run, root=paths.root)


def set_hidden(run_ref: str, hidden: bool, *, root: Path | None = None) -> tuple[AnalysisRun, str | None]:
    """Hide a result from reports (or show it again). Returns (run, commit_sha or None if unchanged)."""
    paths = require_project(root)
    run = _find(run_ref, paths)
    sel = _selection(paths)
    ids = [i for i in sel.hidden if i != run.id] + ([run.id] if hidden else [])
    if ids == sel.hidden:
        return run, None
    paths.analysis_dir.mkdir(parents=True, exist_ok=True)
    dump_model(ReportSelection(hidden=ids), paths.analysis_report_yaml)
    sha = auto_commit(
        paths.root,
        subject=f"{'Hide' if hidden else 'Show'} result in reports: {run.result_kind}",
        body=f"run: {run.id}\n{run.output_summary}"[:2000],
        paths=[paths.analysis_report_yaml],
    )
    return run, sha
