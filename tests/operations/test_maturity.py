"""The one ladder: propose / mark_checked / approve across every store, and the rung read back (#70, #144).

Each round trip moves a thing through the public operation, reloads the store from disk and checks that
only that item's ``checked`` changed, that the commit touched only the files it should, and that a target
nothing matches (or whose store doesn't exist yet) is refused without writing anything. The rung is never
stored: it is read from ``checked`` and the sign-offs that still stand.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import lineage as lineage_ops
from latris.operations import mappings as mapping_ops
from latris.operations import maturity as maturity_ops
from latris.operations.findings import record_new_finding
from latris.repo import git
from latris.repo.project import require_project
from latris.repo.yaml_io import iter_jsonl, load_model
from latris.schema import (
    Finding,
    HumanActor,
    LineageNode,
    MappingRegistry,
    MilestoneLog,
    SignoffLog,
    Substrate,
)

SETTERS = [
    (maturity_ops.propose, "proposed"),
    (maturity_ops.mark_checked, "checked"),
    (maturity_ops.approve, "signed-off"),
]


def _written(root: Path, level: str, store: Path) -> set[str]:
    """The files a move to ``level`` commits: the thing's own store for its check, the sign-offs for a sign-off."""
    paths = require_project(root)
    return {_rel(root, paths.signoffs_yaml if level == "signed-off" else store)}


def _head(root: Path) -> str:
    return git.run_git(["rev-parse", "HEAD"], cwd=root).stdout.strip()


def _files_in_head(root: Path) -> set[str]:
    out = git.run_git(["show", "--name-only", "--format=", "HEAD"], cwd=root).stdout
    return {line for line in out.splitlines() if line}


def _clean(root: Path) -> bool:
    return git.run_git(["status", "--porcelain"], cwd=root).stdout.strip() == ""


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _dumps(items, changed_id: str, key: str = "id") -> tuple[dict, list[dict]]:
    """The changed item without its check, and every other item in full."""
    target = next(i for i in items if getattr(i, key) == changed_id)
    return (
        target.model_dump(mode="json", exclude={"checked"}),
        [i.model_dump(mode="json") for i in items if getattr(i, key) != changed_id],
    )


def _assert_refused(root: Path, target: str) -> None:
    head = _head(root)
    for fn, _ in SETTERS:
        with pytest.raises(ValueError, match="nothing matches"):
            fn(target, root=root)
    assert _head(root) == head
    assert _clean(root)


# ── Substrate: entities and edges ───────────────────────────────────────


@pytest.mark.parametrize(("setter", "level"), SETTERS)
def test_entity_round_trip(two_node_project_root: Path, setter, level) -> None:
    root = two_node_project_root
    paths = require_project(root)
    before = load_model(Substrate, paths.conceptual_yaml)
    price = next(e for e in before.entities if e.label == "Price")
    if level == "proposed":  # start somewhere else so the change is visible
        maturity_ops.mark_checked(price.id, root=root)
        before = load_model(Substrate, paths.conceptual_yaml)
    head = _head(root)

    result, sha = setter("price", root=root)  # by label, case-insensitive

    assert result == level
    assert sha == _head(root) != head
    after = load_model(Substrate, paths.conceptual_yaml)
    assert maturity_ops.rung(price.id, root=root) == level
    assert (next(e for e in after.entities if e.id == price.id).checked is not None) == (level == "checked")
    assert _dumps(after.entities, price.id) == _dumps(before.entities, price.id)
    assert [e.model_dump() for e in after.edges] == [e.model_dump() for e in before.edges]
    assert _files_in_head(root) == _written(root, level, paths.conceptual_yaml)
    assert _clean(root)


