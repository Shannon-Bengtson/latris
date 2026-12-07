"""Guard: shared code doesn't name a model type, and nothing defaults to one (latris#153).

``test_no_type_branches.py`` catches a *branch* on a type's id (``model_type == "sd"``). This catches
the rest of the per-type wiring the registry is meant to replace: a type's id as a dict key, in an
``applies_to=(…)`` tuple, in a list of types, or as a data path in a module that isn't the type's own.

Ownership: a module may name the model types it belongs to.

- ``cli/x_cmd.py`` and ``server/routes/x.py`` belong to the type whose formalism declares them (``cli``,
  ``routes``), not the whole of ``cli/`` and ``server/routes/``;
- ``operations/formalisms/x.py`` belongs to the types it registers (``Formalism(model_type=…)``,
  ``Analysis(model_type=…)``);
- any other module belongs to a type when a part of its path is the type's id or its command name, or
  starts with either and ``_`` (``operations/sd_montecarlo.py``, ``schema/event_tree.py``,
  ``operations/predictors/bn.py``), or when ``OWNED`` names it with why.

Two rules:

- **No type default, anywhere** (``or "cld"``, ``.get(…, "cld")``, ``default="cld"``,
  ``Field("cld", …)``, a parameter or field defaulting to a type). A project with no model type is a
  model map and nothing more (CLAUDE.md; SCHEMA_NOTES.md → "The model map is formalism-free"): take the
  type named, or ``operations/project.active_model_type``. A type's own module may default to itself.
  The exceptions are listed in ``ALLOWED_DEFAULTS`` with why.
- **Type-id literals in shared code only go down.** Each module's count when this guard arrived is in
  ``type_literals.txt``, with why it is still there: a module not listed must have none, a listed module
  must not gain any, and one whose count falls must have it lowered (or come off). The way out is a field
  on the type's formalism, or something derived from the registry. ``"sd"`` in a module about
  distributions (``STATISTICS``) is a standard deviation and isn't counted.
"""

from __future__ import annotations

import ast
from collections import Counter
from functools import cache
from pathlib import Path

import pytest

from latris.operations import formalisms
from latris.schema.model_types import list_model_types

SRC = Path(__file__).resolve().parents[1] / "src" / "latris"
LIST = Path(__file__).with_name("type_literals.txt")
# One worker parses the package once for all four tests.
pytestmark = pytest.mark.xdist_group("type-tables")

# Defaults to a model type that stay, and why.
ALLOWED_DEFAULTS = {
    "operations/share_link.py": "the link wire format's documented default for a link that names no type "
                                "(a format choice, not a fallback; CLAUDE.md, latris#154)",
}

# Modules that name every type by design, and why: not counted.
CENTRAL = {
    "schema/model_types.py": "the registry: each type's ModelTypeSpec (ARCHITECTURE.md, central entry)",
    "operations/foundations.py": "each type's foundations entry, by its applies_to (ARCHITECTURE.md, central "
                                 "entry); an entry for an analysis several types share derives its types",
    "operations/formalisms/_order.py": "the plugin modules in the order they register (ARCHITECTURE.md, central "
                                       "entry); a module is named after its type",
    "schema/settings.py": "each type's settings model, tagged with the type it is for (a pydantic "
                          "discriminated union, like the build spec's blocks)",
    "testing/__init__.py": "an example project per type: test data",
    "ai/adapters/mock_fixtures.py": "placeholder AI answers for working on the app without a model: test data",
}

# Modules that are one type's own under a name that isn't the type's, and why.
OWNED = {
    "operations/estimation.py": ("dag", "estimating the effect a causal DAG identifies"),
    "operations/estimation_brief.py": ("dag", "handing a DAG's effect estimate to another tool"),
    "operations/impact.py": ("theory_of_change", "impact estimates for a theory of change's results"),
    "operations/process_tracing.py": ("theory_of_change", "process tracing on a theory of change's links"),
    "operations/survival.py": ("markov", "survival curves fitted for a Markov model's hazards"),
    "operations/feedback.py": ("sd", "the stock-and-flow feedback of a system dynamics model, read with the map's"),
}

# Modules about distributions, where "sd" is a parameter (a standard deviation), not the model type.
STATISTICS = ("operations/_sampling.py", "operations/equation_model.py", "operations/survival.py",
              "schema/attributes.py")


@cache
def _ids() -> frozenset[str]:
    return frozenset(t.id for t in list_model_types(include_planned=True))


@cache
def _names() -> dict[str, set[str]]:
    """Type id → the names its modules go by: the id, and its CLI command name."""
    out = {}
    for tid in _ids():
        plugin = formalisms.get(tid)
        out[tid] = {tid} | ({plugin.cli[1]} if plugin and plugin.cli else set())
    return out


@cache
def _declared_modules() -> dict[str, str]:
    """``cli/x_cmd.py`` / ``server/routes/x.py`` → the type whose formalism declares it."""
    out = {}
    for f in formalisms.all_formalisms():
        for module in ((f.cli[0],) if f.cli else ()) + ((f.routes,) if f.routes else ()):
            out[module.removeprefix("latris.").replace(".", "/") + ".py"] = f.model_type
    return out


