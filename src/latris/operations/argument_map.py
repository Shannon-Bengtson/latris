"""Argument maps — does the conclusion stand, and what does it rest on?

An argument laid out as claims and the links between them (Toulmin 1958;
IBIS, Kunz & Rittel 1970; design in ``docs/engineering/ARGUMENT_MAP.md``):
one **conclusion**, the **claims** offered for and against it, and the
objections and answers to those. A link from a premise to a claim
**supports** or **attacks** it; premises sharing a **reason** work only
together (a linked argument), separate reasons each stand alone. A link can
carry its warrant and qualifier.

Evaluation is grounded labelling (Dung 1995) extended to support (bipolar
argumentation, Cayrol & Lagasquie-Schiex 2005), to a fixed point: a claim is
**in** when every attack on it fails and it has a reason whose premises are
all in — or is a premise taken as given (not argued further, not rejected,
its sources not against it); **out** when an attack on it succeeds, a person
rejected it, or every reason offered for it fails; otherwise **undecided**.
An open challenge on a link is an objection to the inference itself
(Pollock's undercutter): the reason or attack it carries counts for nothing
until the challenge is resolved. A claim's grounds are its ordinary
citations, read as checked, cited, contested or unsourced.

The analysis gives the conclusion's status and the reasons it stands on,
unanswered objections, the **linchpins** — premises whose rejection would
stop it standing — and what the premises rest on: checked sources, unchecked
ones, a person's acceptance, or nothing. An objection that is out only
because a person rejected it is **dismissed**, not answered: that rejection
is among what the conclusion rests on, and a linchpin when withdrawing it
would stop the conclusion standing.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from latris.operations._actor import with_check
from latris.operations._resolve import resolve_target
from latris.operations._view_store import ViewStore, replace_entry, resolve_factor
from latris.operations.checks.problem import Problem
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model
from latris.schema import Substrate
from latris.schema.argument_map import (
    ARGUMENT_ELEMENTS,
    QUALIFIERS,
    RELATIONS,
    ArgumentClaimEntry,
    ArgumentClaimSet,
    ArgumentLinkEntry,
    ArgumentLinkSet,
)
from latris.schema.common import ProvenanceOrigin

MODEL_TYPE = "argument_map"
IN, OUT, UNDECIDED = "in", "out", "undecided"
OPEN_CHALLENGE = ("open", "unresolved")
_UNSET = object()

_store = ViewStore(MODEL_TYPE, ARGUMENT_ELEMENTS)


def get_elements(*, root: Path | None = None) -> dict[str, str]:
    return _store.roles(root)


def get_links(*, root: Path | None = None) -> ArgumentLinkSet:
    return _store.load(root, "link", ArgumentLinkSet)


def get_claims(*, root: Path | None = None) -> ArgumentClaimSet:
    return _store.load(root, "claim", ArgumentClaimSet)


# ── writes ───────────────────────────────────────────────────────────


def set_element(target: str, element: str, *, root: Path | None = None) -> tuple[str, str]:
    from latris.operations.view_roles import set_role

    if element not in ARGUMENT_ELEMENTS:
        raise ValueError(f"{element!r} is not an argument-map element. Elements: {', '.join(ARGUMENT_ELEMENTS)}")
    return set_role(target, MODEL_TYPE, element, root=root)


def set_link(
    link: str,
    *,
    relation: str | object = _UNSET,
    reason: str | None | object = _UNSET,
    warrant: str | None | object = _UNSET,
    qualifier: str | None | object = _UNSET,
    notes: str | None | object = _UNSET,
    origin: ProvenanceOrigin | object = _UNSET,
    source_id: str | None | object = _UNSET,
    checked: bool | object = _UNSET,
    root: Path | None = None,
) -> tuple[ArgumentLinkEntry, str]:
    """Say how a premise bears on a claim ('Premise -> Claim'): supports or attacks, the reason it belongs to,
    its warrant and qualifier. Only what's given changes."""
    paths = require_project(root)
    sub = load_model(Substrate, paths.conceptual_yaml)
    eid = resolve_target(link, sub)
    e = next((x for x in sub.edges if x.id == eid), None)
    if e is None:
        raise ValueError(f"{link!r} is a factor; a link is written 'Premise -> Claim'")
    el = get_elements(root=paths.root)
    labels = {x.id: x.label for x in sub.entities}
    for end in (e.from_id, e.to_id):
        if el.get(end) not in ("claim", "conclusion"):
            raise ValueError(f"{labels[end]} isn't a claim in the argument map (`latris argument element "
                             f"<factor> claim`)")
    if el.get(e.from_id) == "conclusion":
        raise ValueError(f"{labels[e.from_id]} is the conclusion: it is argued for, not offered for another claim")
    if relation is not _UNSET and relation not in RELATIONS:
        raise ValueError(f"{relation!r} isn't a relation: {' or '.join(RELATIONS)}")
    if qualifier not in (_UNSET, None) and qualifier not in QUALIFIERS:
        raise ValueError(f"{qualifier!r} isn't a qualifier: {', '.join(QUALIFIERS)}")
    store = get_links(root=paths.root)
    current = next((x for x in store.entries if x.target_id == eid), None)
    given = {"relation": relation, "reason": reason, "warrant": warrant, "qualifier": qualifier, "notes": notes,
             "origin": origin, "source_id": source_id, "checked": checked}
    changed = {k: v for k, v in given.items() if v is not _UNSET}
    if not changed:
        raise ValueError("nothing to set: give a relation, reason, warrant, qualifier, notes or source")
    entry = ArgumentLinkEntry.model_validate({**(current.model_dump() if current else {"target_id": eid}),
            **with_check(paths.root, changed)})
    replace_entry(store, entry)
    sha = _store.save(paths, "link", store,
                      subject=f"Argument: {labels[e.from_id]} {entry.relation} {labels[e.to_id]}"
                              + (f" ({', '.join(k for k in changed if k != 'relation')})"
                                 if set(changed) - {"relation"} else ""),
                      body=f"edge: {eid}\n" + "\n".join(f"{k}: {v}" for k, v in changed.items()))
    return entry, sha


