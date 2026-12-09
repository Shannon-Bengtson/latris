"""Ranges: one way to give any model type's value a distribution (latris#151).

A range (a ``ParameterUncertainty`` in ``substrate/attributes/parameter-uncertainty.yaml``) says how sure a
value is: a fault tree's basic-event probability, a decision tree's payoff, a Markov state's cost, an SD
constant, a Bayesian network's table, an equation model's input. Setting one is the same act for every
type: find the value, read the distribution (a median and error factor for a lognormal, a mean and sd for
a beta or gamma), keep a probability in [0, 1], check the value's current point lies inside it, and store
it with its provenance, replacing any earlier range on the same value.

What differs is only how a type finds the value a person names. Each type declares that on its formalism:
``Formalism.range_slot(paths, target, options) -> InputSlot``, and ``Formalism.range_options``, the options
it reads (``quantity``, ``given``, ``strategy``, ``row``, and ``from_cycle``, ``to_cycle``, ``clock`` for a value
that holds for some cycles only). This module names no type.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from latris.operations import _sampling as smp
from latris.operations import uncertainty as unc
from latris.operations._actor import check
from latris.operations.commit import auto_commit
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model
from latris.schema.attributes import ParameterCorrelation, ParameterUncertainty
from latris.schema.common import ProvenanceOrigin

OPTIONS = ("quantity", "given", "strategy", "row", "from_cycle", "to_cycle", "clock")


def _as_given(_distribution: str, params: dict[str, float]) -> dict[str, float]:
    return dict(params)


@dataclass(frozen=True)
class InputSlot:
    """One value that can carry a range: where it is stored and what it is now."""

    id: str  # the thing it is about (a factor, a link)
    label: str  # how messages and commits name it
    cell: str  # ``parameter_cell_id``: which of the thing's values (``sd:constant``, ``markov:cost:<strategy>``)
    value: float | None  # its current point value; None for a set of probabilities
    noun: str = "value"  # how the check names the value: "probability", "frequency", "value"
    units: str | None = None
    probability_set: bool = False  # a set of probabilities: a Dirichlet worth n observations, and nothing else
    # Clearing it also clears the ranges of its parts, whose cells start with ``<cell>:`` (a Bayesian network's
    # table and each of its rows' ranges).
    clears_parts: bool = False
    # The type's own truncation: a probability kept within [0, 1], a frequency non-negative.
    bound: Callable[[str, dict[str, float]], dict[str, float]] = field(default=_as_given)

    @property
    def key(self) -> str:
        return f"{self.id}|{self.cell}"


@dataclass(frozen=True)
class RangeOptions:
    """What else names the value: which of a thing's quantities, given what earlier answers, under which
    strategy, which row of a table, or which cycles (a value that holds for some cycles only, by the clock they
    count on)."""

    quantity: str | None = None
    given: list[tuple[str, str]] | None = None
    strategy: str | None = None
    row: str | None = None
    from_cycle: int | None = None
    to_cycle: int | None = None
    clock: str | None = None


def slot(model_type: str, target: str, options: RangeOptions | None = None, *, root: Path | None = None
         ) -> InputSlot:
    """The value of ``model_type`` that ``target`` (and the options) name."""
    from latris.operations import formalisms

    options = options or RangeOptions()
    plugin = formalisms.get(model_type)
    if plugin is None or plugin.range_slot is None:
        typed = [f.model_type for f in formalisms.all_formalisms() if f.range_slot is not None]
        raise ValueError(f"ranges are for {', '.join(typed)}")
    unread = [o for o in OPTIONS if getattr(options, o) and o not in plugin.range_options]
    if unread:
        from latris.schema.model_types import get_model_type

        flag = unread[0].replace("_", "-")
        raise ValueError(f"--{flag} doesn't apply to a {get_model_type(model_type).display_name} range")
    return plugin.range_slot(require_project(root), target, options)


def _lognormal(distribution: str, params: dict[str, float], rationale: str) -> tuple[dict[str, float], str]:
    """A median and error factor (95th percentile over the median), as probabilistic risk assessment gives a
    lognormal (NUREG/CR-2300), converted to the stored mean and sd."""
    if "median" not in params and "error_factor" not in params:
        return params, rationale
    if distribution != "lognormal" or set(params) - {"median", "error_factor", "min", "max"} \
            or not {"median", "error_factor"} <= set(params):
        raise ValueError("a median and error factor describe a lognormal: give both, and nothing but optional min/max")
    p = dict(params)
    m, ef = p.pop("median"), p.pop("error_factor")
    p.update(smp.error_factor_lognormal(m, ef))
    return p, f"median {m:g}, error factor {ef:g}" + (f"; {rationale}" if rationale else "")


def distribution_for(distribution: str | None, params: dict[str, float]) -> str:
    """The distribution named, or the one the parameters can only mean: ``n`` alone a Dirichlet, a median
    and error factor a lognormal."""
    if distribution:
        return distribution
    if set(params) == {"n"}:
        return "dirichlet"
    if {"median", "error_factor"} & set(params):
        return "lognormal"
    raise ValueError("say which distribution: beta | gamma | normal | lognormal | uniform | triangular | dirichlet")


def set_range(
    model_type: str,
    target: str,
    distribution: str | None,
    params: dict[str, float],
    *,
    quantity: str | None = None,
    given: list[tuple[str, str]] | None = None,
    strategy: str | None = None,
    row: str | None = None,
    from_cycle: int | None = None,
    to_cycle: int | None = None,
    clock: str | None = None,
    rationale: str = "",
    source_id: str | None = None,
    origin: ProvenanceOrigin = "human-direct",
    checked: bool = False,
    root: Path | None = None,
) -> tuple[ParameterUncertainty, str]:
    """Give a value a distribution, replacing any earlier one on it. ``quantity``, ``given``, ``strategy``,
    ``row`` and the cycles (``from_cycle``, ``to_cycle``, ``clock``) name the value further, where its type reads
    them (``Formalism.range_options``).

    ``distribution`` may be left out where the parameters say it (``distribution_for``). ``params`` may be
    ``{"median": m, "error_factor": ef}`` for a lognormal, or ``{"mean": m, "sd": s}`` for a
    beta or gamma (converted by the method of moments). A set of probabilities takes ``dirichlet`` with
    ``{"n": observations}``: how many observations it is worth.
    """
    distribution = distribution_for(distribution, params)
    paths = require_project(root)
    names = RangeOptions(quantity=quantity, given=given, strategy=strategy, row=row, from_cycle=from_cycle,
                         to_cycle=to_cycle, clock=clock)
    s = slot(model_type, target, names, root=paths.root)
    if s.probability_set:
        if distribution != "dirichlet" or set(params) != {"n"}:
            raise ValueError(f"{s.label}: a set of probabilities takes a Dirichlet worth n observations "
                             "(dirichlet --n 50)")
        if params["n"] <= 0:
            raise ValueError("n (how many observations the probabilities are worth) must be positive")
    elif distribution == "dirichlet":
        raise ValueError(f"a Dirichlet goes on a whole set of probabilities, and {s.label} is one value")
    params, rationale = _lognormal(distribution, dict(params), rationale)
    params, rationale = smp.from_mean_sd(distribution, params, rationale)
    params = s.bound(distribution, params)
    entry = ParameterUncertainty(target_id=s.id, distribution=distribution, params=params,  # type: ignore[arg-type]
                                 parameter_cell_id=s.cell, rationale=rationale, source_id=source_id, origin=origin,
                                 checked=check(paths.root, checked))
    if not s.probability_set and s.value is not None:
        sampler = smp.Sampler(entry)  # proves the distribution can be sampled (e.g. truncation leaves mass)
        lo, hi = sampler.quantile(0.001), sampler.quantile(0.999)
        if not lo <= s.value <= hi:
            units = f" {s.units}" if s.units else ""
            raise ValueError(f"{s.label}'s current {s.noun} {s.value:g}{units} lies outside this distribution "
                             f"(99.8% of it is between {lo:.4g} and {hi:.4g})"
                             + (f"; values are in {s.units}" if s.units else ""))
    store = unc.load(paths)
    store.entries = [e for e in store.entries if not (e.target_id == s.id and e.parameter_cell_id == s.cell)] + [entry]
    dump_model(store, paths.parameter_uncertainty_yaml)
    pretty = ", ".join(f"{k}={v:.4g}" for k, v in entry.params.items())
    body = (f"target: {s.id}\ncell: {s.cell}\n" + (f"units: {s.units}\n" if s.units else "")
            + f"origin: {origin}\nsource_id: {source_id}\nreason: {rationale}")
    sha = auto_commit(paths.root, subject=f"Set uncertainty on {s.label}: {distribution}({pretty})", body=body,
                      paths=[paths.parameter_uncertainty_yaml])
    return entry, sha


def clear_range(model_type: str, target: str, *, quantity: str | None = None,
                given: list[tuple[str, str]] | None = None, strategy: str | None = None, row: str | None = None,
                from_cycle: int | None = None, to_cycle: int | None = None, clock: str | None = None,
                root: Path | None = None) -> str:
    """Take a value's range away, and any correlation it was in (a correlation needs both ranges)."""
    paths = require_project(root)
    names = RangeOptions(quantity=quantity, given=given, strategy=strategy, row=row, from_cycle=from_cycle,
                         to_cycle=to_cycle, clock=clock)
    s = slot(model_type, target, names, root=paths.root)
    store = unc.load(paths)

    def mine(e: ParameterUncertainty) -> bool:
        cell = e.parameter_cell_id or ""
        return e.target_id == s.id and (cell == s.cell or (s.clears_parts and cell.startswith(f"{s.cell}:")))

    gone = {f"{e.target_id}|{e.parameter_cell_id}" for e in store.entries if mine(e)}
    if not gone:
        raise ValueError(f"{s.label} has no uncertainty range to clear")
    store.entries = [e for e in store.entries if not mine(e)]
    store.correlations = [c for c in store.correlations if not gone & {c.a, c.b}]
    dump_model(store, paths.parameter_uncertainty_yaml)
    return auto_commit(paths.root, subject=f"Clear uncertainty on {s.label}", paths=[paths.parameter_uncertainty_yaml])


