"""Provenance entries: notes about a target, and the logs that hold them.

An entry is evidence, an assumption, a decision, an exclusion, a question, a challenge, a
sign-off or a contribution to a session. They share one base, ``Entry``: what it
is about, what it says, who is responsible for it, and how it stopped standing, on top of the
provenance fields every thing carries. Design: docs/engineering/PROVENANCE.md → "Entries".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import ClassVar, Literal

from pydantic import Field, model_validator

from latris.schema._base import SchemaModel
from latris.schema.common import (
    AIActor,
    HumanActor,
    Provenanced,
    QuoteLocation,
    SourceAccess,
    SupportVerdict,
    now_utc,
)
from latris.schema.model_tests import Observation
from latris.schema.sessions import Answer


class _Base(SchemaModel):
    """Shared base for this module's models (strict; see ``schema._base``)."""


class Closure(_Base):
    """How an entry stopped standing: what happened to it, why, who said so and when."""

    outcome: str  # one of the entry kind's OUTCOMES
    rationale: str = ""
    author: HumanActor
    at: datetime = Field(default_factory=now_utc)


class Entry(Provenanced):
    """A note about a target. The base of every kind of entry.

    ``target_id`` is the thing it is about (``schema/targets.py``), or None for the model as a whole;
    ``attribute`` narrows it to one claim about that thing. ``author`` is the responsible person,
    always; when an AI agent did the writing, ``origin`` is ``ai-proposed`` and ``agent`` names it.
    An entry stands until it is closed: ``closed`` keeps the outcome and the reason, and the entry
    stays on record."""

    OUTCOMES: ClassVar[tuple[str, ...]] = ()  # how this kind of entry can be closed
    REQUIRES_RATIONALE: ClassVar[bool] = False

    id: str
    target_id: str | None = None
    attribute: str | None = None
    statement: str
    author: HumanActor
    agent: str | None = None
    closed: Closure | None = None

    @model_validator(mode="after")
    def _well_formed(self) -> Entry:
        kind = type(self).__name__.lower()
        if self.REQUIRES_RATIONALE and not self.rationale.strip():
            raise ValueError(f"a {kind} needs a rationale: without one it says nothing")
        if self.closed is not None and self.closed.outcome not in self.OUTCOMES:
            raise ValueError(f"a {kind} is closed as one of {', '.join(self.OUTCOMES)}, not {self.closed.outcome!r}")
        return self

    @property
    def stands(self) -> bool:
        """Whether the entry is still open: nobody has closed it."""
        return self.closed is None


