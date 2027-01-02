"""The worked example's transcript is reproducible: two runs on one commit write the same bytes.

The transcript is committed, so a run that prints a random folder, a time or a commit id made from
the time rewrites thousands of lines that mean nothing, and any two drafts that regenerate it
conflict (#311). ``worked_example.deterministic`` puts Latris's clock, its ULIDs and git's commit
dates on a fixed clock. This runs a short stretch of the example twice, each in its own Python with a
different hash seed (so an order taken from a set shows up too), and compares the transcripts. The
whole example is too slow to run twice here; ``tests/test_worked_example.py --slow`` runs it once.
"""

from __future__ import annotations

import difflib
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent

_STRETCH = r'''
import sys
from pathlib import Path

from worked_example.worked_example import run_worked_example


def stretch(ex):
    root = str(ex.root)
    ex.section("Setup", "A project with a small network.")
    ex.run(["init", root, "--question", "Does clean air keep people well?"])
    import os
    os.chdir(ex.root)
    for label in ("Transport Policy", "Vehicle Emissions", "Air Quality", "Respiratory Health"):
        ex.run(["node", "add", label, "--kind", "variable"])
    ex.run(["node", "show", "Vehicle Emissions"])
    ex.section("Network", "Links, a model type and its tables.")
    for a, b in (("Transport Policy", "Vehicle Emissions"), ("Vehicle Emissions", "Air Quality"),
                 ("Air Quality", "Respiratory Health")):
        ex.run(["edge", "add", a, b, "--kind", "causal"])
    ex.run(["project", "select-models", "bn"])
    ex.run(["project", "show"])
    for label in ("Transport Policy", "Vehicle Emissions", "Air Quality", "Respiratory Health"):
        ex.run(["bn", "set-state-space", label, "low,high"])
    ex.run(["bn", "set-cpt", "Transport Policy", "--probs", "0.6,0.4"])
    ex.run(["bn", "set-cpt", "Vehicle Emissions", "--parents", "Transport Policy", "--probs", "0.3,0.7,0.8,0.2"])
    ex.run(["bn", "set-cpt", "Air Quality", "--parents", "Vehicle Emissions", "--probs", "0.7,0.3,0.2,0.8"])
    ex.run(["bn", "set-cpt", "Respiratory Health", "--parents", "Air Quality", "--probs", "0.9,0.1,0.4,0.6"])
    ex.section("Results", "Recorded results: their ids, times and commits.")
    ex.run(["bn", "marginals"])
    ex.run(["bn", "explain", "--evidence", "Respiratory Health=high"])
    ex.run(["log", "--limit", "10"])


ex = run_worked_example(output_dir=Path(sys.argv[1]), build=stretch, demo_dir=Path(sys.argv[2]))
if ex.failures:
    raise SystemExit("\n".join(ex.failures))
'''