# ── correlations: two ranged values that move together ───────────────


def _options(pair: dict, prefix: str = "") -> RangeOptions:
    return RangeOptions(**{o: pair.get(prefix + o) for o in OPTIONS})


def correlates(model_type: str) -> bool:
    """Whether ``model_type``'s uncertainty analysis samples correlated ranges together."""
    from latris.operations import formalisms

    plugin = formalisms.get(model_type)
    return bool(plugin and plugin.problem and plugin.problem.correlated)


def _ranged(model_type: str, target: str, options: RangeOptions, paths) -> InputSlot:  # noqa: ANN001
    s = slot(model_type, target, options, root=paths.root)
    e = next((x for x in unc.load(paths).entries if x.target_id == s.id and x.parameter_cell_id == s.cell), None)
    if e is None:
        raise ValueError(f"{s.label} has no range yet; give it one (`latris range set`) before correlating it")
    if e.distribution == "dirichlet":
        raise ValueError(f"{s.label} is a set of probabilities (a Dirichlet); correlate single values")
    return s


def correlations(model_type: str, store=None, paths=None) -> dict[tuple[str, str], float]:  # noqa: ANN001
    """This type's correlations, by the keys of the two ranges they join."""
    store = store if store is not None else unc.load(paths)
    prefix = f"|{model_type}:"
    return {(c.a, c.b): c.rho for c in store.correlations if prefix in c.a and prefix in c.b}


