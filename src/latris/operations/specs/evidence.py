"""Evidence: a citation attached to a claim, a source or a dataset, and whether the source supports it
(``latris evidence …``, ``/api/evidence``)."""

from __future__ import annotations

from pydantic import BaseModel, field_validator

from latris.operations.spec import Arg, Done, OpContext, Opt, operation
from latris.operations.specs._entries import entry_verbs, example_id, rationale_opt
from latris.schema import Evidence

BASE = "/api/evidence"
STEP = "evidence"
TARGET_HELP = "Factor (label or ID) or link (\"From -> To\" or edge ID). Omit for the model."

# What a reader calls each verdict → the stored value. The stored values are accepted too.
VERDICTS = {
    "supports": "supports",
    "against": "contradicts",
    "off-topic": "orthogonal",
    "too-little": "insufficient_extract",
    "unchecked": "unverified",
}


class EvidenceAddInput(BaseModel):
    target: str | None = Arg(None, help=TARGET_HELP)
    attribute: str | None = Arg(None, help="Attribute name (e.g. description, polarity). With --dataset and none, "
                                           "the claim is that the thing belongs in the model.")
    bibkey: str | None = Arg(None, help="Existing reference key (or `--dataset` for evidence from data).")
    dataset: str | None = Opt(None, "--dataset", help="A dataset in the project (name or ID) that bears on the "
                                                      "claim, in place of a source.")
    columns: list[str] = Opt([], "--column", help="With --dataset: a column it rests on (repeatable).")
    statistic: str | None = Opt(None, "--statistic", help="With --dataset: what was measured (e.g. pearson).")
    value: str | None = Opt(None, "--value", help="With --dataset: what it came to (e.g. \"r=0.72\").")
    verified_by: str | None = Opt(
        None, "--verified-by", help="human | ai — who attached the citation (default: human; ai when an AI agent "
        "runs this). Whether the source supports the claim is recorded separately, with `latris evidence check`.")
    statement: str | None = Opt(None, "--statement", "-s", help="What the source is cited for, in your words.")
    rationale: str | None = rationale_opt("With --dataset: why the data bears on the claim.")
    contradicts: bool = Opt(False, "--contradicts", help="The source argues against this claim (evidence against, "
                                                         "not for).")


@operation("evidence.add", cli="evidence add", route=("POST", BASE), step=STEP, mutates=True, output=Evidence,
           examples=[{"target": "Workload -> Burnout", "attribute": "polarity", "bibkey": "lee2019",
                      "statement": "Hours and exhaustion rise together."},
                     {"target": "Workload", "attribute": "description", "dataset": "roster", "columns": ["hours"],
                      "statistic": "mean", "value": "31"}])
def add(inp: EvidenceAddInput, ctx: OpContext) -> Done[Evidence]:
    """Attach a citation to a (target, attribute) pair: a source, or with --dataset a dataset.

    Sources against a link go on the same link with ``--contradicts``; reports then show the evidence for and
    against it.
    """
    from latris.operations import evidence

    if inp.dataset:
        if inp.bibkey:
            raise ValueError("Give a reference key or --dataset, not both.")
        link, sha = evidence.add_data_evidence(
            inp.target, inp.dataset, attribute=inp.attribute, column_names=inp.columns, statistic=inp.statistic,
            value=inp.value, statement=inp.statement, rationale=inp.rationale, root=ctx.root)
        return Done(link, sha)
    if not inp.bibkey:
        raise ValueError("Name the source: a reference key, or --dataset for a dataset in the project.")
    by = ctx.by(inp.verified_by)
    if by not in {"human", "ai"}:
        raise ValueError("--verified-by must be 'human' or 'ai'.")
    link, sha = evidence.add_evidence(inp.target, inp.attribute or "description", inp.bibkey,
                                      verified_by=by,  # type: ignore[arg-type]
                                      notes=inp.statement, contradicts=inp.contradicts, root=ctx.root)
    return Done(link, sha)


