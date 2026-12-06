"""No shims in the schema (#154): a stored model reads one shape, the current one.

A field kept optional only because older records lack it, or a reader that converts an older name or
shape, is a shim. Since v8 there are none: a project from an earlier schema is refused at the door
(``repo/project.py::check_schema_version``), so the schema never needs to read one. This fails when a
comment or docstring in ``schema/`` says a field or a branch is there for older records; a deliberate one
goes in ``ALLOWED`` with why.
"""

from __future__ import annotations

import re
from pathlib import Path

SCHEMA = Path(__file__).resolve().parents[2] / "src" / "latris" / "schema"
SHIM = re.compile(
    r"written before|legacy|back-?compat|older (record|project|file|spec|link)s?\b|before \d+\.\d+|pre-\d+\.\d+",
    re.IGNORECASE,
)

# (file relative to schema/, the line's text) → why it stays. Empty: keep it that way.
ALLOWED: dict[tuple[str, str], str] = {}


def test_the_schema_reads_one_shape() -> None:
    found = {
        (str(path.relative_to(SCHEMA)), line.strip())
        for path in sorted(SCHEMA.rglob("*.py"))
        for line in path.read_text(encoding="utf-8").splitlines()
        if SHIM.search(line)
    }
    assert sorted(found - set(ALLOWED)) == [], (
        "a field or reader kept for older records: make the field required or drop the branch; older "
        "projects are refused on load (SCHEMA_NOTES.md → \"Schema version\")"
    )
    assert sorted(set(ALLOWED) - found) == [], "gone: take it off ALLOWED"
