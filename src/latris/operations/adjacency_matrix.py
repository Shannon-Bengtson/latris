"""The adjacency matrix: a model map as a square CSV table (``operations/formats.py``).

The first row and the first column name the factors, in the same order; the cell in row A, column B is
the link from A to B. A cell holds a sign (``+`` or ``-``: a causal map's polarity), a number from -1 to 1
(a fuzzy cognitive map's weight, whose sign is the polarity), ``x`` for a link with neither, and nothing or
``0`` for no link. It is the form fuzzy-cognitive-map tools exchange. The format carries no model type.
"""

from __future__ import annotations

import csv
import io

from latris.operations.formats import ModelFormat, Read, Written
from latris.operations.link_list import left_out
from latris.schema.build_spec import BuildSpec, SpecFactor, SpecLink

# What a cell holds of a link; the rest of the link is left out when written.
_CARRIED = ("polarity", "weight")


def _cell(text: str, where: str) -> dict[str, object] | None:
    """A cell as the link's values, or None for no link."""
    value = text.strip()
    if value in ("", "0"):
        return None
    if value in ("+", "-"):
        return {"polarity": value}
    if value.lower() == "x":
        return {}
    try:
        weight = float(value)
    except ValueError:
        raise ValueError(f"{where}: {value[:40]!r} isn't +, -, x or a number from -1 to 1") from None
    if weight != weight or not -1 <= weight <= 1:  # NaN or out of range
        raise ValueError(f"{where}: {value[:40]} isn't from -1 to 1 (a weight; + or - gives a sign alone)")
    if weight == 0:
        return None
    return {"weight": weight, "polarity": "+" if weight > 0 else "-"}


def _factors(rows: list[list[str]]) -> list[str]:
    """The factors the first row names, checked against the names down the side."""
    columns = [c.strip() for c in rows[0][1:]]
    while columns and not columns[-1]:
        columns.pop()  # trailing commas a spreadsheet adds
    if not columns or any(not c for c in columns):
        raise ValueError("the first row names the factors, after one empty cell: a name is missing")
    repeated = sorted({c for c in columns if columns.count(c) > 1})
    if repeated:
        raise ValueError(f"factor named twice in the first row: {', '.join(repeated)}")
    names = [row[0].strip() for row in rows[1:]]
    if names != columns:
        missing = [c for c in columns if c not in names]
        extra = [n for n in names if n not in columns]
        detail = ("; ".join(p for p in (f"no row for {', '.join(missing)}" if missing else "",
                                        f"no column for {', '.join(extra)}" if extra else "") if p)
                  or "the rows are in a different order from the columns")
        raise ValueError(f"the rows and the columns must name the same factors in the same order: {detail}")
    return columns


def _read(text: str, name: str) -> Read:
    rows = [row for row in csv.reader(io.StringIO(text.lstrip("\ufeff"))) if any(c.strip() for c in row)]
    if not rows:
        raise ValueError("the file is empty: an adjacency matrix starts with a row naming the factors")
    columns = _factors(rows)
    links: list[SpecLink] = []
    for row in rows[1:]:
        source = row[0].strip()
        if any(c.strip() for c in row[1 + len(columns):]):
            raise ValueError(f"row {source}: more cells than the first row has factors")
        for target, cell in zip(columns, row[1:], strict=False):
            values = _cell(cell, f"{source} → {target}")
            if values is not None:
                links.append(SpecLink.model_validate({"from": source, "to": target, **values}))
    spec = BuildSpec(made_in=name, origin="imported", factors=[SpecFactor(label=c) for c in columns], links=links)
    return Read(spec, [])


def _write(spec: BuildSpec) -> Written:
    labels = [f.label for f in spec.factors]
    cells: dict[tuple[str, str], str] = {}
    twice: list[str] = []
    for link in spec.links:
        key = (link.from_, link.to)
        if key in cells:
            twice.append(f"{link.from_} -> {link.to}")
            continue
        cells[key] = (format(link.weight, "g") if link.weight else link.polarity or "x")
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["", *labels])
    for source in labels:
        writer.writerow([source, *(cells.get((source, target), "") for target in labels)])
    left = [f"a second link {pair} (a cell holds one link)" for pair in twice]
    return Written(out.getvalue(), left + left_out(spec, carried=_CARRIED))


ADJACENCY_MATRIX = ModelFormat(
    id="matrix-csv", title="Adjacency matrix (CSV)", extension="csv",
    carries="The model map as a square table: factors down the side and along the top, and in each cell the "
            "link from the row's factor to the column's: + or -, a weight from -1 to 1, or x.",
    read=_read, write=_write,
)