def _registered(tree: ast.AST) -> set[str]:
    """The types a formalism module registers: ``Formalism(model_type="x")``, ``Analysis(model_type="x")``,
    or ``register(helper("x", …))``."""
    out = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", None)
        if name in ("Formalism", "Analysis"):
            out |= {t for kw in node.keywords if kw.arg == "model_type" and (t := _type(kw.value))}
        elif name in ("register", "register_analysis") and node.args and isinstance(inner := node.args[0], ast.Call):
            out |= {t for kw in inner.keywords if kw.arg == "model_type" and (t := _type(kw.value))}
            if inner.args and (t := _type(inner.args[0])):
                out.add(t)
    return out


def _tag(stmt: ast.AnnAssign) -> bool:
    """``model_type: Literal["sd"] = "sd"``: a discriminator naming the one value it can take, not a default."""
    ann = stmt.annotation
    return (isinstance(ann, ast.Subscript) and getattr(ann.value, "id", None) == "Literal"
            and isinstance(ann.slice, ast.Constant) and isinstance(stmt.value, ast.Constant)
            and ann.slice.value == stmt.value.value)


def _owners(rel: str, tree: ast.AST) -> set[str]:
    if rel in OWNED:
        return {OWNED[rel][0]}
    if rel in _declared_modules():
        return {_declared_modules()[rel]}
    if rel.startswith("operations/formalisms/"):
        return _registered(tree)
    parts = [p.removesuffix(".py").removesuffix("_cmd") for p in rel.split("/")]
    return {tid for tid, names in _names().items()
            if any(p == n or p.startswith(n + "_") for p in parts for n in names)}


@cache
def _modules() -> tuple[tuple[str, ast.AST, set[str]], ...]:
    out = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        out.append((rel, tree, _owners(rel, tree)))
    return tuple(out)


def _type(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in _ids():
        return node.value
    return None


def _defaults(tree: ast.AST) -> list[tuple[int, str]]:
    """Every place a value defaults to a model type's id."""
    out = []
    for node in ast.walk(tree):
        found: list[ast.AST | None] = []
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            found += [*node.args.defaults, *node.args.kw_defaults]
        elif isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
            found.append(node.values[-1])
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
            if name == "get" and len(node.args) == 2:
                found.append(node.args[1])
            if name in ("Field", "Option", "Argument", "field") and node.args:
                found.append(node.args[0])
            found += [kw.value for kw in node.keywords if kw.arg == "default"]
        elif isinstance(node, ast.ClassDef):
            found += [s.value for s in node.body if isinstance(s, ast.AnnAssign) and not _tag(s)]
        out += [(n.lineno, t) for n in found if (t := _type(n))]
    return out


def _literals(tree: ast.AST) -> Counter[str]:
    """Each type id written as a string literal (docstrings aren't, as they are never exactly an id)."""
    return Counter(t for node in ast.walk(tree) if (t := _type(node)))


def _listed() -> dict[str, int]:
    rows = (ln.split() for ln in LIST.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#"))
    return {path: int(n) for path, n in rows}


def test_nothing_defaults_to_a_model_type():
    hits = [f"{rel}:{line}: defaults to {t!r}"
            for rel, tree, owners in _modules() if rel not in ALLOWED_DEFAULTS
            for line, t in _defaults(tree) if t not in owners]
    assert hits == [], ("take the type named, or operations/project.active_model_type — never a default type:\n"
                        + "\n".join(hits))


def test_type_literals_in_shared_code_only_go_down():
    counts = {rel: n for rel, tree, owners in _modules() if rel not in CENTRAL
              and (n := sum(c for t, c in _literals(tree).items()
                            if t not in owners and not (t == "sd" and rel in STATISTICS)))}
    listed = _listed()
    more = sorted(f"{rel} {n} (listed at {listed.get(rel, 0)})" for rel, n in counts.items() if n > listed.get(rel, 0))
    assert more == [], ("model-type ids added to shared code — declare it on the type's formalism, or derive "
                        "it from the registry:\n" + "\n".join(more))
    fewer = sorted(f"{rel} {counts.get(rel, 0)} (listed at {n})" for rel, n in listed.items() if counts.get(rel, 0) < n)
    assert fewer == [], f"fewer type ids now: lower these in {LIST.name} (or take a module at 0 off):\n" + "\n".join(fewer)


def test_the_guard_sees_tables_and_defaults():
    tree = ast.parse('KINDS = {"fault_tree": "ft-mc"}\nx = y or "cld"\nz = d.get("t", "sd")\n'
                     'def f(model_type="bn"): ...\nclass C:\n    model_type: str = "dag"\n')
    assert _literals(tree) == Counter({"fault_tree": 1, "cld": 1, "sd": 1, "bn": 1, "dag": 1})
    assert sorted(t for _, t in _defaults(tree)) == ["bn", "cld", "dag", "sd"]


def test_ownership():
    assert _owners("cli/ft_cmd.py", ast.parse("")) == {"fault_tree"}
    assert _owners("operations/sd_montecarlo.py", ast.parse("")) == {"sd"}
    assert _owners("schema/event_tree.py", ast.parse("")) == {"event_tree"}
    assert _owners("operations/global_sensitivity.py", ast.parse("")) == set()
    assert _owners("server/routes/readiness.py", ast.parse("")) == set()
    assert _owners("operations/survival.py", ast.parse("")) == {"markov"}


def test_the_exceptions_name_real_modules_and_types():
    for rel in (*CENTRAL, *OWNED, *STATISTICS, *ALLOWED_DEFAULTS, *_listed()):
        assert (SRC / rel).is_file(), f"{rel} is gone: take it off the guard's lists"
    assert {t for t, _why in OWNED.values()} <= _ids()