def _run(out: Path, demo: Path, seed: str) -> str:
    env = {**os.environ, "PYTHONHASHSEED": seed, "LATRIS_AI_MOCK": "1"}
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(REPO), env.get("PYTHONPATH", "")) if p)
    done = subprocess.run([sys.executable, "-c", _STRETCH, str(out), str(demo)], cwd=REPO, env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr
    return (out / "worked_example_output.md").read_text(encoding="utf-8")


@pytest.mark.xdist_group("worked-example-reproducible")
def test_two_runs_write_the_same_transcript(tmp_path: Path):
    demo = tmp_path / "demo"  # the same folder for both runs, as the real example's is fixed
    first = _run(tmp_path / "one", demo, "1")
    second = _run(tmp_path / "two", demo, "2")
    assert "### `latris bn explain" in first and "commit " in first
    assert first == second


# Two runs of one project, the second with a command that commits added at the end of its first
# section. Real commit ids would differ in every commit after it; the stand-ins don't (#331).
_INSERTED = r"""
import subprocess
import sys
from pathlib import Path

from worked_example.worked_example import run_worked_example

extra = sys.argv[3] == "extra"
real = []


def stretch(ex):
    import os
    ex.section("Setup", "A project with a few factors.")
    ex.run(["init", str(ex.root), "--question", "Does clean air keep people well?"])
    os.chdir(ex.root)
    for label in ("Transport Policy", "Vehicle Emissions", "Air Quality"):
        ex.run(["node", "add", label, "--kind", "variable"])
    if extra:
        ex.run(["node", "add", "Road Noise", "--kind", "variable"])
    ex.section("Links", "Each link is a commit, and the log names them.")
    ex.run(["edge", "add", "Transport Policy", "Vehicle Emissions", "--kind", "causal"])
    ex.run(["edge", "add", "Vehicle Emissions", "Air Quality", "--kind", "causal"])
    ex.run(["log", "--limit", "2"])
    real.extend(subprocess.run(["git", "rev-list", "HEAD"], capture_output=True, text=True,
                               encoding="utf-8", check=True).stdout.split())


ex = run_worked_example(output_dir=Path(sys.argv[1]), build=stretch, demo_dir=Path(sys.argv[2]))
if ex.failures:
    raise SystemExit("\n".join(ex.failures))
(Path(sys.argv[1]) / "real-ids.txt").write_text("\n".join(real), encoding="utf-8")
"""


def _run_inserted(out: Path, demo: Path, extra: bool) -> tuple[str, list[str]]:
    env = {**os.environ, "LATRIS_AI_MOCK": "1"}
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(REPO), env.get("PYTHONPATH", "")) if p)
    done = subprocess.run([sys.executable, "-c", _INSERTED, str(out), str(demo), "extra" if extra else "plain"],
                          cwd=REPO, env=env, capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr
    real = (out / "real-ids.txt").read_text(encoding="utf-8").split()
    return (out / "worked_example_output.md").read_text(encoding="utf-8"), real


def _blocks(transcript: str) -> list[str]:
    """The transcript cut at each command's heading: a command's own part is its block."""
    return re.split(r"(?m)^(?=### `latris )", transcript)


@pytest.mark.xdist_group("worked-example-reproducible")
def test_a_command_added_mid_project_changes_only_its_own_part(tmp_path: Path):
    demo = tmp_path / "demo"
    plain, plain_real = _run_inserted(tmp_path / "plain", demo, extra=False)
    extra, extra_real = _run_inserted(tmp_path / "extra", demo, extra=True)

    added = [b for b in _blocks(extra) if b.startswith("### `latris node add Road Noise")]
    assert len(added) == 1
    own = set(added[0].splitlines()) | {""}
    changes = [op for op in difflib.SequenceMatcher(None, plain.splitlines(), extra.splitlines(), autojunk=False)
               .get_opcodes() if op[0] != "equal"]
    assert [op[0] for op in changes] == ["insert"]  # lines added, none changed or removed
    _, _, _, j1, j2 = changes[0]
    assert set(extra.splitlines()[j1:j2]) <= own

    # The real ids did change after the added commit, and none of them is printed.
    assert set(plain_real[:2]).isdisjoint(extra_real)  # the two links, made after it (newest first)
    for real in plain_real + extra_real:
        assert real[:7] not in plain and real[:7] not in extra
    # The log names the commits the edge commands made, by the stand-ins those printed.
    blocks = {b.split("\n", 1)[0]: b for b in _blocks(plain)}
    edge = re.search(r"commit ([0-9a-f]{7,40})", blocks["### `latris edge add Vehicle Emissions Air Quality --kind causal`"])
    assert edge is not None and edge.group(1) in blocks["### `latris log --limit 2`"]


def _stand_ins_for(folder: Path, content: str) -> tuple[list[str], dict[str, str]]:
    """Commits made in a fresh repository, each given its stand-in as the harness gives them."""
    from worked_example.worked_example import StandIns

    repo = folder / "project"
    repo.mkdir(parents=True)
    git = ["git", "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid", "-c", "commit.gpgsign=false"]
    subprocess.run([*git, "init", "-q"], cwd=repo, check=True)
    ins = StandIns(folder=folder)
    ins.start_section("Setup")
    shas = []
    for cmd in ("latris node add A", "latris node add A", "latris node add B"):
        (repo / "f.txt").write_text(content + cmd + str(len(shas)), encoding="utf-8")
        subprocess.run([*git, "add", "f.txt"], cwd=repo, check=True)
        subprocess.run([*git, "commit", "-qm", cmd], cwd=repo, check=True)
        ins.record(cmd)
        shas.append(subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True,
                                   encoding="utf-8", check=True).stdout.strip())
    return shas, ins.ids


