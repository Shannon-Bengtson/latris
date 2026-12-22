"""The reader's form: numbers worded for someone who has to decide something.

A result's summary and claims are written for someone checking the analysis ("rank correlation +0.79",
"0.2676 to 3.5 kt"). This module is the one place that turns an exact number into what a reader is
shown. Every function is pure and deterministic: the same number always gets the same words, and the
words never say more than the number does.

- :func:`rounded` — a number at the precision its spread supports: two significant figures unless
  the interval needs more to tell its ends apart, units attached.
- :func:`count` — a probability as a count with the group named, beside the percentage:
  "about 84 in 100 patients with both signs (84%)".
- :func:`spread` — a range in words: "most likely about 41 kt; 95 in 100 runs fall between 28 and 55".
- :func:`change` — a change as an absolute, the relative figure only beside it:
  "from 2 in 100 to 4 in 100 (twice as likely)".
- :func:`worded` — a word beside a probability, always with the number: "likely (80%)". The word
  comes from a published scale in :data:`SCALES`; :func:`word` gives the word alone.
- :func:`chance` — the count, its percentage and the scale's word together:
  "about 27 in 100 cases (27%, unlikely)".
- :func:`points` — a difference between two probabilities in percentage points: "1.8 percentage points".
- :func:`frequency` — how often something happens, as a count over a round number of years:
  "about 5 times in 100 years"; "about 2.5 times a year" from once a year up.
- :func:`out_of` — the round number of cases a probability is best counted out of (100, 1,000, …).
- :func:`given` — a number someone set (a threshold), shown as they gave it, never rounded.

**The scales are data.** Each :class:`Scale` holds its bands in whole percent, its definition, its
reference, and how a number on a boundary or outside every band is worded. Adding one is one entry
in ``_SCALES`` (and, when it brings words no other scale uses, those words in the trace API's ``Verdict``
in ``operations/specs/toc.py``, which a test holds to this registry); the methods registry
(``operations/foundations.py``) lists each from here.

**A project words every probability on one scale.** Its choice is ``ProjectFoundation.probability_scale``
(:data:`DEFAULT_SCALE` when nothing was chosen). A function given no scale uses the one in force:
:func:`using` puts a project's in force for a block, and the places that word results for a project's reader
(a result shown, the report's results, the interpretation's claims, process tracing) do so around their work,
with :func:`for_project`. So a result is worded on the scale chosen when it is read, never when it was run.

**A word is that of the percentage shown.** The band is looked up for the whole percent a reader sees
(80.4% is shown as 80%, and worded as 80%), so the word and the number beside it can't disagree.

Nothing here knows a model type, and nothing calls an AI. docs/engineering/REPORT-SURFACE.md →
"The reader's form" has the rules and the reasons.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal
from typing import TYPE_CHECKING, Literal

from latris.operations import units as unit_text
from latris.schema.project import DEFAULT_PROBABILITY_SCALE

if TYPE_CHECKING:
    from pathlib import Path

DEFAULT_SCALE = DEFAULT_PROBABILITY_SCALE  # "icd203": the scale of a project that has chosen none
FIGURES = 2  # significant figures a reader is shown, unless an interval needs more
MAX_FIGURES = 6  # never more than this, however narrow the interval
# A count is given out of the smallest of these that is close enough to the probability.
DENOMINATORS = (100, 1_000, 10_000, 100_000, 1_000_000)
# "Close enough": the count is within this share of the probability (or of its complement, whichever
# is smaller), so 1.2% is "12 in 1,000" and never "1 in 100".
COUNT_TOLERANCE = Decimal("0.05")
MOST_TIMES = 1_000  # a ratio past this is said as a bound: "more than 1,000 times as likely"


@dataclass(frozen=True)
class Band:
    """One word of a scale and the whole percentages it covers, both ends included."""

    word: str
    low: int
    high: int


@dataclass(frozen=True)
class Scale:
    """A published scale of probability words.

    ``pick`` says which band a percentage in more than one band takes: ``"toward_even"`` the band
    nearer an even chance (the less extreme word), ``"narrowest"`` the narrowest band it falls in
    (ties toward an even chance). ``edges`` says the same to a reader, with what happens outside
    every band. A scale with no bands (``counts``) gives no word.
    """

    id: str
    name: str
    definition: str
    reference: str
    bands: tuple[Band, ...]
    pick: Literal["toward_even", "narrowest"]
    edges: str


_SCALES: tuple[Scale, ...] = (
    Scale(
        id="icd203",
        name="ICD 203 expressions of likelihood",
        definition=(
            "The seven expressions of likelihood US intelligence analysis is written in, each tied to a band of "
            "probability: almost no chance (1–5%), very unlikely (5–20%), unlikely (20–45%), roughly even chance "
            "(45–55%), likely (55–80%), very likely (80–95%), almost certain (95–99%)."
        ),
        reference=(
            "Office of the Director of National Intelligence (2015), *Intelligence Community Directive 203: "
            "Analytic Standards*, section D.6.e(2)(a), the table of expressions of likelihood or probability"
        ),
        bands=(
            Band("almost no chance", 1, 5),
            Band("very unlikely", 5, 20),
            Band("unlikely", 20, 45),
            Band("roughly even chance", 45, 55),
            Band("likely", 55, 80),
            Band("very likely", 80, 95),
            Band("almost certain", 95, 99),
        ),
        pick="toward_even",
        edges=(
            "Neighbouring bands share an edge in the source (5%, 20%, 45%, 55%, 80%, 95%); a number on one takes "
            "the word nearer an even chance, so 80% is likely and 20% is unlikely, and a probability and its "
            "complement get matching words. The scale stops at 1% and 99%: below 1% the word stays almost no "
            "chance and above 99% almost certain, and the number beside it says how far."
        ),
    ),
    Scale(
        id="ipcc",
        name="IPCC likelihood scale",
        definition=(
            "The calibrated likelihood terms of the Intergovernmental Panel on Climate Change: virtually certain "
            "(99–100%), extremely likely (95–100%), very likely (90–100%), likely (66–100%), more likely than not "
            "(over 50%), about as likely as not (33–66%), unlikely (0–33%), very unlikely (0–10%), extremely "
            "unlikely (0–5%), exceptionally unlikely (0–1%)."
        ),
        reference=(
            "Mastrandrea et al. (2010), *Guidance Note for Lead Authors of the IPCC Fifth Assessment Report on "
            "Consistent Treatment of Uncertainties*, Table 1 (the likelihood scale) and its note on the "
            "additional terms; used unchanged in the Sixth Assessment Report"
        ),
        bands=(
            Band("exceptionally unlikely", 0, 1),
            Band("extremely unlikely", 0, 5),
            Band("very unlikely", 0, 10),
            Band("unlikely", 0, 33),
            Band("about as likely as not", 33, 66),
            Band("more likely than not", 51, 100),
            Band("likely", 66, 100),
            Band("very likely", 90, 100),
            Band("extremely likely", 95, 100),
            Band("virtually certain", 99, 100),
        ),
        pick="narrowest",
        edges=(
            "The bands overlap, so a number takes the word of the narrowest band it falls in: 97% is extremely "
            "likely, not merely likely. Where two bands are equally narrow (33%) it takes the one nearer an even "
            "chance. Read this way, more likely than not is never the narrowest band, so it is in the scale as "
            "published and never chosen. The bands cover 0% to 100%, so no number falls outside them."
        ),
    ),
    Scale(
        id="counts",
        name="Counts, with no word",
        definition=(
            "No word at all: the probability as a count out of a round number of cases, with the percentage "
            "beside it (\"about 84 in 100 (84%)\")."
        ),
        reference=(
            "Gigerenzer & Hoffrage (1995), \"How to improve Bayesian reasoning without instruction: frequency "
            "formats\", *Psychological Review* 102(4); Gigerenzer, Gaissmaier, Kurz-Milcke, Schwartz & Woloshin "
            "(2007), \"Helping doctors and patients make sense of health statistics\", *Psychological Science in "
            "the Public Interest* 8(2)"
        ),
        bands=(),
        pick="toward_even",
        edges="There are no bands, so no boundary and nothing outside them.",
    ),
)

SCALES: dict[str, Scale] = {s.id: s for s in _SCALES}


def scale(scale_id: str | None = None) -> Scale:
    """The scale with this id (the one in force when none is named); a ``ValueError`` naming the known ones
    otherwise."""
    scale_id = scale_id or current()
    try:
        return SCALES[scale_id]
    except KeyError:
        raise ValueError(f"unknown scale {scale_id!r}; the scales are: {', '.join(SCALES)}") from None


_IN_FORCE: ContextVar[str | None] = ContextVar("probability_scale", default=None)


def current() -> str:
    """The id of the scale in force: the one :func:`using` set, else :data:`DEFAULT_SCALE`."""
    return _IN_FORCE.get() or DEFAULT_SCALE


@contextmanager
def using(scale_id: str | None) -> Iterator[Scale]:
    """Put a scale in force for the block (``None``: the default), so every function here given no scale
    words with it. A scale the registry doesn't hold is refused before anything is worded."""
    chosen = scale(scale_id or DEFAULT_SCALE)
    token = _IN_FORCE.set(chosen.id)
    try:
        yield chosen
    finally:
        _IN_FORCE.reset(token)


