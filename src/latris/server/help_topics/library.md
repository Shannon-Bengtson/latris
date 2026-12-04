---
title: The Library: Start From a Textbook Model
category: getting-started
summary: Start a project from a well-known model in the literature, already built and analysed, with the results it must reproduce.
place: project
---

## What the library is

The library holds well-known models from the literature, rebuilt in Latris: the Asia chest-clinic network, Bass diffusion, the SIR epidemic, Pearl's examples, Senge's system archetypes, a fault tree from the NRC's handbook, a Markov model of HIV treatment and more, at least one for every kind of model Latris builds. Each comes with its source and the numbers the original reports.

Starting from one gives you a finished model to explore: every factor, link and value is in place, the analyses have run, and the report is ready. Change it, extend it or take it apart. It is your project from then on.

## Starting a project from one

In the app, choose **New project**, and under **Start from** pick a model from the library (they are grouped by model type). The project is named after the model unless you give it a name, and opens with the model built.

At the command line:

```bash
latris replicate list                   # what's in the library
latris init sir --from sir-epidemic     # a new project holding it, analyses run
```

`init --from` prints how many of the model's results Latris reproduced. Those results stay with the project as its first tests (`latris test list`), so you can see whether it still reproduces its source after you change it. The project's question is the model's; the project records which library model it started from and the Latris version that built it.

Some models need an optional part of Latris: the Bayesian networks and the effect estimates need `pip install "latris[data,quant]"`, and the simulations and the models built on published data need `latris[data]`. One model, the breast cancer survival fit, downloads its data the first time. If something is missing, Latris says what to install before it creates anything; and if building fails part-way, it takes back what it wrote, so you can simply try again.

An assistant with the Latris connector can start from one too: it lists the library (`list_library`) and starts a model from one, then shares its report.

## The results each model must reproduce

In the app, a project that started from the library says so on its Frame stage, under the question: the model, its source, and the results the original reports, with who has compared each with the source.


Every library model carries checks: a number or answer from the original (a probability, a peak, an adjustment set, a cut set), with what Latris computed beside it. Each check says where the expected value comes from (printed in the source, a formula the model satisfies, or an exact calculation from the published inputs) and who has compared it with the original: nobody yet, an AI, or a person. **Replications** explains how they are made and checked.

## When a library model is corrected

A later Latris may correct a library model: a value fixed, an erratum taken in. Your project is never changed for you. `latris replicate changed` lists what the model you started from says differently now, and `latris replicate changed --ask` raises an open question about each difference, marked as raised by Latris. Running every test (`latris test run`) raises the same questions without being asked, once each. Take the correction or keep what you have, and close the question with which.

The project records the load once: which model, who loaded it and when, and what came with it (`provenance/imports.yaml`).

## The sources are unread in your project

The model's citations point at real works, but nobody has read them for your project, so they start as unverified, as anything an assistant adds does. Check the ones your work rests on before you rely on them.
