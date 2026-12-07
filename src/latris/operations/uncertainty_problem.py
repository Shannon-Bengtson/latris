"""What a model type gives an uncertainty analysis: its uncertain inputs and a function from them to outputs.

Each model type whose values can carry a range declares a :class:`ProblemSource` on its formalism
(``Formalism.problem``); the analyses read it from there and name no type themselves. Global
sensitivity (``operations/global_sensitivity.py``) and Monte Carlo (``operations/monte_carlo.py``) read
it; latris#151 moves the one-at-a-time tornado onto it too. (The equation model builds its problem in
``operations/equation_model.uncertainty_problem`` and doesn't declare it yet: global sensitivity would then
be offered for it, which needs its own result kind.)
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from latris.schema.attributes import ParameterUncertainty


@dataclass
class Problem:
    """What a model type gives the analysis: its uncertain inputs and a function from them to named outputs."""

    keys: list[str]  # input keys, in a fixed order
    labels: dict[str, str]
    specs: dict[str, ParameterUncertainty]
    points: dict[str, float | None]
    # values by key → outputs by name: each a number, or a series for Monte Carlo on a model that runs over
    # time (system dynamics), whose global sensitivity reads one metric of it instead
    evaluate: Callable[[dict[str, Any]], dict[str, Any]]
    primary: str
    fixed: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    units: str | None = None
    # Inputs that are sets of probabilities: key → the Dirichlet parameters of each of its parts (a chance
    # node's branches, a state's transitions out, each row of a Bayesian-network table). Such an input is
    # one group of columns, decoded through gamma quantiles; ``evaluate`` gets its parts' probabilities.
    groups: dict[str, list[list[float]]] = field(default_factory=dict)
    # Rank correlations a person set between two single-valued inputs, by their keys. Monte Carlo honours
    # them; global sensitivity can't (its indices need independent inputs) and says so in ``notes``.
    correlations: dict[tuple[str, str], float] = field(default_factory=dict)
    # Monte Carlo draws the sets of probabilities from their own random stream, seeded this far from the
    # run's seed (single values use the seed itself); a type whose recorded results depend on its sets'
    # draws keeps the offset it has always used, so a re-run reproduces them.
    set_stream: int = 7919
    # Parts of a set a Monte Carlo draw leaves at their mean without using the random stream: a Beta around
    # a probability of exactly 0 or 1 (a Noisy-OR strength), which can't move. Global sensitivity decodes
    # them like any part (they come out constant).
    point_parts: dict[str, set[int]] = field(default_factory=dict)

    def point_values(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k in self.keys:
            if k in self.groups:
                out[k] = [[a / sum(alpha) for a in alpha] for alpha in self.groups[k]]
            else:
                out[k] = self.points[k]
        return out

    def widths(self) -> list[int]:
        return [sum(len(a) for a in self.groups[k]) if k in self.groups else 1 for k in self.keys]


@dataclass(frozen=True)
class ProblemSource:
    """A model type's uncertainty problem, declared on its formalism (``Formalism.problem``)."""

    build: Callable[[Any, dict[str, Any]], Problem]  # (paths, options) → the problem
    ranges_how: str  # the command that gives an input a range
    options: frozenset[str] = frozenset()  # what else it takes: SD a variable and metric, BN a variable,
    # a state and evidence
    default_n: tuple[int, int] = (512, 20)  # (Sobol base samples, Morris trajectories)
    keyed_by_output: bool = False  # recorded per output (SD: one result per variable and metric)
    correlated: bool = False  # its Monte Carlo samples correlated ranges together (`latris range correlate`)
    # The type's short name in the result and analysis kinds of the analyses every such type gets: "ft" gives
    # ``ft-gsa`` / ``ft_gsa`` (global sensitivity) and ``ft-tornado``. Recorded in projects, so it never changes.
    short: str = ""
    noun: str = ""  # what those analyses call the model in a heading ("Fault tree")
    gsa_options: str = ""  # what the global-sensitivity chat tool's description adds about ``options``


def source_for(model_type: str) -> ProblemSource | None:
    """The uncertainty problem ``model_type``'s formalism declares, or None (no such type, or it has none)."""
    from latris.operations import formalisms

    plugin = formalisms.get(model_type)
    return plugin.problem if plugin else None


# ── helpers the probabilistic sensitivity analyses' problems share ──


def ignored_correlations(model_type: str, paths, labels: dict[str, str]) -> list[str]:
    """Correlations set between ranges, which this analysis can't honour (the indices need independence)."""
    from latris.operations import psa

    rows = psa._correlation_rows(model_type, paths, labels)
    if not rows:
        return []
    pairs = ", ".join(f"{c['a']} with {c['b']}" for c in rows)
    return [f"Inputs vary independently here, so the correlation of {pairs} is ignored (Sobol and Morris need "
            "independent inputs; the PSA honours it)"]


def set_groups(sets: dict[str, tuple[ParameterUncertainty, list[float]]]) -> dict[str, list[list[float]]]:
    """A PSA Dirichlet range (one set of probabilities, worth n observations) as a one-part group."""
    return {k: [[e.params["n"] * p for p in probs]] for k, (e, probs) in sets.items()}


def first_parts(x: dict[str, Any], sets) -> dict[str, Any]:
    """The PSA's ``apply`` takes a set's probabilities as one vector: a one-part group's only part."""
    return {k: (v[0] if k in sets else v) for k, v in x.items()}
