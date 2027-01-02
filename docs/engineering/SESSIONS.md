# Sessions

How Latris records people saying things about a model: a stakeholder
workshop, an interview, an expert elicitation. All three need the same
record: **who said what, about which part of the model, and why.**

One record holds them. It replaced two thinner ones: the elicitation session
(the `elicit` commands), which stored whatever was typed with no tie to the value
it was about, and the working-session note (one command that recorded a
session), which held a date, names and notes. Neither is read any more, and old files are not
converted ("Old records", below).

The code: `schema/sessions.py` (the session, the activity, the forms an
answer takes), `schema/provenance.py` (`Contribution`), `operations/sessions/`
and `operations/specs/session/` (one module per command).

## Three things

| | What it is | Where it is kept |
|---|---|---|
| **Session** | The anchor: its title, the date or dates held, the facilitator, who took part, what they agreed to, and its activities | `provenance/sessions.yaml` |
| **Activity** | One part of a session, with its own settings: how answers are entered, what is asked, the form an answer takes | inside its session |
| **Contribution** | What one participant, or the group, said in one activity about one thing it asks | `provenance/contributions.yaml`, as a provenance entry |

The settings sit on the activity, not the session, because one session mixes
them: a private brainstorm, then open diagram building, then a vote.

## The session

```yaml
id: session_…
title: Kickoff workshop
dates: [2026-04-20]            # the date or dates held, in order
facilitator: {kind: human, name: Alice}
protocol: custom                # the method's name
phase: open                     # open | closed
people: named                   # named | labelled
participants: […]
report: {participants: hidden, answers: unattributed}
consent: {terms: "…", named: false, withdraw_until: null}
notes: "…"                      # or notes_file: a path in the project, which must exist
activities: […]
```

- **`protocol`** is the name of the method the session follows. Only
  `custom` exists: a session whose activities the facilitator sets up by
  hand.
- **`phase`**, not `status`: `status` stays the maturity ladder's word. A
  closed session takes no more activities or answers; what was said stays.
- **`people`** says how participants are written down.
  - `named`: each has a `name` and may have an `affiliation` and
    `credentials`.
  - `labelled`: each has a `label` ("Participant 3") and may have a `role` in
    plain words ("a farmer"). No name is written anywhere in the project's
    files, nor in a commit message.
- **`report`** is what a report may show: the participant list as `names`,
  `labels` or `hidden`, and who gave each answer as `names`, `labels` or
  `unattributed`. The default is the least: `hidden` and `unattributed`. A
  labelled session can't choose `names`, and neither can a session whose
  recorded consent says participants may not be named.
- **`consent`** is what the participants agreed to, in words (`terms`),
  whether they may be named in outputs (`named`), and the date until which an
  answer can be withdrawn (`withdraw_until`), when there is one.
- A participant's `id` is theirs in that session. A contribution names its
  participant by it, so a labelled participant's answers never carry more
  than the label's ID.

## The activity

```yaml
id: activity_…
title: Is air quality a cause here?
entry: open                     # private | private-then-reveal | open
revealed_at: null               # when a private-then-reveal activity was revealed
attributed: true                # an answer is a participant's, or the group's as a whole
round: 1
asks:
- {target_id: node_…, attribute: existence}
form: probability
reasons: required               # required | optional | group
rule: none
result: null
```

- **`entry`** is how answers are entered: `private` (nobody sees another's
  answer while answering), `private-then-reveal` (private until the
  facilitator reveals them) or `open`.
- **`attributed`** says whether an answer is tied to a participant, or to the
  group as a whole. Where it is false, an answer names no participant.
- **`asks`** is what the activity asks, one or more of:
  - a thing and one attribute of it, as `schema/targets.py` names them
    (`target_id` with `attribute`; no `target_id` is the model itself);
  - the model's structure (`structure: true`): which factors and links there
    are;
  - a free question in words (`question`).
- **`form`** is the form an answer takes (below). A `rating` has a `scale`
  (its two ends, and what each means when said); a `choice` has `options`.
