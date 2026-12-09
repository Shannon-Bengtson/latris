"""Does a link's polarity agree with the simulation? (latris#122)

A model that is both a loop map and a simulation says two things about a link: its polarity ('+' or
'−') and its target's equation. This module reads the second and compares it with the first:

- **An information link** x → z whose target has an equation that reads x: the sign of z's equation
  with respect to x at the baseline (the initial time, every stock at its initial value, every other
  input held), by a central finite difference through the compiled model. A '+' link whose target
  falls as its source rises, or a '−' one whose target rises, disagrees.
- **A link from a flow to its stock**: a flow that fills the stock raises it, one that drains it
  lowers it. A '+' link from a draining flow, or a '−' one from a filling flow, disagrees.

The sign is local: an equation whose slope changes sign (a hump, a threshold) is read where the run
starts. A link whose sign can't be told there (no slope, an equation that fails or gives a
non-finite value nearby, a source the equation reads only through a SMOOTH or DELAY) is left alone:
this reports disagreements, never guesses. A model that can't be evaluated at its start still has its
flow links read. Pure apart from evaluating the model; ``operations/sd.py`` loads the project.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

from latris.operations.checks.coherence import SignConflict
from latris.operations.sd_inference import SDModel, baseline_names, evaluate_variable
from latris.schema.substrate import MECHANISM_EDGE_KINDS

_STEP = 1e-6  # the finite difference's step, relative to the source's value (absolute when it is zero)
_FLAT = 1e-10  # a change in the target smaller than this, relative to its size, is no change


def _magnitude(value: Any) -> float:
    return float(getattr(value, "magnitude", value))


def _shifted(value: Any, sign: int) -> Any:
    size = abs(_magnitude(value))
    step = size * _STEP if size else _STEP
    if hasattr(value, "units"):
        return value + type(value)(sign * step, value.units)
    return value + sign * step


def equation_sign(model: SDModel, source: str, target: str, names: dict[str, Any]) -> int | None:
    """+1 if ``target``'s equation rises with ``source`` at ``names``, −1 if it falls, 0 if it doesn't
    move, None if it can't be told (the equation doesn't read ``source``, or fails beside it)."""
    slug = model.slugs.get(source)
    if target not in model.equations or slug is None or slug not in model.equations[target].names:
        return None
    here = names[slug]

    def at(value: Any) -> float | None:
        trial = dict(names)
        trial[slug] = value
        try:
            return _magnitude(evaluate_variable(model, target, trial))
        except Exception:  # noqa: BLE001 — outside the equation's domain (a log at zero): no reading there
            return None

    centre, up, down = at(here), at(_shifted(here, +1)), at(_shifted(here, -1))
    if centre is None or not math.isfinite(centre):
        return None
    up = up if up is not None and math.isfinite(up) else None
    down = down if down is not None and math.isfinite(down) else None
    if up is not None and down is not None:
        change = up - down
    elif up is not None:
        change = up - centre
    elif down is not None:
        change = centre - down
    else:
        return None
    if not math.isfinite(change):
        return None
    if abs(change) <= _FLAT * max(abs(centre), abs(up or 0.0), abs(down or 0.0), 1e-300):
        return 0
    return 1 if change > 0 else -1


def _word(polarity: str) -> str:
    return "'+'" if polarity == "+" else "'−'"


def conflicts(
    model: SDModel, edges: Iterable[Any], polarity: dict[str, str], labels: dict[str, str]
) -> list[SignConflict]:
    """The links among ``edges`` whose polarity (``polarity``: link id → '+' / '-') the model contradicts."""
    names: dict[str, Any] | None = None
    unreadable = False  # the model can't be evaluated at its start: equation signs can't be read, flows still can
    stocks = set(model.stocks)
    out: list[SignConflict] = []
    for e in edges:
        pol = polarity.get(e.id)
        if pol not in ("+", "-") or e.kind not in MECHANISM_EDGE_KINDS:
            continue
        a, b = labels.get(e.from_id, e.from_id), labels.get(e.to_id, e.to_id)
        expected = 1 if pol == "+" else -1
        if e.to_id in stocks:
            fills = e.from_id in model.inflows.get(e.to_id, [])
            drains = e.from_id in model.outflows.get(e.to_id, [])
            if fills == drains:
                continue  # not one of the stock's flows (or, oddly, both)
            if (1 if fills else -1) != expected:
                out.append(SignConflict(e.id, pol, (
                    f"{a} → {b} is marked {_word(pol)} but {a} {'fills' if fills else 'drains'} {b}, so it "
                    f"{'raises' if fills else 'lowers'} it: the loop map and the stock-and-flow structure "
                    "say opposite things.")))
            continue
        if unreadable:
            continue
        if names is None:
            try:
                names = baseline_names(model)
            except Exception:  # noqa: BLE001 — the model can't be evaluated at its start; nothing to compare
                unreadable = True
                continue
        sign = equation_sign(model, e.from_id, e.to_id, names)
        if sign in (None, 0) or sign == expected:
            continue
        out.append(SignConflict(e.id, pol, (
            f"{a} → {b} is marked {_word(pol)} but {b}'s equation {'rises' if sign > 0 else 'falls'} as "
            f"{a} rises (at the start of the run, its other inputs held): the link's polarity and the "
            "simulation say opposite things.")))
    return out
