"""Living worked example — exercises every CLI feature and produces a transcript.

Run standalone:
    python worked_example/worked_example.py

Run via pytest:
    pytest tests/test_worked_example.py

Both modes produce worked_example/worked_example_output.md — a markdown transcript
showing every command and its output. This file is committed to the repo as
living documentation of the tool's current capabilities.

**Mandate:** Every new CLI command or user-facing feature must be added to this
script. After adding, rerun to regenerate the transcript and commit both.
"""

from __future__ import annotations

import bisect
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import textwrap
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from typer.testing import CliRunner
from ulid import ULID

# Must set mock mode before importing anything that touches the adapter.
os.environ["LATRIS_AI_MOCK"] = "1"

from latris.ai.adapters.base import ChatResult  # noqa: E402
from latris.ai.adapters.mock_adapter import MockAdapter  # noqa: E402
from latris.ai.proposals import (  # noqa: E402
    AttackResult,
    ChallengeEdgeProposal,
    ChallengeProposal,
    CitationsProposal,
    CitationSuggestion,
    CounterPathwayResult,
    DraftAssumption,
    DraftEdge,
    DraftEntity,
    DraftFraming,
    DraftModelProposal,
    EdgeProposal,
    EdgeReclassifyAction,
    EdgeReclassifyProposal,
    ElicitationTurnResult,
    EvidenceAttachment,
    EvidenceDemoteProposal,
    ExplanationResult,
    FormalViewProjectionResult,
    InterpretProseResult,
    NewConnectionsProposal,
    PeerReviewResult,
    ProposedEdgeSketch,
    ReportDraft,
    ReportSection,
    ResearchGap,
    ResearchGapsResult,
    ScopeCheckResult,
    SteelmanProposal,
    SuggestedVariable,
    SuggestedVariablesResult,
    VerifyClaimAgainstSourceProposal,
)
from latris.cli.app import app  # noqa: E402


def _strip_markup(text: str) -> str:
    """Remove rich markup tags like [green]...[/green] and ANSI escapes.

    Uses ``rich.text.Text.from_markup`` rather than an ad-hoc regex so
    legitimate substrings like ``EM`` inside a ULID aren't
    collateral-stripped (the previous regex matched ``[em]`` as the
    rich emphasis tag and could mangle node IDs).
    """
    from rich.text import Text

    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    try:
        return Text.from_markup(text).plain
    except Exception:  # noqa: BLE001 — fall back if markup is malformed
        return text


# ── Reproducible runs ────────────────────────────────────────────────────
# The transcript is committed, so two runs on the same commit must write the same
# bytes: otherwise every regeneration rewrites thousands of lines and every two
# drafts that regenerate it conflict. What made runs differ was the clock (in
# timestamps, in every ULID, and through both in every commit id) and the
# random half of each ULID. While the example runs, Latris's clock is a fake
# one that starts at a fixed instant and moves 1 ms each time it is read, so it
# still only moves forward (Latris takes the newest analysis run by its id), and
# a ULID's random half comes from the same count. Git's commit dates follow the
# fake clock, and the stopwatches that time a run count 1 ms per reading (how long
# a run took can't be reproduced). Each section starts its own stretch of the clock, so a command
# added in one section moves the times and ids after it in that section only.
# The project folder has a fixed name for the same reason.

_EPOCH = datetime(2026, 1, 5, 8, 0, tzinfo=UTC)
_SECTION_SPAN = timedelta(minutes=10)
DEMO_DIR_NAME = "latris-demo"


_MARK = ".latris-worked-example"  # in a folder this example made


class DemoLock:
    """An OS lock on ``<folder>.lock``, held for the whole run.

    The OS gives it to one process at a time and drops it when that process ends, however it
    ends, so two runs can't both hold it and a run that died leaves nothing stale behind.
    """

    def __init__(self, path: Path) -> None:
        self._file = open(path, "a+b")  # noqa: SIM115 — held until unlock()
        try:
            if os.name == "nt":
                import msvcrt

                self._file.seek(0)
                msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._file.close()
            raise RuntimeError(f"another worked example is running ({path} is locked)") from None

    def unlock(self) -> None:
        if self._file.closed:
            return
        if os.name == "nt":
            import msvcrt

            self._file.seek(0)
            msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
        self._file.close()  # closing releases flock


def claim_demo_dir(demo_dir: Path) -> DemoLock:
    """Lock the example's folder and make it afresh; refuse one this example didn't make.

    The folder's name is fixed, so it is deleted only while this run holds the lock (no other
    run can be using it) and only when it carries the example's mark: a folder of someone
    else's is left alone. The lock file beside it is never deleted, so the lock stays one file.
    """
    demo_dir.parent.mkdir(parents=True, exist_ok=True)
    lock = DemoLock(demo_dir.with_name(demo_dir.name + ".lock"))
    try:
        if demo_dir.exists():
            if not (demo_dir / _MARK).is_file():
                raise RuntimeError(f"{demo_dir} exists and isn't the worked example's; move it, or pass another demo_dir")
            if not _clear_demo_dir(demo_dir):  # a leftover of a run that ended without clearing it
                raise RuntimeError(f"couldn't clear {demo_dir}: a file in it is still in use")
        demo_dir.mkdir()
        (demo_dir / _MARK).write_text("made by worked_example.py\n", encoding="utf-8")
    except BaseException:
        lock.unlock()
        raise
    return lock


def release_demo_dir(demo_dir: Path, lock: DemoLock) -> None:
    """Remove the folder this run made, then let the next run have it."""
    try:
        if (demo_dir / _MARK).is_file():
            _clear_demo_dir(demo_dir)
    finally:
        lock.unlock()


def _clear_demo_dir(demo_dir: Path) -> bool:
    """Delete the example's folder, its mark last; whether it is gone.

    Git writes its objects read-only, which a plain delete skips on Windows (``remove_tree``
    clears the bit). The mark goes only once everything else has: a folder that couldn't be
    cleared keeps it, so the next run knows the folder is the example's and clears the rest.
    """
    from latris.repo.git import remove_tree

    for child in demo_dir.iterdir():
        if child.name == _MARK:
            continue
        try:
            if child.is_symlink():
                child.unlink()  # the link itself: its target is left as it is
            elif child.is_dir():
                remove_tree(child)
            else:
                child.chmod(stat.S_IWRITE)
                child.unlink()
        except OSError:
            pass  # still there, so the check below keeps the mark
    if any(child.name != _MARK for child in demo_dir.iterdir()):
        return False
    mark = demo_dir / _MARK
    try:
        mark.unlink()
        demo_dir.rmdir()
    except OSError:  # the empty folder itself is still in use: put the mark back for the next run
        if demo_dir.is_dir() and not mark.exists():
            mark.write_text("made by worked_example.py\n", encoding="utf-8")
        return False
    return True


@dataclass
class DemoClock:
    """A deterministic clock for the worked example: fixed start, 1 ms per reading."""

    section: int = 0
    tick: int = 0
    watch: float = 0.0

    def start_section(self) -> None:
        self.section += 1
        self.tick = 0
        self._stamp_git(self._at())

    def now(self) -> datetime:
        self.tick += 1
        t = self._at()
        self._stamp_git(t)
        return t

    def _at(self) -> datetime:
        step = timedelta(milliseconds=self.tick)
        if step >= _SECTION_SPAN:
            raise RuntimeError(f"section {self.section} read the clock more than {self.tick - 1} times")
        return _EPOCH + self.section * _SECTION_SPAN + step

    @staticmethod
    def _stamp_git(t: datetime) -> None:
        # Commits take their dates from the environment, so they follow the clock too,
        # including a commit made before anything in its section has read the clock.
        os.environ["GIT_AUTHOR_DATE"] = os.environ["GIT_COMMITTER_DATE"] = t.isoformat()

    def stopwatch(self) -> float:
        """For timing a run: how long something took can't be reproduced, so the reading counts calls."""
        self.watch += 0.001
        return self.watch

    def ulid(self) -> ULID:
        t = self.now()
        rand = hashlib.sha256(f"{self.section}:{self.tick}".encode()).digest()[:10]
        return ULID.from_bytes(int(t.timestamp() * 1000).to_bytes(6, "big") + rand)


@contextmanager
def deterministic(clock: DemoClock) -> Iterator[None]:
    """Route Latris's clock and ULIDs through *clock* while the example runs.

    Latris reads the time in one place (``schema.common.now_utc``) and makes ids
    in one place (``schema.ids.new_id``); the two other readers of the wall
    clock a command reaches (sync's grace period) is patched alongside, and so are the stopwatches that time a run.
    """
    import pytest

    import latris.ai.call as ai_call
    import latris.operations.bn_compare as bn_compare
    import latris.operations.bn_montecarlo as bn_montecarlo
    import latris.operations.monte_carlo as monte_carlo
    import latris.operations.recipes as recipes
    import latris.operations.sd_montecarlo as sd_montecarlo
    import latris.operations.sync as sync
    import latris.schema.common as common
    import latris.schema.ids as ids

    class _Datetime(datetime):
        @classmethod
        def now(cls, tz=None):  # type: ignore[override]
            t = clock.now()
            return t.astimezone(tz) if tz is not None else t.replace(tzinfo=None)

    class _ULID:
        """``ULID()`` makes the clock's next id; everything else is the real class (``ULID.from_str``)."""

        def __call__(self) -> ULID:
            return clock.ulid()

        def __getattr__(self, name: str):
            return getattr(ULID, name)

    class _Time:
        """The ``time`` module with its stopwatches (``perf_counter``, ``monotonic``) on the clock."""

        def perf_counter(self) -> float:
            return clock.stopwatch()

        monotonic = perf_counter

        def __getattr__(self, name: str):
            return getattr(time, name)

    saved = {k: os.environ.get(k) for k in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE")}
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(common, "datetime", _Datetime)
        mp.setattr(sync, "datetime", _Datetime)
        mp.setattr(ids, "ULID", _ULID())
        # What a run records about how long it took (a result's seconds, an AI call's latency).
        for timed in (ai_call, bn_compare, bn_montecarlo, monte_carlo, recipes, sd_montecarlo):
            mp.setattr(timed, "time", _Time())
        try:
            yield
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


# ── Stand-in commit ids ──────────────────────────────────────────────────
# A commit's id hashes the id of the commit before it, so a command added to a project would
# change every commit id printed after it in that project, across sections, and two drafts that
# each add a command there would conflict (#331). So the transcript prints a stand-in for each
# commit: the hash of the section and the command that made it (and which of that command's
# commits it is), 40 hex characters like a real id and cut to the length printed. Latris still
# writes and reads the real ids; only the written transcript is changed. The harness finds the
# commits a command made by listing every commit in the example's folder after it runs.

_COMMIT_TOKEN = re.compile(r"(?<![0-9A-Za-z])[0-9a-f]{7,40}(?![0-9A-Za-z])")


def _git_dirs(folder: Path) -> list[Path]:
    """The git folders of every repository in *folder*, one or two levels down, bare ones too."""
    found = []
    for pattern in ("*", "*/*"):
        for path in folder.glob(pattern):
            if path.name == ".git" and path.is_dir():
                found.append(path)
            elif path.is_dir() and (path / "HEAD").is_file() and (path / "objects").is_dir():
                found.append(path)  # a bare repository
    return sorted(set(found))


def _refs_fingerprint(git_dir: Path) -> tuple:
    """What changes whenever a commit lands in the repository: its refs and its reflogs."""
    out = []
    for sub in ("HEAD", "packed-refs", "refs", "logs"):
        top = git_dir / sub
        paths = [top] if top.is_file() else sorted(q for q in top.rglob("*") if q.is_file()) if top.is_dir() else []
        for q in paths:
            try:
                st = q.stat()
            except OSError:
                continue
            out.append((q.relative_to(git_dir).as_posix(), st.st_mtime_ns, st.st_size))
    return tuple(out)


def _all_commits(git_dir: Path) -> list[str]:
    """Every commit the repository can reach, its reflogs included, oldest first."""
    done = subprocess.run(
        ["git", "--git-dir", str(git_dir), "rev-list", "--all", "--reflog", "--topo-order", "--reverse"],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )
    return done.stdout.split() if done.returncode == 0 else []


@dataclass
class StandIns:
    """Real commit id → stand-in, keyed by the command that made each commit, never by git."""

    folder: Path | None = None
    ids: dict[str, str] = field(default_factory=dict)
    _seen: dict[Path, tuple] = field(default_factory=dict)
    _sections: dict[str, int] = field(default_factory=dict)
    _section: str = ""
    _made_by: dict[str, int] = field(default_factory=dict)

    def start_section(self, heading: str) -> None:
        n = self._sections.get(heading, 0)  # a heading used twice is two sections
        self._sections[heading] = n + 1
        self._section = f"{heading}\0{n}"
        self._made_by = {}

    def record(self, made_by: str) -> None:
        """Give each commit that appeared since the last call a stand-in, made from *made_by*."""
        if self.folder is None or not self.folder.is_dir():
            return
        new: list[str] = []
        for git_dir in _git_dirs(self.folder):
            mark = _refs_fingerprint(git_dir)
            if self._seen.get(git_dir) == mark:
                continue
            self._seen[git_dir] = mark
            new += [c for c in _all_commits(git_dir) if c not in self.ids and c not in new]
        if not new:
            return
        n = self._made_by.get(made_by, 0)  # the same command run twice in a section
        self._made_by[made_by] = n + 1
        for k, sha in enumerate(new):
            self.ids[sha] = hashlib.sha1(f"{self._section}\0{made_by}\0{n}\0{k}".encode()).hexdigest()

    def apply(self, text: str) -> str:
        """*text* with every commit id it prints, whole or shortened, replaced by its stand-in."""
        if not self.ids:
            return text
        ordered = sorted(self.ids)

        def swap(m: re.Match[str]) -> str:
            token = m.group(0)
            if token in self.ids:
                return self.ids[token]
            i = bisect.bisect_left(ordered, token)
            if i < len(ordered) and ordered[i].startswith(token):
                return self.ids[ordered[i]][: len(token)]
            return token

        return _COMMIT_TOKEN.sub(swap, text)


@dataclass
class WorkedExample:
    """Runs CLI commands and builds a markdown transcript."""

    root: Path
    runner: CliRunner = field(default_factory=CliRunner)
    transcript: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    clock: DemoClock = field(default_factory=DemoClock)
    commits: StandIns = field(default_factory=StandIns)

    def __post_init__(self) -> None:
        if self.commits.folder is None:
            self.commits.folder = self.root.parent

    def section(self, heading: str, narrative: str = "") -> None:
        """Add a section heading + optional narrative."""
        self.clock.start_section()
        self.commits.record("(before the next section)")
        self.commits.start_section(heading)
        self.transcript.append(f"\n## {heading}\n")
        if narrative:
            self.transcript.append(f"{narrative}\n")

    def run(
        self, args: list[str], *, input: str | None = None, expect_fail: bool = False,
    ) -> str:
        """Run a CLI command, record it, return the output."""
        cmd_str = "latris " + " ".join(args)
        self.commits.record(f"(before) {self.commits.apply(cmd_str)}")
        result = self.runner.invoke(app, args, input=input)
        self.commits.record(self.commits.apply(cmd_str))
        output = _strip_markup(result.output).strip()

        self.transcript.append(f"### `{cmd_str}`\n")
        if output:
            self.transcript.append(f"```\n{output}\n```\n")
        else:
            self.transcript.append("```\n(no output)\n```\n")

        if not expect_fail and result.exit_code != 0:
            self.failures.append(f"FAIL (exit {result.exit_code}): {cmd_str}\n{output}")

        return output

    def note(self, text: str) -> None:
        """Add a narrative note between commands."""
        self.transcript.append(f"_{text}_\n")

    def write_transcript(self, path: Path) -> None:
        """Write accumulated transcript as markdown."""
        header = (
            "# Worked Example Transcript\n\n"
            "Auto-generated by `worked_example/worked_example.py`. "
            "Do not edit by hand — rerun the script to regenerate.\n\n"
            "This transcript demonstrates every CLI command in the current "
            "version of `latris`, exercised against a sample project.\n"
        )
        self.commits.record("(at the end)")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            self.commits.apply(header + "\n".join(self.transcript) + "\n"),
            encoding="utf-8",
            newline="",
        )


def _register_mock_responses(node_ids: dict[str, str], edge_ids: dict[str, str]) -> None:
    """Pre-register all mock AI responses needed for the demo."""
    mock = MockAdapter.shared()
    mock.clear()

    mock.register_default(
        response_cls=ExplanationResult,
        result=ChatResult(
            parsed=ExplanationResult(
                explanation=(
                    "Vehicle Emissions is a key driver in the air quality model. "
                    "It represents the total pollutant output from road transport, "
                    "which directly impacts PM2.5 and NO2 concentrations. The causal "
                    "chain runs: Emissions -> Air Quality -> Health Outcomes."
                ),
                referenced_ids=list(node_ids.values())[:3],
            ),
            raw="(mock explanation)", model_id="mock-model",
            token_usage={"input_tokens": 120, "output_tokens": 80},
            cost_usd=0.002,
        ),
    )

    first_edge_id = next(iter(edge_ids.values())) if edge_ids else "edge_MOCK"
    mock.register_default(
        response_cls=ChallengeProposal,
        result=ChatResult(
            parsed=ChallengeProposal(
                target_id=first_edge_id,
                target_attribute="polarity",
                argument=(
                    "The assumed negative polarity (more emissions -> worse air quality) "
                    "may be too simplistic. Wind patterns and atmospheric mixing can "
                    "decouple local emissions from local concentrations."
                ),
                opening_turn=(
                    "Consider that in well-ventilated urban corridors, emission "
                    "increases don't proportionally increase local PM2.5."
                ),
                recommended_state="retained-with-caveat",
            ),
            raw="(mock challenge)", model_id="mock-model",
        ),
    )

    mock.register_default(
        response_cls=CitationsProposal,
        result=ChatResult(
            parsed=CitationsProposal(
                new_references=[
                    CitationSuggestion(
                        bibkey="chen2022", title="Urban air quality modelling review",
                        authors=["Chen, L.", "Wang, S."], year=2022,
                    ),
                ],
                evidence_links=[
                    EvidenceAttachment(
                        target_id=list(node_ids.values())[0] if node_ids else "node_MOCK",
                        attribute="description",
                        bibkey="chen2022",
                        rationale="Comprehensive review of emission-AQ causal pathways.",
                    ),
                ],
            ),
            raw="(mock citations)", model_id="mock-model",
        ),
    )

    mock.register_default(
        response_cls=DraftModelProposal,
        result=ChatResult(
            parsed=DraftModelProposal(
                framings=[
                    DraftFraming(
                        name="Source-pathway-receptor",
                        entities=[
                            DraftEntity(label="Industrial Emissions", kind="variable",
                                        description="Pollutant output from industrial point sources including "
                                                    "factories and power plants."),
                            DraftEntity(label="Atmospheric Dispersion", kind="concept",
                                        description="The process by which pollutants spread through the atmosphere "
                                                    "via wind, turbulence, and chemical reactions."),
                            DraftEntity(label="Receptor Exposure", kind="variable",
                                        description="The concentration of pollutants experienced by human "
                                                    "populations at ground level."),
                        ],
                        edges=[
                            DraftEdge(
                                from_label="Industrial Emissions",
                                to_label="Atmospheric Dispersion", kind="causal",
                                description="Industrial stack emissions enter the atmosphere and undergo dispersion "
                                            "governed by meteorological conditions.",
                            ),
                            DraftEdge(
                                from_label="Atmospheric Dispersion",
                                to_label="Receptor Exposure", kind="causal",
                                description="Dispersion patterns determine ground-level concentrations at receptor "
                                            "locations.",
                            ),
                        ],
                        assumptions=[
                            DraftAssumption(
                                statement="Atmospheric dispersion follows Gaussian plume behaviour.",
                                rationale="Standard assumption in regulatory air quality modelling.",
                                target_label="Atmospheric Dispersion",
                            ),
                        ],
                        rationale="Classic environmental health framing.",
                    ),
                    DraftFraming(
                        name="Policy-response",
                        entities=[
                            DraftEntity(label="Emission Standards", kind="decision",
                                        description="Regulatory limits on pollutant emissions set by government "
                                                    "agencies."),
                            DraftEntity(label="Compliance Rate", kind="variable",
                                        description="The proportion of regulated entities meeting emission standards."),
                        ],
                        edges=[
                            DraftEdge(from_label="Emission Standards", to_label="Compliance Rate", kind="causal",
                                      description="Stricter standards increase compliance costs but drive adoption "
                                                  "of cleaner technology."),
                        ],
                        assumptions=[
                            DraftAssumption(
                                statement="Compliance is primarily driven by regulatory enforcement, not voluntary "
                                          "action.",
                                rationale="Empirical evidence from EPA enforcement data.",
                            ),
                        ],
                        rationale="Focus on policy levers.",
                    ),
                ],
            ),
            raw="(mock draft)", model_id="mock-model",
        ),
    )

    mock.register_default(
        response_cls=AttackResult,
        result=ChatResult(
            parsed=AttackResult(
                weakest_assumption="Linear dose-response relationship",
                argument=(
                    "The model assumes a linear relationship between emission volumes "
                    "and health outcomes. Epidemiological evidence suggests threshold "
                    "effects and non-linear exposure-response curves, particularly "
                    "for PM2.5 at low concentrations."
                ),
                affected_node_ids=list(node_ids.values())[:2],
                recommended_action="Add a non-linearity node or caveat the assumption.",
            ),
            raw="(mock attack)", model_id="mock-model",
        ),
    )

    mock.register_default(
        response_cls=ScopeCheckResult,
        result=ChatResult(
            parsed=ScopeCheckResult(
                verdict="too-narrow",
                suggestions=[
                    "Consider indoor air quality sources (cooking, heating).",
                    "Add meteorological factors (wind, temperature inversions).",
                ],
                reasoning=(
                    "The current model focuses on vehicle emissions and direct health "
                    "effects but omits indoor sources, which contribute ~40% of personal "
                    "PM2.5 exposure in urban settings."
                ),
            ),
            raw="(mock scope check)", model_id="mock-model",
        ),
    )

    mock.register_default(
        response_cls=ElicitationTurnResult,
        result=ChatResult(
            parsed=ElicitationTurnResult(
                question=(
                    "In your experience, what is the primary pathway by which "
                    "vehicle emissions affect respiratory health — is it direct "
                    "inhalation of PM2.5, or indirect effects via ground-level ozone?"
                ),
                proposed_edit=None,
            ),
            raw="(mock elicitation)", model_id="mock-model",
        ),
    )

    mock.register_default(
        response_cls=ReportDraft,
        result=ChatResult(
            parsed=ReportDraft(
                pack="client",
                sections=[
                    ReportSection(
                        heading="Air Quality Assessment",
                        content="This model examines the key factors...",
                    ),
                ],
            ),
            raw="(mock report)", model_id="mock-model",
        ),
    )

    mock.register_default(
        response_cls=PeerReviewResult,
        result=ChatResult(
            parsed=PeerReviewResult(
                reviewer_role="domain expert",
                scope_assessment=(
                    "The model adequately covers the primary emission-health pathway "
                    "but lacks indoor air quality and meteorological confounders."
                ),
                rigor_assessment=(
                    "Causal claims are directionally sound but would benefit from "
                    "explicit mediation mechanisms (e.g. atmospheric chemistry)."
                ),
                evidence_assessment=(
                    "Evidence base is nascent — only one reference attached. "
                    "Key claims about dose-response are currently unsupported."
                ),
                major_risks=[
                    "Single-source dependency for the emission-AQ link.",
                    "No threshold or non-linearity represented.",
                ],
                proposed_questions=[
                    "What confounders have been explicitly excluded and why?",
                    "Is the linear dose-response assumption justified for PM2.5?",
                ],
            ),
            raw="(mock peer review)", model_id="mock-model",
        ),
    )

    mock.register_default(
        response_cls=ResearchGapsResult,
        result=ChatResult(
            parsed=ResearchGapsResult(
                gaps=[
                    ResearchGap(
                        description="No evidence for the emission-to-AQ mechanism.",
                        priority="high",
                        affected_node_ids=list(node_ids.values())[:2],
                        suggested_action="Attach epidemiological study on PM2.5 pathways.",
                    ),
                    ResearchGap(
                        description="Green Infrastructure effectiveness is assumed, not cited.",
                        priority="medium",
                        affected_node_ids=[],
                        suggested_action="Add urban ecology reference.",
                    ),
                ],
            ),
            raw="(mock research gaps)", model_id="mock-model",
        ),
    )

    first_node_id = list(node_ids.values())[0] if node_ids else "node_MOCK"
    mock.register_default(
        response_cls=SteelmanProposal,
        result=ChatResult(
            parsed=SteelmanProposal(
                target_id=first_node_id,
                opposing_view=(
                    "Vehicle emissions may be a minor contributor to urban air quality "
                    "compared to industrial point sources and transboundary pollution. "
                    "In many cities, transport accounts for less than 30% of PM2.5."
                ),
                rationale=(
                    "WHO Global Air Quality Database shows industrial and domestic "
                    "heating dominate in many urban contexts."
                ),
            ),
            raw="(mock steelman)", model_id="mock-model",
        ),
    )

    mock.register_default(
        response_cls=FormalViewProjectionResult,
        result=ChatResult(
            parsed=FormalViewProjectionResult(
                target_view="cld",
                recommended_mappings=[
                    {"entity": "Vehicle Emissions", "action": "include", "role": "driver"},
                    {"entity": "Air Quality Index", "action": "include", "role": "outcome"},
                ],
                conflicts=[
                    "Several edges lack polarity attributes required for CLD.",
                ],
                rationale=(
                    "The model map maps well to a CLD but polarity must be assigned "
                    "to all edges before the projection is valid."
                ),
            ),
            raw="(mock projection)", model_id="mock-model",
        ),
    )

    mock.register_default(
        response_cls=SuggestedVariablesResult,
        result=ChatResult(
            parsed=SuggestedVariablesResult(
                variables=[
                    SuggestedVariable(
                        label="Public Transport Frequency",
                        kind="variable",
                        description="Service frequency on bus and rail networks.",
                        rationale="Modal shift away from private vehicles is a primary lever on emissions.",
                    ),
                ],
            ),
            raw="(mock suggest-variables)", model_id="mock-model",
        ),
    )

    mock.register_default(
        response_cls=InterpretProseResult,
        result=ChatResult(
            parsed=InterpretProseResult(
                prose=(
                    "(mock interpretation prose) The structural analysis "
                    "shows three feedback loops, all reinforcing pollutant "
                    "accumulation in the absence of policy intervention."
                ),
                key_references=[],
            ),
            raw="(mock interpret prose)", model_id="mock-model",
        ),
    )

    # AI interrogation Phase 2c — CompletenessGate (mock).
    from latris.ai.proposals import (
        CompletenessGateResult,
        MissingVariableProposal,
    )

    mock.register_default(
        response_cls=CompletenessGateResult,
        result=ChatResult(
            parsed=CompletenessGateResult(
                model_type="cld",
                coverage_ratio=0.0,
                entries=[
                    MissingVariableProposal(
                        name="Meteorological exposure",
                        rationale=(
                            "Wind direction and rainfall mediate vehicle "
                            "emissions → AQI; without it the structural answer "
                            "ignores why local emissions sometimes decouple "
                            "from local AQI."
                        ),
                        required_for=[
                            "Sensitivity claim about local-vs-regional emissions",
                            "Open question on seasonal variation",
                        ],
                        severity="recommended",
                        confidence="medium",
                    ),
                    MissingVariableProposal(
                        name="Indoor exposure",
                        rationale=("People spend most of their time indoors, where outdoor AQI "
                                   "is only part of the dose."),
                        required_for=["Answer to the modelling question"],
                        severity="optional",
                        confidence="low",
                    ),
                    MissingVariableProposal(
                        name="Urban greening",
                        rationale="Trees and parks take up particulates; the question asks what a city can change.",
                        required_for=["Implications and interventions"],
                        severity="recommended",
                        confidence="medium",
                    ),
                ],
            ),
            raw="(mock completeness gate)", model_id="mock-model",
        ),
    )

    # AI interrogation Phase 3a — EdgeReclassify. The mock needs real
    # edge_ids to land valid proposals through apply(). We pull the
    # Transport-Policy → Emissions edge and propose retag to
    # decision_rule (the 4DWW-style misclassification pattern).
    transport_to_emissions = edge_ids.get("policy_to_em", "")
    mock.register_default(
        response_cls=EdgeReclassifyProposal,
        result=ChatResult(
            parsed=EdgeReclassifyProposal(
                actions=[
                    EdgeReclassifyAction(
                        target_id=transport_to_emissions,
                        action="retag",
                        new_kind="decision_rule",
                        rationale=(
                            "Transport policy → vehicle emissions is a policy "
                            "lever, not a physical mechanism — counting it as "
                            "causal would inflate the feedback-loop story."
                        ),
                        confidence="high",
                    ),
                ],
                summary=(
                    "(mock reclassification) One policy-lever edge "
                    "currently mistyped as causal. Retag to decision_rule "
                    "keeps it on the canvas but out of loop counts."
                ),
            ),
            raw="(mock edge reclassify)", model_id="mock-model",
        ),
    )

    # AI interrogation Phase 3b — ChallengeEdge. Element-scope on one
    # edge, picks a polarity flip action.
    em_to_aqi_edge = edge_ids.get("em_to_aqi", "")
    mock.register_default(
        response_cls=ChallengeEdgeProposal,
        result=ChatResult(
            parsed=ChallengeEdgeProposal(
                target_id=em_to_aqi_edge,
                action="evidence_search",
                summary=(
                    "(mock challenge) Counter-mechanism: dispersion / "
                    "atmospheric mixing decouples local emissions from "
                    "local AQI in well-ventilated corridors. Verifying "
                    "the dose-response slope under varying ventilation "
                    "would settle whether the edge holds at the local "
                    "scale assumed by the model."
                ),
                search_query=(
                    "urban air quality emissions dispersion ventilation "
                    "dose-response meta-analysis"
                ),
                rationale="Need empirical control for ventilation regimes.",
                confidence="medium",
            ),
            raw="(mock challenge edge)", model_id="mock-model",
        ),
    )

    # AI interrogation Phase 3b — EvidenceDemote. The mock targets the
    # who2021 → Vehicle Emissions/description link the worked example
    # creates, demoting it to orthogonal.
    vehicle_emissions_id = node_ids["Vehicle Emissions"]
    mock.register_default(
        response_cls=EvidenceDemoteProposal,
        result=ChatResult(
            parsed=EvidenceDemoteProposal(
                target_id=vehicle_emissions_id,
                attribute="description",
                bibkey="who2021",
                action="change_verdict",
                new_verdict="orthogonal",
                summary=(
                    "(mock demote) WHO guidelines establish health limits "
                    "and acknowledge transport as a source, but do not "
                    "specifically validate the description of Vehicle "
                    "Emissions as a model variable — orthogonal to the "
                    "claim attached here."
                ),
                rationale="Topical overlap, not load-bearing support.",
                confidence="medium",
            ),
            raw="(mock evidence demote)", model_id="mock-model",
        ),
    )

    # AI interrogation Phase 4a — VerifyClaimAgainstSource. The mock's
    # `quote` MUST be a verbatim substring of the source_snapshot
    # extract that the worked example sets on who2021 — otherwise the
    # apply()-time verbatim check rejects the proposal. Keep the two
    # in sync.
    mock.register_default(
        response_cls=VerifyClaimAgainstSourceProposal,
        result=ChatResult(
            parsed=VerifyClaimAgainstSourceProposal(
                target_id=em_to_aqi_edge,
                attribute="polarity",
                bibkey="who2021",
                claim=(
                    "Vehicle emissions raise PM2.5 and NO2, which correlate "
                    "with respiratory and cardiovascular mortality."
                ),
                verdict="supports",
                quote=(
                    "linking long-term exposure to cardiovascular and "
                    "respiratory mortality"
                ),
                rationale=(
                    "The cited WHO guideline directly links long-term "
                    "exposure to the mortality outcomes the polarity "
                    "claim asserts."
                ),
                confidence="high",
                summary=(
                    "(mock verify) WHO guidelines' verbatim language on "
                    "long-term exposure → mortality supports the polarity "
                    "claim attached to the Vehicle Emissions → AQI edge."
                ),
            ),
            raw="(mock verify claim against source)", model_id="mock-model",
        ),
    )


