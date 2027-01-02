"""Who a request is from: the one place the server's caller is held while a request runs.

The server has no accounts. When a trusted proxy puts several signed-in people in front of one server, it
says who each request is from in headers, and the access-token gate (:mod:`latris.server.access`) reads
them, on a request that passed the token check only, into a :class:`Caller` held here for as long as the
request runs. ``repo/git.py`` answers with the caller's person before the configured identity, so the
commit, and every stored record that names who wrote it, carry the person who made the change.

Lives at the package root (not under ``server/``) because ``repo/`` reads it and may not import upwards.
Nothing outside a request sets it: the command line keeps the configured identity.

The trust rule is ARCHITECTURE.md → "Trust boundary".
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

PERSON_NAME_HEADER = "x-latris-person-name"
PERSON_EMAIL_HEADER = "x-latris-person-email"
AGENT_HEADER = "x-latris-agent"
ROLE_HEADER = "x-latris-role"
HEADERS = (PERSON_NAME_HEADER, PERSON_EMAIL_HEADER, AGENT_HEADER, ROLE_HEADER)


class CallerHeaderError(ValueError):
    """What a request says about who it is from can't be read: a header sent more than once (which one the
    proxy set can't be told), or a value that isn't valid UTF-8."""


@dataclass(frozen=True)
class Caller:
    """Who a request is from, as the proxy in front said. ``None`` is a header that wasn't sent; an empty
    string is one sent empty, which still names a person (the identity guard then refuses it)."""

    name: str | None = None
    email: str | None = None
    agent: str | None = None
    role: str | None = None

    @property
    def person(self) -> tuple[str, str] | None:
        """The person as ``(name, email)``, or None when the request named no person. A request that sent
        only one of the two is still that person, with the other empty: the missing half is never filled
        in from the configured identity, which is somebody else."""
        if self.name is None and self.email is None:
            return None
        return self.name or "", self.email or ""


_CALLER: ContextVar[Caller | None] = ContextVar("latris_caller", default=None)


def current() -> Caller | None:
    """The caller of the request running now, or None (no request, or one that said nothing)."""
    return _CALLER.get()


def person() -> tuple[str, str] | None:
    """The person the request running now is from, as ``(name, email)``, or None."""
    now = _CALLER.get()
    return now.person if now is not None else None


@contextmanager
def acting_as(caller: Caller | None) -> Iterator[None]:
    """Inside, everything is done as ``caller``. None is nobody: the configured identity, as outside."""
    token = _CALLER.set(caller)
    try:
        yield
    finally:
        _CALLER.reset(token)


def _text(name: str, raw: bytes) -> str:
    """A header's value as text, read as UTF-8 strictly (the founder's decision, latris#595): the proxy
    sends a name's UTF-8 bytes as they are. Bytes that aren't valid UTF-8 are refused, never guessed at
    (as Latin-1, say), since a garbled name would be recorded for good in the history."""
    try:
        return raw.decode("utf-8").strip()
    except UnicodeDecodeError:
        raise CallerHeaderError(f"the header {name} isn't valid UTF-8") from None


def from_headers(headers: Iterable[tuple[bytes, bytes]]) -> Caller | None:
    """The caller a request's raw headers name, or None when they name nobody.

    Only for a request that passed the access-token check: anyone can set a header. Raises
    :class:`CallerHeaderError` when one of the headers is sent twice (a proxy that added its own beside the
    outside request's, instead of replacing it) or holds a value that isn't valid UTF-8."""
    found: dict[str, str] = {}
    for raw_name, raw_value in headers:
        name = raw_name.decode("latin-1").lower()
        if name not in HEADERS:
            continue
        if name in found:
            raise CallerHeaderError(f"the header {name} was sent more than once")
        found[name] = _text(name, raw_value)
    if not found:
        return None
    return Caller(
        name=found.get(PERSON_NAME_HEADER),
        email=found.get(PERSON_EMAIL_HEADER),
        agent=found.get(AGENT_HEADER) or None,
        role=found.get(ROLE_HEADER) or None,
    )
