"""The single YAML chokepoint. All YAML reads and writes go through this module.

Guarantees:
- UTF-8 on disk (defeats the Windows cp1252 trap).
- LF line endings on disk (matches .gitattributes).
- Atomic writes via tmp-file + os.replace.
- Deterministic output: pydantic field order → YAML key order, no sorting beyond that.
- Byte-identical round-trip: dump → load → dump produces identical bytes.
"""

from __future__ import annotations

import copy
import io
import json
import os
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Sequence
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel
from ruamel.yaml import YAML
from ruamel.yaml.representer import SafeRepresenter

T = TypeVar("T", bound=BaseModel)


class _Representer(SafeRepresenter):
    r"""The safe representer, except that text holding U+0085 (NEL, "next line") is double-quoted.

    YAML counts U+0085 as a line break, and a line break inside a single-quoted or plain scalar folds
    to a space on reading, so ``"a\x85b"`` came back as ``"a b"`` (#176). A double-quoted scalar
    escapes it as ``\N``. It reaches text pasted from a Windows-1252 source read as Latin-1, where
    0x85 is the ellipsis. Every other string is written as before.
    """

    def represent_str(self, data: str):
        if "\x85" in data:
            return self.represent_scalar("tag:yaml.org,2002:str", data, style='"')
        return super().represent_str(data)


_Representer.add_representer(str, _Representer.represent_str)


def _make_yaml() -> YAML:
    y = YAML(typ="safe", pure=True)
    y.Representer = _Representer
    y.default_flow_style = False
    y.allow_unicode = True
    y.indent(mapping=2, sequence=4, offset=2)
    # Don't sort keys — preserve pydantic field order.
    y.sort_base_mapping_type_on_output = False  # type: ignore[attr-defined]
    return y


def _make_loader() -> YAML:
    """A parser for reading: libyaml's C scanner and parser where ``ruamel.yaml.clib`` is installed.

    About six times faster than the pure-Python parser, and the data is the same: ruamel keeps its
    own YAML 1.2 resolver on top of the C parser, so ``no``, ``on`` or ``1:30`` still read as text
    (``tests/repo/test_yaml_io.py`` holds the two to the same answer). Without the C extension ruamel
    uses its pure-Python parser; text the C parser refuses is read by it too (:func:`_load_text`).
    Writing stays pure (:func:`_make_yaml`): files are byte-for-byte what they were.
    """
    return YAML(typ="safe", pure=False)


def _load_text(text: str):
    """``text`` parsed by the C parser, or by the pure-Python one when the C parser refuses it.

    libyaml follows YAML 1.1's scanner, which refuses some YAML 1.2 the pure parser reads (a ``:``
    inside a plain scalar in a ``[...]`` list, such as a timestamp). A second parse gives those their
    1.2 reading, and text neither parser reads raises the pure parser's error, as before.
    """
    from ruamel.yaml.error import YAMLError

    try:
        return _make_loader().load(text)
    except YAMLError:
        return _make_yaml().load(text)


# NOTE: ruamel.yaml's YAML instances are NOT thread-safe — their internal
# parser/scanner/composer/emitter maintain stateful buffers that corrupt
# under concurrent access (e.g. uvicorn's thread pool). Both reads (load_model)
# and writes (dump_model) therefore create a fresh instance per call rather
# than sharing one. The cost is negligible; the safety is not.


def atomic_replace(tmp: str | os.PathLike, path: str | os.PathLike) -> None:
    """``os.replace`` with retry/backoff for transient Windows file locks.

    On Windows, ``os.replace`` raises ``PermissionError`` (WinError 5/32) when
    another process momentarily holds a handle on the destination — most often
    antivirus, the search indexer, or cloud-sync (OneDrive) scanning a file we
    just wrote. The lock is fleeting, so a few short retries reliably clears it.
    This is most visible on write-heavy loops like compose's per-node adds.

    On POSIX this is a plain ``os.replace`` (the loop succeeds first try).

    The single chokepoint for atomic file replacement — every ``tmp + replace``
    write across the package routes through here so the retry lives in one place.
    """
    delays = (0.01, 0.03, 0.06, 0.12, 0.25)
    for i, delay in enumerate(delays):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            # Last attempt: fall through to a final try that surfaces the error.
            if i == len(delays) - 1:
                break
            time.sleep(delay)
    os.replace(tmp, path)


