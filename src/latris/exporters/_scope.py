"""Shared view-scoping helper for exporters.

Maps a formalism (``model_type``) to the set of substrate element IDs that
belong to its view, via the mapping registry — the same projection
``operations/views.py::project_view`` uses to build ``views/{model_type}.yaml``.
The registry is the live source of truth (a node created directly in a view
records a ``human-direct`` mapping), so we read it rather than the derived
view file.

A ``None``/empty ``model_type``, the ``system_map`` lens, or a formalism with
no mappings yields ``None`` — meaning "no scoping": render the whole model map,
by the one rule in ``operations/membership.py``.
"""

from __future__ import annotations

from latris.repo.layout import ProjectPaths


def view_member_ids(paths: ProjectPaths, model_type: str | None) -> set[str] | None:
    """Return the substrate element IDs that belong to ``model_type``, or ``None``.

    ``None`` signals the caller to apply no scoping (whole substrate). The rule lives in
    ``operations/membership.py`` so diagrams, readiness, staleness and claims agree.
    """
    from latris.operations.membership import left_out, members

    found = members(paths, model_type)
    if found is None:
        return None
    if not found.ids:
        # Nothing has joined the type yet: no scoping. But a type a person emptied by leaving things out
        # of it is empty, never the whole map.
        return set() if left_out(paths, model_type) else None
    return set(found.ids)
