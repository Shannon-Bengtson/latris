"""Replications: textbook models rebuilt in Latris, checked against the numbers they are known to give.

Each lives in ``latris/replications/<id>/`` (``spec.json`` + ``replication.yaml``, schema in
``schema/replication.py``) and ships in the wheel, so anyone can rebuild one and see for themselves that
Latris reproduces the original. ``check_replication`` builds the model into a fresh project, runs the
spec's analyses exactly as a person would, and compares each check's measure with its expected value.

Builds commit to git, so a git identity must be configured (globally or by environment variables).
"""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import math
import os
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from latris.operations.errors import NotFoundError
from latris.repo.layout import replication_cache_dir
from latris.repo.yaml_io import load_model
from latris.schema.replication import (
    BnProbability,
    Centrality,
    DagAdjustmentSets,
    DagAdjustmentValid,
    DagDSeparated,
    EffectSign,
    ExternalData,
    LoopCount,
    Replication,
    ReplicationCheck,
    ResultValue,
    SdCycleMean,
    SdPeak,
    SdValue,
    SdValueAtPeak,
)

REPLICATIONS_DIR = Path(__file__).resolve().parent.parent / "replications"


@dataclass
class CheckOutcome:
    id: str
    claim: str
    expected: Any
    actual: Any
    passed: bool
    basis: str
    where: str
    checked: str  # who compared the expected value with the original: no | ai | person


@dataclass
class ReplicationReport:
    id: str
    title: str
    model_type: str
    source: str
    passed: bool
    outcomes: list[CheckOutcome] = field(default_factory=list)
    root: str | None = None  # where the model was built, when it was kept
    unavailable: str | None = None  # why it couldn't be checked: data it fetches couldn't be fetched


@dataclass(frozen=True)
class LinkSourcing:
    """How well one library model's links are sourced, counted from its spec (no build)."""

    id: str
    links: int
    cited: int  # links citing at least one source
    quote_checked: int  # links with a citation whose check quotes the source as supporting it
    person_checked: int  # links a person has checked (the link's ``checked``)


def link_sourcing(rep_id: str) -> LinkSourcing:
    """Count ``rep_id``'s links, how many cite a source, how many of those have a quoted check, and how many
    a person has checked.

    A citation's check in a spec (``SpecCheck``) says what the quote shows, not who made it; a person's check
    of a link is its ``checked``. So a quote check counts as a person's only on a link a person checked.
    The counts are of the spec as shipped: a build re-checks each quote against the source's text and keeps
    a check only when a person builds it (``operations/build.py``).
    """
    from latris.operations.build import load_spec
    from latris.schema.build_spec import SpecCitation

    spec = load_spec(spec_path(rep_id).read_text(encoding="utf-8"))

    def quoted(item: str | SpecCitation) -> bool:
        return (isinstance(item, SpecCitation) and item.check is not None and item.check.verdict == "supports"
                and bool((item.check.quote or "").strip()))

    return LinkSourcing(
        id=rep_id,
        links=len(spec.links),
        cited=sum(1 for link in spec.links if link.sources),
        quote_checked=sum(1 for link in spec.links if any(quoted(c) for c in link.sources)),
        person_checked=sum(1 for link in spec.links if link.checked is not None),
    )


SOURCING_START = "<!-- link-sourcing:start (generated: python scripts/gen_link_sourcing.py) -->"
SOURCING_END = "<!-- link-sourcing:end -->"


def link_sourcing_markdown() -> str:
    """The library models' link counts as a Markdown table, for REPLICATIONS.md (``scripts/gen_link_sourcing.py``)."""
    rows = [link_sourcing(r.id) for r in list_replications()]
    lines = ["| Replication | Links | Cite a source | Quote checked | Checked by a person |", "|---|---|---|---|---|"]
    lines += [f"| `{c.id}` | {c.links} | {c.cited} | {c.quote_checked} | {c.person_checked} |" for c in rows]
    total = [sum(getattr(c, f) for c in rows) for f in ("links", "cited", "quote_checked", "person_checked")]
    lines.append("| **All** | " + " | ".join(str(t) for t in total) + " |")
    return "\n".join(lines) + "\n"