def test_edge_round_trip_by_id_and_by_name(two_node_project_root: Path) -> None:
    root = two_node_project_root
    paths = require_project(root)
    before = load_model(Substrate, paths.conceptual_yaml)
    edge = before.edges[0]

    maturity_ops.mark_checked(edge.id, root=root)
    mid = load_model(Substrate, paths.conceptual_yaml)
    assert mid.edges[0].checked is not None and maturity_ops.rung(edge.id, root=root) == "checked"
    assert mid.edges[0].model_dump(exclude={"checked"}) == edge.model_dump(exclude={"checked"})
    assert [e.model_dump() for e in mid.entities] == [e.model_dump() for e in before.entities]

    maturity_ops.propose("Price -> Demand", root=root)
    assert load_model(Substrate, paths.conceptual_yaml).edges[0].checked is None
    assert maturity_ops.rung(edge.id, root=root) == "proposed"


def test_edge_by_id_prefix(two_node_project_root: Path) -> None:
    root = two_node_project_root
    paths = require_project(root)
    edge = load_model(Substrate, paths.conceptual_yaml).edges[0]
    level, _ = maturity_ops.mark_checked(edge.id[:12], root=root)
    assert level == "checked"
    assert load_model(Substrate, paths.conceptual_yaml).edges[0].checked is not None


def test_approve_writes_signoff(two_node_project_root: Path, git_identity) -> None:
    root = two_node_project_root
    paths = require_project(root)
    price = next(e for e in load_model(Substrate, paths.conceptual_yaml).entities if e.label == "Price")
    before = load_model(SignoffLog, paths.signoffs_yaml).entries

    maturity_ops.approve(price.id, root=root)
    reviewer = HumanActor(name="R. Viewer", email="r@example.org")
    maturity_ops.approve(price.id, reviewer=reviewer, role="Lead", scope="Factor", notes="ok", root=root)

    entries = load_model(SignoffLog, paths.signoffs_yaml).entries
    assert entries[: len(before)] == before
    first, second = entries[len(before):]
    assert first.target_id == price.id and first.author.name == git_identity[0]
    assert (first.role, first.statement, first.rationale) == ("Reviewer", "Model", "")
    assert second.author == reviewer
    assert (second.role, second.statement, second.rationale) == ("Lead", "Factor", "ok")
    assert first.id != second.id
    # each records the state of the factor it covered
    assert first.fingerprint == second.fingerprint == maturity_ops.fingerprint_of(price) != ""


def test_unknown_target_is_refused(two_node_project_root: Path) -> None:
    _assert_refused(two_node_project_root, "no_such_thing_anywhere")


# ── Mappings ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("setter", "level"), SETTERS)
def test_mapping_round_trip(two_node_project_root: Path, setter, level) -> None:
    root = two_node_project_root
    paths = require_project(root)
    sub = load_model(Substrate, paths.conceptual_yaml)
    price, demand = sub.entities
    mapping_ops.map_to_view(price.id, "fcm", l3_id="fcmnode.price", ai_proposed=level != "proposed", root=root)
    mapping_ops.map_to_view(demand.id, "fcm", l3_id="fcmnode.demand", root=root)
    before = load_model(MappingRegistry, paths.mappings_yaml)
    sub_before = load_model(Substrate, paths.conceptual_yaml)

    result, _ = setter("fcmnode.price", root=root)

    assert result == level
    after = load_model(MappingRegistry, paths.mappings_yaml)
    target = next(m for m in after.entries if m.l3_id == "fcmnode.price")
    assert maturity_ops.Ladder(paths).rung(target) == level
    assert _dumps(after.entries, "fcmnode.price", key="l3_id") == _dumps(before.entries, "fcmnode.price", key="l3_id")
    assert after.left_out == before.left_out
    assert load_model(Substrate, paths.conceptual_yaml) == sub_before
    assert _files_in_head(root) == _written(root, level, paths.mappings_yaml)


def test_mapping_setter_sets_every_mapping_with_the_l3_id(two_node_project_root: Path) -> None:
    # l3_id isn't unique across views: like the findings setter, set every match.
    root = two_node_project_root
    paths = require_project(root)
    price, _ = load_model(Substrate, paths.conceptual_yaml).entities
    mapping_ops.map_to_view(price.id, "fcm", l3_id="shared.price", root=root)
    mapping_ops.map_to_view(price.id, "cld", l3_id="shared.price", root=root)
    maturity_ops.mark_checked("shared.price", root=root)
    after = load_model(MappingRegistry, paths.mappings_yaml)
    ladder = maturity_ops.Ladder(paths)
    assert [ladder.rung(m) for m in after.entries if m.l3_id == "shared.price"] == ["checked", "checked"]