def set_correlations(
    model_type: str,
    pairs: list[dict],
    *,
    rationale: str = "",
    source_id: str | None = None,
    origin: ProvenanceOrigin = "human-direct",
    checked: bool = False,
    root: Path | None = None,
) -> tuple[list[ParameterCorrelation], str]:
    """Say pairs of ranged values move together, checked together in one commit (a set that holds jointly can
    fail as soon as any one of it is added alone). Each pair holds ``target``, ``other`` and ``rho`` (a rank
    correlation), and may name either value further with the range options (``quantity``, ``strategy``, ...,
    and ``other_quantity``, ``other_strategy``, ... for the second)."""
    from latris.schema.model_types import get_model_type

    if not correlates(model_type):
        typed = [mt for mt in _types() if correlates(mt)]
        raise ValueError(f"a {get_model_type(model_type).display_name}'s uncertainty analysis samples its inputs "
                         f"independently; correlations are for {', '.join(typed)}")
    paths = require_project(root)
    store = unc.load(paths)
    entries, named = [], []
    for p in pairs:
        a = _ranged(model_type, p["target"], _options(p), paths)
        b = _ranged(model_type, p["other"], _options(p, "other_"), paths)
        entry = ParameterCorrelation(target_id=a.id, a=a.key, b=b.key, rho=p["rho"], rationale=rationale,
                                     source_id=source_id, origin=origin, checked=check(paths.root, checked))
        store.correlations = [c for c in store.correlations if {c.a, c.b} != {a.key, b.key}] + [entry]
        entries.append(entry)
        named.append((a, b, p["rho"]))
    mine = correlations(model_type, store)
    smp.correlation_matrix(sorted({k for pair in mine for k in pair}), mine)  # refuses an impossible set
    dump_model(store, paths.parameter_uncertainty_yaml)
    if len(named) == 1:
        a, b, rho = named[0]
        subject = f"Correlate {a.label} with {b.label}: rank correlation {rho:g}"
    else:
        subject = f"Correlate {len(named)} pairs of ranged values"
    body = "".join(f"a: {a.key}\nb: {b.key}\nrho: {rho}\n" for a, b, rho in named)
    sha = auto_commit(paths.root, subject=subject,
                      body=f"{body}origin: {origin}\nsource_id: {source_id}\nreason: {rationale}",
                      paths=[paths.parameter_uncertainty_yaml])
    return entries, sha


