"""The session record: who said what, about which part of the model, and why.

A stakeholder workshop, an interview and an expert elicitation are each a **session**: the people who
took part, what they agreed to, and a sequence of **activities**. The settings sit on the activity,
because one session mixes them (a private brainstorm, then open diagram building, then a vote): how
answers are entered, whether an answer is tied to a participant or to the group, what is asked, the
form an answer takes, whether reasons are required, and how answers combine.

What one participant (or the group) said in one activity about one thing asked is a **contribution**:
a kind of provenance entry (``schema/provenance.Contribution``), kept with the other entries. This
module holds the session, the activity and the forms an answer takes; it imports nothing of the
entries, which import the answer from here. Design: docs/engineering/SESSIONS.md.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal, get_args

from pydantic import Field, model_validator

from latris.schema._base import SchemaModel
from latris.schema.attributes import Polarity
from latris.schema.common import HumanActor


class _Base(SchemaModel):
    """Shared base for this module's models (strict; see ``schema._base``)."""


# ── The forms an answer takes ────────────────────────────────────────────

AnswerForm = Literal[
    "text", "number", "probability", "quantiles", "interval", "rating", "choice", "signed-link", "link-weight",
]
ANSWER_FORMS: tuple[str, ...] = get_args(AnswerForm)


class TextAnswer(_Base):
    """Free text: the answer is their words."""

    form: Literal["text"] = "text"
    text: str

    @model_validator(mode="after")
    def _says_something(self) -> TextAnswer:
        if not self.text.strip():
            raise ValueError("an answer in words needs some words")
        return self


class NumberAnswer(_Base):
    """A number."""

    form: Literal["number"] = "number"
    value: float


class ProbabilityAnswer(_Base):
    """A probability, from 0 to 1."""

    form: Literal["probability"] = "probability"
    value: float = Field(ge=0, le=1)


class Quantile(_Base):
    """One quantile of a set: the value the quantity is below with probability ``p``."""

    p: float = Field(gt=0, lt=1)
    value: float


class QuantilesAnswer(_Base):
    """A set of quantiles (say the 5th, 50th and 95th percentiles), in rising order."""

    form: Literal["quantiles"] = "quantiles"
    quantiles: list[Quantile]

    @model_validator(mode="after")
    def _rising(self) -> QuantilesAnswer:
        if len(self.quantiles) < 2:
            raise ValueError("a set of quantiles has at least two")
        ps = [q.p for q in self.quantiles]
        values = [q.value for q in self.quantiles]
        if ps != sorted(set(ps)):
            raise ValueError("quantiles are given in rising order of probability, each once")
        if values != sorted(values):
            raise ValueError("a higher quantile can't have a lower value")
        return self


class IntervalAnswer(_Base):
    """A point with an interval around it: ``low`` ≤ ``value`` ≤ ``high``."""

    form: Literal["interval"] = "interval"
    value: float
    low: float
    high: float

    @model_validator(mode="after")
    def _in_order(self) -> IntervalAnswer:
        if not self.low <= self.value <= self.high:
            raise ValueError("a point with an interval has its point inside the interval: low ≤ value ≤ high")
        return self


class RatingAnswer(_Base):
    """A rating on the activity's stated scale."""

    form: Literal["rating"] = "rating"
    value: float


class ChoiceAnswer(_Base):
    """One of the activity's stated options."""

    form: Literal["choice"] = "choice"
    choice: str


class SignedLinkAnswer(_Base):
    """A link and its sign: more of ``from_id`` means more (``+``) or less (``-``) of ``to_id``."""

    form: Literal["signed-link"] = "signed-link"
    from_id: str
    to_id: str
    polarity: Polarity


class LinkWeightAnswer(_Base):
    """A link and its weight, from -1 to 1."""

    form: Literal["link-weight"] = "link-weight"
    from_id: str
    to_id: str
    weight: float = Field(ge=-1, le=1)


Answer = Annotated[
    TextAnswer | NumberAnswer | ProbabilityAnswer | QuantilesAnswer | IntervalAnswer | RatingAnswer
    | ChoiceAnswer | SignedLinkAnswer | LinkWeightAnswer,
    Field(discriminator="form"),
]
"""An answer as a structured value, in the form its activity asks for."""


# ── What an activity asks ────────────────────────────────────────────────