def test_ambiguous_label_is_reported_as_ambiguous(two_node_project_root: Path) -> None:
    from latris.repo.yaml_io import dump_model
    from latris.schema import Entity

    # Operations refuse a duplicate label, but a hand-edited or merged file can hold one.
    root = two_node_project_root
    paths = require_project(root)
    sub = load_model(Substrate, paths.conceptual_yaml)
    price = sub.entities[0]
    sub.entities.append(Entity(id="node_01ZZZZZZZZZZZZZZZZZZZZZZZZ", kind=price.kind, label=price.label.upper()))
    dump_model(sub, paths.conceptual_yaml)
    with pytest.raises(ValueError, match="ambiguous"):
        maturity_ops.mark_checked(price.label, root=root)


def test_mapping_store_missing(two_node_project_root: Path) -> None:
    root = two_node_project_root
    paths = require_project(root)
    paths.mappings_yaml.unlink()
    git.run_git(["commit", "-qam", "drop mappings"], cwd=root)
    _assert_refused(root, "fcmnode.price")
    assert not paths.mappings_yaml.exists()


# ── Findings ─────────────────────────────────────────────────────────────


def _two_findings(root: Path) -> tuple[Finding, Finding]:
    a, _ = record_new_finding("First", "structure", "cld", detail="d1", payload={"n": 1}, root=root)
    b, _ = record_new_finding("Second", "dynamics", "cld", target_ids=["Price"], root=root)
    return a, b


@pytest.mark.parametrize(("setter", "level"), SETTERS)
def test_finding_round_trip(two_node_project_root: Path, setter, level) -> None:
    root = two_node_project_root
    paths = require_project(root)
    first, second = _two_findings(root)
    if level == "proposed":
        maturity_ops.mark_checked(second.id, root=root)
    before = list(iter_jsonl(Finding, paths.findings_jsonl))
    sub_before = load_model(Substrate, paths.conceptual_yaml)

    result, _ = setter(second.id, root=root)

    assert result == level
    after = list(iter_jsonl(Finding, paths.findings_jsonl))
    assert [f.id for f in after] == [first.id, second.id]  # order kept, nothing duplicated
    assert maturity_ops.rung(second.id, root=root) == level
    assert maturity_ops.rung(first.id, root=root) == "proposed"
    assert _dumps(after, second.id) == _dumps(before, second.id)
    assert load_model(Substrate, paths.conceptual_yaml) == sub_before
    if level == "signed-off":
        assert load_model(SignoffLog, paths.signoffs_yaml).entries[-1].target_id == second.id
    assert _files_in_head(root) == _written(root, level, paths.findings_jsonl)


def test_findings_store_missing(empty_project_root: Path) -> None:
    root = empty_project_root
    assert not require_project(root).findings_jsonl.exists()
    _assert_refused(root, "finding_01ABCDEFGHJKMNPQRSTVWXYZ00")
    assert not require_project(root).findings_jsonl.exists()


def test_unknown_finding_id_leaves_findings_untouched(two_node_project_root: Path) -> None:
    root = two_node_project_root
    paths = require_project(root)
    _two_findings(root)
    text = paths.findings_jsonl.read_text(encoding="utf-8")
    _assert_refused(root, "finding_01ABCDEFGHJKMNPQRSTVWXYZ00")
    assert paths.findings_jsonl.read_text(encoding="utf-8") == text


