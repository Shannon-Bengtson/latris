"""Mechanical flags on a model's sources: what a person should look at, never a refusal.

Finding a quote word for word in its source is the only automatic check of what a source says. These flags
catch three things that check misses, and point a person at them; whether a source really backs its link
stays a person's reading (docs/engineering/PROVENANCE.md):

- a link marked ``high`` confidence whose sources are all news or web pages (``WEB_TYPES``; a source with no
  type counts neither way);
- a cited source with no year, or no author;
- a check resting on a quote of fewer than ``MIN_QUOTE_WORDS`` words, often a fragment that can't carry a
  claim alone.

There is deliberately no flag on how old a source is: an old source is often the original. The report shows
each source's year, and the reader judges.

The gate into Communicate lists them (``operations/gates/communicate.py``) and the report's evidence section
marks them where it marks a quote found or not found.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from latris.schema import Evidence, Reference

# CSL item types of news and the web: a high confidence that rests on these alone is worth a second look.
WEB_TYPES: frozenset[str] = frozenset({"article-newspaper", "article-magazine", "post-weblog", "webpage"})

# A source read as off topic, or as contradicting the claim, doesn't back the link: it counts neither way.
NOT_BACKING: frozenset[str] = frozenset({"orthogonal", "contradicts"})

# A quote shorter than this, in words, is flagged as a likely fragment.
MIN_QUOTE_WORDS = 8


def backs(citation: Evidence) -> bool:
    """Whether *citation* is offered as backing its target: cited for it, and not read as off topic or as
    contradicting it (``NOT_BACKING``). The one test of which citations the high-confidence flag is about:
    the flag counts these, and the report marks these."""
    return not citation.is_against and citation.support_verdict not in NOT_BACKING


def high_confidence_on_web(citations: list[Evidence], confidence: Mapping[str, str],
                           references: Mapping[str, Reference],
                           links: set[str]) -> dict[str, list[str]]:
    """The links of *links* whose confidence is ``high`` and whose sources are all news or web pages, each with
    its sources' keys. A link's sources are the ones offered as backing it (``backs``). A source with no type,
    or not in the library, counts neither way, so a link whose sources are all untyped isn't flagged."""
    cited: dict[str, list[str]] = {}
    for e in citations:
        if e.target_id in links and backs(e):
            cited.setdefault(e.target_id, [])
            if e.bibkey not in cited[e.target_id]:
                cited[e.target_id].append(e.bibkey)
    flagged: dict[str, list[str]] = {}
    for link, keys in sorted(cited.items()):
        if confidence.get(link) != "high":
            continue
        types = [t for k in keys if (r := references.get(k)) is not None and (t := r.type) is not None]
        if types and all(t in WEB_TYPES for t in types):
            flagged[link] = keys
    return flagged


def missing(ref: Reference) -> list[str]:
    """What *ref* lacks of a year and an author: ``["year", "author"]``, either, or nothing."""
    return [*(["year"] if not ref.year else []),
            *(["author"] if not any(a.strip() for a in ref.authors or []) else [])]


def short_quote(citation: Evidence) -> bool:
    """Whether *citation* rests on a quote of fewer than ``MIN_QUOTE_WORDS`` words."""
    return bool(citation.quote) and len((citation.quote or "").split()) < MIN_QUOTE_WORDS