def set_claim(
    target: str,
    *,
    assessment: str | None | object = _UNSET,
    rationale: str | None | object = _UNSET,
    origin: ProvenanceOrigin | object = _UNSET,
    source_id: str | None | object = _UNSET,
    checked: bool | object = _UNSET,
    root: Path | None = None,
) -> tuple[ArgumentClaimEntry, str]:
    """A person's assessment of a claim — accepted or rejected (None: not assessed) — with the rationale."""
    paths = require_project(root)
    tid, label = resolve_factor(paths, target, link_error=f"{target!r} is a link; assess a claim")
    if get_elements(root=paths.root).get(tid) not in ("claim", "conclusion"):
        raise ValueError(f"{label} isn't a claim in the argument map")
    if assessment not in (_UNSET, None, "accepted", "rejected"):
        raise ValueError("an assessment is 'accepted' or 'rejected' (or none, to clear it)")
    store = get_claims(root=paths.root)
    current = next((x for x in store.entries if x.target_id == tid), None)
    given = {"assessment": assessment, "rationale": rationale, "origin": origin, "source_id": source_id,
             "checked": checked}
    changed = {k: v for k, v in given.items() if v is not _UNSET}
    if not changed:
        raise ValueError("nothing to set: give an assessment, rationale or source")
    entry = ArgumentClaimEntry.model_validate({**(current.model_dump() if current else {"target_id": tid}),
            **with_check(paths.root, changed)})
    replace_entry(store, entry)
    sha = _store.save(paths, "claim", store, subject=f"Argument: {label} {entry.assessment or 'not assessed'}",
                      body=f"target: {tid}\n" + "\n".join(f"{k}: {v}" for k, v in changed.items()))
    return entry, sha


# ── structure ────────────────────────────────────────────────────────


@dataclass
class Link:
    edge: str
    premise: str
    claim: str
    entry: ArgumentLinkEntry

    @property
    def relation(self) -> str:
        return self.entry.relation

    @property
    def reason(self) -> str:
        return self.entry.reason or f"#{self.edge}"


