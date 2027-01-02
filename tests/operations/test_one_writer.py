"""Guard: one writer for provenance entries.

An entry (evidence, an assumption, a decision, an exclusion, a question, a challenge, a sign-off) is
constructed and stored by ``operations/provenance.py`` and by nothing else, so each one gets an ID,
the responsible person, its origin and the agent that wrote it the same way. Design:
docs/engineering/PROVENANCE.md → "Guards" ("One writer").
"""

from __future__ import annotations

import ast
from pathlib import Path

import latris
from latris.operations import provenance
from latris.operations.init import init_project
from latris.repo.layout import ProjectPaths
from latris.schema import ENTRY_KINDS, Entry, HumanActor

PACKAGE = Path(latris.__file__).parent
THE_WRITER = "operations/provenance.py"
ENTRY_MODELS = {kind.model.__name__ for kind in ENTRY_KINDS}
ENTRY_FILES = {kind.file for kind in ENTRY_KINDS}
# Every way a file is written (repo/yaml_io.py, operations/_logs.py).
WRITES = {"dump_model", "dump_raw", "append_entry", "_append"}

# Modules that construct an entry or write an entry file themselves, with the reason. Empty, and it stays
# empty: a new one belongs behind ``operations/provenance.py``.
ELSEWHERE: dict[str, str] = {}


def _called(node: ast.Call) -> str | None:
    return node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", None)


def _names_an_entry_file(node: ast.Call) -> bool:
    return any(isinstance(n, ast.Attribute) and n.attr in ENTRY_FILES for n in ast.walk(node))


def _breaks_the_rule(tree: ast.AST) -> list[str]:
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _called(node)
        if name in ENTRY_MODELS:
            found.append(f"constructs {name}")
        elif name in WRITES and _names_an_entry_file(node):
            found.append(f"writes an entry file with {name}")
    return found


def test_the_registry_lists_every_kind_of_entry() -> None:
    def subclasses(model: type) -> set[type]:
        return {s for sub in model.__subclasses__() for s in {sub, *subclasses(sub)}}

    assert {kind.model for kind in ENTRY_KINDS} == subclasses(Entry)
    assert [kind.name for kind in ENTRY_KINDS] == [
        "evidence", "assumption", "decision", "exclusion", "question", "challenge", "signoff",
        "contribution",
    ]


def test_every_kind_has_one_file_in_provenance(tmp_path: Path) -> None:
    paths = ProjectPaths(tmp_path)
    files = [getattr(paths, kind.file) for kind in ENTRY_KINDS]
    assert len(set(files)) == len(ENTRY_KINDS)
    assert {f.parent for f in files} == {paths.provenance_dir}


def test_a_new_project_has_each_kinds_empty_log_and_no_old_files(tmp_path: Path, git_identity: None) -> None:
    paths = init_project(tmp_path / "demo", statement="A demo.")
    for kind in ENTRY_KINDS:
        assert provenance.load_entries(paths, kind.model).entries == []
        assert getattr(paths, kind.file).exists()
    assert not (paths.root / "substrate" / "attributes" / "evidence-links.yaml").exists()
    assert not (paths.root / "ai" / "challenges.yaml").exists()


def test_only_the_one_writer_constructs_an_entry_or_writes_an_entry_file() -> None:
    found = {}
    for path in sorted(PACKAGE.rglob("*.py")):
        rel = path.relative_to(PACKAGE).as_posix()
        if rel == THE_WRITER or rel.startswith("schema/"):
            continue
        broken = _breaks_the_rule(ast.parse(path.read_text(encoding="utf-8")))
        if broken:
            found[rel] = sorted(set(broken))
    assert set(found) == set(ELSEWHERE), (
        f"an entry is constructed with operations/provenance.new_entry and stored with its save_entries or "
        f"append; ELSEWHERE only shrinks. Found: {found}"
    )


def test_the_guard_sees_both_ways_of_breaking_the_rule() -> None:
    made = ast.parse("entry = Assumption(id='a', statement='s', author=who)")
    written = ast.parse("dump_model(log, paths.evidence_yaml)")
    appended = ast.parse("_logs.append_entry(QuestionLog, paths.questions_yaml, q)")
    fine = ast.parse("log = load_model(EvidenceLog, paths.evidence_yaml)\ndump_model(lib, paths.references_yaml)")
    assert _breaks_the_rule(made) == ["constructs Assumption"]
    assert _breaks_the_rule(written) == ["writes an entry file with dump_model"]
    assert _breaks_the_rule(appended) == ["writes an entry file with append_entry"]
    assert _breaks_the_rule(fine) == []


def test_new_entry_stamps_every_kind_the_same_way(tmp_path: Path, git_identity: None, monkeypatch) -> None:
    paths = init_project(tmp_path / "demo", statement="A demo.")
    extra = {"evidence": {"attribute": "framing", "bibkey": "smith2020"},
             "decision": {"rationale": "because"}, "exclusion": {"rationale": "because"},
             "contribution": {"session_id": "session_01EXAMPLE", "activity_id": "activity_01EXAMPLE",
                              "structure": True, "answer": {"form": "text", "text": "Something said."}}}

    def make(kind):
        return provenance.new_entry(kind.model, paths, statement="Something said.", **extra.get(kind.name, {}))

    for kind in ENTRY_KINDS:
        entry = make(kind)
        assert entry.id.startswith(f"{kind.name}_")
        assert isinstance(entry.author, HumanActor) and entry.author.name
        assert (entry.origin, entry.agent, entry.checked, entry.closed) == ("human-direct", None, None, None)

    monkeypatch.setenv("LATRIS_DEFAULT_ORIGIN", "ai-proposed")
    monkeypatch.setenv("LATRIS_RECORDED_BY_AGENT", "claude-code")
    for kind in ENTRY_KINDS:
        entry = make(kind)
        assert (entry.origin, entry.agent) == ("ai-proposed", "claude-code")
        assert entry.author.name  # the responsible person, still


def test_evidence_goes_with_its_target_and_what_was_argued_stays(tmp_path: Path, git_identity: None) -> None:
    from latris.operations import challenges, evidence, nodes, references
    from latris.schema import Assumption, Challenge, Evidence

    paths = init_project(tmp_path / "demo", statement="A demo.")
    price, _ = nodes.add_node("Price", root=paths.root)
    demand, _ = nodes.add_node("Demand", root=paths.root)
    references.add_reference("smith2020", title="Prices", root=paths.root)
    for node in (price, demand):
        evidence.add_evidence(node.id, "existence", "smith2020", root=paths.root)
    provenance.add_assumption("Prices are set weekly.", target_id=price.id, root=paths.root)
    challenges.open_challenge(price.id, "Is price really a driver?", root=paths.root)

    nodes.remove_node("Price", root=paths.root)

    assert [e.target_id for e in provenance.load_entries(paths, Evidence).entries] == [demand.id]
    assert [e.target_id for e in provenance.load_entries(paths, Assumption).entries] == [price.id]
    assert [e.target_id for e in provenance.load_entries(paths, Challenge).entries] == [price.id]