class ExternalDataError(ValueError):
    """A dataset a replication fetches couldn't be fetched or doesn't match its checksum."""


def list_replications() -> list[Replication]:
    """Every replication that ships with Latris, in id order."""
    return [
        load_model(Replication, d / "replication.yaml")
        for d in sorted(REPLICATIONS_DIR.iterdir())
        if (d / "replication.yaml").is_file()
    ]


def get_replication(rep_id: str) -> Replication:
    """One replication, reading only its own file; ``NotFoundError`` if Latris ships no such replication."""
    known = sorted(d.name for d in REPLICATIONS_DIR.iterdir() if (d / "replication.yaml").is_file())
    if rep_id not in known:
        raise NotFoundError(f"no replication {rep_id!r}; known: {', '.join(known)}")
    return load_model(Replication, REPLICATIONS_DIR / rep_id / "replication.yaml")


def spec_path(rep_id: str) -> Path:
    get_replication(rep_id)
    return REPLICATIONS_DIR / rep_id / "spec.json"


def data_files(rep_id: str) -> list[Path]:
    """The datasets a replication ships (``data/*.csv``, or ``*.csv.gz`` for a large one), in name order."""
    folder = REPLICATIONS_DIR / rep_id / "data"
    return sorted([*folder.glob("*.csv"), *folder.glob("*.csv.gz")])


def fetch_external(rep_id: str, *, download: Any = None) -> list[Path]:
    """The datasets a replication reads but doesn't ship (``external_data``), as CSV files in the cache:
    each fetched the first time, checked against its checksum and converted. ``download`` (url → bytes)
    replaces the HTTP fetch, for tests. Raises ExternalDataError, saying where to put the file by hand, when
    one can't be fetched or doesn't match."""
    rep = get_replication(rep_id)
    out = []
    for ext in rep.external_data:
        target = replication_cache_dir(rep_id) / f"{ext.name}.csv"
        if not target.is_file():
            raw = _download(ext, download)
            _save_csv(ext, raw, target)
        out.append(target)
    return out


# How a fetch of external data is tried: up to ``TRIES`` times when it fails in a way that passes (a busy or
# failing server, a timeout, a dropped connection), waiting ``FIRST_WAIT`` seconds after the first failure and
# twice as long after each one since. A failure that won't pass (404, a wrong checksum) is final at once.
TRIES = 4
FIRST_WAIT = 2.0


def _sleep(seconds: float) -> None:
    """Wait between tries (a test replaces it, so no test waits in real time)."""
    import time

    time.sleep(seconds)


def _passes(exc: BaseException) -> bool:
    """Whether a failed fetch may succeed if tried again: an answer of 5xx or 429, a timeout, or a connection
    refused, reset or dropped. Anything else (404 and the other answers, a URL that can't be fetched) won't."""
    try:
        import httpx
    except ImportError:  # pragma: no cover - httpx comes with Latris
        httpx = None  # type: ignore[assignment]
    if httpx is not None:
        if isinstance(exc, httpx.HTTPStatusError):
            code = exc.response.status_code
            return code >= 500 or code == 429
        if isinstance(exc, httpx.TimeoutException | httpx.NetworkError | httpx.RemoteProtocolError):
            return True
    return isinstance(exc, TimeoutError | ConnectionError)


def _fetch(ext: ExternalData, download: Any) -> bytes:
    if download is not None:
        return download(ext.url)  # type: ignore[no-any-return]
    import httpx

    resp = httpx.get(ext.url, follow_redirects=True, timeout=60)
    resp.raise_for_status()
    return resp.content