def _normalise_for_yaml(data):
    """Convert pydantic JSON-mode output into plain Python primitives for ruamel.

    `model.model_dump(mode="json")` already returns JSON-safe types (datetimes
    stringified, etc.), so this is a no-op except that it forces pure dicts/lists
    (no pydantic-specific subclasses).
    """
    if isinstance(data, dict):
        return {k: _normalise_for_yaml(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_normalise_for_yaml(v) for v in data]
    return data


def _emit(data) -> str:
    buf = io.StringIO()
    _make_yaml().dump(data, buf)
    text = buf.getvalue()
    return text if text.endswith("\n") else text + "\n"


# Emitted text of one entry in a top-level list, by the entry's JSON. A log (evidence, assumptions…) is
# rewritten whole after each change, so a build citing hundreds of sources re-emitted every earlier
# entry each time: quadratic in the entries, and ruamel's pure emitter is slow (#163). An entry's text
# doesn't depend on its neighbours, so each is emitted once and reused.
_item_cache: OrderedDict[str, str] = OrderedDict()
_item_cache_lock = threading.Lock()
_ITEM_CACHE_MAX = 50_000


def _item_text(item) -> str:
    """One top-level list entry's lines (``  - key: …``), as the whole-file dump would write them."""
    key = json.dumps(item, ensure_ascii=False)
    with _item_cache_lock:
        if key in _item_cache:
            _item_cache.move_to_end(key)
            return _item_cache[key]
    text = _emit({"_": [item]}).split("\n", 1)[1]  # drop the "_:" line
    with _item_cache_lock:
        _item_cache[key] = text
        while len(_item_cache) > _ITEM_CACHE_MAX:
            _item_cache.popitem(last=False)
    return text


def _dump_text(data) -> str:
    """``data`` as YAML, byte for byte what one pure ruamel dump of it writes.

    A top-level mapping is written key by key, and the entries of a list of mappings one by one
    through :func:`_item_text`: block style puts each at the same indent whatever surrounds it.
    ``tests/repo/test_yaml_io.py`` holds this to the single dump.
    """
    if not isinstance(data, dict) or not data:
        return _emit(data)
    parts = []
    for k, v in data.items():
        if isinstance(v, list) and v and all(isinstance(i, dict) and i for i in v):
            head = _emit({k: [{}]}).split("\n", 1)[0]  # the key's own line, quoted as the dump quotes it
            parts.append(head + "\n" + "".join(_item_text(i) for i in v))
        else:
            parts.append(_emit({k: v}))
    return "".join(parts)


def atomic_write_text(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` atomically (UTF-8, LF), creating parent dirs.

    The temp file gets a unique name next to ``path`` so two concurrent
    writers of the same file can't clobber or delete each other's temp file;
    the last ``os.replace`` wins whole, never a mix of the two.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:12]}.tmp")
    try:
        # newline="" prevents Python from translating \n → \r\n on Windows.
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        atomic_replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def rewrite_jsonl(records: Sequence[BaseModel], path: Path) -> None:
    """Atomically replace a JSONL file with ``records`` (one per line)."""
    atomic_write_text(
        path, "".join(json.dumps(r.model_dump(mode="json"), ensure_ascii=False) + "\n" for r in records)
    )


def dump_model(model: BaseModel, path: Path) -> None:
    """Serialise a pydantic model to ``path`` atomically (see :func:`atomic_write_text`).

    A model may name fields its file leaves out while they are empty (``OMIT_WHEN_EMPTY``), or while they
    hold their default (``OMIT_WHEN_DEFAULT``): a field added to a file that earlier versions also read,
    which then stays as it was until the field is used. This
    holds for a model anywhere in the file (each source in the reference library), not only the top one."""
    data = model.model_dump(mode="json")
    _omit_empty(model, data)
    atomic_write_text(path, _dump_text(_normalise_for_yaml(data)))


def _omit_empty(model: BaseModel, data: dict) -> None:
    """Drop, from ``data`` (``model`` dumped), each empty field a model in it names in ``OMIT_WHEN_EMPTY``,
    and each field it names in ``OMIT_WHEN_DEFAULT`` that holds its default."""
    for name in getattr(type(model), "OMIT_WHEN_EMPTY", ()):
        if not data.get(name):
            data.pop(name, None)
    for name in getattr(type(model), "OMIT_WHEN_DEFAULT", ()):
        if getattr(model, name, None) == type(model).model_fields[name].get_default(call_default_factory=True):
            data.pop(name, None)
    for name in type(model).model_fields:
        value, dumped = getattr(model, name, None), data.get(name)
        if isinstance(value, BaseModel) and isinstance(dumped, dict):
            _omit_empty(value, dumped)
        elif isinstance(value, list) and isinstance(dumped, list) and len(value) == len(dumped):
            for item, item_data in zip(value, dumped, strict=True):
                if isinstance(item, BaseModel) and isinstance(item_data, dict):
                    _omit_empty(item, item_data)
        elif isinstance(value, dict) and isinstance(dumped, dict):
            for key, item in value.items():
                item_data = dumped.get(key)
                if isinstance(item, BaseModel) and isinstance(item_data, dict):
                    _omit_empty(item, item_data)


def load_raw_text(text: str):
    """Parse YAML text as plain data (dicts/lists); ``{}`` for an empty document."""
    return _parse(text)


def load_raw(path: Path):
    """Read YAML from ``path`` as plain data (dicts/lists), without validation.

    For store-agnostic maintenance (e.g. removing every row that points at a
    deleted element) where the concrete pydantic class varies by file.
    """
    data = _load_text(path.read_text(encoding="utf-8"))
    return {} if data is None else data


def dump_raw(data, path: Path) -> None:
    """Write plain data loaded with :func:`load_raw` back to ``path`` atomically."""
    atomic_write_text(path, _dump_text(data))


def load_model(cls: type[T], path: Path) -> T:
    """Read YAML from ``path`` and validate it into an instance of ``cls``.

    Creates a fresh YAML parser per call to avoid thread-safety issues
    when uvicorn serves concurrent requests (ruamel.yaml's internal
    parser state is not safe to share across threads).

    Parsing is the expensive part (validation is cheap), and one operation often reads the same file many times — a
    report render reads the conceptual model dozens of times — so parsed
    text is cached (see :func:`_parse`). Every call still validates a fresh
    copy: callers own what they get back. Text that isn't YAML raises ``ValueError`` naming the file,
    as :func:`load_model_from_string` does.
    """
    from ruamel.yaml.error import YAMLError

    text = path.read_text(encoding="utf-8")
    try:
        data = _parse(text)
    except YAMLError as exc:
        raise ValueError(f"{path.name}: not valid YAML: {' '.join(str(exc).split())}") from exc
    return cls.model_validate(data)


# Parsed YAML keyed on the text itself, so a hit is exactly what parsing would
# give — no reliance on file timestamps, which are too coarse to see two quick
# writes. Reading a file is cheap; parsing it is what costs.
_PARSE_CACHE_MAX = 128
_parse_cache: OrderedDict[str, object] = OrderedDict()
_parse_cache_lock = threading.Lock()


def _parse(text: str) -> object:
    """``text`` parsed (a deep copy, safe to mutate); ``{}`` for an empty document."""
    with _parse_cache_lock:
        if text in _parse_cache:
            _parse_cache.move_to_end(text)
            return copy.deepcopy(_parse_cache[text])
    data = _load_text(text)
    if data is None:
        data = {}
    with _parse_cache_lock:
        _parse_cache[text] = data
        while len(_parse_cache) > _PARSE_CACHE_MAX:
            _parse_cache.popitem(last=False)
    return copy.deepcopy(data)


def load_model_or_default(cls: type[T], path: Path) -> T:
    """:func:`load_model`, or a fresh ``cls()`` when the file doesn't exist yet."""
    return load_model(cls, path) if path.exists() else cls()


def load_model_from_string(cls: type[T], text: str) -> T:
    """Parse YAML from a string and validate into an instance of ``cls``.

    Used by lineage operations to parse ``git show`` output without
    writing to a temp file, and to read text a person supplies (a build spec): text that isn't valid YAML
    or JSON raises ``ValueError`` saying where, like any other invalid input.
    """
    from ruamel.yaml.error import YAMLError

    try:
        data = _parse(text)
    except YAMLError as exc:
        raise ValueError(f"not valid YAML or JSON: {' '.join(str(exc).split())}") from exc
    return cls.model_validate(data)


def dump_jsonl_append(record: BaseModel, path: Path, *, exclude: set[str] | None = None) -> None:
    """Append a single pydantic record to a JSONL file (one record per line).

    ``exclude`` names fields left out of the line (a record whose optional fields are written only when they
    hold something). No atomic guarantees — append-only files accept partial tails as a natural
    consequence of being append-only. UTF-8 and LF explicit.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record.model_dump(mode="json", exclude=exclude or None), ensure_ascii=False)
    with open(path, "a", encoding="utf-8", newline="") as f:
        f.write(line + "\n")


def iter_jsonl(cls: type[T], path: Path):
    """Iterate validated records from a JSONL file."""
    if not path.exists():
        return
    with open(path, encoding="utf-8") as f:
        for raw in f:
            raw = raw.strip()
            if not raw:
                continue
            yield cls.model_validate_json(raw)


def iter_jsonl_text(cls: type[T], text: str):
    """Iterate validated records from the text of a JSONL file (one read from a commit, say)."""
    for raw in text.splitlines():
        raw = raw.strip()
        if raw:
            yield cls.model_validate_json(raw)