def for_project(root: Path | None = None) -> str:
    """The scale a project words its probabilities on: its foundation's ``probability_scale``."""
    from latris.repo.project import require_project
    from latris.repo.yaml_io import load_model
    from latris.schema import ProjectFoundation

    return load_model(ProjectFoundation, require_project(root).project_yaml).probability_scale


# ── numbers ──────────────────────────────────────────────────────────


def _decimal(value: float, what: str = "a number") -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{what} must be a finite number, not {value!r}")
    return Decimal(repr(value))


def _to_figures(d: Decimal, figures: int) -> Decimal:
    """``d`` at ``figures`` significant figures (half to even, on the number as written)."""
    if d.is_zero():
        return Decimal(0)
    return d.quantize(Decimal(1).scaleb(d.adjusted() - figures + 1), rounding=ROUND_HALF_EVEN)


def _text(d: Decimal) -> str:
    """A decimal as a reader sees it: thousands separated, no exponent, no negative zero."""
    if d.is_zero():
        d = abs(d)
    return format(d, ",f")


def _figures_for(low: Decimal, high: Decimal) -> int:
    """How many significant figures tell ``low`` and ``high`` apart: two, or more for a narrow interval."""
    figures = FIGURES
    while low != high and figures < MAX_FIGURES and _to_figures(low, figures) == _to_figures(high, figures):
        figures += 1
    return figures