@dataclass
class Map:
    labels: dict[str, str]
    kind: dict[str, str]  # entity → element
    links: list[Link]
    assessment: dict[str, ArgumentClaimEntry]
    challenged: set[str]  # edges with an open challenge
    evidence: dict[str, str]  # claim → checked | cited | contested | none
    conclusion: str | None = None
    question: str | None = None
    problems: list[Problem] = field(default_factory=list)

    @property
    def claims(self) -> list[str]:
        return sorted((c for c, k in self.kind.items() if k in ("claim", "conclusion")), key=lambda c: self.labels[c])

    def reasons(self, claim: str) -> dict[str, list[Link]]:
        out: dict[str, list[Link]] = defaultdict(list)
        for ln in self.links:
            if ln.claim == claim and ln.relation == "supports":
                out[ln.reason].append(ln)
        return dict(out)

    def attacks(self, claim: str) -> list[Link]:
        return [ln for ln in self.links if ln.claim == claim and ln.relation == "attacks"]


def _evidence(paths, ids: list[str]) -> dict[str, str]:
    from latris.schema import EvidenceLog

    ev = load_model(EvidenceLog, paths.evidence_yaml) if paths.evidence_yaml.exists() else None
    out = {}
    for i in ids:
        links = [e for e in (ev.entries if ev else []) if e.target_id == i]
        if any(e.is_against for e in links):
            out[i] = "contested"
        elif any(e.support_verdict == "supports" for e in links):
            out[i] = "checked"
        elif links:
            out[i] = "cited"
        else:
            out[i] = "none"
    return out


def load(*, root: Path | None = None) -> Map:
    from latris.operations.challenges import list_challenges
    from latris.operations.membership import without_left_out

    paths = require_project(root)
    sub = load_model(Substrate, paths.conceptual_yaml)
    labels = {e.id: e.label for e in sub.entities}
    # What a person left out of the map is out of it: its claims, and the links to and from them
    # (operations/membership.py). What is left is checked as it stands.
    kept = without_left_out(paths, MODEL_TYPE, sub)
    nodes = {e.id for e in kept.entities}
    kind = {k: v for k, v in get_elements(root=paths.root).items() if k in nodes}
    entries = {x.target_id: x for x in get_links(root=paths.root).entries}
    links = [Link(e.id, e.from_id, e.to_id, entries.get(e.id) or ArgumentLinkEntry(target_id=e.id))
             for e in kept.edges
             if kind.get(e.from_id) in ("claim", "conclusion") and kind.get(e.to_id) in ("claim", "conclusion")]
    challenged = {c.target_id for c in list_challenges(root=paths.root)
                  if c.state in OPEN_CHALLENGE and c.target_id}
    m = Map(labels=labels, kind=kind, links=links,
            assessment={x.target_id: x for x in get_claims(root=paths.root).entries if x.target_id in kind},
            challenged=challenged, evidence=_evidence(paths, sorted(kind)))
    P = m.problems
    conclusions = sorted((c for c, k in kind.items() if k == "conclusion"), key=lambda c: labels[c])
    questions = sorted((c for c, k in kind.items() if k == "question"), key=lambda c: labels[c])
    if not conclusions:
        P.append(Problem(None, "am_no_conclusion", "No conclusion: say what is being argued for "
                                                     "(`latris argument element <factor> conclusion`)."))
    elif len(conclusions) > 1:
        P.append(Problem(conclusions[1], "am_many_conclusions",
                           "More than one conclusion; map one argument at a time (make the others claims)."))
    else:
        m.conclusion = conclusions[0]
        if not any(ln.claim == m.conclusion for ln in links):
            P.append(Problem(m.conclusion, "am_no_reasons", "Nothing argues for or against the conclusion yet: "
                                                              "link a premise to it."))
        if any(ln.premise == m.conclusion for ln in links):
            P.append(Problem(m.conclusion, "am_conclusion_not_top",
                               "The conclusion is offered for another claim; it should be what the argument ends in."))
    if len(questions) > 1:
        P.append(Problem(questions[1], "am_many_questions", "More than one question; keep the one the conclusion "
                                                              "answers."))
    m.question = questions[0] if questions else None
    return m


def structure_problems(*, root: Path | None = None) -> list[Problem]:
    return load(root=root).problems


# ── evaluation ───────────────────────────────────────────────────────


def _given(m: Map, claim: str) -> bool:
    """A premise the map doesn't argue further: no reason is offered for it."""
    return not m.reasons(claim)