# ── Milestones ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(("setter", "level"), SETTERS)
def test_milestone_round_trip(two_node_project_root: Path, setter, level) -> None:
    root = two_node_project_root
    paths = require_project(root)
    start = "checked" if level == "proposed" else "proposed"
    m1, _ = lineage_ops.create_milestone("First draft", maturity=start, notes="n1", root=root)
    m2, _ = lineage_ops.create_milestone("Second draft", maturity=start, root=root)
    before = load_model(MilestoneLog, paths.milestones_yaml).entries
    node_before = load_model(LineageNode, paths.lineage_node_yaml)

    result, _ = setter(m1.id, root=root)

    assert result == level
    after = load_model(MilestoneLog, paths.milestones_yaml).entries
    assert [m.id for m in after] == [m1.id, m2.id]
    ladder = maturity_ops.Ladder(paths)
    assert (ladder.rung(after[0]), ladder.rung(after[1])) == (level, start)
    assert _dumps(after, m1.id) == _dumps(before, m1.id)
    assert load_model(LineageNode, paths.lineage_node_yaml) == node_before
    assert _files_in_head(root) == _written(root, level, paths.milestones_yaml)


def test_milestone_store_missing(two_node_project_root: Path) -> None:
    root = two_node_project_root
    paths = require_project(root)
    assert not paths.milestones_yaml.exists()
    _assert_refused(root, "milestone_01ABCDEFGHJKMNPQRSTVWXYZ00")
    assert not paths.milestones_yaml.exists()


def test_unknown_milestone_id(two_node_project_root: Path) -> None:
    root = two_node_project_root
    paths = require_project(root)
    lineage_ops.create_milestone("Draft", root=root)
    text = paths.milestones_yaml.read_text(encoding="utf-8")
    _assert_refused(root, "milestone_01ABCDEFGHJKMNPQRSTVWXYZ00")
    assert paths.milestones_yaml.read_text(encoding="utf-8") == text


# ── Lineage node ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(("setter", "level"), SETTERS)
def test_lineage_round_trip(two_node_project_root: Path, setter, level) -> None:
    root = two_node_project_root
    paths = require_project(root)
    node = lineage_ops.ensure_root_lineage(root)
    if level == "proposed":
        maturity_ops.mark_checked(node.id, root=root)
    before = load_model(LineageNode, paths.lineage_node_yaml)
    milestones_before = paths.milestones_yaml.read_text(encoding="utf-8")

    result, _ = setter(node.id, root=root)

    assert result == level
    after = load_model(LineageNode, paths.lineage_node_yaml)
    assert maturity_ops.Ladder(paths).rung(after) == level
    assert after.model_dump(exclude={"checked"}) == before.model_dump(exclude={"checked"})
    assert paths.milestones_yaml.read_text(encoding="utf-8") == milestones_before
    assert _files_in_head(root) == _written(root, level, paths.lineage_node_yaml)


def test_lineage_store_missing(two_node_project_root: Path) -> None:
    root = two_node_project_root
    assert not require_project(root).lineage_node_yaml.exists()
    _assert_refused(root, "version_01ABCDEFGHJKMNPQRSTVWXYZ00")
    assert not require_project(root).lineage_node_yaml.exists()


def test_other_lineage_id_is_refused(two_node_project_root: Path) -> None:
    root = two_node_project_root
    paths = require_project(root)
    lineage_ops.ensure_root_lineage(root)
    text = paths.lineage_node_yaml.read_text(encoding="utf-8")
    _assert_refused(root, "version_01ABCDEFGHJKMNPQRSTVWXYZ00")
    assert paths.lineage_node_yaml.read_text(encoding="utf-8") == text


# ── The rung is read, never stored ───────────────────────────────────────


@pytest.mark.parametrize("bad", ["bogus", "Checked", "approved", "reviewed", ""])
def test_an_unknown_rung_is_refused_before_writing(two_node_project_root: Path, bad) -> None:
    root = two_node_project_root
    paths = require_project(root)
    price = load_model(Substrate, paths.conceptual_yaml).entities[0]
    text = paths.conceptual_yaml.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="unknown rung"):
        maturity_ops.set_rung(price.id, bad, root=root)
    assert paths.conceptual_yaml.read_text(encoding="utf-8") == text