def _interval(low: float, high: float) -> tuple[Decimal, Decimal]:
    lo, hi = _decimal(low, "the low end"), _decimal(high, "the high end")
    if lo > hi:
        raise ValueError(f"the low end ({low!r}) is above the high end ({high!r})")
    return lo, hi


def rounded(value: float, *, low: float | None = None, high: float | None = None, units: str | None = None) -> str:
    """``value`` as a reader is shown it: two significant figures, or as many as it takes to tell the ends
    of its interval apart (never more than six), with its units.

    ``rounded(41.27, units="kt")`` is "41 kt"; ``rounded(41.27, low=41.1, high=41.4)`` is "41.3".
    Rounding is half to even on the number as written, and never changes which side of another number
    a value is on, so a value inside its interval is still inside it once all three are rounded.
    """
    if (low is None) != (high is None):
        raise ValueError("give both ends of the interval, or neither")
    d = _decimal(value)
    figures = FIGURES
    if low is not None and high is not None:
        lo, hi = _interval(low, high)
        if not lo <= d <= hi:
            raise ValueError(f"{value!r} is outside its interval ({low!r} to {high!r})")
        figures = _figures_for(lo, hi)
    text = _text(_to_figures(d, figures))
    return unit_text.with_units(text, units) if units else text


# ── probabilities ────────────────────────────────────────────────────


def _probability(p: float, what: str = "a probability") -> Decimal:
    d = _decimal(p, what)
    if not 0 <= d <= 1:
        raise ValueError(f"{what} must be between 0 and 1, not {p!r}")
    return d


def whole_percent(p: float) -> int:
    """The whole percentage a reader is shown for ``p`` (the same rounding as ``f"{p:.0%}"``)."""
    _probability(p)
    return int(f"{p:.0%}"[:-1])


