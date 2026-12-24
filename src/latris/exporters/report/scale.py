"""The project's scale of probability words, defined for a report's reader.

A report that words its results for a reader (``PackConfig.results_form``) and uses one of the scale's words
says, in its appendix, what each word means: every band of the scale with its range, the rule Latris applies
where bands meet, overlap or leave a gap, and the published source. All of it is the reader's-form module's own
data (``operations/reader.py``'s ``Scale``), so a new scale needs nothing here.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from latris.operations.reader import Scale

HEADING = "Probability words"


def _pattern(scale: Scale) -> re.Pattern[str]:
    """Any of the scale's words, as a whole word or phrase, in any case; the longest first, so "very likely" is
    found as itself and not only as "likely"."""
    words = sorted({band.word for band in scale.bands}, key=len, reverse=True)
    return re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(w) for w in words) + r")(?![\w-])", re.IGNORECASE)


def uses_a_word(lines: list[str], scale: Scale) -> bool:
    """Whether any of these lines uses one of the scale's words. A scale with no words (``counts``) never is."""
    if not scale.bands:
        return False
    pattern = _pattern(scale)
    return any(pattern.search(line) for line in lines)


def _range(low: int, high: int) -> str:
    return f"{low}%" if low == high else f"{low}–{high}%"


def scale_lines(scale: Scale) -> list[str]:
    """The section defining ``scale``: its bands in a table, its rule at the edges and its reference."""
    out = [
        f"## {HEADING}",
        "",
        f"Where this report puts a word beside a probability, the word is from the {scale.name}. Each word "
        "covers the probabilities below, in whole percent, and is always given with the number it stands for.",
        "",
        "| Word | Probability |",
        "|---|---|",
    ]
    out += [f"| {band.word} | {_range(band.low, band.high)} |" for band in scale.bands]
    out += ["", scale.edges, "", f"Source: {scale.reference}.", ""]
    return out
