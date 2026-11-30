"""A reader for R's data files (``.rda`` / ``.RData``), enough for the data frames R packages ship.

R packages distribute their datasets this way, and some replications read one that can't be shipped with
Latris (``operations/replications.py::fetch_external``). This reads R's serialization format, version 2 or
3, XDR (binary) encoding, gzip, bzip2 or xz compressed: logical, integer, double and character vectors,
factors, lists and data frames, with their attributes. Anything else (functions, environments, compact
ALTREP vectors other than the integer sequences R uses for row names) is refused with the type it met.
"""

from __future__ import annotations

import bz2
import gzip
import lzma
import struct
from typing import Any

_NA_INT = -(2**31)
NIL, SYM, LIST, CHAR, LGL, INT, REAL, STR, VEC, ALTREP, ATTRLANG, ATTRLIST = 0, 1, 2, 9, 10, 13, 14, 16, 19, 238, \
    240, 239
REF, NILVALUE, GLOBALENV, EMPTYENV, BASEENV, MISSINGARG, BASENAMESPACE = 255, 254, 253, 242, 241, 251, 247


class RDataError(ValueError):
    """The file isn't an R data file this reader understands; the message says what it met."""


class _RObj:
    def __init__(self, kind: int, value: Any, attrs: dict[str, Any] | None = None) -> None:
        self.kind, self.value, self.attrs = kind, value, attrs or {}


def _decompress(raw: bytes) -> bytes:
    if raw[:2] == b"\x1f\x8b":
        return gzip.decompress(raw)
    if raw[:3] == b"BZh":
        return bz2.decompress(raw)
    if raw[:6] == b"\xfd7zXZ\x00":
        return lzma.decompress(raw)
    return raw


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.d, self.i, self.refs = data, 0, []  # type: ignore[var-annotated]

    def word(self) -> int:
        (v,) = struct.unpack_from(">i", self.d, self.i)
        self.i += 4
        return v

    def ints(self, n: int) -> list[int]:
        v = list(struct.unpack_from(f">{n}i", self.d, self.i))
        self.i += 4 * n
        return v

    def doubles(self, n: int) -> list[float]:
        v = list(struct.unpack_from(f">{n}d", self.d, self.i))
        self.i += 8 * n
        return v

    def length(self) -> int:
        n = self.word()
        if n == -1:  # a long vector: two words
            hi, lo = self.word(), self.word()
            n = (hi << 32) + lo
        return n

    def item(self) -> Any:  # noqa: C901 — one branch per SEXP type, as R's own reader
        flags = self.word()
        kind, has_attr, has_tag = flags & 0xFF, bool(flags & (1 << 9)), bool(flags & (1 << 10))
        if kind in (NILVALUE, GLOBALENV, EMPTYENV, BASEENV, MISSINGARG, BASENAMESPACE):
            return None
        if kind == REF:
            idx = flags >> 8 or self.word()
            return self.refs[idx - 1]
        if kind == SYM:
            name = self.item()
            self.refs.append(name)
            return name
        if kind == CHAR:
            n = self.word()
            if n == -1:
                return None
            s = self.d[self.i:self.i + n].decode("utf-8", errors="replace")
            self.i += n
            return s
        if kind in (LIST, ATTRLIST, ATTRLANG):
            out: dict[str, Any] = {}
            attrs = self._attrs() if has_attr else {}
            while True:
                tag = self.item() if has_tag else None
                out[tag or f"_{len(out)}"] = self.item()
                nxt = self.word()
                if nxt & 0xFF == NILVALUE:
                    break
                has_attr, has_tag = bool(nxt & (1 << 9)), bool(nxt & (1 << 10))
                if has_attr:
                    self._attrs()
            return _RObj(LIST, out, attrs)
        v: list[Any]
        if kind in (LGL, INT):
            v = [None if x == _NA_INT else (bool(x) if kind == LGL else x) for x in self.ints(self.length())]
        elif kind == REAL:
            v = self.doubles(self.length())  # R's NA is a NaN
        elif kind in (STR, VEC):
            v = [self.item() for _ in range(self.length())]
        elif kind == ALTREP:
            info, state, attr = self.item(), self.item(), self.item()
            cls = info.value.get("_0") if isinstance(info, _RObj) else None
            if cls != "compact_intseq":
                raise RDataError(f"an ALTREP vector of class {cls!r}, which this reader doesn't handle")
            n, start, step = (int(x) for x in state.value)
            obj = _RObj(INT, list(range(start, start + n * step, step)))
            if isinstance(attr, _RObj):
                obj.attrs = {k: _plain(x) for k, x in attr.value.items()}
            return obj
        else:
            raise RDataError(f"an R object of type {kind}, which this reader doesn't handle")
        return _RObj(kind, v, self._attrs() if has_attr else {})

    def _attrs(self) -> dict[str, Any]:
        a = self.item()
        return {k: _plain(x) for k, x in a.value.items()} if isinstance(a, _RObj) else {}


def _plain(x: Any) -> Any:
    return x.value if isinstance(x, _RObj) and x.kind != VEC else x


def _column(obj: _RObj) -> list[Any]:
    levels = obj.attrs.get("levels")
    if levels is not None and obj.kind == INT:  # a factor: codes into its levels
        return [None if c is None else levels[c - 1] for c in obj.value]
    return list(obj.value)


def read_rda(raw: bytes) -> dict[str, Any]:
    """Every data frame in an R data file, by name, as pandas DataFrames."""
    import pandas as pd

    data = _decompress(raw)
    if not data.startswith((b"RDX2\n", b"RDX3\n")):
        raise RDataError("not an R data file (it doesn't start RDX2 or RDX3)")
    r = _Reader(data)
    r.i = 5
    if data[r.i:r.i + 2] != b"X\n":
        raise RDataError("only R's binary (XDR) encoding is read, not its ASCII one")
    r.i += 2
    version = r.word()
    r.word(), r.word()  # the R versions that wrote it and can read it
    if version == 3:
        r.i += 4 + r.word()  # the native encoding's name
    top = r.item()
    out = {}
    for name, obj in (top.value.items() if isinstance(top, _RObj) else []):
        if isinstance(obj, _RObj) and obj.kind == VEC and obj.attrs.get("names"):
            out[name] = pd.DataFrame({col: _column(c) for col, c in zip(obj.attrs["names"], obj.value, strict=True)})
    return out
