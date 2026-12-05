"""Parameter uncertainty — distributions over quantitative values, with provenance.

Stored once per project at ``substrate/attributes/parameter-uncertainty.yaml``
(a cross-cutting attribute: every model type's ranges live here, each naming
the value it describes in ``parameter_cell_id``). Setting and clearing one is
``operations/ranges.py``; a type's own reading of its ranges is in its own
module (``sd_uncertainty``, ``bn_uncertainty``, ``psa``, ``risk_uncertainty``).

Values are in the parameter's declared units. The distribution is a modelling
claim like any other: ``origin``, ``source_id`` and ``reason`` record who chose
it and on what basis, and reports flag ranges that are AI-proposed or unsourced.
"""

from __future__ import annotations

from pathlib import Path

from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model_or_default
from latris.schema.attributes import ParameterUncertainty, ParameterUncertaintySet


def load(paths: ProjectPaths) -> ParameterUncertaintySet:
    p = paths.parameter_uncertainty_yaml
    return load_model_or_default(ParameterUncertaintySet, p)


def list_uncertainty(*, root: Path | None = None) -> list[ParameterUncertainty]:
    return load(require_project(root)).entries