def test_a_stand_in_reads_as_a_commit_id_and_is_the_same_each_time(tmp_path: Path):
    from worked_example.worked_example import StandIns

    shas, ids = _stand_ins_for(tmp_path / "one", "first ")
    other_shas, other_ids = _stand_ins_for(tmp_path / "two", "second ")
    assert set(shas).isdisjoint(other_shas)  # different commits ...
    assert [ids[s] for s in shas] == [other_ids[s] for s in other_shas]  # ... the same stand-ins
    assert len(set(ids.values())) == 3  # a command run twice still gives two
    assert all(re.fullmatch(r"[0-9a-f]{40}", v) for v in ids.values())

    ins = StandIns(ids=ids)
    real, sub = shas[0], ids[shas[0]]
    text = f"commit {real[:10]} ({real}) and {real[:7]}; not abcdef0123, 2026010508 or node_01KE6ME0T6"
    assert ins.apply(text) == f"commit {sub[:10]} ({sub}) and {sub[:7]}; not abcdef0123, 2026010508 or node_01KE6ME0T6"


def _stand_ins_of(folder: Path, steps: list[tuple[str, str]]) -> list[str]:
    """The stand-in of each commit made by *steps* (a list of (heading, command)), in order."""
    from worked_example.worked_example import StandIns

    repo = folder / "project"
    repo.mkdir(parents=True)
    git = ["git", "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid", "-c", "commit.gpgsign=false"]
    subprocess.run([*git, "init", "-q"], cwd=repo, check=True)
    ins = StandIns(folder=folder)
    heading = None
    shas = []
    for i, (h, cmd) in enumerate(steps):
        if h != heading:
            ins.start_section(h)
            heading = h
        (repo / "f.txt").write_text(f"{i} {cmd}", encoding="utf-8")
        subprocess.run([*git, "add", "f.txt"], cwd=repo, check=True)
        subprocess.run([*git, "commit", "-qm", cmd], cwd=repo, check=True)
        ins.record(cmd)
        shas.append(subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True,
                                   encoding="utf-8", check=True).stdout.strip())
    return [ins.ids[s] for s in shas]


def test_a_repeated_command_or_heading_is_told_apart_by_its_place(tmp_path: Path):
    """The limit TESTING.md names: an identical committing command (or heading) inserted before
    another moves that one's stand-in; anything else inserted moves no other stand-in."""
    base = [("Setup", "latris node add A"), ("Setup", "latris node add B"),
            ("Links", "latris node add A"), ("Links", "latris edge add A B")]
    plain = _stand_ins_of(tmp_path / "plain", base)
    assert len(set(plain)) == 4  # the same command in two sections gives two stand-ins

    # A different command inserted: every other stand-in is as it was.
    other = _stand_ins_of(tmp_path / "other", [base[0], ("Setup", "latris node add C"), *base[1:]])
    assert other[:1] + other[2:] == plain

    # The same command inserted before its twin in one section: the twin is now the second of two.
    twin = _stand_ins_of(tmp_path / "twin", [("Setup", "latris node add A"), *base])
    assert twin[0] == plain[0] and twin[1] != plain[0]
    assert twin[2:] == plain[1:]  # the other commands keep theirs

    # A section with a heading used later inserted before it: the later section's stand-ins move.
    again = _stand_ins_of(tmp_path / "again", [("Links", "latris node add Z"), ("Setup", "latris node add A"), *base[1:]])
    assert again[1:3] == plain[:2]  # the sections with other headings keep theirs
    assert again[3:] != plain[2:]   # the second "Links" section is told apart by its place


def test_the_clock_starts_each_section_on_its_own_stretch(monkeypatch: pytest.MonkeyPatch):
    """A command added in one section moves the times and ids after it in that section only."""
    from worked_example.worked_example import DemoClock

    for var in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):  # the clock sets these; put them back after
        monkeypatch.setenv(var, "")

    one, two = DemoClock(), DemoClock()
    one.start_section()
    two.start_section()
    one.now()
    one.now()  # section 1 of `one` read the clock once more than `two`'s
    two.now()
    one.start_section()
    two.start_section()
    assert one.now() == two.now()
    assert one.ulid() == two.ulid()
    assert one.now() < one.now()  # still only moves forward


