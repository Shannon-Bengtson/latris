"""The checks every reader's form of a result is held to (#408), shared by the reader's-form tests of the
model types and shared analyses that aren't probability model types.

A reader's summary or claim is held to four rules:

- no statistics term a reader isn't expected to know (:data:`STATS_TERMS`), and no ``P(`` or ``|``
  notation;
- no number with more digits than the rounding rule allows: a count out of one of the reader's form's
  denominators, and that count's percentage, carry what the denominator needs; any other number has at
  most three significant figures (two, or one more to tell the ends of a range apart);
- every number can be derived from the technical payload: as it is (rounded to the figures it is shown
  with), as a percentage, a count out of a denominator, a ratio of two of its probabilities, the share one
  positive value is of another as a percentage, the difference of two of its values, or one of the reader's
  form's fixed numbers (its denominators, a 95% or 90% interval's "95 in 100" or "90 in 100").

A claim an interpretation section works out from the model itself, not from a recorded result (#464), has no
payload to derive its numbers from: it is held to the first two (:func:`check_words`).
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from latris.operations import reader
from latris.operations.result_claims import reader_for

# Words a reader's claim never uses: the statistic stays in the technical form.
STATS_TERMS = ("rank correlation", "betweenness", "percentile", "sobol", "elasticity", "spearman",
               "first-order index", "total-order index", "eigenvector", "centrality", "standard error",
               "p-value", "confidence interval", "fussell")

_NUMBER = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?")
_COUNT = re.compile(r"(\d[\d,]*) in (\d[\d,]*)(?:[^(]*?\((?:less than |more than )?(\d[\d.]*)%)?")


def _numbers(value: Any) -> list[float]:
    if isinstance(value, bool):
        return []
    if isinstance(value, int | float):
        return [float(value)] if math.isfinite(value) else []
    if isinstance(value, dict):
        return [n for v in value.values() for n in _numbers(v)]
    if isinstance(value, list | tuple):
        return [n for v in value for n in _numbers(v)]
    return []


def _names(value: Any) -> set[str]:
    """Every text in the payload (factor names, units, scenario names): digits inside them aren't numbers
    the reader's form wrote."""
    if isinstance(value, str):
        return {value}
    if isinstance(value, dict):
        return {k for k in value if isinstance(k, str)} | {n for v in value.values() for n in _names(v)}
    if isinstance(value, list | tuple):
        return {n for v in value for n in _names(v)}
    return set()


def _without_names(text: str, payload: Any) -> str:
    for name in sorted(_names(payload), key=len, reverse=True):
        if len(name) > 1 and any(c.isdigit() for c in name):
            text = text.replace(name, " ")
    return text


def _tolerance(shown: str) -> float:
    """How far the number a reader sees may be from the payload's. A whole number of more than two figures
    may have been rounded to two ("20,000" is 20,489 so rounded): its trailing zeros past the first two
    figures aren't figures, so it may be off by half the last one that is. A number with a decimal point is
    held to half its last place."""
    digits = shown.replace(",", "").lstrip("-")
    places = len(digits.split(".")[1]) if "." in digits else 0
    zeros = 0 if "." in digits or set(digits) <= {"0"} else len(digits) - len(digits.rstrip("0"))
    zeros = min(zeros, max(0, len(digits) - reader.FIGURES))
    return 0.5 * 10 ** (zeros - places) * (1 + 1e-9)


def derivable(shown: str, payload: dict[str, Any]) -> bool:
    n = abs(float(shown.replace(",", "")))
    tolerance = _tolerance(shown)
    if n in {float(d) for d in reader.DENOMINATORS} | {95.0, 90.0, 1.0, 99.0}:
        return True
    values = _numbers(payload)
    scales = (1, 100, *reader.DENOMINATORS)
    if any(abs(abs(v) * s - n) <= tolerance for v in values for s in scales):
        return True
    probabilities = [v for v in values if 0 < v <= 1]
    if any(abs(a / b - n) <= tolerance for a in probabilities for b in probabilities):
        return True
    positive = [abs(v) for v in values if v]
    if any(a <= b and abs(a / b * 100 - n) <= tolerance for a in positive for b in positive):
        return True
    return any(abs(abs(a - b) - n) <= tolerance for a in values for b in values)


def figures(shown: str) -> int:
    digits = shown.replace(",", "").replace(".", "").lstrip("-").lstrip("0")
    return len(digits.rstrip("0")) if "." not in shown else len(digits)


def check_words(text: str, names: Any, kind: str = "") -> str:
    """The first two rules, which need no payload: no statistics term or notation, and no number with more
    digits than a reader is given. ``names`` holds the texts whose digits aren't numbers (factor names); gives
    the text without them."""
    lowered = text.lower()
    assert "P(" not in text and "|" not in text, f"{kind}: notation in {text!r}"
    for term in STATS_TERMS:
        assert term not in lowered, f"{kind}: the statistics term {term!r} in {text!r}"
    plain = _without_names(text, names)
    for count, denominator, _ in _COUNT.findall(plain):
        assert int(denominator.replace(",", "")) in reader.DENOMINATORS, f"{kind}: {count} in {denominator}"
    for shown in _NUMBER.findall(_COUNT.sub(" ", plain)):
        assert figures(shown) <= 3, f"{kind}: {shown} has more digits than a reader is given, in {text!r}"
    return plain


def check_text(text: str, payload: dict[str, Any], kind: str = "") -> None:
    plain = check_words(text, payload, kind)
    for shown in _NUMBER.findall(plain):
        assert derivable(shown, payload), f"{kind}: {shown} doesn't come from the result, in {text!r}"


def assert_reads_for_a_reader(kind: str, payload: dict[str, Any]) -> tuple[str, dict[str, list[str]]]:
    """The result's reader's form, after checking every sentence of it; it has a summary and some claims."""
    summary, claims = reader_for(kind, payload)
    assert summary, f"{kind}: no reader's summary"
    assert claims and all(claims.values()), f"{kind}: no reader's claims, or an empty section: {claims}"
    for text in [summary, *(c for section in claims.values() for c in section)]:
        check_text(text, payload, kind)
    return summary, claims


def recorded(root: Path, kind: str) -> list[dict[str, Any]]:
    """The payloads of every result of ``kind`` a project holds, hidden ones included."""
    from latris.operations.analysis_results import get_result, report_results

    out = []
    for r in report_results(root=root, include_hidden=True):
        if r.run.result_kind == kind:
            _, payload = get_result(r.run.id, root=root)
            if payload is not None:
                out.append(payload)
    return out


def break_fetching(monkeypatch: Any, cache: Path) -> None:
    """Make every fetch of a replication's data fail, as when its host is down: an empty cache, and a download
    that raises what a failed one raises (``operations/replications.py::fetch_external``)."""
    from latris.operations import replications

    monkeypatch.setenv("LATRIS_CACHE_DIR", str(cache))

    def refused(ext: Any, download: Any) -> bytes:
        raise replications.ExternalDataError(f"couldn't fetch {ext.name} from {ext.url} (refused by the test)")

    monkeypatch.setattr(replications, "_download", refused)
