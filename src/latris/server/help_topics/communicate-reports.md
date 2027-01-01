---
title: Report Builder
summary: Assemble report sections and export Markdown or Word deliverables.
place: communicate.report
---

## What Report mode is for

Report mode assembles project material into exportable documents. It combines project data, model structure, provenance, evidence, findings, and Interpret-phase prose.

## What a report covers

A report covers the whole model: every model type's diagrams, findings and interpretation. That is what the shared link and the chat connector give, and what the app downloads unless you choose otherwise. To download one model type's report alone, choose it under **Covers** in the report's toolbar: the model structure, findings and interpretation are then filtered to that formalism's view, and project-level material (evidence, references, history) is shared. The section selection, voice and depth are remembered for the model type you were working on when you opened **Communicate**.

For the same model, pack and scope, the report says the same thing in the app's Markdown and Word downloads, on the shared link and in chat; only what the format needs differs (Word draws the diagrams and charts as pictures, the hosted page links to itself). No download asks an AI to write anything: the model's structure and its history are described in the plain wording worked out from the model, so two downloads of an unchanged model read the same. What an AI helped write in Interpret, and you kept, is in the report as you saved it. (`latris export md` on the command line still has the AI write that text unless you give `--no-ai`.)

## Section types

- Foundation.
- Nodes and edges.
- Evidence and references.
- Assumptions, decisions, questions, exclusions, predictions, sign-offs, and sessions.
- Challenges and findings.
- Datasets: where each came from, its rows and columns, and its fingerprint.
- Milestones.
- Methods and foundations — the established methods the model relies on, each cited with its source and stated limits, generated from the foundations registry so it cites only methods the report actually used.
- Interpret-generated prose sections.

## One structure for every pack and every choice of sections

A report made from a pack, or from sections you choose, is laid out under the same major sections, in the same order: **Summary**, **The model**, **What the analysis shows**, **How confident we are** and a **Technical appendix**, after the title and context that open it. Each section has one place under them, the interpretation's sections included: the answer in the Summary, the confidence assessment under How confident we are, and so on. A major section with nothing in it gets no heading. The order you choose sections in changes nothing. The one report without major sections is the full report with no pack and no sections chosen (`latris export md` with no `--pack`), which prints every section in turn.

Choosing sections decides what the report holds; the pack decides how it is written. So the client report with one section left out is still the client report: its opening, its wording for a reader, and its appendix last. Sections chosen with no pack are written as a modeller checks them, with internal IDs.

`latris export sections` (and `GET /api/export/sections`) lists the structure: each major section with its sections, and for each section its `id`, the heading it prints, one line on what it holds and the packs that hold it. With `--pack` it is laid out as that pack's report is (the client pack's opening sits in its Summary, under the opening's own headings); with `--model-type`, a section a report of that model type can't have is marked. `GET /api/export/markdown` takes `pack`, `sections`, or both, and refuses a section name it doesn't know, naming it and the ones there are.

## Reports for readers

The **client** and **publication** packs are written for people outside the modelling work, and are grouped into parts in reading order: **Summary** (the answer, the model's size and the findings a person has checked; the client report's Summary starts with the opening described below), **The model** (the diagrams), **What the analysis shows** (current results, grouped by the kind of analysis in the order base-case, option comparison, uncertainty, sensitivity and so on, and the findings written up from them), **How confident we are** (confidence, contested links, what the person reviewed at each checkpoint of an AI-built model, assumptions and exclusions) and a **Technical appendix** (links, factors, evidence, methods and references). They show only what's ready for a reader: interpretation sections that have been written up (one section per heading, with a paragraph per model type), results computed on the model as it is now — with one line saying how many earlier ones there are — and approved findings. They leave out internal IDs, who recorded each assumption and when, and the change log. The review and audit packs keep everything, under the same major sections; the workshop pack keeps the record too, but says the results in plain words only, without their tables (below).

### Results in plain words

The client and publication reports say each result in plain words under **What the analysis shows**: a probability as a count with its group ("about 81 in 100 cases like this (81%, very likely)"), a value rounded to what its spread supports, a range as "95 in 100 runs fall between 28 and 55". The same result's tables are in the **Technical appendix**, under *Results for the modeller*. The **workshop** report has a Results section in plain words alone; the **audit** and **review** reports show every result's tables, as they always have. A kind of result that has no plain wording yet is shown with its tables where it is. `latris results show <run> --reader` prints one result's plain wording.

The interpretation sections someone deciding reads (the answer, how sure, what would change it, what to do, and the key findings) are written from the same plain wording of the results, and the AI drafting them is told to keep each number as worded, use one or two numbers a paragraph and no statistics terms. Text written before a section's claims changed to this wording shows as out of date: write it again in Interpret.

### The probability words

Every report words a probability on the project's scale of probability words, the one its Methods section cites (ICD 203's unless you chose another with `latris project set probability_scale <id>`; the project context topic has the choices). Changing the scale rewords the next report without running anything again. A client, publication or workshop report that uses one of the scale's words says what each word means in a **Probability words** section of its appendix (at the end of a workshop report): every word with the range it covers, what happens where the ranges meet or overlap, and the published source. A report that uses none of the words, or a project on the counts scale, has no such section.

### How the client report opens

The **client** report is for the person deciding, so its Summary starts with four short parts, in this order, before the model's size and the findings:

