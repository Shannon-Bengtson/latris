"""The verbs every kind of provenance entry shares (``list``, ``show``, ``edit``, ``close``, ``remove``),
declared once and registered per kind: ``latris assumption list`` and ``GET /api/provenance/assumptions``,
``latris challenge close`` and ``POST /api/challenges/{entry}/close`` (``schema/provenance.ENTRY_VERBS``).

A kind's own module (``specs/assumption.py`` …) declares its ``add``, which takes what that kind needs, and
calls ``entry_verbs`` for the rest, so they are spelled and behave the same for every kind. A kind that
doesn't have a verb says why in ``schema/provenance.VERBS_NOT_FOR``; ``tests/cli/test_entry_verbs.py`` checks
every other pair exists.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, create_model

from latris.operations.spec import Arg, Done, OpContext, Opt, operation

TARGET_HELP = (
    "What it's about: a factor's label or ID, a link as 'From -> To', a source's key, a dataset's or scenario's name, "
    "or another thing's ID (a result, a finding). Where a name is two things, say which: dataset:Survey. "
    "Omit for the model."
)
ATTRIBUTE_HELP = "The one claim about the target it concerns (e.g. polarity, description)."
ENTRY_HELP = "Its ID, or the start of it."


def target_opt(extra: str = "") -> Any:
    return Opt(None, "--target", "-t", help=TARGET_HELP + extra)


def attribute_opt(extra: str = "") -> Any:
    return Opt(None, "--attribute", "-a", help=ATTRIBUTE_HELP + extra)


def rationale_opt(help: str, *, required: bool = False) -> Any:  # noqa: A002
    return Opt(... if required else None, "--rationale", "-r", help=help)


def example_id(kind: str) -> str:
    """The ID of the one entry of ``kind`` the parity fixture holds (``tests/test_operation_parity.py``), so
    the examples can name it: the same in both copies of the project."""
    from latris.schema.provenance import ENTRY_KINDS

    order = [k.name for k in ENTRY_KINDS] + ["session", "prediction"]
    return f"{kind}_{'0' * 24}{order.index(kind) + 10:02d}"


def _title(kind: str) -> str:
    return kind.capitalize()


def _inputs(kind: str, verb: str, **fields: Any) -> type[BaseModel]:
    """An inputs model named for the kind and the verb (``AssumptionListInput``): the OpenAPI document names
    each one apart."""
    model = create_model(f"{_title(kind)}{verb.capitalize()}Input", **fields)  # type: ignore[call-overload]
    model.__module__ = __name__
    return model  # type: ignore[no-any-return]


def _declare(name: str, fn: Callable[..., Any], inputs: type[BaseModel], returns: Any, doc: str,
             **kw: Any) -> None:
    fn.__annotations__ = {"inp": inputs, "ctx": OpContext, "return": returns}
    fn.__doc__ = doc
    fn.__name__ = name.replace(".", "_")
    fn.__module__ = __name__
    operation(name, cli=name.replace(".", " "), **kw)(fn)


def entry_verbs(kind: str, base: str, step: str, *, examples: dict[str, list[dict[str, Any]]] | None = None) -> None:
    """Declare ``<kind>.list|show|edit|close|remove`` (those the kind has) at ``base`` (``/api/provenance/
    assumptions``): ``GET base``, ``GET base/{entry}``, ``PATCH base/{entry}``, ``POST base/{entry}/close``
    and ``DELETE base/{entry}``. ``examples`` replaces a verb's default examples."""
    from latris.operations.provenance_view import EntryView
    from latris.schema.provenance import ENTRY_VERBS, VERBS_NOT_FOR, entry_kind_named

    k = entry_kind_named(kind)
    model = k.model
    has = {verb for verb in ENTRY_VERBS if (kind, verb) not in VERBS_NOT_FOR}
    given = examples or {}
    ident = example_id(kind)

    def ex(verb: str, default: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return given.get(verb, default)

    if "list" in has:
        list_in = _inputs(kind, "list", target=(str | None, target_opt()), attribute=(str | None, attribute_opt()),
                          open_only=(bool, Opt(False, "--open", help="Leave out the ones that have been closed.")))

        def list_(inp: Any, ctx: OpContext) -> list[Any]:
            from latris.operations import provenance

            return provenance.list_entries(kind, target=inp.target, attribute=inp.attribute,
                                           standing_only=inp.open_only, root=ctx.root)

        _declare(f"{kind}.list", list_, list_in, list[model],  # type: ignore[valid-type]
                 f"List {k.heading.lower()}: every one, or those about one thing.",
                 route=("GET", base), step=step, output=list[model], examples=ex("list", [{}]))  # type: ignore[valid-type]

    if "show" in has:
        show_in = _inputs(kind, "show", entry=(str, Arg(help=ENTRY_HELP)))

        def show(inp: Any, ctx: OpContext) -> EntryView:
            from latris.operations import provenance, provenance_view

            return provenance_view.view(provenance.get_entry(inp.entry, kind=kind, root=ctx.root), root=ctx.root)

        _declare(f"{kind}.show", show, show_in, EntryView,
                 f"Show {k.words} in full: what it says and is about, who it is by, and what became of it.",
                 route=("GET", f"{base}/{{entry}}"), step=step, output=EntryView,
                 examples=ex("show", [{"entry": ident}]))

    if "edit" in has:
        edit_in = _inputs(
            kind, "edit", entry=(str, Arg(help=ENTRY_HELP)),
            statement=(str | None, Opt(None, "--statement", "-s", help="What it says, replaced.")),
            rationale=(str | None, rationale_opt("Why, replaced.")),
            target=(str | None, target_opt(" Pass '' for the model.")),
            attribute=(str | None, attribute_opt(" Pass '' for none.")),
        )

        def edit(inp: Any, ctx: OpContext) -> Done[Any]:
            from latris.operations import provenance

            edited, sha = provenance.edit_entry(inp.entry, statement=inp.statement, rationale=inp.rationale,
                                                target=inp.target, attribute=inp.attribute, kind=kind,
                                                root=ctx.root)
            return Done(edited, sha)

        _declare(f"{kind}.edit", edit, edit_in, Done[model],  # type: ignore[valid-type]
                 f"Change what {k.words} says, why, or what it is about. Only what you give changes; an edited "
                 "entry is no longer checked.",
                 route=("PATCH", f"{base}/{{entry}}"), step=step, output=model, mutates=True,
                 examples=ex("edit", [{"entry": ident, "statement": "Better words"}]))

    if "close" in has:
        outcomes = model.OUTCOMES
        which = (f"How it ended: {' | '.join(outcomes)}." if len(outcomes) > 1
                 else f"How it ended (always: {outcomes[0]}).")
        close_in = _inputs(kind, "close", entry=(str, Arg(help=ENTRY_HELP)),
                           # the kind's own outcomes, so the API names them and refuses any other
                           outcome=(Literal[outcomes] | None,  # type: ignore[valid-type]
                                    Opt(None, "--outcome", "-o", help=which)),
                           rationale=(str, rationale_opt("Why: for a question, the answer.", required=True)))

        def close(inp: Any, ctx: OpContext) -> Done[Any]:
            from latris.operations import provenance

            ctx.require_person(f"Closing {k.words}")
            closed, sha = provenance.close_entry(inp.entry, outcome=inp.outcome, rationale=inp.rationale, kind=kind,
                                                 root=ctx.root)
            return Done(closed, sha)

        _declare(f"{kind}.close", close, close_in, Done[model],  # type: ignore[valid-type]
                 f"Close {k.words} ({', '.join(outcomes)}). It stays on record with the outcome, the reason, who "
                 "closed it and when.",
                 route=("POST", f"{base}/{{entry}}/close"), step=step, output=model, mutates=True, person=True,
                 examples=ex("close", [{"entry": ident, "outcome": outcomes[0], "rationale": "It no longer applies."}]))

    if "remove" in has and kind != "evidence":  # a citation's remove also takes the claim and the source
        remove_in = _inputs(kind, "remove", entry=(str, Arg(help=ENTRY_HELP)))

        def remove(inp: Any, ctx: OpContext) -> Done[Any]:
            from latris.operations import provenance

            if ctx.confirmed_by_person:  # an agent removing what the person wrote, at their word
                ctx.require_person(f"Removing {k.words}")
            removed, sha = provenance.remove_entry(inp.entry, kind=kind, root=ctx.root)
            return Done(removed, sha)

        _declare(f"{kind}.remove", remove, remove_in, Done[model],  # type: ignore[valid-type]
                 f"Take {k.words} off the record: for a mistake, such as the wrong target. One that no longer "
                 "applies is closed instead, so it stays in the audit.",
                 route=("DELETE", f"{base}/{{entry}}"), step=step, output=model, mutates=True, person=True,
                 examples=ex("remove", [{"entry": ident}]))


def add_entry_op(kind: str, base: str, step: str, *, statement_help: str, rationale_help: str,
                 rationale_required: bool = False, doc: str, examples: list[dict[str, Any]]) -> None:
    """Declare ``<kind>.add`` (``POST base``): an entry that says something, about a thing, and why."""
    add_in = _inputs(kind, "add", statement=(str, Arg(help=statement_help)),
                     rationale=(str if rationale_required else str | None,
                                rationale_opt(rationale_help, required=rationale_required)),
                     target=(str | None, target_opt()), attribute=(str | None, attribute_opt()))
    from latris.schema.provenance import entry_kind_named

    model = entry_kind_named(kind).model

    def add(inp: Any, ctx: OpContext) -> Done[Any]:
        from latris.operations import provenance

        entry, sha = provenance.add_entry(kind, inp.statement, rationale=inp.rationale, target=inp.target,
                                          attribute=inp.attribute, root=ctx.root)
        return Done(entry, sha)

    _declare(f"{kind}.add", add, add_in, Done[model], doc, route=("POST", base), step=step, output=model,  # type: ignore[valid-type]
             mutates=True, examples=examples)