def build_example(ex: WorkedExample) -> None:
    """Run the full worked example. This is the single source of truth for
    what the CLI can do — extend this function when adding new features."""

    root_str = str(ex.root)

    # ── 0. Capability check (works outside any project) ────────────────
    ex.section(
        "Capability Check",
        "Before creating a project, an agent can check what Latris can "
        "actually do today — registry-only, no project needed.",
    )
    ex.run(["capabilities"])
    ex.note(
        "Apps built on latris (the hosted report, chat connectors) read the surface manifest instead of "
        "keeping their own lists of model types: per stable type, its build-spec block and schema, its "
        "result kinds, the charts each draws and which results need a dataset (a share link can't re-run "
        "those). One type shown here; without `-m`, all of them."
    )
    ex.run(["capabilities", "--surface", "-m", "mcda"])
    ex.note(
        "The documentation ships with the package, for sandboxes that can't reach GitHub: `latris docs` "
        "prints the guide for AI agents, `latris docs readme` the whole README, and `latris docs llms` "
        "the documentation map below."
    )
    ex.run(["docs", "llms"])

    # ── 1. Project setup ──────────────────────────────────────────────
    ex.section("Project Setup", "Initialise a new project with a modelling question.")
    ex.run(["init", root_str, "--question",
            "What factors drive urban air quality and how do they affect health outcomes?"])
    os.chdir(ex.root)  # CLI commands need to run from inside the project
    # Scope contract — optional prose that sharpens AI structural output: what
    # the model must span, at what resolution, and for whom. Threaded into every
    # structural AI prompt.
    ex.run(["project", "set", "coverage_dimensions",
            "emission sources, atmospheric dispersion, exposure, health outcomes, policy levers"])
    ex.run(["project", "set", "granularity_level",
            "each node a specific measurable variable a city air-quality team could track"])
    ex.run(["project", "set", "audience", "a municipal air-quality and public-health team"])
    ex.note("Several fields at once, in one commit:")
    ex.run(["project", "update", "--background", "The city is weighing a low-emission zone.",
            "--boundary", "One city; ten years"])
    ex.note("The question can be sharpened at any time; the change is a commit like any other.")
    ex.run(["project", "set-question",
            "What factors drive urban air quality, and how do they affect respiratory health outcomes?"])
    ex.run(["project", "show"])

    # ── 2. Building the substrate ─────────────────────────────────────
    ex.section("Building the Model", "Add factors (nodes) and the links between them (edges): the model map, with "
               "no model type chosen yet.")

    ex.run(["node", "add", "Vehicle Emissions", "--kind", "variable"])
    ex.run(["node", "add", "Air Quality Index", "--kind", "variable"])
    ex.run(["node", "add", "Respiratory Health", "--kind", "variable"])
    ex.run(["node", "add", "Green Infrastructure", "--kind", "concept"])
    ex.run(["node", "add", "Transport Policy", "--kind", "decision"])

    ex.run(["node", "list"])

    # We need the actual node IDs for edges. Extract from node list output.
    from latris.operations.nodes import list_nodes
    nodes = list_nodes(ex.root)
    nids = {n.label: n.id for n in nodes}

    ex.note("A link's kind says what it claims. `--kind` names it. Left out, the link is a general one "
            "(`relation`) while the project has no model type: the model map claims nothing about what a link "
            "means, and whichever type is chosen later reads it as its own. Once a type is chosen, a new link "
            "takes that type's kind (a cause, a formula's dependency, a gate input).")
    ex.run(["edge", "add", nids["Vehicle Emissions"], nids["Air Quality Index"], "--kind", "causal"])
    ex.run(["edge", "add", nids["Air Quality Index"], nids["Respiratory Health"]])
    ex.run(["edge", "add", nids["Green Infrastructure"], nids["Air Quality Index"]])
    ex.run(["edge", "add", nids["Transport Policy"], nids["Vehicle Emissions"]])
    ex.run(["edge", "add", nids["Green Infrastructure"], nids["Respiratory Health"]])

    ex.run(["edge", "list"])
    ex.run(["node", "show", "Vehicle Emissions"])
    ex.note("Labels address nodes, so each is unique (ignoring case and spacing), and two nodes are joined "
            "by at most one link of each kind. Both are refused rather than silently duplicated.")
    ex.run(["node", "add", "vehicle  emissions"], expect_fail=True)
    ex.run(["edge", "add", "Vehicle Emissions", "Air Quality Index"], expect_fail=True)

    from latris.operations.edges import list_edges
    edges = list_edges(ex.root)
    eids = {f"{e.from_id}->{e.to_id}": e.id for e in edges}
    ex.note("A node keeps its ID when renamed, so links and evidence follow it. A link is removed by ID or "
            "by its 'From -> To' labels; removing a node takes its links with it.")
    ex.run(["node", "add", "Road Noise", "--kind", "variable"])
    ex.run(["node", "rename", "Road Noise", "Traffic Noise"])
    ex.run(["edge", "add", "Vehicle Emissions", "Traffic Noise", "--kind", "causal"])
    ex.run(["edge", "retype", "Vehicle Emissions -> Traffic Noise", "association"])
    ex.run(["node", "retype", "Traffic Noise", "event"])
    ex.run(["edge", "remove", "Vehicle Emissions -> Traffic Noise"])
    ex.run(["node", "remove", "Traffic Noise"])
    ex.note("Several nodes and links can go as one change, so one undo puts them all back.")
    ex.run(["node", "add", "Road Dust", "--kind", "variable"])
    ex.run(["node", "add", "Street Sweeping", "--kind", "actor"])
    ex.run(["edge", "add", "Street Sweeping", "Road Dust"])
    ex.run(["node", "remove-many", "--node", "Road Dust", "--node", "Street Sweeping",
            "--edge", "Street Sweeping -> Road Dust"])

    # ── 2b. Formalise: select model types ─────────────────────────────
    ex.section(
        "Model Selection (Formalise)",
        "With the model map in place, choose the model types to read it "
        "by. This mirrors the GUI's Build -> Formalise spine: build "
        "the model map first, then select model types (CLD and DAG here) "
        "and parameterise each. The model-specific attributes that follow "
        "— CLD polarity, FCM weights, BN CPTs — and the formal views all "
        "hang off this selection.",
    )
    ex.note("Select target model types — CLD and DAG.")
    ex.run(["project", "select-models", "cld", "dag"])
    ex.run(["project", "show"])
    ex.note("Choosing a type with a reason records the decision; a new reason revises it, and retiring a type "
            "closes the decision, kept on record.")
    ex.run(["project", "choose", "fcm", "--rationale", "The team wants influence strengths."])
    ex.run(["project", "revise", "fcm", "--rationale", "Strengths matter more than signs here."])
    ex.run(["project", "retire", "fcm", "--rationale", "No one to elicit the weights from."])

    # ── 3. Attributes ─────────────────────────────────────────────────
    ex.section("Setting Attributes", "Add descriptions, confidence levels, and polarity to edges.")

    ex.run(["attr", "set", nids["Vehicle Emissions"], "description",
            "Total pollutant output from road transport including PM2.5, NOx, and CO."])
    ex.run(["attr", "set", nids["Air Quality Index"], "description",
            "Composite measure of ambient air pollution concentration."])
    ex.run(["attr", "set", nids["Respiratory Health"], "description",
            "Population-level respiratory morbidity and mortality rates."])

    # Polarity on edges
    em_to_aqi = next(e.id for e in edges if e.from_id == nids["Vehicle Emissions"])
    aqi_to_health = next(
        e.id for e in edges
        if e.from_id == nids["Air Quality Index"] and e.to_id == nids["Respiratory Health"]
    )
    green_to_aqi = next(
        e.id for e in edges
        if e.from_id == nids["Green Infrastructure"] and e.to_id == nids["Air Quality Index"]
    )
    policy_to_em = next(e.id for e in edges if e.from_id == nids["Transport Policy"])

    # Polarity is a CLD-specific view attribute.
    ex.run(["view", "set", "cld", em_to_aqi, "polarity", "-",
            "--rationale", "More vehicle emissions raise pollutant load, worsening the AQI."])
    for eid, pol in [(aqi_to_health, "-"), (green_to_aqi, "+"), (policy_to_em, "-")]:
        ex.run(["view", "set", "cld", eid, "polarity", pol])
    ex.run(["view", "attributes", "cld", "polarity"])
    ex.note(
        "Any command that supports it can print JSON instead of text with the global "
        "--json flag — the form agents and the hosted MCP server use."
    )
    ex.run(["--json", "node", "show", "Air Quality Index"])

    ex.run(["attr", "set", em_to_aqi, "confidence", "high"])
    ex.run(["mature", "review", em_to_aqi])
    ex.note("Marked the Emissions→AQI link checked: the file records who checked it and when. No file stores "
            "the rung itself; it is worked out from the check and the sign-offs.")
    ex.run(["mature", "review", aqi_to_health])
    ex.run(["mature", "propose", aqi_to_health])
    ex.note("A review can be taken back: the AQI→Health edge goes back to proposed.")

    # ── 4. Research base ──────────────────────────────────────────────
    ex.section("Research Base", "Add references and attach evidence to attributes.")

    ex.run(["ref", "add", "who2021", "--title",
            "WHO Global Air Quality Guidelines 2021",
            "--author", "World Health Organization", "--year", "2021",
            "--doi", "10.1186/978-92-4-003422-8", "--type", "report"])
    ex.run(["ref", "add", "defra2023", "--title",
            "Air Quality Strategy for England",
            "--author", "DEFRA", "--year", "2023", "--type", "report"])
    ex.note("`--type` says what kind of publication a source is, in the words of CSL (the Citation Style "
            "Language that Zotero, Mendeley and EndNote share): `article-journal`, `report`, `book`, "
            "`article-newspaper`, `webpage`, ... A word outside CSL's list is refused, naming the closest.")
    ex.run(["ref", "add", "gov2023", "--title", "Clean air plan", "--type", "techreport"], expect_fail=True)
    ex.run(["ref", "list"])
    ex.note("BibTeX entries come in with `ref import`: the text itself, or a .bib file's path. A key "
            "already in the library is left as it is. Each entry's type becomes the source's CSL type "
            "(`@article` is `article-journal`, `@techreport` is `report`); `@misc` stays untyped.")
    ex.run(["ref", "import", "@article{ostro2004, title={Outdoor air pollution: assessing the environmental "
            "burden of disease}, author={Ostro, Bart}, year={2004}, journal={WHO Environmental Burden of "
            "Disease Series}}"])

    # AI interrogation Phase 2a: attach a publisher source snapshot so
    # subsequent evidence links inherit `source_access=abstract` rather
    # than the conservative `title_only` default. Phase 4 will replace
    # this manual setter with automatic fetch.
    ex.run([
        "ref", "snapshot", "who2021",
        "--url", "https://www.who.int/publications/i/item/9789240034228",
        "--extract",
        "WHO global air quality guidelines (2021) tighten recommended PM2.5 "
        "and NO2 limits based on 2010-2020 evidence linking long-term "
        "exposure to cardiovascular and respiratory mortality.",
        "--kind", "abstract",
    ])
    ex.run(["ref", "show", "who2021"])

    ex.run(["evidence", "add", nids["Vehicle Emissions"], "description", "who2021",
            "--statement", "WHO identifies transport as primary urban PM2.5 source."])
    ex.run(["evidence", "add", em_to_aqi, "polarity", "who2021",
            "--statement", "Dose-response relationship established in WHO guidelines."])
    ex.note("A source that argues against a link goes on the same link with `--contradicts`; "
            "reports list it as evidence against and show the link under 'Contested links'.")
    ex.run(["ref", "add", "dispersal2024", "--title",
            "Wind dispersal and local air quality (illustrative source)", "--year", "2024"])
    ex.run(["evidence", "add", em_to_aqi, "polarity", "dispersal2024", "--contradicts",
            "--statement", "Strong winds can decouple local emissions from local AQI."])

    # ── 5. Provenance ─────────────────────────────────────────────────
    ex.section("Provenance", "Record assumptions, decisions, exclusions, questions, predictions, and sessions.")

    ex.run(["assumption", "add", "Linear dose-response between emissions and AQI",
            "--rationale", "Simplification appropriate for policy-level modelling."])
    ex.run(["assumption", "add", "Indoor air quality is out of scope"])

    ex.run(["decision", "add", "Exclude industrial emissions from initial scope",
            "--rationale", "Focus on transport for Phase 1; industrial sources added in Phase 2."])

    ex.run(["exclusion", "add", "Indoor air quality and workplace exposure",
            "--rationale", "Separate regulatory domain; different exposure pathways."])

    ex.run(["question", "add", "Should we model seasonal variation in AQI?"])
    ex.run(["question", "add", "Is green infrastructure effect direct or mediated?"])

    ex.note("Per-target provenance — assumptions, questions, and decisions about specific elements.")
    ex.run(["assumption", "add", "Polarity is uniformly negative at city-annual scale",
            "--rationale", "Simplification; spatial heterogeneity noted as caveat.",
            "--target", em_to_aqi])
    ex.run(["question", "add", "Should we model non-linear dose-response for this pathway?",
            "--target", aqi_to_health])
    ex.run(["decision", "add", "Keep as single composite index rather than per-pollutant",
            "--rationale", "Per-pollutant split deferred to Phase 2.",
            "--target", nids["Air Quality Index"]])
    ex.note("A target is named the way a person would name it: a factor's label, or a link as "
            "\"From -> To\". The record stores the ID it resolves to, so it follows the factor through "
            "renames, and the report says what each record is about. A target that names nothing is "
            "refused, so a typo can't leave a record about nothing.")
    ex.run(["question", "add", "Is the index weighted by population?", "--target", "Air Quality Index"])
    ex.run(["decision", "add", "Treat congestion as one factor", "--rationale", "No data to split it.",
            "--target", "Congestion levels"], expect_fail=True)

    ex.run(["prediction", "add",
            "AQI will improve 15% in areas with new green corridors",
            "--horizon", "3 years"])

    # ── 5b. Build from a spec ─────────────────────────────────────────
    ex.section(
        "Building from a Spec",
        "Add many factors, links, sources and citations at once from a YAML or JSON spec — "
        "checked in full first, applied as one commit. Links name factors by label; "
        "shown here on a second, small project so the main model is unchanged.",
    )
    spec_root = ex.root.parent / "volunteers"
    ex.run(["init", str(spec_root), "--question", "Why are volunteers leaving?"])
    os.chdir(spec_root)
    ex.run(["project", "select-models", "cld"])
    build_spec = textwrap.dedent("""\
        context:   # asked of the person before building; the report opens with it
          background: The program lost a third of its volunteers since 2023; the board is deciding on a paid coordinator.
          audience: The program's board
          intuition: Rostering changes after the merger pushed people out.
        outcome: Volunteer departures
        factors:
          - label: Workload per volunteer
            description: Hours each active volunteer covers.
          - label: Volunteer burnout
          - label: Volunteer departures
        links:
          - from: Workload per volunteer
            to: Volunteer burnout
            polarity: "+"
            rationale: More hours per person, more exhaustion.
            confidence: medium
            sources: [smith2021]
          - from: Volunteer burnout
            to: Volunteer departures
            polarity: "+"
            rationale: Exhausted volunteers leave.
          - from: Volunteer departures
            to: Workload per volunteer
            polarity: "+"
            rationale: Fewer people share the same work.
            confidence: by-definition   # accounting: needs no source
        sources:
          - key: smith2021
            title: Volunteer burnout
            authors: ["Smith, J"]
            year: 2021
            url: https://example.org/smith2021
            extract: "Abstract: hours per volunteer predicted emotional exhaustion (r = 0.41)."   # what was read
        assumptions:
          - Service demand stays steady as numbers fall.
        decisions:
          - statement: Left out paid staff.
            rationale: The program has none.
        """)  # noqa: E501 — the spec is printed as written
    ex.transcript.append("```yaml" + chr(10) + build_spec + "```" + chr(10))
    ex.run(["build", "--spec", "-"], input=build_spec)
    ex.run(["analyse", "loops", "--type", "cld"])
    ex.run(["--json", "analyse", "loops", "--type", "cld"])
    ex.note(
        "Attaching a citation says only that it was attached. Reading the source and recording what it "
        "says is a separate step; links can be named \"From -> To\"."
    )
    ex.run(["evidence", "check", "Workload per volunteer -> Volunteer burnout", "polarity", "smith2021",
            "supports", "--rationale", "Hours per volunteer predict exhaustion."])
    ex.note("An agent's check needs a quote copied from the text Latris holds for the source (here the "
            "extract saved by the spec). A paraphrase is refused; the copied passage is found, and the check "
            "is recorded as resting on the abstract.")
    ex.run(["evidence", "check", "Workload per volunteer -> Volunteer burnout", "polarity", "smith2021",
            "supports", "--by", "ai", "--rationale", "Hours per volunteer predict exhaustion.",
            "--quote", "Volunteers who work long hours burn out."], expect_fail=True)
    ex.run(["evidence", "check", "Workload per volunteer -> Volunteer burnout", "polarity", "smith2021",
            "supports", "--by", "ai", "--rationale", "Hours per volunteer predict exhaustion.",
            "--quote", "hours per volunteer predicted emotional exhaustion"])
    ex.note("A citation is a provenance entry like an assumption or a question. The person's check is the "
            "check: it records who checked and when. The agent's check added the quote and kept the same "
            "verdict, so the person's check stands; each check added a line to the entry's rationale.")
    from latris.operations.provenance import load_entries as _load_entries
    from latris.repo.layout import ProjectPaths as _ProjectPaths
    from latris.schema import Evidence as _Evidence

    cited = next(e for e in _load_entries(_ProjectPaths(spec_root), _Evidence).entries
                 if e.bibkey == "smith2021" and e.support_verdict == "supports")
    ex.transcript.append(
        "The entry as stored (`provenance/evidence.yaml`):\n\n```\n"
        f"id: {cited.id.split('_')[0]}_…\nbibkey: {cited.bibkey}\nauthor: {cited.author.name}\n"
        f"support_verdict: {cited.support_verdict}\nchecked: by {cited.checked.author.name}\n"
        f"quote_verified: {cited.quote_verified}\nrationale: |\n"
        + "".join(f"  {line}\n" for line in cited.rationale.splitlines()) + "```\n"
    )
    ex.note("A study read only as described in another source is cited via that source; the report says it "
            "was read second-hand. Sources and citations are corrected with commands, so each correction is "
            "in the history.")
    ex.run(["ref", "add", "jones2018", "--title", "Rostering and retention (illustrative)", "--year", "2018",
            "--cited-via", "smith2021"])
    ex.run(["ref", "edit", "jones2018", "--doi", "https://doi.org/10.5555/rostering.2018"])
    ex.run(["evidence", "add", "Volunteer burnout -> Volunteer departures", "polarity", "jones2018"])
    ex.run(["evidence", "remove", "Volunteer burnout -> Volunteer departures", "polarity", "jones2018",
            "--rationale", "Only read second-hand; not enough on its own."])
    ex.run(["ref", "remove", "jones2018", "--rationale", "No longer cited."])
    ex.note("Prose written before the model changes is flagged as out of date. A model type's interpretation has "
            "set sections; `interpret sections` lists them and the prompt that writes each.")
    ex.run(["interpret", "sections", "cld"])
    ex.run(["interpret", "initialise"])
    ex.run(["interpret", "set-prose", "structural_summary",
            "Three factors form one reinforcing loop.", "--by", "ai"])
    ex.run(["node", "add", "Recognition"])
    ex.run(["edge", "add", "Recognition", "Volunteer departures"])
    ex.run(["interpret", "refresh-claims"])
    ex.note("Removing a factor removes its links and everything describing them — description, "
            "confidence, polarity, citations, parameters, mappings — in one commit. Challenges, findings and "
            "sign-offs about it stay as history.")
    ex.run(["node", "add", "Seasonal events"])
    ex.run(["edge", "add", "Seasonal events", "Volunteer burnout"])
    ex.run(["attr", "set", "Seasonal events", "description", "Festivals and emergencies that spike demand."])
    ex.run(["node", "remove", "Seasonal events"])
    ex.note("Every reference between the project's files should resolve — no link to a missing factor, no "
            "citation of a source that isn't in the library, no duplicate labels or links. The gate into "
            "Communicate includes this; `check fix` clears rows left by older removals or hand edits.")
    ex.run(["check", "integrity"])
    ex.run(["check", "fix"])
    ex.note("The checks at a glance: how much of the map is described and cited, each model type's structure, "
            "and what is left open.")
    ex.run(["check", "summary"])
    ex.note("A link's description and its polarity should tell the same causal story; this flags any that "
            "contradict each other.")
    ex.run(["check", "coherence"])
    ex.note("The gates: can the model move on to each stage, and what is left? Each gate composes the checks with "
            "what the stage before it should leave behind; an item that blocks turns it red, and a red gate holds "
            "every gate after it red (exits 1 while one is).")
    ex.run(["gate"], expect_fail=True)
    ex.note("The gate into Communicate is the handover check — before handing the model to a board: what's left, "
            "and how to fix each (exits 1 until clear).")
    ex.run(["gate", "communicate"], expect_fail=True)
    ex.note("Three flags on sources point a person at what to look at, and refuse nothing: a link marked high "
            "confidence whose sources are all news or web pages (a source with no type counts neither way), a "
            "cited source with no year or no author, and a quote under eight words, as the agent's quote "
            "above is. Here a web page with no author or year is cited on the first link, and the link is "
            "marked high:")
    ex.run(["ref", "add", "council2024", "--title", "Why our volunteers left (illustrative)", "--type", "webpage",
            "--url", "https://example.org/council-volunteers"])
    ex.run(["evidence", "add", "Workload per volunteer -> Volunteer burnout", "polarity", "council2024"])
    ex.run(["attr", "set", "Workload per volunteer -> Volunteer burnout", "confidence", "high"])
    ex.run(["gate", "communicate"], expect_fail=True)
    ex.note("A study backing the link, or a lower confidence, clears the first flag; the source's year and "
            "author, recorded with `ref edit`, the second. This one is taken back out:")
    ex.run(["attr", "set", "Workload per volunteer -> Volunteer burnout", "confidence", "medium"])
    ex.run(["evidence", "remove", "Workload per volunteer -> Volunteer burnout", "polarity", "council2024",
            "--rationale", "A web page with no author: not a source for this link."])
    ex.run(["ref", "remove", "council2024", "--rationale", "No longer cited."])
    ex.note("One item is the reason for the model type — the report's Modelling Approach says it. Record it "
            "(this also chooses the type if it isn't one yet), and that item leaves the list:")
    ex.run(["project", "choose", "cld", "--rationale", "Volunteer departures feed back on the workload of those who stay."])
    ex.note("Is the CLD's structure complete? The structure check lists each model type's problems — what its "
            "validators report and the values its links must carry — with a score.")
    ex.run(["check", "structure"])
    ex.note("The context opens the report — who it's for, the situation, and the person's own expectation "
            "to compare with the answer:")
    ex.run(["--json", "project", "show"])
    os.chdir(ex.root)

    # ── 6. Challenges ─────────────────────────────────────────────────
    ex.section("Challenges", "Open, discuss, and resolve challenges against model elements.")

    ex.run(["challenge", "add",
            "Polarity may not be uniformly negative — wind dispersal can decouple local emissions from local AQI.",
            "--target", em_to_aqi, "--attribute", "polarity"])

    from latris.operations.challenges import list_challenges
    challenges = list_challenges(ex.root)
    ch_id = challenges[0].id

    ex.run(["challenge", "turn", ch_id,
            "Valid point. However, for annual averages at city scale, the negative relationship holds strongly."])
    ex.run(["challenge", "close", ch_id, "--outcome", "retained-with-caveat",
            "--rationale", "Negative polarity retained for city-annual scale; spatial heterogeneity noted as caveat."])
    ex.run(["challenge", "list"])
    ex.run(["challenge", "show", ch_id])

    # ── 7. Sign-off ───────────────────────────────────────────────────
    ex.section("Sign-off", "Record a formal review sign-off.")

    ex.run(["signoff", "add", "Model map v0.1: core structure", "--role", "Lead modeller",
            "--rationale", "Structure approved for stakeholder review."])

    # ── 7.2 Provenance: one view, the same verbs ──────────────────────
    ex.section(
        "Provenance: One View, the Same Verbs",
        "Everything recorded about a thing is shown as one block, in one order: how it came to be and "
        "whether a person has checked it, the reason for it, then each kind of entry about it. With no "
        "target, `latris provenance` is the register of every entry in the project.",
    )
    ex.run(["provenance", em_to_aqi])
    ex.run(["provenance", em_to_aqi, "--attribute", "polarity"])
    ex.run(["provenance", "--model"])
    ex.run(["provenance", "--kind", "question", "--open"])
    ex.run(["provenance"])

    ex.note("Every kind of entry has the same verbs: `add`, `list`, `show`, `edit`, `close`, `remove`, with "
            "the same options (`--target`, `--attribute`, `--rationale`). An entry is named by its ID, or by "
            "enough of its start to name one, as `list` prints it. `close` keeps the entry on record with "
            "what happened to it and why; `remove` is for a mistake.")
    from latris.operations.provenance import list_entries as _list_entries

    def _first(kind: str) -> str:  # the first still open (retiring a model type closed its decision)
        return next(e.id for e in _list_entries(kind, root=ex.root) if e.closed is None)

    def _last(kind: str) -> str:
        return _list_entries(kind, root=ex.root)[-1].id

    ex.run(["assumption", "list", "--target", em_to_aqi])
    ex.run(["assumption", "show", _first("assumption")])
    ex.run(["assumption", "edit", _first("assumption"), "--rationale",
            "Appropriate at policy level; revisit if the model is used for local siting."])
    ex.run(["assumption", "close", _last("assumption"), "--rationale",
            "Superseded: the dose-response question below now carries this."])
    ex.run(["assumption", "add", "Wind is negligible", "--target", "Air Quality Index"])
    ex.run(["assumption", "remove", _last("assumption")])

    ex.run(["decision", "list"])
    ex.run(["decision", "show", _first("decision")])
    ex.run(["decision", "edit", _first("decision"), "--statement",
            "Exclude industrial emissions from the Phase 1 scope"])
    ex.run(["decision", "close", _last("decision"), "--rationale",
            "Reversed: the per-pollutant split is now in scope."])
    ex.run(["decision", "add", "Use annual averages", "--rationale", "Entered against the wrong model."])
    ex.run(["decision", "remove", _last("decision")])

    ex.run(["exclusion", "list"])
    ex.run(["exclusion", "show", _first("exclusion")])
    ex.run(["exclusion", "edit", _first("exclusion"), "--rationale",
            "Separate regulatory domain; different exposure pathways and data."])
    ex.run(["exclusion", "add", "Noise", "--rationale", "A different outcome.", "--target", "Respiratory Health"])
    ex.run(["exclusion", "close", _last("exclusion"), "--rationale", "Lifted: noise is now a co-benefit we track."])
    ex.run(["exclusion", "add", "Odour", "--rationale", "Entered by mistake."])
    ex.run(["exclusion", "remove", _last("exclusion")])

    ex.note("A question is closed as answered or abandoned, so `close` asks which. The rationale is the answer.")
    ex.run(["question", "list", "--open"])
    ex.run(["question", "show", _first("question")])
    ex.run(["question", "edit", _first("question"), "--statement",
            "Should we model seasonal variation in AQI, or annual averages only?"])
    ex.run(["question", "close", _first("question"), "--rationale", "Annual averages only."], expect_fail=True)
    ex.run(["question", "close", _first("question"), "--outcome", "answered",
            "--rationale", "Annual averages only: the policy question is annual."])
    ex.run(["question", "add", "Is this the right city?"])
    ex.run(["question", "remove", _last("question")])

    ex.run(["challenge", "add", "Green space may only move pollution elsewhere.", "--target", "Green Infrastructure"])
    ex.run(["challenge", "edit", _last("challenge"), "--statement",
            "Green space may displace pollution rather than remove it."])
    ex.run(["challenge", "remove", _last("challenge")])

    ex.note("Two verbs don't exist, on purpose. A sign-off is a signature: it is withdrawn (`close`) and given "
            "again, never edited. A citation is never closed: one that is wrong is removed, by its ID or by "
            "its claim and source.")
    ex.run(["signoff", "list"])
    ex.run(["signoff", "show", _first("signoff")])
    ex.run(["signoff", "add", "--role", "Reviewer", "--target", "Air Quality Index"])
    ex.run(["signoff", "close", _last("signoff"), "--rationale", "Signed before the index was redefined."])
    ex.run(["signoff", "add", "--role", "Reviewer", "--target", "Respiratory Health"])
    ex.run(["signoff", "remove", _last("signoff")])
    ex.run(["evidence", "list", "--target", em_to_aqi])
    ex.run(["evidence", "show", _first("evidence")])
    ex.run(["evidence", "edit", _first("evidence"), "--statement",
            "WHO identifies transport as the primary urban PM2.5 source (section 3)."])

    ex.note("A decision threshold is the number the decision turns on: a factor, above or below, a value. "
            "It is a target like any other, so where the number comes from is said with the same commands "
            "as for a factor's value, naming the threshold by its ID. One with nothing attached is accepted, "
            "and listed as having no source or reasoning.")
    ex.run(["threshold", "add", "Air Quality Index", "below", "50", "--time", "5",
            "--description", "The city's own target for the index, five years on."])
    from latris.operations.thresholds import list_thresholds
    threshold_id = list_thresholds(root=ex.root)[0]["id"]
    ex.run(["threshold", "list"])
    ex.run(["decision", "add", "Hold the model to the city's published target",
            "--rationale", "It is the line the health team reports against.", "--target", threshold_id])
    ex.run(["question", "add", "Is the target an annual mean or a daily peak?", "--target", threshold_id])
    ex.run(["threshold", "show", threshold_id])
    ex.run(["provenance", threshold_id])
    ex.note("A threshold names a factor of the model, and one added by mistake is removed.")
    ex.run(["threshold", "add", "Congestion levels", "above", "10"], expect_fail=True)
    ex.run(["threshold", "add", "Respiratory Health", "above", "--", "-1"])
    ex.run(["threshold", "remove", list_thresholds(root=ex.root)[1]["id"]])

    # ── 7.5 Bayesian Network ──────────────────────────────────────────
    ex.section(
        "Bayesian Network",
        "Quantify the validated causal core as a discrete Bayesian "
        "Network: declare each node's state space, fill in conditional "
        "probability tables (CPTs) with per-cell provenance, then run "
        "exact inference. BN reads the model map's links directly — no "
        "view projection or model selection required.",
    )

    ex.note(
        "The structure check first. For a BN it derives the node set from "
        "the links and reports what's missing — every node needs "
        "a state space and a complete, normalised CPT before inference "
        "can run."
    )
    ex.run(["check", "structure", "--type", "bn"], expect_fail=True)

    ex.note("Declare discrete state spaces (ordinal ranges are marked --ordered).")
    ex.run(["bn", "set-state-space", "Transport Policy", "lax,strict"])
    ex.run(["bn", "set-state-space", "Green Infrastructure", "low,high", "--ordered"])
    ex.run(["bn", "set-state-space", "Vehicle Emissions", "low,high", "--ordered"])
    ex.run(["bn", "set-state-space", "Air Quality Index", "good,moderate,poor", "--ordered"])
    ex.run(["bn", "set-state-space", "Respiratory Health", "good,poor"])

    ex.note(
        "Fill in the CPTs. Probabilities are row-major with the first "
        "parent varying slowest; each conditional distribution sums to "
        "1. --origin and --source stamp provenance on every row of that "
        "node's table — note how different nodes draw on different "
        "sources (a city policy baseline, WHO guidelines, monitoring "
        "data, expert judgement). Finer per-row provenance lives in "
        "views/parameters/bn-cpt.yaml."
    )
    # Roots: prior distributions.
    ex.run(["bn", "set-cpt", "Transport Policy", "--probs", "0.6,0.4",
            "--origin", "human-direct", "--source", "defra2023"])
    ex.run(["bn", "set-cpt", "Green Infrastructure", "--probs", "0.5,0.5",
            "--origin", "human-direct"])
    # Vehicle Emissions | Transport Policy   (lax -> high; strict -> low)
    ex.run(["bn", "set-cpt", "Vehicle Emissions", "--parents", "Transport Policy",
            "--probs", "0.3,0.7,0.8,0.2",
            "--origin", "human-elicited", "--source", "who2021"])
    # Air Quality Index | Vehicle Emissions, Green Infrastructure
    #   rows (VE slowest): (low,low) (low,high) (high,low) (high,high)
    ex.run(["bn", "set-cpt", "Air Quality Index",
            "--parents", "Vehicle Emissions,Green Infrastructure",
            "--probs",
            "0.5,0.35,0.15,0.7,0.25,0.05,0.1,0.3,0.6,0.25,0.4,0.35",
            "--origin", "data-derived", "--source", "who2021"])
    # Respiratory Health | Air Quality Index, Green Infrastructure
    #   rows (AQI slowest): (good,low) (good,high) (moderate,low)
    #                       (moderate,high) (poor,low) (poor,high)
    ex.run(["bn", "set-cpt", "Respiratory Health",
            "--parents", "Air Quality Index,Green Infrastructure",
            "--probs",
            "0.9,0.1,0.93,0.07,0.75,0.25,0.8,0.2,0.45,0.55,0.55,0.45",
            "--origin", "human-elicited"])

    ex.note("The model is now fully quantified — the gate passes.")
    ex.run(["check", "structure", "--type", "bn"])
    ex.run(["bn", "state-spaces"])
    ex.run(["bn", "cpts"])

    ex.note("Prior marginals — the network's beliefs before any evidence.")
    ex.run(["bn", "marginals"])

    ex.note(
        "Predictive inference: condition on a strict transport policy "
        "and propagate forward. Air Quality Index and Respiratory "
        "Health shift toward their better states."
    )
    ex.run(["bn", "query", "--evidence", "Transport Policy=strict",
            "--query", "Air Quality Index", "--query", "Respiratory Health"])

    ex.note(
        "Diagnostic inference: condition on poor respiratory health and "
        "reason backwards. The posteriors for a lax policy and high "
        "emissions rise above their priors — BN reasoning runs in both "
        "directions along the causal edges."
    )
    ex.run(["bn", "query", "--evidence", "Respiratory Health=poor",
            "--query", "Transport Policy", "--query", "Vehicle Emissions"])
    ex.note(
        "The same result for someone who has to decide something: `results show --reader` gives its "
        "reader's form, with names in words, each probability as a count with its percentage and a word "
        "from a published scale, and the change from before anything was known. `--json` carries both forms."
    )
    from latris.operations import analysis_results as _ar_bn

    _diagnostic = next(
        run for run, _hidden, _stale in _ar_bn.list_results(root=ex.root)
        if run.result_kind == "bn-query"
        and [(payload := _ar_bn.get_result(run.id, root=ex.root)[1]) or {}][0].get("evidence")
        and "Respiratory Health" in [payload["labels"].get(k, k) for k in payload["evidence"]])
    ex.run(["results", "show", _diagnostic.id, "--reader"])
    ex.note(
        "The word beside each probability comes from the project's scale of probability words, ICD 203's "
        "unless another is chosen; `latris foundations` lists the scales. On the IPCC's scale the same "
        "result reads with the IPCC's words, and the numbers are the same: nothing is run again. The project "
        "goes back to ICD 203's for the rest of the example."
    )
    ex.run(["project", "set", "probability_scale", "ipcc"])
    ex.run(["results", "show", _diagnostic.id, "--reader"])
    ex.run(["project", "update", "--probability-scale", "icd203"])
    ex.note(
        "Analyses also speak --json — one object an agent can read instead of a table. The hosted "
        "MCP server's named tools (query_bn, find_loops, simulate_sd, run_fcm, ...) are built on it."
    )
    ex.run(["--json", "bn", "query", "--evidence", "Transport Policy=strict", "--query", "Respiratory Health"])

    # ── 7.6 BN sensitivity analysis ───────────────────────────────────
    ex.section(
        "Bayesian Network — Sensitivity",
        "Rank the CPT parameters by how much they move a target posterior, "
        "annotated with each parameter's provenance. Nobody has checked "
        "anything here yet, so every influential parameter is flagged weak — "
        "the ranking tells you which to check first. Read-only on the CPTs.",
    )
    ex.run(["analyse", "sensitivity", "--type", "bn", "--method", "tornado", "--target", "Respiratory Health",
            "--state", "poor", "--no-record"])

    # ── 7.7 BN parameter learning ─────────────────────────────────────
    ex.section(
        "Bayesian Network — Parameter Learning",
        "Fit CPTs from a dataset, provenance-first: rows a human elicited are "
        "protected; data fills only the gaps and low-provenance defaults. The "
        "preview shows what's kept vs learned; the run is logged as an "
        "AnalysisRun and learned rows are stamped data-derived.",
    )
    import csv as _csv
    import tempfile as _tempfile

    from latris.operations.datasets import add_dataset as _add_dataset

    _tp, _gi, _ve = ["lax", "strict"], ["low", "high"], ["low", "high"]
    _aqi, _rh = ["good", "moderate", "poor"], ["good", "poor"]
    _rows = []
    for _i in range(180):
        _t = _tp[_i % 2]
        _g = _gi[(_i // 2) % 2]
        _v = "high" if _t == "lax" else "low"
        _a = _aqi[(_i // 3) % 3]
        _r = "poor" if _a == "poor" else "good"
        _rows.append((_t, _g, _v, _a, _r))
    _csv_path = Path(_tempfile.gettempdir()) / "latris_demo_monitoring.csv"
    with open(_csv_path, "w", newline="", encoding="utf-8") as _f:
        _w = _csv.writer(_f)
        _w.writerow(["Transport Policy", "Green Infrastructure", "Vehicle Emissions",
                     "Air Quality Index", "Respiratory Health"])
        _w.writerows(_rows)
    _add_dataset(_csv_path, name="monitoring", description="Synthetic monitoring records.",
                    root=ex.root)
    ex.note(
        "A monitoring dataset whose columns match the node labels is registered "
        "(180 rows). Vehicle Emissions and Respiratory Health were elicited from "
        "experts above, so learning preserves them and fills the rest from data."
    )
    ex.run(["bn", "learn", "monitoring", "--estimator", "mle", "--yes"])
    ex.note("A build spec can learn too: `\"bn\": {\"learn\": [{\"dataset\": \"monitoring\", \"estimator\": \"mle\"}]}` "
            "learns the tables after the spec's states and tables, with the same protection for elicited rows. "
            "The dataset must be registered first; if it is missing or doesn't fit the network, the build changes "
            "nothing. The ALARM replication below uses it.")

    # ── 7.8 BN canonical models (Noisy-OR) ────────────────────────────
    ex.section(
        "Bayesian Network — Canonical Models",
        "For a high-fan-in binary node, a Noisy-OR avoids CPT explosion: each "
        "cause contributes independently, so k causes need k probabilities + a "
        "leak instead of 2^k rows. Stored as a compact spec (the provenance-"
        "bearing object) and expanded to a full CPT at compute time. Shown on a "
        "small self-contained fault sub-model.",
    )
    ex.run(["node", "add", "Service Outage", "--kind", "variable"])
    ex.run(["node", "add", "Grid Failure", "--kind", "variable"])
    ex.run(["node", "add", "Cyber Attack", "--kind", "variable"])
    for _n in ("Service Outage", "Grid Failure", "Cyber Attack"):
        ex.run(["bn", "set-state-space", _n, "yes,no"])
    ex.run(["bn", "set-cpt", "Grid Failure", "--probs", "0.05,0.95"])
    ex.run(["bn", "set-cpt", "Cyber Attack", "--probs", "0.02,0.98"])
    ex.note(
        "Two independent causes + a leak — five numbers instead of a full "
        "2-parent table."
    )
    ex.run(["bn", "set-noisy-or", "Service Outage",
            "-c", "Grid Failure=yes:0.8", "-c", "Cyber Attack=yes:0.6", "--leak", "0.01", "--active", "yes"])
    ex.run(["bn", "cpts"])
    ex.run(["bn", "noisy-or"])

    # ── 7.8b BN soft evidence, explanation, uncertainty ───────────────
    ex.section(
        "Bayesian Network — Soft Evidence, Explanation, Uncertainty",
        "Three questions beyond a plain query. Soft evidence: a low-cost sensor "
        "suggests poor air, but it isn't certain. The most likely explanation: "
        "given poor respiratory health, which combination of causes is likeliest? "
        "And how sure is a probability when the tables behind it are estimates?",
    )
    ex.note(
        "Soft evidence sets how sure we are: afterwards P(Air Quality Index = poor) "
        "is 70%, and the other states share the rest in proportion to their prior."
    )
    ex.run(["bn", "query", "--soft", "Air Quality Index=poor:0.7", "--query", "Respiratory Health",
            "--query", "Air Quality Index"])
    ex.note(
        "The single most likely combination of states given poor respiratory health — "
        "with how decisive each part is, and where a factor's own favourite differs."
    )
    ex.run(["bn", "explain", "--evidence", "Respiratory Health=poor"])
    ex.note(
        "Say how well each table is known: the respiratory table was elicited from "
        "one clinician (worth about 10 observations); the air-quality table was "
        "learned from 180 monitoring rows. The other tables stay fixed."
    )
    ex.run(["range", "set", "--type", "bn", "Respiratory Health", "--n", "10",
            "--rationale", "Elicited from one clinician"])
    ex.run(["range", "set", "--type", "bn", "Air Quality Index", "--n", "180",
            "--rationale", "Learned from 180 monitoring rows"])
    ex.run(["range", "set", "--type", "bn", "Vehicle Emissions", "--n", "40", "--rationale", "First guess"])
    ex.run(["range", "list", "--type", "bn"])
    ex.note("A range set in error comes off again; the table keeps its values.")
    ex.run(["range", "clear", "--type", "bn", "Vehicle Emissions"])
    ex.run(["analyse", "uncertainty", "--type", "bn", "--target", "Respiratory Health", "--state", "poor",
            "--evidence", "Transport Policy=strict", "--runs", "300"])
    ex.note("Asked as a chance: `--threshold` gives the share of the draws in which the target state's "
            "probability meets a stated value, with its Monte Carlo standard error — here, how likely it is that "
            "poor health stays under 30% under the strict policy, however the uncertain tables are drawn.")
    ex.run(["analyse", "uncertainty", "--type", "bn", "--target", "Respiratory Health", "--state", "poor",
            "--evidence", "Transport Policy=strict", "--runs", "300", "--threshold", "Respiratory Health < 0.3"])
    ex.note(
        "Which table's uncertainty matters more for that answer? Global sensitivity treats each table as one "
        "input — all its rows sampled together — and gives its share of the answer's variance."
    )
    ex.run(["analyse", "sensitivity", "--type", "bn", "--method", "sobol", "--variable", "Respiratory Health",
            "--state", "poor", "--evidence", "Transport Policy=strict", "-n", "64"])

    # ── 7.8c BN interventions and weighted tables ─────────────────────
    ex.section(
        "Bayesian Network — Interventions and Weighted Tables",
        "Observing a factor and setting it are different questions. Seeing poor "
        "respiratory health makes poor air likelier; *making* health poor would "
        "say nothing about the air. An intervention (--set, the do-operator) cuts "
        "the factor off from its causes. And for a node whose parents have several "
        "states, a weighted table needs a weight per parent state instead of a "
        "number per row.",
    )
    ex.run(["bn", "query", "--evidence", "Respiratory Health=poor", "--query", "Air Quality Index", "--no-record"])
    ex.note("Setting it instead leaves the air quality at its prior (shown first): the arrow runs from air to health.")
    ex.run(["bn", "query", "--query", "Air Quality Index", "--no-record"])
    ex.run(["bn", "query", "--set", "Respiratory Health=poor", "--query", "Air Quality Index"])
    ex.note(
        "Explain takes --set too, and the uncertainty and sensitivity analyses take it as an option. Explaining "
        "poor health that we *made* so leaves the air and its causes at the states their priors favour."
    )
    ex.run(["bn", "explain", "--set", "Respiratory Health=poor", "--no-record"])
    ex.run(["node", "add", "Clinic Visits", "--kind", "variable"])
    ex.run(["edge", "add", "Air Quality Index", "Clinic Visits", "--kind", "causal"])
    ex.run(["edge", "add", "Respiratory Health", "Clinic Visits", "--kind", "causal"])
    ex.run(["bn", "set-state-space", "Clinic Visits", "low,high", "--ordered"])
    ex.note(
        "Base 80/20 when nothing pushes; moderate air adds 1, poor air 2, poor health 2.5 "
        "(logits, toward 'high'). Twelve probabilities from four numbers."
    )
    ex.run(["bn", "set-weighted", "Clinic Visits", "--base", "0.8,0.2", "--toward", "high",
            "-w", "Air Quality Index=moderate:1", "-w", "Air Quality Index=poor:2",
            "-w", "Respiratory Health=poor:2.5"])
    ex.run(["bn", "query", "--evidence", "Transport Policy=strict", "--query", "Clinic Visits", "--no-record"])
    ex.note("A factor leaves the network without being deleted: its states and table go; it stays on the map.")
    ex.run(["bn", "remove-states", "Clinic Visits"])

    # ── 7.8d BN scenarios and comparing options ───────────────────────
    ex.section(
        "Bayesian Network — Scenarios and Comparing Options",
        "A what-if that changes probabilities is a scenario, not an edit to the model: it saves "
        "new values for some rows of a table (and any observations or settings that define it), "
        "and the model's own tables stay as they are — nothing to revert afterwards. A scenario "
        "can build on another (--extends). `bn compare` then asks every option the same question "
        "on the same draws of the uncertain tables, so each difference is paired, and names what "
        "each option is measured against.",
    )
    ex.run(["bn", "set-scenario", "Street trees", "--table", "Green Infrastructure=0.2,0.8",
            "--rationale", "Canopy programme: most districts reach high green infrastructure"])
    ex.run(["bn", "set-scenario", "Street trees and filters", "--extends", "Street trees",
            "--table", "Air Quality Index[Vehicle Emissions=high]=0.5,0.35,0.15",
            "--rationale", "Roadside filters: high-emission streets get the air of low-emission ones"])
    ex.run(["bn", "scenarios"])
    ex.run(["bn", "query", "--scenario", "Street trees", "--query", "Respiratory Health", "--no-record"])
    ex.note("Under a lax transport policy (the evidence holds for every option, the baseline included):")
    ex.run(["bn", "compare", "Respiratory Health", "--state", "poor", "-S", "Street trees",
            "-S", "Street trees and filters", "-e", "Transport Policy=lax", "--runs", "200"])
    ex.note("A scenario nobody needs is removed by name (one another scenario extends is refused).")
    ex.run(["bn", "set-scenario", "Hot week", "--observe", "Air Quality Index=poor",
            "--rationale", "Trying a heatwave"])
    ex.run(["bn", "remove-scenario", "Hot week"])

    # ── 7.9 System Dynamics ───────────────────────────────────────────
    ex.section(
        "System Dynamics",
        "A stock-and-flow model of the urban PM2.5 load: emissions fill it, "
        "dispersal drains it in proportion to its size. SD lives on the same "
        "model map as the CLD above — stocks, flows and constants are ordinary "
        "variables with an SD role; `flow` edges carry material, the other links "
        "are information links. The rest of the CLD is outside the SD model's "
        "boundary and doesn't need classifying.",
    )
    ex.run(["check", "structure", "--type", "sd"], expect_fail=True)
    for _n in ("PM2.5 Load", "Emission", "Dispersal", "Emission Rate", "Dispersal Rate",
               "Urban Sources", "Regional Air"):
        ex.run(["node", "add", _n, "--kind", "variable"])
    ex.run(["edge", "add", "Urban Sources", "Emission", "--kind", "flow"])
    ex.run(["edge", "add", "Emission", "PM2.5 Load", "--kind", "flow"])
    ex.run(["edge", "add", "PM2.5 Load", "Dispersal", "--kind", "flow"])
    ex.run(["edge", "add", "Dispersal", "Regional Air", "--kind", "flow"])
    ex.run(["edge", "add", "Emission Rate", "Emission", "--kind", "causal"])
    ex.run(["edge", "add", "Dispersal Rate", "Dispersal", "--kind", "causal"])
    ex.note("The diagram exists, but nothing is classified yet — the check names every gap.")
    ex.run(["check", "structure", "--type", "sd"], expect_fail=True)
    for _n, _role in (("PM2.5 Load", "stock"), ("Emission", "flow"), ("Dispersal", "flow"),
                      ("Emission Rate", "constant"), ("Dispersal Rate", "constant"),
                      ("Urban Sources", "source_sink"), ("Regional Air", "source_sink")):
        ex.run(["sd", "set-role", _n, _role])
    ex.run(["sd", "set-initial-value", "PM2.5 Load", "20", "--units", "tonne", "--non-negative",
            "--origin", "data-derived"])
    ex.run(["sd", "set-constant", "Emission Rate", "120", "--units", "tonne/year", "--origin", "data-derived"])
    ex.run(["sd", "set-constant", "Dispersal Rate", "2", "--units", "1/year", "--origin", "human-elicited"])
    ex.run(["sd", "set-equation", "Emission", "emission_rate", "--units", "tonne/year"])
    ex.note(
        "Equations name variables by slugified label (PM2.5 Load → pm2_5_load). "
        "A deliberate slip: adding a load to a rate. It parses, but every value is "
        "a unit-bearing quantity, so the check catches the dimensional error."
    )
    ex.run(["sd", "set-equation", "Dispersal", "pm2_5_load + dispersal_rate", "--units", "tonne/year"])
    ex.run(["check", "structure", "--type", "sd"], expect_fail=True)
    ex.run(["sd", "set-equation", "Dispersal", "pm2_5_load * dispersal_rate", "--units", "tonne/year"])
    ex.run(["check", "structure", "--type", "sd"])
    ex.note(
        "The links carry a loop map's polarity too, and the simulation can contradict it. "
        "Marked '−', Dispersal Rate → Dispersal disagrees with the equation, which rises with the rate: "
        "the structure check lists it as an advisory and `check coherence` as a likely contradiction."
    )
    ex.run(["view", "set", "cld", "Dispersal Rate -> Dispersal", "polarity", "-",
            "--rationale", "A slip: a faster dispersal rate was read as less dispersal"])
    ex.run(["check", "structure", "--type", "sd"])
    ex.run(["check", "coherence"], expect_fail=True)
    ex.run(["view", "set", "cld", "Dispersal Rate -> Dispersal", "polarity", "+",
            "--rationale", "A faster dispersal rate moves more of the load out each year"])
    ex.run(["check", "coherence"])
    ex.run(["sd", "roles"])
    ex.run(["sd", "equations"])
    ex.run(["sd", "stocks"])
    ex.run(["sd", "constants"])
    ex.note(
        "The load approaches equilibrium = emission rate / dispersal rate = 60 "
        "tonnes. The run's full series is saved and logged as an AnalysisRun."
    )
    ex.run(["sd", "simulate", "--final-time", "3", "--dt", "0.05", "--saveper", "0.5"])
    ex.note("Calibrate to data: monitoring of the load (synthetic) suggests more is emitted than the 120 a "
            "year assumed. `sd calibrate` fits the emission rate by least squares, on the log scale since a "
            "load is positive, and gives it with a 95% interval and the fit. `--apply` would write it into the "
            "model as data-derived, citing the fit; here the model keeps 120.")
    import numpy as _np_cal
    import pandas as _pd_cal

    _t = _np_cal.arange(0, 3.01, 0.5)
    _load = (150 / 2 + (20 - 150 / 2) * _np_cal.exp(-2 * _t)) * _np_cal.exp(
        _np_cal.random.default_rng(3).normal(0, 0.03, len(_t)))
    _monitoring = Path(tempfile.gettempdir()) / "latris_demo_pm25.csv"
    _pd_cal.DataFrame({"year": _t, "PM2.5 Load": _load.round(2)}).to_csv(_monitoring, index=False)
    ex.run(["data", "add", str(_monitoring), "--name", "pm25-monitoring", "--description",
            "PM2.5 load measured twice a year (synthetic)."])
    ex.run(["sd", "calibrate", "pm25-monitoring", "--time", "year", "--fit", "Emission Rate", "--log"])
    ex.note("The dispersal rate was elicited from an expert, so the fit leaves it alone and says so.")
    ex.run(["sd", "calibrate", "pm25-monitoring", "--time", "year", "--fit", "Dispersal Rate", "--log",
            "--no-record"], expect_fail=True)
    ex.note("A fit to every row says how well the model can be made to match, not how well it predicts. A "
            "test against data holds rows out: here the emission rate is fitted on the first two years only, "
            "inside the test, and the model is held to the measurements after them. With no threshold given, "
            "the test asks only that the model beat a naive forecast (the last value before the split), and "
            "says so. Testing is shown in full under \"Testing the Model\".")
    ex.run(["test", "add", "held-out-fit", "-m", "sd", "--observe", "PM2.5 Load", "--dataset", "pm25-monitoring",
            "--time", "year", "--hold-out-after", "1.5", "--fit", "Emission Rate", "--log",
            "--rationale", "If the structure is right, a fit to the early years should carry to the later ones."])
    from latris.operations import model_tests as _data_tests

    ex.run(["test", "run", _data_tests.load(_ProjectPaths(Path.cwd())).tests[-1].id])
    ex.note("With few rows, hold each out in turn instead: the fit is made once per row on the others, and the "
            "measure is taken over every held-out row together.")
    ex.run(["test", "add", "held-out-fit", "-m", "sd", "--observe", "PM2.5 Load", "--dataset", "pm25-monitoring",
            "--time", "year", "--split", "leave-one-out", "--fit", "Emission Rate", "--log",
            "--rationale", "No single measurement should carry the fit."])
    ex.run(["test", "run", _data_tests.load(_ProjectPaths(Path.cwd())).tests[-1].id])

    # ── 7.10 SD table functions ───────────────────────────────────────
    ex.section(
        "System Dynamics — Table Functions",
        "Heavy pollution tends to coincide with stagnant air, which slows "
        "dispersal. That nonlinearity is elicited from experts as a curve (a "
        "table function) rather than an equation: the Stagnation Effect "
        "auxiliary looks it up with TABLE() from the load relative to a "
        "reference load.",
    )
    ex.run(["node", "add", "Stagnation Effect", "--kind", "variable"])
    ex.run(["node", "add", "Reference Load", "--kind", "variable"])
    ex.run(["edge", "add", "PM2.5 Load", "Stagnation Effect", "--kind", "causal"])
    ex.run(["edge", "add", "Reference Load", "Stagnation Effect", "--kind", "causal"])
    ex.run(["edge", "add", "Stagnation Effect", "Dispersal", "--kind", "causal"])
    ex.run(["sd", "set-role", "Stagnation Effect", "auxiliary"])
    ex.run(["sd", "set-role", "Reference Load", "constant"])
    ex.run(["sd", "set-constant", "Reference Load", "50", "--units", "tonne"])
    ex.run(["sd", "set-equation", "Stagnation Effect", "TABLE(pm2_5_load / reference_load)",
            "--units", "dimensionless"])
    ex.run(["sd", "set-table", "Stagnation Effect", "-p", "0:1", "-p", "1:0.8", "-p", "2:0.5",
            "--x-units", "dimensionless", "--y-units", "dimensionless", "--origin", "human-elicited"])
    ex.run(["sd", "set-equation", "Dispersal", "pm2_5_load * dispersal_rate * stagnation_effect",
            "--units", "tonne/year"])
    ex.run(["sd", "tables"])
    ex.run(["check", "structure", "--type", "sd"])
    ex.note(
        "A tipping point: on the stagnant part of the curve dispersal can never "
        "exceed about 101 t/yr, below the 120 t/yr emitted, so the load no longer "
        "settles at 60 t — it climbs until the curve flattens out, settling near "
        "120 t."
    )
    ex.run(["sd", "simulate", "--final-time", "10", "--dt", "0.05", "--saveper", "1", "--no-record"])

    # ── 7.11 SD scenarios ─────────────────────────────────────────────
    _sd_run = ["--final-time", "10", "--dt", "0.05", "--method", "euler"]
    _sd_settings = ["--set", "final_time=10", "--set", "dt=0.05", "--set", "method=euler"]  # the same, for `analyse`
    ex.section(
        "System Dynamics — Scenarios",
        "A scenario is the baseline with some values changed, saved with the model "
        "and its reason. Values are unit-checked against what they replace: a "
        "clean-transport policy can set the emission rate in tonnes per month, but "
        "not in people.",
    )
    ex.run(["sd", "set-scenario", "Clean transport", "--set", "Emission Rate=6.5 tonne/month",
            "--description", "Electrified buses and freight", "--rationale", "Policy target: one-third cut"])
    ex.run(["sd", "set-scenario", "Wrong units", "--set", "Emission Rate=80 person"], expect_fail=True)
    ex.run(["sd", "set-scenario", "Trial value", "--set", "Emission Rate=100", "--rationale", "A quick try"])
    ex.run(["sd", "scenarios"])
    ex.run(["sd", "remove-scenario", "Trial value"])
    ex.note(
        "Simulating with the scenario compares it with the baseline. Cutting emissions "
        "keeps the load below the stagnation tipping point, so it settles near 48 t "
        "instead of climbing to 120 t. The result is recorded: reports show it."
    )
    ex.run(["sd", "simulate", "--scenario", "Clean transport", *_sd_run, "--saveper", "1"])
    ex.note("A test can start from a saved scenario: its values are in place before the test's own change, "
            "and the change is measured from them. Even with clean transport, more emissions mean more load.")
    ex.run(["test", "add", "direction", "-m", "sd", "--observe", "PM2.5 Load", "--from-scenario", "Clean transport",
            "--change", "Emission Rate=+20%", "--expect", "increases",
            "--rationale", "The policy lowers emissions; it doesn't change what emissions do."])
    ex.run(["test", "run", _data_tests.load(_ProjectPaths(Path.cwd())).tests[-1].id])
    ex.note("The load is read from a run over time, so the test's run keeps the series each number was read "
            "from: `series` with the change made and `baseline_series` without it, for a figure to draw the "
            "run as it was judged. A long series is thinned to at most 200 points; an output that is a single "
            "value keeps none.")
    ex.run(["--json", "test", "run", _data_tests.load(_ProjectPaths(Path.cwd())).tests[-1].id])

    # ── 7.12 SD uncertainty: Monte Carlo ──────────────────────────────
    ex.section(
        "System Dynamics — Uncertainty",
        "Each uncertain value gets a distribution in its own units, with the reason "
        "for its range. Monte Carlo samples them (Latin hypercube, seeded, so the run "
        "repeats exactly) and reports the spread of outcomes and what drives it.",
    )
    ex.run(["range", "set", "--type", "sd", "Emission Rate", "triangular", "--min", "90", "--mode", "120",
            "--max", "140", "--rationale", "Inventory reports 90–140 t/yr"])
    ex.run(["range", "set", "--type", "sd", "Dispersal Rate", "lognormal", "--mean", "2", "--sd", "0.4",
            "--rationale", "Wind-speed variability across years"])
    ex.run(["range", "list", "--type", "sd"])
    ex.note("A range on the starting load, then taken off again: the initial value stays fixed.")
    ex.run(["range", "set", "--type", "sd", "PM2.5 Load", "uniform", "--min", "15", "--max", "25"])
    ex.run(["range", "clear", "--type", "sd", "PM2.5 Load"])
    ex.note("A beta or gamma also takes the mean and standard deviation a study reports, converted to its "
            "own parameters (the method of moments), with the mean and sd as given kept in the reason.")
    ex.run(["range", "set", "--type", "sd", "PM2.5 Load", "gamma", "--mean", "20", "--sd", "2",
            "--rationale", "Monitoring network's reported spread"])
    ex.run(["range", "clear", "--type", "sd", "PM2.5 Load"])
    ex.note("Units that parse but are almost certainly a slip get a warning when a build applies them: "
            "`megametre ** 3` reads like megalitres and is a cube a thousand kilometres a side. The value is "
            "still set, so the factor is taken out again here.")
    ex.run(["build", "--spec", "-"], input=textwrap.dedent("""\
        factors: [{label: Airshed volume}]
        sd:
          roles: [{node: Airshed volume, role: constant}]
          constants: [{node: Airshed volume, value: 4, units: megametre ** 3}]
        """))
    ex.run(["sd", "unset-role", "Airshed volume"])
    ex.run(["node", "remove", "Airshed volume"])
    ex.run(["analyse", "uncertainty", "--type", "sd", "--runs", "100", *_sd_settings, "--set", "saveper=0.5"])
    ex.note("The question asked of a spread is often a threshold: what is the chance the load stays below 150 "
            "tonne by year 10, or has passed 100 by year 5? `--threshold` answers it from the same runs: the "
            "share that meet it, with its Monte Carlo error.")
    ex.run(["analyse", "uncertainty", "--type", "sd", "--runs", "100", *_sd_settings, "--set", "saveper=0.5",
            "--threshold", "PM2.5 Load < 150 tonne", "--threshold", "PM2.5 Load > 100 at 5"])
    ex.note("Worded for someone who has to decide something, the same runs give each range in words, what drives "
            "its spread named without a statistic, and each threshold as a count of runs (`results show "
            "--reader`; every model type's results and the shared analyses read this way).")
    from latris.operations import analysis_results as _ar_sd

    _sd_mc = next(run for run, _hidden, _stale in _ar_sd.list_results(root=ex.root)  # newest first
                  if run.result_kind == "sd-monte-carlo")
    ex.run(["results", "show", _sd_mc.id, "--reader"])
    ex.note("A decision threshold recorded on the project is read against without being asked: the base run "
            "says which side of it the load falls and by how much, and an uncertainty analysis given no "
            "`--threshold` gives the share of its runs that meet it, marked as the recorded one. The client "
            "report follows its answer with the same statement.")
    ex.run(["threshold", "add", "PM2.5 Load", "below", "150", "--units", "tonne", "--time", "10",
            "--description", "The load the health team treats as safe, ten years on."])
    ex.run(["sd", "simulate", *_sd_run, "--saveper", "1"])
    ex.run(["analyse", "uncertainty", "--type", "sd", "--runs", "100", *_sd_settings, "--set", "saveper=0.5"])

    # ── 7.13 SD sensitivity ───────────────────────────────────────────
    ex.section(
        "System Dynamics — Sensitivity",
        "One value at a time, swung across its range (5th–95th percentile, or ±10% "
        "without one), ranked by how far it moves a result. Values nobody has "
        "reviewed are flagged: here every one of them.",
    )
    ex.run(["analyse", "sensitivity", "--type", "sd", "--method", "tornado", "--variable", "PM2.5 Load",
            "--metric", "final", *_sd_settings])

    # ── 7.14 SD loop dominance ────────────────────────────────────────
    ex.section(
        "System Dynamics — Loop Dominance",
        "Which feedback loop drives the load, and when (Loops That Matter). The "
        "balancing dispersal loop dominates until the stagnation loop briefly takes "
        "over at the tipping point — the reinforcing push that carries the load "
        "past 60 t.",
    )
    ex.run(["sd", "loops", *_sd_run])
    ex.note("Reports show the latest result of each analysis; `results hide` leaves one out.")
    ex.run(["results", "list"])
    from latris.operations import analysis_results as _ar

    _loops_run = next(run for run, _hidden, _stale in _ar.list_results(root=ex.root) if run.result_kind == "sd-loops")
    ex.run(["results", "show", _loops_run.id])
    ex.run(["results", "hide", _loops_run.id])
    ex.run(["results", "unhide", _loops_run.id])

    ex.note("A source, a dataset and a result are things like any other: an entry goes on one with the same "
            "commands (a source by its key, a dataset by its name, a result by its run's ID), each stands on "
            "the same ladder, and its block is printed where it is shown. An entry about a result is shown "
            "with the newest run of that analysis, and says so when the numbers have changed since.")
    ex.run(["challenge", "add", "Guideline values are for annual means, not peaks.", "--target", "who2021"])
    ex.run(["assumption", "add", "Monitoring sites are representative of the city.", "--target", "dataset:monitoring",
            "--rationale", "Sites were placed by population density."])
    ex.run(["question", "add", "Why does the balancing loop take over so early?", "--target", _loops_run.id])
    ex.run(["mature", "review", "who2021"])
    ex.run(["provenance", "who2021"])
    ex.note("A dataset can be the evidence for a claim, as a source can: the same entry, naming the dataset, "
            "the columns it rests on and what was measured.")
    ex.run(["evidence", "add", nids["Vehicle Emissions"], "existence", "--dataset", "monitoring",
            "--column", "Vehicle Emissions", "--statistic", "column-mapping",
            "--statement", "Measured at every monitoring site."])
    ex.run(["provenance", nids["Vehicle Emissions"]])
    ex.run(["data", "show", "monitoring"])
    ex.run(["provenance", _loops_run.id])

    # ── 7.15 SD clock and delays ──────────────────────────────────────
    ex.section(
        "System Dynamics — The Clock and Delays",
        "The clock is part of the model: stored once, used by every run and by anyone "
        "opening a link. And most real SD models need delays: here, people react to "
        "perceived pollution, a smoothed version of the real load.",
    )
    ex.run(["sd", "set-settings", "--time-units", "year", "--final-time", "10", "--dt", "0.05"])
    ex.run(["sd", "settings"])
    ex.run(["node", "add", "Perceived Load", "--kind", "variable"])
    ex.run(["node", "add", "Perception Delay", "--kind", "variable"])
    ex.run(["edge", "add", "PM2.5 Load", "Perceived Load", "--kind", "causal"])
    ex.run(["edge", "add", "Perception Delay", "Perceived Load", "--kind", "causal"])
    ex.run(["sd", "set-role", "Perceived Load", "auxiliary"])
    ex.run(["sd", "set-role", "Perception Delay", "constant"])
    ex.run(["sd", "set-constant", "Perception Delay", "18", "--units", "month"])
    ex.note("SMOOTH becomes a hidden stock, so the units are checked: an 18-month delay on a years clock is fine.")
    ex.run(["sd", "set-equation", "Perceived Load", "SMOOTH(pm2_5_load, perception_delay)", "--units", "tonne"])
    ex.run(["check", "structure", "--type", "sd"])
    ex.run(["sd", "simulate", "--saveper", "1", "--no-record"])
    ex.note("The diagram's own loop list now includes feedback through the stock.")
    ex.run(["analyse", "loops", "--type", "cld"])
    ex.note("In a project whose model type is the simulation, the graph analyses run inside it, reading its "
            "stocks and flows as its loops do: what drives a stock is its inflow and its outflow, and a change "
            "carried into a stock says which way it starts to move. Shown on a small bathtub.")
    tub_root = ex.root.parent / "bathtub"
    ex.run(["init", str(tub_root), "--question", "How full does the bathtub get?"])
    os.chdir(tub_root)
    ex.run(["project", "select-models", "sd"])
    for _n in ("Tap", "Inflow", "Water", "Outflow", "Drain", "Drain Rate"):
        ex.run(["node", "add", _n, "--kind", "variable"])
    for _a, _b, _k in (("Tap", "Inflow", "flow"), ("Inflow", "Water", "flow"), ("Water", "Outflow", "flow"),
                       ("Outflow", "Drain", "flow"), ("Drain Rate", "Outflow", "causal")):
        ex.run(["edge", "add", _a, _b, "--kind", _k])
    for _n, _role in (("Tap", "source_sink"), ("Inflow", "flow"), ("Water", "stock"), ("Outflow", "flow"),
                      ("Drain", "source_sink"), ("Drain Rate", "constant")):
        ex.run(["sd", "set-role", _n, _role])
    ex.run(["analyse", "drivers", "Water"])
    ex.run(["analyse", "propagate", "Inflow"])
    ex.run(["analyse", "blanket", "Water"], expect_fail=True)
    os.chdir(ex.root)

    # ── 7.16 SD options under uncertainty, worlds, seasons ────────────
    ex.section(
        "System Dynamics — Comparing Options, Worlds and Seasons",
        "Which option cuts the load, and how sure is that? `sd compare` runs the "
        "baseline and each option on the same sampled draws, so each difference is "
        "measured draw by draw. `--apply-to-all` sets values that hold in every run "
        "(here a still-air world, where dispersal is slower). And a yearly model can still have seasons: "
        "a short step plus SIN/COS or MODULO.",
    )
    ex.run(["sd", "set-scenario", "Street trees", "--set", "Dispersal Rate=2.4",
            "--rationale", "Canopy target raises dispersal by a fifth"])
    ex.run(["sd", "compare", "PM2.5 Load", "-s", "Clean transport", "-s", "Street trees",
            "--metric", "total", "--runs", "60", "--threshold", "PM2.5 Load < 150 tonne", *_sd_run])
    ex.note(
        "`--threshold` asks each option's chance of meeting a line: the share of the draws in which it "
        "does, and how many points that is above or below its reference's, measured on the same draws."
    )
    ex.note(
        "Every difference names what it is measured against. A scenario can build on another with "
        "`--extends`: its parent's values apply first. Compared together, it is measured against its "
        "parent — here, what street trees add on top of clean transport — and its difference from "
        "the baseline (no scenario changes) is kept alongside. A delayed option extending the "
        "undelayed one gives the cost of waiting the same way; `--reference` sets one reference for all."
    )
    ex.run(["sd", "set-scenario", "Clean transport and trees", "--extends", "Clean transport",
            "--set", "Dispersal Rate=2.4", "--rationale", "Both measures together"])
    ex.run(["sd", "compare", "PM2.5 Load", "-s", "Clean transport", "-s", "Clean transport and trees",
            "--metric", "total", "--runs", "60", *_sd_run])
    ex.run(["sd", "simulate", "--scenario", "Clean transport", "--apply-to-all", "Dispersal Rate=1.6",
            *_sd_run, "--saveper", "2"])
    ex.note("A saved scenario is a thing like any other: it has an ID, entries can be about it, a person "
            "can check it, and renaming it keeps what was recorded about it and the results that ran it.")
    ex.run(["scenario", "list"])
    ex.run(["assumption", "add", "Both measures can be funded in the same year.",
            "--target", "scenario:Clean transport and trees", "--rationale", "The capital plan allows it."])
    ex.run(["mature", "review", "scenario:Clean transport and trees"])
    ex.note("An entry can be about one value a factor holds, written with its model type. A value the "
            "model type doesn't hold is refused.")
    ex.run(["question", "add", "Is the emission rate measured or estimated?", "--target", "Emission Rate",
            "--attribute", "sd:constant"])
    ex.run(["question", "add", "Is this right?", "--target", "Emission Rate", "--attribute", "sd:speed"],
           expect_fail=True)
    ex.run(["scenario", "rename", "Clean transport and trees", "Transport and trees"])
    ex.run(["provenance", "Transport and trees"])
    ex.run(["scenario", "rename", "Transport and trees", "Clean transport and trees"])
    ex.run(["node", "add", "Winter Inversion", "--kind", "variable"])
    ex.run(["node", "add", "One Year", "--kind", "variable"])
    ex.run(["edge", "add", "One Year", "Winter Inversion", "--kind", "causal"])
    ex.run(["sd", "set-role", "Winter Inversion", "auxiliary"])
    ex.run(["sd", "set-role", "One Year", "constant"])
    ex.run(["sd", "set-constant", "One Year", "1", "--units", "year"])
    ex.note("A value carries a check of its own. Checking the constant leaves the factor that holds it as it "
            "was, and the value's line says who checked it.")
    ex.run(["mature", "review", "One Year", "--attribute", "sd:constant"])
    ex.run(["provenance", "One Year", "--attribute", "sd:constant"])
    ex.note("Strongest at the turn of each year: a cosine of the time within the year.")
    ex.run(["sd", "set-equation", "Winter Inversion", "1 + 0.3 * COS(2 * PI * MODULO(TIME, one_year) / one_year)",
            "--units", "dimensionless"])
    ex.run(["sd", "roles"])
    ex.note("Taken back out of the simulation, it stays on the map with its links.")
    ex.run(["sd", "unset-role", "Winter Inversion"])
    ex.run(["sd", "unset-role", "One Year"])

    # ── 7m. Two model types held to agree ─────────────────────────────
    ex.section(
        "Two Model Types Held to Agree",
        "The network and the simulation are drawn from one model map, so the same question can be asked of "
        "both. An agreement test says what to change and what to read on each side, in each type's own "
        "terms, and holds the two outputs to move the same way (or, with a tolerance, to take the same "
        "value). A disagreement points at a difference in structure or values worth finding. Testing is "
        "shown in full under \"Testing the Model\".",
    )
    ex.run(["test", "add", "agreement", "-m", "sd", "--observe", "PM2.5 Load", "--change", "Emission Rate=+20%",
            "--with-type", "bn", "--with-observe", "Respiratory Health", "--with-state", "poor",
            "--with-set", "Air Quality Index=poor",
            "--rationale", "Dirtier air is worse for health, however it is modelled."])
    from latris.operations import model_tests as _agreement_tests

    ex.run(["test", "run", _agreement_tests.load(_ProjectPaths(Path.cwd())).tests[-1].id])

    # ── 8. AI prompts (mock mode) ─────────────────────────────────────
    ex.section("AI-Assisted Modelling (mock mode)",
               "Demonstrate all AI prompts. In production these call a real LLM; "
               "here they use canned mock responses.")

    # Pass friendly edge-id labels too, so the Phase 3+4 mock
    # registrations can target specific edges by name.
    eids_named = dict(eids)
    eids_named["em_to_aqi"] = em_to_aqi
    eids_named["policy_to_em"] = policy_to_em
    _register_mock_responses(nids, eids_named)

    ex.note("The prompt library is fixed and inspectable: each prompt's inputs and instructions.")
    ex.run(["ai", "prompts", "list"])
    ex.run(["ai", "prompts", "show", "ExplainThisElement"])
    ex.note("Project AI defaults live in .graph-tooling/ai_config.yaml (committed; it refuses anything "
            "key-shaped — keys stay in the environment or the OS keyring).")
    ex.run(["ai", "config", "set", "temperature", "0.2"])
    ex.run(["ai", "config", "show"])

    ex.run(["ai", "call", "explain", nids["Vehicle Emissions"], "--yes"])
    ex.run(["ai", "call", "challenge", em_to_aqi, "-a", "polarity", "--yes"])
    ex.run(["ai", "call", "suggest-citations", nids["Vehicle Emissions"], "description", "--yes"])
    ex.run(["ai", "call", "draft", "urban air quality factors", "--yes"])
    ex.run(["ai", "call", "attack", "--yes"])

    from latris.ai.interactions import list_interactions as _pending_list

    def _pending_id() -> str:
        return _pending_list(adoption="pending", limit=1, root=ex.root)[0].id

    ex.note("Without --yes a proposal waits, pending, under its interaction ID: nothing changes until a "
            "person applies it (choosing a framing with --select, or items with --item) or rejects it, with "
            "the reason. The app's review tray does the same through the same operations.")
    ex.run(["ai", "call", "challenge", em_to_aqi, "-a", "polarity"])
    ex.run(["ai", "interactions", "list", "--adoption", "pending"])
    ex.run(["ai", "reject", _pending_id(), "--rationale", "wrong-fact"])
    ex.run(["ai", "call", "challenge", em_to_aqi, "-a", "polarity"])
    ex.run(["ai", "apply", _pending_id()])
    ex.note("What an approved proposal writes says what produced it: its origin is AI-proposed, it names "
            "the model, and its `source_id` is the ID of the AI call, which one resolver finds like any "
            "other record of what produced a thing.")
    from latris.operations.origins import resolve_origin_record as _resolve_origin_record
    from latris.schema import Assumption as _Assumption

    _surfaced = [a for a in _load_entries(_ProjectPaths(ex.root), _Assumption).entries
                 if a.origin == "ai-proposed"][-1]
    _call = _resolve_origin_record(_surfaced.source_id, root=ex.root)
    ex.transcript.append(
        "The assumption as stored (`provenance/assumptions.yaml`), and the record its `source_id` resolves to:\n\n"
        f"```\nstatement: {_surfaced.statement}\norigin: {_surfaced.origin}\nagent: {_surfaced.agent}\n"
        f"author: {_surfaced.author.name}\nsource_id: {_surfaced.source_id.split('_')[0]}_…\n"
        f"checked: {'no' if _surfaced.checked is None else 'yes'}\n\n"
        f"what produced it: {_call.words}\n  by: {_call.agent}, for {_call.author.name}\n"
        f"  summary: {_call.summary}\n```\n"
    )
    MockAdapter.shared().register_default(
        response_cls=CounterPathwayResult,
        result=ChatResult(
            parsed=CounterPathwayResult(
                missing_mechanism="Indoor exposure",
                argument="People spend most of their time indoors, so outdoor AQI overstates the dose; "
                         "a pathway through indoor air would weaken the emissions-to-health conclusion.",
                proposed_nodes=["Indoor Air Quality"],
                proposed_edges=[
                    ProposedEdgeSketch(from_label="Air Quality Index", to_label="Indoor Air Quality",
                                       polarity="+", rationale="outdoor air infiltrates buildings"),
                    ProposedEdgeSketch(from_label="Indoor Air Quality", to_label="Respiratory Health",
                                       polarity="-"),
                ],
                record_question=True,
            ),
            raw="(mock counter pathway)", model_id="mock-model",
        ),
    )
    ex.run(["ai", "call", "find-counter-pathway", "--yes"])
    ex.run(["ai", "call", "scope-check", "--yes"])
    ex.run(["ai", "call", "peer-review", "--yes"])
    ex.run(["ai", "call", "research-gaps", "--yes"])
    ex.run(["ai", "call", "steelman", nids["Vehicle Emissions"], "--yes"])
    ex.run(["ai", "call", "project-view", "cld", "--yes"])

    # FindNewConnections needs mock registered with actual IDs
    MockAdapter.shared().register_default(
        response_cls=NewConnectionsProposal,
        result=ChatResult(
            parsed=NewConnectionsProposal(
                proposals=[
                    EdgeProposal(
                        from_id=nids["Transport Policy"],
                        to_id=nids["Green Infrastructure"],
                        kind="causal",
                        rationale="Transport policy often includes green corridor mandates.",
                        description="Urban transport policies frequently mandate green corridors and tree planting "
                                    "along major roads to mitigate pollution exposure.",
                        # Provenance co-authored in the same proposal: the polarity
                        # + its rationale (persisted to the CLD store, kept coherent
                        # with the description) and an assumption bound to this edge.
                        polarity="+",
                        polarity_rationale="More supportive transport policy increases green-infrastructure "
                                           "investment.",
                        assumptions=[
                            DraftAssumption(
                                statement="Policy mandates are funded, not merely aspirational.",
                                rationale="Unfunded mandates rarely produce infrastructure on the ground.",
                            ),
                        ],
                    ),
                ],
            ),
            raw="(mock connections)", model_id="mock-model",
        ),
    )
    ex.run(["ai", "call", "find-connections", "--yes"])

    ex.note("A prompt chain runs prompts in order, each step's inputs from what the earlier ones applied. "
            "Each step's proposal waits: `ai chain advance` applies it and runs the next step, "
            "`ai chain reject-step` rejects it (a later step with nothing to work on is skipped), "
            "`ai chain abort` stops. The chain is kept between commands.")
    ex.run(["ai", "chains", "list"])
    import re as _re

    _chain = _re.search(r"chain (chain_\w+)", ex.run(["ai", "chain", "start", "find-connections"])).group(1)
    ex.run(["ai", "chain", "show", _chain])
    ex.note("Advance: apply the first step's proposal (only its first link, --item 0) and run the next. "
            "The link was already in the model, so nothing new was added and the assumptions step, which "
            "would work on a new link, is skipped.")
    ex.run(["ai", "chain", "advance", _chain, "--item", "0"])
    _chain = _re.search(r"chain (chain_\w+)", ex.run(["ai", "chain", "start", "find-connections"])).group(1)
    ex.run(["ai", "chain", "reject-step", _chain, "--rationale", "already-applied"])
    _chain = _re.search(r"chain (chain_\w+)", ex.run(["ai", "chain", "start", "find-connections"])).group(1)
    ex.run(["ai", "chain", "abort", _chain])
    ex.note("Its step is still pending after the abort, for `ai apply` or `ai reject`.")
    ex.run(["ai", "reject", _pending_id()])

    ex.note(
        "`ai call run <PromptName>` is the generic dispatcher for any prompt "
        "in the library — useful for prompts without a dedicated subcommand "
        "and for scripted workflows."
    )
    ex.run([
        "ai", "call", "run", "SuggestVariables",
        "--inputs", '{"focus": "transport interventions"}',
        "--yes",
    ])

    # ── 8.5 Adversarial mutation + source verification (Phase 3+4) ────
    ex.section(
        "Adversarial Mutation + Source Verification (Phase 3 / 4)",
        "Phase 3 prompts produce typed edit proposals that demote or "
        "remove prior-approved state; Phase 4 verifies evidence against "
        "the actual source text with an apply()-time verbatim check. "
        "All commands run hermetically via mocked LLM responses; the "
        "apply path is the same as production.",
    )

    ex.note(
        "EdgeReclassify is a model-scope adversarial pass — it scans "
        "every edge and proposes retags or removals (policy/decision-rule "
        "edges currently typed as `causal` were the inflation-bug pattern "
        "in the original capability run)."
    )
    ex.run(["ai", "call", "run", "EdgeReclassify",
            "--inputs", '{"model_type": "cld"}', "--yes"])

    ex.note(
        "ChallengeEdge is element-scope. Given one edge, the AI returns "
        "the strongest counter-mechanism plus a single repair action "
        "(evidence search, polarity flip, or removal). Here the mock "
        "picks evidence_search — recording an OpenQuestion for the "
        "human to discharge."
    )
    challenge_inputs = (
        '{"edge_id": "' + em_to_aqi + '", "model_type": "cld"}'
    )
    ex.run(["ai", "call", "run", "ChallengeEdge", "--inputs", challenge_inputs, "--yes"])

    ex.note(
        "EvidenceDemote is element-scope on one (target, attribute, "
        "bibkey) link. The AI judges whether the source actually "
        "supports the specific claim or only topically overlaps; the "
        "verdict flips via the new set_evidence_support_verdict op."
    )
    demote_inputs = (
        '{"target_id": "' + nids["Vehicle Emissions"]
        + '", "attribute": "description", "bibkey": "who2021"}'
    )
    ex.run(["ai", "call", "run", "EvidenceDemote", "--inputs", demote_inputs, "--yes"])

    # Re-attach the Emissions→AQI/polarity evidence so VerifyClaimAgainstSource
    # has a fresh unverified link to operate on (the prior add stays
    # demoted from EvidenceDemote above; this one is the verifier
    # target).
    ex.note(
        "Phase 4a: VerifyClaimAgainstSource. The AI reads the "
        "Reference's source_snapshot extract and (on supports) must "
        "return a verbatim quote — the apply()-time validator checks "
        "the quote appears character-for-character in the stored "
        "extract before promoting support_verdict to `supports`. The "
        "model cannot self-attest."
    )
    verify_inputs = (
        '{"target_id": "' + em_to_aqi
        + '", "attribute": "polarity", "bibkey": "who2021", '
        + '"claim": "Vehicle emissions raise PM2.5 and NO2, which '
        + 'correlate with respiratory and cardiovascular mortality."}'
    )
    ex.run(["ai", "call", "run", "VerifyClaimAgainstSource",
            "--inputs", verify_inputs, "--yes"])

    ex.note(
        "Tier-1 retrieval (`ref fetch`) hits the network, so the "
        "worked example uses `ref snapshot` instead. The fetcher is "
        "covered hermetically by tests/operations/test_fetch_reference.py "
        "via an http_get injection seam."
    )

    # ── 8.6 Delegated calls (bring your own agent) ────────────────────
    ex.section(
        "Delegated AI Calls (bring your own agent)",
        "An external terminal agent (Claude Code, Kimi, …) can answer any "
        "prompt WITHOUT an API key: `ai task emit` writes a self-contained "
        "task package (prompt metadata, assembled context, output JSON "
        "schema); the agent answers with schema-matching JSON; `ai task "
        "apply` brings the answer in through the same validate → record → "
        "apply-or-wait → interaction-log pipeline as `ai call` — same human "
        "approval gates, interaction attributed to `external-agent`.",
    )
    ex.note(
        "Emit the task package. Nothing is written to the project and no "
        "credentials are needed, so this step works in a clean checkout."
    )
    ex.run(["ai", "task", "emit", "ExplainThisElement",
            "--inputs", '{"target_id": "' + nids["Vehicle Emissions"] + '"}',
            "--output", "delegated-task.json"])

    ex.note(
        "The external agent answers with JSON matching the task package's "
        "response_schema. SIMULATED here — the worked example runs with "
        "mock AI, so this hand-written file stands in for the agent's "
        "reply. The apply path below is the real production pipeline."
    )
    _agent_response = ex.root / "agent-response.json"
    _agent_response.write_text(
        '{"explanation": "'
        "(simulated external-agent answer) Vehicle Emissions is the "
        "primary driver node: it is the upstream source of the two "
        "pollution-mediated pathways and is itself directly levered by "
        "Transport Policy."
        '", "referenced_ids": ["' + nids["Vehicle Emissions"] + '"]}',
        encoding="utf-8",
    )
    ex.run(["ai", "task", "apply", "--task", "delegated-task.json",
            "--from", "agent-response.json", "--actor", "demo-agent"])

    ex.note("Remove the task/response scratch files.")
    _agent_response.unlink()
    (ex.root / "delegated-task.json").unlink()

    ex.run(["ai", "interactions", "list"])
    from latris.ai.interactions import list_interactions as _list_interactions

    _last = _list_interactions(prompt_name="ExplainThisElement", limit=1, root=ex.root)[0]
    ex.run(["ai", "interactions", "show", _last.id])

    # ── 9. Views & mappings ───────────────────────────────────────────
    ex.section("Views and Mappings", "Map model-map elements to formal views and project them.")

    ex.run(["view", "auto-project", "cld"])
    ex.run(["view", "auto-project", "dag"])
    ex.run(["mapping", "list", "--model-type", "cld"])
    ex.note("Every factor and link is in every chosen model type unless a person leaves it out. Leaving one "
            "out is recorded, so adding everything again (as the app does when a type is opened) keeps it out, "
            "and its links leave the view with it; `mapping add` puts it back.")
    ex.run(["mapping", "leave-out", "Industrial Emissions", "dag",
            "--rationale", "Trying the DAG without point sources."])
    ex.run(["view", "auto-project", "dag"])
    ex.run(["mapping", "list", "--model-type", "dag"])
    ex.note("Putting it back as an AI suggestion leaves it proposed until a person approves it.")
    ex.run(["mapping", "add", "Industrial Emissions", "dag", "--ai-proposed"])
    ex.run(["mapping", "approve", "Industrial Emissions", "dag"])
    ex.run(["view", "auto-project", "dag"])
    ex.note("A model type that can't hold a loop needn't cost the map the link that closes one. Here the map "
            "gets a link back from health to policy: a loop map wants it, and a DAG can't have it, so the DAG "
            "refuses it and its check reports the cycle.")
    ex.run(["edge", "add", "Respiratory Health", "Transport Policy"])
    ex.run(["view", "auto-project", "dag"], expect_fail=True)
    ex.run(["check", "structure", "--type", "dag"], expect_fail=True)
    ex.note("Leaving the link out of the DAG clears the cycle there, and the map and the loop map keep it. "
            "What is left out of a type is out of it for its check, its diagram, its results and what it "
            "computes.")
    ex.run(["mapping", "leave-out", "Respiratory Health -> Transport Policy", "dag",
            "--rationale", "The policy response closes a loop; the DAG is the one-way mechanism."])
    ex.run(["view", "auto-project", "dag"])
    ex.run(["check", "structure", "--type", "dag"])
    ex.note("The example goes on without that link.")
    ex.run(["edge", "remove", "Respiratory Health -> Transport Policy"])
    ex.run(["view", "project", "dag"])

    # ── 10. Graph Analysis ────────────────────────────────────────────
    ex.section("Graph Analysis",
               "CLD loop analysis and DAG structural analysis — "
               "qualitative computation on the existing stable views.")

    ex.note("A graph analysis runs inside a model type that accepts it, and reads that type as its check "
            "does: without what was left out of it. This project has several such types, so each command "
            "names one; with one it needs no `--type`, and with none it is refused.")
    ex.run(["analyse", "loops"], expect_fail=True)
    ex.run(["analyse", "loops", "--type", "cld"])
    ex.run(["analyse", "propagate", "Vehicle Emissions", "--type", "cld"])
    ex.note("A causal loop diagram computes no numbers, but it can still be held to an expectation: a "
            "direction test moves one factor up or down and reads the sign its links carry to another. Where "
            "routes of both signs reach the factor, the diagram alone can't say, and the test says that.")
    ex.run(["test", "add", "direction", "-m", "cld", "--observe", "Air Quality Index",
            "--change", "Vehicle Emissions=+", "--expect", "decreases",
            "--rationale", "More traffic fumes, worse air."])
    ex.run(["test", "run", _data_tests.load(_ProjectPaths(Path.cwd())).tests[-1].id])
    ex.run(["analyse", "blanket", "Air Quality Index", "--type", "dag"])
    ex.run(["analyse", "d-sep", "Vehicle Emissions", "Respiratory Health", "--type", "dag"])
    ex.run(["analyse", "d-sep", "Vehicle Emissions", "Respiratory Health",
            "--given", "Air Quality Index", "--type", "dag"])
    ex.run(["analyse", "paths", "Vehicle Emissions", "Respiratory Health", "--type", "dag"])
    ex.note("Record what an analysis showed as a finding, so it reaches the report.")
    ex.run(["finding", "add", "Transport policy reaches respiratory health only through emissions and air quality.",
            "--category", "structure", "--target", "Transport Policy",
            "--detail", "From `latris analyse paths`: every path runs via Vehicle Emissions."])
    ex.run(["finding", "list", "--category", "structure"])
    from latris.operations.findings import list_findings
    finding_id = next(f.id for f in list_findings(model_type=None, root=ex.root)
                      if f.statement.startswith("Transport policy reaches"))
    ex.run(["finding", "show", finding_id])
    ex.note("Changing what a finding says sends it back to proposed: a check was of the words it had before.")
    ex.run(["finding", "edit", finding_id, "--detail",
            "From `latris analyse paths`: every path from Transport Policy runs via Vehicle Emissions."])
    ex.note("A finding recorded by mistake is removed outright.")
    _draft = ex.run(["--json", "finding", "add", "Draft: emissions peak in winter.", "--category", "dynamics"])
    ex.run(["finding", "remove", json.loads(_draft)["result"]["id"]])
    ex.note("A finding goes stale when the model it describes changes; this checks every active one.")
    ex.run(["finding", "check-stale"])

    # ── 11. Fuzzy Cognitive Map ─────────────────────────────────────────
    ex.section("Fuzzy Cognitive Map",
               "FCM extends CLD with continuous edge weights and "
               "matrix-based inference to steady state.")

    # Set weights on edges (same edges that have CLD polarity)
    for eid, weight in [(em_to_aqi, "-0.7"), (aqi_to_health, "-0.6"),
                        (green_to_aqi, "0.5")]:
        # `--` stops option parsing so a negative weight isn't read as a flag.
        ex.run(["view", "set", "fcm", eid, "weight", "--", weight])
    ex.note("`fcm set-weight` is the shorthand, and takes the link by its labels too.")
    ex.run(["fcm", "set-weight", policy_to_em, "--", "-0.8"])

    ex.run(["fcm", "weights"])
    ex.note("The inference settings are the model's: the transfer function and its steepness, the update rule "
            "(Kosko's, or with `--memory` Stylios & Groumpos's) and when a run stops. `fcm infer`, `predict` and "
            "the tests of the model all run with what is stored, so they agree.")
    ex.run(["fcm", "settings"])
    ex.run(["fcm", "set-settings", "--max-iterations", "200"])
    ex.note("The indices an FCM study reports about the map's shape (Özesmi & Özesmi 2004): density, the "
            "hierarchy index, complexity (receivers per transmitter), and each factor's outdegree, indegree, "
            "centrality and role, read from the weights.")
    ex.run(["fcm", "indices"])
    ex.note("Which factors drive the map and which follow (structural analysis by a cross-impact matrix, "
            "Godet's MICMAC). A factor's influence is what it acts on and its dependence what acts on it: "
            "directly, from its own links, and indirectly, from chains of links (the map's matrix raised to a "
            "power). Against the mean of the factors, each is influential, a relay (high on both), dependent or "
            "autonomous. With no `--power` the matrix is raised until the ranking is stable, and the result "
            "says so when it never settles; a map without feedback counts every chain, of any length. Every "
            "link counts the same.")
    ex.run(["analyse", "influence", "--type", "fcm"])
    ex.run(["analyse", "influence", "--type", "fcm", "--power", "2", "--no-record"])
    ex.note("Network measures, a row per factor: degrees, betweenness, closeness, eigenvector centrality, reach "
            "and community. These aren't defined the same way on every graph, so the result says how each was "
            "computed: which follow the direction of the links, that a sign is never read, where weights enter, "
            "and how a map in unconnected parts is treated.")
    ex.run(["analyse", "network", "--type", "fcm"])
    ex.note("Upstream: what drives a factor, nearest first (`analyse propagate` runs downstream), and the "
            "shortest chain of links between two factors.")
    ex.run(["analyse", "drivers", "Respiratory Health", "--steps", "2", "--type", "cld"])
    ex.run(["analyse", "shortest-path", "Transport Policy", "Respiratory Health"])
    ex.run(["fcm", "infer"])
    ex.run(["fcm", "infer", "--clamp", "Transport Policy=1.0"])
    ex.note("A run can take a setting of its own. `--memory` adds each factor's own previous level to what its "
            "links bring (Stylios & Groumpos's rule, the usual one in applied work); it settles at different "
            "levels, and is recorded as its own result. `--initial` starts a factor at a level, and `--threshold` "
            "sets how still the map must be to count as settled. For a map meant to run with memory, store it: "
            "`latris fcm set-settings --memory`.")
    ex.run(["fcm", "infer", "--memory", "--initial", "Transport Policy=0.9", "--threshold", "1e-6"])
    ex.note("The same scenario as a call (see Contract and Predict below): what nothing drives is drafted as "
            "something a caller holds at a level, what drives nothing as the result. Activations are relative: "
            "compare scenarios rather than reading the levels as amounts.")
    ex.run(["contract", "init", "fcm"])
    ex.run(["predict", "-m", "fcm", "--set", "transport_policy_held_at=1.0"])

    # ── 11b. Theory of Change ─────────────────────────────────────────
    ex.section(
        "Theory of Change",
        "A theory of change lays out how an intervention is meant to reach its impact: activities, the "
        "outputs they produce, short- and long-term outcomes, and the impact. Each factor gets a level; "
        "links are ordinary causal links. `toc analyse` lays out every pathway from an activity to the "
        "impact and says, link by link, what holds it up. Shown on a second, small project.",
    )
    toc_root = ex.root.parent / "mentoring"
    ex.run(["init", str(toc_root), "--question", "Does the mentoring programme raise school completion?"])
    os.chdir(toc_root)
    ex.run(["project", "select-models", "theory_of_change"])
    for _n in ("Mentor training", "Weekly mentoring sessions", "Students mentored", "School attendance",
               "Grades", "School completion"):
        ex.run(["node", "add", _n])
    for _a, _b in (("Mentor training", "Weekly mentoring sessions"),
                   ("Weekly mentoring sessions", "Students mentored"),
                   ("Students mentored", "School attendance"),
                   ("School attendance", "Grades"),
                   ("Grades", "School completion"),
                   ("Students mentored", "School completion")):
        ex.run(["edge", "add", _a, _b])
    ex.note("Before levels are set, the check names what's missing.")
    ex.run(["toc", "analyse", "--no-record"])
    for _n, _lvl in (("Mentor training", "input"), ("Weekly mentoring sessions", "activity"),
                     ("Students mentored", "output"), ("School attendance", "short_term_outcome"),
                     ("Grades", "long_term_outcome"), ("School completion", "impact")):
        ex.run(["toc", "level", _n, _lvl])
    ex.note("The impact is the outcome of interest, so there is no separate outcome role; asking for one says so.")
    ex.run(["view", "role", "theory_of_change", "School completion", "outcome"], expect_fail=True)
    ex.run(["toc", "levels"])
    ex.note("Say why each step should happen. An assumption can name its link as \"From -> To\".")
    ex.run(["assumption", "add", "Students who feel someone expects them at school turn up more often.",
            "--target", "Students mentored -> School attendance"])
    ex.run(["assumption", "add", "Better grades keep students enrolled through the final years.",
            "--target", "Grades -> School completion"])
    ex.note("Cite and check a source for one step, and cite (without checking) another.")
    ex.run(["ref", "add", "lee2020", "--title", "Mentoring and school attendance (illustrative)",
            "--year", "2020"])
    ex.run(["evidence", "add", "Students mentored -> School attendance", "description", "lee2020"])
    ex.run(["evidence", "check", "Students mentored -> School attendance", "description", "lee2020",
            "supports", "--rationale", "Mentored youth showed better school attendance."])
    ex.run(["evidence", "add", "Grades -> School completion", "description", "lee2020"])
    ex.note("Now every pathway is laid out with its weakest link. `Students mentored -> School completion` "
            "skips two levels, so it is flagged as a leap. The result is recorded for the report.")
    ex.run(["toc", "analyse"])
    ex.run(["--json", "toc", "levels"])
    ex.note("Two of the graph analyses run inside a theory of change, on the links its check reads: what leads "
            "to the impact (the chain read backwards), and the routes between two factors. The others don't: "
            "a results chain runs one way and its links carry no sign.")
    ex.run(["analyse", "drivers", "School completion"])
    ex.run(["analyse", "paths", "Weekly mentoring sessions", "School completion"])
    ex.run(["analyse", "propagate", "Weekly mentoring sessions"], expect_fail=True)
    ex.note("The interpretation's claims come from the same check: which pathways hold, and which links to "
            "test first.")
    ex.run(["interpret", "initialise"])
    ex.run(["interpret", "show", "implications", "--model-type", "theory_of_change"])
    ex.note("Process tracing weighs how far the evidence supports each link. Set a prior where you have one "
            "(0.5 otherwise), then add tests: evidence you'd expect if the link holds, with how likely you'd "
            "find it if it holds (--if-true) and if it doesn't (--if-false). The two numbers give the test's type.")
    ex.run(["toc", "prior", "Students mentored -> School attendance", "0.6", "--source", "lee2020",
            "--notes", "Prior evaluations of school mentoring mostly find small attendance gains."])
    ex.run(["toc", "test", "Students mentored -> School attendance", "attendance up in mentored cohort",
            "--if-true", "0.9", "--if-false", "0.5", "--found",
            "--description", "Registers show mentored students attending more than before."])
    ex.run(["toc", "test", "Students mentored -> School attendance", "students credit their mentor",
            "--if-true", "0.4", "--if-false", "0.05",
            "--description", "In exit interviews, students say unprompted that their mentor got them to school."])
    ex.run(["toc", "test", "Grades -> School completion", "completion rises with grades in the cohort",
            "--if-true", "0.85", "--if-false", "0.4", "--not-found"])
    ex.run(["toc", "test", "Grades -> School completion", "teachers expect it",
            "--if-true", "0.6", "--if-false", "0.5"])
    ex.note("A test that couldn't tell the link from its absence is better removed than run.")
    ex.run(["toc", "remove-test", "Grades -> School completion", "teachers expect it"])
    ex.run(["toc", "tests"])
    ex.note("A hoop test passed helps a little; a hoop test failed sinks the link. The trace gives each link "
            "its posterior and each pathway its confidence, and ranks the tests still to run — here the "
            "smoking gun (exit interviews) would move its link most.")
    ex.run(["toc", "trace"])
    ex.note("The interpretation's claims pick the trace up: pathway confidence in the answer, each tested "
            "link in the confidence assessment, and the test to run next in the open questions.")
    ex.run(["interpret", "refresh-claims"])
    ex.run(["interpret", "show", "open_questions", "--model-type", "theory_of_change"])
    ex.note("With data, estimate the impact itself. Here, monthly attendance from the school's registers "
            "(synthetic), with mentoring starting in January 2024: an interrupted time series compares what "
            "happened with the pre-mentoring trend carried forward.")
    import numpy as _np
    import pandas as _pd

    _rng = _np.random.default_rng(12)
    _k = _np.arange(36)
    _att = 82 + 0.05 * _k + 2.5 * (_k >= 24) + 0.15 * _np.where(_k >= 24, _k - 24, 0) + _rng.normal(0, 0.6, 36)
    _months = _pd.date_range("2022-01-01", periods=36, freq="MS").strftime("%Y-%m-%d")
    _registers = Path(tempfile.gettempdir()) / "latris_demo_attendance.csv"
    _pd.DataFrame({"month": _months, "attendance_pct": _att.round(2)}).to_csv(_registers, index=False)
    ex.run(["data", "add", str(_registers), "--name", "registers", "--description",
            "Monthly attendance (synthetic)."])
    ex.run(["toc", "impact", "School attendance", "--dataset", "registers", "--time", "month",
            "--at", "2024-01-01", "--column", "attendance_pct"])
    ex.note("When the outcome is a count, model it as one (Bernal, Cummins & Gasparrini 2017). Here, unauthorised "
            "absences each month (synthetic; the other side of attendance, so a fall is good), with pupils on roll as the offset so the outcome is a rate, a step "
            "at the start decided in advance, and two seasonal sine-cosine pairs for the school year. "
            "Quasi-Poisson allows for counts that vary more than Poisson counts do; the effect is a rate ratio.")
    _roll = 640 + 2 * _k + _rng.normal(0, 4, 36)
    _rate = _np.exp(_np.log(0.09) + 0.004 * _k + _np.log(0.8) * (_k >= 24) + 0.25 * _np.cos(2 * _np.pi * _k / 12))
    _absences = Path(tempfile.gettempdir()) / "latris_demo_absences.csv"
    _pd.DataFrame({"month": _months, "absences": _rng.poisson(_rate * _roll), "on_roll": _roll.round()}).to_csv(
        _absences, index=False)
    ex.run(["data", "add", str(_absences), "--name", "absences", "--description",
            "Monthly unauthorised absences and pupils on roll (synthetic)."])
    ex.run(["toc", "impact", "School attendance", "--dataset", "absences", "--time", "month", "--at", "2024-01-01",
            "--column", "absences", "--family", "quasi_poisson", "--offset", "on_roll", "--impact-model", "level",
            "--seasons", "2", "--period", "12"])
    ex.note("With a comparison group the design is difference-in-differences. Two schools, one mentored, "
            "observed for three years before and after: the estimate comes with cautions — two groups are too "
            "few to cluster the errors, and the pre-period trends are checked for divergence.")
    _rows = []
    for _school, _treated in (("Northfield", True), ("Southgate", False)):
        for _year in range(2018, 2024):
            _y = 85 + (2 if _treated else 0) + 0.4 * (_year - 2018) + (3 if _treated and _year >= 2021 else 0)
            _rows.append({"school": _school, "year": _year, "attendance_pct": round(_y + _rng.normal(0, 0.4), 2)})
    _schools = Path(tempfile.gettempdir()) / "latris_demo_schools.csv"
    _pd.DataFrame(_rows).to_csv(_schools, index=False)
    ex.run(["data", "add", str(_schools), "--name", "schools", "--description",
            "Yearly attendance in two schools (synthetic)."])
    ex.run(["toc", "impact", "School attendance", "--dataset", "schools", "--time", "year", "--at", "2021",
            "--group", "school", "--treated", "Northfield", "--column", "attendance_pct"])
    os.chdir(ex.root)

    # ── 11c. Fault Tree ───────────────────────────────────────────────
    ex.section(
        "Fault Tree",
        "A fault tree breaks one undesired top event down through gates to the basic events that cause it. "
        "Each event gets a type; each input links to the event it feeds; each top or intermediate event has "
        "a gate (and, or, or vote k-of-n). Here both pumps draw on the same power supply, so one event feeds "
        "two gates. Shown on a third, small project.",
    )
    ft_root = ex.root.parent / "cooling"
    ex.run(["init", str(ft_root), "--question", "How likely is a loss of cooling, and what drives it?"])
    os.chdir(ft_root)
    ex.run(["project", "select-models", "fault_tree"])
    _ft_events = {
        "Loss of cooling": "top_event", "Both pumps fail": "intermediate_event",
        "Pump A fails": "intermediate_event", "Pump B fails": "intermediate_event",
        "Power lost": "intermediate_event", "Pump A mechanical failure": "basic_event",
        "Pump B mechanical failure": "basic_event", "Supply 1 fails": "basic_event",
        "Supply 2 fails": "basic_event", "Supply 3 fails": "basic_event", "Control fault": "undeveloped_event",
    }
    for _n in _ft_events:
        ex.run(["node", "add", _n, "--kind", "event"])
    for _a, _b in (("Both pumps fail", "Loss of cooling"), ("Control fault", "Loss of cooling"),
                   ("Pump A fails", "Both pumps fail"), ("Pump B fails", "Both pumps fail"),
                   ("Pump A mechanical failure", "Pump A fails"), ("Power lost", "Pump A fails"),
                   ("Pump B mechanical failure", "Pump B fails"), ("Power lost", "Pump B fails"),
                   ("Supply 1 fails", "Power lost"), ("Supply 2 fails", "Power lost"),
                   ("Supply 3 fails", "Power lost")):
        ex.run(["edge", "add", _a, _b, "--kind", "logical"])
    ex.note("Nothing has a fault-tree type yet; the check says what's missing and exits 1.")
    ex.run(["check", "structure", "--type", "fault_tree"], expect_fail=True)
    for _n, _t in _ft_events.items():
        ex.run(["ft", "event", _n, _t])
    ex.run(["ft", "gate", "Loss of cooling", "or"])
    ex.run(["ft", "gate", "Both pumps fail", "and"])
    ex.run(["ft", "gate", "Pump A fails", "or"])
    ex.run(["ft", "gate", "Pump B fails", "or"])
    ex.run(["ft", "gate", "Power lost", "vote", "--k", "2"])
    ex.run(["check", "structure", "--type", "fault_tree"])
    ex.run(["ft", "show"])
    ex.note("Before any probabilities, the cut sets already answer the qualitative question. Power lost "
            "feeds both pumps, so two supplies failing defeats the redundant pumps.")
    ex.run(["ft", "analyse", "--no-record"])
    ex.note("Probabilities carry where they came from. Only one has been checked by a person.")
    ex.run(["ref", "add", "pumpdata", "--title", "Pump reliability data (illustrative)", "--year", "2015"])
    ex.run(["ft", "probability", "Pump A mechanical failure", "0.02", "--source", "pumpdata",
            "--origin", "data-derived", "--checked", "--notes", "per year of operation"])
    ex.run(["ft", "probability", "Pump B mechanical failure", "0.02", "--source", "pumpdata",
            "--origin", "data-derived"])
    for _n in ("Supply 1 fails", "Supply 2 fails", "Supply 3 fails"):
        ex.run(["ft", "probability", _n, "0.01", "--origin", "human-elicited",
                "--notes", "site engineer's estimate"])
    ex.run(["ft", "probability", "Control fault", "0.0005", "--origin", "ai-proposed"])
    ex.note("Now the analysis adds the exact top-event probability and each event's importance. The control "
            "fault, a single point of failure whose value an AI proposed and nobody has checked, carries the "
            "largest share: the first number to verify.")
    ex.run(["ft", "analyse"])
    ex.note("Worded for someone who has to decide something, the same result gives the top event's chance as a "
            "count with its percentage and a word, the likeliest ways it happens and each event's share of that "
            "chance (`results show --reader`; the bow-tie's and the event tree's results read the same way, "
            "their frequencies as counts over a round number of years).")
    from latris.operations import analysis_results as _ar_ft

    _ft_run = next(run for run, _hidden, _stale in _ar_ft.list_results(root=ft_root)
                   if run.result_kind == "ft-analysis")
    ex.run(["results", "show", _ft_run.id, "--reader"])
    ex.note("How sure is that probability? Give the uncertain values a range. Risk assessments usually state a "
            "lognormal by its median and error factor (95th percentile ÷ median): the AI-proposed control fault "
            "is known only to within a factor of ten.")
    ex.run(["range", "set", "--type", "fault_tree", "Control fault", "--median", "0.0005", "--error-factor", "10",
            "--rationale", "AI-proposed point value; no data yet"])
    ex.run(["range", "set", "--type", "fault_tree",
            "Pump A mechanical failure", "--median", "0.02", "--error-factor", "3",
            "--source", "pumpdata", "--rationale", "generic pump data, site not specific"])
    ex.run(["range", "set", "--type", "fault_tree",
            "Pump B mechanical failure", "--median", "0.02", "--error-factor", "3",
            "--source", "pumpdata", "--rationale", "generic pump data, site not specific"])
    ex.note("The Monte Carlo reruns the exact calculation for each sample. The mean sits above the point "
            "estimate — skewed ranges pull it up — and the control fault's wide range drives most of the spread. "
            "The supplies have no range, so they are held fixed and listed.")
    ex.run(["analyse", "uncertainty", "--type", "fault_tree", "--runs", "5000"])
    ex.note("Asked as a chance: `--threshold` gives the share of the runs in which a result meets a stated "
            "value, with its Monte Carlo standard error. It works the same way for a bow-tie, an event tree and "
            "an equation model's outputs.")
    ex.run(["analyse", "uncertainty", "--type", "fault_tree", "--runs", "5000",
            "--threshold", "Loss of cooling < 1e-3"])
    ex.note("A quantified fault tree can be called like any model with a contract (see Contract and Predict "
            "below): the basic events' probabilities go in, the top event's probability comes out. A "
            "probability above 1 is impossible, so it is refused rather than reported as an extrapolation.")
    ex.run(["contract", "init", "fault_tree"])
    ex.run(["predict", "--set", "control_fault=0.005"])
    ex.run(["predict", "--set", "control_fault=1.5"], expect_fail=True)
    ex.run(["interpret", "initialise"])
    ex.note("Draft every section's prose in one go (an AI call per section; each is marked as AI-written "
            "until a person edits it).")
    ex.run(["interpret", "generate-all"])
    ex.run(["interpret", "show", "sensitivity", "--model-type", "fault_tree"])
    os.chdir(ex.root)

    # ── 11d. Bow-tie ──────────────────────────────────────────────────
    ex.section(
        "Bow-Tie",
        "A bow-tie centres on one top event — the moment control of a hazard is lost. Threats on the left "
        "lead to it through prevention barriers; consequences on the right follow it through mitigation "
        "barriers; an escalation factor degrades a barrier. Each factor gets its element and the lines are "
        "ordinary links. Shown on a fourth, small project.",
    )
    bt_root = ex.root.parent / "gas"
    ex.run(["init", str(bt_root), "--question", "How well protected are we against a loss of containment?"])
    os.chdir(bt_root)
    ex.run(["project", "select-models", "bow_tie"])
    _bt = {
        "Flammable gas under pressure": "hazard", "Loss of containment": "top_event",
        "Corrosion": "threat", "Overpressure": "threat", "Impact damage": "threat",
        "Inspection programme": "barrier", "Corrosion inhibitor": "barrier", "Pressure relief valve": "barrier",
        "Gas detection": "barrier", "Emergency shutdown": "barrier", "Bypass permit": "barrier",
        "Fire": "consequence", "Toxic exposure": "consequence",
        "Detector bypassed for maintenance": "escalation_factor", "Relief valve not tested": "escalation_factor",
    }
    for _n in _bt:
        ex.run(["node", "add", _n])
    for _a, _b in (("Flammable gas under pressure", "Loss of containment"),
                   ("Corrosion", "Inspection programme"), ("Inspection programme", "Corrosion inhibitor"),
                   ("Corrosion inhibitor", "Loss of containment"),
                   ("Overpressure", "Pressure relief valve"), ("Pressure relief valve", "Loss of containment"),
                   ("Impact damage", "Loss of containment"),
                   ("Loss of containment", "Gas detection"), ("Gas detection", "Emergency shutdown"),
                   ("Emergency shutdown", "Fire"), ("Gas detection", "Toxic exposure"),
                   ("Detector bypassed for maintenance", "Bypass permit"), ("Bypass permit", "Gas detection"),
                   ("Relief valve not tested", "Pressure relief valve")):
        ex.run(["edge", "add", _a, _b])
    ex.run(["check", "structure", "--type", "bow_tie"], expect_fail=True)
    for _n, _el in _bt.items():
        ex.run(["bowtie", "element", _n, _el])
    ex.run(["check", "structure", "--type", "bow_tie"])
    ex.note("Barriers carry their CCPS type, status and owner. The corrosion inhibitor is degraded, so it no "
            "longer counts as an effective barrier, and once there are numbers it gets no credit in the "
            "frequencies either.")
    for _n, _ty, _own in (("Inspection programme", "human", "Integrity engineer"),
                          ("Corrosion inhibitor", "passive_hardware", "Chemicals supervisor"),
                          ("Pressure relief valve", "passive_hardware", "Maintenance lead"),
                          ("Gas detection", "active_hardware", "Instrument technician"),
                          ("Emergency shutdown", "active_hardware_human", None),
                          ("Bypass permit", "human", "Shift supervisor")):
        ex.run(["bowtie", "barrier", _n, "--type", _ty] + (["--owner", _own] if _own else []))
    ex.run(["bowtie", "barrier", "Corrosion inhibitor", "--status", "degraded",
            "--notes", "Dosing pump out of service since March"])
    ex.run(["bowtie", "show"])
    ex.note("Before any numbers, the analysis already points at the thin places: a threat with no barrier, "
            "lines resting on one, a barrier shared by both consequences, an escalation factor with no control, "
            "and a barrier nobody owns.")
    ex.run(["bowtie", "analyse", "--no-record"])
    ex.note("With threat frequencies and barrier failure probabilities (each with its source), the analysis "
            "adds a layer-of-protection estimate and how much each barrier buys.")
    for _n, _f in (("Corrosion", "0.1"), ("Overpressure", "0.5"), ("Impact damage", "0.01")):
        ex.run(["bowtie", "frequency", _n, _f, "--source", "site-incident-log", "--origin", "data-derived"])
    for _n, _pfd in (("Inspection programme", "0.1"), ("Corrosion inhibitor", "0.5"),
                     ("Pressure relief valve", "0.01"), ("Gas detection", "0.1"), ("Emergency shutdown", "0.05"),
                     ("Bypass permit", "0.5")):
        ex.run(["bowtie", "barrier", _n, "--pfd", _pfd, "--source", "lopa-generic-values"])
    ex.run(["bowtie", "barrier", "Pressure relief valve", "--checked"])
    ex.note("A consequence can carry the frequency it must stay below. The analysis then says whether the target "
            "is met and, if not, the failure probability one more independent layer would need; it also gives "
            "each threat's own contribution and the frequencies with no credit for the prevention barriers.")
    ex.run(["bowtie", "target", "Fire", "1e-5", "--source", "site-risk-criteria"])
    ex.run(["bowtie", "analyse"])
    ex.note("Generic LOPA values are order-of-magnitude: give the barriers and threats ranges and see how wide the "
            "frequencies really are. The relief valve sits on one line but carries the overpressure threat alone.")
    ex.run(["range", "set", "--type", "bow_tie", "Pressure relief valve", "--median", "0.01", "--error-factor", "10",
            "--rationale", "generic LOPA value; site test records not reviewed"])
    ex.run(["range", "set", "--type", "bow_tie",
            "Overpressure", "triangular", "--min", "0.2", "--mode", "0.5", "--max", "1",
            "--source", "site-incident-log", "--checked"])
    ex.run(["range", "set", "--type", "bow_tie", "Gas detection", "--median", "0.1", "--error-factor", "3"])
    ex.run(["analyse", "uncertainty", "--type", "bow_tie", "--runs", "5000"])
    ex.note("Called through a contract, the bow-tie answers 'what if?' directly. A barrier holds two inputs "
            "(its failure probability and its status), so the status is named by its cell: here, what if gas "
            "detection is out?")
    ex.run(["contract", "init", "bow_tie"])
    ex.run(["contract", "input", "bow_tie", "Gas detection", "--cell", "bow_tie:status", "--name",
            "gas_detection_status"])
    ex.run(["predict", "--set", "gas_detection_status=not_in_place"])
    ex.run(["interpret", "initialise"])
    ex.run(["interpret", "show", "implications", "--model-type", "bow_tie"])

    # ── 11e. Event tree (same project: what happens after the top event) ──
    ex.section(
        "Event Tree",
        "An event tree follows one initiating event forward through yes/no headings to end states. Here it "
        "takes the bow-tie's top event and asks, in order: is the gas detected, does isolation succeed, does it "
        "ignite? A branch need not ask every heading. The tree is stored as its sequences, not as links, "
        "because one heading is asked on many branches.",
    )
    for _n in ("Isolation succeeds", "Ignition", "Contained release", "Jet fire", "Gas cloud dispersed"):
        ex.run(["node", "add", _n])
    ex.run(["node", "add", "Gas detected"])
    for _n, _el in (("Loss of containment", "initiating_event"), ("Gas detected", "functional_event"),
                    ("Isolation succeeds", "functional_event"), ("Ignition", "functional_event"),
                    ("Contained release", "end_state"), ("Jet fire", "end_state"),
                    ("Gas cloud dispersed", "end_state")):
        ex.run(["et", "element", _n, _el])
    ex.run(["et", "order", "Gas detected", "Isolation succeeds", "Ignition"])
    ex.run(["et", "sequence", "Contained release", "Gas detected=yes", "Isolation succeeds=yes"])
    ex.run(["et", "sequence", "Jet fire", "Gas detected=yes", "Isolation succeeds=no", "Ignition=yes"])
    ex.run(["et", "sequence", "Gas cloud dispersed", "Gas detected=yes", "Isolation succeeds=no", "Ignition=no"])
    ex.run(["et", "sequence", "Jet fire", "Gas detected=no", "Ignition=yes"])
    ex.note("One branch is missing; the check names it and exits 1.")
    ex.run(["check", "structure", "--type", "event_tree"], expect_fail=True)
    ex.note("A sequence entered by mistake is removed by its answers.")
    ex.run(["et", "sequence", "Contained release", "Gas detected=no", "Ignition=no"])
    ex.run(["et", "remove-sequence", "Gas detected=no", "Ignition=no"])
    ex.run(["et", "sequence", "Gas cloud dispersed", "Gas detected=no", "Ignition=no"])
    ex.run(["check", "structure", "--type", "event_tree"])
    ex.run(["et", "show"])
    ex.note("Branch probabilities carry their source. An undetected release grows larger, so ignition is likelier "
            "on that branch: a conditional value. The initiating frequency cites the bow-tie analysis above.")
    ex.run(["et", "probability", "Gas detected", "0.9", "--source", "lopa-generic-values", "--checked"])
    ex.run(["et", "probability", "Isolation succeeds", "0.95", "--source", "lopa-generic-values"])
    ex.run(["et", "probability", "Ignition", "0.1", "--origin", "human-elicited"])
    ex.run(["et", "probability", "Ignition", "0.3", "--given", "Gas detected=no", "--origin", "human-elicited"])
    ex.run(["et", "frequency", "Loss of containment", "0.02", "--source", "bow-tie analysis",
            "--origin", "data-derived"])
    ex.run(["et", "analyse"])
    ex.note("Uncertainty on a conditional branch and on the initiating frequency; the Monte Carlo headlines the "
            "jet fire.")
    ex.run(["range", "set", "--type", "event_tree",
            "Ignition", "beta", "--alpha", "3", "--beta", "7", "--given", "Gas detected=no",
            "--rationale", "elicited: 'about 30%, could be 10–60%'"])
    ex.run(["range", "set", "--type", "event_tree", "Loss of containment", "--median", "0.02", "--error-factor", "5"])
    ex.run(["analyse", "uncertainty", "--type", "event_tree", "--runs", "5000", "--target", "Jet fire"])
    ex.note("Each branch probability is an input of its own: ignition has one value after detection and "
            "another when the gas goes undetected. The project now has two contracts, so say which to run.")
    ex.run(["contract", "init", "event_tree"])
    ex.run(["contract", "available", "event_tree"])
    ex.run(["predict", "-m", "event_tree", "--set", "p_ignition_yes_gas_detected_no=0.6"])
    ex.note("The project now uses both views of the same event; selecting both gives each its interpretation.")
    ex.run(["project", "select-models", "bow_tie", "event_tree"])
    ex.run(["interpret", "initialise"])
    ex.run(["interpret", "show", "answer_to_question", "--model-type", "event_tree"])

    # ── 11f. Effect estimation on a DAG ───────────────────────────────
    ex.section(
        "Effect Estimation",
        "A DAG says what must be adjusted for; with a dataset, Latris estimates how big the effect is. Here a "
        "survey (synthetic, generated so the true effect of an hour of exercise on the heart-health score is "
        "+2.0) is confounded by age: older people exercise less and score lower. Shown on a fifth, small "
        "project.",
    )
    import numpy as _np
    import pandas as _pd

    est_root = ex.root.parent / "heart"
    ex.run(["init", str(est_root), "--question", "How much does exercise improve heart health?"])
    os.chdir(est_root)
    ex.run(["project", "select-models", "dag"])
    for _n in ("Age", "Exercise", "Heart health"):
        ex.run(["node", "add", _n, "--kind", "variable"])
    for _a, _b in (("Age", "Exercise"), ("Age", "Heart health"), ("Exercise", "Heart health")):
        ex.run(["edge", "add", _a, _b])
    _rng = _np.random.default_rng(7)
    _age = _rng.uniform(20, 80, 1000)
    _ex = 10 - 0.1 * _age + _rng.normal(0, 1, 1000)
    _heart = 50 + 2.0 * _ex - 0.5 * _age + _rng.normal(0, 2, 1000)
    _grip = 60 - 0.3 * _age + _rng.normal(0, 4, 1000)  # follows age and nothing else
    _survey = Path(_tempfile.gettempdir()) / "latris_demo_survey.csv"
    _pd.DataFrame({"Age": _age.round(1), "exercise_hours": _ex.round(2), "Heart health": _heart.round(1),
                   "Grip strength": _grip.round(1)}).to_csv(_survey, index=False)
    ex.note("Registering a dataset puts its bytes in the project's data store, outside git, named by their "
            "fingerprint; what is committed is its registration: the fingerprint, the size, when and from where "
            "it was retrieved, and its columns. Git never holds the data.")
    ex.run(["data", "add", str(_survey), "--name", "survey", "--description", "Synthetic health survey.",
            "--location", "https://example.org/health-survey.csv"])
    ex.run(["data", "show", "survey"])
    ex.note("The same bytes again change nothing.")
    ex.run(["data", "add", str(_survey), "--name", "survey"])
    ex.run(["data", "add", str(_survey), "--name", "survey-copy"])
    ex.note("Changed bytes under a name already registered are a new version of that dataset: a new "
            "fingerprint, with the earlier one kept in its history.")
    _survey_cut = Path(_tempfile.gettempdir()) / "latris_demo_survey_cut.csv"
    _survey_cut.write_text("\n".join(_survey.read_text(encoding="utf-8").splitlines()[:501]) + "\n",
                           encoding="utf-8", newline="")
    ex.run(["data", "add", str(_survey_cut), "--name", "survey-copy"])
    ex.note("Registered by mistake: the copy is removed (its bytes stay in the store, where a recorded run may "
            "have read them).")
    ex.run(["data", "remove", "survey-copy"])
    ex.run(["data", "list"])
    ex.note("The data store: each object named by the fingerprint of its content, in a folder the project's "
            ".gitignore leaves out. These say what it holds and re-hash every object against its name.")
    ex.run(["data", "store", "status"])
    ex.run(["data", "store", "verify"])
    ex.note("With data outside git, a project cloned elsewhere has its files and none of its data, so the store "
            "has a remote: a folder, or a URL a filesystem library reaches. Its name is committed with the "
            "project. Push copies to it every object the current commit refers to that it lacks; pull fetches the ones "
            "missing here. Each object is checked against its fingerprint as it arrives, and one that fails is "
            "refused and never kept. So far the commit refers to the survey's bytes (its registration names "
            "them, the removed copy's no longer counts); after the recipes below, their outputs too.")
    ex.run(["data", "remote", "set", "../clean-air-data"])
    ex.run(["data", "remote", "show"])
    ex.run(["data", "push"])
    ex.run(["data", "pull"])
    ex.note("The remote is a place, never a credential: a URL that carries a key is refused, and what was "
            "typed isn't repeated.")
    ex.run(["data", "remote", "set", "s3://access-key:secret-key@clean-air/data"], expect_fail=True)
    ex.note("A recipe prepares data with steps of the project's own code. A step is a plain Python function "
            "under data/steps/: its ordinary parameters are data (a dataset, or another step's output) and its "
            "keyword-only parameters are settings. Here four steps over the survey: put each person in an age "
            "band, average each band, set each person against their band (a branch and a join), and keep the "
            "oldest bands' heart health. This one is written through the library, all at once; further on, "
            "one is built by command, a step at a time.")
    _steps_dir = est_root / "data" / "steps"
    _steps_dir.mkdir(parents=True, exist_ok=True)
    (_steps_dir / "survey.py").write_text(
        '"""Steps for the health survey. Plain functions: nothing here needs Latris."""\n'
        "import pyarrow.dataset as ds\n\n\n"
        "def banded(table, *, width=10):\n"
        '    """Each person\'s age band: the lower edge of a band `width` years wide."""\n'
        '    table["age_band"] = (table["Age"] // width * width).astype("int64")\n'
        "    return table\n\n\n"
        "def band_means(table, *, column):\n"
        '    """The mean of `column` in each age band, to one decimal place."""\n'
        '    return table.groupby("age_band")[column].mean().round(1).to_frame("band_mean")\n\n\n'
        "def against_band(table, means, *, column):\n"
        '    """Each person\'s `column` less the mean of their age band."""\n'
        '    out = table.merge(means, on="age_band", how="left")\n'
        '    out["above_band"] = (out[column] - out["band_mean"]).round(1)\n'
        "    return out\n\n\n"
        "def bands_are_decades(output):\n"
        '    """A check: every age band starts on a decade. Returns the problems it finds, none when it holds."""\n'
        '    odd = sorted(set(output.loc[output["age_band"] % 10 != 0, "age_band"]))\n'
        '    return [f"age bands that don\'t start on a decade: {odd}"] if odd else []\n\n\n'
        "def from_band(table: ds.Dataset, *, lowest, column):\n"
        '    """`column` for the age bands from `lowest` up.\n\n'
        '    The table is handed lazily: only what is asked for is read."""\n'
        '    part = table.to_table(columns=["Age", "age_band", column], filter=ds.field("age_band") >= lowest)\n'
        "    return part.to_pandas()\n",
        encoding="utf-8", newline="")
    from latris.operations import recipes as _recipes
    _recipes.create_recipe("heart-by-age", datasets={"survey": "survey"}, outputs=["means", "relative", "oldest"],
                           root=est_root, steps=[
        {"name": "banded", "run": "steps/survey.py:banded", "inputs": {"table": "survey"}, "params": {"width": 10},
         "rationale": "Decades: wide enough that each band holds over a hundred people.",
         "checks": [{"check": "rows-unchanged"}, {"check": "no-new-missing"}]},
        {"name": "means", "run": "steps/survey.py:band_means", "inputs": {"table": "banded"},
         "params": {"column": "Heart health"}, "key": ["age_band"], "checks": [{"check": "key-unique"}]},
        {"name": "relative", "run": "steps/survey.py:against_band", "inputs": {"table": "banded", "means": "means"},
         "params": {"column": "Heart health"},
         "checks": [{"check": "rows-unchanged", "params": {"against": "table"}},
                    {"check": "no-new-missing", "params": {"against": "table", "columns": ["band_mean"]}},
                    {"run": "steps/survey.py:bands_are_decades"}]},
        {"name": "oldest", "run": "steps/survey.py:from_band", "inputs": {"table": "banded"},
         "params": {"lowest": 60, "column": "Heart health"}, "checks": [{"check": "no-new-missing"}]},
    ])
    ex.run(["data", "recipe", "list"])
    ex.run(["data", "recipe", "show", "heart-by-age"])
    ex.note("Before running, the wiring is held to the functions: every input and setting must name a parameter, "
            "and every parameter without a default must be given. Nothing is run to find out.")
    ex.run(["data", "recipe", "check", "heart-by-age"])
    ex.note("A run hands each step its inputs as tables, stores what it returns in the data store and records "
            "it in data/runs.jsonl: the fingerprint of each input and of the output, the settings, the rows and "
            "each column's statistics. A table's fingerprint is over its names, types and values, so running "
            "again gives the same ones. Each step lists checks, conditions held on every run's output: built-in "
            "ones by name (the join must keep every person and find every band its mean) and one of the "
            "project's own, a function that returns the problems it finds. The record has each check's result, "
            "and what Latris saw the step read beyond what it was handed (nothing, here). The last step asks for "
            "its table lazily, by annotating the input as a pyarrow dataset: it is handed a scan over the stored "
            "table and reads only the columns and rows it keeps. Its record is like any other, its input's "
            "fingerprint is the whole table's, and its check compares with the whole table, counted from the "
            "store.")
    ex.run(["data", "run", "heart-by-age"])
    ex.note("Each record also holds what ran: the step's code (its file and every file of the project it "
            "imports), the environment (Python, the platform, each installed package's version) and a "
            "fingerprint over those, its data and its settings. Run again with nothing changed and every "
            "fingerprint matches its last run, so each stored output is reused and nothing runs; after a "
            "change only the steps it touches run. --fresh runs every step regardless.")
    ex.run(["data", "run", "heart-by-age", "--output", "means"])
    ex.run(["data", "run", "heart-by-age", "--output", "means", "--fresh"])
    ex.note("A table that is already a Parquet file is registered as it is: the file is kept in the store "
            "unchanged, with the column types it has, and no copy is made, because a step that asks for it "
            "lazily can read the file in part itself. Its columns come from the file's schema and its rows "
            "from its metadata. It has to be one file holding one table: a nested column and a folder of "
            "Parquet parts are refused, with the reason.")
    _survey_parquet = Path(_tempfile.gettempdir()) / "latris_demo_survey.parquet"
    _pd.read_csv(_survey).to_parquet(_survey_parquet, index=False)
    ex.run(["data", "add", str(_survey_parquet), "--name", "survey-parquet", "--description",
            "The same survey, as a Parquet file."])
    ex.run(["data", "show", "survey-parquet"])
    _survey_parts = Path(_tempfile.gettempdir()) / "latris_demo_survey_parts.parquet"
    _survey_parts.mkdir(exist_ok=True)
    _pd.read_csv(_survey).to_parquet(_survey_parts / "part-0.parquet", index=False)
    ex.run(["data", "add", str(_survey_parts), "--name", "survey-parts"], expect_fail=True)
    ex.note("A check that fails marks the step's output as failed: the run stops there, and the steps after it "
            "don't run. Here the survey is held to ages it doesn't keep to.")
    _recipes.create_recipe("under-forties", datasets={"survey": "survey"}, outputs=["means"], root=est_root, steps=[
        {"name": "banded", "run": "steps/survey.py:banded", "inputs": {"table": "survey"},
         "checks": [{"check": "in-range", "params": {"column": "Age", "minimum": 18, "maximum": 39}}]},
        {"name": "means", "run": "steps/survey.py:band_means", "inputs": {"table": "banded"},
         "params": {"column": "Heart health"}},
    ])
    ex.run(["data", "run", "under-forties"], expect_fail=True)
    ex.note("A step reads only what it is handed: its data comes in at the top of the recipe, under datasets:, "
            "and reaches it as an input. Here a step reaches for a file of targets itself. While a step's "
            "function runs, Latris stops it if it opens a file to read, connects to the network or starts a "
            "process, and says what to do instead; there is no way to allow it.")
    _targets = Path(_tempfile.gettempdir()) / "latris_demo_targets.csv"
    _targets.write_text("age_band,target\n20,70\n", encoding="utf-8")
    (_steps_dir / "targets.py").write_text(
        '"""A step that reaches for data it wasn\'t handed."""\n\n'
        "import pandas as pd\n\n\n"
        "def against_targets(table, *, targets):\n"
        '    """Each band\'s mean set against a target read from a file: not how a step gets its data."""\n'
        '    return table.merge(pd.read_csv(targets), on="age_band", how="left")\n',
        encoding="utf-8", newline="")
    _recipes.create_recipe("against-targets", datasets={"survey": "survey"}, outputs=["targeted"], root=est_root,
                           steps=[
        {"name": "banded", "run": "steps/survey.py:banded", "inputs": {"table": "survey"}},
        {"name": "means", "run": "steps/survey.py:band_means", "inputs": {"table": "banded"},
         "params": {"column": "Heart health"}},
        {"name": "targeted", "run": "steps/targets.py:against_targets", "inputs": {"table": "means"},
         "params": {"targets": str(_targets)}},
    ])
    ex.run(["data", "run", "against-targets"], expect_fail=True)
    ex.note("The tables are now objects in the store, outside git; the records are committed.")
    ex.run(["data", "store", "verify"])
    ex.note("Each committed run record names the object its step's output is stored as, so the project now "
            "needs those objects as well as the dataset's bytes: status lists them, and push copies them to the remote, where a clone pulls "
            "them from. A step that failed stored nothing and needs nothing.")
    ex.run(["data", "store", "status"])
    ex.run(["data", "push"])
    ex.note("A machine with little disk needn't hold every table. LATRIS_STORE_LIMIT, set on the machine and "
            "never in the project, is the size its store is kept under: a run removes the objects used "
            "longest ago, and only ones the remote holds (it reads and checks the remote's copy first), so "
            "nothing is removed that couldn't be fetched again. Status shows the limit beside what the store holds.")
    os.environ["LATRIS_STORE_LIMIT"] = "1KB"
    try:
        ex.run(["data", "store", "status"])
        ex.note("Every step of this run is reused and its tables are here; the run ends by making room.")
        ex.run(["data", "run", "heart-by-age"])
        ex.run(["data", "store", "status"])
        ex.note("A run gets the tables it needs when it needs them. Here two steps are reused and the "
                "third runs (and is stopped again, as above). Their tables were removed, and so were the dataset's bytes, so the run fetches "
                "each from the remote, checked against its fingerprint as it arrives, and says so. A table "
                "is kept while a step reads it, though it alone is over this small limit.")
        ex.run(["data", "run", "against-targets"], expect_fail=True)
        ex.run(["data", "store", "status"])
    finally:
        del os.environ["LATRIS_STORE_LIMIT"]
    ex.note("With no limit set nothing is ever removed, and pull brings back everything the commit refers to.")
    ex.run(["data", "pull"])
    ex.note("What did a step do? A view answers from the run's record and the stored tables, running nothing. "
            "It always shows the output: rows, each column's statistics over every row, and a few rows, labelled "
            "as a sample, and how each check the step lists came out on that run. This step has no key, so "
            "nothing says which row of its input is which row of its output: the two are side by side, and it "
            "isn't called a change.")
    ex.run(["data", "view", "heart-by-age", "banded", "--sample", "3"])
    ex.note("A step with a key (the columns that identify a row) gets a view of what it changed. Here a second "
            "recipe rounds each band's mean to a whole number, keyed by age band: the view counts the rows "
            "added and removed and the cells changed, gives each column's statistics before and after, and "
            "lists the largest changes with their keys. Those are worked out over the whole table, never the "
            "sample.")
    (_steps_dir / "rounding.py").write_text(
        '"""A step that rounds. A plain function: nothing here needs Latris."""\n\n\n'
        "def whole(table, *, column):\n"
        '    """`column` rounded to a whole number."""\n'
        "    table[column] = table[column].round(0)\n"
        "    return table\n",
        encoding="utf-8", newline="")
    _recipes.create_recipe("heart-rounded", datasets={"survey": "survey"}, outputs=["rounded"],
                           root=est_root, steps=[
        {"name": "banded", "run": "steps/survey.py:banded", "inputs": {"table": "survey"}, "params": {"width": 10}},
        {"name": "means", "run": "steps/survey.py:band_means", "inputs": {"table": "banded"},
         "params": {"column": "Heart health"}, "key": ["age_band"]},
        {"name": "rounded", "run": "steps/rounding.py:whole", "inputs": {"table": "means"},
         "params": {"column": "band_mean"}, "key": ["age_band"]},
    ])
    ex.run(["data", "run", "heart-rounded"])
    ex.run(["data", "view", "heart-rounded", "rounded"])
    ex.note("`means` has a key too, but its input has many people in each age band, so the key can't match the "
            "input's rows to the output's: side by side again, and the view says why.")
    ex.run(["data", "view", "heart-rounded", "means", "--sample", "2"])
    ex.note("--html writes the same view as one self-contained page, to open in a browser or send to someone; "
            "--json (and the route) gives the same numbers for an app to draw its own way.")
    _step_page = Path(_tempfile.gettempdir()) / "latris_demo_step.html"
    ex.run(["data", "view", "heart-rounded", "rounded", "--listed", "2", "--html", str(_step_page)])
    ex.note("A chart shows what a step made. The kind follows from the columns named: one number gives a "
            "histogram, a category a bar, a time and numbers a line, two numbers a scatter. With --input the step's "
            "input is drawn beside its output on the same bins, in grey. Counts are over every row; the chart says "
            "when a line is thinned or a scatter sampled. --json gives it as a Plotly figure, for an app to draw.")
    ex.run(["data", "chart", "heart-by-age", "banded", "Age", "--input"])
    ex.run(["data", "chart", "heart-by-age", "banded", "age_band", "--kind", "bar"])
    ex.run(["data", "chart", "heart-by-age", "banded", "Age", "Heart health"])
    ex.run(["data", "chart", "heart-rounded", "means", "age_band", "band_mean", "--kind", "line"])
    ex.note("When none of those shows what a step did, the step can have a chart of its own: a function under "
            "data/steps/, written with Plotly, that takes the step's output (and any of its inputs, by name) and "
            "returns a figure. The run draws it after the step, under the same rule on what it may read, and keeps "
            "the figure with a record of its own. Here the band means are drawn as bars. "
            "The step itself is unchanged, so it is reused: only the chart is drawn.")
    (_steps_dir / "band_chart.py").write_text(
        '"""A step\'s own chart: a Plotly figure of the band means."""\n\n'
        "import plotly.graph_objects as go\n\n\n"
        "def bands(output):\n"
        '    """Each band\'s mean heart health, as a bar."""\n'
        '    return go.Figure([go.Bar(x=list(output["age_band"]), y=list(output["band_mean"]))])\n',
        encoding="utf-8", newline="")
    ex.run(["data", "step", "set", "heart-rounded", "means", "--chart", "steps/band_chart.py:bands"])
    ex.run(["data", "run", "heart-rounded"])
    ex.run(["data", "chart", "heart-rounded", "means", "--own"])
    ex.note("The step's view lists its own chart beside its output: whether it was drawn for the run shown, "
            "failed (and why) or not drawn yet, and whether the chart's code is as it was when it drew.")
    ex.run(["data", "view", "heart-rounded", "means", "--sample", "0"])
    ex.note("Editing only the chart draws it again from the stored output, without running the step; an "
            "unchanged step and chart reuse the stored figure. A chart that fails is recorded as failed, and "
            "the step's output still stands. A chart is a way of looking at a step, not part of it: naming, "
            "changing or taking one off (--clear-chart) leaves a review of the step and its sign-offs standing.")
    _chart_file = _steps_dir / "band_chart.py"
    _chart_file.write_text(_chart_file.read_text(encoding="utf-8").replace("go.Bar(", "go.Scatter(mode=\"lines\", "),
                           encoding="utf-8", newline="")
    ex.run(["data", "run", "heart-rounded"])
    ex.run(["data", "run", "heart-rounded"])
    ex.note("A step is a part of the project like a factor or a dataset, named <recipe>/<step>: a decision, an "
            "assumption, a challenge, evidence or a sign-off can be about it. Checking a step is reviewing its "
            "definition (its code, settings, docstring, checks and key), and the review says how it was made: "
            "by reading the code, or by its behaviour, which needs a run of the step as it is now. A change to "
            "any part of the definition clears the review, an edit to the code's file included; a different "
            "environment doesn't, and the block says when the latest run used other versions.")
    ex.run(["decision", "add", "Ages are banded by decade", "--target", "heart-by-age/banded",
            "--rationale", "The survey's own tables report by decade."])
    ex.run(["mature", "review", "heart-by-age/banded", "--how", "behaviour"])
    ex.run(["provenance", "heart-by-age/banded"])
    ex.note("Nobody has to write a recipe's file by hand: it can be built by command, a change at a time, and "
            "each change is checked as `data recipe check` checks a recipe, so wiring that doesn't fit a function "
            "is refused before anything is written. Latris ships starter steps, templates; using one copies its "
            "file into the project, so the project holds every line it runs.")
    ex.run(["data", "template", "list"])
    ex.run(["data", "template", "show", "set_cells"])
    ex.run(["data", "recipe", "new", "heart-corrected"])
    ex.run(["data", "recipe", "add-dataset", "heart-corrected", "survey"])
    ex.run(["data", "step", "add", "heart-corrected", "bands", "--run", "steps/survey.py:banded",
            "--input", "table=survey", "--set", "width=10"])
    ex.run(["data", "step", "add", "heart-corrected", "means", "--run", "steps/survey.py:band_means",
            "--input", "table=bands", "--set", "colum=Heart health"], expect_fail=True)
    ex.note("A misspelt setting names no parameter of the function, so the step is refused and nothing is "
            "written. Spelt right, it goes in.")
    ex.run(["data", "step", "add", "heart-corrected", "means", "--run", "steps/survey.py:band_means",
            "--input", "table=bands", "--set", "column=Heart health", "--key", "age_band"])
    ex.note("A hand edit is a step: correcting a cell is a step with the correction and its reason, so it "
            "survives a refreshed dataset and the report can say what was changed by hand, and why. The "
            "set_cells template finds the row by its key, never its position.")
    ex.run(["data", "step", "add", "heart-corrected", "corrected", "--template", "set_cells",
            "--input", "table=means", "--set", "key=age_band", "--key", "age_band",
            "--set", "edits=[{key: 20, column: band_mean, value: 55.0, rationale: 'An example of a hand "
            "correction: the paper forms for the twenties give 55.0.'}]"])
    ex.run(["data", "recipe", "output", "heart-corrected", "corrected"])
    ex.run(["data", "step", "rename", "heart-corrected", "bands", "banded"])
    ex.note("A step that other steps read can't be taken out until they read something else.")
    ex.run(["data", "step", "remove", "heart-corrected", "means"], expect_fail=True)
    ex.run(["data", "step", "set", "heart-corrected", "banded", "--set", "width=10", "--rationale",
            "Decades, as in heart-by-age."])
    ex.note("Where a step's code came from: a copy of a template, unmodified or edited (with the edit), or the "
            "project's own; and how long the code is.")
    ex.run(["data", "step", "show", "heart-corrected", "corrected"])
    ex.run(["data", "step", "show", "heart-corrected", "means"])
    ex.note("With --json the answer holds the code itself, as a client that shows a step to a person reads it: "
            "`code.text` is the text of the step's file.")
    ex.run(["--json", "data", "step", "show", "against-targets", "targeted"])
    ex.run(["data", "recipe", "check", "heart-corrected"])
    ex.run(["data", "run", "heart-corrected"])
    ex.run(["data", "view", "heart-corrected", "corrected"])
    ex.note("A step is tested as a model is: against a case with a known answer. A test of a step says what "
            "the step is given (a few rows written in the test, a fixture file of the project, or a registered "
            "dataset), what is read from its output (a column's value at a key, or a statistic of the column) "
            "and a criterion. Using the set_cells template brought its own tests with it, as tests of the step "
            "it was added for; nothing has run them yet.")
    ex.run(["test", "list"])
    _two_people = 'table=[{"Age": 39, "Heart health": 60.0}, {"Age": 40, "Heart health": 50.0}]'
    ex.run(["test", "add", "limiting-case", "--step", "heart-by-age/banded", "--input", _two_people,
            "--column", "age_band", "--where", "Age=39", "--equals", "30",
            "--rationale", "A person of 39 is in their thirties: a band is named by its lower edge."])
    ex.run(["test", "add", "monotonic", "--step", "heart-by-age/banded", "--input", _two_people,
            "--column", "age_band", "--statistic", "max", "--across", "table.Age=1..2", "--expect", "increases",
            "--rationale", "Older people are never put in a younger band."])
    ex.note("The kinds that need only an input and an output apply to a step: direction, monotonic, magnitude, "
            "extreme-condition and limiting-case. Another kind is refused, with why.")
    ex.run(["test", "add", "response-size", "--step", "heart-by-age/banded", "--input", _two_people,
            "--column", "age_band", "--max", "2", "--rationale", "Not a kind a step has."], expect_fail=True)
    ex.note("Running the tests runs the step's function on what each test hands it, under the same rule as a "
            "recipe's run (a step that opens a file it wasn't handed is stopped). A step test runs from the "
            "command line only: it runs the project's own code.")
    ex.run(["test", "run"])
    ex.run(["test", "show", _data_tests.load(_ProjectPaths(Path.cwd())).tests[-2].id])
    ex.note("A run stands while the step is as it was: change its code, a setting, a check or its key and its "
            "tests read as not run, until they are run again (`latris test run --stale`).")
    ex.note("A step can be tried before it joins the recipe: a draft runs on its inputs, without changing the "
            "recipe, and answers with what it made and changed and whether its checks held. Nothing of a try is "
            "recorded or committed, and no report shows it. Here, bands five years wide instead of ten, tried "
            "and thrown away.")
    _out = ex.run(["data", "step", "try", "heart-corrected", "banded", "--replace", "banded", "--set", "width=5",
                   "--sample", "3"])
    _draft = re.search(r"draft (draft_\w+)", _out)
    ex.run(["data", "step", "drafts"])
    ex.run(["data", "step", "discard", _draft.group(1) if _draft else "missing"])
    ex.note("And a new step, rounding each band's corrected mean: tried, looked at, and kept as it was tried. A "
            "draft is thrown away if the recipe, a step's code or the data changes before it is kept, so what is "
            "kept is what was seen.")
    _out = ex.run(["data", "step", "try", "heart-corrected", "rounded", "--run", "steps/rounding.py:whole",
                   "--input", "table=corrected", "--set", "column=band_mean", "--key", "age_band",
                   "--sample", "3", "--listed", "3"])
    _draft = re.search(r"draft (draft_\w+)", _out)
    ex.run(["data", "step", "keep", _draft.group(1) if _draft else "missing"])
    ex.note("A step can also be described and the AI asked to write it (mocked here). It uses one of Latris's "
            "templates when one does the job, and otherwise writes a function in data/steps/; Latris reads the code "
            "without running it, holds the step to the recipe check and keeps it as a draft, marked AI-proposed "
            "and pointing at the AI call. Nothing has run it, so it can't be kept until a person has tried it.")
    from latris.ai.proposals import ProposedStep

    MockAdapter.shared().register_default(response_cls=ProposedStep, result=ChatResult(
        parsed=ProposedStep(
            function="from_band",
            code=("def from_band(table, *, lowest=50):\n"
                  "    \"\"\"The age bands from one band upward (50 unless set), the lower ones left out.\"\"\"\n"
                  "    return table[table[\"age_band\"] >= lowest]\n"),
            inputs=["table=rounded"], settings=["lowest=50"], key=["age_band"],
            rationale="Keeps the bands of 50 and over, as asked; age_band holds each band's lower edge."),
        raw="(mock step)", model_id="mock-model"))
    _out = ex.run(["data", "step", "propose", "heart-corrected", "older", "--description",
                   "Keep only the age bands of fifty and over", "--input", "table=rounded"])
    _draft = re.search(r"draft (draft_\w+)", _out)
    ex.run(["data", "step", "keep", _draft.group(1) if _draft else "missing"], expect_fail=True)
    ex.note("Trying it by its ID runs that draft as it is, in place: it gets its run and no second draft is made, "
            "so the step that is kept still says the AI wrote it and which call did (its origin and source), "
            "and the commit says Provenance: ai-proposed.")
    ex.run(["data", "step", "try", _draft.group(1) if _draft else "missing", "--sample", "3", "--listed", "3"])
    ex.run(["data", "step", "drafts"])
    ex.run(["data", "step", "keep", _draft.group(1) if _draft else "missing"])
    ex.note("Gridded data is a kind of dataset too (it needs latris[grid]). A NetCDF file or a Zarr folder is "
            "registered as a grid: Latris reads its variables, dimensions, units, calendar and coordinate system "
            "from the file where it follows the CF conventions, and lists what the file doesn't say rather than "
            "guess it. Here the temperature has no units, so that is said.")
    import xarray as _xr

    _t, _la, _lo = _np.meshgrid(_np.arange(5.0), _np.arange(4.0), _np.arange(6.0), indexing="ij")
    _field = _xr.Dataset(
        {"tas": (("time", "lat", "lon"), (285 + 2 * _np.sin(_t) - 0.1 * _la ** 2 + 0.05 * _lo).round(2),
                 {"standard_name": "air_temperature"})},
        coords={"time": _pd.date_range("2024-01-01", periods=5),
                "lat": ("lat", [-45.0, -15.0, 15.0, 45.0], {"units": "degrees_north"}),
                "lon": ("lon", _np.arange(0.0, 360.0, 60.0), {"units": "degrees_east"})},
        attrs={"Conventions": "CF-1.8"})
    _grid_file = Path(_tempfile.gettempdir()) / "latris_demo_temperature.nc"
    _field.to_netcdf(_grid_file, engine="h5netcdf")
    ex.run(["data", "add", str(_grid_file), "--name", "temperature", "--description",
            "Synthetic daily air temperature on a coarse grid."])
    ex.run(["data", "show", "temperature"])
    (est_root / "data" / "steps" / "climate.py").write_text(
        '"""Steps for the temperature grid: plain functions on xarray objects."""\n\n\n'
        "def in_celsius(field):\n"
        '    """Air temperature in degrees Celsius, from kelvin. Nothing is computed here: the grid stays lazy."""\n'
        "    out = field.copy()\n"
        '    out["tas"] = field["tas"] - 273.15\n'
        '    out["tas"].attrs = {"standard_name": "air_temperature", "units": "degC"}\n'
        "    return out\n\n\n"
        "def heatwave(field, *, day, lat, lon, by):\n"
        '    """One cell on one day raised by `by` degrees; everything else as it was."""\n'
        "    out = field.load().copy(deep=True)\n"
        '    out["tas"].loc[dict(time=day, lat=lat, lon=lon)] += by\n'
        "    return out\n\n\n"
        "def daily_mean(field):\n"
        '    """The mean over the grid each day, as a table (unweighted: a step someone would refine)."""\n'
        '    return field["tas"].mean(["lat", "lon"]).to_dataframe().reset_index()\n',
        encoding="utf-8", newline="")
    ex.note("A step is handed a grid as an xarray object, lazily, and makes one by returning one. A grid that is "
            "still lazy when its step returns it is computed only when it is for something: an output, a step "
            "with checks, or one marked --keep, as celsius is here so that it can be looked at.")
    ex.run(["data", "recipe", "new", "heat"])
    ex.run(["data", "recipe", "add-dataset", "heat", "temperature"])
    ex.run(["data", "step", "add", "heat", "celsius", "--run", "steps/climate.py:in_celsius",
            "--input", "field=temperature", "--keep"])
    ex.run(["data", "step", "add", "heat", "spiked", "--run", "steps/climate.py:heatwave", "--input", "field=celsius",
            "--set", "day='2024-01-03'", "--set", "lat=15.0", "--set", "lon=120.0", "--set", "by=9.5"])
    ex.run(["data", "step", "add", "heat", "passed", "--run", "steps/climate.py:in_celsius", "--input", "field=spiked"])
    ex.run(["data", "step", "add", "heat", "daily", "--run", "steps/climate.py:daily_mean", "--input", "field=passed"])
    ex.run(["data", "recipe", "output", "heat", "spiked"])
    ex.run(["data", "recipe", "output", "heat", "daily"])
    ex.note("The run stores each grid as Zarr in the data store, under the grid's own fingerprint (its values, "
            "dimensions, coordinates and attributes, whatever file holds it). The step called passed is neither "
            "an output nor kept, so its grid is handed on uncomputed and its record says lazy.")
    ex.run(["data", "run", "heat"])
    ex.note("A grid step's view: statistics over every cell (the mean weighted by cell area, since this is a "
            "latitude-longitude grid), a slice at one time, the series at one cell, and, against the grid the "
            "step read, the largest changes and where they are. Nothing was chosen, so it opens on the one "
            "cell the step changed.")
    ex.run(["data", "grid", "heat", "spiked"])
    ex.run(["data", "grid", "heat", "celsius", "--at", "time=2024-01-02", "--at", "lat=-40", "--cells", "3"])
    ex.note("A lazy grid nobody kept has nothing stored to show; the refusal says how to keep it.")
    ex.run(["data", "grid", "heat", "passed"], expect_fail=True)
    ex.note("A map preview is what an app draws a grid with: the values of one slice, coarsened to a stated "
            "budget, with their bounds in latitude and longitude, the units, the time steps and a suggested "
            "scale, but no colours, which are the app's. Longitudes stored from 0 to 360 come out from -180 to "
            "180. The values are in --json; a cell's series over time is a command of its own.")
    ex.run(["data", "map", "heat", "spiked", "--at", "time=2024-01-03"])
    ex.run(["data", "map-series", "heat", "spiked", "--latitude", "15", "--longitude", "120"])
    ex.note("A preview is made from stored data only and never runs a step: a lazy grid nobody kept gives none, "
            "and says why.")
    ex.run(["data", "map", "heat", "passed"])
    ex.note("A registered dataset has the same preview, read from the bytes it was registered with, so an app "
            "can draw a grid before any step has read it, and a step's dataset input beside its output.")
    ex.run(["data", "map-dataset", "temperature", "--at", "time=2024-01-03"])
    ex.run(["data", "map-dataset-series", "temperature", "--latitude", "15", "--longitude", "120"])
    ex.note("Shapes are a kind of dataset as well (they need latris[geo]): regions, lines or points with "
            "their attributes, from a GeoPackage, a GeoJSON or GeoParquet file, or a shapefile in a .zip. "
            "Latris reads how many features there are and of which geometry types, the coordinate system, the "
            "extent and the attribute columns, and lists what the file doesn't say. It reprojects nothing: the "
            "shapes stay in the coordinate system the file gives.")
    _ring = lambda w, s_, e, n: [[w, s_], [e, s_], [e, n], [w, n], [w, s_]]  # noqa: E731 - a box, as GeoJSON winds one
    _districts = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"id": name, "population": people},
         "geometry": {"type": "Polygon", "coordinates": [_ring(*box)]}}
        for name, people, box in (("north", 52000, (150.0, -33.0, 151.0, -32.0)),
                                  ("central", 184000, (150.0, -34.0, 151.0, -33.0)),
                                  ("south", 38000, (150.0, -35.0, 151.0, -34.0)),
                                  ("island", 400, (159.0, -31.6, 159.1, -31.5)))]}
    _shapes_file = Path(_tempfile.gettempdir()) / "latris_demo_districts.geojson"
    _shapes_file.write_text(json.dumps(_districts, indent=1) + "\n", encoding="utf-8", newline="")
    ex.run(["data", "add", str(_shapes_file), "--name", "districts", "--description",
            "Synthetic health districts: four outlines with their populations."])
    ex.run(["data", "show", "districts"])
    (est_root / "data" / "steps" / "places.py").write_text(
        '"""Steps for the districts: plain functions on geopandas objects."""\n\n\n'
        "def redrawn(regions, *, district, outline):\n"
        '    """One district\'s outline replaced by a corrected one; everything else as it was."""\n'
        "    from shapely.geometry import Polygon\n\n"
        '    regions.loc[regions["id"] == district, "geometry"] = Polygon(outline)\n'
        "    return regions\n\n\n"
        "def between(regions, *, west, east):\n"
        '    """The districts that lie wholly between two longitudes."""\n'
        "    box = regions.bounds\n"
        '    return regions[(box["minx"] >= west) & (box["maxx"] <= east)]\n\n\n'
        "def people(regions):\n"
        '    """The attribute table alone, without the outlines: what an analysis reads."""\n'
        "    import pandas as pd\n\n"
        '    return pd.DataFrame(regions.drop(columns="geometry"))\n',
        encoding="utf-8", newline="")
    ex.note("A step is handed shapes as a geopandas GeoDataFrame, its own copy to change, and makes shapes by "
            "returning one. A step that returns an ordinary table has made a table, which is how shapes reach "
            "an analysis.")
    ex.run(["data", "recipe", "new", "places"])
    ex.run(["data", "recipe", "add-dataset", "places", "districts"])
    ex.run(["data", "step", "add", "places", "corrected", "--run", "steps/places.py:redrawn",
            "--input", "regions=districts", "--set", "district=south",
            "--set", "outline=[[150.0, -35.0], [151.2, -35.0], [151.2, -34.0], [150.0, -34.0]]", "--key", "id"])
    ex.run(["data", "step", "add", "places", "mainland", "--run", "steps/places.py:between",
            "--input", "regions=corrected", "--set", "west=149.0", "--set", "east=152.0"])
    ex.run(["data", "step", "add", "places", "counted", "--run", "steps/places.py:people",
            "--input", "regions=mainland"])
    ex.run(["data", "recipe", "output", "places", "mainland"])
    ex.run(["data", "recipe", "output", "places", "counted"])
    ex.note("The run stores each set of shapes as GeoParquet in the data store, under the shapes' own "
            "fingerprint: of the coordinate system, every geometry and the attributes, in feature order, and "
            "not of a file's bytes.")
    ex.run(["data", "run", "places"])
    ex.note("The view of a step that made shapes: the layer, each attribute's statistics over every feature, a "
            "drawing (the outlines, simplified where there are too many points for a screen, and labelled so; "
            "--json holds them for an app to draw) and, against the shapes the step read, the features added, "
            "removed and changed. Features are matched by the step's key. Whether an outline changed is told "
            "from the stored geometry, never from the drawing.")
    ex.run(["data", "shapes", "places", "corrected"])
    ex.note("A step with no key is matched by a column named id, when what it read and its output both have "
            "one that names each feature once.")
    ex.run(["data", "shapes", "places", "mainland", "--sample", "2"])
    ex.note("Shapes have the same map preview: simplified outlines as GeoJSON with their attributes, and with "
            "--value a number per feature to colour them by, its range and a suggested scale.")
    ex.run(["data", "map", "places", "corrected", "--value", "population"])
    ex.run(["data", "map-dataset", "districts", "--value", "population"])
    ex.note("Each kind of data has a view of its own, and says so when asked for another's.")
    ex.run(["data", "view", "places", "corrected"], expect_fail=True)
    ex.note("Trying a draft step that makes shapes says what it made: its layer and its attributes.")
    _out = ex.run(["data", "step", "try", "places", "western", "--run", "steps/places.py:between",
                   "--input", "regions=corrected", "--set", "west=149.0", "--set", "east=151.1"])
    _draft = re.search(r"draft (draft_\w+)", _out)
    ex.run(["data", "step", "discard", _draft.group(1) if _draft else "missing"])
    ex.note("A recipe that grows by many small hand edits can be tidied: consecutive steps replaced by one, kept "
            "only when the data comes out identical. Here a second hand edit goes in before the first, then the "
            "two are combined. Both are set_cells on the same key, so no code is needed: Latris writes the one "
            "step, each edit keeping its rationale, runs it and the two it replaces on the same data, and "
            "compares their outputs' fingerprints.")
    ex.run(["data", "step", "add", "heart-corrected", "checked", "--template", "set_cells",
            "--input", "table=means", "--set", "key=age_band", "--key", "age_band",
            "--set", "edits=[{key: 30, column: band_mean, value: 50.0, rationale: 'An example of a second "
            "correction: the forms for the thirties give 50.0.'}]"])
    ex.run(["data", "step", "set", "heart-corrected", "corrected", "--input", "table=checked"])
    _out = ex.run(["data", "step", "combine", "heart-corrected", "checked", "corrected", "--sample", "3",
                   "--listed", "3"])
    _draft = re.search(r"draft (draft_\w+)", _out)
    ex.run(["data", "step", "keep", _draft.group(1) if _draft else "missing"])
    ex.run(["data", "recipe", "show", "heart-corrected"])
    ex.run(["analyse", "adjustment-sets", "Exercise", "Heart health"])
    ex.note("Columns are matched to factors by name; the exercise column has a different name, so it is given. "
            "Age is the backdoor set and the dataset measures it, so Latris adjusts for it.")
    ex.run(["analyse", "estimate", "Exercise", "Heart health", "--dataset", "survey",
            "--column", "Exercise=exercise_hours"])
    ex.note("Adjusting for nothing would leave the backdoor through Age open, so it is refused rather than "
            "estimated.")
    ex.run(["analyse", "estimate", "Exercise", "Heart health", "--dataset", "survey",
            "--column", "Exercise=exercise_hours", "--no-adjust", "--no-record"], expect_fail=True)
    ex.note("An analysis reads a recipe's output wherever it reads a dataset, named <recipe>/<output>: here the "
            "survey with each person's age band beside them, from the newest successful run of heart-by-age.")
    ex.run(["analyse", "estimate", "Exercise", "Heart health", "--dataset", "heart-by-age/relative",
            "--column", "Exercise=exercise_hours", "--no-record"])
    ex.note("Naming the column each time is how every analysis was told its data. A binding says it once: this "
            "factor is measured by this column of this recipe output, in these units. Latris checks the output "
            "has run and has the column (and, where the model gives the factor units, that the column's convert "
            "to them).")
    _out = ex.run(["data", "bind", "Exercise", "heart-by-age/relative", "--column", "exercise_hours",
                   "--units", "hours"])
    _binding = re.search(r"\((binding_\w+)\)", _out)
    ex.run(["data", "bind", "Exercise", "heart-by-age/relative", "--column", "exercise"], expect_fail=True)
    ex.run(["data", "binding", "list"])
    ex.note("The estimate now reads the bound column without being told, and says that it did, in its answer "
            "and in what it records. A column named explicitly would still win.")
    ex.run(["analyse", "estimate", "Exercise", "Heart health", "--dataset", "heart-by-age/relative",
            "--no-record"])
    ex.note("A binding is a part of the project like a step or a dataset. Accepting the output as the measure "
            "of the factor is a sign-off about the binding, and it covers the binding, the step that makes the "
            "output, every step upstream of it and the datasets they start from: change any of them and the "
            "acceptance no longer stands. `check integrity` reports a binding whose column the output has lost.")
    ex.run(["signoff", "add", "Hours of exercise as the survey asked for them", "--role", "Lead modeller",
            "--target", _binding.group(1) if _binding else "missing"])
    ex.run(["provenance", _binding.group(1) if _binding else "missing"])
    ex.note("The trace follows a factor back to its data: the output and column it is bound to and who accepted "
            "it, each step that leads there (its docstring's first line, where its code came from, its review, "
            "checks and tests, and how its latest run was recorded), and the dataset at the top, with where it "
            "came from and its fingerprint. It ends with what needs a look. A factor with no binding rests on "
            "judgement alone.")
    ex.run(["data", "trace", "Exercise"])
    ex.run(["data", "trace", "Heart health"])
    ex.note("The report carries the same trace for every factor, in its datasets section:")
    ex.run(["export", "md", "--no-ai", "--no-link", "--output", "reports/report.md"])
    _report = (est_root / "reports" / "report.md").read_text(encoding="utf-8")
    _traced = _report.split("### From each factor to its data", 1)[-1].split("\n## ", 1)[0].strip()
    ex.transcript.append("The report's trace (`reports/report.md`):\n\n```\n### From each factor to its data\n\n"
                         f"{_traced}\n```\n")
    ex.note("Sign-offs follow one rule. Something a person made (a factor, a step, a dataset) keeps its "
            "sign-off until that thing itself changes. Something computed loses it when anything it was "
            "computed from changes, and the model as a whole is computed: a sign-off about it covers the map, "
            "the values, and the data its factors are bound to.")
    ex.run(["signoff", "add", "The model and the data it rests on", "--role", "Lead modeller"])
    ex.run(["provenance", "--model"])
    ex.note("A factor has one binding. Binding a bound factor changes that binding: it keeps its ID and "
            "everything recorded about it, and it is no longer checked or accepted, since the sign-off was "
            "about the column it read before. Binding it to what it already reads changes nothing and says so.")
    ex.run(["data", "bind", "Age", "heart-by-age/relative", "--column", "age_band"])
    ex.note("Binding Age changed what the model rests on, so the sign-off about the whole model is now shown "
            "as given for an earlier state. The acceptance of Exercise's binding is about that binding and "
            "what its own column is made from, and still stands.")
    ex.run(["provenance", "--model"])
    ex.run(["data", "bind", "Age", "heart-by-age/relative", "--column", "Age"])
    ex.run(["data", "binding", "list"])
    ex.run(["data", "bind", "Age", "heart-by-age/relative", "--column", "Age"], expect_fail=True)
    ex.note("One that is no longer wanted is removed, named by its ID or by its factor.")
    ex.run(["data", "binding", "remove", "Age"])
    ex.note("Robust (HC3) standard errors are the default. Most textbooks report the classical model-based ones; "
            "--se model gives those, recorded beside the robust estimate.")
    ex.run(["analyse", "estimate", "Exercise", "Heart health", "--dataset", "survey",
            "--column", "Exercise=exercise_hours", "--se", "model"])
    ex.note("Latris fits outcome regression only. For IP weighting, the g-formula or g-estimation, it writes a "
            "brief for an analyst or agent to run elsewhere: the estimand, the adjustment set and the backdoor "
            "path each member blocks, what not to adjust for, the column mapping, the links with their sources, "
            "and the model's commit, for a person to read.")
    ex.run(["analyse", "brief", "Exercise", "Heart health", "--dataset", "survey",
            "--column", "Exercise=exercise_hours"])
    ex.note("With --json it is the brief for an agent; saved to a file, record-estimate reads it back.")
    _brief = Path(_tempfile.gettempdir()) / "latris_demo_brief.json"
    _brief.write_text(ex.run(["--json", "analyse", "brief", "Exercise", "Heart health", "--dataset", "survey",
                              "--column", "Exercise=exercise_hours"]), encoding="utf-8")
    ex.note("The estimate made elsewhere comes back with its estimator, interval and software. It is recorded as "
            "external and unverified, beside Latris's own, and out of date once the DAG changes from the one the "
            "brief described.")
    _out = ex.run(["analyse", "record-estimate", "Exercise", "Heart health", "--estimate", "1.98",
                   "--ci-low", "1.84", "--ci-high", "2.12", "--estimator", "IPW",
                   "--software", "R 4.4, WeightIt 1.3", "--measure", "points per hour", "--brief", str(_brief)])
    _run = re.search(r"run (analysis-run_\w+)", _out)
    ex.note("A person who has checked how it was made checks the result, as they check anything else.")
    ex.run(["mature", "review", _run.group(1) if _run else "missing"])
    ex.note("The estimate becomes interpretation claims, with its assumptions stated beside it.")
    ex.run(["interpret", "initialise"])
    ex.run(["interpret", "show", "assumptions_limitations", "--model-type", "dag"])
    ex.note("A DAG can be wrong, and data can show it. Where no open path joins two factors once others are held "
            "fixed, the DAG implies they are independent given those, and that can be tested in the dataset "
            "before any effect read from the DAG is trusted. The survey also measured grip strength, which the "
            "DAG says follows age and nothing else: so grip strength and exercise, both lower in older people, "
            "should show no dependence once age is held fixed. The threshold is the person's, with their reason; "
            "Latris ships none.")
    ex.run(["node", "add", "Grip strength", "--kind", "variable"])
    ex.run(["edge", "add", "Age", "Grip strength"])
    ex.run(["test", "implied"])
    ex.run(["test", "add", "implied-independence", "--observe", "Grip strength", "--independent-of", "Exercise",
            "--given", "Age", "--dataset", "survey", "--column-for", "Exercise=exercise_hours", "--max", "0.1",
            "--rationale", "A partial correlation under 0.1 is too small to change what we adjust for."])
    ex.note("With nothing held fixed the two are correlated through age, and the DAG implies no independence "
            "there, so that test is refused rather than recorded.")
    ex.run(["test", "add", "implied-independence", "--observe", "Grip strength", "--independent-of", "Exercise",
            "--dataset", "survey", "--column-for", "Exercise=exercise_hours", "--max", "0.1",
            "--rationale", "Grip strength should not depend on exercise."], expect_fail=True)
    ex.note("One command writes a test for every independence the DAG implies that has none yet.")
    ex.run(["test", "add-implied", "--dataset", "survey", "--column-for", "Exercise=exercise_hours",
            "--max", "0.1", "--dependence", "rank",
            "--rationale", "A partial correlation under 0.1 is too small to change what we adjust for."])
    ex.note("A refutation tries to break the estimate: with the exercise column shuffled, the effect should "
            "vanish. With no threshold given, the shuffled estimate's own interval decides, and the outcome "
            "says so.")
    ex.run(["test", "add", "refutation", "--observe", "Heart health", "--treatment", "Exercise",
            "--refuter", "placebo", "--dataset", "survey", "--column-for", "Exercise=exercise_hours",
            "--rationale", "A shuffled treatment can have no effect."])
    ex.run(["test", "run"])
    ex.note("If the DAG says income also drives both, and the survey didn't measure it, no unbiased estimate is "
            "possible from this data; Latris says what to measure. (The recorded estimate is now out of date: "
            "the DAG it relied on changed.)")
    ex.run(["node", "add", "Income", "--kind", "variable"])
    ex.run(["edge", "add", "Income", "Exercise"])
    ex.run(["edge", "add", "Income", "Heart health"])
    ex.run(["analyse", "estimate", "Exercise", "Heart health", "--dataset", "survey",
            "--column", "Exercise=exercise_hours"], expect_fail=True)
    ex.note("A result that is out of date can't be signed off: a sign-off about it couldn't stand while the DAG "
            "it relied on differs, so Latris refuses and says to run the analysis again.")
    ex.run(["mature", "approve", _run.group(1) if _run else "missing", "--role", "Lead analyst"], expect_fail=True)
    os.chdir(ex.root)

    # ── 11g. Multi-criteria decision analysis ─────────────────────────
    ex.section(
        "Multi-Criteria Decision Analysis",
        "Choosing between options judged on several criteria. Each criterion has a swing weight (how much "
        "moving from its worst to its best matters, against the other criteria's swings), a direction and a "
        "scale; each option a score on each criterion, with its source. Shown on a sixth, small project.",
    )
    mcda_root = ex.root.parent / "hospital-site"
    ex.run(["init", str(mcda_root), "--question", "Which site should the new hospital go on?"])
    os.chdir(mcda_root)
    ex.run(["project", "select-models", "mcda"])
    for _n, _el in (("Riverside", "option"), ("North Park", "option"), ("Old Depot", "option"),
                    ("Build cost", "criterion"), ("Travel time", "criterion"), ("Bed capacity", "criterion")):
        ex.run(["node", "add", _n])
        ex.run(["mcda", "element", _n, _el])
    ex.run(["mcda", "criterion", "Build cost", "--weight", "50", "--direction", "lower", "--worst", "80",
            "--best", "30", "--units", "$m", "--source", "board-workshop-2026-03"])
    ex.run(["mcda", "criterion", "Travel time", "--weight", "30", "--direction", "lower", "--worst", "40",
            "--best", "10", "--units", "min", "--source", "board-workshop-2026-03"])
    ex.run(["mcda", "criterion", "Bed capacity", "--weight", "20", "--direction", "higher"])
    ex.note("A score beyond a stated scale counts as the end of the scale. `--extend` says the scale's ends are "
            "reference levels, not limits: a site quicker to reach than the best of the scale then scores above "
            "100 on it. `--hold` turns it back.")
    ex.run(["mcda", "criterion", "Travel time", "--extend"])
    for _o, _cost, _travel, _beds in (("Riverside", 45, 25, 300), ("North Park", 55, 15, 320),
                                      ("Old Depot", 60, 30, 250)):
        ex.run(["mcda", "score", _o, "Build cost", str(_cost), "--source", "cost-plan-v2", "--checked"])
        ex.run(["mcda", "score", _o, "Travel time", str(_travel), "--source", "transport-model"])
        ex.run(["mcda", "score", _o, "Bed capacity", str(_beds)])
    ex.run(["check", "structure", "--type", "mcda"])
    ex.run(["mcda", "show"])
    ex.note("Bed capacity has no stated scale, so the options' own range is used — flagged, because adding a "
            "site would shift it. The analysis ranks the sites, names the one no weights could make best, and "
            "says how far each weight would have to move before the choice changes.")
    ex.run(["mcda", "analyse"])
    ex.note("For the board: the same ranking worded for a reader, the first site and how far ahead it is, the "
            "criteria its lead rests on and the smallest change of weight that would change the choice.")
    from latris.operations import analysis_results as _ar_mcda

    _mcda_run = next(run for run, _hidden, _stale in _ar_mcda.list_results(root=mcda_root)
                     if run.result_kind == "mcda-analysis")
    ex.run(["results", "show", _mcda_run.id, "--reader"])
    ex.note("Which option comes out on top can be held as a test: here, that the model keeps choosing North "
            "Park. If a later change to a weight or a score reverses the choice, the test fails and says which "
            "site the model chooses instead.")
    ex.run(["test", "add", "choice", "-m", "mcda", "--observe", "model", "--chooses", "North Park",
            "--rationale", "The board's preferred site, on the weights it agreed."])
    from latris.operations import model_tests as _choice_tests

    ex.run(["test", "run", _choice_tests.load(_ProjectPaths(Path.cwd())).tests[-1].id])
    ex.note("As a call: the weights go in, each site's overall value and the top site come out. A board member "
            "who cares only about travel time can see where that leads without changing the model.")
    ex.run(["contract", "init", "mcda"])
    ex.run(["predict", "--set", "build_cost_weight=10", "--set", "travel_time_weight=80",
            "--set", "bed_capacity_weight=10"])
    ex.run(["interpret", "initialise"])
    ex.run(["interpret", "show", "implications", "--model-type", "mcda"])
    ex.note("The whole model as a build spec — what `latris link` carries and `latris build --spec` reads back "
            "(apps and chat connectors write a model type's values through the same blocks). It says where each "
            "thing came from and who checked it, so a copy keeps both.")
    ex.run(["mature", "review", "Riverside"])
    exported = ex.run(["export", "spec"])
    ex.note("Importing a spec into a project that already has some of it. By default an overlap is refused; "
            "`--dry-run` says so without changing anything. `--reuse` uses what's already there as it is — "
            "the spec fills only what it lacks — and the dry run lists what would be added, reused and changed.")
    ex.run(["build", "--spec", "-", "--dry-run"], input=exported, expect_fail=True)
    ex.run(["build", "--spec", "-", "--dry-run", "--reuse"], input=exported)
    ex.run(["build", "--spec", "-", "--reuse"], input=exported)
    ex.note("Built somewhere else, the model keeps what it said of itself. The check on Riverside is still "
            "the one made in the first project, by the person and on the date it was made there, and says so; "
            "it isn't a check by whoever built the copy.")
    copy_root = ex.root.parent / "site-choice-copy"
    ex.run(["init", str(copy_root), "--question", "Which site should the new hospital go on?"])
    os.chdir(copy_root)
    ex.run(["project", "select-models", "mcda"])
    ex.run(["build", "--spec", "-"], input=exported)
    ex.run(["provenance", "Riverside"])
    os.chdir(ex.root)
    ex.note("A model can also leave and arrive in a format another tool reads. `export formats` lists them; "
            "the link list is the model map as a CSV, one row per link. Writing one says what the file "
            "doesn't carry (here the model types' values, the sources and the records), and reading one builds it as a single "
            "commit, recorded as imported whoever runs it, with the import itself on record.")
    ex.run(["export", "formats"])
    link_list = ex.run(["export", "model", "--format", "links-csv"])
    # The transcript shows the notes the command writes beside the file; the file itself is the rest.
    link_list = "\n".join(ln for ln in link_list.splitlines() if not ln.startswith("not in the file:"))
    list_root = ex.root.parent / "air-quality-links"
    ex.run(["init", str(list_root), "--question", "What drives urban air quality?"])
    os.chdir(list_root)
    ex.run(["import", "-", "--format", "links-csv", "--name", "air-quality.csv", "--dry-run"], input=link_list)
    ex.run(["import", "-", "--format", "links-csv", "--name", "air-quality.csv"], input=link_list)
    ex.run(["provenance", "Vehicle Emissions"])
    ex.note("The same map as an adjacency matrix (a sign, a weight or x in each cell: the form fuzzy-cognitive-map "
            "tools exchange) and as GraphML (for graph tools).")
    ex.run(["export", "model", "--format", "matrix-csv"])
    graphml = ex.run(["export", "model", "--format", "graphml"])
    ex.run(["import", "-", "--format", "graphml", "--reuse", "--dry-run"], input=graphml)
    os.chdir(ex.root)

    # ── 11h. Analysis of competing hypotheses ─────────────────────────
    ex.section(
        "Analysis of Competing Hypotheses",
        "Weighing competing explanations against all the evidence at once (Heuer). Each piece of evidence is "
        "rated against each hypothesis, from CC (very consistent) to II (very inconsistent); the strongest "
        "hypothesis is the one the evidence fails to rule out. Shown on a seventh, small project.",
    )
    ach_root = ex.root.parent / "outage"
    ex.run(["init", str(ach_root), "--question", "Why did the payments service go down on Tuesday?"])
    os.chdir(ach_root)
    ex.run(["project", "select-models", "ach"])
    for _h in ("Hardware failure", "Software bug", "Cyber attack"):
        ex.run(["node", "add", _h])
        ex.run(["ach", "element", _h, "hypothesis"])
    _items = {
        "Disk errors in the logs": ("medium", "medium", ("C", "N", "N")),
        "Outage began minutes after a deploy": ("high", "high", ("I", "CC", "C")),
        "No unusual network traffic": ("high", "high", ("C", "C", "II")),
        "A restart restored service": ("medium", "medium", ("C", "C", "C")),
    }
    for _i, (_cred, _rel, _ratings) in _items.items():
        ex.run(["node", "add", _i])
        ex.run(["ach", "element", _i, "evidence_item"])
        ex.run(["ach", "item", _i, "--credibility", _cred, "--relevance", _rel])
        for _h, _r in zip(("Hardware failure", "Software bug", "Cyber attack"), _ratings, strict=True):
            ex.run(["ach", "rate", _i, _h, _r])
    ex.note("An evidence item carries its sources like any factor; the deploy log is cited and checked.")
    ex.run(["ref", "add", "deploylog", "--title", "Deploy log, Tuesday (illustrative)", "--year", "2026"])
    ex.run(["evidence", "add", "Outage began minutes after a deploy", "description", "deploylog"])
    ex.run(["evidence", "check", "Outage began minutes after a deploy", "description", "deploylog", "supports",
            "--rationale", "The log shows the deploy finishing four minutes before the first errors."])
    ex.run(["check", "structure", "--type", "ach"])
    ex.run(["ach", "show"])
    ex.note("The software bug has no evidence against it. Two items are linchpins: without either, another "
            "hypothesis would tie. One has a checked source, the other none — the place to look next.")
    ex.run(["ach", "analyse"])
    ex.run(["interpret", "initialise"])
    ex.run(["interpret", "show", "implications", "--model-type", "ach"])
    os.chdir(ex.root)

    # ── 11i. Decision tree ────────────────────────────────────────────
    ex.section(
        "Decision Tree",
        "A choice whose outcome depends on chance: launch a product ourselves, license it, or do nothing, when "
        "demand may be high or low. Decision, chance and terminal nodes are factors; branches are links. The tree "
        "rolls back to the best strategy, prices knowing demand before choosing, and finds the probability at "
        "which the choice flips. Shown on an eighth, small project.",
    )
    dt_root = ex.root.parent / "launch"
    ex.run(["init", str(dt_root), "--question", "Should we launch the product ourselves, license it, or do nothing?"])
    os.chdir(dt_root)
    ex.run(["project", "select-models", "decision_tree"])
    _dt_nodes = {
        "Strategy": "decision", "Demand if launched": "chance", "Demand if licensed": "chance",
        "Launched, high demand": "terminal", "Launched, low demand": "terminal",
        "Licensed, high demand": "terminal", "Licensed, low demand": "terminal", "Do nothing": "terminal",
    }
    for _n, _k in _dt_nodes.items():
        ex.run(["node", "add", _n])
        ex.run(["dt", "element", _n, _k])
    for _a, _b, _label, _p in (
        ("Strategy", "Demand if launched", "Launch", None), ("Strategy", "Demand if licensed", "License", None),
        ("Strategy", "Do nothing", "Do nothing", None),
        ("Demand if launched", "Launched, high demand", "High", "0.4"),
        ("Demand if launched", "Launched, low demand", "Low", "0.6"),
        ("Demand if licensed", "Licensed, high demand", "High", "0.4"),
        ("Demand if licensed", "Licensed, low demand", "Low", "0.6"),
    ):
        ex.run(["edge", "add", _a, _b, "--kind", "conditional"])
        ex.run(["dt", "branch", f"{_a} -> {_b}", "--label", _label]
               + (["-p", _p, "--source", "market-survey-2026"] if _p else []))
    for _n, _v in (("Launched, high demand", "500"), ("Launched, low demand", "-200"),
                   ("Licensed, high demand", "150"), ("Licensed, low demand", "50"), ("Do nothing", "0")):
        # `--` stops option parsing so a negative payoff isn't read as a flag.
        ex.run(["dt", "payoff", _n, "--source", "finance-model", "--", _v])
    ex.note("Demand is the same uncertainty whether we launch or license; naming it once lets the tree price "
            "knowing it before choosing.")
    ex.run(["dt", "share-chance", "Demand if launched", "Demand"])
    ex.run(["dt", "share-chance", "Demand if licensed", "Demand"])
    ex.run(["dt", "settings", "--objective", "maximise", "--units", "$k"])
    ex.run(["check", "structure", "--type", "decision_tree"])
    ex.run(["dt", "show"])
    ex.note("Licensing is the better bet on today's numbers. Knowing demand first would be worth up to 140: "
            "research costing more isn't worth it. If high demand is likelier than about 42%, launching wins.")
    ex.run(["dt", "analyse"])
    ex.note("How sure is that choice? Probabilistic sensitivity analysis gives the uncertain inputs a range — the "
            "survey's estimate of high demand as a beta by its mean and standard error, the launch payoffs the "
            "finance model's spread — and rolls the tree back for every sample. Demand is one uncertainty, so "
            "licensing takes the same sampled probability as launching.")
    ex.run(["range", "set", "--type", "decision_tree",
            "Demand if launched -> Launched, high demand", "beta", "--mean", "0.4", "--sd", "0.1",
            "--source", "market-survey-2026", "--rationale", "survey of 200 firms"])
    ex.run(["range", "set", "--type", "decision_tree",
            "Launched, high demand", "normal", "--mean", "500", "--sd", "100",
            "--source", "finance-model", "--rationale", "finance model's optimistic and pessimistic cases"])
    ex.run(["range", "set", "--type", "decision_tree", "Launched, low demand", "normal", "--mean", "-200", "--sd", "60",
            "--source", "finance-model"])
    ex.note("Both launch payoffs come out of one finance model: if it is optimistic about one, it is about the "
            "other. Correlating them makes the PSA sample them together.")
    ex.run(["range", "correlate", "--type", "decision_tree", "Launched, high demand", "Launched, low demand", "0.6",
            "--rationale", "both from the same finance model"])
    ex.note("A correlation comes off again with `uncorrelate` (both values keep their ranges); here it goes back "
            "on straight away.")
    ex.run(["range", "uncorrelate", "--type", "decision_tree", "Launched, high demand", "Launched, low demand"])
    ex.run(["range", "correlate", "--type", "decision_tree", "Launched, high demand", "Launched, low demand", "0.6",
            "--rationale", "both from the same finance model"])
    ex.note("Licensing stays best on average, but launching wins in about four runs in ten: the evidence doesn't "
            "settle the choice. The partial EVPI prices each uncertainty on its own: any one of them is worth about "
            "two thirds of resolving everything, so a single good study would do most of the work.")
    ex.run(["analyse", "uncertainty", "--type", "decision_tree", "--runs", "2000"])
    ex.note("The same result for someone who has to decide something: the reader's form rounds the values, says "
            "how often each choice comes out best as a count with its percentage and a word, and names each input "
            "in words rather than as P(…).")
    from latris.operations import analysis_results as _ar_dt

    _dt_psa = next(run for run, _hidden, _stale in _ar_dt.list_results(root=dt_root) if run.result_kind == "dt-psa")
    ex.run(["results", "show", _dt_psa.id, "--reader"])
    ex.note("As a call: payoffs and Demand's probability go in (once, though it recurs under both options), each "
            "option's expected value and the best option come out. The payoffs are in $k, which has no unit "
            "conversion, so a value in another currency is refused rather than converted.")
    ex.run(["contract", "init", "decision_tree"])
    ex.run(["predict", "--set", "p_demand_high=0.7"])
    ex.run(["predict", "--set", "launched_low_demand_payoff=-200 EUR"], expect_fail=True)
    ex.note("Rank correlations say which input moves with the result; global sensitivity apportions the result's "
            "variance among the inputs, varied together. Sobol indices: each input's share alone and with its "
            "interactions, so a range that doesn't matter can be left alone.")
    ex.run(["analyse", "sensitivity", "--type", "decision_tree", "--method", "sobol", "-n", "256"])
    ex.note("A tornado is the one-at-a-time view: each range swung from its 5th to its 95th percentile while the "
            "others stay at their point values, ranked by how far the advantage moves. Cheaper and plainer; it "
            "doesn't see what inputs do together.")
    ex.run(["analyse", "sensitivity", "--type", "decision_tree", "--method", "tornado"])
    ex.run(["interpret", "initialise"])
    ex.run(["interpret", "show", "implications", "--model-type", "decision_tree"])
    os.chdir(ex.root)

    # ── 11j. Markov cohort model ──────────────────────────────────────
    ex.section(
        "Markov Cohort Model",
        "A cohort moving between states each cycle — healthy, sick, dead — with a cost per cycle and a quality-of-"
        "life weight in each state, compared under two strategies. The new drug slows progression but costs more "
        "while people are healthy. The analysis gives each strategy's discounted cost and QALYs and the "
        "incremental cost-effectiveness. Shown on a ninth, small project.",
    )
    mk_root = ex.root.parent / "new-drug"
    ex.run(["init", str(mk_root), "--question", "Is the new drug worth its cost?"])
    os.chdir(mk_root)
    ex.run(["project", "select-models", "markov"])
    for _n, _k in (("Healthy", "state"), ("Sick", "state"), ("Dead", "state"),
                   ("Standard care", "strategy"), ("New drug", "strategy")):
        ex.run(["node", "add", _n])
        ex.run(["markov", "element", _n, _k])
    for _a, _b in (("Healthy", "Sick"), ("Healthy", "Dead"), ("Sick", "Dead")):
        ex.run(["edge", "add", _a, _b])
    ex.run(["markov", "transition", "Healthy -> Sick", "0.10", "--source", "disease-registry"])
    ex.run(["markov", "transition", "Healthy -> Sick", "0.06", "--strategy", "New drug", "--source", "phase-3-trial"])
    ex.run(["markov", "transition", "Healthy -> Dead", "0.01", "--source", "life-tables"])
    ex.run(["markov", "transition", "Sick -> Dead", "0.20", "--source", "disease-registry"])
    ex.run(["markov", "reward", "Healthy", "--cost", "500", "--utility", "0.95"])
    ex.run(["markov", "reward", "Healthy", "--cost", "1500", "--strategy", "New drug", "--source", "price-list"])
    ex.run(["markov", "reward", "Sick", "--cost", "3000", "--utility", "0.6"])
    ex.run(["markov", "reward", "Dead", "--cost", "0", "--utility", "0"])
    ex.note("A value can hold for some cycles only. Here the new drug is a five-year course: from cycle 6 its "
            "effect and its price stop, and the values for every strategy hold again. In a cycle the most "
            "specific value holds: the strategy's own for that cycle, then its own, then the shared one.")
    ex.run(["markov", "transition", "Healthy -> Sick", "0.10", "--strategy", "New drug", "--from-cycle", "6",
            "--source", "disease-registry"])
    ex.run(["markov", "reward", "Healthy", "--cost", "500", "--strategy", "New drug", "--from-cycle", "6"])
    ex.note("A value entered for the wrong cycles is taken away with `--remove` and the same cycles (without "
            "them, the value for every cycle).")
    ex.run(["markov", "transition", "Sick -> Dead", "0.25", "--from-cycle", "16"])
    ex.run(["markov", "remove-transition", "Sick -> Dead", "--from-cycle", "16"])
    ex.run(["markov", "reward", "Sick", "--cost", "3500", "--from-cycle", "16"])
    ex.run(["markov", "remove-reward", "Sick", "--from-cycle", "16"])
    ex.note("Probabilities can come from a survival distribution instead: death from other causes rising with "
            "age as a Gompertz hazard (a rate of 0.001 a year at the start, growing 9% a year). And time can count "
            "from entering a state rather than from the start: the first year after falling sick is the riskiest, "
            "so Sick -> Dead is 0.35 in a person's first cycle there (a tunnel state) and 0.20 after.")
    ex.run(["markov", "hazard", "Healthy -> Dead", "gompertz", "--rate", "0.001", "--shape", "0.09",
            "--source", "life-tables"])
    ex.run(["markov", "transition", "Sick -> Dead", "0.35", "--to-cycle", "1", "--clock", "state",
            "--source", "disease-registry"])
    ex.run(["markov", "start", "Healthy", "1"])
    ex.run(["markov", "set-settings", "--cycles", "30", "--discount", "0.035", "--wtp", "20000",
            "--cost-units", "£", "--outcome-units", "QALY"])
    ex.run(["markov", "settings"])
    ex.note("A hazard can be taken away again, as a value can; here a proportional-hazards one tried for the "
            "new drug.")
    ex.run(["markov", "hazard", "Healthy -> Dead", "--hazard-ratio", "0.9", "--strategy", "New drug"])
    ex.run(["markov", "remove-hazard", "Healthy -> Dead", "--strategy", "New drug"])
    ex.run(["check", "structure", "--type", "markov"])
    ex.run(["markov", "show"])
    ex.run(["markov", "analyse"])
    ex.note("As a call: costs and utilities go in, each strategy's costs, QALYs and ICER and the best strategy "
            "come out. What belongs to the model as a whole, like the discount rate, is named `model` with its "
            "cell. Here: would a cheaper drug at a lower discount rate change the answer?")
    ex.run(["contract", "init", "markov"])
    ex.run(["contract", "input", "markov", "model", "--cell", "markov:discount_rate", "--name", "discount_rate"])
    ex.run(["predict", "--set", "healthy_cost_under_new_drug=900", "--set", "discount_rate=0.015"])
    ex.note("Each probability, cost and utility is an estimate. Ranges in the conventional families — beta for "
            "probabilities and utilities, gamma for costs, each by the mean and standard error its study reports — "
            "go through a probabilistic sensitivity analysis: the cohort reruns for every sample.")
    ex.run(["range", "set", "--type", "markov", "Healthy -> Sick", "beta", "--mean", "0.10", "--sd", "0.02",
            "--source", "disease-registry"])
    ex.run(["range", "set", "--type", "markov",
            "Healthy -> Sick", "beta", "--mean", "0.06", "--sd", "0.015", "--strategy", "New drug",
            "--source", "phase-3-trial", "--rationale", "trial arm, 95% CI 0.03–0.09"])
    ex.run(["range", "set", "--type", "markov", "Sick", "gamma", "--quantity", "cost", "--mean", "3000", "--sd", "600"])
    ex.run(["range", "set", "--type", "markov",
            "Sick", "beta", "--quantity", "utility", "--mean", "0.6", "--sd", "0.05"])
    ex.note("A value that holds for some cycles only takes a range too, named by the cycles it was set with: "
            "the risk of dying in a person's first cycle in Sick.")
    ex.run(["range", "set", "--type", "markov", "Sick -> Dead", "beta", "--mean", "0.35", "--sd", "0.05",
            "--to-cycle", "1", "--clock", "state", "--source", "disease-registry"])
    ex.note("The two progression rates come from the same registry cohort, so they are sampled together. Then "
            "their errors largely cancel in the comparison: the drug comes out cost-effective in almost every run, "
            "and so little value is left (an EVPI of a few pounds) that no input's partial EVPI can be told from "
            "zero.")
    ex.run(["range", "correlate", "--type", "markov",
            "Healthy -> Sick", "Healthy -> Sick", "0.8", "--other-strategy", "New drug",
            "--rationale", "both estimated in the same registry cohort"])
    ex.note("The acceptability curve gives, at each willingness to pay, the chance each strategy is the most "
            "cost-effective; the EVPI is the most further research could be worth per person.")
    ex.run(["analyse", "uncertainty", "--type", "markov", "--runs", "1000"])
    ex.note("Asked as a chance: `--threshold` gives the share of the runs in which a strategy's cost or outcome "
            "meets a stated value, with its Monte Carlo standard error — here, how likely the drug is to cost "
            "under £16,000 a person and to give more than 9 QALYs. A decision tree's PSA takes it on an option's "
            "expected value.")
    ex.run(["analyse", "uncertainty", "--type", "markov", "--runs", "1000",
            "--threshold", "New drug cost < 16000 £", "--threshold", "New drug QALY > 9"])
    ex.note("Morris screening ranks the same inputs in far fewer runs: μ* for influence, σ for interaction.")
    ex.run(["analyse", "sensitivity", "--type", "markov", "--method", "morris", "-n", "10"])
    ex.run(["interpret", "initialise"])
    ex.run(["interpret", "show", "sensitivity", "--model-type", "markov"])
    ex.note("Survival extrapolation. The progression rates were typed in, but the trial behind them followed 400 "
            "people for up to five years, and the model runs for thirty. `markov fit-survival` fits exponential, "
            "Weibull and Gompertz models to each person's time to falling sick, allowing for those still well "
            "when follow-up ended (censored), with the drug arm's hazard ratio against standard care. It ranks "
            "them by AIC, shows how far each strays from the Kaplan-Meier curve, and what each says at the end "
            "of follow-up and far beyond it, where the data can't choose between them. `--link` writes the best "
            "onto Healthy -> Sick as its hazard, data-derived and citing the fit; `--strategy` gives the drug arm's "
            "ratio to the New drug strategy; `--ranges` adds PSA ranges from the fit, correlated as its "
            "estimates are. (The trial data are synthetic.)")
    import numpy as _np_sv
    import pandas as _pd_sv

    _rng_sv = _np_sv.random.default_rng(51)
    _arm = _np_sv.where(_rng_sv.random(400) < 0.5, "standard", "drug")
    _hr_sv = _np_sv.where(_arm == "drug", 0.55, 1.0)
    _tt = (-_np_sv.log(_rng_sv.random(400)) / (0.07 * _hr_sv)) ** (1 / 1.3)  # Weibull, shape 1.3
    _cens = _np_sv.minimum(_rng_sv.exponential(12, 400), 5.0)
    _trial = Path(tempfile.gettempdir()) / "latris_demo_trial.csv"
    _pd_sv.DataFrame({"years": _np_sv.minimum(_tt, _cens).round(3), "sick": (_tt <= _cens).astype(int),
                      "arm": _arm}).to_csv(_trial, index=False)
    ex.run(["data", "add", str(_trial), "--name", "trial", "--description",
            "Time to falling sick in the drug's trial, one row per person (synthetic)."])
    ex.run(["markov", "fit-survival", "trial", "--time", "years", "--event", "sick", "--group", "arm",
            "--reference", "standard", "--link", "Healthy -> Sick", "--strategy", "drug=New drug", "--ranges"])
    ex.note("Within the five years the three fits barely differ (under one point of AIC), so the simplest wins; "
            "by year 20 they part company, and the Gompertz leaves almost no one on standard care well. That is "
            "a judgement about the disease the data can't make. The drug's arm now takes the shared hazard times "
            "its ratio (proportional hazards), which could also be set by hand: `markov hazard \"Healthy -> "
            "Sick\" --hazard-ratio 0.44 --strategy \"New drug\"`. A value for some cycles still beats a hazard, "
            "so from cycle 6 the drug's arm keeps the 0.10 typed in for the end of its course.")
    ex.run(["markov", "show"])
    ex.run(["markov", "analyse"])
    os.chdir(ex.root)

    # ── 11k. Argument map ─────────────────────────────────────────────
    ex.section(
        "Argument Map",
        "A case argued to a board: fund the new drug. The map lays out the reasons offered, the objections to "
        "them and the answers to those, and evaluates it — each claim stands, is defeated or is undecided — so "
        "the reader sees whether the conclusion stands, what it rests on, and which objection is still open. "
        "Shown on a tenth, small project.",
    )
    am_root = ex.root.parent / "funding-case"
    ex.run(["init", str(am_root), "--question", "Should the board fund the new drug?"])
    os.chdir(am_root)
    ex.run(["project", "select-models", "argument_map"])
    _am_claims = ["Fund the new drug", "The drug works", "We can afford it", "Patients want it",
                  "The trial was small", "A second trial confirmed it", "The budget is overspent"]
    for _c in _am_claims:
        ex.run(["node", "add", _c])
        ex.run(["argument", "element", _c, "conclusion" if _c == "Fund the new drug" else "claim"])
    ex.note("Two premises that only work together share a reason (value); 'patients want it' is a reason on its "
            "own. An objection attacks a claim, and an answer to an objection attacks the objection.")
    for _a, _b, _rel, _reason in (
        ("The drug works", "Fund the new drug", "supports", "value"),
        ("We can afford it", "Fund the new drug", "supports", "value"),
        ("Patients want it", "Fund the new drug", "supports", None),
        ("The trial was small", "The drug works", "attacks", None),
        ("A second trial confirmed it", "The trial was small", "attacks", None),
        ("The budget is overspent", "We can afford it", "attacks", None),
    ):
        ex.run(["edge", "add", _a, _b])
        ex.run(["argument", "link", f"{_a} -> {_b}", "--relation", _rel] + (["--reason", _reason] if _reason else []))
    ex.run(["argument", "link", "Patients want it -> Fund the new drug", "--warrant",
            "Patient preference is a funding criterion", "--qualifier", "probably"])
    ex.note("A premise's grounds are its sources, as anywhere else in Latris.")
    ex.run(["ref", "add", "trial2", "--title", "Confirmatory trial report (illustrative)", "--year", "2026"])
    ex.run(["evidence", "add", "A second trial confirmed it", "description", "trial2"])
    ex.run(["check", "structure", "--type", "argument_map"])
    ex.run(["argument", "show"])
    ex.note("The value reason fails — the budget objection is unanswered — but the conclusion still stands on "
            "patient preference alone: a linchpin, and asserted with no source.")
    ex.run(["argument", "analyse"])
    ex.note("Objecting to the inference rather than the premise is a challenge on the link. Until it is resolved "
            "that reason counts for nothing, and the conclusion no longer stands.")
    ex.run(["challenge", "add", "Wanting a treatment isn't by itself a reason to fund it.",
            "--target", "Patients want it -> Fund the new drug"])
    ex.run(["argument", "analyse"])
    ex.note("A person can also rule on a premise the map takes as given. Accepting the budget position the "
            "finance director gave the board answers nothing by itself: the objection to it still stands.")
    ex.run(["argument", "claim", "We can afford it", "accepted", "--rationale",
            "Finance director's statement to the board"])
    ex.run(["argument", "analyse", "--no-record"])
    ex.run(["interpret", "initialise"])
    ex.run(["interpret", "show", "implications", "--model-type", "argument_map"])
    os.chdir(ex.root)

    # ── 11l. Equation model ───────────────────────────────────────────
    ex.section(
        "Equation Model",
        "A model made of sourced formulas with no clock: how much water a channel carries, by Manning's "
        "equation. Inputs and parameters carry their units and the range they are valid over; formulas turn "
        "them into the output, and the units are checked on the way. Shown on an eleventh, small project.",
    )
    eq_root = ex.root.parent / "channel-capacity"
    ex.run(["init", str(eq_root), "--question", "How much water can this channel carry?"])
    os.chdir(eq_root)
    ex.run(["project", "select-models", "equation_model"])
    for _q in ["Flow depth", "Channel width", "Bed slope", "Roughness", "Flow area", "Hydraulic radius",
               "Velocity", "Discharge", "Bank height"]:
        ex.run(["node", "add", _q])
    ex.run(["ref", "add", "manning1891", "--title", "On the flow of water in open channels and pipes",
            "--year", "1891"])
    ex.run(["ref", "add", "chow1959", "--title", "Open-Channel Hydraulics", "--year", "1959"])
    ex.note("An input is something the model is given; a parameter is a coefficient of the method. Each says "
            "the range it is valid over, usually the range its source covered.")
    ex.run(["eq", "input", "Flow depth", "1.2", "m", "--min", "0.2", "--max", "3", "--notes", "Survey range."])
    ex.run(["eq", "input", "Channel width", "8", "m"])
    ex.run(["eq", "input", "Bed slope", "0.001", "dimensionless", "--min", "0.0001", "--max", "0.01"])
    ex.run(["eq", "input", "Bank height", "3", "m"])
    ex.run(["eq", "parameter", "Roughness", "0.035", "s/m**(1/3)", "--min", "0.025", "--max", "0.05",
            "--source", "chow1959", "--checked", "--notes", "Natural stream, some weeds and stones."])
    ex.note("Formulas name the other quantities by label, lower case with underscores, and say the units they "
            "give. Setting one adds the links it reads to the model map.")
    ex.run(["eq", "formula", "Flow area", "channel_width * flow_depth", "m**2"])
    ex.run(["eq", "formula", "Hydraulic radius", "flow_area / (channel_width + 2 * flow_depth)", "m"])
    ex.note("Units are checked: this version of Manning's equation leaves out the two-thirds power, so it "
            "doesn't give a velocity, and the check says so.")
    ex.run(["eq", "formula", "Velocity", "hydraulic_radius * SQRT(bed_slope) / roughness", "m/s"])
    ex.run(["eq", "formula", "Discharge", "velocity * flow_area", "m**3/s"])
    ex.note("The links a formula adds are `dependency` links: the formula reads the quantity, a calculation "
            "rather than a claimed cause. A link drawn by hand in this project gets the same kind.")
    ex.run(["edge", "add", "Bed slope", "Bank height"])
    ex.run(["edge", "list"])
    ex.run(["edge", "remove", "Bed slope -> Bank height"])
    ex.run(["check", "structure", "--type", "equation_model"], expect_fail=True)
    ex.run(["eq", "formula", "Velocity", "hydraulic_radius ** (2/3) * SQRT(bed_slope) / roughness", "m/s",
            "--source", "manning1891", "--checked", "--notes", "Uniform, fully turbulent flow."])
    ex.note("The units now agree. What is left: the model doesn't yet say which quantity it is for.")
    ex.run(["check", "structure", "--type", "equation_model"], expect_fail=True)
    ex.run(["eq", "role", "Discharge", "output"])
    ex.note("Bank height turned out not to be needed. Taking it out of the equation model removes its role "
            "and value; the factor itself stays on the model map.")
    ex.run(["eq", "remove", "Bank height"])
    ex.run(["check", "structure", "--type", "equation_model"])
    ex.run(["eq", "show"])
    ex.note("A scenario is a named set of input values. The design flood is deeper than the surveyed range, "
            "and the result says so instead of clamping it.")
    ex.run(["eq", "scenario", "Design flood", "--set", "Flow depth=3.5 m", "-d",
            "Bankfull stage in the design event."])
    ex.run(["eq", "scenario", "Low flow", "--set", "Flow depth=40 cm", "-d", "Late-summer stage."])
    ex.run(["eq", "scenario", "Dry bed", "--set", "Flow depth=0.1 m"])
    ex.run(["eq", "remove-scenario", "Dry bed"])
    ex.run(["eq", "scenarios"])
    ex.run(["eq", "evaluate"])
    ex.note("How the output responds as one input moves across its valid range, everything else held.")
    ex.run(["analyse", "sensitivity", "--type", "equation_model", "--input", "Flow depth", "--steps", "15"])
    ex.note("How sure is the result? Give the uncertain values a range and sample them.")
    ex.run(["range", "set", "--type", "equation_model",
            "Roughness", "triangular", "--min", "0.025", "--mode", "0.035", "--max", "0.05",
            "--rationale", "Range for natural streams of this kind.", "--source", "chow1959"])
    ex.run(["range", "set", "--type", "equation_model", "Bed slope", "uniform", "--min", "0.0008", "--max", "0.0012",
            "--rationale", "Survey accuracy."])
    ex.run(["analyse", "uncertainty", "--type", "equation_model", "--runs", "1000"])
    ex.note("Which of the uncertain values matters most? A tornado moves each across its likely range with the "
            "other held; Sobol indices vary them together and give each one's share of the spread; a Morris "
            "screen ranks them in fewer runs.")
    ex.run(["analyse", "sensitivity", "--type", "equation_model", "--method", "tornado"])
    ex.run(["analyse", "sensitivity", "--type", "equation_model", "--method", "sobol", "-n", "128"])
    ex.run(["analyse", "sensitivity", "--type", "equation_model", "--method", "morris"])
    ex.run(["interpret", "initialise"])
    ex.run(["interpret", "show", "evidence_gaps", "--model-type", "equation_model"])

    # ── 11l-2. Testing the model ──────────────────────────────────────
    ex.section(
        "Testing the Model",
        "A test is an expectation about the model with a criterion that either holds or doesn't, and the "
        "record of every run. Latris never calls a model valid: it reports what was tested, by whom, "
        "against what, and what happened. Nothing is blocked by a failing test, and a model with no tests "
        "says so in its report. Shown on the channel model above.",
    )
    ex.note("The kinds of test the model type can have. A behaviour test changes inputs, reads one output "
            "and holds it to what a person expects.")
    ex.run(["test", "kinds"])
    ex.note("Each kind says which options a test of it takes, as a JSON schema an editor or a chat tool can build "
            "a form from: the required ones, the ones of which it needs one (a magnitude test's lower or upper "
            "bound), and what each names (`x-input`, as an analysis's options say it). `test add` refuses an "
            "option the kind doesn't take.")
    ex.run(["--json", "test", "kinds", "magnitude"])
    ex.note("Write the expectation down with the reason for it: a deeper channel carries more water.")
    ex.run(["test", "add", "direction", "--observe", "Discharge", "--change", "Flow depth=+20%",
            "--expect", "increases", "--rationale", "A deeper channel carries more water."])
    ex.note("A magnitude test holds an output within bounds, and says where the bounds come from.")
    ex.run(["test", "add", "magnitude", "Discharge is in the range gauged for this reach", "--observe", "Discharge",
            "--min", "10", "--max", "30", "--rationale", "The gauging station downstream records 10 to 30 m³/s."])
    ex.run(["test", "add", "magnitude", "--observe", "Velocity", "--max", "3",
            "--rationale", "Above 3 m/s the bed would scour, and it hasn't."])
    ex.note("A test written by mistake, and never run, can be removed. Here the output was meant to be the "
            "flow area.")
    ex.run(["test", "add", "direction", "--observe", "Discharge", "--set", "Roughness=0.05",
            "--expect", "unchanged", "--rationale", "Roughness doesn't enter the geometry."])
    from latris.operations import model_tests as _model_tests

    deeper, gauged, scour, mistake = (t.id for t in _model_tests.load(_ProjectPaths(Path.cwd())).tests)
    ex.run(["test", "remove", mistake])
    ex.note("Other kinds hold the model to more than one reading. A monotonic test takes an input across a "
            "range and requires the output to only rise (or only fall); an extreme-condition test puts an "
            "input at a limit where the answer is known.")
    ex.run(["test", "add", "monotonic", "--observe", "Discharge", "--across", "Flow depth=0.5..3",
            "--expect", "increases", "--rationale", "At no depth does more water carry less."])
    ex.run(["test", "add", "extreme-condition", "--observe", "Discharge", "--set", "Bed slope=0",
            "--equals", "0", "--rationale", "A level channel doesn't flow."])
    ex.note("A comparison test holds the model to a result from somewhere else. The source is a reference "
            "in the project, and the citation is recorded on the test.")
    ex.run(["ref", "add", "reachsurvey2019", "--title", "Hydraulic survey of the lower reach",
            "--author", "River Authority", "--year", "2019"])
    ex.run(["test", "add", "published-value", "--observe", "Velocity", "--equals", "0.85", "--tolerance", "5%",
            "--source", "reachsurvey2019", "--rationale", "The survey measured the mean velocity of this reach."])
    ex.note("Run them. One fails: the model gives less than the station records. The command still exits "
            "0, and the failure opens a question about the test. The last test is one nobody wrote: Latris "
            "checks the units of every equation model itself and reports that as a test too.")
    ex.run(["test", "run"])
    ex.run(["test", "list"])
    ex.run(["test", "show", gauged])
    ex.note("A test's criterion can be changed, and then it is a different test: it reads as not run, the "
            "record says it was edited after a run, and a confirmation of it lapses.")
    ex.run(["test", "edit", scour, "--max", "2.5", "--rationale",
            "Above 2.5 m/s the bed would scour, and it hasn't."])
    ex.note("A failure is never deleted. It is fixed (the model changes and the test passes) or a person "
            "accepts it with a reason, which is recorded as a decision about the test and answers the "
            "question it raised.")
    ex.run(["test", "waive", gauged, "--rationale",
            "The station is below a tributary, so it gauges more water than this reach carries."])
    ex.note("Confirming a test is checking it, as for anything else: a person has read it and agrees the "
            "model must behave this way. An AI can propose and run tests, never confirm one or accept a "
            "failure.")
    ex.run(["test", "confirm", deeper])
    ex.note("A person working without an agent can ask for tests: the `ProposeTests` prompt reads the model "
            "and the kinds of test this model type can have, never a result, and proposes what the model must "
            "do if it is right. Nothing is written until the proposal is applied. Here the (mocked) answer "
            "holds two tests, and one names a factor the model doesn't have: it is skipped and reported, and "
            "the other is written as proposed by an AI, waiting for a person to confirm it. Nothing is run.")
    from latris.ai.interactions import list_interactions as _proposals_waiting
    from latris.ai.proposals import ProposedTest as _ProposedTest
    from latris.ai.proposals import TestsProposal as _TestsProposal

    MockAdapter.shared().register_default(
        response_cls=_TestsProposal,
        result=ChatResult(
            parsed=_TestsProposal(model_type="equation_model", proposals=[
                _ProposedTest(kind="direction", observe="Discharge", change=["Channel width=+10%"],
                              expect="increases", rationale="A wider channel carries more water."),
                _ProposedTest(kind="direction", observe="Sediment load", change=["Flow depth=+10%"],
                              expect="increases", rationale="Deeper, faster water moves more sediment."),
            ]),
            raw="(mock proposed tests)", model_id="mock-model",
        ),
    )
    ex.run(["ai", "call", "run", "ProposeTests", "-i", "focus=the channel's geometry"])
    ex.run(["ai", "apply", _proposals_waiting(adoption="pending", limit=1, root=Path.cwd())[0].id])
    ex.note("A test that no longer applies is retired with a reason. It leaves the active list and stays on "
            "the record with its run.")
    ex.run(["test", "retire", scour, "--rationale", "The bed has since been armoured."])
    ex.note("A run counts while the model is as it was. Change an input and the tests read as not run "
            "until they run again; `--stale` runs only those.")
    ex.run(["eq", "input", "Channel width", "9", "m"])
    ex.run(["test", "list"])
    ex.run(["test", "run", "--stale"])
    ex.note("The model changed, so the accepted failure is a new failure: an acceptance covers the model it "
            "was made for. A test is a part of the model like any other, so everything recorded about it "
            "is in one place.")
    ex.run(["provenance", gauged])
    ex.run(["eq", "input", "Channel width", "8", "m"])
    ex.note("The last step of the stage is a test whose outcome has not arrived: a claim about the world, "
            "written down now. Said in numbers it can be scored later: an interval for a model output, or "
            "the probability that a statement comes true.")
    ex.run(["prediction", "add", "Next year's gauged discharge stays in the range the model gives",
            "--horizon", "12 months", "--observe", "Discharge", "--low", "8", "--high", "12", "--due", "2027-12-01"])
    ex.run(["prediction", "add", "The culvert upstream is replaced", "--horizon", "this year",
            "--probability", "0.8"])
    from latris.operations import outcomes as _outcomes

    in_range, replaced = (p.id for p in _outcomes.load(_ProjectPaths(Path.cwd())))
    ex.note("When the outcome is known, record it. Against an interval the observed value decides; a "
            "probability claim is confirmed when the statement came true, and the resolved ones give a "
            "Brier score.")
    ex.run(["prediction", "resolve", in_range, "--observed", "13.4", "--notes", "Gauging station annual record"])
    ex.run(["prediction", "resolve", replaced, "--confirmed"])
    ex.run(["prediction", "list"])

    # ── 11m. Contract and predict ─────────────────────────────────────
    ex.section(
        "Contract and Predict",
        "A model that is finished can be used outside Latris: a script or a scheduled job gives it inputs "
        "and reads its outputs. The model first declares a contract (which values a caller may set, which "
        "results it returns), and `predict` then runs it without recording anything. Shown on the channel "
        "model above.",
    )
    ex.note("The contract is drafted from the model: its inputs go in, its outputs come out. Parameters "
            "(the roughness) stay inside unless you expose them.")
    ex.note("Which model types can have a contract (they compute outputs from inputs), and which have one.")
    ex.run(["contract", "types"])
    ex.run(["contract", "available", "equation_model"])
    ex.run(["contract", "init", "equation_model"])
    ex.run(["contract", "check"])
    ex.note("Run it. A depth in other units is converted; one outside the valid range is used as given, "
            "and the result says it is an extrapolation and which commit produced it.")
    ex.run(["predict", "--set", "flow_depth=2.5"])
    ex.run(["predict", "--set", "flow_depth=350 cm"])
    ex.note("Mark the version a pipeline should use, then keep working. The contract is edited like "
            "anything else: here the roughness is exposed under a caller-friendly name, and the bed slope "
            "is withdrawn.")
    ex.run(["version", "milestone", "Signed off", "--maturity", "signed-off"])
    ex.run(["contract", "input", "equation_model", "Roughness", "--name", "mannings_n", "-d",
            "Manning's roughness coefficient"])
    ex.run(["contract", "output", "equation_model", "Velocity"])
    ex.run(["contract", "remove", "equation_model", "bed_slope"])
    ex.run(["contract", "show"])
    ex.note("Would moving a pipeline from the signed-off version to this one break it? Yes: an input it "
            "may be sending has gone. The command exits 1, so a pipeline can refuse the upgrade.")
    ex.run(["contract", "diff", "Signed off"], expect_fail=True)
    ex.note("The pinned version still runs exactly as it was, and can be required to be signed off. With "
            "`--json` the whole result is one object for a pipeline to read.")
    ex.run(["predict", "--ref", "Signed off", "--require", "signed-off", "--set", "bed_slope=0.002"])
    ex.run(["--json", "predict", "--ref", "Signed off", "--set", "flow_depth=2"])
    ex.note("`--ref` is the loose form. A pipeline names exactly what it runs: the version and the milestone "
            "on it. `contract show` prints the rest of what to write down: the commit, and the latris that "
            "version was written with, which is the one to install.")
    ex.run(["contract", "show", "--version", "main", "--milestone", "Signed off"])
    ex.run(["predict", "--version", "main", "--milestone", "Signed off", "--require", "signed-off"])
    os.chdir(ex.root)

    # ── 12. Interpret phase ───────────────────────────────────────────
    ex.section(
        "Interpret",
        "Initialise interpretation sections for the selected model types, "
        "refresh template claims from analysis state, then have the AI "
        "generate prose for one section. The prose persists into "
        "interpretation.yaml and is rendered by the report exporter.",
    )

    # AI interrogation Phase 2c: run the completeness gate before
    # initialising interpretation. The gate produces non-blocking
    # warnings by default; promotion to blocking is a per-project
    # setting we leave off for the worked example.
    ex.note(
        "Run the completeness gate to surface variables required by the "
        "modelling question that are missing from the model map. The "
        "demo overrides one entry to show the Exclusion link, then "
        "lists remaining open entries."
    )
    ex.run(["completeness", "check", "cld"])

    from latris.operations.completeness import load_report
    report = load_report("cld", root=ex.root)
    if report.entries:
        first = report.entries[0]
        ex.run([
            "completeness", "override", "cld", first.id,
            "--rationale",
            "Out of scope for Phase 1: weather variables tracked separately.",
        ])
        by_name = {mv.name: mv.id for mv in report.entries}
        ex.note("An entry that isn't worth an exclusion can be dismissed; one the model already covers is "
                "marked as added, naming the factor that covers it.")
        ex.run(["completeness", "dismiss", "cld", by_name["Indoor exposure"]])
        ex.run(["completeness", "mark-added", "cld", by_name["Urban greening"],
                "--entity-id", nids["Green Infrastructure"]])
        ex.run(["completeness", "list", "cld", "--disposition", "open"])

    ex.note(
        "Mark the outcome the model explains, so the interpretation doesn't suggest it "
        "as an intervention point."
    )
    ex.run(["view", "role", "cld", "Respiratory Health", "outcome"])
    ex.run(["interpret", "initialise"])
    ex.run(["interpret", "refresh-claims"])
    ex.run(["interpret", "list"])

    # Generate prose for one section. Look up the section ID via
    # operations rather than parsing CLI output.
    from latris.operations.interpret import load_interpretation
    interp_store = load_interpretation(root=ex.root)
    if interp_store.sections:
        ex.run(["interpret", "generate-prose", interp_store.sections[0].id])
    ex.note(
        "No AI key? An agent (or a person) can write a section from its claims: "
        "`interpret show` lists what the model supports, `interpret set-prose` saves the text."
    )
    if interp_store.sections:
        sec = next(
            (s for s in interp_store.sections if s.section_type == "answer_to_question"),
            interp_store.sections[-1],
        )
        ex.run(["interpret", "show", sec.section_type, "--model-type", sec.model_type])
        ex.run(["interpret", "set-prose", sec.section_type,
                "Vehicle emissions are the main lever: policy reaches air quality, and through it "
                "respiratory health, mainly by changing emissions.",
                "--model-type", sec.model_type, "--by", "ai"])
        ex.note("Every draft is kept. A person rewrites the answer, then thinks better of it: `interpret show` "
                "lists the earlier drafts, and `interpret restore-prose` brings one back as a new version that "
                "keeps who wrote the words and records who restored them.")
        ex.run(["interpret", "set-prose", sec.section_type, "Policy matters for health.",
                "--model-type", sec.model_type, "--by", "human"])
        ex.run(["interpret", "show", sec.section_type, "--model-type", sec.model_type])
        drafts = next(s for s in load_interpretation(root=ex.root).sections if s.id == sec.id).prose_versions
        ex.run(["interpret", "restore-prose", sec.section_type, drafts[-2].version_id,
                "--model-type", sec.model_type])

    # ── 13. Sessions ──────────────────────────────────────────────────
    ex.section("Sessions", "Record a session with people: who took part, what was asked, and what each said.")

    ex.note("A workshop, an interview and an expert elicitation are each a session. It has participants and "
            "the consent they gave, and a sequence of activities, each with its own settings.")
    workshop = "Kickoff workshop"
    ex.run(["session", "start", workshop,
            "--participant", "Dr. Smith; City Health; epidemiologist",
            "--participant", "Dr. Jones",
            "--participant", "Sam Lee; Transit Agency",
            "--date", "2026-04-20", "--facilitator", "Alice",
            "--consent", "Notes are kept; nothing is recorded.", "--consent-named",
            "--report-participants", "names"])
    ex.note("A private brainstorm about the model's structure, then an open round that asks a probability "
            "and wants each answer's reasons.")
    ex.run(["session", "activity", workshop, "What is missing?", "--structure", "--entry", "private-then-reveal"])
    ex.run(["session", "activity", workshop, "Is air quality a cause here?",
            "--ask", "Air Quality Index / existence", "--form", "probability", "--reasons", "required"])
    ex.run(["session", "answer", workshop, "What is missing?", "Indoor sources: cooking and heating.",
            "--participant", "Dr. Smith"])
    ex.run(["session", "answer", workshop, "What is missing?", "School run traffic.", "--participant", "Dr. Jones"])
    ex.run(["session", "answer", workshop, "What is missing?", "Freight at night.", "--participant", "Sam Lee"])
    ex.note("Until the facilitator reveals them, a screen shows that answers exist and from how many "
            "participants, not what they say.")
    ex.run(["session", "show", workshop])
    ex.run(["session", "reveal", workshop, "What is missing?"])
    ex.note("An answer is held to its activity: a probability here, with reasons, from a participant.")
    ex.run(["session", "answer", workshop, "2", "0.9", "--participant", "Dr. Smith",
            "--statement", "Almost certainly.", "--rationale", "15 years of field monitoring."])
    ex.run(["session", "answer", workshop, "2", "likely", "--participant", "Dr. Jones",
            "--rationale", "Rural sites may differ."], expect_fail=True)
    ex.run(["session", "answer", workshop, "2", "0.6", "--participant", "Dr. Jones"], expect_fail=True)
    ex.run(["session", "answer", workshop, "2", "0.6", "--participant", "Dr. Jones",
            "--rationale", "Rural sites may differ."])
    ex.note("Answering again supersedes the earlier answer, which stays on record.")
    ex.run(["session", "answer", workshop, "2", "0.7", "--participant", "Dr. Jones",
            "--rationale", "The rural monitors agree more than I thought."])
    ex.note("What was said is a contribution: an entry about the part of the model it concerns, closed "
            "(withdrawn, excluded or superseded) and never edited or removed.")
    ex.run(["contribution", "list", "--target", "Air Quality Index"])
    from latris.operations.provenance import list_entries as _list_entries
    _freight = next(c for c in _list_entries("contribution", root=ex.root) if "Freight" in getattr(c.answer, "text", ""))
    ex.run(["contribution", "close", _freight.id, "--outcome", "excluded",
            "--rationale", "Outside the city boundary."])
    ex.run(["contribution", "show", _freight.id])
    ex.run(["session", "close", workshop])
    ex.run(["session", "list"])
    ex.note("The session's log is the project's history, filtered to the session.")
    ex.run(["session", "show", workshop, "--log"])

    # ── 11. Export ────────────────────────────────────────────────────
    ex.section(
        "Export",
        "Export the project as Markdown and Graphviz DOT. Reports can be "
        "scoped to a single formalism with --model-type (model map, findings, and "
        "interpretation are filtered to that formalism's view). The Markdown report "
        "opens with a Mermaid sketch of the model, which renders on GitHub and in "
        "most chat UIs. Word, review-pack and the scrollytelling story are part "
        "of the Latris app.",
    )

    ex.run(["export", "md", "--output", "reports/report.md"])
    ex.run(["export", "md", "--model-type", "cld", "--output", "reports/report-cld.md"])
    ex.note("To hand the model to a person, `latris link` prints a link that opens it in the Latris app "
            "(hosted report, full figure, save to an account). It works offline: the model is inside the link.")
    ex.run(["--json", "link", "--model-type", "cld"])
    ex.run(["export", "dot", "--view", "cld", "--output", "reports/cld-view.dot"])

    # ── 11c. Methods and foundations ─────────────────────────────────────
    ex.section(
        "Methods and Foundations",
        "The report's Methods and foundations section, the capability manifest's "
        "foundations block, and `latris foundations` itself are all generated from "
        "one registry — so a report can only cite methods Latris actually "
        "implements, with their sources and stated limits. `latris docs "
        "foundations` prints the prose companion.",
    )
    ex.run(["foundations"])
    ex.run(["docs", "foundations"])
    ex.note(
        "The section this registry generates, as a reader sees it in a report. "
        "`export md` prints the whole report to stdout (above it was written "
        "to files); the Methods and foundations section cites only the "
        "formalisms this project selected, with their sources and limits. "
        "A client report says each result in words under What the analysis "
        "shows and keeps its tables for the Technical appendix, under Results "
        "for the modeller; where its text uses one of the project's probability "
        "words, the appendix defines that scale under Probability words."
    )
    ex.run(["export", "md", "--pack", "client", "--no-ai", "--no-link"])
    ex.note(
        "Every pack's report has that structure, and so has a report made from chosen sections: the same "
        "major sections in the same order, and each section in one place under them. `export sections` "
        "lists it, with the packs that hold each section; an app that lets a person choose sections reads "
        "the same list. With `--pack` it is laid out as that pack's report is."
    )
    ex.run(["export", "sections"])

    # ── 11d. Replications ────────────────────────────────────────────────
    ex.section(
        "Replications",
        "Textbook models rebuilt in Latris, each with the results it must reproduce: the Asia network's "
        "published probabilities, Bass's predicted peak, the SIR threshold, Pearl's back-door sets and "
        "Senge's archetype loops. `replicate check` builds each into a temporary project, runs its analyses "
        "and compares; every expected value says where it comes from (published, closed form or exact) "
        "and who has compared it with the original. "
        "These run outside a project.",
    )
    ex.run(["replicate", "list"])
    ex.run(["replicate", "check", "pearl-backdoor", "bass-diffusion"])
    ex.note("Some replications ship their data. `alarm-learning` learns every probability table of the 37-node "
            "ALARM network from 20,000 cases, with a build spec's `bn.learn` step, and must recover the "
            "network's own probabilities to within sampling error.")
    ex.run(["replicate", "check", "alarm-learning"])
    ex.note("`chancellor-hiv` gives combination therapy for its first two years only (`to_cycle` 2) and counts the "
            "cohort at the end of each cycle (`count_at` end), Briggs's convention, so it can check his published "
            "totals and ICER.")
    ex.run(["replicate", "check", "chancellor-hiv"])
    ex.note("`briggs-thr` is Briggs et al.'s hip replacement model: a Weibull revision hazard and mortality by age "
            "band, reproduced to the published digit.")
    ex.run(["replicate", "check", "briggs-thr"])
    ex.note("`lynx-hare-calibration` fits the Lotka-Volterra model to the Hudson's Bay pelts with a build "
            "spec's `sd_calibrate` analysis, and lands within the Stan case study's posterior.")
    ex.run(["replicate", "check", "lynx-hare-calibration"])
    ex.note("`replicate build` makes one a project of your own, analyses already run, to inspect or report on.")
    os.chdir(ex.root.parent)
    ex.run(["replicate", "build", "asia", "asia-replication"])
    ex.note("The replications are also the library: `init --from` starts a project of your own from one, "
            "analyses run, and says how many of its results reproduce the original. The project records "
            "which model it started from; its citations start unread, as an assistant's do.")
    ex.run(["init", "front-door", "--from", "pearl-front-door"])
    ex.note("If the library model is corrected in a later Latris (a value fixed, an erratum), `replicate changed` "
            "says what it now says differently, and `--ask` raises an open question about each difference. "
            "Nothing in the project is changed; here nothing has.")
    os.chdir(ex.root.parent / "front-door")
    ex.note("The results the original must reproduce came with the project as its first comparison tests, set by "
            "the library and already run. Change the model and they say where it stopped reproducing its source.")
    ex.run(["test", "list"])
    ex.run(["replicate", "changed"])
    ex.run(["replicate", "changed", "--ask"])
    os.chdir(ex.root)

    # ── 12. History ───────────────────────────────────────────────────
    ex.section("History", "View semantic commit history, status, and diffs.")

    ex.run(["log", "--limit", "10"])
    ex.run(["status"])
    ex.note("`diff` summarises what a commit or a range of commits changed, file by file in the project's "
            "terms (blank: the working tree against HEAD). Here, the last three commits.")
    ex.run(["diff", "HEAD~3..HEAD"])

    # ── 12b. AI agents at the command line ───────────────────────────
    ex.section(
        "AI Agents at the Command Line",
        "Commits are always in the person's git name — they are responsible for the project. When an AI "
        "agent runs the commands (Latris sees `CLAUDECODE`, `AI_AGENT` or `LATRIS_AGENT` in its shell), what "
        "it adds is recorded as AI-proposed and each commit names the agent. Approvals, reviews, sign-offs "
        "and resolved challenges are a person's judgement: the agent records one only with "
        "`--confirmed-by-person`, meaning the person reviewed it and asked for it to be recorded — the usual "
        "path for someone building in a chat. This catches the ordinary case, not an agent hiding itself.",
    )
    os.environ["LATRIS_AGENT"] = "demo-agent"
    try:
        ex.run(["node", "add", "Peer support"])
        ex.run(["mature", "approve", "Peer support"], expect_fail=True)
        ex.note("The person looks at it and says \"approve Peer support\":")
        ex.run(["mature", "approve", "Peer support", "--confirmed-by-person"])
        from latris.repo import git as _git

        trailer = _git.run_git(["log", "-1", "--format=%B"], cwd=ex.root).stdout.strip().splitlines()[-2:]
        ex.transcript.append("The commit message ends:\n\n```\n" + "\n".join(trailer) + "\n```\n")
        ex.note("An assumption, a question or a challenge the agent writes says so too. The person stays "
                "the one responsible for it; the entry records that an AI proposed it, and which agent.")
        ex.run(["question", "add", "Does peer support matter apart from workload?", "--target", "Peer support"])
        from latris.repo.layout import ProjectPaths as _Paths
        from latris.repo.yaml_io import load_model as _load
        from latris.schema import QuestionLog as _QuestionLog

        asked = _load(_QuestionLog, _Paths(ex.root).questions_yaml).entries[-1]
        ex.transcript.append(
            "The entry as stored (`provenance/questions.yaml`):\n\n```\n"
            f"statement: {asked.statement}\nauthor: {asked.author.name}\norigin: {asked.origin}\n"
            f"agent: {asked.agent}\n```\n"
        )
    finally:
        _clear_agent_env()

    # ── 12c. Checkpoints: when the AI asks the person ────────────────
    ex.section(
        "Checkpoints: When the AI Asks the Person",
        "An AI building a model knows the sources, not the person's situation. At each phase it stops at a "
        "checkpoint — framing, structure, values, surprise, testing, audience — and asks a few questions built from "
        "the model so far. Nothing is refused: it can carry on without the person, but only by recording a "
        "skip, which the report shows. Checkpoints apply to AI-built models only, and are printed for an "
        "agent driving the CLI (not for a person at a terminal). Shown on a small model an agent builds.",
    )
    ask_root = ex.root.parent / "food-bank"
    os.environ["LATRIS_AGENT"] = "demo-agent"
    try:
        ex.run(["init", str(ask_root), "--question", "Why are food bank volunteers leaving?"])
        os.chdir(ask_root)
        ask_spec = textwrap.dedent("""\
            model_type: cld
            outcome: Volunteers
            factors: [{label: Shift length}, {label: Burnout}, {label: Volunteers}, {label: Recognition}]
            links:
              - {from: Shift length, to: Burnout, polarity: "+", rationale: Long shifts exhaust people.}
              - {from: Burnout, to: Volunteers, polarity: "-", rationale: Exhausted volunteers leave.}
              - {from: Volunteers, to: Shift length, polarity: "-", rationale: Fewer people cover the same hours.}
              - {from: Recognition, to: Volunteers, polarity: "+", rationale: Thanked volunteers stay longer.}
            """)
        ex.transcript.append("```yaml" + chr(10) + ask_spec + "```" + chr(10))
        ex.note("The agent builds straight from the request; the build output ends with the checkpoint it "
                "skipped past — framing.")
        ex.run(["build", "--spec", "-"], input=ask_spec)
        ex.note("It asks, the person answers in chat; the agent records their words and puts them in the "
                "project:")
        ex.run(["checkpoint", "record", "framing", "--answers",
                "We're deciding whether to shorten shifts. It's for the volunteer committee. I think it's burnout."])
        ex.run(["project", "set", "background", "Deciding whether to shorten shifts."])
        ex.run(["project", "set", "audience", "The volunteer committee"])
        ex.run(["project", "set", "predictions", "Burnout from long shifts."])
        ex.note("With the map connected, the structure checkpoint opens — its questions name the factors, "
                "the outcome's drivers and the link with least support:")
        ex.run(["checkpoint", "show"])
        ex.run(["checkpoint", "record", "structure", "--answers",
                "Add travel time — people come from far. We can change shift length, not recognition budgets."])
        ex.note("If the person says to carry on alone, the agent records it — for one checkpoint, or for the "
                "rest of the model:")
        ex.run(["checkpoint", "skip", "audience", "--rationale", "The person said the committee knows the context."])
        ex.run(["checkpoint", "pace", "just-build"])
        ex.run(["--json", "checkpoint", "show"])
        ex.note("The report says what the person reviewed, what was skipped and why, and what was never asked:")
        ex.run(["export", "md", "--pack", "workshop", "--no-ai", "--no-link"])
    finally:
        _clear_agent_env()
        os.chdir(ex.root)

    # ── 13. Versioning & Lineage ─────────────────────────────────────
    ex.section("Versioning and Lineage",
               "Create milestones, explore alternatives, switch between "
               "versions, and view the lineage tree. Git branches are used "
               "for isolation but never exposed to the user.")

    ex.note("Mark the current state as a milestone before exploring alternatives.")
    ex.run(["version", "milestone", "Baseline CLD",
            "--notes", "Core structure complete, pre-workshop."])

    ex.note("Show the version tree — one root version with a milestone.")
    ex.run(["version", "tree"])
    ex.note("The version you are on, with its rung.")
    ex.run(["version", "current"])

    ex.note("Create an alternative to explore a what-if scenario.")
    ex.run(["version", "alternative", "What-if: add meteorology",
            "--notes", "Exploring weather factors on air quality."])

    ex.note("We're now on the alternative version. Add a node that only exists here.")
    ex.run(["node", "add", "Wind Patterns", "--kind", "variable"])
    ex.run(["version", "milestone", "With wind patterns"])

    ex.note("Show the tree from the alternative — it knows about its parent.")
    ex.run(["version", "tree"])

    ex.note("Switch back to the original (root) version.")
    ex.run(["version", "switch", "main"])

    ex.note("Create a second alternative from the original baseline milestone.")
    ex.run(["version", "alternative", "What-if: remove green infra",
            "--from", "Baseline CLD",
            "--notes", "Testing model without green infrastructure."])

    ex.note("Show the full tree — root with two alternative branches.")
    ex.run(["version", "tree"])

    ex.note("Compare versions: what the meteorology alternative changed since the baseline checkpoint, "
            "factors and links named, grouped into added, changed and removed. Either side is a version or "
            "a model checkpoint.")
    ex.run(["version", "compare", "Baseline CLD", "What-if: add meteorology"])

    ex.note("Switch back to the original and update the version metadata.")
    ex.run(["version", "switch", "main"])
    ex.run(["version", "update", "--name", "Air Quality CLD v1", "--maturity", "signed-off"])
    ex.note("A sign-off covers the model as it was when signed. The version tree shows where each version and "
            "milestone stands; change the model and this version drops back until it is signed again.")
    ex.run(["version", "tree"])

    ex.note("Tag the original as the preferred (canonical) model.")
    ex.run(["version", "preferred", "main"])
    ex.note("Start a new version from a milestone's state, then return to the original.")
    ex.run(["version", "restore", "Baseline CLD", "Restart from baseline",
            "--notes", "Back to the baseline to try a different boundary."])
    ex.run(["version", "switch", "main"])
    ex.run(["version", "tree"])

    # ── Collaboration (sync) ──────────────────────────────────────────
    ex.section("Collaboration (Sync)",
               "Latris projects are git repositories, so sharing is an ordinary "
               "push/pull to a remote you control. Here a local bare repository "
               "stands in for the hosted Latris sync server.")
    from latris.repo import git as _git

    _bare = ex.root.parent / "remote.git"
    _git.init_bare(_bare)
    ex.note("Point the project at the remote, then push the current version.")
    ex.run(["sync", "remote", str(_bare)])
    ex.note("`sync remote` with no URL shows the remote it points at.")
    ex.run(["sync", "remote"])
    ex.run(["sync", "status"])
    ex.run(["sync", "push"])
    ex.note("After pushing, the branch is up to date with the remote.")
    ex.run(["sync", "status"])

    # ── Per-version sync (publish-per-version) ────────────────────────
    ex.note("Sync state is also tracked per version. Once the project is "
            "shared, you publish a single version so collaborators can see it — "
            "explorations stay on your machine until you choose to publish them.")
    _git.set_config(ex.root, "latris.projectid", "demo-project")
    ex.run(["version", "publish", "main"])
    ex.note("Per-version status: the published version is in sync, while the "
            "what-if alternatives remain local until you publish them too.")
    ex.run(["version", "sync-status"])
    ex.note("Publish one of the alternatives, then check status again.")
    ex.run(["version", "publish", "What-if: add meteorology"])
    ex.run(["version", "sync-status"])
    ex.note("'Get latest' brings a published version up to date with the "
            "shared copy (here it is already current).")
    ex.run(["version", "get-latest", "main"])

    # ── Reconcile a diverged version ──────────────────────────────────
    ex.note("If two people change the same version at once, the two lines "
            "diverge. Latris shows the difference and lets you keep one line "
            "while archiving the other — nothing is lost.")
    from latris.operations import sync as _sync
    from latris.operations.nodes import add_node as _add_node

    _collab = ex.root.parent / "collaborator"
    _git.clone(str(_bare), _collab)
    _git.set_config(_collab, "latris.projectid", "demo-project")
    _add_node("Shared-side change", root=_collab)
    _sync.publish_version("main", root=_collab)

    ex.note("Meanwhile we make a different change to the same version; the app "
            "fetches and detects that 'main' has diverged from the shared copy.")
    ex.run(["node", "add", "Our local change"])
    _sync.refresh_sync(root=ex.root)
    ex.run(["version", "sync-status"])
    ex.run(["version", "reconcile-preview", "main"])
    ex.note("Keep our line; the shared copy is archived (kept, not deleted).")
    ex.run(["version", "reconcile", "main", "--keep", "mine"])
    ex.run(["version", "sync-status"])

    ex.note("A collaborator publishes a version of their own. Fetching shows it; `version add` brings it "
            "into your workspace, and `sync pull` merges anything new on the current version.")
    from latris.operations import lineage as _lineage

    _alt, _alt_branch = _lineage.create_alternative("Collaborator's what-if", root=_collab)
    _sync.publish_version("Collaborator's what-if", root=_collab)
    ex.run(["sync", "fetch"])
    ex.run(["version", "sync-status"])
    ex.run(["version", "add", _alt_branch])
    ex.run(["sync", "pull"])

    # ── The hosted service: sign in, share, clone ─────────────────────
    ex.note("The hosted Latris service adds accounts to this: sign in, share a project under a name, and "
            "anyone you add can clone it by that name. Here the test suite's stand-in plays the service "
            "(`tests/sync/fake_control_plane.py`: an in-memory server, a dict for the keyring, a local bare "
            "repository per project), so nothing leaves this machine. Signing in takes two calls: the first "
            "emails a code, the second gives it back.")
    import pytest as _pytest

    from tests.sync.fake_control_plane import GOOD_CODE as _CODE
    from tests.sync.fake_control_plane import SERVER as _SERVER
    from tests.sync.fake_control_plane import SyncWorld as _SyncWorld

    with _pytest.MonkeyPatch.context() as _mp:
        _SyncWorld.install(ex.root.parent, _mp)
        ex.run(["sync", "login", "--email", "demo@example.org", "--server", _SERVER])
        ex.run(["sync", "login", "--email", "demo@example.org", "--code", _CODE, "--server", _SERVER])
        ex.run(["sync", "share", "Air quality"])
        ex.note("Sharing records the owner as the project's first member.")
        ex.run(["sync", "members"])
        ex.note("The owner can turn on a public, read-only link to the project's report, and off again.")
        ex.run(["sync", "link", "on"])
        ex.run(["sync", "report-link"])
        ex.run(["sync", "link", "off"])
        ex.note("On another machine, someone the project is shared with lists what they can open and clones "
                "it by name. What arrives is an ordinary Latris project with every published version and "
                "milestone: `latris predict --version … --milestone …` and `latris.load(folder, …)` work on "
                "it straight away. This is how a pipeline gets a model that was built in the app.")
        ex.run(["sync", "projects"])
        ex.run(["sync", "clone", "Air quality", str(ex.root.parent / "pipeline-checkout")])


