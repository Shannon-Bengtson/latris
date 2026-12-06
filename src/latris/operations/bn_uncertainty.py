"""Bayesian network ranges: a probability table, or one row of it, worth n observations (``bn:cpt``).

Set and cleared through ``operations/ranges.py`` like every type's; stored with the rest in
``operations/uncertainty``.
"""

from __future__ import annotations

from latris.operations.uncertainty import load
from latris.repo.layout import ProjectPaths
from latris.schema.attributes import ParameterUncertainty

BN_TABLE = "bn:cpt"


def row_cell(parents: list[str], parent_states: dict[str, str]) -> str:
    """The cell id of one table row: ``bn:cpt:<parent_id>=<state>,...`` in the table's parent order."""
    return BN_TABLE + ":" + ",".join(f"{p}={parent_states[p]}" for p in parents)


def bn_specs(paths: ProjectPaths) -> dict[str, dict[str, ParameterUncertainty]]:
    """BN table uncertainty by node: ``{node_id: {cell_id: spec}}`` (``bn:cpt`` for the whole table)."""
    out: dict[str, dict[str, ParameterUncertainty]] = {}
    for e in load(paths).entries:
        if e.distribution == "dirichlet" and (e.parameter_cell_id or "").startswith(BN_TABLE):
            out.setdefault(e.target_id, {})[e.parameter_cell_id or BN_TABLE] = e
    return out


