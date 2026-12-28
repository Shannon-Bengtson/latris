"""A single value is checked by itself (Shannon-Bengtson/latris#521).

A value a factor or a link holds (a system-dynamics constant, a Bayesian network's probability table, an
argument map's assessment of a claim, a score on a criterion) carries its own ``origin`` and ``checked``.
``mature review`` and ``mature propose`` with an attribute set and clear that value's check and nothing
else, and a block narrowed to the value gives the value's origin, check and rung, not the factor's.
Design: docs/engineering/PROVENANCE.md → "One ladder".
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from latris.cli.app import app as cli
from latris.operations import argument_map, bn, maturity, mcda, provenance_view, sd
from latris.operations.edges import add_edge
from latris.operations.init import init_project
from latris.operations.nodes import add_node
from latris.operations.view_attributes import set_view_attribute
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, load_model, load_raw
from latris.schema import Substrate
from latris.schema.argument_map import ArgumentClaimSet
from latris.schema.attributes import FloatSet, PolarityEntry, PolaritySet
from latris.schema.bn import CPTSet
from latris.schema.mcda import MCDAScoreSet
from latris.schema.sd import SDConstantSet
from latris.server.app import create_app


def _build(base: Path) -> Path:
    """One project holding values of four model types: an AI-proposed constant, a probability table of two
    rows, an assessed claim, and an option scored on two criteria."""
    root = base / "values"
    init_project(root, statement="Q?")
    for name in ("Growth rate", "Rain", "Wet grass", "Claim", "Option", "Cost", "Speed"):
        add_node(name, kind="variable", root=root)
    add_edge("Rain", "Wet grass", kind="causal", root=root)
    sd.set_role("Growth rate", "constant", root=root)
    sd.set_constant("Growth rate", 0.03, "1/year", origin="ai-proposed", root=root)
    bn.set_state_space("Rain", ["yes", "no"], root=root)
    bn.set_state_space("Wet grass", ["yes", "no"], root=root)
    bn.set_cpt("Rain", [], [0.2, 0.8], root=root)
    bn.set_cpt("Wet grass", ["Rain"], [0.9, 0.1, 0.1, 0.9], root=root)
    argument_map.set_element("Claim", "claim", root=root)
    argument_map.set_claim("Claim", assessment="accepted", root=root)
    mcda.set_element("Option", "option", root=root)
    for criterion, value in (("Cost", 3.0), ("Speed", 7.0)):
        mcda.set_element(criterion, "criterion", root=root)
        mcda.set_criterion(criterion, weight=1.0, root=root)
        mcda.set_score("Option", criterion, value, root=root)
    return root


@pytest.fixture
def root(built_once) -> Path:
    return built_once(_build)


def _factor(root: Path, label: str):
    return next(e for e in load_model(Substrate, ProjectPaths(root).conceptual_yaml).entities if e.label == label)


def _stored(root: Path, model_type: str, value: str, cls, label: str) -> list:
    target = _factor(root, label).id
    held = load_model(cls, ProjectPaths(root).view_attribute_path(model_type, value))
    return [e for e in held.entries if e.target_id == target]


VALUES = [
    ("Growth rate", "sd:constant", SDConstantSet),
    ("Wet grass", "bn:cpt", CPTSet),
    ("Claim", "argument_map:claim", ArgumentClaimSet),
    ("Option", "mcda:score", MCDAScoreSet),
]


@pytest.mark.parametrize(("label", "attribute", "cls"), VALUES)
def test_a_value_is_checked_and_put_back_alone(root: Path, label: str, attribute: str, cls) -> None:
    model_type, _, value = attribute.partition(":")
    assert maturity.mark_checked(label, attribute=attribute, root=root)[0] == "checked"

    entries = _stored(root, model_type, value, cls, label)
    assert entries and all(e.checked is not None and e.checked.author.name for e in entries)
    assert _factor(root, label).checked is None, "the factor's own check is unchanged"
    assert maturity.rung(label, root=root) == "proposed"

    assert maturity.propose(label, attribute=attribute, root=root)[0] == "proposed"
    assert all(e.checked is None for e in _stored(root, model_type, value, cls, label))


def test_checking_the_factor_leaves_its_values_unchecked_and_the_other_way_round(root: Path) -> None:
    maturity.mark_checked("Growth rate", root=root)
    assert _stored(root, "sd", "constant", SDConstantSet, "Growth rate")[0].checked is None

    maturity.mark_checked("Growth rate", attribute="sd:constant", root=root)
    maturity.propose("Growth rate", attribute="sd:constant", root=root)
    assert _factor(root, "Growth rate").checked is not None, "clearing the value's check leaves the factor's"

    maturity.mark_checked("Growth rate", attribute="sd:constant", root=root)
    maturity.propose("Growth rate", root=root)
    assert _stored(root, "sd", "constant", SDConstantSet, "Growth rate")[0].checked is not None


def test_only_the_value_named_is_checked(root: Path) -> None:
    """Another factor's table, and another value of the same factor, stay as they were."""
    maturity.mark_checked("Wet grass", attribute="bn:cpt", root=root)
    assert _stored(root, "bn", "cpt", CPTSet, "Rain")[0].checked is None
    states = load_raw(ProjectPaths(root).view_attribute_path("bn", "state_space"))
    assert all(e["checked"] is None for e in states["entries"])


