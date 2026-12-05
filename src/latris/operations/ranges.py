"""Ranges: one way to give any model type's value a distribution (latris#151).

A range (a ``ParameterUncertainty`` in ``substrate/attributes/parameter-uncertainty.yaml``) says how sure a
value is: a fault tree's basic-event probability, a decision tree's payoff, a Markov state's cost, an SD
constant, a Bayesian network's table, an equation model's input. Setting one is the same act for every
type: find the value, read the distribution (a median and error factor for a lognormal, a mean and sd for
a beta or gamma), keep a probability in [0, 1], check the value's current point lies inside it, and store
it with its provenance, replacing any earlier range on the same value.

What differs is only how a type finds the value a person names. Each type declares that on its formalism:
``Formalism.range_slot(paths, target, options) -> InputSlot``, and ``Formalism.range_options``, the options
it reads (``quantity``, ``given``, ``strategy``, ``row``). This module names no type.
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
from latris.schema.attributes import ParameterUncertainty
from latris.schema.common import ProvenanceOrigin

OPTIONS = ("quantity", "given", "strategy", "row")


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
    # The type's own truncation: a probability kept within [0, 1], a frequency non-negative.
    bound: Callable[[str, dict[str, float]], dict[str, float]] = field(default=_as_given)

    @property
    def key(self) -> str:
        return f"{self.id}|{self.cell}"


@dataclass(frozen=True)
class RangeOptions:
    """What else names the value: which of a thing's quantities, given what earlier answers, under which
    strategy, or which row of a table."""

    quantity: str | None = None
    given: list[tuple[str, str]] | None = None
    strategy: str | None = None
    row: str | None = None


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

        raise ValueError(f"--{unread[0]} doesn't apply to a {get_model_type(model_type).display_name} range")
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


def set_range(
    model_type: str,
    target: str,
    distribution: str,
    params: dict[str, float],
    *,
    options: RangeOptions | None = None,
    rationale: str = "",
    source_id: str | None = None,
    origin: ProvenanceOrigin = "human-direct",
    checked: bool = False,
    root: Path | None = None,
) -> tuple[ParameterUncertainty, str]:
    """Give a value a distribution, replacing any earlier one on it.

    ``params`` may be ``{"median": m, "error_factor": ef}`` for a lognormal, or ``{"mean": m, "sd": s}`` for a
    beta or gamma (converted by the method of moments). A set of probabilities takes ``dirichlet`` with
    ``{"n": observations}``: how many observations it is worth.
    """
    paths = require_project(root)
    s = slot(model_type, target, options, root=paths.root)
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


def clear_range(model_type: str, target: str, *, options: RangeOptions | None = None,
                root: Path | None = None) -> str:
    """Take a value's range away, and any correlation it was in (a correlation needs both ranges)."""
    paths = require_project(root)
    s = slot(model_type, target, options, root=paths.root)
    store = unc.load(paths)
    kept = [e for e in store.entries if not (e.target_id == s.id and e.parameter_cell_id == s.cell)]
    if len(kept) == len(store.entries):
        raise ValueError(f"{s.label} has no uncertainty range to clear")
    store.entries = kept
    store.correlations = [c for c in store.correlations if s.key not in (c.a, c.b)]
    dump_model(store, paths.parameter_uncertainty_yaml)
    return auto_commit(paths.root, subject=f"Clear uncertainty on {s.label}", paths=[paths.parameter_uncertainty_yaml])