def _download(ext: ExternalData, download: Any) -> bytes:
    """*ext*'s bytes, fetched (through *download*, url → bytes, when given), tried again when the failure is
    one that passes (``_passes``), and checked against its checksum."""
    wait = FIRST_WAIT
    for attempt in range(1, TRIES + 1):
        try:
            raw = _fetch(ext, download)
            break
        except Exception as e:  # noqa: BLE001 — any failure to fetch reads the same to the person
            if attempt < TRIES and _passes(e):
                _sleep(wait)
                wait *= 2
                continue
            tried = f"; tried {attempt} times" if attempt > 1 else ""
            raise ExternalDataError(f"couldn't fetch {ext.name} from {ext.url} ({e}{tried}); it isn't shipped "
                                    f"with Latris ({ext.licence})") from e
    digest = hashlib.sha256(raw).hexdigest()
    if digest != ext.sha256:
        raise ExternalDataError(f"{ext.url} has changed: its SHA-256 is {digest}, not {ext.sha256}, so the "
                                "replication's expected values may no longer apply")
    return raw


def _save_csv(ext: ExternalData, raw: bytes, target: Path) -> None:
    import io

    import pandas as pd

    from latris.operations._rdata import read_rda

    if ext.format == "rda":
        frames = read_rda(raw)
        name = ext.object or (next(iter(frames)) if len(frames) == 1 else None)
        if name not in frames:
            raise ExternalDataError(f"{ext.url} holds {', '.join(frames) or 'no data frame'}; say which with "
                                    "object")
        df = frames[name]
    else:
        df = pd.read_csv(io.BytesIO(raw))
    if ext.columns:
        df = df[ext.columns]
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    df.to_csv(tmp, index=False, float_format="%.17g")
    tmp.replace(target)


def dataset_names(rep: str | Replication) -> list[str]:
    """The datasets a replication's analyses read, shipped or fetched, as file names (no fetching)."""
    rep = get_replication(rep) if isinstance(rep, str) else rep
    shipped = [p.name for p in data_files(rep.id)]
    return sorted([*shipped, *(f"{e.name}.csv" for e in rep.external_data)])


def _dataset_name(path: Path) -> str:
    return path.name.removesuffix(".gz").removesuffix(".csv")


def build_replication(rep_id: str, root: Path) -> list[str]:
    """Build replication ``rep_id`` as a new project at ``root`` and run its analyses.

    Returns the run ids of the analyses, in the spec's order. Raises ValueError if any part of the spec
    couldn't be applied or any analysis didn't run, so a broken replication fails loudly rather than
    checking the wrong result.

    The citations are recorded as attached by an AI and the spec's values as unverified, as when a library
    model starts a project: nobody has read the sources, or checked the values, for this project.
    """
    from latris.operations.init import init_project

    rep = get_replication(rep_id)
    init_project(root, statement=rep.question, name=rep.id)
    return apply_replication(rep_id, root, verified_by="ai")


@contextlib.contextmanager
def _recorded_as(verified_by: Literal["human", "ai"]) -> Iterator[None]:
    """While an "ai" build runs, everything it creates defaults to ``ai-proposed``: nobody typed it in.

    The operations stamp ``default_origin()`` on what they create, which reads ``LATRIS_DEFAULT_ORIGIN``; a
    person's own setting is put back afterwards. A "human" build leaves the default alone.
    """
    from latris.schema.common import DEFAULT_ORIGIN_ENV

    if verified_by != "ai":
        yield
        return
    before = os.environ.get(DEFAULT_ORIGIN_ENV)
    os.environ[DEFAULT_ORIGIN_ENV] = "ai-proposed"
    try:
        yield
    finally:
        if before is None:
            os.environ.pop(DEFAULT_ORIGIN_ENV, None)
        else:
            os.environ[DEFAULT_ORIGIN_ENV] = before


