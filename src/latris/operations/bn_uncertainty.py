"""Bayesian network ranges: a probability table, or one row of it, worth n observations (``bn:cpt``).

Set and cleared through ``operations/ranges.py`` like every type's; stored with the rest in
``operations/uncertainty``.
"""

from __future__ import annotations

from pathlib import Path

from latris.operations.commit import auto_commit
from latris.operations.uncertainty import load
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model
from latris.schema.attributes import ParameterUncertainty
from latris.schema.common import ProvenanceOrigin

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


def set_table_uncertainty(
    node: str,
    n: float,
    *,
    row: str | None = None,
    rationale: str = "",
    source_id: str | None = None,
    origin: ProvenanceOrigin = "human-direct",
    root: Path | None = None,
) -> tuple[ParameterUncertainty, str]:
    """Say a probability table (or one row of it) is "worth about ``n`` observations".

    Monte Carlo then samples each row from a Dirichlet centred on its current
    probabilities: small ``n`` is a rough guess, large ``n`` a well-founded table.
    ``row`` ("Rain=yes,Sprinkler=no", by label) narrows it to one parent combination.
    """
    from latris.operations.ranges import RangeOptions, set_range

    return set_range("bn", node, "dirichlet", {"n": float(n)}, options=RangeOptions(row=row), rationale=rationale,
                     source_id=source_id, origin=origin, root=root)


def clear_table_uncertainty(node: str, *, row: str | None = None, root: Path | None = None) -> str:
    """Hold a table fixed again: its whole-table range and every row's, or just ``row``'s."""
    from latris.operations import ranges

    if row:
        return ranges.clear_range("bn", node, options=ranges.RangeOptions(row=row), root=root)
    paths = require_project(root)
    slot = ranges.slot("bn", node, root=paths.root)
    s = load(paths)
    kept = [e for e in s.entries if not (e.target_id == slot.id and (e.parameter_cell_id or "").startswith(BN_TABLE))]
    if len(kept) == len(s.entries):
        raise ValueError(f"{slot.label} have no uncertainty range to clear")
    s.entries = kept
    dump_model(s, paths.parameter_uncertainty_yaml)
    return auto_commit(paths.root, subject=f"Clear uncertainty on {slot.label}",
                       paths=[paths.parameter_uncertainty_yaml])