class Ask(_Base):
    """One thing an activity asks about. Exactly one of three:

    - a thing and one attribute of it (``target_id`` with ``attribute``, as ``schema/targets.py`` names
      them; ``target_id`` is None for an attribute of the model itself);
    - the model's structure (``structure``): which factors and links there are;
    - a free question in words (``question``).

    A contribution says which of its activity's asks it answers by carrying the same four fields."""

    target_id: str | None = None
    attribute: str | None = None
    structure: bool = False
    question: str | None = None

    @model_validator(mode="after")
    def _one_of_three(self) -> Ask:
        about_a_thing = self.attribute is not None
        if self.target_id is not None and not about_a_thing:
            raise ValueError("what is asked about a thing is one attribute of it: give `attribute` with `target_id`")
        if self.question is not None and not self.question.strip():
            raise ValueError("a question needs some words")
        if sum((about_a_thing, self.structure, self.question is not None)) != 1:
            raise ValueError(
                "an activity asks about one attribute of a thing, or the model's structure, or a free question: "
                "exactly one of them"
            )
        return self

    @property
    def key(self) -> tuple[str | None, str | None, bool, str | None]:
        """What tells one ask from another; a contribution's is the ask it answers."""
        return (self.target_id, self.attribute, self.structure, self.question)


# ── The activity ─────────────────────────────────────────────────────────

Entry = Literal["private", "private-then-reveal", "open"]
Reasons = Literal["required", "optional", "group"]


class Scale(_Base):
    """The scale a rating is on: its two ends, and what each end means when the activity says."""

    low: float
    high: float
    low_label: str | None = None
    high_label: str | None = None

    @model_validator(mode="after")
    def _in_order(self) -> Scale:
        if not self.low < self.high:
            raise ValueError("a scale's low end is below its high end")
        return self


class ActivityResult(_Base):
    """What an activity's answers came to: the rule that combined them, the contributions it used, the
    value and when. Nothing writes one until a rule is built; it is here so the stored shape is whole."""

    rule: str
    contribution_ids: list[str] = Field(default_factory=list)
    value: Answer
    at: datetime


class SessionActivity(_Base):
    """One activity of a session, with its own settings.

    ``entry`` is how answers are entered: ``private`` (nobody sees another's answer), ``private-then-
    reveal`` (private until the facilitator reveals them; ``revealed_at`` says when) or ``open``.
    ``attributed`` is whether an answer is tied to a participant, or to the group as a whole.
    ``reasons`` is whether each answer must come with its reasons (``required``), may (``optional``), or
    reasons are kept for the group's answer only (``group``). ``rule`` names how answers combine; only
    ``none`` exists until rules are built, and ``result`` stays empty until one records it."""

    id: str
    title: str
    entry: Entry = "open"
    revealed_at: datetime | None = None
    attributed: bool = True
    round: int = Field(default=1, ge=1)
    asks: list[Ask]
    form: AnswerForm = "text"
    scale: Scale | None = None  # a rating's scale
    options: list[str] = Field(default_factory=list)  # a choice's options
    reasons: Reasons = "optional"
    rule: str = "none"
    result: ActivityResult | None = None

    @model_validator(mode="after")
    def _well_formed(self) -> SessionActivity:
        if not self.title.strip():
            raise ValueError("an activity needs a title")
        if not self.asks:
            raise ValueError("an activity asks something: a thing's attribute, the model's structure or a question")
        keys = [a.key for a in self.asks]
        if len(set(keys)) != len(keys):
            raise ValueError("an activity asks each thing once")
        if self.revealed_at is not None and self.entry != "private-then-reveal":
            raise ValueError("only a private-then-reveal activity is revealed")
        if (self.form == "rating") != (self.scale is not None):
            raise ValueError("a rating needs its scale, and only a rating has one")
        if (self.form == "choice") != bool(self.options):
            raise ValueError("a choice needs its options, and only a choice has them")
        if len(set(self.options)) != len(self.options) or any(not o.strip() for o in self.options):
            raise ValueError("a choice's options are each named once")
        return self

    @property
    def hidden(self) -> bool:
        """Whether a screen shows only that answers exist, not what they say: private until revealed,
        and not revealed yet."""
        return self.entry == "private-then-reveal" and self.revealed_at is None


# ── The session ──────────────────────────────────────────────────────────

