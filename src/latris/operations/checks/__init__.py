"""Checks: is the model well-formed? Facts about its files and its structure, with no judgement and no stage.

- ``integrity``: do the references between the project's files resolve (and putting right what can be)?
- ``coherence``: do two stores contradict each other (a description against its link's polarity)?
- ``structure``: is each model type's structure complete — what its formalism's validators report, and the
  values its links must carry? One :class:`~latris.operations.checks.problem.Problem` per thing wrong.

What a stage asks before the model moves on is a gate (``operations/gates``), which composes these; whether a
person has checked a thing is the ladder (``operations/maturity``).
"""
