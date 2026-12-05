"""Guard: what a person or a prompt reads says "model map", and calls causal only what is.

Two rules from CLAUDE.md ("Model map, not substrate; not everything is causal"), checked where they are
read: the help topics (``server/help_topics/``) and the text the AI layer sends (``ai/prompts/``,
``ai/context/``, ``ai/proposals/``).

1. **Model map, not substrate.** The shared factors-and-links layer is ``Substrate`` in code and the
   *model map* everywhere else. Code is left alone: an identifier, a path or anything in backticks
   (``substrate/``, ``SubstrateSubset``), a one-word string (a dictionary key), and the docstrings of
   modules and functions, which only a developer reads. A class's docstring counts: for a pydantic
   model it is the description the AI is given.
2. **Not everything is causal.** Latris has many model types and most are not causal maps. The help
   topic of a type whose links aren't causes (``ModelTypeSpec.default_edge_kind``) may say "causal" only
   to name a causal type (a causal loop diagram, a causal DAG) or a link kind in backticks; and nothing
   describes Latris itself as a causal-modelling tool.

Text that doesn't yet comply is counted per rule and file in ``wording_exceptions.txt``; that list only
shrinks.

See docs/engineering/TESTING.md.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from pathlib import Path

from latris.schema.model_types import list_model_types
from tests.test_help_covers_model_types import topic_for

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "latris"
TOPICS = SRC / "server" / "help_topics"
AI_TEXT = ("ai/prompts", "ai/context", "ai/proposals")
ALLOWED = Path(__file__).with_name("wording_exceptions.txt")

# The word on its own: not part of an identifier, a path or a code span.
SUBSTRATE = re.compile(r"(?<![\w`/.\-])substrate(?![\w`/.\-])", re.IGNORECASE)
_FENCE = re.compile(r"```.*?```", re.DOTALL)
_SPAN = re.compile(r"`[^`\n]*`")


def _prose(markdown: str) -> str:
    """A topic's text without its code: fenced blocks and backticked spans blanked, line numbers kept."""
    blank = lambda m: re.sub(r"[^\n]", " ", m.group())  # noqa: E731
    return _SPAN.sub(blank, _FENCE.sub(blank, markdown))


def _read_strings(path: Path) -> list[tuple[int, str]]:
    """The strings in a module that reach a reader: every string of more than one word, less the
    docstrings of the module and its functions."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    developer_only = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                developer_only.add(id(first.value))
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
        and id(node) not in developer_only and " " in node.value.strip()
    ]


def _substrate_hits() -> tuple[Counter[str], list[str]]:
    counts: Counter[str] = Counter()
    where: list[str] = []

    def note(path: Path, line: int, text: str, at: re.Match[str]) -> None:
        rel = path.relative_to(ROOT).as_posix()
        counts[rel] += 1
        where.append(f"{rel}:{line}: …{' '.join(text[max(0, at.start() - 40):at.end() + 40].split())}…")

    for path in sorted(TOPICS.glob("*.md")):
        prose = _prose(path.read_text(encoding="utf-8"))
        for m in SUBSTRATE.finditer(prose):
            note(path, prose.count("\n", 0, m.start()) + 1, prose, m)
    for folder in AI_TEXT:
        for path in sorted((SRC / folder).rglob("*.py")):
            for line, text in _read_strings(path):
                for m in SUBSTRATE.finditer(_prose(text)):
                    note(path, line, text, m)
    return counts, where


def _allowed(rule: str) -> dict[str, int]:
    rows = (ln.split() for ln in ALLOWED.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.startswith("#"))
    return {path: int(n) for r, path, n in rows if r == rule}


def _hold(rule: str, counts: Counter[str], where: list[str], advice: str) -> None:
    """No file has more than it is listed with; a listed file that has fewer comes down."""
    allowed = _allowed(rule)
    new = sorted(path for path, n in counts.items() if n > allowed.get(path, 0))
    assert new == [], advice + ":\n" + "\n".join(w for w in where if w.split(":")[0] in new)
    fewer = sorted(f"{rule} {path} {counts.get(path, 0)} (listed at {n})" for path, n in allowed.items()
                   if counts.get(path, 0) < n)
    assert fewer == [], f"fewer now: lower these in {ALLOWED.name} (or take a file at 0 off): {fewer}"


def test_readers_see_model_map_not_substrate() -> None:
    counts, where = _substrate_hits()
    _hold("substrate", counts, where,
          'say "model map" (or "the model\'s factors and links") where a person or a prompt reads it')


def test_the_substrate_rule_reads_text_and_leaves_code() -> None:
    flagged = ["the substrate holds factors", "Substrate subset.", "changes to the substrate\nand more"]
    left = ["`substrate/` for the model map", "see substrate/conceptual.yaml", "a SubstrateSubset", "substrate_path",
            "```\nlatris substrate show\n```", "load_substrate(paths)"]
    assert all(SUBSTRATE.search(_prose(t)) for t in flagged)
    assert not any(SUBSTRATE.search(_prose(t)) for t in left)


# "causal" naming a causal model type, as any topic may: "a causal loop diagram", "causal DAGs".
_CAUSAL_TYPE = re.compile(r"causal\s+(loop\s+diagrams?|dags?\b|maps?\b|inference\b)", re.IGNORECASE)
_CAUSAL = re.compile(r"\bcausal(ly|ity)?\b", re.IGNORECASE)
# Latris itself described as a tool for causal models and nothing else.
_CAUSAL_PRODUCT = re.compile(
    r"\bcausal[- ](modell?ing|mapping)\s+(tool|workbench|platform|software|app)\b"
    r"|\blatris\s+is\s+an?\s+(\w+[- ]){0,3}causal\b",
    re.IGNORECASE,
)


def test_topics_of_types_that_are_not_causal_do_not_call_them_causal() -> None:
    counts: Counter[str] = Counter()
    where: list[str] = []
    for spec in list_model_types():
        if spec.default_edge_kind == "causal":
            continue
        topic = topic_for(spec)
        if topic is None:  # tests/test_help_covers_model_types.py says so
            continue
        rel = (TOPICS / f"{topic.id}.md").relative_to(ROOT).as_posix()
        prose = _CAUSAL_TYPE.sub(lambda m: " " * len(m.group()), _prose(topic.body))
        for m in _CAUSAL.finditer(prose):
            counts[rel] += 1
            where.append(f"{rel}: ({spec.display_name}) …{' '.join(prose[max(0, m.start() - 60):m.end() + 40].split())}…")
    _hold("causal", counts, where,
          "a link in this model type isn't a cause: say what it is (a gate input, a reason, a branch, a formula's "
          "input), or name the causal type you mean")


def test_latris_is_not_described_as_a_causal_tool() -> None:
    hits = []
    texts = [(p, p.read_text(encoding="utf-8")) for p in sorted(TOPICS.glob("*.md"))]
    texts += [(p, "\n".join(s for _, s in _read_strings(p)))
              for folder in AI_TEXT for p in sorted((SRC / folder).rglob("*.py"))]
    for path, text in texts:
        hits += [f"{path.relative_to(ROOT).as_posix()}: {' '.join(m.group().split())}"
                 for m in _CAUSAL_PRODUCT.finditer(text)]
    assert hits == [], "Latris builds many kinds of model, most not causal:\n" + "\n".join(hits)
    assert _CAUSAL_PRODUCT.search("Latris is a causal modelling workbench")
    assert not _CAUSAL_PRODUCT.search("models you have to defend: causal and systems models, and models for risk")