def _names(names: dict[str, object]) -> dict[str, object]:
    """The range options naming a correlation's two values: ``quantity``, ``strategy``, ... for the first,
    ``other_quantity``, ``other_strategy``, ... for the second."""
    unknown = set(names) - {*OPTIONS, *(f"other_{o}" for o in OPTIONS)}
    if unknown:
        raise TypeError(f"unexpected names: {', '.join(sorted(unknown))}")
    return names


def set_correlation(model_type: str, target: str, other: str, rho: float, *, rationale: str = "",
                    source_id: str | None = None, origin: ProvenanceOrigin = "human-direct", checked: bool = False,
                    root: Path | None = None, **names: object) -> tuple[ParameterCorrelation, str]:
    """Say two ranged values move together: rank correlation ``rho`` (e.g. two estimates from one study).
    ``names`` name either value further (``quantity=``, ``other_strategy=``, ...)."""
    pair = {"target": target, "other": other, "rho": rho, **_names(names)}
    entries, sha = set_correlations(model_type, [pair], rationale=rationale, source_id=source_id, origin=origin,
                                    checked=checked, root=root)
    return entries[0], sha


def clear_correlation(model_type: str, target: str, other: str, *, root: Path | None = None,
                      **names: object) -> str:
    paths = require_project(root)
    pair = _names(names)
    a = slot(model_type, target, _options(pair), root=paths.root)
    b = slot(model_type, other, _options(pair, "other_"), root=paths.root)
    store = unc.load(paths)
    kept = [c for c in store.correlations if {c.a, c.b} != {a.key, b.key}]
    if len(kept) == len(store.correlations):
        raise ValueError(f"{a.label} and {b.label} aren't correlated")
    store.correlations = kept
    dump_model(store, paths.parameter_uncertainty_yaml)
    return auto_commit(paths.root, subject=f"Clear the correlation of {a.label} with {b.label}",
                       paths=[paths.parameter_uncertainty_yaml])


# ── what has a range ──────────────────────────────────────────────────


def _types() -> list[str]:
    from latris.operations import formalisms

    return [f.model_type for f in formalisms.all_formalisms() if f.range_slot is not None]


def entries(model_type: str, paths) -> list[ParameterUncertainty]:  # noqa: ANN001
    """``model_type``'s ranges (each type's cells start with its name)."""
    return [e for e in unc.load(paths).entries
            if (e.parameter_cell_id or "").startswith(f"{model_type}:") and e.distribution != "unknown"]


def by_key(model_type: str, paths) -> dict[str, ParameterUncertainty]:  # noqa: ANN001
    """``model_type``'s ranges by the key of the value each is on, ``<target id>|<cell>``."""
    return {f"{e.target_id}|{e.parameter_cell_id}": e for e in entries(model_type, paths)}


def by_target(model_type: str, paths) -> dict[str, ParameterUncertainty]:  # noqa: ANN001
    """``model_type``'s ranges by the thing each is on, for a type whose things hold one ranged value each."""
    return {e.target_id: e for e in entries(model_type, paths)}


def list_ranges(model_type: str, *, root: Path | None = None) -> dict:
    """``model_type``'s ranges and correlations: each stored entry, with the label of what it is about
    (``label``; a correlation's ends keep their keys, ``<target id>|<cell>``, and add ``a_label``, ``b_label``)."""
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate

    if model_type not in _types():
        raise ValueError(f"ranges are for {', '.join(_types())}")
    paths = require_project(root)
    sub = load_model(Substrate, paths.conceptual_yaml)
    labels = {e.id: e.label for e in sub.entities}
    labels.update({e.id: f"{labels.get(e.from_id, e.from_id)} -> {labels.get(e.to_id, e.to_id)}"
                   for e in sub.edges})
    store = unc.load(paths)
    rows = [{**e.model_dump(mode="json"), "label": labels.get(e.target_id, e.target_id)}
            for e in entries(model_type, paths)]
    by_key = {f"{r['target_id']}|{r['parameter_cell_id']}": r["label"] for r in rows}
    corr = [{**c.model_dump(mode="json"), "a_label": by_key[c.a], "b_label": by_key[c.b]}
            for c in store.correlations if c.a in by_key and c.b in by_key]
    return {"model_type": model_type, "ranges": rows, "correlations": corr, "correlates": correlates(model_type)}
