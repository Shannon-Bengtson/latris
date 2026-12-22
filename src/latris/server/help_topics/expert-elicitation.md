---
title: Expert Elicitation
summary: Record a session that draws values from named experts, its rounds and agreed result, and mark the values it settled as elicited and checked.
place: references
---

## What a session is

An elicitation session records how a value came from people's judgement: who facilitated, which experts took part, which protocol was followed (Delphi, SHELF, IDEA, Cooke's classical model, AHP, direct asking, a workshop, or another), and which of the model's values it is about. Each value is named as `<id>/<attribute>`: a factor's or link's ID, and the attribute the session is about, such as a link's polarity or weight.

## The flow

1. **`latris elicit start --protocol delphi --facilitator "A. Facilitator" --expert "Expert One" --expert "Expert Two" --target "<id>/<attribute>"`** opens a session (`--date` for one held on another day; it defaults to today). Experts and targets are repeatable.
2. **`latris elicit round <session> --expert "Expert One" --input "0.6" --rationale "…"`** records one expert's answer, with `--round 2` and so on for later rounds of a protocol that asks again.
3. **`latris elicit aggregate <session> --result '{"value": 0.55}' --confidence "…"`** records the result the session agreed or combined (as JSON, or as text kept as `{"value": …}`), with a summary of how sure it is.
4. **`latris elicit finalise <session>`** closes it. A finalised session takes no more rounds or results.

**`latris elicit list`** lists the sessions, and **`latris elicit show <session>`** shows one with its rounds and result.

## What finalising writes

Finalising doesn't set any value: set the values the session settled first, with the model type's own commands (a CLD link's polarity with `latris view set`, a network's table with `latris bn set-cpt`, and so on). It then marks each of the session's target values that the model already holds as **elicited**, made by this session (its origin points at the session), and **checked** by the person who finalised it, now. Those values show as elicited in the editor and the report (see "Where a Thing Came From, and Who Has Checked It"), and a fit from data (`latris bn learn`, a system dynamics fit) leaves them as they are.

## Where it sits

Sessions are part of the project's references, beside sources and the other provenance records. A workshop or interview that isn't an elicitation of values is a session record instead (`latris session record`).
