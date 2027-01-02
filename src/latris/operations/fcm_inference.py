"""FCM inference — matrix-based steady-state computation.

Pure functions — no file I/O, no commits.  Callers load
substrate, weights, and settings, then pass them in.

FCM inference iterates ``A_new[j] = f(Σ_i A[i] × W[i,j])``
(Kosko 1986) until convergence (or max iterations).  Transfer
functions squash the weighted sum into [0, 1].  With
``settings.memory`` the factor's own previous activation is added:
``A_new[j] = f(A[j] + Σ_i A[i] × W[i,j])`` (Stylios & Groumpos 2000,
2004), so a factor keeps some of its level from step to step.

A scenario (factors held at a value) is read against the **baseline**: the same map, settings and starting
values with nothing held. :func:`change_from_baseline` is each factor's level in the scenario less its level
in the baseline, and :func:`trajectory` the run step by step, for a figure.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from latris.schema.model_tests import SERIES_POINTS
from latris.schema.settings import FCMSettings

# ── Protocols ────────────────────────────────────────────────────────


class _HasDirection(Protocol):
    @property
    def id(self) -> str: ...

    @property
    def from_id(self) -> str: ...

    @property
    def to_id(self) -> str: ...


# ── Result dataclass ─────────────────────────────────────────────────


@dataclass(frozen=True)
class FCMInferenceResult:
    """Result of FCM inference to steady state."""

    activations: dict[str, float]
    """Final activation level per entity (entity_id → value in [0,1])."""

    converged: bool
    """True if the system converged within max_iterations."""

    iterations: int
    """Number of iterations performed."""

    history: tuple[dict[str, float], ...]
    """Activation levels at each iteration (including initial state)."""


# ── Transfer functions ───────────────────────────────────────────────


def _sigmoid(x: float, lam: float) -> float:
    """Standard sigmoid: 1 / (1 + e^(-λx))."""
    try:
        return 1.0 / (1.0 + math.exp(-lam * x))
    except OverflowError:
        return 0.0 if lam * x < 0 else 1.0


def _tanh_rescaled(x: float, lam: float) -> float:
    """Hyperbolic tangent rescaled to [0, 1]."""
    return (math.tanh(lam * x) + 1.0) / 2.0


def _step(x: float, _lam: float) -> float:
    """Step function: 1 if x > 0, else 0."""
    return 1.0 if x > 0.0 else 0.0


_TRANSFER_FUNCTIONS = {
    "sigmoid": _sigmoid,
    "tanh": _tanh_rescaled,
    "step": _step,
}


# ── Core inference ───────────────────────────────────────────────────


def fcm_infer(
    edges: Sequence[_HasDirection],
    weights: dict[str, float],
    entity_ids: list[str],
    *,
    initial_activations: dict[str, float] | None = None,
    clamped: dict[str, float] | None = None,
    settings: FCMSettings | None = None,
) -> FCMInferenceResult:
    """Run FCM inference to steady state.

    Parameters
    ----------
    edges
        Graph edges with ``id``, ``from_id``, ``to_id``.
    weights
        Edge ID → weight in [-1, +1].
    entity_ids
        All entity IDs participating in the FCM.
    initial_activations
        Optional starting activation levels (entity_id → value
        in [0, 1]).  Defaults to 0.5 for all entities.
    clamped
        Optional scenario clamps: entity_id → forced activation.
        Clamped nodes keep their value at every iteration.
    settings
        FCM settings (transfer function, λ, convergence threshold,
        max iterations).  Uses defaults if not provided.

    Returns
    -------
    FCMInferenceResult
        Final activations, convergence status, iteration count,
        and full history.
    """
    if settings is None:
        settings = FCMSettings()

    transfer_fn = _TRANSFER_FUNCTIONS.get(settings.transfer_function, _sigmoid)
    lam = settings.lambda_steepness
    threshold = settings.convergence_threshold
    max_iter = settings.max_iterations
    memory = settings.memory
    clamped = clamped or {}

    n = len(entity_ids)
    if n == 0:
        return FCMInferenceResult(
            activations={},
            converged=True,
            iterations=0,
            history=(),
        )

    # Build index mapping
    idx = {eid: i for i, eid in enumerate(entity_ids)}

    # Build weight matrix (row i influences column j)
    # W[i][j] = weight of edge from entity_ids[i] to entity_ids[j]
    W: list[list[float]] = [[0.0] * n for _ in range(n)]
    for e in edges:
        w = weights.get(e.id)
        if w is None:
            continue
        i = idx.get(e.from_id)
        j = idx.get(e.to_id)
        if i is not None and j is not None:
            W[i][j] = w

    # Initial activations
    A = [0.5] * n
    if initial_activations:
        for eid, val in initial_activations.items():
            if eid in idx:
                A[idx[eid]] = val

    # Apply initial clamps
    for eid, val in clamped.items():
        if eid in idx:
            A[idx[eid]] = val

    # Record initial state
    def _snapshot() -> dict[str, float]:
        return {entity_ids[i]: A[i] for i in range(n)}

    history: list[dict[str, float]] = [_snapshot()]

    # Iterate
    converged = False
    iterations = 0
    for iteration in range(max_iter):
        iterations = iteration + 1

        # Compute new activations
        A_new = [0.0] * n
        for j in range(n):
            if entity_ids[j] in clamped:
                A_new[j] = clamped[entity_ids[j]]
            else:
                weighted_sum = sum(A[i] * W[i][j] for i in range(n)) + (A[j] if memory else 0.0)
                A_new[j] = transfer_fn(weighted_sum, lam)

        history.append({entity_ids[i]: A_new[i] for i in range(n)})

        # Check convergence
        max_diff = max(abs(A_new[i] - A[i]) for i in range(n))
        if max_diff < threshold:
            converged = True
            A = A_new
            break

        A = A_new

    return FCMInferenceResult(
        activations={entity_ids[i]: A[i] for i in range(n)},
        converged=converged,
        iterations=iterations,
        history=tuple(history),
    )


# ── A scenario against the baseline, and the run step by step ────────


def change_from_baseline(scenario: FCMInferenceResult, baseline: FCMInferenceResult) -> dict[str, float]:
    """Each factor's final activation in ``scenario`` less its final activation in ``baseline`` (the same map
    with nothing held): how far the scenario moved it, positive for a rise. A held factor has one too: its
    held value less where it settles when it is free."""
    return {i: a - baseline.activations[i] for i, a in scenario.activations.items()}


def trajectory(result: FCMInferenceResult, *, most: int = SERIES_POINTS) -> tuple[list[int], dict[str, list[float]]]:
    """The run step by step: the steps kept (0 is the start) and each factor's activation at them.

    A run of more than ``most`` states is thinned evenly, as a test's series is, always keeping its first
    and last: a picture of the run, not the whole of it."""
    n = len(result.history)
    if n <= most:
        steps = list(range(n))
    else:
        stride = (n - 1) / (most - 1)
        steps = sorted({round(k * stride) for k in range(most)} | {n - 1})
    return steps, {i: [result.history[s][i] for s in steps] for i in (result.history[0] if n else {})}
