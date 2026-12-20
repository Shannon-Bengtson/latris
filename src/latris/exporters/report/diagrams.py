"""Which diagrams a report shows: the whole model map's sketch, and one per model type that draws its own."""

from __future__ import annotations

from dataclasses import dataclass, field

from latris.exporters._scope import view_member_ids
from latris.exporters.report.context import used_model_types
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model
from latris.schema import (
    Substrate,
)

WHOLE_MODEL = "system_map"  # DiagramSection.model_type of the whole-model sketch (no view scoping)


@dataclass(frozen=True)
class DiagramSection:
    """One diagram in a report's Diagram section: what it draws, and its ``###`` heading if any."""

    model_type: str | None  # the formalism it draws; WHOLE_MODEL for the whole model; None: the report's own
    heading: str | None


@dataclass(frozen=True)
class _DiagramBlock(DiagramSection):
    source: str = ""
    legend: list[str] = field(default_factory=list)
    # The legend for a reader outside the modelling work (``mermaid.loop_legends``).
    plain_legend: list[str] = field(default_factory=list)


def diagram_blocks(paths: ProjectPaths, model_type: str | None) -> list[_DiagramBlock]:
    """The Diagram section's Mermaid blocks, in order.

    The aggregate report (no ``model_type``) draws one sketch per formalism in use, each by the
    formalism's own hook (docs/engineering/REPORT-SURFACE.md), then the whole-substrate sketch when
    edges sit outside every formalism in use; with no formalism in use, or for a scoped report, it is
    a single unheaded sketch.
    """
    from latris.exporters import mermaid

    if model_type is None:
        parts = [_DiagramBlock(mt, title, source, *legends)
                 for mt, title, source, legends in _formalism_diagrams(paths)]
        if parts:
            if _has_unmapped_edges(paths):
                whole = mermaid.render(paths)
                if whole:
                    parts.append(_DiagramBlock(WHOLE_MODEL, "Whole model", whole, *mermaid.loop_legends(paths)))
            return parts
    diagram = mermaid.render(paths, model_type=model_type)
    if not diagram:
        return []
    return [_DiagramBlock(model_type, None, diagram, *mermaid.loop_legends(paths, model_type=model_type))]


def diagram_sections(paths: ProjectPaths, *, model_type: str | None = None) -> list[DiagramSection]:
    """What each diagram in the report's Diagram section draws, in order — the same composition
    :func:`render` uses, so surfaces that draw their own figure per diagram (the app's hosted page,
    Word, review pack) show exactly the report's diagrams."""
    return [DiagramSection(b.model_type, b.heading) for b in diagram_blocks(paths, model_type)]


def _formalism_diagrams(paths: ProjectPaths) -> list[tuple[str, str, str, tuple[list[str], list[str]]]]:
    """(model type, display name, mermaid source, loop legends) per used formalism with a drawable diagram."""
    from latris.exporters import mermaid
    from latris.schema.model_types import get_model_type

    parts = []
    seen: set[str] = set()
    for mt in used_model_types(paths):
        source = mermaid.render(paths, model_type=mt)
        # Two types with no mappings both draw the whole map (operations/membership.py):
        # show it once (the "Whole model" part covers it via _has_unmapped_entities).
        if source and source not in seen:
            seen.add(source)
            parts.append((mt, get_model_type(mt).display_name, source, mermaid.loop_legends(paths, model_type=mt)))
    return parts


def _draws_whole_substrate(paths: ProjectPaths, model_type: str) -> bool:
    """True if an unscoped formalism's diagram is the generic sketch of the whole model.

    A plugin with its own Mermaid hook (MCDA, ACH, ...) draws only its own elements even with
    no mappings, so it doesn't stand in for the whole model.
    """
    from latris.exporters import mermaid
    from latris.operations import formalisms

    plugin = formalisms.get(model_type)
    if not (plugin and plugin.mermaid):
        return True
    entities, edges, _ = mermaid._scoped(paths, model_type)
    return not plugin.mermaid(paths, entities, edges)


def _has_unmapped_edges(paths: ProjectPaths) -> bool:
    """True if any substrate edge sits outside the views of every formalism in use.

    Edges, not entities: an unmapped node alone draws as an unconnected box, which
    tells the reader nothing (a pure MCDA project has no edges at all).
    """
    substrate = load_model(Substrate, paths.conceptual_yaml)
    mapped: set[str] = set()
    for mt in used_model_types(paths):
        members = view_member_ids(paths, mt)
        if members is None:
            if _draws_whole_substrate(paths, mt):
                return False  # this formalism's diagram already draws every factor and link
            continue
        mapped |= members
    return any(e.id not in mapped for e in substrate.edges)
