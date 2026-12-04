"""Verification tests: does the model compute what was specified?

These need no criterion from a person, so Latris adds them itself, for every model type that declares the
check (``Formalism.verification``), the first time the tests are run (``model_tests.run_tests``). Most are
one computation with two readers: the type's own structure check refuses a run over a unit mismatch, and
the Test stage reports the same check as a test the model passed or failed.

- ``units``: every equation is dimensionally consistent.
- ``conservation``: what must be conserved is (probabilities sum to one, a stock declared non-negative
  stays so).
- ``step-size``: halving the time step leaves the result within a tolerance.
- ``reproduces``: re-running each recorded result gives the recorded numbers. Every model type with
  recorded results has it, so it is declared here and not by each type.
- ``convergence``: a sampled result is stable: run again with another seed, and with twice the samples,
  each mean and interval end it reports stays within 5% of that interval's width. Declared here too.
"""

from __future__ import annotations

from latris.operations import formalisms
from latris.operations.test_kinds import Kind, Measured, register
from latris.repo.layout import ProjectPaths
from latris.schema.model_tests import ModelTest

STEP = "test.verification"
_SHOWN = 3  # how many of a failed check's problems the outcome names; the type's own check lists them all


def declared(model_type: str, name: str) -> formalisms.Verification | None:
    """The check of this name a model type has: one it declares, or one every type has."""
    plugin = formalisms.get(model_type)
    if plugin is None:
        return None
    if name == REPRODUCES_NAME and formalisms.results_of(model_type):
        return formalisms.Verification(run=lambda paths: _reproduces(model_type, paths),
                                       applies=lambda paths: bool(_recorded(model_type, paths)))
    if name == CONVERGENCE_NAME and formalisms.results_of(model_type):
        return formalisms.Verification(run=lambda paths: _converges(model_type, paths),
                                       applies=lambda paths: bool(_sampled(model_type, paths)))
    return plugin.verification.get(name)


_declared = declared
REPRODUCES_NAME = "reproduces"
_TIMINGS = ("seconds", "duration_seconds", "elapsed_seconds")  # how long a run took is not part of its result


def _recorded(model_type: str, paths: ProjectPaths) -> list:
    """The results of this model type the report shows that can be run again here: current, and computed
    in this project."""
    from latris.operations.analysis_results import report_results

    return sorted((r for r in report_results(root=paths.root)
                   if not r.stale and r.run.origin != "imported" and r.run.target_view == model_type
                   and formalisms.result_kind(r.run.result_kind or "") is not None), key=lambda r: r.run.id)


def _differences(was: object, now: object, where: str = "") -> list[str]:
    """Where two results differ, numbers compared to nine significant figures."""
    import math

    if isinstance(was, dict) and isinstance(now, dict):
        out: list[str] = []
        for k in sorted(set(was) | set(now)):
            if k in _TIMINGS:
                continue
            here = f"{where}.{k}" if where else str(k)
            out += [f"{here} is only in one of them"] if k not in was or k not in now else _differences(
                was[k], now[k], here)
        return out
    if isinstance(was, list) and isinstance(now, list):
        if len(was) != len(now):
            return [f"{where} has {len(now)} entries, not {len(was)}"]
        return [d for i, (a, b) in enumerate(zip(was, now, strict=True)) for d in _differences(a, b, f"{where}[{i}]")]
    if isinstance(was, int | float) and isinstance(now, int | float) and not isinstance(was, bool):
        same = math.isclose(was, now, rel_tol=1e-9, abs_tol=1e-12) or (math.isnan(was) and math.isnan(now))
        return [] if same else [f"{where} was {was:.9g} and is now {now:.9g}"]
    return [] if was == now else [f"{where} was {was!r} and is now {now!r}"]


