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


class _Cycles(EntryBase):
    """Cycles ``from_cycle``–``to_cycle`` (1 is the first; either end open) when a value holds only for some of
    the run; neither: every cycle. Cycle t moves the cohort from time t − 1 to time t."""

    from_cycle: int | None = Field(default=None, ge=1)
    to_cycle: int | None = Field(default=None, ge=1)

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
        if b is None:
            return f"from cycle {a}"
        if (a or 1) == b:
            return f"cycle {b}"
        return f"cycles {a or 1}–{b}"


class MarkovTransitionEntry(_Cycles):
    """The probability of moving along an edge (``target_id``) in one cycle."""

    attribute: str = "transition"
    strategy: str | None = None  # a strategy entity id; None: every strategy without its own value
    probability: float = Field(ge=0.0, le=1.0)
    notes: str | None = None


class MarkovTransitionSet(_Base):
    entries: list[MarkovTransitionEntry] = Field(default_factory=list)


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
