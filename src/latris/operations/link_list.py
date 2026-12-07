"""The link list: a model map as a CSV of its links, one row each (``operations/formats.py``).

Columns: ``from``, ``to``, ``polarity`` (+ or -), ``weight`` (-1 to 1), ``kind``, ``confidence``,
``rationale``, ``description``.
Only ``from`` is required. A row with no ``to`` is a factor with no links. ``source`` and ``target`` are
read as ``from`` and ``to`` (what other graph tools name them). The format carries no model type: a file
is read into the project as it is, and its links take the project's type's meaning.
"""

from __future__ import annotations

import csv
import io
from typing import Any

from pydantic import ValidationError

from latris.operations.formats import ModelFormat, Read, Written
from latris.schema.build_spec import BuildSpec, SpecFactor, SpecLink

COLUMNS = ("from", "to", "polarity", "weight", "kind", "confidence", "rationale", "description")
_ALSO_NAMED = {"source": "from", "target": "to"}
# What a spec says about itself, not about the model: not something a file fails to carry.
_ABOUT_THE_SPEC = {"model_type", "made_in", "origin", "by", "factors", "links", "origins"}


def _read(text: str, name: str) -> Read:
    reader = csv.reader(io.StringIO(text.lstrip("﻿")))
    rows = [row for row in reader if any(cell.strip() for cell in row)]
    if not rows:
        raise ValueError("the file is empty: a link list starts with a header row (from, to, …)")
    header = [_ALSO_NAMED.get(h.strip().lower(), h.strip().lower()) for h in rows[0]]
    if "from" not in header:
        raise ValueError("a link list needs a 'from' column (its header row names: "
                         f"{', '.join(h or '(blank)' for h in header)})")
    repeated = sorted({h for h in header if h in COLUMNS and header.count(h) > 1})
    if repeated:
        raise ValueError(f"column given twice: {', '.join(repeated)}")
    unread = [h for h in header if h and h not in COLUMNS]
    labels: dict[str, None] = {}  # in the order first named
    links: list[SpecLink] = []
    for number, row in enumerate(rows[1:], start=2):
        cells = {h: c.strip() for h, c in zip(header, row, strict=False) if h in COLUMNS and c.strip()}
        if "from" not in cells:
            raise ValueError(f"row {number}: no 'from'")
        labels.setdefault(cells["from"])
        if "to" not in cells:
            extra = sorted(set(cells) - {"from"})
            if extra:
                raise ValueError(f"row {number}: {', '.join(extra)} given with no 'to' (a row with no 'to' "
                                 "is a factor alone)")
            continue
        labels.setdefault(cells["to"])
        try:
            links.append(SpecLink.model_validate(cells))
        except ValidationError as exc:
            first = exc.errors()[0]
            raise ValueError(f"row {number}: {'.'.join(str(p) for p in first['loc'])}: {first['msg']}") from exc
    spec = BuildSpec(made_in=name, origin="imported", factors=[SpecFactor(label=label) for label in labels],
                     links=links)
    return Read(spec, [f"column '{h}' ({len(rows) - 1} row(s)): not a link list column" for h in unread])


def _text(value: Any) -> str:
    if value is None:
        return ""
    return format(value, "g") if isinstance(value, float) else str(value)


def _write(spec: BuildSpec) -> Written:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    linked: set[str] = set()
    for link in spec.links:
        linked |= {link.from_, link.to}
        row: dict[str, Any] = link.model_dump(by_alias=True)
        writer.writerow([_text(row.get(c)) for c in COLUMNS])
    for factor in spec.factors:
        if factor.label not in linked:
            writer.writerow([factor.label] + [""] * (len(COLUMNS) - 1))
    return Written(out.getvalue(), left_out(spec, carried=COLUMNS))


def left_out(spec: BuildSpec, *, carried: tuple[str, ...], factor_values: bool = False) -> list[str]:
    """What ``spec`` holds that a file of the model map's links doesn't, for a format whose links carry the
    values named in ``carried`` (of a link's polarity, weight, kind, confidence, rationale, description);
    ``factor_values``: it carries a factor's kind and description too. Shared by the model map's formats."""
    def count(n: int, one: str, many: str) -> list[str]:
        return [f"{n} {one if n == 1 else many}"] if n else []

    out: list[str] = []
    if not factor_values:
        out += count(sum(1 for f in spec.factors if f.description), "factor's description", "factors' descriptions")
        out += count(sum(1 for f in spec.factors if f.kind != "variable"), "factor's kind", "factors' kinds")
    for value in ("polarity", "weight", "kind", "confidence", "rationale", "description"):
        if value not in carried:
            n = sum(1 for ln in spec.links if getattr(ln, value) not in (None, ""))
            out += count(n, f"link's {value}", f"links' {value}")
    things: list[SpecFactor | SpecLink] = [*spec.factors, *spec.links]
    out += count(sum(len(x.sources) + len(x.contradicts) for x in things), "citation", "citations")
    out += count(len([x for x in things if x.checked is not None]),
                 "check (who checked a factor or link, and when)",
                 "checks (who checked a factor or link, and when)")
    rest = spec.model_dump(mode="json", by_alias=True, exclude_none=True, exclude_defaults=True)
    for key, value in rest.items():
        if key in _ABOUT_THE_SPEC:
            continue
        out.append(f"{key} ({len(value)})" if isinstance(value, list) else key)
    if out:
        out.append("each thing's origin (what is read back from this file arrives as imported)")
    return out


LINK_LIST = ModelFormat(
    id="links-csv", title="Link list (CSV)", extension="csv",
    carries="The model map's links, one row each (from, to, polarity, weight, kind, confidence, rationale, "
            "description), and a row with no 'to' for a factor with no links.",
    read=_read, write=_write,
)
