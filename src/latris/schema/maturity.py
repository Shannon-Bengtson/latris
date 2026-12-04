"""The one ladder: how far a thing has been accepted.

Three rungs, the same on every thing: proposed (nobody has confirmed it), checked (a person has, and
the thing's ``checked`` says who and when), signed off (a standing sign-off is about it). The rung is
read, never stored: ``operations/maturity.py`` computes it from ``checked`` and the sign-offs, so
nothing can say "signed off" after its sign-off lapsed or was withdrawn.

Design: ``docs/engineering/PROVENANCE.md`` → "One ladder".
"""

from __future__ import annotations

from typing import Literal

from latris.schema._base import SchemaModel

Maturity = Literal["proposed", "checked", "signed-off"]

MATURITY_ORDER: tuple[Maturity, ...] = ("proposed", "checked", "signed-off")

# What a reader is shown for each rung.
RUNG_WORDS: dict[str, str] = {"proposed": "proposed", "checked": "checked", "signed-off": "signed off"}


class MaturityBadges(SchemaModel):
    """Derived facts about an artifact, computed at fetch time.

    Never persisted. The canonical source for each badge is the
    related store (EvidenceLink, Challenge, FloatSet, formalism
    field, Prediction). Surfaced in the GUI as small icons next to
    the maturity chip — passive signal, not a workflow click.
    """

    has_evidence: bool = False
    has_challenges: bool = False
    has_formalism: bool = False
    has_quantification: bool = False
    has_confirmed_prediction: bool = False