class EvidenceCheckInput(BaseModel):
    target: str | None = Arg(help=TARGET_HELP)
    attribute: str = Arg(help="Attribute the citation is on (e.g. polarity).")
    bibkey: str = Arg(help="Reference key of the citation.")
    verdict: str = Arg(help="supports | against | off-topic | too-little (the text seen was too short to tell) | "
                            "unchecked.")
    rationale: str = rationale_opt("What the source says, in a sentence.", required=True)
    quote: str | None = Opt(None, "--quote", help="A passage copied from the source (20+ characters). It is looked "
                            "up in the text Latris holds for the source (`ref snapshot`, `ref fetch`, the abstract); "
                            "an AI's quote that isn't found is refused.")
    by: str | None = Opt(None, "--by", help="human | ai — who read the source (default: human; "
                                                               "ai when an AI agent runs this).")

    @field_validator("verdict", mode="before")
    @classmethod
    def _verdict(cls, value: object) -> object:
        if isinstance(value, str) and value in VERDICTS:
            return VERDICTS[value]
        if value not in VERDICTS.values():
            raise ValueError(f"verdict must be one of: {', '.join(VERDICTS)}")
        return value


@operation("evidence.check", cli="evidence check", route=("POST", f"{BASE}/check"), step=STEP, mutates=True,
           person=True, output=Evidence,
           examples=[{"target": "Workload -> Burnout", "attribute": "polarity", "bibkey": "smith2020",
                      "verdict": "supports", "rationale": "It reports the same rise."},
                     {"target": "Workload -> Burnout", "attribute": "polarity", "bibkey": "smith2020",
                      "verdict": "off-topic", "rationale": "It is about pay."}])
def check(inp: EvidenceCheckInput, ctx: OpContext) -> Done[Evidence]:
    """Record whether a source actually supports the claim it's cited for.

    Attaching a citation (`evidence add`) records only that it was attached; reports count it as "not yet
    checked against the source" until someone reads the source and runs this. An AI agent that read the source
    passes `--by ai`, and for `supports` a `--quote` copied from text Latris holds (save what you read with
    `latris ref snapshot` first). The report says what each check rests on: the full text, an excerpt, or the
    abstract. A person's check is the default; their quote is recorded even when Latris doesn't hold the text,
    marked as not found.
    """
    from latris.operations import evidence

    by = ctx.by(inp.by)
    if by not in {"human", "ai"}:
        raise ValueError("--by must be 'human' or 'ai'.")
    if by == "human":
        ctx.require_person("A check --by human")
    link, sha = evidence.set_evidence_support_verdict(
        inp.target, inp.attribute, inp.bibkey, new_verdict=inp.verdict,  # type: ignore[arg-type]
        rationale=inp.rationale, quote=inp.quote, checked_by=by, root=ctx.root)  # type: ignore[arg-type]
    return Done(link, sha)


class EvidenceRemoveInput(BaseModel):
    target: str | None = Arg(None, help="The citation's ID; or the factor or link it is on, followed by the "
                                        "attribute and the source (or --dataset).")
    attribute: str | None = Arg(None, help="Attribute the citation is on (e.g. polarity).")
    bibkey: str | None = Arg(None, help="Reference key of the citation.")
    dataset: str | None = Opt(None, "--dataset", help="Data evidence: the dataset (name or ID) it rests on.")
    columns: list[str] = Opt([], "--column", help="With --dataset: the columns it rests on (repeatable).")
    rationale: str | None = rationale_opt("Why (kept in the history).")


@operation("evidence.remove", cli="evidence remove", route=("POST", f"{BASE}/remove"), step=STEP, mutates=True,
           output=Evidence,
           examples=lambda: [{"target": "Workload -> Burnout", "attribute": "polarity", "bibkey": "smith2020",
                              "rationale": "Wrong link."},
                             {"target": example_id("evidence")},
                             {"target": "Burnout", "dataset": "roster", "columns": ["exhaustion"]}])
def remove(inp: EvidenceRemoveInput, ctx: OpContext) -> Done[Evidence]:
    """Detach a citation from a claim, as a recorded change: by its ID, by claim and source, or with --dataset
    the data evidence on a thing (or the model) by dataset and columns."""
    from latris.operations import evidence

    if inp.dataset:
        link, sha = evidence.remove_data_evidence(inp.target, inp.dataset, column_names=inp.columns,
                                                  rationale=inp.rationale, root=ctx.root)
    else:
        link, sha = evidence.remove_evidence(inp.target, inp.attribute, inp.bibkey, rationale=inp.rationale,
                                             root=ctx.root)
    return Done(link, sha)


entry_verbs("evidence", BASE, STEP)