def test_every_reader_of_the_clock_is_on_the_fixed_one(monkeypatch: pytest.MonkeyPatch):
    """Each reader ``deterministic`` patches gives the same values from two fresh clocks."""
    import latris.ai.call as ai_call
    import latris.operations.bn_compare as bn_compare
    import latris.operations.bn_montecarlo as bn_montecarlo
    import latris.operations.elicitation as elicitation
    import latris.operations.monte_carlo as monte_carlo
    import latris.operations.recipes as recipes
    import latris.operations.sd_montecarlo as sd_montecarlo
    import latris.operations.sync as sync
    from latris.schema.common import now_utc
    from latris.schema.ids import id_timestamp, new_id
    from worked_example.worked_example import DemoClock, deterministic

    for var in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
        monkeypatch.setenv(var, "before")

    def readings() -> list:
        clock = DemoClock()
        with deterministic(clock):
            clock.start_section()
            node = new_id("node")
            out = [now_utc(), node, id_timestamp(node), sync._now_iso(), elicitation.date.today(),
                   os.environ["GIT_AUTHOR_DATE"]]
            out += [m.time.perf_counter() for m in (bn_compare, bn_montecarlo, monte_carlo, recipes, sd_montecarlo)]
            out.append(ai_call.time.monotonic())
        return out

    first, second = readings(), readings()
    assert first == second
    assert first[2] < first[0] < datetime.fromisoformat(first[3])  # the clock only moves forward
    assert first[2].year == 2026 and first[4] == first[0].date()
    assert os.environ["GIT_AUTHOR_DATE"] == "before"  # put back afterwards


# The wall clock is read here only where no command the worked example runs reaches it, or where
# `deterministic` patches it. A new reader goes through `schema.common.now_utc`, or is patched there.
_CLOCK_READERS_ALLOWED = {
    "schema/common.py",  # now_utc: patched
    "operations/sync.py", "operations/elicitation.py",  # patched
    "operations/bn_compare.py", "operations/bn_montecarlo.py", "operations/monte_carlo.py",
    "operations/sd_montecarlo.py", "operations/recipes.py", "ai/call.py",  # stopwatches: patched
    "server/perf.py", "perf.py",  # request and step timings, logged when asked; never in the transcript
    "_mutation_signal.py",  # how recently this process committed; no command the example runs reads it
}


def test_no_other_code_reads_the_wall_clock():
    import re

    pattern = re.compile(r"\b(datetime\.now|datetime\.utcnow|date\.today|time\.time|time\.perf_counter"
                         r"|time\.monotonic|time\.time_ns|ULID)\(")
    src = REPO / "src" / "latris"
    found = {
        p.relative_to(src).as_posix()
        for p in src.rglob("*.py")
        if pattern.search(p.read_text(encoding="utf-8"))
    }
    assert found - _CLOCK_READERS_ALLOWED - {"schema/ids.py"} == set()  # ids.py: new_id, patched


def test_the_example_never_deletes_a_folder_it_did_not_make(tmp_path: Path):
    from worked_example.worked_example import claim_demo_dir, release_demo_dir

    theirs = tmp_path / "theirs"
    theirs.mkdir()
    (theirs / "keep.txt").write_text("someone's work", encoding="utf-8")
    with pytest.raises(RuntimeError, match="isn't the worked example's"):
        claim_demo_dir(theirs)
    assert (theirs / "keep.txt").exists()

    ours = tmp_path / "ours"
    lock = claim_demo_dir(ours)
    (ours / "project").mkdir()
    lock.unlock()  # as if the run died without clearing its folder
    lock = claim_demo_dir(ours)  # the leftover is cleared
    assert ours.exists() and not (ours / "project").exists()
    release_demo_dir(ours, lock)
    assert not ours.exists()


def test_the_example_clears_its_folder_with_git_read_only_files_in_it(tmp_path: Path):
    """Git writes its objects read-only; Windows won't delete those unless the bit is cleared first."""
    import stat

    from worked_example.worked_example import claim_demo_dir, release_demo_dir

    ours = tmp_path / "ours"
    lock = claim_demo_dir(ours)
    objects = ours / "project" / ".git" / "objects" / "ab"
    objects.mkdir(parents=True)
    for name in ("cdef", "0123"):
        (objects / name).write_bytes(b"blob")
        (objects / name).chmod(stat.S_IREAD)
    (ours / "notes.txt").write_text("x", encoding="utf-8")
    (ours / "notes.txt").chmod(stat.S_IREAD)
    release_demo_dir(ours, lock)
    assert not ours.exists()
    release_demo_dir(ours, claim_demo_dir(ours))  # and the next run starts clean