def test_a_probability_table_is_checked_row_by_row(root: Path) -> None:
    """Each row of a table carries a check of its own, which is what the network's analyses read: a check
    of the table checks every row, and the table is checked only while every row is."""
    maturity.mark_checked("Wet grass", attribute="bn:cpt", root=root)
    table = _stored(root, "bn", "cpt", CPTSet, "Wet grass")[0]
    assert len(table.rows) == 2 and all(r.checked is not None for r in table.rows)
    text = ProjectPaths(root).view_attribute_path("bn", "cpt").read_text(encoding="utf-8")
    assert "&id" not in text and "*id" not in text, "each check is written out, not as a YAML alias"

    path = ProjectPaths(root).view_attribute_path("bn", "cpt")
    held = load_model(CPTSet, path)
    next(e for e in held.entries if e.target_id == table.target_id).rows[0].checked = None
    dump_model(held, path)
    block = provenance_view.block("Wet grass", attribute="bn:cpt", root=root)
    assert (block.rung, block.checked) == ("proposed", "")


def test_the_block_of_a_value_gives_the_values_own_origin_check_and_rung(root: Path) -> None:
    maturity.mark_checked("Growth rate", root=root)  # the factor: a person's, and checked
    value = provenance_view.block("Growth rate", attribute="sd:constant", root=root)
    assert (value.origin, value.rung, value.checked) == ("ai-proposed", "proposed", "")
    assert value.origin_words == "proposed by an AI"

    maturity.mark_checked("Growth rate", attribute="sd:constant", root=root)
    value = provenance_view.block("Growth rate", attribute="sd:constant", root=root)
    assert value.rung == "checked" and value.checked.startswith("checked by ")
    assert provenance_view.block_lines(value)[0].startswith("Growth rate (sd:constant)    proposed by an AI · checked by")

    factor = provenance_view.block("Growth rate", root=root)
    assert (factor.origin, factor.rung) == ("human-direct", "checked")


def test_a_block_narrowed_to_a_claim_about_the_thing_is_still_the_things(root: Path) -> None:
    """``description`` is a claim about the factor, not a value with a check of its own; and a value the
    factor doesn't hold yet has nothing of its own to show."""
    maturity.mark_checked("Growth rate", root=root)
    for attribute in ("description", "sd:table"):
        block = provenance_view.block("Growth rate", attribute=attribute, root=root)
        assert (block.origin, block.rung) == ("human-direct", "checked")


@pytest.mark.parametrize(
    ("label", "attribute", "said"),
    [
        ("Growth rate", "sd:nonsense", r"holds no 'sd:nonsense'\. In that model type it can hold: sd:constant"),
        ("Rain", "sd:constant", r"Rain holds no 'sd:constant' yet.*The values it holds here: bn:cpt, bn:state_space"),
        ("Cost", "bn:cpt", r"Cost holds no 'bn:cpt' yet.*The values it holds here: mcda:criterion"),
        ("Growth rate", "description", r"'description' isn't a value a factor holds"),
        ("Option", "mcda:score:Cost", r"covers all of it: name it as 'mcda:score'"),
    ],
)
def test_what_is_not_a_value_the_thing_holds_is_refused_and_nothing_is_written(
    root: Path, label: str, attribute: str, said: str
) -> None:
    before = git.head_sha(root)
    for act in (maturity.mark_checked, maturity.propose):
        with pytest.raises(ValueError, match=said):
            act(label, attribute=attribute, root=root)
    assert git.head_sha(root) == before
    assert _factor(root, label).checked is None


def test_how_is_a_steps_alone(root: Path) -> None:
    with pytest.raises(ValueError, match="nothing else takes it"):
        maturity.mark_checked("Growth rate", attribute="sd:constant", how="code", root=root)


