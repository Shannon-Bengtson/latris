"""One block and one name: the provenance fields are declared once, and the names they replaced stay gone.

Design: docs/engineering/PROVENANCE.md → "Provenance fields" and "Guards".
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil

from pydantic import BaseModel

import latris.schema
from latris.schema.common import PROVENANCE_FIELDS, Provenanced
from latris.schema.provenance import Entry

BLOCK = {"origin", "source_id", "checked", "rationale"}

# The names for who, why and what that one name each replaced, and the fields the block replaced.
RETIRED = {
    "authored_by", "raised_by", "opened_by", "created_by", "set_by", "registered_by", "run_by",  # author
    "resolution_rationale",  # closed.rationale
    "target_attribute",  # attribute
    "informants", "verification", "maturity",
}

# A model that holds one of the block's fields without being a thing with provenance. Each has a reason;
# this list only shrinks.
NOT_THE_BLOCK = {
    "provenance.Closure": {"rationale"},  # why an entry was closed: part of the closure, not a thing
    "completeness.MissingVariable": {"rationale"},  # why a suggested factor was set aside
    "elicitation.ExpertResponse": {"rationale"},  # the expert's own words for their estimate
    "person_input.PersonInput": {"rationale"},  # why a checkpoint was skipped
    "substrate.LeftOut": {"rationale"},  # why a factor is left out of a view
    "replication.ReplicationCheck": {"checked"},  # who recomputed an expected value: person, ai or no
    "bn.SensitivityFinding": {"origin", "checked", "source_id"},  # a result row, copying its table row's fields
    "provenance.ModelChoice": {"origin", "rationale"},  # becomes a decision about the model type
}


def _models() -> dict[str, type[BaseModel]]:
    found = {}
    for info in pkgutil.iter_modules(latris.schema.__path__):
        module = importlib.import_module(f"latris.schema.{info.name}")
        for name, obj in vars(module).items():
            if inspect.isclass(obj) and issubclass(obj, BaseModel) and obj.__module__ == module.__name__:
                found[f"{info.name}.{name}"] = obj
    return found


# A build spec is what a person or an agent writes, not what is stored: its keys change with the vocabulary.
STORED = {name: model for name, model in _models().items() if not name.startswith("build_spec.")}


def test_the_block_is_these_four_fields() -> None:
    assert set(Provenanced.model_fields) == BLOCK == PROVENANCE_FIELDS


def test_a_model_with_any_of_the_block_inherits_all_of_it() -> None:
    partial = {
        name: sorted(BLOCK & set(model.model_fields))
        for name, model in STORED.items()
        if BLOCK & set(model.model_fields) and not issubclass(model, Provenanced)
    }
    assert partial == {name: sorted(fields) for name, fields in NOT_THE_BLOCK.items()}


def test_every_thing_on_the_ladder_and_every_entry_carries_the_block() -> None:
    from latris.schema import CPTRow, DataLink, Edge, Entity, Finding, LineageNode, Mapping, Milestone
    from latris.schema.analysis import AnalysisRun
    from latris.schema.attributes import EntryBase
    from latris.schema.datasets import Dataset
    from latris.schema.references import Reference

    for model in (Entity, Edge, Finding, Mapping, LineageNode, Milestone, EntryBase, Entry, CPTRow, DataLink,
                  Reference, Dataset, AnalysisRun):
        assert issubclass(model, Provenanced), model.__name__


def test_a_result_is_computed_unless_it_says_otherwise() -> None:
    from latris.schema.analysis import AnalysisRun
    from latris.schema.common import HumanActor

    run = AnalysisRun(id="analysis-run_1", author=HumanActor(name="A"), purpose="other", algorithm="x",
                      library_version="1")
    assert run.origin == "computed" and run.checked is None


def test_the_retired_names_stay_retired() -> None:
    back = {name: sorted(RETIRED & set(model.model_fields)) for name, model in STORED.items()
            if RETIRED & set(model.model_fields)}
    assert back == {}


def test_reason_is_only_the_name_of_a_linked_reason() -> None:
    # "Why" is `rationale`. An argument map's `reason` is a different thing: the name premises share
    # when they only work together.
    assert [name for name, model in STORED.items() if "reason" in model.model_fields] == [
        "argument_map.ArgumentLinkEntry"
    ]


def test_a_missing_rationale_is_empty_not_null() -> None:
    from latris.schema import Entity

    assert Entity(id="node_1", kind="variable", label="Rain", rationale=None).rationale == ""
