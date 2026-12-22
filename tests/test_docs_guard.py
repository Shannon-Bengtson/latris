"""Guard: the docs say what the code does. Every Markdown doc in the repository (the README, ``docs/``, the
help topics, the agent notes, ``llms.txt``) is checked for the drift that has bitten before:

- a relative link or ``#anchor`` that leads nowhere;
- a ``latris ...`` command, or one of its ``--options``, that the CLI doesn't have;
- an ``/api/...`` path no route serves;
- a ``src/latris/...`` file, or a ``module.py::name``, that isn't there;
- a count of every model type ("fifteen model types") that isn't the registry's.

When one fails, fix the doc (or, if the doc is right, the code). A doc that names something on purpose that
isn't here (the app's routes, a planned module) is listed below with why; the lists only shrink."""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

import pytest
import typer.main

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "src" / "latris"

# The generated transcript quotes commands verbatim from a run; it can't drift from them.
SKIP = {"worked_example/worked_example_output.md"}


def _docs() -> list[Path]:
    found = [*ROOT.glob("*.md"), ROOT / "llms.txt", *(ROOT / "docs").rglob("*.md"), *PKG.rglob("*.md")]
    found += [*(ROOT / "worked_example").glob("*.md"), *(ROOT / "projects").glob("*.md")]
    return sorted(p for p in found if p.is_file() and p.relative_to(ROOT).as_posix() not in SKIP)


DOCS = _docs()

# Paths under /api that latris docs name but latris doesn't serve, with why.
NOT_LATRIS_ROUTES = {
    "/api/present/": "the app's presentation plugin (latris.server_plugins) adds these",
}

# `path::name` and src paths named on purpose that don't exist here, with why.
NOT_HERE = {
    "compile/validator.py": "ARCHITECTURE.md: the planned compile/ package, named as future",
    "compile/materialize.py": "ARCHITECTURE.md: the planned compile/ package, named as future",
}