def apply_replication(rep_id: str, root: Path, *, verified_by: Literal["human", "ai"],
                      as_import: bool = False) -> list[str]:
    """Build replication ``rep_id`` into the project at ``root`` (which must hold no model yet) and run its
    analyses; returns their run ids, in the spec's order. ``verified_by``: who the spec's citations are
    recorded as attached by; "human" also lets values the spec marks verified count as a person's."""
    from latris.operations.build import build_from_spec, load_spec
    from latris.operations.datasets import add_dataset
    from latris.operations.project import update_selected_models

    rep = get_replication(rep_id)
    spec = load_spec(spec_path(rep_id).read_text(encoding="utf-8"))
    update_selected_models([rep.model_type], root=root)
    # The published data an analysis reads, registered under its file name (its bytes to the store): shipped
    # with Latris's library, or fetched from where it is published and cached.
    shipped = [(data, f"Latris library: {rep_id}/{data.name}") for data in data_files(rep_id)]
    fetched = [(data, ext.url) for data, ext in zip(fetch_external(rep_id), rep.external_data, strict=True)]
    for data, came_from in [*shipped, *fetched]:
        if data.suffix == ".gz":
            with tempfile.TemporaryDirectory() as tmp:
                plain = Path(tmp) / f"{_dataset_name(data)}.csv"
                plain.write_bytes(gzip.decompress(data.read_bytes()))
                add_dataset(plain, name=_dataset_name(data), location=came_from, root=root)
        else:
            add_dataset(data, name=_dataset_name(data), location=came_from, root=root)
    with _recorded_as(verified_by):
        built = build_from_spec(spec, verified_by=verified_by, checks_from=f"{rep.title} (library)" if as_import
                                else None, import_kind="library", library_id=rep.id, root=root)
    if built.notes:
        raise ValueError(f"replication {rep_id!r}: " + "; ".join(built.notes))
    if len(built.analyses) != len(spec.analyses):
        raise ValueError(f"replication {rep_id!r}: {len(spec.analyses) - len(built.analyses)} analyses didn't run")
    return built.analyses


def measure_checks(rep_id: str, root: Path, runs: list[str]) -> list[CheckOutcome]:
    """Each check of ``rep_id`` read from the project built at ``root``, whose analyses ran as ``runs``."""
    rep = get_replication(rep_id)
    reader = _Reader(root, runs, rep.model_type)
    return [_outcome(c, reader) for c in rep.checks]


def check_replication(rep_id: str, *, root: Path | None = None) -> ReplicationReport:
    """Build ``rep_id`` and compare every check with its expected value.

    ``root``: where to build it (a new or empty folder), kept afterwards; by default a temporary folder,
    removed once the checks have run.
    """
    rep = get_replication(rep_id)
    try:
        fetch_external(rep_id)
    except ExternalDataError as e:
        return ReplicationReport(id=rep.id, title=rep.title, model_type=rep.model_type, source=rep.source.citation,
                                 passed=False, unavailable=str(e))
    if root is not None:
        return _check(rep, root, keep=True)
    with tempfile.TemporaryDirectory(prefix=f"latris-replication-{rep_id}-") as tmp:
        return _check(rep, Path(tmp) / rep_id, keep=False)


def _check(rep: Replication, root: Path, *, keep: bool) -> ReplicationReport:
    outcomes = measure_checks(rep.id, root, build_replication(rep.id, root))
    return ReplicationReport(
        id=rep.id,
        title=rep.title,
        model_type=rep.model_type,
        source=rep.source.citation,
        passed=all(o.passed for o in outcomes),
        outcomes=outcomes,
        root=str(root) if keep else None,
    )


def _outcome(check: ReplicationCheck, reader: _Reader) -> CheckOutcome:
    actual = reader.measure(check)
    return CheckOutcome(
        id=check.id,
        claim=check.claim,
        expected=check.expected,
        actual=actual,
        passed=_agrees(check, actual),
        basis=check.basis,
        where=check.where,
        checked=check.checked,
    )


def _agrees(check: ReplicationCheck, actual: Any) -> bool:
    expected = check.expected
    if isinstance(expected, bool) or isinstance(actual, bool):
        return actual is expected
    if isinstance(expected, list):
        if isinstance(actual, list) and all(isinstance(a, str) for a in actual):
            actual = [actual]  # a plain list of names is one set
        if not isinstance(actual, list) or not all(isinstance(a, list) for a in actual):
            return False
        return sorted(sorted(e) for e in expected) == sorted(sorted(a) for a in actual)
    if isinstance(expected, str):
        return actual == expected
    if not isinstance(actual, (int, float)) or math.isnan(actual):
        return False
    return abs(actual - expected) <= max(check.abs_tol, check.rel_tol * abs(expected))