_AGENT_ENV = ("LATRIS_AGENT", "AI_AGENT", "CLAUDECODE", "LATRIS_RECORDED_BY_AGENT", "LATRIS_FOR_PERSON",
              "LATRIS_DEFAULT_ORIGIN")


def _clear_agent_env() -> None:
    """Run as a person: the transcript mustn't depend on whether an AI agent ran the example."""
    for var in _AGENT_ENV:
        os.environ.pop(var, None)


def run_worked_example(
    *,
    output_dir: Path | None = None,
    build: Callable[[WorkedExample], None] | None = None,
    demo_dir: Path | None = None,
) -> WorkedExample:
    """Run the full worked example. Returns the WorkedExample for assertions.

    ``build`` replaces ``build_example`` and ``demo_dir`` the fixed project folder,
    for a test that runs a short stretch of it.
    """
    _clear_agent_env()
    # Set up hermetic git identity
    os.environ["GIT_AUTHOR_NAME"] = "Demo Runner"
    os.environ["GIT_AUTHOR_EMAIL"] = "demo@example.invalid"
    os.environ["GIT_COMMITTER_NAME"] = "Demo Runner"
    os.environ["GIT_COMMITTER_EMAIL"] = "demo@example.invalid"

    # A fixed folder, not a random one: its path is printed throughout the transcript.
    demo_dir = demo_dir or Path(tempfile.gettempdir()) / DEMO_DIR_NAME
    lock = claim_demo_dir(demo_dir)
    try:
        root = demo_dir / "air-quality-model"
        ex = WorkedExample(root=root)

        # chdir so CLI commands find the project
        original_cwd = os.getcwd()
        try:
            with deterministic(ex.clock):
                (build or build_example)(ex)
        finally:
            os.chdir(original_cwd)

        # Write transcript
        if output_dir is None:
            output_dir = Path(__file__).parent
        transcript_path = output_dir / "worked_example_output.md"
        ex.write_transcript(transcript_path)
    finally:
        release_demo_dir(demo_dir, lock)

    return ex


if __name__ == "__main__":
    ex = run_worked_example()
    if ex.failures:
        print(f"\n{'='*60}")
        print(f"FAILURES ({len(ex.failures)}):")
        for f in ex.failures:
            print(f"  - {f}")
        raise SystemExit(1)
    else:
        print("\nWorked example completed successfully.")
        print("Transcript written to: worked_example/worked_example_output.md")
