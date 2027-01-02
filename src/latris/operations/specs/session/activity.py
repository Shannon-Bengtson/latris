"""``session activity``."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, field_validator

from latris.operations.spec import Arg, Done, OpContext, Opt, operation, split_commas
from latris.operations.specs.session import BASE, EXAMPLE_SESSION, SESSION_HELP, STEP
from latris.schema.sessions import AnswerForm, Entry, Reasons, Session


class AskInput(BaseModel):
    """One thing asked: a thing in the model and one attribute of it (no target: the model itself), the
    model's structure, or a free question."""

    target: str | None = None
    attribute: str | None = None
    structure: bool = False
    question: str | None = None


class ScaleInput(BaseModel):
    low: float
    high: float
    low_label: str | None = None
    high_label: str | None = None


def _asks(value: Any) -> Any:
    """The command line's form, ``'Workload -> Burnout / polarity'`` (``'/ boundary'`` for the model's
    own), as an ask; one given as an object passes through."""
    if not isinstance(value, list):
        return value
    out = []
    for item in value:
        if isinstance(item, str):
            target, slash, attribute = item.rpartition("/")
            if not slash or not attribute.strip():
                raise ValueError(f"what is asked is '<target> / <attribute>' ('/ <attribute>' for the model's own), "
                                 f"got {item!r}")
            item = {"target": target.strip() or None, "attribute": attribute.strip()}
        out.append(item)
    return out


def _scale(value: Any) -> Any:
    """``'1,5'`` or ``'1=never,5=always'`` as a scale; one given as an object passes through."""
    if not isinstance(value, str):
        return value
    ends = [e.partition("=") for e in value.split(",")]
    if len(ends) != 2:
        raise ValueError(f"a scale is its two ends, 'low,high' or 'low=label,high=label', got {value!r}")
    try:
        low, high = float(ends[0][0]), float(ends[1][0])
    except ValueError:
        raise ValueError(f"a scale's ends are numbers, got {value!r}") from None
    return {"low": low, "high": high, "low_label": ends[0][2].strip() or None, "high_label": ends[1][2].strip() or None}


class SessionActivityInput(BaseModel):
    session: str = Arg(help=SESSION_HELP)
    title: str = Arg(help="What the activity is called.")
    asks: list[AskInput | str] = Opt(
        [], "--ask", help="Something asked, as '<target> / <attribute>': a factor's label, a link as 'From -> To' or "
        "another thing, and one attribute of it ('/ <attribute>' for the model's own). Repeatable.")
    structure: bool = Opt(False, "--structure", help="It asks about the model's structure: which factors and "
                          "links there are.")
    questions: list[str] = Opt([], "--question", help="A free question it asks, in words (repeatable).")
    entry: Entry = Opt("open", "--entry", help="How answers are entered: open, private, or private until you "
                       "reveal them.")
    attributed: bool = Opt(True, "--attributed/--no-attributed", help="Whether each answer is tied to a "
                           "participant (--no-attributed: answers are the group's as a whole).")
    round: int = Opt(1, "--round", help="Which round it is.", ge=1)
    form: AnswerForm = Opt("text", "--form", help="The form an answer takes.")
    scale: ScaleInput | str | None = Opt(None, "--scale", help="A rating's scale: 'low,high', or with what each end "
                                   "means, '1=never,5=always'.")
    options: list[str] = Opt([], "--option", help="An option of a choice (repeatable, or comma-separated).")
    reasons: Reasons = Opt("optional", "--reasons", help="Whether each answer needs its reasons (required), may "
                           "have them (optional), or reasons are kept for the group's answer only (group).")
    rule: str = Opt("none", "--rule", help="How answers combine. Only 'none' for now: each answer stands alone.")

    _ask_text = field_validator("asks", mode="before")(classmethod(lambda cls, v: _asks(v)))
    _scale_text = field_validator("scale", mode="before")(classmethod(lambda cls, v: _scale(v)))
    _options = field_validator("options", mode="before")(classmethod(lambda cls, v: split_commas(v)))


@operation("session.activity", cli="session activity", route=("POST", BASE + "/{session}/activities"),
           step=STEP, mutates=True, output=Session,
           examples=[{"session": EXAMPLE_SESSION, "title": "What is missing?", "structure": True,
                      "questions": ["What would you add?"], "entry": "private-then-reveal"},
                     {"session": EXAMPLE_SESSION, "title": "How sure?", "asks": ["Workload -> Burnout / confidence"],
                      "form": "rating", "scale": "1=not at all,5=certain", "reasons": "required"},
                     {"session": EXAMPLE_SESSION, "title": "Vote", "questions": ["Which first?"], "form": "choice",
                      "options": ["Rota", "Pay"], "attributed": False}])
def activity(inp: SessionActivityInput, ctx: OpContext) -> Done[Session]:
    """Add an activity to a session: what it asks, the form an answer takes, and how answers are entered.

    The settings are the activity's own, because one session mixes them: a private brainstorm, then open
    diagram building, then a vote. It asks about one or more things: an attribute of a thing in the model
    (--ask), the model's structure (--structure), or a question in words (--question)."""
    from latris.operations.sessions.activity import add_activity

    asks = [a.model_dump(exclude_defaults=True) for a in inp.asks if isinstance(a, AskInput)]
    asks += [{"structure": True}] if inp.structure else []
    asks += [{"question": q} for q in inp.questions]
    session, sha = add_activity(
        inp.session, inp.title, asks=asks, entry=inp.entry, attributed=inp.attributed, round=inp.round,
        form=inp.form, scale=inp.scale.model_dump() if isinstance(inp.scale, ScaleInput) else None,
        options=list(inp.options),
        reasons=inp.reasons, rule=inp.rule, root=ctx.root,
    )
    return Done(session, sha)
