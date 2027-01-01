---
title: Review Packs
summary: Export a self-contained HTML file for external review, then import structured feedback.
place: review
---

## What a Review Pack is

A Review Pack is a self-contained HTML file for domain experts, clients, auditors, or peer reviewers. They can open it in a browser, add structured feedback, save the reviewed file, and return it.

## Exporting

In the Communicate area, choose the Review view and export a Review Pack. The pack is scoped to one model type, the one chosen in the row under the header's areas (the project's selected model types, with the one in view marked): its diagram, findings, and interpretation cover only that formalism's view. The pack contains model summary material, diagram content, and review controls. When the model isn't ready to share, a line under that row says what is missing and links to the stage in Model that puts it right; when nothing is left it shows nothing.

## Sending a link instead of a file

On the Review tab, *Share by link* gives a link to the same pack as a web page. Your reviewer opens it, adds their feedback, saves their copy from the page and sends you that file to import. Anyone with the link can open the pack, with no account needed, so send it only to the people you want reviewing. Each model type's pack has its own link.

## Per-formalism scope

The review session records which formalism was reviewed. Returned feedback (challenges, questions, sign-offs) still attaches to the model-map elements it targets — a sign-off of the CLD view records that scope, but a challenge against a shared node remains a challenge against that node.

## Reviewer workflow

1. Open the HTML file in a browser.
2. Add project-level, node-level, or edge-level feedback.
3. Choose the feedback type: challenge, question, or sign-off.
4. Enter reviewer identity and role.
5. Save the reviewed file.
6. Send the saved file back.

## Importing

Import the returned Review Pack from the Communicate phase. Latris extracts feedback into provenance records, including challenges, questions, and sign-offs.

## Version drift

If the project changed after the pack was exported, Latris warns that reviewer comments may refer to an older model state.
