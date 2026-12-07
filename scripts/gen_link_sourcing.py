"""Regenerate the link-sourcing table in docs/engineering/REPLICATIONS.md ("How well the links are sourced")
from the library models' specs (src/latris/operations/replications.py::link_sourcing).
tests/operations/test_replications.py fails when it is stale."""

from __future__ import annotations

from pathlib import Path

from latris.operations.replications import SOURCING_END, SOURCING_START, link_sourcing_markdown

DOC = Path(__file__).resolve().parents[1] / "docs" / "engineering" / "REPLICATIONS.md"


def render(text: str) -> str:
    head, _, rest = text.partition(SOURCING_START)
    _, _, tail = rest.partition(SOURCING_END)
    return f"{head}{SOURCING_START}\n\n{link_sourcing_markdown()}\n{SOURCING_END}{tail}"


if __name__ == "__main__":
    DOC.write_text(render(DOC.read_text(encoding="utf-8")), encoding="utf-8")
    print(f"wrote {DOC}")
