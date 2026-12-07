"""A model read in from another tool's format (``latris import``, ``POST /api/import``). The formats come
from the registry (``operations/formats.py``); writing one out is ``export model``
(``operations/specs/export.py``).

The file comes as ``text``; the CLI reads its FILE argument (or - for stdin) into it
(``cli/import_cmd.py``), because a route has no file to read.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from latris.operations.formats import Imported
from latris.operations.spec import Done, OpContext, Opt, operation

# What an import can carry out: the map's structure, and a model type's values when the format is a type's.
CARRIES = ("build.structure", "formalise")

_LINKS = "from,to,polarity,rationale\nTraining,Retention,+,People who are trained stay longer.\nWorkload,,,\n"


class ImportInput(BaseModel):
    format: str = Opt(..., "--format", "-f", help="The file's format (`latris export formats` lists them).")
    text: str | None = Opt(None, "--text", hidden=True, help="The file's contents (the CLI reads FILE into it).")
    name: str | None = Opt(None, "--name", help="What to record the import under (default: the file's name).")
    reuse: bool = Opt(False, "--reuse",
                      help="Use factors and links the project already has as they are (the file fills only "
                           "what they lack) instead of refusing the file.")
    dry_run: bool = Opt(False, "--dry-run",
                        help="Say what the import would add, reuse and change, or why it can't; change nothing.")


def _fails(result: Imported) -> int:
    return int(result.preview is not None and not result.preview.ok)


@operation("import", cli="import", route=("POST", "/api/import"), step="composite", mutates=True,
           output=Imported, fails_when=_fails,
           examples=[{"format": "links-csv", "text": _LINKS, "name": "links.csv", "dry_run": True},
                     {"format": "links-csv", "text": _LINKS, "name": "links.csv", "reuse": True}])
def import_(inp: ImportInput, ctx: OpContext) -> Done[Imported]:
    """Bring in a model from a file in another tool's format, as one commit.

    The file is read into a build spec and built as `latris build` builds one:
    checked in full first, and nothing changes if anything doesn't resolve.
    What comes in is recorded as imported, and the import itself once (what,
    from which file, by whom). `left_out` lists what the file holds that
    wasn't taken. With ``dry_run``, nothing changes.
    """
    from latris.operations import formats

    if inp.text is None:
        raise ValueError("no file given: name the file to read (or - for stdin)")
    existing: Literal["refuse", "reuse"] = "reuse" if inp.reuse else "refuse"
    result = formats.import_model(inp.text, format=inp.format, name=inp.name, existing=existing,
                                  verified_by=ctx.by(None), dry_run=inp.dry_run, root=ctx.root)
    return Done(result, result.built.commit_sha if result.built else None)
