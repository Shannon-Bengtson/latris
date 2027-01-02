---
title: Sessions with People (Workshops, Interviews, Expert Elicitation)
summary: Record a session with people, who took part, what was asked and what each person said and why, so the model's judgements can be traced to the people they came from.
place: references
---

## What a session is for

A stakeholder workshop, an interview and an expert elicitation all leave the same thing behind: who said what, about which part of the model, and why. A session is that record. It holds who took part and what they agreed to, a sequence of activities, and what each participant (or the group) said in each.

It is a record, not a calculator. Latris keeps every answer and its reasons, tied to the factor, link or value it is about. **The arithmetic of named methods (Delphi, SHELF, IDEA, Cooke's classical model and others) isn't built yet:** nothing combines the answers into a result, fits a distribution or scores calibration, and a session doesn't change a value in the model. Set a value the session settled with the model type's own commands, as you would any other.

## Starting one

**`latris session start "Kickoff workshop" --participant "Ana Ruiz; Coast Council; hydrologist" --participant "Ben Ode"`** opens a session. Each participant is a name, then optionally an affiliation and credentials, separated by semicolons. `--date` (repeatable) says when it is held and defaults to today; `--facilitator` names who runs it and defaults to you.

- **Named or labelled.** With `--people labelled`, participants are labels and a role in plain words: `--participant "Participant 3; a farmer"`. No name is written anywhere in the project's files.
- **Consent.** `--consent "…"` records what the participants agreed to, in words; `--consent-named` says they agreed to being named in outputs, and `--withdraw-until` gives the date until which an answer can be withdrawn.
- **What a report may show.** `--report-participants names|labels|hidden` and `--report-answers names|labels|unattributed`. Unless you say otherwise a report shows the least: no participant list, and answers with nobody's name. A labelled session can't show names, and neither can one whose consent doesn't allow it.

## Activities

A session is a sequence of activities, and the settings belong to the activity, because one session mixes them: a private brainstorm, then open diagram building, then a vote.

**`latris session activity "Kickoff workshop" "How strong is this link?" --ask "Workload -> Burnout / confidence" --form rating --scale "1=weak,5=strong" --reasons required`** adds one. It says:

- **What it asks:** an attribute of something in the model (`--ask "<target> / <attribute>"`, repeatable), the model's structure (`--structure`), or a question in words (`--question`, repeatable).
- **The form an answer takes** (`--form`): text, a number, a probability, a set of quantiles, a point with an interval, a rating on a stated scale (`--scale`), a choice from stated options (`--option`), a signed link, or a link weight.
- **How answers are entered** (`--entry`): `open`, `private`, or `private-then-reveal`.
- **Whose an answer is:** each participant's, or with `--no-attributed` the group's as a whole.
- **Reasons** (`--reasons`): `required`, `optional`, or `group` (kept for the group's answer only).
- **The round** it is (`--round`).

## Recording what people said

**`latris session answer "Kickoff workshop" "How strong is this link?" 4 --participant "Ana Ruiz" --statement "Fairly strong." --rationale "Ten years of site visits."`** records one answer: the value, their words and their reasons. An activity is named by its title or its number in the session.

An answer is held to its activity. It is refused when it is in another form than the activity asks for, about something the activity doesn't ask, from someone who isn't a participant, or without reasons where they are required. When an activity asks about several things, say which one the answer is about (`--target` and `--attribute`, `--structure`, or `--question`).

Answering the same thing again supersedes the earlier answer, which stays on record.

## Private until revealed

In a `private-then-reveal` activity, **`latris session show`** says that answers exist and from how many participants, not what they say, until **`latris session reveal <session> <activity>`** opens them. This is about what a screen shows while people are still answering; the project's files hold the answers from the start.

## What was said stays

Each answer is a **contribution**: a record about the part of the model it concerns, shown with that factor's or link's other provenance. A contribution is never edited or removed. It is closed, with the reason: **`latris contribution close <id> --outcome withdrawn|excluded --rationale "…"`** when the person takes it back, or when it is left out of what the group's answers come to. **`latris contribution list`** and **`show`** read them.

**`latris session close <session>`** ends the session; nothing more is recorded in it. **`latris session list`** lists the sessions, and **`latris session show <session> --log`** adds the session's log: every change its commands made, from the project's history.

## With an AI assistant

An AI assistant can record what a person said, and the answer is marked as relayed by it and unchecked until a person confirms it. An assistant is never a participant, and it reveals answers, closes a session or closes a contribution only when you tell it to.

## Where it sits

Sessions are part of the project's references, beside sources and the other provenance records. The report lists each session in a line.