People = Literal["named", "labelled"]
ShownParticipants = Literal["names", "labels", "hidden"]
ShownAnswers = Literal["names", "labels", "unattributed"]
SessionPhase = Literal["open", "closed"]


class Participant(_Base):
    """Someone who took part. In a named session they have a ``name`` and may have an affiliation and
    credentials; in a labelled one they have a ``label`` ("Participant 3") and may have a ``role`` in
    plain words ("a farmer"), and no name is written anywhere in the project's files."""

    id: str
    name: str | None = None
    affiliation: str | None = None
    credentials: str | None = None
    label: str | None = None
    role: str | None = None

    @model_validator(mode="after")
    def _named_or_labelled(self) -> Participant:
        if bool(self.name) == bool(self.label):
            raise ValueError("a participant has a name (a named session) or a label (a labelled one), not both")
        if self.label and (self.affiliation or self.credentials):
            raise ValueError("a labelled participant has a role in plain words, not an affiliation or credentials")
        if self.name and self.role:
            raise ValueError("a role in plain words is a labelled participant's: a named one has an affiliation")
        return self

    @property
    def called(self) -> str:
        """What the session calls them: the name, or the label."""
        return self.name or self.label or ""


class Shown(_Base):
    """What a report may show of a session: the participant list, and who gave each answer."""

    participants: ShownParticipants = "hidden"
    answers: ShownAnswers = "unattributed"


class Consent(_Base):
    """What the participants agreed to, in words; whether they may be named in outputs; and the date
    until which an answer can be withdrawn, when there is one."""

    terms: str
    named: bool = False
    withdraw_until: date | None = None

    @model_validator(mode="after")
    def _says_something(self) -> Consent:
        if not self.terms.strip():
            raise ValueError("consent is what the participants agreed to, in words")
        return self


class Session(_Base):
    """A session: the anchor of everything said in it. Its changes are in git's history (each commit a
    session command makes carries a ``Session: <id>`` trailer), and who recorded what and when come from
    those commits: the record stores neither twice.

    ``protocol`` is the method's name (``custom`` until protocols exist). ``phase`` rather than
    ``status``, which stays the maturity ladder's word. Either ``notes`` or ``notes_file`` (a path
    relative to the project, which must exist), not both."""

    id: str
    title: str
    dates: list[date]
    facilitator: HumanActor
    protocol: str = "custom"
    phase: SessionPhase = "open"
    people: People = "named"
    participants: list[Participant] = Field(default_factory=list)
    report: Shown = Field(default_factory=Shown)
    consent: Consent | None = None
    notes: str | None = None
    notes_file: str | None = None
    activities: list[SessionActivity] = Field(default_factory=list)

    @model_validator(mode="after")
    def _well_formed(self) -> Session:
        if not self.title.strip():
            raise ValueError("a session needs a title")
        if not self.dates:
            raise ValueError("a session was held on at least one date")
        if self.dates != sorted(set(self.dates)):
            raise ValueError("a session's dates are in order, each once")
        if self.notes is not None and self.notes_file is not None:
            raise ValueError("a session has notes or a notes file, not both")
        for p in self.participants:
            if self.people == "named" and not p.name:
                raise ValueError("every participant of a named session has a name")
            if self.people == "labelled" and not p.label:
                raise ValueError("a labelled session writes no name: every participant has a label")
        called = [p.called.casefold() for p in self.participants]
        if len(set(called)) != len(called):
            raise ValueError("two participants can't be called the same")
        if len({p.id for p in self.participants}) != len(self.participants):
            raise ValueError("two participants can't have the same ID")
        if len({a.id for a in self.activities}) != len(self.activities):
            raise ValueError("two activities can't have the same ID")
        names = "names" in (self.report.participants, self.report.answers)
        if names and self.people == "labelled":
            raise ValueError("a labelled session has no names to show: a report shows labels, or less")
        if names and self.consent is not None and not self.consent.named:
            raise ValueError("the consent recorded says participants may not be named in outputs: "
                             "a report shows labels, or less")
        return self

    def participant(self, participant_id: str) -> Participant | None:
        return next((p for p in self.participants if p.id == participant_id), None)

    def activity(self, activity_id: str) -> SessionActivity | None:
        return next((a for a in self.activities if a.id == activity_id), None)


class SessionLog(_Base):
    """Every session of a project (``provenance/sessions.yaml``)."""

    entries: list[Session] = Field(default_factory=list)