def percent(p: float) -> str:
    """``p`` as a whole percentage. A probability that isn't 0 or 1 is never shown as "0%" or "100%":
    it is "less than 1%" or "more than 99%"."""
    shown = whole_percent(p)
    if shown == 0 and p > 0:
        return "less than 1%"
    if shown == 100 and p < 1:
        return "more than 99%"
    return f"{shown}%"


def _toward_even(band: Band) -> float:
    return abs((band.low + band.high) / 2 - 50)


def word(p: float, scale_id: str | None = None) -> str | None:
    """The scale's word for ``p`` (the scale in force when none is named), or ``None`` for a scale with no
    words (``counts``).

    The band is that of the whole percentage shown for ``p``. In more than one band, the scale's own
    rule picks (``Scale.pick``); outside every band, the nearest band's word.
    """
    chosen = scale(scale_id)
    if not chosen.bands:
        return None
    shown = whole_percent(p)
    inside = [b for b in chosen.bands if b.low <= shown <= b.high]
    if not inside:
        return min(chosen.bands, key=lambda b: min(abs(shown - b.low), abs(shown - b.high))).word
    if chosen.pick == "narrowest":
        return min(inside, key=lambda b: (b.high - b.low, _toward_even(b))).word
    return min(inside, key=_toward_even).word


def worded(p: float, scale_id: str | None = None, *, group: str | None = None) -> str:
    """A word beside the probability, always with the number: "likely (80%)". The ``counts`` scale has
    no word, so it gives the count and the percentage (:func:`count`), for ``group`` when one is named."""
    said = word(p, scale_id)
    if said is None:
        return count(p, group)
    return f"{said} ({percent(p)})"


def _counted(p: Decimal, denominator: int) -> Decimal:
    return (p * denominator).quantize(Decimal(1), rounding=ROUND_HALF_EVEN)


def _close_enough(p: Decimal, denominator: int) -> bool:
    """Whether a count out of ``denominator`` says ``p`` without misleading: never "0 in" or "all of" for a
    probability strictly between 0 and 1, and within ``COUNT_TOLERANCE`` of it or of its complement."""
    c = _counted(p, denominator)
    if p in (0, 1):
        return True
    if c in (0, denominator):
        return False
    return abs(c / denominator - p) <= COUNT_TOLERANCE * min(p, 1 - p)


def _denominator(*ps: Decimal) -> int:
    """The smallest denominator that says every one of ``ps`` closely enough; the largest if none does."""
    return next((d for d in DENOMINATORS if all(_close_enough(p, d) for p in ps)), DENOMINATORS[-1])


def _count_text(p: Decimal, denominator: int) -> str:
    """"84 in 100", "about 84 in 100", or, past the largest denominator, "fewer than 1 in 1,000,000"."""
    c = _counted(p, denominator)
    if c == 0 and p > 0:
        return f"fewer than 1 in {denominator:,}"
    if c == denominator and p < 1:
        return f"more than {denominator - 1:,} in {denominator:,}"
    return f"{'' if c == p * denominator else 'about '}{int(c):,} in {denominator:,}"


def _count_percent(p: Decimal, denominator: int) -> str:
    """The percentage that the count out of ``denominator`` is, so the two always agree."""
    c = _counted(p, denominator)
    smallest = _text(Decimal(100) / denominator)
    if c == 0 and p > 0:
        return f"less than {smallest}%"
    if c == denominator and p < 1:
        return f"more than {_text(Decimal(100) - Decimal(100) / denominator)}%"
    return f"{_text((c * 100 / denominator).normalize())}%"


def count(p: float, group: str | None = None) -> str:
    """A probability as a count, with the group named, beside the percentage:
    "about 84 in 100 patients with both signs (84%)".

    Out of 100 where that says it closely enough (within 5% of the probability or of its complement,
    whichever is smaller), otherwise out of 1,000 and so on up to a million: 1.2% is "12 in 1,000 (1.2%)".
    "about" marks a count that was rounded. The percentage is the count's own, so the two agree.
    """
    d = _probability(p)
    denominator = _denominator(d)
    named = f" {group.strip()}" if group and group.strip() else ""
    return f"{_count_text(d, denominator)}{named} ({_count_percent(d, denominator)})"