class _Reader:
    """Reads a measure from the built project: recorded analysis results, or the graph itself."""

    def __init__(self, root: Path, runs: list[str], model_type: str) -> None:
        self.root = root
        self.runs = runs
        self.model_type = model_type  # the replication's: the type its graph measures are read inside
        self._payloads: dict[int, dict[str, Any]] = {}

    def measure(self, check: ReplicationCheck) -> Any:
        m = check.measure
        if isinstance(m, BnProbability):
            p = self._payload(m.analysis)
            return float(p["posteriors"][_node_id(p, m.node)][m.state])
        if isinstance(m, SdValue):
            times, series = self._series(m.analysis, m.variable, m.scenario)
            return _interpolate(times, series, m.time)
        if isinstance(m, SdPeak):
            times, series = self._series(m.analysis, m.variable, m.scenario)
            t_peak, v_peak = _peak(times, series)
            return t_peak if m.kind == "sd_peak_time" else v_peak
        if isinstance(m, SdValueAtPeak):
            times, of = self._series(m.analysis, m.at_peak_of, m.scenario)
            _, series = self._series(m.analysis, m.variable, m.scenario)
            return _interpolate(times, series, _peak(times, of)[0])
        if isinstance(m, ResultValue):
            return _at_path(self._payload(m.analysis), m.path)
        if isinstance(m, SdCycleMean):
            times, of = self._series(m.analysis, m.peaks_of, m.scenario)
            _, integral = self._series(m.analysis, m.integral, m.scenario)
            peaks = _local_peaks(times, of)
            if len(peaks) < 2:
                raise ValueError(f"{m.peaks_of!r} doesn't peak twice in analysis {m.analysis}")
            t1, t2 = peaks[0], peaks[1]
            return (_interpolate(times, integral, t2) - _interpolate(times, integral, t1)) / (t2 - t1)
        if isinstance(m, EffectSign):
            return self._effect_sign(m)
        if isinstance(m, Centrality):
            return self._centrality(m)
        if isinstance(m, DagAdjustmentValid):
            return self._adjustment_valid(m)
        if isinstance(m, DagAdjustmentSets):
            return self._adjustment_sets(m)
        if isinstance(m, DagDSeparated):
            return self._d_separated(m)
        if isinstance(m, LoopCount):
            return self._loop_count(m)
        raise AssertionError(f"unhandled measure {m!r}")  # pragma: no cover — the union is closed

    def _payload(self, index: int) -> dict[str, Any]:
        from latris.operations.analysis_results import get_result

        if index >= len(self.runs):
            raise ValueError(f"check reads analysis {index}, but the spec has {len(self.runs)}")
        if index not in self._payloads:
            _, payload = get_result(self.runs[index], root=self.root)
            if payload is None:
                raise ValueError(f"analysis {index} recorded no result")
            self._payloads[index] = payload
        return self._payloads[index]

    def _series(self, index: int, variable: str, scenario: str) -> tuple[list[float], list[float]]:
        p = self._payload(index)
        runs = [s for s in p["scenarios"] if s["name"] == scenario]
        if not runs:
            raise ValueError(f"analysis {index} has no scenario {scenario!r}")
        return p["times"], runs[0]["series"][_node_id(p, variable)]

    def _graph(self) -> tuple[dict[str, str], list[Any]]:
        """Factor labels by id, and the causal links (the subgraph DAG analysis works on), as the
        replication's model type reads them."""
        from latris.operations.graph_analysis import causal_edges
        from latris.operations.membership import as_read
        from latris.repo.project import require_project

        substrate = as_read(require_project(self.root), self.model_type)
        return {e.id: e.label for e in substrate.entities}, causal_edges(substrate.edges)

    def _ids(self, labels: dict[str, str], *names: str) -> list[str]:
        by_label = {label.casefold(): node_id for node_id, label in labels.items()}
        missing = [n for n in names if n.casefold() not in by_label]
        if missing:
            raise ValueError(f"no factor {missing[0]!r} in the model")
        return [by_label[n.casefold()] for n in names]

    def _adjustment_valid(self, m: DagAdjustmentValid) -> bool:
        from latris.operations import graph_analysis as ga

        labels, edges = self._graph()
        exposure, outcome, *adjust = self._ids(labels, m.exposure, m.outcome, *m.adjust_for)
        # The back-door criterion (Pearl 2009, def. 3.3.1): no member descends from the exposure, and the set
        # blocks every path into the exposure, tested as d-separation once the exposure's own links are cut.
        descendants: set[str] = set()
        frontier = [exposure]
        while frontier:
            n = frontier.pop()
            for e in edges:
                if e.from_id == n and e.to_id not in descendants:
                    descendants.add(e.to_id)
                    frontier.append(e.to_id)
        if descendants & set(adjust):
            return False
        cut = [e for e in edges if e.from_id != exposure]
        return bool(ga.d_separation(cut, {exposure}, {outcome}, set(adjust)))

    def _d_separated(self, m: DagDSeparated) -> bool:
        from latris.operations import graph_analysis as ga

        labels, edges = self._graph()
        x = self._ids(labels, *m.x)
        y = self._ids(labels, *m.y)
        z = self._ids(labels, *m.given)
        return bool(ga.d_separation(edges, set(x), set(y), set(z)))

    def _loop_count(self, m: LoopCount) -> float:
        from latris.operations import graph_analysis as ga
        from latris.operations.analysis import analyse_loops
        from latris.repo.project import require_project
        from latris.schema import Substrate

        loops = [loop for loop in analyse_loops(root=self.root, model_type=self.model_type)
                 if loop.classification == m.polarity]
        if m.component_of is not None:
            substrate = load_model(Substrate, require_project(self.root).conceptual_yaml)
            labels = {e.id: e.label for e in substrate.entities}
            [anchor] = self._ids(labels, m.component_of)
            component = next(
                c for c in ga.weakly_connected_components(list(labels), substrate.edges) if anchor in c
            )
            loops = [loop for loop in loops if set(loop.node_ids) <= component]
        return float(len(loops))

    def _effect_sign(self, m: EffectSign) -> str:
        from latris.operations.analysis import analyse_propagation

        labels, _ = self._graph()
        source, target = self._ids(labels, m.source, m.target)
        effects = {e.entity_id: e.effect
                   for e in analyse_propagation(source, root=self.root, model_type=self.model_type)}
        if target not in effects:
            raise ValueError(f"{m.target!r} isn't reached from {m.source!r}")
        return str(effects[target])

    def _centrality(self, m: Centrality) -> float:
        labels, edges = self._graph()
        [node] = self._ids(labels, m.node)
        return float(sum(e.from_id == node for e in edges) + sum(e.to_id == node for e in edges))

    def _adjustment_sets(self, m: DagAdjustmentSets) -> list[list[str]]:
        from latris.operations import graph_analysis as ga

        labels, edges = self._graph()
        exposure, outcome = self._ids(labels, m.exposure, m.outcome)
        return sorted(sorted(labels[z] for z in s) for s in ga.adjustment_sets(exposure, outcome, edges))