class Evidence(Entry):
    """A source, or a dataset, bears on a claim: a citation on one (target, attribute) pair.
    ``statement`` is what it is cited for, in the citer's words (it may be empty); ``rationale`` is the
    reasoning behind the verdict, one line per check.

    It names exactly one of the two: ``bibkey``, a source in the library, or ``dataset_id``, a dataset
    in the project. Evidence from a dataset also says which columns it rests on, what was measured
    (``statistic``: a correlation, a column standing for the factor) and what it came to (``value``).

    A citation is on a claim, never on a thing as a whole, so ``attribute`` is always set. With no
    ``target_id`` it is about the model.

    Its own axes say what was read and what was found, which the provenance fields can't:

    - ``origin`` (the shared block): who attached it (a person, or an AI's proposal)
    - ``source_access``: what the citer actually saw
    - ``support_verdict``: whether the source backs the specific claim
    - ``quote`` + ``quote_location``: the supporting passage, word for word

    ``stance`` says what the citation is offered as (for the claim or against it);
    ``support_verdict`` stays the result of someone reading the source, so citing a source as
    "against" never counts as checking it. ``quote_verified`` says whether a check's quote was found
    in the stored text of the source (None: no quote).

    ``checked`` is written by a person's citation check and by nothing else: reading the source and
    recording a verdict is the check (PROVENANCE.md → "One ladder"). Evidence is never closed: a
    citation that is wrong is removed.
    """

    attribute: str  # type: ignore[assignment]  # evidence is always on a claim
    statement: str = ""
    bibkey: str = ""
    dataset_id: str | None = None
    column_names: list[str] = Field(default_factory=list)
    statistic: str | None = None
    value: str | None = None

    # Audit axes
    source_access: SourceAccess = "title_only"
    support_verdict: SupportVerdict = "unverified"
    stance: Literal["for", "against"] = "for"
    quote: str | None = None
    quote_location: QuoteLocation | None = None
    quote_verified: bool | None = None

    @model_validator(mode="after")
    def _one_source(self) -> Evidence:
        if bool(self.bibkey) == bool(self.dataset_id):
            raise ValueError("evidence names one source or one dataset: give `bibkey` or `dataset_id`, not both")
        if self.bibkey and (self.column_names or self.statistic or self.value):
            raise ValueError("columns, a statistic and a value belong to evidence from a dataset")
        return self

    @property
    def from_dataset(self) -> bool:
        """Whether a dataset, not a source in the library, is what bears on the claim."""
        return self.dataset_id is not None

    @property
    def is_against(self) -> bool:
        """Evidence against the claim: cited as against it, or checked and found to contradict it."""
        return self.stance == "against" or self.support_verdict == "contradicts"

    @property
    def notes(self) -> str:
        """What a reader is shown beside the citation: the citer's note, then each check's reasoning."""
        return "\n".join(t for t in (self.statement, self.rationale) if t)


class EvidenceLog(_Base):
    entries: list[Evidence] = Field(default_factory=list)

    @property
    def citations(self) -> list[Evidence]:
        """The evidence that cites a source in the library (the rest cites a dataset)."""
        return [e for e in self.entries if not e.from_dataset]

    @property
    def from_data(self) -> list[Evidence]:
        """The evidence that cites a dataset."""
        return [e for e in self.entries if e.from_dataset]


class Assumption(Entry):
    """This is taken as true without being shown."""

    OUTCOMES = ("withdrawn",)


class AssumptionLog(_Base):
    entries: list[Assumption] = Field(default_factory=list)


class Decision(Entry):
    """An unforced choice taken during modelling — e.g. 'chose not to include X'."""

    OUTCOMES = ("reversed",)
    REQUIRES_RATIONALE = True


class DecisionLog(_Base):
    entries: list[Decision] = Field(default_factory=list)


class Signoff(Entry):
    """A named person, with a role, formally accepts a thing: the top rung of the ladder.

    ``statement`` says what is accepted (its scope) and ``rationale`` holds the signer's notes. It
    stands while the thing is as it was when signed (``fingerprint``, ``operations/maturity.py``) and
    it hasn't been closed as withdrawn. A thing with a standing sign-off is signed off; nothing else
    says so."""

    OUTCOMES = ("withdrawn",)

    statement: str = "Model"
    role: str = "Reviewer"
    signed_at: datetime = Field(default_factory=now_utc)
    fingerprint: str = ""  # the state of the thing it covered; empty when none was recorded
    # The state of the model's tests when it was given ("3 tests: 2 passed, 1 waived. Failures accepted
    # by …"); None on a sign-off recorded before tests were.
    tests: str | None = None


class SignoffLog(_Base):
    entries: list[Signoff] = Field(default_factory=list)


class Question(Entry):
    """This isn't settled: open until it is answered or abandoned. ``closed.rationale`` is the answer."""

    OUTCOMES = ("answered", "abandoned")

    # What raised the question, when latris raised it rather than a person: "polarity_reason" is a link whose
    # sign changed under a written reason. latris answers such a question itself once the reason is edited or
    # removed (operations/view_attributes.py).
    # "test_outcome" is a test that failed or could not decide; latris answers it once the test passes or a
    # person accepts the failure (operations/model_tests.py).
    concerns: Literal["polarity_reason", "test_outcome"] | None = None