def test_no_file_stores_a_rung(two_node_project_root: Path) -> None:
    """Nothing on disk says "maturity": signing off writes a sign-off, and the rung is read from it."""
    root = two_node_project_root
    paths = require_project(root)
    price = load_model(Substrate, paths.conceptual_yaml).entities[0]
    finding, _ = record_new_finding("First", "structure", "cld", root=root)
    lineage_ops.create_milestone("Draft", maturity="signed-off", root=root)
    maturity_ops.approve(price.id, root=root)
    maturity_ops.mark_checked(finding.id, root=root)
    for path in sorted(root.rglob("*")):
        if path.is_file() and ".git" not in path.parts and path.suffix in {".yaml", ".jsonl"}:
            assert "maturity" not in path.read_text(encoding="utf-8"), path


def test_set_rung_moves_through_all_three(two_node_project_root: Path) -> None:
    root = two_node_project_root
    for level in ("checked", "signed-off", "proposed", "signed-off"):
        result, _ = maturity_ops.set_rung("Price", level, role="Lead", root=root)
        assert result == level == maturity_ops.rung("Price", root=root)


def test_a_signoff_lapses_when_the_thing_changes(two_node_project_root: Path) -> None:
    """Changing a thing clears its check, and a sign-off about it no longer stands: it covered what was there."""
    from latris.operations import nodes as node_ops

    root = two_node_project_root
    paths = require_project(root)
    maturity_ops.mark_checked("Price", root=root)
    maturity_ops.approve("Price", root=root)
    assert maturity_ops.rung("Price", root=root) == "signed-off"

    node_ops.rename_node("Price", "Unit price", root=root)

    assert maturity_ops.rung("Unit price", root=root) == "proposed"
    price = next(e for e in load_model(Substrate, paths.conceptual_yaml).entities if e.label == "Unit price")
    ladder = maturity_ops.Ladder(paths)
    (signoff,) = ladder.about(price.id)
    assert signoff.closed is None and not ladder.stands(signoff, price)  # kept as a record, no longer standing

    node_ops.rename_node("Unit price", "Price", root=root)  # back to what was signed
    assert maturity_ops.rung("Price", root=root) == "signed-off"


@pytest.mark.parametrize("change", ["retype_node", "retype_edge"])
def test_retyping_clears_the_check(two_node_project_root: Path, change) -> None:
    from latris.operations import edges as edge_ops
    from latris.operations import nodes as node_ops

    root = two_node_project_root
    target = "Price" if change == "retype_node" else "Price -> Demand"
    maturity_ops.mark_checked(target, root=root)
    if change == "retype_node":
        node_ops.retype_node("Price", "event", root=root)
    else:
        edge_ops.retype_edge("Price -> Demand", "temporal", root=root)
    assert maturity_ops.rung(target, root=root) == "proposed"


def test_checking_a_thing_does_not_lapse_its_signoff(two_node_project_root: Path) -> None:
    """Who has accepted a thing isn't part of what it says: the fingerprint leaves the provenance block out."""
    root = two_node_project_root
    maturity_ops.approve("Price", root=root)
    level, _ = maturity_ops.mark_checked("Price", root=root)
    assert level == "signed-off" == maturity_ops.rung("Price", root=root)


def test_propose_withdraws_a_standing_signoff_and_keeps_it_on_record(two_node_project_root: Path, git_identity) -> None:
    root = two_node_project_root
    paths = require_project(root)
    price = load_model(Substrate, paths.conceptual_yaml).entities[0]
    maturity_ops.approve(price.id, root=root)

    maturity_ops.propose(price.id, root=root)

    assert maturity_ops.rung(price.id, root=root) == "proposed"
    (signoff,) = maturity_ops.Ladder(paths).about(price.id)
    assert signoff.closed.outcome == "withdrawn" and signoff.closed.author.name == git_identity[0]
    assert _files_in_head(root) == {_rel(root, paths.signoffs_yaml)}  # the factor had no check to clear
    # a withdrawn sign-off never comes back, even though the factor is as it was
    assert maturity_ops.rung(price.id, root=root) == "proposed"