def _at_path(payload: Any, path: str) -> Any:
    """The value at ``path`` in a recorded result (see ``ResultValue``); a number comes back as a float."""
    import re

    value = payload
    steps = path.split(".")
    for i, step in enumerate(steps):
        if step.endswith("[*]"):  # every item of a list: the rest of the path read from each
            key = step[:-3]
            if not isinstance(value, dict) or not isinstance(value.get(key), list):
                raise ValueError(f"the result has no list {key!r} at {path!r}")
            rest = ".".join(steps[i + 1 :])
            return [_at_path(item, rest) if rest else item for item in value[key]]
        if step.startswith("@"):  # a factor by label, where the result keys it by id
            key = _node_id(payload, step[1:])
            if not isinstance(value, dict) or key not in value:
                raise ValueError(f"the result has nothing for {step[1:]!r} at {path!r}")
            value = value[key]
            continue
        if step.isdigit() and isinstance(value, list):  # a list index
            if int(step) >= len(value):
                raise ValueError(f"index {step} is past the end at {path!r}")
            value = value[int(step)]
            continue
        m = re.fullmatch(r"([^\[\]]+)(?:\[([^=\]]+)=([^\]]*)\])?", step)
        if m is None:
            raise ValueError(f"can't read path step {step!r}")
        key, field, wanted = m.groups()
        if not isinstance(value, dict) or key not in value:
            raise ValueError(f"the result has no {key!r} at {path!r}")
        value = value[key]
        if field is not None:
            matches = [item for item in value if isinstance(item, dict) and _field_key(item, field) == wanted]
            if len(matches) != 1:
                raise ValueError(f"{len(matches)} items with {field} = {wanted!r} at {path!r}")
            value = matches[0]
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return value