1. **The answer**: the interpretation's *Answer to Modelling Question*, followed, when the project records decision thresholds (`latris threshold add`), by one sentence per threshold saying where the current results stand against it: the share of the sampled runs that meet it, or else the base case's side, or that the results were computed before the threshold was set as it is now.
2. **How sure we are**: its *Confidence Assessment*.
3. **What would change it**: its *Sensitivity & Robustness*.
4. **What to do**: its *Implications & Interventions*.

Each is the text written for that section in Interpret, placed first; none of the four appears again further down the report. A part that hasn't been written keeps its heading, with one line saying so (for example "No recommendation has been written for this model yet."): nothing is written to fill the gap, so write the section in Interpret before sending the report. When none of the interpretation has been written, the report says that once instead. The **publication** pack doesn't have this opening: its Summary has the answer, and the other three sections sit with the analysis and the confidence, under their own names.

### What the client report keeps for the appendix

A board reads the client report from the top, so what only a modeller needs is in its **Technical appendix**, and the parts above it say the same thing in plain words:

- **Links nobody has reviewed.** Each link's own marks ("proposed by an AI", and which claim a source or a decision is about) are in the appendix, under *What is recorded about each link*. Above it, one sentence under **How sure we are** counts them, for example "14 of 20 links were proposed by an AI and have not been reviewed by a person." It is there whether or not the confidence section has been written, and goes once every link has been reviewed.
- **Feedback loops.** The list under the diagram names each loop and its factors, and says when a loop also runs by other routes. How many routes is in the appendix, under *Feedback loops and their routes*.
- **Network measures** (betweenness, closeness and the rest). The table and how each measure is computed are in the appendix, under *Results for the modeller*. Above it, one sentence names the factors the shortest routes most often pass through.
- **What the person reviewed.** For an AI-built model, the report names the checkpoints the person answered or had skipped and counts the rest; when they were asked at none it says so in one line. What happened at every checkpoint is in the appendix.
- **Links in decisions and results.** A link written the way a command takes it, `From -> To`, reads "the link from From to To" throughout the client report.
- **Results.** Each result's tables are in the appendix, under *Results for the modeller*; above it, the result is said in plain words (above, "Results in plain words").
- **Methods and their sources** are in the appendix, under *Methods and foundations*.

Nothing is left out: everything moved is in the appendix. The publication report keeps the results' tables for its appendix in the same way. The workshop report shows the results in plain words without their tables; the review and audit reports print each result's tables where the results are.

## Export formats

Use Markdown for transparent text output and Word for stakeholder-ready documents. Both hold the same report — the same sections, findings and results for the pack you choose — and Word draws the diagrams and charts as pictures. The Markdown report opens with a Mermaid sketch of the model, which GitHub and most chat tools draw as a diagram. **Build spec (.json)** exports the model itself — factors, links, sources, the model type's values and its analyses — as `latris export spec` does; `latris build --spec` (or a chat with the Latris connector) rebuilds it elsewhere. `latris export model --format links-csv` writes the model map as a link list (a CSV with one row per link) for a spreadsheet or another graph tool, and says what the file doesn't carry; `latris import <file> --format links-csv` reads one in. `matrix-csv` is the same map as an adjacency matrix (a square table with a sign or a weight in each cell, the form fuzzy-cognitive-map tools exchange), and `graphml` as a GraphML graph for graph tools. `latris export formats` lists the formats.

## Choosing the model type

In the app, the row under the header's areas lists the project's selected model types while you are in Communicate: choose one there and the report's sections, its settings and **Ready to share?** are that type's. It is the same choice for every Communicate view (Report, Diagram, Review, Story, Explorer), and it stays as you move between them. With no model type selected there is nothing to report on: the row says so and sends you to Frame, in Model, to choose one.

## Ready to share?

Whichever Communicate view you are in, one line under the row of model types says whether the model is ready: when the gate into Communicate isn't green it gives the gate's summary and a link to the stage in Model that puts it right, and when the gate is green it shows nothing. The list below is the same gate, item by item.

With no report section selected, Communicate's inspector shows **Ready to share?** — what's left before the model goes to a board: links with no source, citations nobody has checked, sources with nothing on file showing they were read, findings no person has checked, report sections unwritten or out of date, results computed before the model last changed, model types with no recorded reason, a type's own structure check, and broken references between files. Each item says what to do; its link takes you to the place to do it, with the factors and links concerned selected (or, for a source, References with that source open). Check a citation under the link's **Citations** with **Check…** — what the source says, a passage copied from it, and whether it supports the claim, argues against it, is off topic or too short to tell — or remove it there. Save the passage you read of a source with **Save what you read…** in References; a check's quote is looked up in it. Broken references between files have a **Remove leftover rows** button. Once nothing is left, record a **sign-off** (your role, and what you're signing off). A factor's or link's **Maturity** (proposed, reviewed, approved) is set in its inspector; approving asks for your role and records a sign-off too. The arrow into Communicate is the same list (the gate into Communicate): green once the list is empty, amber while anything is left. From the command line: `latris gate communicate`.

## Importing a build spec

**Import a build spec** (command palette, or the link in the Export dialog) builds a spec — YAML or JSON — into the open project. Factors, links and sources the project already has are used as they are; the spec only fills what they lack (an empty description, a missing polarity or weight). Before anything changes you see what it would add, what it found already there, what it would change and which analyses it would run and record — or why it can't be built. Import makes it one commit. From the command line: `latris build --spec FILE --reuse`, with `--dry-run` for the same preview.

## Practical advice

Generate interpretation sections before relying on them in the report builder. Report mode can show that a section exists but has not yet been generated.
