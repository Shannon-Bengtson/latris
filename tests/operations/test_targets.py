"""The one resolver for what an entry is about (``operations/targets.py``), and the writers that use it.

Each writer is held to the same rule: what it is given resolves to an address in the project, or the entry
is not written.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import latris
from latris.exporters import markdown
from latris.operations import challenges, evidence, integrity, maturity, provenance, targets
from latris.operations._resolve import ResolveError
from latris.operations.edges import add_edge
from latris.operations.findings import record_new_finding
from latris.operations.init import init_project
from latris.operations.lineage import create_milestone
from latris.operations.nodes import add_node
from latris.operations.references import add_reference
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, load_model
from latris.schema import Decision, DecisionLog, HumanActor, LineageNode, QuestionLog, SignoffLog, new_id


@pytest.fixture
def project(tmp_path: Path, git_identity):
    root = tmp_path / "demo"
    init_project(root, statement="Why are nurses leaving?")
    workload, _ = add_node("Workload", root=root)
    burnout, _ = add_node("Burnout", root=root)
    link, _ = add_edge("Workload", "Burnout", root=root)
    add_reference("smith2023", "Workload and burnout", root=root)
    return root, workload, burnout, link


def _head(root: Path) -> str:
    return git.run_git(["rev-parse", "HEAD"], cwd=root).stdout.strip()


# ── Finding a target ────────────────────────────────────────────────────


def test_nothing_named_is_the_model(project) -> None:
    root, *_ = project
    assert targets.resolve(None, root) == targets.Address("project", None)
    assert targets.resolve("  ", root, attribute="framing") == targets.Address("project", None, "framing")


def test_a_factor_and_a_link_by_what_a_person_types(project) -> None:
    root, workload, _, link = project
    assert targets.resolve("workload", root) == targets.Address("factor", workload.id)
    assert targets.resolve(workload.id[:-2], root).target_id == workload.id
    assert targets.resolve("Workload -> Burnout", root) == targets.Address("link", link.id)
    assert targets.resolve(link.id, root, attribute="polarity") == targets.Address("link", link.id, "polarity")


def test_a_finding_a_milestone_and_a_version_by_id(project) -> None:
    root, workload, *_ = project
    finding, _ = record_new_finding("Burnout follows workload.", "structure", "cld", target_ids=[workload.id], root=root)
    milestone, _ = create_milestone("First draft", root=root)
    version = load_model(LineageNode, ProjectPaths(root).lineage_node_yaml)
    assert targets.resolve(finding.id, root) == targets.Address("finding", finding.id)
    assert targets.resolve(milestone.id, root) == targets.Address("milestone", milestone.id)
    assert targets.resolve(version.id, root) == targets.Address("version", version.id)
    for target_id in (workload.id, finding.id, milestone.id, version.id, None):
        assert targets.exists(target_id, root)


def test_what_names_nothing_is_refused(project) -> None:
    root, *_ = project
    with pytest.raises(ResolveError, match="nothing matches 'Staffing'"):
        targets.resolve("Staffing", root)
    with pytest.raises(ResolveError, match="nothing matches"):
        targets.resolve(new_id("finding"), root)  # well formed, and not here
    with pytest.raises(ResolveError, match="no link from 'Burnout' to 'Workload'"):
        targets.resolve("Burnout -> Workload", root)
    assert not targets.exists(new_id("node"), root)


def test_an_entry_is_never_about_an_entry(project) -> None:
    root, workload, *_ = project
    decision, _ = provenance.log_decision("Keep it.", "It matters.", target_id=workload.id, root=root)
    with pytest.raises(ResolveError, match="nothing matches"):
        provenance.add_question("Why?", target_id=decision.id, root=root)


# ── The attribute named ─────────────────────────────────────────────────


def test_attributes_a_kind_can_have(project) -> None:
    root, workload, _, link = project
    assert targets.resolve(None, root, attribute="boundary").attribute == "boundary"
    assert targets.resolve(workload.id, root, attribute="existence").attribute == "existence"
    assert targets.resolve(workload.id, root, attribute="sd:constant").attribute == "sd:constant"
    assert targets.resolve(link.id, root, attribute="weight").attribute == "weight"
    assert targets.resolve(link.id, root, attribute=" ").attribute is None


@pytest.mark.parametrize(
    ("target", "attribute", "says"),
    [
        (None, "polarity", "the model has no attribute 'polarity'"),
        ("Workload", "framing", "a factor has no attribute 'framing'"),
        ("Workload", "nope:constant", "a factor has no attribute 'nope:constant'"),
        ("Workload -> Burnout", "polarty", "a link has no attribute 'polarty'"),
    ],
)
def test_an_attribute_the_thing_does_not_have_is_refused(project, target, attribute, says) -> None:
    root, *_ = project
    with pytest.raises(ValueError, match=says):
        targets.resolve(target, root, attribute=attribute)


# ── Every writer resolves, or doesn't write ─────────────────────────────

WRITERS = {
    "assumption": lambda t, root: provenance.add_assumption("Holds.", target_id=t, root=root)[0],
    "decision": lambda t, root: provenance.log_decision("Keep it.", "It matters.", target_id=t, root=root)[0],
    "question": lambda t, root: provenance.add_question("Does it hold?", target_id=t, root=root)[0],
    "signoff": lambda t, root: provenance.record_signoff(target_id=t, root=root)[0],
    "challenge": lambda t, root: challenges.open_challenge(t, "Not so.", root=root)[0],
    "evidence": lambda t, root: evidence.add_evidence(t, "existence", "smith2023", root=root)[0],
}


@pytest.mark.parametrize("kind", sorted(WRITERS))
def test_a_writer_stores_the_id_a_label_names(project, kind) -> None:
    root, workload, _, link = project
    assert WRITERS[kind]("workload", root).target_id == workload.id
    if kind != "evidence":  # one citation per (target, attribute, source)
        assert WRITERS[kind]("Workload -> Burnout", root).target_id == link.id


@pytest.mark.parametrize("kind", sorted(WRITERS))
def test_a_writer_refuses_what_names_nothing(project, kind) -> None:
    root, *_ = project
    head = _head(root)
    with pytest.raises(ValueError, match="nothing matches 'no-such-thing'"):
        WRITERS[kind]("no-such-thing", root)
    assert _head(root) == head
    assert git.run_git(["status", "--porcelain"], cwd=root).stdout.strip() == ""


def test_evidence_and_challenges_check_the_attribute(project) -> None:
    root, workload, *_ = project
    with pytest.raises(ValueError, match="a factor has no attribute 'polarty'"):
        evidence.add_evidence("Workload", "polarty", "smith2023", root=root)
    with pytest.raises(ValueError, match="a factor has no attribute 'polarty'"):
        challenges.open_challenge("Workload", "Not so.", attribute="polarty", root=root)
    link, _ = evidence.add_evidence(None, "framing", "smith2023", root=root)
    assert (link.target_id, link.attribute) == (None, "framing")
    challenge, _ = challenges.open_challenge("Workload", "Not so.", attribute="description", root=root)
    assert (challenge.target_id, challenge.attribute) == (workload.id, "description")


def test_a_signoff_says_what_it_covers_in_words(project) -> None:
    root, _, _, link = project
    entry, _ = provenance.record_signoff(target_id="Workload -> Burnout", root=root)
    assert (entry.target_id, entry.statement) == (link.id, "Workload → Burnout")
    assert provenance.record_signoff(root=root)[0].statement == "Model"


def test_maturity_goes_through_the_same_resolver(project) -> None:
    root, workload, *_ = project
    finding, _ = record_new_finding("Burnout follows workload.", "structure", "cld", root=root)
    maturity.approve("Workload -> Burnout", root=root)
    maturity.approve(finding.id, root=root)
    signed = [s.target_id for s in load_model(SignoffLog, ProjectPaths(root).signoffs_yaml).entries]
    assert signed[1] == finding.id and signed[0].startswith("edge_")
    with pytest.raises(ValueError, match="nothing matches"):
        maturity.mark_checked("Staffing", root=root)
    with pytest.raises(ValueError, match="the model as a whole isn't checked item by item"):
        maturity.mark_checked("", root=root)


# ── Integrity: removed is history, never-anything is an error ───────────


def _decision_about(root: Path, target_id: str) -> None:
    """A decision as older versions could write it: the target kept as typed."""
    paths = ProjectPaths(root)
    log = load_model(DecisionLog, paths.decisions_yaml)
    log.entries.append(
        Decision(id=new_id("decision"), statement="Keep it.", rationale="It matters.", target_id=target_id,
                 author=HumanActor(name="Test"))
    )
    dump_model(log, paths.decisions_yaml)
    git.run_git(["commit", "-am", "decision"], cwd=root)


def test_integrity_tells_removed_from_never_anything(project) -> None:
    root, workload, *_ = project
    finding, _ = record_new_finding("Burnout follows workload.", "structure", "cld", root=root)
    maturity.approve(finding.id, root=root)  # a sign-off about a finding: about something that is there
    assert integrity.check_integrity(root=root).problems == []

    _decision_about(root, new_id("node"))  # a factor since removed
    _decision_about(root, "Workload")  # a label kept as text
    _decision_about(root, "no-such-thing")
    problems = {p.kind: p for p in integrity.check_integrity(root=root).problems}
    assert problems["audit_target_removed"].severity == "info"
    assert problems["unknown_target"].severity == "error"
    assert problems["unknown_target"].ids == ["Workload", "no-such-thing"]

    resolved, sha = integrity.resolve_unknown_targets(root=root)
    assert resolved == 1 and sha
    stored = [d.target_id for d in load_model(DecisionLog, ProjectPaths(root).decisions_yaml).entries]
    assert stored[1] == workload.id and stored[2] == "no-such-thing"
    assert [p.ids for p in integrity.check_integrity(root=root).problems if p.kind == "unknown_target"] == [
        ["no-such-thing"]
    ]
    assert integrity.resolve_unknown_targets(root=root) == (0, "")


# ── The report names what each entry is about ───────────────────────────


def test_the_report_names_each_entrys_target(project) -> None:
    root, *_ = project
    provenance.add_assumption("Rosters are stable.", target_id="Workload", root=root)
    provenance.log_decision("Keep the link.", "Survey data backs it.", target_id="Workload -> Burnout", root=root)
    provenance.add_question("Is this seasonal?", target_id="Burnout", root=root)
    provenance.add_question("Who is the audience?", root=root)
    out = markdown.render(ProjectPaths(root))
    assert "**Rosters are stable.** (about _Workload_)" in out
    assert "**Keep the link.** (about _Workload → Burnout_) — _Survey data backs it._" in out
    assert "- Is this seasonal? (about _Burnout_) _(raised by" in out
    assert "- Who is the audience? _(raised by" in out
    assert len(load_model(QuestionLog, ProjectPaths(root).questions_yaml).entries) == 2


def test_names_for_a_reader(project) -> None:
    root, workload, _, link = project
    assert targets.name_of(workload.id, root) == "Workload"
    assert targets.name_of(link.id, root, attribute="polarity") == "Workload → Burnout (polarity)"
    assert targets.name_of(None, root) == "the model"
    assert targets.name_of(new_id("node"), root) == "a factor since removed"
    assert targets.name_of("Staffing", root) == "'Staffing', which names nothing"


# ── Guard: one resolver ─────────────────────────────────────────────────

# The entries that are about a target. A module that makes one (by asking the one writer for it,
# ``operations/provenance.new_entry``, or by constructing a data link) takes the target through
# ``operations/targets.py``, or is listed below with the reason it needn't.
ENTRY_MODELS = {"DataLink"}
ENTRY_MAKERS = {"new_entry", "new_signoff"}

# Made with an ID the same operation just made or resolved, never with what a caller typed.
# This list only shrinks.
RESOLVED_ELSEWHERE = {
    "operations/view_attributes.py": "the question is raised about the link whose value was just set",
    "operations/compose.py": "the data links are about the factors and links the same call just created",
}


def _called(node: ast.Call) -> str | None:
    return node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", None)


def _constructs_an_entry(tree: ast.AST) -> bool:
    return any(
        isinstance(node, ast.Call) and _called(node) in ENTRY_MODELS | ENTRY_MAKERS for node in ast.walk(tree)
    )


def _uses_the_resolver(tree: ast.AST) -> bool:
    return any(
        isinstance(node, ast.ImportFrom) and node.module == "latris.operations.targets" for node in ast.walk(tree)
    )


def test_every_entry_writer_goes_through_the_one_resolver() -> None:
    package = Path(latris.__file__).parent
    unresolved = set()
    for path in sorted(package.rglob("*.py")):
        rel = path.relative_to(package).as_posix()
        if rel.startswith("schema/"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if _constructs_an_entry(tree) and not _uses_the_resolver(tree):
            unresolved.add(rel)
    assert unresolved == set(RESOLVED_ELSEWHERE), (
        "a module that writes an entry resolves its target with operations/targets.py (resolve / resolve_id); "
        "RESOLVED_ELSEWHERE only shrinks"
    )