def _field_key(item: dict[str, Any], field: str) -> str:
    """How a ``[field=value]`` filter reads an item: a list field as its items, sorted and joined with ``&``."""
    v = item.get(field)
    return "&".join(sorted(map(str, v))) if isinstance(v, list) else str(v)


def _node_id(payload: dict[str, Any], label: str) -> str:
    for node_id, name in payload.get("labels", {}).items():
        if name.casefold() == label.casefold():
            return str(node_id)
    raise ValueError(f"no factor {label!r} in the result")


def _quadratic(ts: list[float], vs: list[float], t: float) -> float:
    """The parabola through three points, at ``t`` (Lagrange form)."""
    (t0, t1, t2), (v0, v1, v2) = ts, vs
    return float(
        v0 * (t - t1) * (t - t2) / ((t0 - t1) * (t0 - t2))
        + v1 * (t - t0) * (t - t2) / ((t1 - t0) * (t1 - t2))
        + v2 * (t - t0) * (t - t1) / ((t2 - t0) * (t2 - t1))
    )


def _interpolate(times: list[float], series: list[float], t: float) -> float:
    """``series`` at ``t``, by the parabola through the three nearest saved points (a recorded run keeps a
    thinned series, so a straight line between points would add error the simulation doesn't have)."""
    if not times[0] <= t <= times[-1]:
        raise ValueError(f"time {t} is outside the run ({times[0]}–{times[-1]})")
    if len(times) == 1:
        return float(series[0])
    if len(times) == 2:
        return float(series[0] + (t - times[0]) / (times[1] - times[0]) * (series[1] - series[0]))
    i = min(range(len(times)), key=lambda k: abs(times[k] - t))
    i = min(max(i, 1), len(times) - 2)
    return _quadratic(times[i - 1 : i + 2], series[i - 1 : i + 2], t)


def _local_peaks(times: list[float], series: list[float]) -> list[float]:
    """The times of a series' interior local maxima, each refined by the parabola through it and its neighbours."""
    out: list[float] = []
    for i in range(1, len(series) - 1):
        if series[i - 1] < series[i] >= series[i + 1]:
            t, _ = _peak(times[i - 1 : i + 2], series[i - 1 : i + 2])
            out.append(t)
    return out


def _peak(times: list[float], series: list[float]) -> tuple[float, float]:
    """(time, value) of a series' maximum: the vertex of the parabola through the highest saved point and its
    neighbours, so the answer doesn't depend on where the saved points happen to fall."""
    i = max(range(len(series)), key=series.__getitem__)
    if i == 0 or i == len(series) - 1:
        return float(times[i]), float(series[i])
    (t0, t1, t2), (v0, v1, v2) = times[i - 1 : i + 2], series[i - 1 : i + 2]
    denom = (t0 - t1) * (t0 - t2) * (t1 - t2)
    a = (t2 * (v1 - v0) + t1 * (v0 - v2) + t0 * (v2 - v1)) / denom
    b = (t2 * t2 * (v0 - v1) + t1 * t1 * (v2 - v0) + t0 * t0 * (v1 - v2)) / denom
    if a >= 0:
        return float(times[i]), float(series[i])
    t_peak = -b / (2 * a)
    return t_peak, _quadratic([t0, t1, t2], [v0, v1, v2], t_peak)