def _supported(m: Map, c: str, accepted: bool, lab: dict[str, str | None]) -> bool | None:
    """Whether ``c`` has support: a reason that holds (None when every reason offered for it fails), or, with
    no reason offered or once accepted, that no source disputes it."""
    groups = m.reasons(c)
    if not groups or accepted:
        return accepted or m.evidence.get(c) != "contested"
    ok = [g for g in groups.values()
          if not any(ln.edge in m.challenged for ln in g) and all(lab[ln.premise] == IN for ln in g)]
    failed = [g for g in groups.values()
              if any(ln.edge in m.challenged for ln in g) or any(lab[ln.premise] == OUT for ln in g)]
    if len(failed) == len(groups):
        return None
    return bool(ok)


def _decide(m: Map, c: str, rejected: frozenset[str], lab: dict[str, str | None],
            unrejected: frozenset[str] = frozenset()) -> str | None:
    """IN, OUT, or None while it can't be decided yet from the labels so far."""
    a = m.assessment.get(c)
    if c in rejected or (a and a.assessment == "rejected" and c not in unrejected):
        return OUT
    attacks = [ln for ln in m.attacks(c) if ln.edge not in m.challenged]
    if any(lab[ln.premise] == IN for ln in attacks):
        return OUT
    supported = _supported(m, c, bool(a and a.assessment == "accepted"), lab)
    if supported is None:
        return OUT
    if supported and all(lab[ln.premise] == OUT for ln in attacks):
        return IN
    return None


def label(m: Map, rejected: frozenset[str] = frozenset(), *,
          unrejected: frozenset[str] = frozenset()) -> dict[str, str]:
    """Grounded labelling with support: every claim in, out or undecided (see the module docstring).
    ``rejected`` are claims taken as rejected for this labelling; ``unrejected`` are claims whose stored
    rejection by a person is left out of it (what the map says without that rejection)."""
    lab: dict[str, str | None] = dict.fromkeys(m.claims)
    changed = True
    while changed:
        changed = False
        for c in m.claims:
            if lab[c] is None:
                new = _decide(m, c, rejected, lab, unrejected)
                if new is not None:
                    lab[c] = new
                    changed = True
    return {c: v or UNDECIDED for c, v in lab.items()}


def _under(m: Map, top: str) -> list[str]:
    """Every claim bearing on ``top``, directly or through others (support or attack), nearest first."""
    seen, order, frontier = {top}, [], [top]
    while frontier:
        nxt = []
        for c in frontier:
            for ln in m.links:
                if ln.claim == c and ln.premise not in seen:
                    seen.add(ln.premise)
                    order.append(ln.premise)
                    nxt.append(ln.premise)
        frontier = nxt
    return order


def _sides(m: Map, top: str) -> dict[str, bool]:
    """Which side of the argument each claim is on: True for the conclusion and claims that help it (what
    supports it, answers to objections), False for objections and what supports them. Nearest link wins."""
    side = {top: True}
    frontier = [top]
    while frontier:
        nxt = []
        for c in frontier:
            for ln in m.links:
                if ln.claim == c and ln.premise not in side:
                    side[ln.premise] = side[c] if ln.relation == "supports" else not side[c]
                    nxt.append(ln.premise)
        frontier = nxt
    return side


def dismissed(m: Map, lab: dict[str, str], c: str) -> bool:
    """Whether ``c`` is out only because a person rejected it: nothing in the map defeats it, so without the
    rejection it would not be out. An objection like this is dismissed by assertion, not answered."""
    a = m.assessment.get(c)
    if not (a and a.assessment == "rejected") or lab.get(c) != OUT:
        return False
    return label(m, unrejected=frozenset({c}))[c] != OUT


def _rests_on(m: Map, lab: dict[str, str], top: str) -> list[str]:
    """What ``top`` stands on: the premises taken as given, through reasons that hold and through the
    answers that keep its objections out (an objection to anything on the way that is defeated by a claim
    that stands: without that answer the objection would stand instead); and the objections on the way that
    are out only because a person rejected them (:func:`dismissed`): that rejection is taken on assertion
    just as an accepted premise is."""
    out, seen = [], set()

    def walk(c: str) -> None:
        if c in seen:
            return
        seen.add(c)
        groups = m.reasons(c)
        a = m.assessment.get(c)
        if not groups or (a and a.assessment == "accepted"):
            out.append(c)
        else:
            for g in groups.values():
                if all(lab[ln.premise] == IN for ln in g) and not any(ln.edge in m.challenged for ln in g):
                    for ln in g:
                        walk(ln.premise)
        for objection in m.attacks(c):
            if objection.edge in m.challenged or lab[objection.premise] != OUT:
                continue
            if objection.premise not in seen and dismissed(m, lab, objection.premise):
                seen.add(objection.premise)
                out.append(objection.premise)
                continue
            for answer in m.attacks(objection.premise):
                if answer.edge not in m.challenged and lab[answer.premise] == IN:
                    walk(answer.premise)

    walk(top)
    return out