def _reproduces(model_type: str, paths: ProjectPaths) -> tuple[str, str]:
    import json

    from latris.operations.analysis_replay import compute

    recorded = _recorded(model_type, paths)
    if not recorded:
        raise ValueError("no current result of this model is recorded to run again")
    differ, unable = [], []
    for r in recorded:
        kind = formalisms.result_kind(r.run.result_kind)[1]  # type: ignore[index]
        try:
            _, payload = compute(_definition(r)[1], root=paths.root)
        except (ValueError, RuntimeError, LookupError) as exc:
            unable.append(f"{kind.title} ({exc})")
            continue
        found = _differences(json.loads(json.dumps(r.payload, default=str)),
                             json.loads(json.dumps(payload, default=str)))
        if found:
            n = len(found)
            differ.append(f"{kind.title}: {n} value{'s' if n != 1 else ''} came out different ({found[0]})")
    n = len(recorded)
    if differ:
        return "failed", "; ".join(differ[:_SHOWN]) + (f" (and {len(differ) - _SHOWN} more)" if len(differ) > _SHOWN
                                                        else "") + "."
    if unable:
        raise ValueError("could not run again: " + "; ".join(unable[:_SHOWN]))
    return "passed", (f"The {n} recorded result{'s' if n != 1 else ''} came out the same when run again, "
                      "recording nothing.")


# ── convergence ──────────────────────────────────────────────────────

CONVERGENCE_NAME = "convergence"
STABLE = 0.05  # how far a reported number may move, as a share of its interval's width
_CENTRES = ("mean", "p50")
_ENDS = (("p5", "p95"), ("p2.5", "p97.5"))
_SHARES = ("S1", "ST")  # a share of the variance (a Sobol index): compared on its own scale, 0 to 1
_NAMED_BY = ("output", "label", "name", "option", "input", "variable")
_SIZES = ("runs", "n")  # the field of an analysis that says how many samples it draws


def _definition(r):  # noqa: ANN001, ANN202
    _, kind = formalisms.result_kind(r.run.result_kind)  # type: ignore[misc]
    again = kind.definition(r.payload, r.run.hyperparameters) if kind.definition_reads_run \
        else kind.definition(r.payload)  # type: ignore[call-arg]
    return kind, again


def _sampled(model_type: str, paths: ProjectPaths) -> list:
    """The current results of this model type that drew samples from a seed."""
    return [r for r in _recorded(model_type, paths) if r.run.seed is not None]


def _numbers(x: object) -> list[float] | None:
    """One number, or a series of them, as a list; None for anything else."""
    if isinstance(x, int | float) and not isinstance(x, bool):
        return [float(x)]
    if isinstance(x, list) and x and all(isinstance(v, int | float) and not isinstance(v, bool) for v in x):
        return [float(v) for v in x]
    return None


def _summaries(x: object, where: str = "", labels: dict[str, str] | None = None
               ) -> dict[str, tuple[list[float], float]]:
    """Every mean and interval end a result reports, by where it is in the result: (the numbers, the
    interval's width). A summary is a mapping that holds a mean beside both ends of an interval (an
    input's sampled range has ends and no mean, and is not one); a share of the variance counts too."""
    out: dict[str, tuple[list[float], float]] = {}
    if isinstance(x, list):
        for i, v in enumerate(x):
            name = next((v[k] for k in _NAMED_BY if isinstance(v.get(k), str)), None) if isinstance(v, dict) else None
            out.update(_summaries(v, f"{where}[{name or i}]", labels))
        return out
    if not isinstance(x, dict):
        return out
    if labels is None:
        named = x.get("labels")
        labels = {k: v for k, v in named.items() if isinstance(v, str)} if isinstance(named, dict) else {}

    def at(k: str) -> str:
        return f"{where}.{labels.get(k, k)}" if where else labels.get(k, k)

    ends = next(((lo, hi) for lo, hi in _ENDS if _numbers(x.get(lo)) and _numbers(x.get(hi))), None)
    mean = _numbers(x.get("mean"))
    if ends is not None and mean is not None:
        low, high = _numbers(x[ends[0]]), _numbers(x[ends[1]])
        assert low is not None and high is not None
        if len(low) == len(high) == len(mean):
            width = max(abs(h - lo) for lo, h in zip(low, high, strict=True))
            for k in (*_CENTRES, *ends):
                found = _numbers(x.get(k))
                if found is not None and len(found) == len(low):
                    out[at(k)] = (found, width)
    for k in _SHARES:
        if isinstance(x.get(k), int | float) and not isinstance(x.get(k), bool):
            out[at(k)] = ([float(x[k])], 1.0)
    for k, v in x.items():
        if isinstance(v, dict | list):
            out.update(_summaries(v, at(str(k)), labels))
    return out


