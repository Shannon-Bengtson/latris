"""Settings shared by the property-based tests (Hypothesis).

A property test states a rule that must hold for every input ("the rows of a transition matrix sum to 1")
and lets Hypothesis look for an input that breaks it. Two things keep these fit for the suite:

- **the same examples on every run** (``derandomize``, no example database): a failure in CI is the
  failure you get locally, and a run never fails for an input no other run saw;
- **no deadline**: a first example pays for imports (numpy, scipy, pgmpy), which is not a slow test.

To search harder for a while, raise ``max_examples`` locally (or pass ``--hypothesis-seed=random`` with
``derandomize`` off); a counter-example worth keeping becomes an ``@example(...)`` on the test.
See docs/engineering/TESTING.md → "Property tests".
"""

from __future__ import annotations

from hypothesis import HealthCheck, settings

PROPERTY = settings(
    max_examples=60,
    deadline=None,
    derandomize=True,
    database=None,
    suppress_health_check=[HealthCheck.too_slow],
)
# For properties whose every example is costly (building a pgmpy network).
PROPERTY_FEW = settings(PROPERTY, max_examples=15)