class QuestionLog(_Base):
    entries: list[Question] = Field(default_factory=list)


class Exclusion(Entry):
    """Scope boundary / negative claim / validity-limit statement: this was left out on purpose."""

    OUTCOMES = ("lifted",)
    REQUIRES_RATIONALE = True


class ExclusionLog(_Base):
    entries: list[Exclusion] = Field(default_factory=list)


ChallengeState = Literal[
    "open",
    "retained-unchanged",
    "retained-with-caveat",
    "modified",
    "split",
    "removed",
    "unresolved",
]


class ConversationTurn(_Base):
    """One exchange in a challenge or AI-mediated discussion."""

    speaker: HumanActor | AIActor
    message: str
    at: datetime = Field(default_factory=now_utc)


class Challenge(Entry):
    """Someone disputes a thing, or one claim about it (``attribute``). ``statement`` is the argument.

    It is closed by what happened to the thing challenged; ``state`` reads that outcome, or ``open``."""

    OUTCOMES = ("retained-unchanged", "retained-with-caveat", "modified", "split", "removed", "unresolved")

    conversation: list[ConversationTurn] = Field(default_factory=list)

    @property
    def state(self) -> ChallengeState:
        return self.closed.outcome if self.closed else "open"  # type: ignore[return-value]


class ChallengeLog(_Base):
    entries: list[Challenge] = Field(default_factory=list)


class Contribution(Entry):
    """What one participant, or the group, said in one activity of a session about one thing it asks
    (``schema/sessions.py``; docs/engineering/SESSIONS.md).

    ``statement`` is their words and ``rationale`` their reasons; ``answer`` is what they said as a
    structured value, in the form the activity asks for. ``author`` is the responsible person who
    recorded it, and ``agent`` the AI that relayed it when one did (its origin is then ``ai-proposed``,
    and it stays unchecked until a person confirms it). ``participant_id`` is who said it, by their ID
    in that session; None is the group as a whole. ``structure`` and ``question`` say, with the
    ``target_id`` and ``attribute`` every entry has, which of the activity's asks it answers.

    It is closed, never edited or removed: ``withdrawn`` (the person took it back), ``excluded`` (left
    out of any combination, with the reason) or ``superseded`` (they answered again)."""

    OUTCOMES = ("withdrawn", "excluded", "superseded")

    statement: str = ""
    session_id: str
    activity_id: str
    participant_id: str | None = None
    round: int = Field(default=1, ge=1)
    structure: bool = False
    question: str | None = None
    answer: Answer

    @property
    def ask_key(self) -> tuple[str | None, str | None, bool, str | None]:
        """Which of its activity's asks it answers (``schema/sessions.Ask.key``)."""
        return (self.target_id, self.attribute, self.structure, self.question)


class ContributionLog(_Base):
    entries: list[Contribution] = Field(default_factory=list)


class Prediction(_Base):
    """A test against an outcome: a claim about the world, written down before the outcome is known and
    checked when it arrives (MODEL_TESTING.md → "Tests against outcomes").

    The statement and horizon are enough. A claim said in numbers can be scored: a ``value``, an interval
    (``low`` to ``high``), or the ``probability`` that the statement comes true; ``observe`` is the model
    output it concerns, and ``due`` the date by which the outcome should be known."""

    id: str
    statement: str
    horizon: str  # e.g. "6 months", "by 2027-Q1"; free-form to keep the schema loose
    author: HumanActor
    agent: str | None = None  # the AI agent that wrote it down, when one did
    observe: Observation | None = None
    value: float | None = None
    low: float | None = None
    high: float | None = None
    units: str | None = None  # of the value or interval: the output's own, or as stated
    probability: float | None = None
    due: date | None = None
    resolution: Literal["pending", "confirmed", "refuted", "superseded"] = "pending"
    resolution_notes: str | None = None
    observed: float | None = None  # what the claimed quantity turned out to be
    resolved_at: datetime | None = None
    resolved_by: HumanActor | None = None
    resolved_agent: str | None = None  # the AI agent that recorded the outcome, when one did
    # What the model gave for ``observe`` when the claim was written, in the model's own units; None when
    # the claim names no output or the model could not be read then.
    model_said: float | None = None
    model_said_units: str | None = None

    @model_validator(mode="after")
    def _one_claim(self) -> Prediction:
        if self.probability is not None:
            if not 0 <= self.probability <= 1:
                raise ValueError("a probability is between 0 and 1")
            if (self.value, self.low, self.high) != (None, None, None):
                raise ValueError("a claim is a probability that the statement comes true, or a value or "
                                 "interval for a quantity, not both")
        if self.low is not None and self.high is not None and self.low > self.high:
            raise ValueError("an interval's lower end is at or below its upper end")
        return self