def test_a_project_signoff_stands_until_the_model_changes(two_node_project_root: Path) -> None:
    from latris.operations import nodes as node_ops
    from latris.operations import provenance as prov_ops

    root = two_node_project_root
    paths = require_project(root)
    assert maturity_ops.Ladder(paths).project_rung() == "proposed"
    signoff, _ = prov_ops.record_signoff(role="Lead", root=root)
    assert signoff.fingerprint == maturity_ops.project_fingerprint(paths)
    assert maturity_ops.Ladder(paths).project_rung() == "signed-off"

    maturity_ops.mark_checked("Price", root=root)  # a check isn't a change to the model
    assert maturity_ops.Ladder(paths).project_rung() == "signed-off"

    node_ops.add_node("Supply", root=root)
    assert maturity_ops.Ladder(paths).project_rung() == "proposed"


def test_a_version_signoff_covers_the_model_and_is_read_from_another_branch(two_node_project_root: Path) -> None:
    from latris.operations import nodes as node_ops

    root = two_node_project_root
    paths = require_project(root)
    node = lineage_ops.ensure_root_lineage(root)
    maturity_ops.mark_checked(node.id, root=root)  # writes the version's own file
    maturity_ops.approve(node.id, root=root)
    node = load_model(LineageNode, paths.lineage_node_yaml)
    assert maturity_ops.Ladder(paths).rung(node) == "signed-off"
    assert maturity_ops.Ladder(paths, ref="HEAD").rung(node) == "signed-off"  # as committed, without a checkout
    assert maturity_ops.project_fingerprint(paths, ref="HEAD") == maturity_ops.project_fingerprint(paths)

    node_ops.add_node("Supply", root=root)
    assert maturity_ops.Ladder(paths).rung(node) == "checked"  # the sign-off covered the model as it was
    assert maturity_ops.Ladder(paths, ref="HEAD").rung(node) == "checked"
    assert maturity_ops.Ladder(paths, ref="HEAD~1").rung(node) == "signed-off"


def test_the_model_as_a_whole_has_no_check(two_node_project_root: Path) -> None:
    with pytest.raises(ValueError, match="isn't checked item by item"):
        maturity_ops.mark_checked("", root=two_node_project_root)


def test_an_ai_driven_session_cannot_mark_checked(two_node_project_root: Path, monkeypatch) -> None:
    from latris.schema.common import DEFAULT_ORIGIN_ENV

    monkeypatch.setenv(DEFAULT_ORIGIN_ENV, "ai-proposed")
    head = _head(two_node_project_root)
    with pytest.raises(ValueError, match="only a person can mark something checked"):
        maturity_ops.mark_checked("Price", root=two_node_project_root)
    assert _head(two_node_project_root) == head and _clean(two_node_project_root)


# ── Derived badges ───────────────────────────────────────────────────────


def test_badges_all_false_on_a_bare_factor(two_node_project_root: Path) -> None:
    root = two_node_project_root
    price = load_model(Substrate, require_project(root).conceptual_yaml).entities[0]
    badges = maturity_ops.compute_badges(price.id, model_type="fcm", root=root)
    assert badges.model_dump() == {
        "has_evidence": False,
        "has_challenges": False,
        "has_formalism": False,
        "has_quantification": False,
        "has_confirmed_prediction": False,
    }


def test_badges_evidence_and_open_challenges_are_per_target(two_node_project_root: Path) -> None:
    from latris.operations import challenges as ch_ops
    from latris.operations import evidence as evidence_ops
    from latris.operations import references as ref_ops

    root = two_node_project_root
    price, demand = load_model(Substrate, require_project(root).conceptual_yaml).entities
    ref_ops.add_reference("smith2023", title="X", root=root)
    evidence_ops.add_evidence(price.id, "description", "smith2023", root=root)
    ch, _ = ch_ops.open_challenge(price.id, "arguable", root=root)

    on_price = maturity_ops.compute_badges(price.id, root=root)
    assert on_price.has_evidence and on_price.has_challenges
    on_demand = maturity_ops.compute_badges(demand.id, root=root)
    assert not on_demand.has_evidence and not on_demand.has_challenges

    ch_ops.resolve_challenge(ch.id, "modified", root=root)
    assert not maturity_ops.compute_badges(price.id, root=root).has_challenges  # only open ones count


