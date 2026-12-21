"""Working and workshop sessions (``latris session record``, ``/api/provenance/sessions``)."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, field_validator

from latris.operations.spec import Done, OpContext, Opt, operation
from latris.schema.provenance import Session


class SessionRecordInput(BaseModel):
    held_at: date = Opt(..., "--date", help="Date the session was held (YYYY-MM-DD).")
    attendees: list[str] = Opt([], "--attendee", "-a", help="Attendee name. Repeat for multiple attendees.")
    notes: str | None = Opt(None, "--notes", help="Short notes.")
    notes_file: str | None = Opt(None, "--notes-file",
                                 help="Path to a separate notes/transcript file (relative to project).")

    @field_validator("held_at", mode="before")
    @classmethod
    def _day(cls, value: object) -> object:
        if isinstance(value, str):
            try:
                return date.fromisoformat(value)
            except ValueError as exc:
                raise ValueError(f"--date must be YYYY-MM-DD, got {value!r}") from exc
        return value


@operation("session.record", cli="session record", route=("POST", "/api/provenance/sessions"), step="references",
           mutates=True, output=Session, examples=[{"held_at": "2026-01-05", "attendees": ["Ana", "Ben"]}])
def record(inp: SessionRecordInput, ctx: OpContext) -> Done[Session]:
    """Record a working or workshop session."""
    from latris.operations import provenance

    entry, sha = provenance.record_session(inp.held_at, list(inp.attendees), notes=inp.notes,
                                           notes_file=inp.notes_file, root=ctx.root)
    return Done(entry, sha)