- **`reasons`** says whether each answer must come with its reasons
  (`required`), may (`optional`), or reasons are kept for the group's answer
  only (`group`: a participant's own answer then carries none).
- **`rule`** names how the activity's answers combine. Only `none` exists:
  each answer stands alone. **`result`** (the rule, the contributions it
  used, the value, when) stays empty until something computes or records
  one; nothing does yet.

### The forms of an answer

An answer is stored as a structured value, with its form:

| `form` | Holds | Written on the command line as |
|---|---|---|
| `text` | `text` | their words |
| `number` | `value` | `12.5` |
| `probability` | `value`, from 0 to 1 | `0.3` |
| `quantiles` | `quantiles`: each a probability `p` and a `value`, in rising order | `0.05=10,0.5=20,0.95=40` |
| `interval` | a point `value` inside `low` and `high` | `10,20,40` (low, value, high) |
| `rating` | `value`, on the activity's scale | `4` |
| `choice` | `choice`, one of the activity's options | `Rota` |
| `signed-link` | `from_id`, `to_id` and `polarity` | `Workload -> Burnout +` |
| `link-weight` | `from_id`, `to_id` and `weight`, from -1 to 1 | `Workload -> Burnout 0.6` |

A link's two ends are factors the model has, stored by ID.

## The contribution

A contribution is a kind of provenance entry (PROVENANCE.md → "Entries"), so
it has what every entry has: `target_id` and `attribute` (what it is about),
`statement` (their words), `rationale` (their reasons), `author` (the
responsible person who recorded it), `agent` (the AI that relayed it, when
one did), `origin`, `checked` and `closed`. It adds:

- `session_id` and `activity_id`: where it was said;
- `participant_id`: who said it, by their ID in that session; empty for the
  group as a whole;
- `round`: the activity's round;
- `structure` and `question`: with `target_id` and `attribute`, which of the
  activity's asks it answers;
- `answer`: what they said, as a value in the activity's form.

Because it is an entry about a target, a factor's or a link's provenance
block lists what was said about it in sessions, beside its assumptions and
challenges.

**An answer is held to its activity.** Recording one is refused when it is in
another form than the activity asks for (or outside the rating's scale, or
not one of the choice's options), about something the activity doesn't ask,
from someone who isn't a participant of the session, or without the reasons
the activity requires. When an activity asks one thing, an answer is about
that; when it asks several, the answer says which.

**It is closed, never edited or removed.** What someone said stays on record:

| Closed as | Means |
|---|---|
| `withdrawn` | the person took it back |
| `excluded` | left out of any combination, with the reason |
| `superseded` | they answered again |

Answering the same ask again in the same activity closes the earlier answer
as `superseded`, in the same commit. Its verbs are `list`, `show` and `close`
(`latris contribution …`); `add`, `edit` and `remove` are in `VERBS_NOT_FOR`
with their reasons, and an answer is recorded with `latris session answer`.

**An AI agent relays; it never takes part.** An answer an agent records is
stored with `agent` set and `origin: ai-proposed`, and stays unchecked until
a person confirms it, as a chat checkpoint's answer does. A participant that
is the agent itself is refused. Revealing an activity, closing a session and
closing a contribution are a person's acts: an agent does them only on the
person's instruction (`--confirmed-by-person`).

## Private until revealed

Before a `private-then-reveal` activity is revealed, a screen shows that
answers exist and from how many participants, not what they say:
`session show`, the server's state (`provenance.session_answers`),
`contribution list` and `show`, and `latris provenance` all leave them out.
`session reveal` opens them, once. A session with an activity still to
reveal can't be closed, since its answers could then never be shown.

This is about what a screen shows, not secrecy: the files hold the answers
from the start, and anyone with the project can read them.

An activity entered `private` is not hidden from the record: `private` says
how the participants answered, and the facilitator's record shows the
answers as they come.

## Using git, not beside it

- **Every commit a session command makes carries a `Session: <id>` trailer**
  (GIT_INTEGRATION.md → "Commit message format"), closing a contribution
  included. `latris session show <session> --log` lists the project's
  history filtered to that trailer: the session's log is the history, not a
  second copy of it.
- **Who recorded something and when come from the commit and the entry's
  `author`.** The session record stores neither twice.
- **Commit messages name no participant.** A commit says that an answer was
  recorded and in which activity, so a labelled session's history holds no
  name either.

## Commands and routes

One group, each command declared once with `@operation`
(ARCHITECTURE.md → "Operations, described once"):

| Command | Route |
|---|---|
| `session start <title>` | `POST /api/provenance/sessions` |
| `session activity <session> <title>` | `POST /api/provenance/sessions/{session}/activities` |
| `session answer <session> <activity> <answer>` | `POST /api/provenance/sessions/{session}/activities/{activity}/answers` |
| `session reveal <session> <activity>` | `POST /api/provenance/sessions/{session}/activities/{activity}/reveal` |
| `session close <session>` | `POST /api/provenance/sessions/{session}/close` |
| `session list` | `GET /api/provenance/sessions` |
| `session show <session> [--log]` | `GET /api/provenance/sessions/{session}` |
| `contribution list`, `show`, `close` | under `/api/provenance/contributions`, as every entry kind's |

A session is named by its ID, the start of it, or its title; an activity by
its ID, its title, or its number in the session; a participant by name or
label. Options are in [CLI_REFERENCE.md](CLI_REFERENCE.md) → "Sessions".

### Adding a session command

The operations are a package, `operations/sessions/`, and so are their
declarations, `operations/specs/session/`: one small module per command.
`specs/session/__init__.py` imports every module beside it, and
`cli/session_cmd/` registers a command for every operation of the group,
printing its result with the function named for the command in any module of
that package. So a new command is a new module in each (and, for how it
reads to a person, a function in a module of `cli/session_cmd/`), and edits
no file that is already there.

What they share is in `operations/sessions/__init__.py`: reading and writing
the session file, finding a session, an activity and a participant, the
commit with its trailer, and what a screen is shown. A contribution is
constructed and written by `operations/provenance.py` alone, as every entry
is.

## Old records

Latris used to keep elicitation sessions in `provenance/elicitations.yaml`
and `provenance/elicitations/`, and working sessions in
`provenance/sessions.yaml` as a date, attendees and notes. None of them is
converted.

- A `sessions.yaml` in the old shape is read as holding no sessions, and a
  session command that would write to it is refused, saying to remove the
  file (git keeps its history).
- `latris check integrity` reports each old file that still holds something
  (`old_session_record`), saying that it is no longer read.
- A value whose `source_id` pointed at an old elicitation session no longer
  resolves to a record.

## Not built

The session record is the foundation these stand on; each is its own issue:
protocols as plug-ins and any named method
([#587](https://github.com/Shannon-Bengtson/latris/issues/587)); combining
answers, with a result and the spread
([#588](https://github.com/Shannon-Bengtson/latris/issues/588)); writing a
result into the model
([#589](https://github.com/Shannon-Bengtson/latris/issues/589)); who is
behind a label
([#590](https://github.com/Shannon-Bengtson/latris/issues/590)); a factor or
link naming the session it came from
([#591](https://github.com/Shannon-Bengtson/latris/issues/591)); and the
report's full section on a session
([#592](https://github.com/Shannon-Bengtson/latris/issues/592)). Until the
last, the report gives each session one line.
