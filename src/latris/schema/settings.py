"""Per-model-type settings — discriminated by model type.

Model-level settings (time horizon, solver choice, discount rate, etc.)
that apply to a whole view, not to individual elements.  Each model type
gets its own settings class with required fields and real validation.

These are schema shells for now — operations and storage will be added
when each model type becomes stable.  Stored at:
``views/settings/{model_type}-settings.yaml``
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from latris.schema._base import SchemaModel
from latris.schema.common import Provenanced


class _Base(SchemaModel):
    """Shared base for this module's models (strict; see ``schema._base``)."""


class _SettingsBase(Provenanced):
    """A model type's settings. They carry the provenance fields like everything else: where they came
    from, whether a person has checked them, and why they are what they are."""


class SDSettings(_SettingsBase):
    """System Dynamics simulation settings."""

    model_type: Literal["sd"] = "sd"
    initial_time: float = 0.0
    final_time: float = 100.0
    dt: float = 0.25
    saveper: float | None = None
    integration_method: Literal["euler", "rk2", "rk4", "adaptive"] = "rk4"
    time_units: str = "years"


class FCMSettings(_SettingsBase):
    """Fuzzy Cognitive Map inference settings (stored at ``views/parameters/fcm-settings.yaml``;
    ``operations/fcm.py``). Inference, a prediction and the tests of the model run with them; a run can
    override one."""

    model_type: Literal["fcm"] = "fcm"
    transfer_function: Literal["sigmoid", "tanh", "step"] = "sigmoid"
    lambda_steepness: float = 1.0
    convergence_threshold: float = 0.001
    max_iterations: int = 100
    # Each factor's own previous activation is added to what its links bring: A ← f(A + A·W), the rule of
    # Stylios & Groumpos (2000, 2004), against Kosko's A ← f(A·W). A factor then keeps some of its level.
    memory: bool = False


class MarkovSettings(_SettingsBase):
    """Markov cohort model settings (stored at ``views/parameters/markov-settings.yaml``).

    ``discount_rate`` applies to costs, ``outcome_discount_rate`` to outcomes (default: the same rate).
    ``wtp`` is the willingness to pay per unit of outcome (e.g. per QALY) used for net benefit.
    ``count_at``, without half-cycle correction: count each cycle's cohort at its start (cycles 0 to N − 1, as
    from the first day) or at its end (cycles 1 to N, after each transition, as Briggs, Claxton & Sculpher's
    teaching models do), discounted from that point.
    """

    model_type: Literal["markov"] = "markov"
    cycle_length: float = Field(default=1.0, gt=0)
    num_cycles: int = Field(default=50, ge=1, le=10_000)
    discount_rate: float = Field(default=0.035, ge=0, le=1)
    outcome_discount_rate: float | None = Field(default=None, ge=0, le=1)
    half_cycle_correction: bool = True
    count_at: Literal["start", "end"] = "start"
    # Tunnel states: how many cycles in a state a value by time in the state can tell apart; after that, the last
    # cycle's values repeat. Default: as many as the run has (exact, but slower for long runs).
    state_time_limit: int | None = Field(default=None, ge=1)
    time_units: Literal["days", "weeks", "months", "years"] = "years"
    wtp: float | None = Field(default=None, ge=0)
    cost_units: str | None = None
    outcome_units: str | None = None

    @model_validator(mode="after")
    def _one_counting(self):  # noqa: ANN202
        if self.half_cycle_correction and self.count_at == "end":
            raise ValueError("half-cycle correction counts the average of each cycle's start and end; count_at "
                             "'end' is for a model without it (turn half-cycle correction off)")
        return self


class BNSettings(_SettingsBase):
    """Discrete Bayesian Network inference settings."""

    model_type: Literal["bn"] = "bn"
    inference_algorithm: Literal["variable_elimination"] = "variable_elimination"
