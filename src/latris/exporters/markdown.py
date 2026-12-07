"""The Markdown report exporter: ``render`` and ``write``.

The report is assembled in ``exporters/report/``: its context, sections, diagrams and interpretation.
This module is the name callers import (``markdown.render``).
"""

from __future__ import annotations

from latris.exporters.report import WHOLE_MODEL, DiagramSection, diagram_sections, render, write

__all__ = ["WHOLE_MODEL", "DiagramSection", "diagram_sections", "render", "write"]
