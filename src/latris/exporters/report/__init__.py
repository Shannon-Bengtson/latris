"""The Markdown report: a scannable draft a colleague can comment on.

``render`` reads the project once into a ``ReportContext`` (``context.py``) and runs the sections a pack
names, in the pack's order (``assemble.py``). The sections are grouped by what they are about
(``sections/``); the diagrams and the written interpretation have their own modules.
"""

from latris.exporters.report.assemble import SECTIONS, render, write
from latris.exporters.report.context import ReportContext
from latris.exporters.report.diagrams import WHOLE_MODEL, DiagramSection, diagram_sections

__all__ = ["SECTIONS", "WHOLE_MODEL", "DiagramSection", "ReportContext", "diagram_sections", "render", "write"]