def test_badges_formalism_follows_model_type(two_node_project_root: Path) -> None:
    root = two_node_project_root
    price, demand = load_model(Substrate, require_project(root).conceptual_yaml).entities
    mapping_ops.map_to_view(price.id, "fcm", root=root)
    assert maturity_ops.compute_badges(price.id, root=root).has_formalism
    assert maturity_ops.compute_badges(price.id, model_type="fcm", root=root).has_formalism
    assert not maturity_ops.compute_badges(price.id, model_type="sd", root=root).has_formalism
    assert not maturity_ops.compute_badges(demand.id, root=root).has_formalism


def test_badges_quantification_skips_unreadable_parameter_files(sd_bathtub_root: Path) -> None:
    from latris.operations.nodes import list_nodes

    root = sd_bathtub_root
    ids = {n.label: n.id for n in list_nodes(root=root)}
    params = require_project(root).parameters_dir
    (params / "sd-aaa-broken.yaml").write_text("entries: not-a-list\n", encoding="utf-8")
    (params / "sd-aab-not-yaml.yaml").write_text("entries: [unclosed\n", encoding="utf-8")
    assert maturity_ops.compute_badges(ids["Drain Rate"], model_type="sd", root=root).has_quantification
    assert not maturity_ops.compute_badges(ids["Tap"], model_type="sd", root=root).has_quantification  # reads every file
    assert not maturity_ops.compute_badges(ids["Drain Rate"], model_type="fcm", root=root).has_quantification
    assert not maturity_ops.compute_badges(ids["Drain Rate"], root=root).has_quantification


def test_badges_confirmed_prediction_is_project_wide(two_node_project_root: Path) -> None:
    from latris.operations import provenance as prov_ops
    from latris.repo.yaml_io import dump_model
    from latris.schema import PredictionLog

    root = two_node_project_root
    paths = require_project(root)
    price = load_model(Substrate, paths.conceptual_yaml).entities[0]
    prov_ops.add_prediction("Demand falls", horizon="6 months", root=root)
    assert not maturity_ops.compute_badges(price.id, root=root).has_confirmed_prediction

    log = load_model(PredictionLog, paths.predictions_yaml)
    log.entries[0].resolution = "confirmed"
    dump_model(log, paths.predictions_yaml)
    assert maturity_ops.compute_badges(price.id, root=root).has_confirmed_prediction


def test_a_ladder_finds_each_things_signoffs_in_the_order_given(two_node_project_root: Path) -> None:
    """Sign-offs on several things, interleaved: each thing's come back in the order recorded, the project's
    (target ``None``) apart, and a thing with none has none."""
    from latris.operations import provenance as prov_ops

    root = two_node_project_root
    paths = require_project(root)
    price, demand = load_model(Substrate, paths.conceptual_yaml).entities[:2]
    maturity_ops.approve(price.id, role="First", root=root)
    prov_ops.record_signoff(role="Model", root=root)
    maturity_ops.approve(price.id, role="Second", root=root)

    ladder = maturity_ops.Ladder(paths)
    assert [s.role for s in ladder.about(price.id)] == ["First", "Second"]
    assert [s.role for s in ladder.about(None)] == ["Model"]
    assert ladder.about(demand.id) == []
    assert ladder.rung(price) == "signed-off" and ladder.rung(demand) == "proposed"
    ladder.about(price.id).clear()  # a caller's copy: the ladder keeps its own
    assert len(ladder.about(price.id)) == 2


def test_ladders_reads_each_ref_once(two_node_project_root: Path, monkeypatch) -> None:
    paths = require_project(two_node_project_root)
    reads: list[str | None] = []
    real = maturity_ops._signoffs
    monkeypatch.setattr(maturity_ops, "_signoffs", lambda p, ref: reads.append(ref) or real(p, ref))

    ladders = maturity_ops.Ladders(paths)
    assert ladders.at() is ladders.at(None)
    assert ladders.at("HEAD") is ladders.at("HEAD") and ladders.at("HEAD") is not ladders.at()
    assert reads == [None, "HEAD"]
