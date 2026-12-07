"""Tests for findings operations — CRUD, generators, staleness."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import edges as edge_ops
from latris.operations import maturity as maturity_ops
from latris.operations import nodes as node_ops
from latris.operations.findings import (
    check_staleness,
    get_finding,
    list_findings,
    record_finding,
    record_new_finding,
)
from latris.operations.init import init_project
from latris.repo import git
from latris.schema.findings import Finding
from latris.schema.ids import new_id

# ── Fixtures ────────────────────────────────────────────────────────────


@pytest.fixture
def project(tmp_path: Path, git_identity):
    root = tmp_path / "demo"
    init_project(root, statement="Q?")
    a, _ = node_ops.add_node("A", root=root)
    b, _ = node_ops.add_node("B", root=root)
    c, _ = node_ops.add_node("C", root=root)
    edge_ab, _ = edge_ops.add_edge(a.id, b.id, root=root)
    edge_bc, _ = edge_ops.add_edge(b.id, c.id, root=root)
    return root, a, b, c, edge_ab, edge_bc


# ── Schema round-trip ───────────────────────────────────────────────────


class TestSchemaRoundTrip:
    def test_finding_serialise_deserialise(self):
        f = Finding(
            id=new_id("finding"),
            category="structure",
            model_type="cld",
            statement="Found 3 loops.",
            detail="R1, B1, R2",
            payload={"loop_count": 3, "reinforcing": 2, "balancing": 1},
            origin="data-derived",
            source_type="analysis-run",
            target_ids=["node_abc", "node_def"],
        )
        data = f.model_dump(mode="json")
        roundtripped = Finding.model_validate(data)
        assert roundtripped.id == f.id
        assert roundtripped.category == "structure"
        assert roundtripped.payload["loop_count"] == 3
        assert roundtripped.target_ids == ["node_abc", "node_def"]
        assert roundtripped.checked is None

    def test_finding_json_roundtrip(self):
        f = Finding(
            id=new_id("finding"),
            category="dynamics",
            model_type="fcm",
            statement="Converged.",
            payload={"converged": True},
        )
        json_str = f.model_dump_json()
        roundtripped = Finding.model_validate_json(json_str)
        assert roundtripped.id == f.id
        assert roundtripped.payload["converged"] is True


# ── CRUD operations ─────────────────────────────────────────────────────


class TestRecordFinding:
    def test_record_appends_to_jsonl(self, project):
        root, a, *_ = project
        finding = Finding(
            id=new_id("finding"),
            category="structure",
            model_type="cld",
            statement="Test finding.",
            model_commit=git.head_sha(root),
        )
        result, sha = record_finding(finding, root=root)
        assert result.id == finding.id
        assert sha

        jsonl = (root / "analysis" / "findings.jsonl").read_text(encoding="utf-8")
        lines = [line for line in jsonl.splitlines() if line]
        assert len(lines) == 1
        assert finding.id in lines[0]

    def test_record_creates_commit(self, project):
        root, *_ = project
        before = int(git.run_git(["rev-list", "--count", "HEAD"], cwd=root).stdout.strip())
        finding = Finding(
            id=new_id("finding"),
            category="inference",
            model_type="dag",
            statement="d-sep test.",
        )
        record_finding(finding, root=root)
        after = int(git.run_git(["rev-list", "--count", "HEAD"], cwd=root).stdout.strip())
        assert after == before + 1

    def test_record_new_finding_convenience(self, project):
        root, a, *_ = project
        finding, sha = record_new_finding(
            "A is important.",
            "sensitivity",
            "cld",
            target_ids=[a.id],
            root=root,
        )
        assert finding.id.startswith("finding_")
        assert finding.category == "sensitivity"
        assert finding.model_commit  # non-empty
        assert sha


class TestListFindings:
    def test_list_empty(self, project):
        root, *_ = project
        assert list_findings(root=root) == []

    def test_list_newest_first(self, project):
        root, *_ = project
        for i in range(3):
            record_new_finding(f"Finding {i}", "structure", "cld", root=root)
        results = list_findings(root=root)
        assert len(results) == 3
        assert results[0].statement == "Finding 2"
        assert results[2].statement == "Finding 0"

    def test_list_filter_by_category(self, project):
        root, *_ = project
        record_new_finding("Loops found.", "structure", "cld", root=root)
        record_new_finding("Central node.", "sensitivity", "cld", root=root)
        record_new_finding("Model valid.", "diagnostics", "cld", root=root)

        structure = list_findings(category="structure", root=root)
        assert len(structure) == 1
        assert structure[0].statement == "Loops found."

    def test_list_filter_by_model_type(self, project):
        root, *_ = project
        record_new_finding("CLD loops.", "structure", "cld", root=root)
        record_new_finding("DAG paths.", "structure", "dag", root=root)

        cld_only = list_findings(model_type="cld", root=root)
        assert len(cld_only) == 1
        assert "CLD" in cld_only[0].statement

    def test_list_filter_by_maturity(self, project):
        root, *_ = project
        f1, _ = record_new_finding("Draft one.", "structure", "cld", root=root)
        maturity_ops.mark_checked(f1.id, root=root)
        f2, _ = record_new_finding("Draft two.", "structure", "cld", root=root)
        f3, _ = record_new_finding("Draft three.", "structure", "cld", root=root)
        maturity_ops.approve(f3.id, role="Lead", root=root)

        checked = list_findings(maturity="checked", root=root)
        assert [f.statement for f in checked] == ["Draft one."]
        assert [f.statement for f in list_findings(maturity="signed-off", root=root)] == ["Draft three."]

        proposed = list_findings(maturity="proposed", root=root)
        assert len(proposed) == 1

    def test_list_filter_by_target_id(self, project):
        root, a, b, *_ = project
        record_new_finding("About A.", "structure", "cld", target_ids=[a.id], root=root)
        record_new_finding("About B.", "structure", "cld", target_ids=[b.id], root=root)

        a_findings = list_findings(target_id=a.id, root=root)
        assert len(a_findings) == 1
        assert a_findings[0].statement == "About A."

    def test_list_with_limit(self, project):
        root, *_ = project
        for i in range(5):
            record_new_finding(f"F{i}", "structure", "cld", root=root)
        results = list_findings(limit=2, root=root)
        assert len(results) == 2


class TestGetFinding:
    def test_get_by_exact_id(self, project):
        root, *_ = project
        f, _ = record_new_finding("Test.", "structure", "cld", root=root)
        fetched = get_finding(f.id, root=root)
        assert fetched.id == f.id

    def test_get_by_prefix(self, project):
        root, *_ = project
        f, _ = record_new_finding("Test.", "structure", "cld", root=root)
        prefix = f.id[:20]
        fetched = get_finding(prefix, root=root)
        assert fetched.id == f.id

    def test_get_not_found(self, project):
        root, *_ = project
        with pytest.raises(ValueError, match="no finding matches"):
            get_finding("finding_NOPE", root=root)


class TestFindingOnTheLadder:
    def test_checking_a_finding_records_who_and_when(self, project, git_identity):
        root, *_ = project
        f, _ = record_new_finding("Draft.", "structure", "cld", root=root)
        level, sha = maturity_ops.mark_checked(f.id, root=root)
        assert level == "checked" and sha

        reloaded = get_finding(f.id, root=root)
        assert reloaded.checked is not None and reloaded.checked.author.name == git_identity[0]
        assert reloaded.checked.at is not None

    def test_editing_a_checked_finding_sends_it_back_to_proposed(self, project):
        from latris.operations.findings import edit_finding

        root, *_ = project
        f, _ = record_new_finding("Read me.", "structure", "cld", root=root)
        maturity_ops.mark_checked(f.id, root=root)
        maturity_ops.approve(f.id, root=root)
        assert maturity_ops.rung(f.id, root=root) == "signed-off"
        edited, _ = edit_finding(f.id, statement="Read me again.", root=root)
        assert edited.checked is None and maturity_ops.rung(f.id, root=root) == "proposed"


# ── Staleness ───────────────────────────────────────────────────────────


class TestStaleness:
    def test_not_stale_when_commit_matches(self, project):
        root, a, *_ = project
        f, _ = record_new_finding("About A.", "structure", "cld", target_ids=[a.id], root=root)
        assert not check_staleness(f, root=root)

    def test_stale_when_target_deleted(self, project):
        root, a, b, c, *_ = project
        f, _ = record_new_finding("About C.", "structure", "cld", target_ids=[c.id], root=root)
        # Delete node C
        node_ops.remove_node(c.id, root=root)
        assert check_staleness(f, root=root)

    def test_not_stale_when_target_still_exists(self, project):
        root, a, b, *_ = project
        f, _ = record_new_finding("About A.", "structure", "cld", target_ids=[a.id], root=root)
        # Add another node (changes HEAD) but don't touch A
        node_ops.add_node("D", root=root)
        assert not check_staleness(f, root=root)

    def test_not_stale_without_target_ids(self, project):
        root, *_ = project
        f, _ = record_new_finding("Global.", "diagnostics", "cld", root=root)
        node_ops.add_node("D", root=root)
        assert not check_staleness(f, root=root)

    def test_stale_when_target_edge_reclassified_to_non_causal(self, project):
        """Phase 3 (AI interrogation): reclassify a causal edge to a
        non-causal kind invalidates findings that depend on it. Loop
        and centrality findings rest on the causal-edge subgraph; once
        the edge is governance/decision_rule/etc. the claim no longer
        holds."""
        root, a, b, c, edge_ab, _ = project
        f, _ = record_new_finding(
            "Edge AB anchors a loop.",
            "structure",
            "cld",
            target_ids=[edge_ab.id],
            root=root,
        )
        # Reclassify the target edge from causal → governance.
        edge_ops.retype_edge(edge_ab.id, "governance", root=root)
        assert check_staleness(f, root=root)

    def test_not_stale_when_edge_reclassified_among_non_causal(self, project):
        """A reclassify between non-causal kinds shouldn't trip
        staleness — only the causal → non-causal transition matters
        for loop / centrality findings."""
        root, a, b, c, edge_ab, _ = project
        # First retype to governance and record a finding from there.
        edge_ops.retype_edge(edge_ab.id, "governance", root=root)
        f, _ = record_new_finding(
            "Edge AB note.",
            "structure",
            "cld",
            target_ids=[edge_ab.id],
            root=root,
        )
        # Now retype again, but only between non-causal kinds.
        edge_ops.retype_edge(edge_ab.id, "decision_rule", root=root)
        assert not check_staleness(f, root=root)


def test_remove_finding_drops_pointers_to_it(two_node_project_root) -> None:
    from latris.operations.findings import remove_finding
    from latris.repo.layout import ProjectPaths
    from latris.repo.yaml_io import rewrite_jsonl

    old, _ = record_new_finding("Old reading", "structure", "cld", target_ids=["Price"], root=two_node_project_root)
    new, _ = record_new_finding("New reading", "structure", "cld", target_ids=["Price"], root=two_node_project_root)
    assert old.target_ids == new.target_ids and old.target_ids[0].startswith("node_")  # stored as the ID
    # Nothing writes ``supersedes`` today; a file from an older version can carry it.
    records = list_findings(root=two_node_project_root)
    next(r for r in records if r.id == old.id).supersedes.append(new.id)
    rewrite_jsonl(records, ProjectPaths(two_node_project_root).findings_jsonl)
    assert new.id in get_finding(old.id, root=two_node_project_root).supersedes
    remove_finding(new.id, root=two_node_project_root)
    assert get_finding(old.id, root=two_node_project_root).supersedes == []