_FRACTIONS = {2: "half", 3: "a third", 4: "a quarter", 5: "a fifth", 10: "a tenth"}


def _ratio(before: Decimal, after: Decimal) -> Decimal:
    return _to_figures(after / before, FIGURES)


def relative(before: float, after: float) -> str | None:
    """How many times as likely ``after`` is than ``before``, in words: "twice as likely", "about 1.5 times
    as likely", "half as likely", "no change"; past a thousand times either way, a bound ("more than 1,000
    times as likely"). ``None`` when either is 0, where a ratio says nothing."""
    b, a = _probability(before, "the probability before"), _probability(after, "the probability after")
    if b == 0 or a == 0:
        return None
    if a == b:
        return "no change"
    exact, ratio = a / b, _ratio(b, a)
    if exact > MOST_TIMES:
        return f"more than {MOST_TIMES:,} times as likely"
    if exact * MOST_TIMES < 1:
        return f"less than a {MOST_TIMES:,}th as likely"
    about = "" if ratio == exact else "about "
    if ratio == 1:
        return "about the same"
    if ratio == 2:
        return f"{about}twice as likely"
    if ratio < 1:
        inverse = _to_figures(b / a, FIGURES)
        if inverse == inverse.to_integral_value() and int(inverse) in _FRACTIONS:
            return f"{'' if inverse == b / a else 'about '}{_FRACTIONS[int(inverse)]} as likely"
    return f"{about}{_text(ratio.normalize())} times as likely"


def change(before: float, after: float, group: str | None = None) -> str:
    """A change in a probability as an absolute, the relative figure only beside it:
    "from 2 in 100 to 4 in 100 (twice as likely)".

    Both counts are out of the same number, the smallest that says each closely enough (:func:`count`)
    and whose two counts stand in the ratio the relative figure states, so the sentence agrees with
    itself. Where no number up to a million does both (two probabilities of a few in a million), the
    counts are out of a million and the relative figure is given only if those counts bear it out.
    """
    b, a = _probability(before, "the probability before"), _probability(after, "the probability after")

    def agrees(denominator: int) -> bool:
        cb, ca = _counted(b, denominator), _counted(a, denominator)
        if 0 in (b, a) or 0 in (cb, ca):
            return True
        return _ratio(cb, ca) == _ratio(b, a) and (cb == ca) == (b == a)

    found = next((d for d in DENOMINATORS if _close_enough(b, d) and _close_enough(a, d) and agrees(d)), None)
    denominator = found or DENOMINATORS[-1]
    said = relative(before, after) if agrees(denominator) else None
    named = f" {group.strip()}" if group and group.strip() else ""
    text = f"from {_count_text(b, denominator)} to {_count_text(a, denominator)}{named}"
    return f"{text} ({said})" if said else text


def spread(central: float, low: float, high: float, *, level: float = 0.95, units: str | None = None,
           draws: str = "runs") -> str:
    """A range in words: "most likely about 41 kt; 95 in 100 runs fall between 28 and 55".

    ``level`` is the share of ``draws`` the interval holds (0.95 for a 95% interval), given as a count
    (:func:`count`'s, so 95.1% is "about 95 in 100"). The three numbers are rounded alike
    (:func:`rounded`), so the central one stays between the ends; "about" marks a central value, or a
    level, that was rounded.
    """
    lo, hi = _interval(low, high)
    mid = _decimal(central, "the central value")
    if not lo <= mid <= hi:
        raise ValueError(f"the central value {central!r} is outside its interval ({low!r} to {high!r})")
    share = _probability(level, "the level")
    if not 0 < share < 1:
        raise ValueError(f"the level must be between 0 and 1, not {level!r}")
    figures = _figures_for(lo, hi)
    shown = _to_figures(mid, figures)
    middle = f"{'' if shown == mid else 'about '}{_text(shown)}"
    centre = unit_text.with_units(middle, units) if units else middle
    return f"most likely {centre}; {between(low, high, level=level, draws=draws)}"


def whole(n: int) -> str:
    """A count of things (runs, cycles) as a reader is shown it: in full, thousands set apart ("2,000").
    Never rounded: it is how many there were, not a measured value."""
    if isinstance(n, bool) or int(n) != n:
        raise ValueError(f"a count is a whole number, not {n!r}")
    return f"{int(n):,}"