def test_a_folder_that_could_not_be_cleared_keeps_its_mark(tmp_path: Path, monkeypatch):
    """If a file can't go (Windows: still open), the mark stays, so the next run clears the rest."""
    from worked_example import worked_example as we

    ours = tmp_path / "ours"
    lock = we.claim_demo_dir(ours)
    (ours / "stuck.txt").write_text("x", encoding="utf-8")
    (ours / "project").mkdir()
    (ours / "project" / "open.db").write_text("x", encoding="utf-8")
    real_unlink, real_remove = Path.unlink, os.remove

    def refuse(self: Path, *a, **k):  # noqa: ANN002, ANN003 — Path.unlink's signature
        if self.name == "stuck.txt":
            raise PermissionError("in use")
        return real_unlink(self, *a, **k)

    def refuse_nested(p, *a, **k):  # noqa: ANN001, ANN002, ANN003 — os.remove's signature
        if str(p).endswith("open.db"):
            raise PermissionError("in use")
        return real_remove(p, *a, **k)

    monkeypatch.setattr(Path, "unlink", refuse)
    monkeypatch.setattr(os, "remove", refuse_nested)  # what rmtree deletes a file with
    monkeypatch.setattr(os, "unlink", refuse_nested)
    we.release_demo_dir(ours, lock)  # neither the top-level nor the nested file raises out of it
    assert (ours / we._MARK).is_file() and (ours / "stuck.txt").exists() and (ours / "project" / "open.db").exists()
    with pytest.raises(RuntimeError, match="still in use"):
        we.claim_demo_dir(ours)
    monkeypatch.undo()
    we.release_demo_dir(ours, we.claim_demo_dir(ours))
    assert not ours.exists()


def test_a_folder_that_could_not_itself_be_removed_keeps_its_mark(tmp_path: Path, monkeypatch):
    """Everything in it went but the folder stayed (Windows: still in use): the mark comes back."""
    from worked_example import worked_example as we

    ours = tmp_path / "ours"
    lock = we.claim_demo_dir(ours)
    (ours / "project").mkdir()
    real_rmdir = Path.rmdir

    def refuse(self: Path, *a, **k):  # noqa: ANN002, ANN003 — Path.rmdir's signature
        if self == ours:
            raise PermissionError("in use")
        return real_rmdir(self, *a, **k)

    monkeypatch.setattr(Path, "rmdir", refuse)
    we.release_demo_dir(ours, lock)  # nothing raises out of it
    assert (ours / we._MARK).is_file() and not (ours / "project").exists()
    with pytest.raises(RuntimeError, match="still in use"):
        we.claim_demo_dir(ours)
    monkeypatch.undo()
    we.release_demo_dir(ours, we.claim_demo_dir(ours))
    assert not ours.exists()


def test_a_link_in_the_folder_is_removed_and_its_target_left_alone(tmp_path: Path):
    import stat

    from worked_example.worked_example import claim_demo_dir, release_demo_dir

    outside = tmp_path / "outside.txt"
    outside.write_text("someone's file", encoding="utf-8")
    outside.chmod(stat.S_IREAD)
    ours = tmp_path / "ours"
    lock = claim_demo_dir(ours)
    try:
        (ours / "to-outside").symlink_to(outside)
        (ours / "broken").symlink_to(tmp_path / "gone")
    except OSError:  # Windows without the right to make links
        release_demo_dir(ours, lock)
        pytest.skip("this machine can't make symbolic links")
    release_demo_dir(ours, lock)
    assert not ours.exists()
    assert outside.read_text(encoding="utf-8") == "someone's file"
    assert not outside.stat().st_mode & stat.S_IWRITE  # its permissions weren't touched
    outside.chmod(stat.S_IWRITE)


_HOLD = """
import sys, time
from pathlib import Path
from worked_example.worked_example import claim_demo_dir
lock = claim_demo_dir(Path(sys.argv[1]))  # kept: dropping it would let the lock go
(Path(sys.argv[1]) / "project").mkdir()
print("held", flush=True)
time.sleep(60)
"""


def test_two_runs_cannot_hold_the_folder_at_once(tmp_path: Path):
    """Another run, alive in another process, holds the lock: this one is refused and deletes nothing."""
    from worked_example.worked_example import claim_demo_dir, release_demo_dir

    busy = tmp_path / "busy"
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in (str(REPO), os.environ.get("PYTHONPATH", "")) if p)}
    with subprocess.Popen([sys.executable, "-c", _HOLD, str(busy)], cwd=REPO, env=env, stdout=subprocess.PIPE,
                          text=True, encoding="utf-8") as other:
        try:
            assert other.stdout is not None and other.stdout.readline().strip() == "held"
            with pytest.raises(RuntimeError, match="another worked example is running"):
                claim_demo_dir(busy)
            assert (busy / "project").exists()
        finally:
            other.kill()
            other.wait()
    lock = claim_demo_dir(busy)  # the OS let go of the lock when that run ended
    assert not (busy / "project").exists()
    release_demo_dir(busy, lock)