def _moved(was: dict[str, tuple[list[float], float]], now: dict[str, tuple[list[float], float]]
           ) -> tuple[int, int, str, float]:
    """(numbers compared, numbers that moved too far, the one that moved furthest, how far as a share of
    its interval's width)."""
    compared = beyond = 0
    worst, far = "", 0.0
    for where, (old, width) in was.items():
        new = now.get(where)
        if new is None or len(new[0]) != len(old):
            continue
        compared += 1
        gap = max(abs(a - b) for a, b in zip(old, new[0], strict=True))
        share = gap / width if width > 0 else (0.0 if gap <= 1e-9 * max(1.0, max(abs(a) for a in old)) else 1.0)
        beyond += share > STABLE
        if share > far:
            worst, far = where, share
    return compared, beyond, worst, far


def _variants(again, root) -> list[tuple[str, dict]]:  # noqa: ANN001
    """What the same analysis gives with another seed, and with twice the samples (half, where it already
    draws as many as the analysis allows: the comparison is the same one, read the other way)."""
    from latris.operations.analysis_replay import compute

    size = next((f for f in _SIZES if isinstance(getattr(again, f, None), int)), None)
    if getattr(again, "seed", None) is None or size is None:
        raise ValueError("its recorded definition doesn't say its seed and how many samples it drew")
    out = [("with another seed", compute(again.model_copy(update={"seed": again.seed + 1}), root=root)[1])]
    n = getattr(again, size)
    try:
        out.append(("with twice the samples", compute(again.model_copy(update={size: n * 2}), root=root)[1]))
    except ValueError:
        out.append(("with half the samples", compute(again.model_copy(update={size: n // 2}), root=root)[1]))
    return out


def _converges(model_type: str, paths: ProjectPaths) -> tuple[str, str]:
    import json

    sampled = _sampled(model_type, paths)
    if not sampled:
        raise ValueError("no current result of this model drew samples")
    moved, unable, skipped, compared, steadiest = [], [], [], 0, 0.0
    for r in sampled:
        kind = formalisms.result_kind(r.run.result_kind)[1]  # type: ignore[index]
        was = _summaries(json.loads(json.dumps(r.payload, default=str)))
        if not was:
            skipped.append(kind.title)  # it reports no mean with an interval, so there is nothing to hold
            continue
        try:
            for how, payload in _variants(_definition(r)[1], paths.root):
                n, beyond, worst, far = _moved(was, _summaries(json.loads(json.dumps(payload, default=str))))
                compared += n
                steadiest = max(steadiest, far if not beyond else 0.0)
                if beyond:
                    moved.append(f"{kind.title}, {how}: {beyond} of {n} reported numbers moved by more than "
                                 f"{STABLE:.0%} of their interval's width (furthest: {worst}, {far:.0%})")
        except (ValueError, RuntimeError, LookupError) as exc:
            unable.append(f"{kind.title} ({exc})")
    if moved:
        return "failed", "; ".join(moved[:_SHOWN]) + (f" (and {len(moved) - _SHOWN} more)" if len(moved) > _SHOWN
                                                       else "") + ". More samples would steady it."
    if unable:
        raise ValueError("could not run again: " + "; ".join(unable[:_SHOWN]))
    if not compared:
        raise ValueError("no sampled result reports a mean with an interval to compare (" + ", ".join(skipped) + ")")
    n = len(sampled) - len(skipped)
    left = f" Not compared, since it reports no mean with an interval: {', '.join(skipped)}." if skipped else ""
    return "passed", (f"The {n} sampled result{'s' if n != 1 else ''} held with another seed and at another "
                      f"sample size: no mean or interval end moved by more than {STABLE:.0%} of its interval's width "
                      f"(the furthest, {steadiest:.1%}).{left}")


def _read(name: str):  # noqa: ANN202
    """What a test of recorded results read besides the model: which results were on the record."""
    reads = {REPRODUCES_NAME: _recorded, CONVERGENCE_NAME: _sampled}.get(name)
    if reads is None:
        return None
    return lambda test, paths: ",".join(r.run.id for r in reads(test.model_type, paths))


def _unable(name: str, title: str):  # noqa: ANN202
    def unable(model_type: str) -> str | None:
        if _declared(model_type, name) is not None:
            return None
        able = ", ".join(f.model_type for f in formalisms.all_formalisms() if _declared(f.model_type, name))
        return f"{model_type} has no {title.lower()} check. The model types that do: {able}"

    return unable


def _prepare(test: ModelTest, paths: ProjectPaths) -> None:
    """Nothing to refuse: the check takes no criterion."""


def _run(name: str):  # noqa: ANN202
    def run(test: ModelTest, paths: ProjectPaths) -> Measured:
        from latris.repo.yaml_io import load_model
        from latris.schema.substrate import Substrate

        check = _declared(test.model_type, name)
        plugin = formalisms.get(test.model_type)
        if check is None or plugin is None:
            return Measured("inconclusive", f"The test could not be run: {test.model_type} no longer has this check.")
        if check.run is not None:
            try:
                outcome, detail = check.run(paths)
            except ValueError as exc:
                return Measured("inconclusive", f"The test could not be run: {exc}")
            return Measured(outcome, detail)  # type: ignore[arg-type]
        assert plugin.structure_problems is not None
        problems = plugin.structure_problems(paths.root)
        found = [p for p in problems if p.gap_type in check.gap_types]
        if not found and problems:
            # Nothing of this kind is wrong, but what is missing hasn't been checked: not a pass.
            n = len(problems)
            return Measured("inconclusive", f"No such problem in what the model has so far, but it is not complete "
                                            f"({n} gap{'s' if n != 1 else ''} in its own check), so the rest is "
                                            "unchecked.")
        if not found:
            return Measured("passed", check.passed)
        labels = formalisms.problem_labels(load_model(Substrate, paths.conceptual_yaml))
        said = [f"{labels.get(p.target_id, plugin.whole_label) if p.target_id else plugin.whole_label}: {p.message}"
                for p in found[:_SHOWN]]
        more = f" (and {len(found) - _SHOWN} more)" if len(found) > _SHOWN else ""
        n = len(found)
        return Measured("failed", f"{n} problem{'s' if n != 1 else ''}: " + "; ".join(said) + more + ".")

    return run


def _words(holds: str):  # noqa: ANN202
    return lambda test, names: ("", holds)


def _kind(name: str, title: str, holds: str) -> Kind:
    return register(Kind(name=name, step=STEP, title=title, holds=holds, unable=_unable(name, title),
                         prepare=_prepare, run=_run(name), words=_words(holds), automatic=True,
                         also_reads=_read(name)))


UNITS = _kind("units", "Units", "Every equation is dimensionally consistent.")
CONSERVATION = _kind("conservation", "Conservation", "What must be conserved is conserved.")
STEP_SIZE = _kind("step-size", "Step size", "Halving the time step leaves the result within 1%.")
REPRODUCES = _kind(REPRODUCES_NAME, "Reproduces", "Each recorded result comes out the same when run again.")
CONVERGENCE = _kind(CONVERGENCE_NAME, "Convergence",
                    "A sampled result holds with another seed and with twice the samples.")