def between(low: float, high: float, *, level: float = 0.95, draws: str = "runs") -> str:
    """An interval alone, in :func:`spread`'s words: "95 in 100 runs fall between 28 and 55". For a central
    value that isn't inside it (the mean of a skewed run, say), said apart from it."""
    lo, hi = _interval(low, high)
    share = _probability(level, "the level")
    if not 0 < share < 1:
        raise ValueError(f"the level must be between 0 and 1, not {level!r}")
    figures = _figures_for(lo, hi)
    held = _count_text(share, _denominator(share))
    return f"{held} {draws} fall between {_text(_to_figures(lo, figures))} and {_text(_to_figures(hi, figures))}"


def chance(p: float, group: str | None = None, scale_id: str | None = None) -> str:
    """A probability as a count with its group named, then its percentage and the scale's word:
    "about 27 in 100 cases (27%, unlikely)". The ``counts`` scale has no word, so it is :func:`count`'s.
    The word is that of the count's own percentage, so the two can't disagree."""
    d = _probability(p)
    denominator = _denominator(d)
    counted = _counted(d, denominator)
    shown = d if d in (0, 1) or counted in (0, denominator) else counted / denominator
    said = word(float(shown), scale_id)
    if said is None:
        return count(p, group)
    named = f" {group.strip()}" if group and group.strip() else ""
    return f"{_count_text(d, denominator)}{named} ({_count_percent(d, denominator)}, {said})"


def points(difference: float) -> str:
    """A difference between two probabilities (``0.018`` for 1.8 points), without its sign, in percentage
    points at two significant figures, as :func:`rounded` gives a number: "1.8 percentage points",
    "1.0 percentage points"; "no difference" for 0."""
    d = _decimal(difference, "a difference")
    if not -1 <= d <= 1:
        raise ValueError(f"a difference between probabilities lies between -1 and 1, not {difference!r}")
    if d == 0:
        return "no difference"
    return f"{_text(_to_figures(abs(d) * 100, FIGURES))} percentage points"


def out_of(p: float) -> int:
    """The round number of cases :func:`count` would count ``p`` out of: 100 where that says it closely
    enough, otherwise 1,000 and so on up to a million."""
    return _denominator(_probability(p))


def frequency(per: float, unit: str = "year") -> str:
    """How often something happens, ``per`` times a ``unit``, as a reader is shown it.

    Less than once a ``unit``: a count over a round number of them, the smallest of :data:`DENOMINATORS`
    whose count is within 5% of the frequency, "about" marking a rounded count: 0.048 a year is "about 5
    times in 100 years", 0.0012 "about 12 times in 10,000 years"; below one in a million, "less than once
    in 1,000,000 years". From once a ``unit`` up, the number at two significant figures: "about 2.5 times
    a year". A frequency isn't a probability, so it gets no percentage and no word from a scale.
    """
    d = _decimal(per, "a frequency")
    if d < 0:
        raise ValueError(f"a frequency can't be negative, not {per!r}")
    if d == 0:
        return f"never, at the rates given (0 times a {unit})"
    if d >= 1:
        shown = _to_figures(d, FIGURES)
        about = "" if shown == d else "about "
        return f"{about}{'once' if shown == 1 else _text(shown.normalize()) + ' times'} a {unit}"
    for denominator in DENOMINATORS:
        c = (d * denominator).quantize(Decimal(1), rounding=ROUND_HALF_EVEN)
        if c >= 1 and abs(c / denominator - d) <= COUNT_TOLERANCE * d:
            about = "" if c == d * denominator else "about "
            times = "once" if c == 1 else f"{int(c):,} times"
            return f"{about}{times} in {denominator:,} {unit}s"
    return f"less than once in {DENOMINATORS[-1]:,} {unit}s"


def given(value: float, units: str | None = None) -> str:
    """A number someone set, such as a threshold, as they gave it: thousands separated, never rounded, so
    the reader sees the very number that was asked about."""
    text = _text(_decimal(value).normalize())
    return unit_text.with_units(text, units) if units else text
