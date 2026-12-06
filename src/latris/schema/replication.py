"""A replication: a textbook model rebuilt in Latris, with the numbers it must reproduce.

Each replication is a folder in ``latris/replications/``: ``spec.json`` (a build spec, as ``latris build
--spec`` reads it) and ``replication.yaml`` (this model). ``latris replicate check`` builds the model,
runs its analyses and compares what Latris computes with each check's expected value.

A check says where its expected value comes from (``basis``) and who has compared it with the original
(``checked``): Latris's own rule that evidence stays unverified until someone reads the source, and that
an AI's reading is recorded as an AI's.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from latris.schema._base import SchemaModel

# Where an expected value comes from:
#   published   — a number printed in the original (``where`` names the table, figure or page)
#   closed_form — a formula the model satisfies exactly (``where`` gives it)
#   exact       — an exact calculation from the published inputs, done independently of Latris
#                 (``where`` says how; the test suite repeats it)
ReplicationBasis = Literal["published", "closed_form", "exact"]

# Who compared the expected value (or the formula, or the inputs of the exact calculation) with the original:
# nobody yet, an AI reading the source, or a person.
ReplicationChecked = Literal["no", "ai", "person"]


class ReplicationSource(SchemaModel):
    """The work the model comes from."""

    citation: str
    doi: str | None = None
    url: str | None = None


class _Measure(SchemaModel):
    pass


class _OnAnalysis(_Measure):
    # Index into the spec's ``analyses``: the recorded result the value is read from.
    analysis: int = Field(ge=0)


class BnProbability(_OnAnalysis):
    """P(node = state) in a ``bn_query`` result."""

    kind: Literal["bn_probability"]
    node: str
    state: str


class SdValue(_OnAnalysis):
    """A variable's value at ``time`` in a ``simulate`` result (a parabola through the nearest saved points)."""

    kind: Literal["sd_value"]
    variable: str
    time: float
    scenario: str = "baseline"


class SdPeak(_OnAnalysis):
    """The time a variable peaks, or its value there, in a ``simulate`` result (the vertex of the parabola
    through the highest saved point and its neighbours)."""

    kind: Literal["sd_peak_time", "sd_peak_value"]
    variable: str
    scenario: str = "baseline"


class SdValueAtPeak(_OnAnalysis):
    """A variable's value at the time another variable peaks, in a ``simulate`` result."""

    kind: Literal["sd_value_at_peak"]
    variable: str
    at_peak_of: str
    scenario: str = "baseline"


class ResultValue(_OnAnalysis):
    """Any value in a recorded result, by path: keys separated by dots, and ``key[field=value]`` to pick the
    item of a list whose ``field`` equals ``value``, e.g. ``results[strategy=Monotherapy].cost``, and
    ``key[*]`` to read the rest of the path from every item, e.g. ``cut_sets[*].events``. A list field
    matches as its items, sorted and joined with ``&``: ``cut_sets[events=K1&S].probability``. A number
    indexes a list: ``trace.rows.1.0``. ``@Label`` reads the entry for that factor where the result keys
    them by id (it looks the id up in the result's ``labels``): ``bands.@Bacteria.mean.5``."""

    kind: Literal["result_value"]
    path: str = Field(min_length=1)


class SdCycleMean(_OnAnalysis):
    """A variable's average over one full cycle, in a ``simulate`` result: the change in ``integral`` (a stock
    that accumulates the variable) between the first two peaks of ``peaks_of``, over the time between them."""

    kind: Literal["sd_cycle_mean"]
    integral: str
    peaks_of: str
    scenario: str = "baseline"


class EffectSign(_Measure):
    """The qualitative effect of an increase in ``source`` on ``target``, combining the signs of every causal
    path: ``+``, ``-`` or ``ambiguous``."""

    kind: Literal["effect_sign"]
    source: str
    target: str


class Centrality(_Measure):
    """A factor's degree centrality: its causal links in plus its links out."""

    kind: Literal["centrality"]
    node: str


class DagAdjustmentValid(_Measure):
    """Whether ``adjust_for`` satisfies the back-door criterion for exposure → outcome (true / false)."""

    kind: Literal["dag_adjustment_valid"]
    exposure: str
    outcome: str
    adjust_for: list[str]


class DagAdjustmentSets(_Measure):
    """The minimal back-door adjustment sets Latris finds for exposure → outcome (a list of label lists)."""

    kind: Literal["dag_adjustment_sets"]
    exposure: str
    outcome: str


class DagDSeparated(_Measure):
    """Whether ``given`` d-separates ``x`` from ``y`` in the causal graph (true / false)."""

    kind: Literal["dag_d_separated"]
    x: list[str] = Field(min_length=1)
    y: list[str] = Field(min_length=1)
    given: list[str] = Field(default_factory=list)


class LoopCount(_Measure):
    """How many feedback loops the map has of one polarity (``R`` reinforcing, ``B`` balancing); with
    ``component_of``, only the loops in the part of the map connected to that factor."""

    kind: Literal["loop_count"]
    polarity: Literal["R", "B"]
    component_of: str | None = None


ReplicationMeasure = Annotated[
    BnProbability | SdValue | SdPeak | SdValueAtPeak | SdCycleMean | ResultValue
    | DagAdjustmentValid | DagAdjustmentSets | DagDSeparated | LoopCount | EffectSign | Centrality,
    Field(discriminator="kind"),
]


class ReplicationCheck(SchemaModel):
    """One number (or answer) the model must reproduce."""

    id: str
    claim: str  # what is being checked, in words: "P(tuberculosis) with no evidence"
    measure: ReplicationMeasure
    expected: float | bool | list[list[str]] | str  # a string for a sign: +, - or ambiguous
    # For a number: passes when |actual − expected| ≤ max(abs_tol, rel_tol × |expected|).
    abs_tol: float = 0.0
    rel_tol: float = 0.0
    basis: ReplicationBasis
    where: str  # the table, figure or page; the formula; or how the exact value was calculated
    checked: ReplicationChecked = "no"


class ExternalData(SchemaModel):
    """A dataset a replication reads but doesn't ship, because its licence doesn't allow it: fetched from
    ``url`` the first time it is needed, checked against ``sha256`` (of the bytes downloaded), converted to
    CSV and cached on this computer (``operations/replications.py::fetch_external``)."""

    name: str  # the dataset name the spec's analyses read
    url: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    format: Literal["csv", "rda"] = "csv"  # rda: an R data file, as R packages ship their datasets
    object: str | None = None  # rda: the data frame to read (default: the file's only object)
    columns: list[str] = Field(default_factory=list)  # keep only these columns (default: all)
    citation: str  # where the data come from
    licence: str  # why it isn't shipped


class Replication(SchemaModel):
    """A textbook model and the results it must reproduce."""

    id: str
    title: str
    model_type: str
    question: str
    summary: str  # what the model is and why it is a standard test, for the listing and the website
    source: ReplicationSource
    checks: list[ReplicationCheck] = Field(min_length=1)
    notes: list[str] = Field(default_factory=list)  # deviations from the original, and what isn't checked
    external_data: list[ExternalData] = Field(default_factory=list)  # data fetched, not shipped


class LibraryOrigin(SchemaModel):
    """The library model a project started from, read from the record of its import
    (``provenance/imports.yaml``): which one, and the Latris version that built it. The project is the
    person's own from then on; this only says where it began."""

    id: str
    title: str
    latris_version: str