def test_only_a_person_checks_a_value(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LATRIS_DEFAULT_ORIGIN", "ai-proposed")
    with pytest.raises(ValueError, match="only a person can mark something checked"):
        maturity.mark_checked("Growth rate", attribute="sd:constant", root=root)
    assert _stored(root, "sd", "constant", SDConstantSet, "Growth rate")[0].checked is None


def test_the_command_checks_one_value(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(root)
    done = CliRunner().invoke(cli, ["--json", "mature", "review", "Growth rate", "--attribute", "sd:constant"])
    assert done.exit_code == 0, done.output
    assert json.loads(done.output)["result"] == {"target": "Growth rate", "attribute": "sd:constant", "level": "checked"}
    shown = CliRunner().invoke(cli, ["provenance", "Growth rate", "--attribute", "sd:constant"])
    assert "checked by" in shown.output
    back = CliRunner().invoke(cli, ["mature", "propose", "Growth rate", "-a", "sd:constant"])
    assert back.exit_code == 0 and "Growth rate (sd:constant)" in back.output
    refused = CliRunner().invoke(cli, ["mature", "review", "Rain", "--attribute", "sd:constant"])
    assert refused.exit_code == 2 and "holds no 'sd:constant' yet" in " ".join(refused.output.split())


def test_the_routes_check_one_value_and_the_block_says_so(root: Path) -> None:
    client = TestClient(create_app(project_root=root))
    body = {"target": "Claim", "attribute": "argument_map:claim"}
    block = client.get("/api/provenance", params=body).json()
    assert (block["rung"], block["checked"]) == ("proposed", "")

    moved = client.post("/api/maturity/review", json=body)
    assert moved.status_code == 200, moved.text
    assert moved.json()["result"] == {**body, "level": "checked"}
    block = client.get("/api/provenance", params=body).json()
    assert block["rung"] == "checked" and block["checked"].startswith("checked by ")
    assert client.get("/api/provenance", params={"target": "Claim"}).json()["rung"] == "proposed"

    assert client.post("/api/maturity/propose", json=body).json()["result"]["level"] == "proposed"
    assert client.get("/api/provenance", params=body).json()["rung"] == "proposed"
    refused = client.post("/api/maturity/review", json={"target": "Claim", "attribute": "argument_map:nonsense"})
    assert refused.status_code == 422 and "argument_map:claim" in refused.text


def test_a_value_stored_in_entries_that_came_about_differently_says_so(root: Path) -> None:
    """An option's scores are one value, stored once for each criterion: one check covers them all."""
    mcda.set_score("Option", "Speed", 8.0, origin="ai-proposed", root=root)
    block = provenance_view.block("Option", attribute="mcda:score", root=root)
    assert (block.origin, block.rung) == ("mixed", "proposed")
    maturity.mark_checked("Option", attribute="mcda:score", root=root)
    assert len(_stored(root, "mcda", "score", MCDAScoreSet, "Option")) == 2
    assert provenance_view.block("Option", attribute="mcda:score", root=root).rung == "checked"


# ── A link's values ──────────────────────────────────────────────────────


def _link(root: Path):
    return load_model(Substrate, ProjectPaths(root).conceptual_yaml).edges[0]


def _link_value(root: Path, model_type: str, value: str, cls):
    held = load_model(cls, ProjectPaths(root).view_attribute_path(model_type, value))
    return next(e for e in held.entries if e.target_id == _link(root).id)


@pytest.fixture
def signed(root: Path) -> Path:
    """The project, its one link (Rain → Wet grass) given a polarity and a weight."""
    set_view_attribute("Rain -> Wet grass", "cld", "polarity", "+", root=root)
    set_view_attribute("Rain -> Wet grass", "fcm", "weight", "0.5", root=root)
    return root


@pytest.mark.parametrize(
    ("attribute", "model_type", "cls"),
    [("polarity", "cld", PolaritySet), ("cld:polarity", "cld", PolaritySet),
     ("weight", "fcm", FloatSet), ("fcm:weight", "fcm", FloatSet)],
)
def test_a_links_value_is_checked_and_put_back_alone(signed: Path, attribute: str, model_type: str, cls) -> None:
    """A link's polarity and weight, named with their model type or (as a model type's own attribute) without."""
    value = attribute.rpartition(":")[2]
    other = ("fcm", "weight", FloatSet) if value == "polarity" else ("cld", "polarity", PolaritySet)
    assert maturity.mark_checked("Rain -> Wet grass", attribute=attribute, root=signed)[0] == "checked"

    assert _link_value(signed, model_type, value, cls).checked is not None
    assert _link_value(signed, *other).checked is None, "the link's other value is as it was"
    assert _link(signed).checked is None, "the link's own check is unchanged"
    assert maturity.rung("Rain -> Wet grass", root=signed) == "proposed"
    assert provenance_view.block("Rain -> Wet grass", attribute=attribute, root=signed).rung == "checked"
    assert provenance_view.block("Rain -> Wet grass", root=signed).rung == "proposed"

    assert maturity.propose("Rain -> Wet grass", attribute=attribute, root=signed)[0] == "proposed"
    assert _link_value(signed, model_type, value, cls).checked is None
    assert provenance_view.block("Rain -> Wet grass", attribute=attribute, root=signed).rung == "proposed"


def test_checking_a_link_leaves_its_polarity_unchecked(signed: Path) -> None:
    maturity.mark_checked("Rain -> Wet grass", root=signed)
    assert _link_value(signed, "cld", "polarity", PolaritySet).checked is None
    block = provenance_view.block("Rain -> Wet grass", attribute="polarity", root=signed)
    assert (block.rung, block.checked) == ("proposed", "")


def test_a_polarity_kept_outside_a_model_types_files_is_a_value_too(root: Path) -> None:
    """The project-wide polarity file holds the same kind of entry: it is found, checked, and named among
    the values a link holds when another is asked for."""
    paths = ProjectPaths(root)
    dump_model(PolaritySet(entries=[PolarityEntry(target_id=_link(root).id, value="+")]), paths.polarity_yaml)
    with pytest.raises(ValueError, match=r"holds no 'fcm:weight' yet.*The values it holds here: polarity\."):
        maturity.mark_checked("Rain -> Wet grass", attribute="fcm:weight", root=root)
    assert maturity.mark_checked("Rain -> Wet grass", attribute="polarity", root=root)[0] == "checked"
    assert load_model(PolaritySet, paths.polarity_yaml).entries[0].checked is not None
    assert _link(root).checked is None


def test_the_refusal_names_a_links_values(signed: Path) -> None:
    with pytest.raises(ValueError, match=r"The values it holds here: cld:polarity, fcm:weight\."):
        maturity.mark_checked("Rain -> Wet grass", attribute="markov:transition", root=signed)


# ── A blank attribute ────────────────────────────────────────────────────


def _as_it_was(root: Path) -> tuple:
    """The factor's own check, its rung and the sign-offs file, to hold that nothing about it moved."""
    paths = ProjectPaths(root)
    return (_factor(root, "Growth rate").checked, maturity.rung("Growth rate", root=root),
            paths.signoffs_yaml.read_text(encoding="utf-8"))


@pytest.fixture
def signed_off(root: Path) -> Path:
    """The project, its factor "Growth rate" checked and signed off."""
    maturity.mark_checked("Growth rate", root=root)
    maturity.approve("Growth rate", root=root)
    assert maturity.rung("Growth rate", root=root) == "signed-off"
    return root


@pytest.mark.parametrize("blank", ["", "   "])
@pytest.mark.parametrize("command", ["review", "propose"])
def test_a_blank_attribute_is_refused_by_the_command(
    signed_off: Path, monkeypatch: pytest.MonkeyPatch, command: str, blank: str
) -> None:
    """A blank attribute isn't read as none: that would act on the factor, and propose would clear its
    check and withdraw its sign-off, when a value was named."""
    monkeypatch.chdir(signed_off)
    before = _as_it_was(signed_off)
    refused = CliRunner().invoke(cli, ["mature", command, "Growth rate", "--attribute", blank])
    assert refused.exit_code == 2 and "attribute given is blank" in " ".join(refused.output.split())
    assert _as_it_was(signed_off) == before


@pytest.mark.parametrize("blank", ["", "   "])
@pytest.mark.parametrize("route", ["review", "propose"])
def test_a_blank_attribute_is_refused_by_the_route(signed_off: Path, route: str, blank: str) -> None:
    before = _as_it_was(signed_off)
    client = TestClient(create_app(project_root=signed_off))
    refused = client.post(f"/api/maturity/{route}", json={"target": "Growth rate", "attribute": blank})
    assert refused.status_code == 422 and "attribute given is blank" in refused.text
    assert _as_it_was(signed_off) == before


def test_an_attribute_is_read_without_the_space_around_it(root: Path) -> None:
    assert maturity.mark_checked("Growth rate", attribute=" sd:constant ", root=root)[0] == "checked"
    assert _stored(root, "sd", "constant", SDConstantSet, "Growth rate")[0].checked is not None
    assert _factor(root, "Growth rate").checked is None