class PredictionLog(_Base):
    entries: list[Prediction] = Field(default_factory=list)


@dataclass(frozen=True)
class EntryKind:
    """One kind of entry: its name (also the kind of its IDs), its model, the log that holds it and the
    ``ProjectPaths`` property of that log's file. Every kind lives in ``provenance/``, one file each."""

    name: str
    model: type[Entry]
    log: type[_Base]
    file: str
    words: str  # for a reader, with its article: "an assumption"
    heading: str  # the plural a list of them is headed with: "Assumptions"


ENTRY_KINDS: tuple[EntryKind, ...] = (
    EntryKind("evidence", Evidence, EvidenceLog, "evidence_yaml", "a citation", "Evidence"),
    EntryKind("assumption", Assumption, AssumptionLog, "assumptions_yaml", "an assumption", "Assumptions"),
    EntryKind("decision", Decision, DecisionLog, "decisions_yaml", "a decision", "Decisions"),
    EntryKind("exclusion", Exclusion, ExclusionLog, "exclusions_yaml", "an exclusion", "Exclusions"),
    EntryKind("question", Question, QuestionLog, "questions_yaml", "a question", "Questions"),
    EntryKind("challenge", Challenge, ChallengeLog, "challenges_yaml", "a challenge", "Challenges"),
    EntryKind("signoff", Signoff, SignoffLog, "signoffs_yaml", "a sign-off", "Sign-offs"),
    EntryKind("contribution", Contribution, ContributionLog, "contributions_yaml", "a contribution to a session",
              "Contributions"),
)

ENTRY_VERBS: tuple[str, ...] = ("add", "list", "show", "edit", "close", "remove")
"""What can be done to an entry of any kind, under the same names on every surface."""

VERBS_NOT_FOR: dict[tuple[str, str], str] = {
    ("evidence", "close"): "a citation that is wrong is removed; one that is right stands",
    ("signoff", "edit"): "a sign-off is a signature: withdraw it and sign again",
    ("contribution", "add"): "it is an answer given in a session's activity: record it with `latris session answer`",
    ("contribution", "edit"): "it is what someone said: they answer again, and the earlier answer is superseded",
    ("contribution", "remove"): "what was said in a session stays on record: close it as withdrawn or excluded",
}
"""The verbs a kind doesn't have, each with the reason. Everything else in ``ENTRY_VERBS`` × ``ENTRY_KINDS``
exists (tests/cli/test_entry_verbs.py)."""


def entry_kind(model: type[Entry]) -> EntryKind:
    """The registered kind of an entry model."""
    return next(k for k in ENTRY_KINDS if k.model is model)


def entry_kind_named(name: str) -> EntryKind:
    """The kind with this name ("assumption"); ValueError naming the kinds otherwise."""
    for kind in ENTRY_KINDS:
        if kind.name == name:
            return kind
    raise ValueError(f"no kind of entry is called {name!r}. The kinds: {', '.join(k.name for k in ENTRY_KINDS)}.")
