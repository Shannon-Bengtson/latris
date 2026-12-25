---
title: Evidence and Claims
summary: How references and datasets support specific model attributes.
place: references
---

## Evidence is claim-level

Latris does not treat a reference as evidence for an entire node or edge by default. Evidence attaches to specific attributes.

## Examples

- A report supports a node description.
- A paper supports an edge direction.
- A dataset statistic supports a confidence judgement.
- Expert elicitation supports a polarity or weight.

## Audit axes on evidence

Each evidence link carries five orthogonal axes so a reviewer can answer five separate questions about it:

- **Who proposed it?** Its origin: a person, or an AI (`ai-proposed`). An AI agent running `latris evidence add` attaches the citation as its proposal.
- **What did the proposer see?** `source_access`: title only, abstract, full-text chunk, or full text.
- **Does the source actually support the specific claim?** `support_verdict`: unverified, supports, contradicts, orthogonal, or insufficient extract — the result of someone reading it.
- **Is it offered for the claim or against it?** `stance`: for or against. Citing a source as against a claim (`--contradicts`) sets the stance; it stays unchecked until someone reads it.
- **Where exactly?** `quote` plus `quote_location` (chunk hash, page, offset), and `quote_verified`: whether the quote was found in the text held for the source.

A single ai-verified or human-verified badge conflated these — an AI-suggested link with no source access could read as if it had been verified against the paper. The split makes the difference visible.

## Checking a citation

A citation starts unchecked: someone has said the source bears on the claim, and nobody has read it against the claim yet. `latris evidence check <target> <attribute> <bibkey> supports|against|off-topic|too-little --rationale "..."` records what a reader found.

- **A person's check is the check.** It records who checked and when, the same way a checked value or a checked factor does. There is no second step.
- **An AI's check is recorded as an AI's.** It sets the verdict and gives its reason and its quote, and it never counts as a person's check.
- **Each check adds to the citation's record.** The note written when the source was cited stays as written. Each check adds a line beneath it: the old verdict, the new one, who checked, and why.
- **A later change of verdict clears an earlier check**, unless the person making it is checking it again. An AI that confirms the verdict a person recorded, by adding a quote for it, leaves the person's check in place.

A citation also records who added it, and whether an AI agent wrote it for them. It belongs to the claim it is on: remove the factor or link and its citations go with it, while the assumptions, questions and challenges about it are kept as history.

## In the app

A citation is a record in the provenance panel like any other (see *Provenance Records*), under **Evidence**. **+ Citation** asks which claim it is for, then whether it rests on **A source** or **A dataset**: a source from the project's references (or a new one, added there and then), or a dataset with the columns, what was measured and what it came to. On a citation's row, **Check…** records what you found when you read the source, and **Ask AI** holds the AI's two offers (see *VerifyClaimAgainstSource*). A citation has no **Close…**: one that is wrong is removed.

## Flags on sources

Finding a quote word for word in its source is the only automatic check of what a source says. Before the model is shared, the gate into Communicate (`latris gate communicate`) also flags three things that check misses. Each points you at something to look at; none refuses anything, and whether a source really backs its link stays a person's reading.

- **A high confidence on news or web sources alone.** A link marked `high` confidence whose sources are all newspaper or magazine articles, blog posts or web pages (a source's `--type`). A source with no type counts neither way, and nor does one cited against the link or checked as off topic or as contradicting it: the report puts this flag only beside the citations it counts. A news quote is one person's view: find a study or report that backs the link, or lower its confidence.
- **A source with no year, or no author.** A reader can't tell how old it is or whose it is. Record both with `latris ref edit`.
- **A quote shorter than eight words.** A fragment may not carry the claim on its own. Check again with the whole sentence that says it.

The report marks each one where it shows the citation, and shows each source's year beside it, or says it has none. Latris doesn't flag a source for being old: an old source is often the original, so the year is shown and the reader judges.

## Evidence against a link

A source that argues against a claim goes on the same link, marked as contradicting: `latris evidence add <link> polarity <bibkey> --contradicts` (or `contradicts: [<bibkey>]` on a link in `latris build --spec`). It doesn't count toward evidence coverage. Reports list it as **against**, a "Contested links" section shows each disputed link's sources for and against (with any open challenge on it), and the confidence and open-questions claims name the disagreement. A challenge is different: it's a person disputing something, and it can stand alongside contradicting sources.

## Checks in a share link

A `latris link` carries each citation's check and the passage of the source it quotes. Opening the link looks each quote up again in that passage. A check whose quote is found is kept. If a person made it, the copy shows it as checked by them in the original model, the same as a checked factor or link, and changing the verdict in the copy clears it. A verdict an AI recorded arrives without a check. A check whose quote isn't found, or a "supports" with no quote, goes back to unchecked. Interpretation prose carries the claims it was written against. Where the copy's claims differ (fewer checked sources, say), the prose shows as out of date. Closed entries (a resolved challenge, a withdrawn assumption) and sign-offs arrive as they were. A finding someone checked arrives checked by them in the original model, never as checked in the copy; opened by an AI agent's build, findings arrive as proposed. To share all of it, share the project itself (`latris sync share`).

## Why this matters

A defensible model needs to show which exact claim is supported and who accepted it. Broad evidence lists are weaker than targeted evidence links.

## A dataset as evidence

A dataset in the project can be cited on a claim as a source can: `latris evidence add <thing> <attribute> --dataset <name> --column <column>`, with `--statistic` and `--value` for what was measured and what it came to. It is the same kind of record, shown in the same places, and it names the dataset in place of a source (see *Data Workspace*).