def _basis(m: Map, c: str) -> str:
    """What a claim stands on: its assessment if it has one, else its sources."""
    a = m.assessment.get(c)
    if a and a.assessment:
        return a.assessment
    return m.evidence.get(c, "none")


def _reason_status(m: Map, lab: dict[str, str], g: list[Link]) -> str:
    if any(ln.edge in m.challenged for ln in g):
        return "challenged"
    if all(lab[ln.premise] == IN for ln in g):
        return "holds"
    return "fails" if any(lab[ln.premise] == OUT for ln in g) else "undecided"


def _reason_rows(m: Map, lab: dict[str, str], scope: list[str]) -> list[dict[str, Any]]:
    lb = m.labels
    reasons = []
    for c in scope:
        for name, g in sorted(m.reasons(c).items()):
            reasons.append({"claim": lb[c], "reason": None if name.startswith("#") else name,
                            "premises": [lb[ln.premise] for ln in g], "status": _reason_status(m, lab, g),
                            "warrant": next((ln.entry.warrant for ln in g if ln.entry.warrant), None),
                            "qualifier": next((ln.entry.qualifier for ln in g if ln.entry.qualifier), None)})
    return reasons


def _objection_rows(m: Map, lab: dict[str, str], top: str, scope: list[str]
                    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Attacks on the conclusion's side (objections) and on the other side (answers to objections)."""
    lb = m.labels
    side = _sides(m, top)
    objections: list[dict[str, Any]] = []
    answers: list[dict[str, Any]] = []
    for c in scope:
        for ln in m.attacks(c):
            by_assertion = ln.edge not in m.challenged and dismissed(m, lab, ln.premise)
            a = m.assessment.get(ln.premise)
            row = {"objection": lb[ln.premise], "against": lb[c], "status": lab[ln.premise],
                   "challenged": ln.edge in m.challenged,
                   # answered: defeated by a claim that stands, or its inference is under challenge
                   "answered": (lab[ln.premise] == OUT or ln.edge in m.challenged) and not by_assertion,
                   # dismissed: out only because a person rejected it, with what they gave as the reason
                   "dismissed": by_assertion,
                   "rationale": (a.rationale or None) if by_assertion and a else None,
                   "origin": a.origin if by_assertion and a else None}
            (objections if side.get(c, True) else answers).append(row)
    return objections, answers


def _grounds(m: Map, lab: dict[str, str], top: str) -> tuple[list[dict[str, str]], dict[str, list[str]]]:
    """The linchpins (what the conclusion would not stand without) and everything it rests on, by basis.
    A premise is a linchpin when rejecting it stops the conclusion standing; a person's rejection of an
    objection (basis ``rejected``) when withdrawing it does."""
    lb = m.labels
    rests = _rests_on(m, lab, top) if lab[top] == IN else []

    def without(c: str) -> dict[str, str]:
        if _basis(m, c) == "rejected":
            return label(m, unrejected=frozenset({c}))
        return label(m, frozenset({c}))

    linchpins = [{"claim": lb[c], "basis": _basis(m, c)} for c in rests if c != top and without(c)[top] != IN]
    by_basis: dict[str, list[str]] = {k: [] for k in ("checked", "cited", "accepted", "rejected", "none",
                                                      "contested")}
    for c in rests:
        by_basis.setdefault(_basis(m, c), []).append(lb[c])
    return linchpins, by_basis


def analyse(*, root: Path | None = None) -> dict[str, Any]:
    m = load(root=root)
    lb = m.labels
    payload: dict[str, Any] = {
        "problems": [{"label": lb.get(p.target_id or "", "(map)"), "kind": p.kind, "message": p.message}
                     for p in m.problems],
    }
    top = m.conclusion
    if m.problems or top is None:  # a map without problems has its conclusion
        return payload
    lab = label(m)
    scope = [top, *_under(m, top)]
    reasons = _reason_rows(m, lab, scope)
    objections, answers = _objection_rows(m, lab, top, scope)
    linchpins, by_basis = _grounds(m, lab, top)
    payload.update(
        conclusion=lb[top], question=lb[m.question] if m.question else None,
        status=lab[top],
        claims=[{"claim": lb[c], "role": m.kind[c], "status": lab[c], "given": _given(m, c), "basis": _basis(m, c)}
                for c in scope],
        reasons=reasons, objections=objections, answers=answers,
        unanswered=[o for o in objections if not o["answered"] and o["status"] == IN],
        linchpins=linchpins, rests_on=by_basis,
        no_warrant=[f"{r['claim']} ← {' + '.join(r['premises'])}" for r in reasons if not r["warrant"]],
        challenged=[f"{lb[ln.premise]} → {lb[ln.claim]}" for ln in m.links if ln.edge in m.challenged],
        outside=sorted(lb[c] for c in m.claims if c not in scope),
        unverified_links=sum(1 for ln in m.links if ln.entry.checked is None),
        ai_links=sum(1 for ln in m.links if ln.entry.origin == "ai-proposed"),
    )
    return payload


_STATUS_WORDS = {IN: "stands", OUT: "is defeated", UNDECIDED: "is undecided"}


def _on_assertion(rests: dict[str, list[str]]) -> str:
    """What a standing conclusion takes without a checked source: premises, and objections a person rejected."""
    s = ""
    weak = len(rests.get("none", [])) + len(rests.get("cited", []))
    if weak:
        s += f"; {weak} premise(s) it rests on {'has' if weak == 1 else 'have'} no checked source"
    gone = rests.get("rejected", [])
    if gone:
        s += (f"; {len(gone)} objection(s) {'is' if len(gone) == 1 else 'are'} out only because a person "
              f"rejected {'it' if len(gone) == 1 else 'them'}: {', '.join(gone[:3])}")
    return s


def describe(p: dict[str, Any]) -> str:
    if p["problems"]:
        return f"The argument map is incomplete ({len(p['problems'])} structure problem(s))"
    s = f"{p['conclusion']} {_STATUS_WORDS[p['status']]}"
    held = [r for r in p["reasons"] if r["claim"] == p["conclusion"] and r["status"] == "holds"]
    if p["status"] == IN:
        s += f" on {len(held)} reason(s)"
        s += _on_assertion(p["rests_on"])
        if p["linchpins"]:
            s += f"; {len(p['linchpins'])} linchpin(s): {', '.join(x['claim'] for x in p['linchpins'][:3])}"
        if p["unanswered"]:
            s += "; unanswered objection(s), which defeat other reasons: " + "; ".join(
                f"{o['objection']} (against {o['against']})" for o in p["unanswered"][:3])
    elif p["status"] == OUT:
        top = next(c for c in p["claims"] if c["claim"] == p["conclusion"])
        direct = [o for o in p["unanswered"] if o["against"] == p["conclusion"]]
        if top["basis"] == "rejected":
            s += ": a person rejected it"
        elif direct:
            s += ": an objection to it stands — " + "; ".join(o["objection"] for o in direct[:3])
        else:
            s += ": every reason offered for it fails"
        rest = [o for o in p["unanswered"] if o not in direct]
        if rest:
            s += "; unanswered objection(s): " + "; ".join(f"{o['objection']} (against {o['against']})"
                                                          for o in rest[:3])
    else:
        open_ = [c["claim"] for c in p["claims"] if c["status"] == UNDECIDED and c["claim"] != p["conclusion"]]
        if open_:
            s += f": it depends on unsettled claims ({', '.join(open_[:3])})"
    return s


def record(payload: dict[str, Any], *, root: Path | None = None) -> tuple[str, str]:
    from latris.operations.analysis_results import record_result

    sha, run = record_result(
        kind="argument-analysis",
        key="argument-analysis",
        payload=payload,
        purpose="inference",
        algorithm="grounded labelling with support (Dung 1995; Cayrol & Lagasquie-Schiex 2005); open challenges "
                  "on links as undercutters; leave-one-out linchpins",
        library_version="latris",
        summary=describe(payload),
        model_type=MODEL_TYPE,
        metrics={"status": payload.get("status"), "linchpins": len(payload.get("linchpins", [])),
                 "unanswered": len(payload.get("unanswered", []))},
        commit_subject="Analysis: argument map",
        root=root,
    )
    return sha, run.id
