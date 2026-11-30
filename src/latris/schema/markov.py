"""Markov cohort model schema — transition probabilities, per-cycle costs and utilities, the starting cohort.

A Markov model lives on the ordinary substrate: health (or other) states are
entities with the view role ``state``, the strategies being compared have the
role ``strategy``, and a transition is an ordinary edge between two states.
Stored, each value with provenance (``EntryBase``):

- ``views/parameters/markov-transition.yaml`` — :class:`MarkovTransitionSet`:
  the per-cycle probability of moving along an edge, for every strategy or
  overriding it for one (``strategy``), in every cycle or only in cycles ``from_cycle``–``to_cycle``
  (time-varying). Whatever doesn't leave a state stays.
- ``views/parameters/markov-reward.yaml``     — :class:`MarkovRewardSet`: a
  state's cost per cycle and utility (per year), for every strategy or one, in every cycle or a range.
- ``views/parameters/markov-hazard.yaml``     — :class:`MarkovHazardSet`: a transition's
  probability from a survival distribution (exponential, Weibull, Gompertz), by time since the start or
  time in the state, in place of a fixed value.
- ``views/parameters/markov-start.yaml``      — :class:`MarkovStartSet`: the
  share of the cohort that starts in each state.
- ``views/parameters/markov-settings.yaml``   — :class:`~latris.schema.settings.MarkovSettings`.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from latris.schema.attributes import EntryBase, _Base

MarkovElement = Literal["state", "strategy"]
MARKOV_ELEMENTS: tuple[str, ...] = ("state", "strategy")


MarkovClock = Literal["model", "state"]  # time since the run started, or time spent in the (from-)state


class _Cycles(EntryBase):
    """Cycles ``from_cycle``–``to_cycle`` (1 is the first; either end open) when a value holds only for some of
    the run; neither: every cycle. Cycle t moves the cohort from time t − 1 to time t. With ``clock`` "state",
    the cycles count the time spent in the state (the transition's from-state, the reward's state): 1 is the first
    cycle after entering it — a tunnel state."""

    from_cycle: int | None = Field(default=None, ge=1)
    to_cycle: int | None = Field(default=None, ge=1)
    clock: MarkovClock = "model"

    @model_validator(mode="after")
    def _ordered(self):  # noqa: ANN202
        if self.from_cycle is not None and self.to_cycle is not None and self.to_cycle < self.from_cycle:
            raise ValueError(f"to_cycle ({self.to_cycle}) is before from_cycle ({self.from_cycle})")
        return self

    @property
    def timed(self) -> bool:
        return self.from_cycle is not None or self.to_cycle is not None

    def covers(self, cycle: int) -> bool:
        return (self.from_cycle or 1) <= cycle <= (self.to_cycle if self.to_cycle is not None else cycle)

    def cycles_text(self) -> str:
        """'cycles 1–2', 'from cycle 3', 'cycle 4'; '' for every cycle."""
        a, b = self.from_cycle, self.to_cycle
        if a is None and b is None:
            return ""
        where = " in the state" if self.clock == "state" else ""
        if b is None:
            return f"from cycle {a}{where}"
        if (a or 1) == b:
            return f"cycle {b}{where}"
        return f"cycles {a or 1}–{b}{where}"


class MarkovTransitionEntry(_Cycles):
    """The probability of moving along an edge (``target_id``) in one cycle."""

    attribute: str = "transition"
    strategy: str | None = None  # a strategy entity id; None: every strategy without its own value
    probability: float = Field(ge=0.0, le=1.0)
    notes: str | None = None


class MarkovTransitionSet(_Base):
    entries: list[MarkovTransitionEntry] = Field(default_factory=list)


HazardDistribution = Literal["exponential", "weibull", "gompertz"]


class MarkovHazardEntry(EntryBase):
    """A transition's (``target_id``) probability from a survival distribution's cumulative hazard H: over the
    cycle from time a to b, p = 1 − exp(−HR × (H(b) − H(a))), time in the model's time units, measured since the
    start (``clock`` "model") or since entering the from-state ("state", a tunnel). H(t) is λt (exponential), λt^γ
    (Weibull, γ the shape) or (λ/γ)(e^(γt) − 1) (Gompertz), λ the ``rate``; HR is the ``hazard_ratio`` (1 when
    not given).

    A strategy's entry may give only a ``hazard_ratio``: that strategy's hazard is then the shared one (the same
    link's entry for every strategy) times the ratio — proportional hazards, as a treatment effect usually is."""

    attribute: str = "hazard"
    strategy: str | None = None
    distribution: HazardDistribution | None = None  # None: a ratio on the shared hazard
    rate: float | None = Field(default=None, gt=0, allow_inf_nan=False)  # λ
    shape: float | None = Field(default=None, allow_inf_nan=False)  # γ: Weibull (> 0), Gompertz (≠ 0)
    hazard_ratio: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    clock: MarkovClock = "model"
    notes: str | None = None

    @model_validator(mode="after")
    def _shape(self):  # noqa: ANN202
        if self.distribution is None:
            if self.rate is not None or self.shape is not None or self.hazard_ratio is None:
                raise ValueError("give a distribution with its rate (and shape), or only a hazard ratio on the "
                                 "shared hazard")
            if self.strategy is None:
                raise ValueError("a hazard ratio alone is one strategy's, on the hazard every strategy shares")
            return self
        if self.rate is None:
            raise ValueError(f"a {self.distribution} hazard needs a rate")
        if self.distribution == "exponential" and self.shape is not None:
            raise ValueError("an exponential hazard has no shape")
        if self.distribution == "weibull" and (self.shape is None or self.shape <= 0):
            raise ValueError("a Weibull hazard needs a shape greater than 0")
        if self.distribution == "gompertz" and (self.shape is None or self.shape == 0):
            raise ValueError("a Gompertz hazard needs a non-zero shape (a zero shape is the exponential)")
        return self

    @property
    def relative(self) -> bool:
        """Only a ratio on the shared hazard."""
        return self.distribution is None

    def cumulative(self, t: float) -> float:
        import math

        rate = float(self.rate)  # type: ignore[arg-type]
        if self.distribution == "exponential":
            return rate * t
        if self.distribution == "weibull":
            return rate * t ** float(self.shape)  # type: ignore[arg-type]
        g = float(self.shape)  # type: ignore[arg-type]
        return rate / g * math.expm1(g * t)

    def increment(self, start: float, end: float, ratio: float | None = None) -> float:
        """The cumulative hazard added between times ``start`` and ``end``, times the ratio (default: this entry's
        own hazard ratio); infinite where it is too large to hold (a steep Gompertz or Weibull late in the run)."""
        import math

        hr = ratio if ratio is not None else (self.hazard_ratio or 1.0)
        try:
            added = hr * (self.cumulative(end) - self.cumulative(start))
        except OverflowError:
            return math.inf
        return math.inf if math.isnan(added) else added

    def probability(self, start: float, end: float, ratio: float | None = None) -> float:
        """The probability of the event between times ``start`` and ``end``, given none before; ``ratio`` (default:
        this entry's own hazard ratio) multiplies the hazard."""
        import math

        return -math.expm1(-self.increment(start, end, ratio))

    def describe(self) -> str:
        hr = f", hazard ratio {self.hazard_ratio:g}" if self.hazard_ratio is not None else ""
        if self.relative:
            return f"the shared hazard{hr}"
        shape = f", shape {self.shape:g}" if self.shape is not None else ""
        since = "time in the state" if self.clock == "state" else "time since the start"
        return f"{self.distribution} hazard, rate {self.rate:g}{shape}{hr}, by {since}"


HAZARD_WORDS = {"rate": "hazard rate", "shape": "hazard shape", "hazard_ratio": "hazard ratio"}


class MarkovHazardSet(_Base):
    entries: list[MarkovHazardEntry] = Field(default_factory=list)


class MarkovRewardEntry(_Cycles):
    """A state's (``target_id``) cost per cycle and utility weight per year."""

    attribute: str = "reward"
    strategy: str | None = None
    cost: float | None = Field(default=None, allow_inf_nan=False)
    utility: float | None = Field(default=None, allow_inf_nan=False)
    notes: str | None = None


class MarkovRewardSet(_Base):
    entries: list[MarkovRewardEntry] = Field(default_factory=list)


class MarkovStartEntry(EntryBase):
    attribute: str = "start"
    proportion: float = Field(ge=0.0, le=1.0)


class MarkovStartSet(_Base):
    entries: list[MarkovStartEntry] = Field(default_factory=list)
