"""Parameter uncertainty — distributions over quantitative values, with provenance.

Stored once per project at ``substrate/attributes/parameter-uncertainty.yaml``
(a cross-cutting attribute: every model type's ranges live here, each naming
the value it describes in ``parameter_cell_id``). Setting and clearing one is
``operations/ranges.py``; a type's own reading of its ranges is in its own
module (``bn_uncertainty`` for a table's rows; ``ranges.by_key`` and ``by_target`` for the rest).

Values are in the parameter's declared units. The distribution is a modelling
claim like any other: ``origin``, ``source_id`` and ``reason`` record who chose
it and on what basis, and reports flag ranges that are AI-proposed or unsourced.
"""

from __future__ import annotations

from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model_or_default
from latris.schema.attributes import ParameterUncertaintySet


def load(paths: ProjectPaths) -> ParameterUncertaintySet:
    p = paths.parameter_uncertainty_yaml
    return load_model_or_default(ParameterUncertaintySet, p)