def _rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def _text(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _prose(text: str) -> str:
    """The doc without its fenced code blocks (links and anchors in code aren't links)."""
    return re.sub(r"^```.*?^```", "", text, flags=re.S | re.M)


# ── links ────────────────────────────────────────────────────────────


def _slug(heading: str) -> str:
    """GitHub's anchor for a heading."""
    s = re.sub(r"`|\*\*|__|\[|\]\([^)]*\)", "", heading.strip().lower())
    s = re.sub(r"[^\w\- ]", "", s)
    return s.replace(" ", "-")


@cache
def _anchors(p: Path) -> frozenset[str]:
    seen: dict[str, int] = {}
    out = set()
    for line in _prose(_text(p)).splitlines():
        m = re.match(r"#{1,6}\s+(.*?)\s*#*$", line)
        if not m:
            continue
        slug = _slug(m.group(1))
        n = seen.get(slug, 0)
        seen[slug] = n + 1
        out.add(slug if n == 0 else f"{slug}-{n}")
    out |= set(re.findall(r'<a (?:name|id)="([^"]+)"', _text(p)))
    return frozenset(out)


LINK = re.compile(r"\[[^\]]*\]\(<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\)")


def test_relative_links_and_anchors_resolve() -> None:
    broken = []
    for doc in DOCS:
        for target in LINK.findall(_prose(_text(doc))):
            if re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith(("/", "//")):
                continue
            path, _, frag = target.partition("#")
            dest = (doc.parent / path).resolve() if path else doc
            if not dest.exists():
                broken.append(f"{_rel(doc)}: {target} (no such file)")
            elif frag and dest.suffix == ".md" and frag.lower() not in _anchors(dest):
                broken.append(f"{_rel(doc)}: {target} (no such heading)")
    assert broken == [], "links that lead nowhere:\n" + "\n".join(broken)


# ── CLI commands and their options ───────────────────────────────────


@cache
def _cli():
    from latris.cli.app import app

    return typer.main.get_command(app)


def _resolve(words: list[str]):
    """The command the words name, and the words that named it; None if the first word isn't one."""
    cmd = _cli()
    path: list[str] = []
    for w in words:
        if w in getattr(cmd, "commands", {}):
            cmd = cmd.commands[w]
            path.append(w)
        else:
            break
    return (cmd, path) if path else None


def _options(cmd) -> set[str]:
    opts = {"--help"}
    for p in cmd.params:
        opts |= {o for o in (*p.opts, *p.secondary_opts) if o.startswith("--")}
    return opts


def _cli_lines(doc: Path) -> list[tuple[int, str]]:
    """Each `latris ...` the doc writes: a line of a code block, or an inline code span."""
    out = []
    fenced = False
    for i, line in enumerate(_text(doc).splitlines(), 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            m = re.match(r"\s*(?:\$\s+)?(latris\s.*)", line)
            if m:
                out.append((i, m.group(1)))
        else:
            out += [(i, s) for s in re.findall(r"`(latris\s[^`]+)`", line)]
    return out


def _cli_problem(line: str) -> str | None:
    line = re.split(r"\s#|\s\||\s&&|\s>|;", line)[0]
    words = line.split()[1:]
    if not words or not re.match(r"^[a-z][a-z0-9-]*$", words[0]) or words[0] in {"--help", "--version"}:
        return None
    found = _resolve(words)
    if found is None:
        return f"no command `latris {words[0]}`"
    cmd, path = found
    rest = words[len(path):]
    if hasattr(cmd, "commands") and rest and re.match(r"^[a-z][a-z0-9-]*$", rest[0]):
        return f"`latris {' '.join(path)}` has no command `{rest[0]}`"
    known = _options(cmd)
    flags = [re.split(r"[=\[\]]", w.lstrip("[("))[0] for w in rest if w.lstrip("[(").startswith("--")]
    unknown = [f for f in flags if re.match(r"^--[a-z][a-z0-9-]*$", f) and f not in known]
    if unknown:
        return f"`latris {' '.join(path)}` has no option {', '.join(unknown)}"
    return None


def test_cli_commands_and_options_in_docs_exist() -> None:
    wrong = []
    for doc in DOCS:
        for i, line in _cli_lines(doc):
            problem = _cli_problem(line)
            if problem:
                wrong.append(f"{_rel(doc)}:{i}: {problem}")
    assert wrong == [], "commands or options the CLI doesn't have:\n" + "\n".join(wrong)


def test_every_command_is_in_the_cli_reference() -> None:
    from latris.operations.places import cli_places

    ref = ROOT / "docs" / "engineering" / "CLI_REFERENCE.md"
    from latris.schema.provenance import ENTRY_KINDS

    written = set()
    for _, line in _cli_lines(ref):
        words = line.split()[1:]
        if words[:1] == ["<kind>"] and len(words) > 1:  # the verbs every kind of entry shares, written once
            written |= {f"{k.name} {words[1]}" for k in ENTRY_KINDS}
        elif found := _resolve(words):
            written.add(" ".join(found[1]))
    missing = sorted(c for c, _ in cli_places() if c not in written)
    assert missing == [], "commands with no `latris ...` line in CLI_REFERENCE.md:\n" + "\n".join(missing)


@pytest.mark.parametrize(
    ("line", "problem"),
    [
        ("latris node add Rain", None),
        ("latris ai task emit p --inputs '{}'", None),
        ("latris node add Rain --colour red", "has no option --colour"),
        ("latris nodes add Rain", "no command `latris nodes`"),
        ("latris ai tasks", "has no command `tasks`"),
        ("latris node add Rain  # --colour is a comment", None),
    ],
)
def test_the_cli_check_itself(line: str, problem: str | None) -> None:
    found = _cli_problem(line)
    assert (found is None) if problem is None else (problem in (found or "")), found


# ── routes ───────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def routes(tmp_path_factory: pytest.TempPathFactory) -> list[str]:
    from latris.operations.places import route_places
    from latris.server import app as app_module

    def with_a_runner(app) -> None:  # noqa: ANN001
        """No installed plugin's routes, and the ones latris adds itself when a host supplies a runner for
        recipes (DATA.md → "Where it runs"): docs name those too, and they must be real."""
        from latris.server.recipe_runner import register_runner

        register_runner(app, object())  # type: ignore[arg-type]

    saved = app_module._register_plugins
    app_module._register_plugins = with_a_runner
    try:
        return sorted({p for _, p, _ in route_places(app_module.create_app(project_root=tmp_path_factory.mktemp("proj")))})
    finally:
        app_module._register_plugins = saved


def _names_a_route(path: str, routes: list[str]) -> bool:
    """A doc may name a route or a prefix of routes, with a {param} or <placeholder> for any segment."""
    segments = [r"[^/]+" if re.fullmatch(r"\{[^}]*\}|<[^>]*>", s) else re.escape(s) for s in path.split("/")]
    pattern = re.compile("^" + "/".join(segments) + "(/|$)")
    return any(pattern.match(re.sub(r"\{[^}]*\}", "{}", r)) or pattern.match(r) for r in routes)


def test_api_paths_in_docs_are_routes(routes) -> None:
    wrong = []
    for doc in DOCS:
        for i, line in enumerate(_text(doc).splitlines(), 1):
            for path in re.findall(r"(/api/[A-Za-z0-9_\-/{}<>.]*[A-Za-z0-9_}>])", line):
                if any(path.startswith(p) for p in NOT_LATRIS_ROUTES) or _names_a_route(path, routes):
                    continue
                wrong.append(f"{_rel(doc)}:{i}: {path}")
    assert wrong == [], "API paths no route serves:\n" + "\n".join(wrong)


# ── files and names in the code ──────────────────────────────────────


def _code_file(ref: str) -> Path | None:
    for base in (ROOT, PKG, PKG / "server"):
        if (base / ref).is_file():
            return base / ref
    hits = [p for p in PKG.rglob(Path(ref).name) if p.as_posix().endswith("/" + ref)]
    return hits[0] if hits else None


def _defines(path: Path, name: str) -> bool:
    head = name.split(".")[0]
    return bool(re.search(rf"^\s*(?:async\s+)?(?:def|class)\s+{re.escape(head)}\b|^{re.escape(head)}\s*[:=]", _text(path), re.M))


def test_code_named_in_docs_exists() -> None:
    wrong = []
    for doc in DOCS:
        for i, line in enumerate(_text(doc).splitlines(), 1):
            for ref, name in re.findall(r"`(?:src/latris/)?([\w/]+\.py)(?:::([\w.]+))?", line):
                if ref in NOT_HERE or "latris_present" in ref or not ("/" in ref or name):  # latris_present: the app's
                    continue
                path = _code_file(ref)
                if path is None:
                    if ref.startswith(("src/latris", "tests/", "scripts/")) or name:
                        wrong.append(f"{_rel(doc)}:{i}: {ref} (no such file)")
                elif name and not _defines(path, name):
                    wrong.append(f"{_rel(doc)}:{i}: {ref}::{name} (not defined there)")
    assert wrong == [], "code the docs name that isn't there:\n" + "\n".join(wrong)


# ── counts ───────────────────────────────────────────────────────────

NUMBER_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty"]


def test_counts_of_every_model_type_are_the_registrys() -> None:
    """A doc that says how many model types Latris has says the registry's number. Counting fewer ("two model
    types share it") is fine below ten; at ten or more a count is read as the whole, and drifts with it, so
    say "every model type" or "the types that have one" instead."""
    from latris.schema.model_types import list_model_types

    total = len(list_model_types())
    wrong = []
    words = "|".join(NUMBER_WORDS)
    for doc in DOCS:
        for i, line in enumerate(_text(doc).splitlines(), 1):
            for n in re.findall(rf"\b({words}|\d+)\s+(?:stable\s+)?model\s+types\b", line, re.I):
                value = int(n) if n.isdigit() else NUMBER_WORDS.index(n.lower())
                if value >= 10 and value != total:
                    wrong.append(f"{_rel(doc)}:{i}: says {n} model types; there are {total}")
    assert wrong == [], "\n".join(wrong)


# ── the index ────────────────────────────────────────────────────────


def test_every_doc_is_in_the_docs_index() -> None:
    """A doc nobody can find is a doc nobody keeps current: docs/README.md links every doc under docs/."""
    index = ROOT / "docs" / "README.md"
    linked = {(index.parent / t.partition("#")[0]).resolve() for t in LINK.findall(_text(index))}
    missing = [_rel(p) for p in sorted((ROOT / "docs").rglob("*.md")) if p != index and p.resolve() not in linked]
    assert missing == [], "docs not linked from docs/README.md:\n" + "\n".join(missing)


def test_help_topics_refer_to_topics_by_their_titles() -> None:
    """A topic points at another as "see *Its Title*"; a renamed topic leaves that pointing nowhere."""
    from latris.server.help import HELP_TOPICS

    titles = {t.title for t in HELP_TOPICS}
    wrong = [
        f"{t.id}: see *{ref}*"
        for t in HELP_TOPICS
        for ref in re.findall(r"\b[Ss]ee \*([^*]+)\*", t.body)
        if ref not in titles
    ]
    assert wrong == [], "help topics that point at no topic's title:\n" + "\n".join(wrong)


# ── the project's files ──────────────────────────────────────────────


def _file_map() -> str:
    text = _text(ROOT / "docs" / "engineering" / "SCHEMA_NOTES.md")
    return text.split("## Entity → file map", 1)[1].split("\n## ", 1)[0]


def _layout_paths() -> dict[str, bool]:
    """Every path a ProjectPaths property names, relative to the project, and whether it is a directory."""
    import inspect

    from latris.repo.layout import ProjectPaths

    paths = ProjectPaths(Path("/p"))
    out = {}
    for name, member in inspect.getmembers(ProjectPaths):
        if isinstance(member, property) and isinstance(value := getattr(paths, name), Path) and value != paths.root:
            rel = value.relative_to("/p").as_posix()
            out[rel] = "." not in value.name or name.endswith("_dir")
    return out


@cache
def _package_source() -> str:
    return "\n".join(_text(p) for p in PKG.rglob("*.py"))


def _made_by_a_method(path: str) -> bool:
    """A path one of ProjectPaths' methods makes: a view, a type's roles, its parameters or its contract."""
    from latris.schema.model_types import list_model_types

    types = {s.id: s for s in list_model_types()}
    if re.fullmatch(r"views/(\{[^}]+\}|<[^>]+>)\.yaml|views/contracts/(\{[^}]+\}|<[^>]+>)\.yaml", path):
        return True
    if m := re.fullmatch(r"views/(?:\w+)\.yaml|views/contracts/(\w+)\.yaml", path):
        return m.group(1) is None or m.group(1) in types
    if m := re.fullmatch(r"views/roles/(\w+|\{[^}]+\})-roles\.yaml", path):
        return m.group(1).startswith("{") or m.group(1) in types
    if m := re.fullmatch(r"views/parameters/([a-z_]+)-([a-z_]+|\{[a-z_,]+\})\.yaml", path):
        kind, attrs = m.groups()
        return kind in types and all(
            a in types[kind].values or f'"{a}"' in _package_source() for a in attrs.strip("{}").split(",")
        )
    return False


def test_the_file_map_is_the_layout() -> None:
    fmap = _file_map()
    layout = _layout_paths()
    named = set()
    for cell in re.findall(r"^\|[^|]*\|[^|]*\|(.*)\|\s*$", fmap, re.M):
        named |= {p.rstrip("/") for p in re.findall(r"`([^`\s]+)`", cell) if "/" in p or "." in p}
    wrong = []
    for path in sorted(named):
        directory = re.sub(r"/[^/]*[<{][^/]*$", "", path)  # a file named by a pattern: its directory
        if path in layout or (directory != path and directory in layout) or _made_by_a_method(path):
            continue
        wrong.append(f"the file map names {path}, which repo/layout.py doesn't make")
    for path, is_dir in sorted(layout.items()):
        if not is_dir and path not in named:
            wrong.append(f"repo/layout.py makes {path}; the file map leaves it out")
    assert wrong == [], "SCHEMA_NOTES.md → Entity → file map:\n" + "\n".join(wrong)


def _has_section(doc: Path, title: str) -> bool:
    """A heading, or a paragraph that opens with the title in bold (`**The model map is formalism-free; ...**`)."""
    text = _prose(_text(doc))
    headings = {m.strip().strip("*`").lower() for m in re.findall(r"^#{1,6}\s+(.*?)\s*#*$", text, re.M)}
    return title.lower() in headings or re.search(rf"^\*\*{re.escape(title)}", text, re.M | re.I) is not None


def test_sections_cited_by_name_exist() -> None:
    """Code and docs cite a section as `DOC.md → "Heading"`; a rewrite that renames the heading orphans them."""
    by_name: dict[str, list[Path]] = {}
    for p in sorted(ROOT.rglob("*.md")):
        if not {".venv", "node_modules", ".git"} & set(p.parts):
            by_name.setdefault(p.name, []).append(p)
    sources = [*DOCS, *PKG.rglob("*.py"), *(ROOT / "tests").rglob("*.py"), *(ROOT / "scripts").glob("*.py")]
    wrong = []
    for src in sources:
        for i, line in enumerate(_text(src).splitlines(), 1):
            for name, heading in re.findall(r"\b([A-Za-z_-]+\.md)\s*→\s*\"([^\"]+)\"", line):
                docs = by_name.get(name)
                if docs and not any(_has_section(d, heading) for d in docs):
                    wrong.append(f"{_rel(src)}:{i}: {name} has no section \"{heading}\"")
    assert wrong == [], "sections cited by name that aren't there:\n" + "\n".join(wrong)
