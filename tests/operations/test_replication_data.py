"""Data a replication fetches rather than ships (its licence doesn't allow shipping it): fetched once,
checked against its checksum, converted to CSV and cached; an R data file read without R."""

from __future__ import annotations

import gzip
import hashlib
import struct

import pandas as pd
import pytest

from latris.operations import library
from latris.operations import replications as ops
from latris.operations._rdata import RDataError, read_rda
from latris.schema.replication import ExternalData


def _rda(frames: dict[str, dict[str, list]]) -> bytes:
    """A gzip-compressed RDX2 file holding ``frames`` (int, float, str→factor columns), written by hand to
    R's serialization format, so the reader is tested without R."""
    out = bytearray(b"RDX2\nX\n")
    w = lambda *xs: out.extend(struct.pack(f">{len(xs)}i", *xs))  # noqa: E731

    def char(s: str) -> None:
        w(0x00040009, len(s.encode()))
        out.extend(s.encode())

    def sym(s: str) -> None:
        w(1)
        char(s)

    def strs(xs: list[str]) -> None:
        w(16, len(xs))
        for x in xs:
            char(x)

    def attrs(pairs: list[tuple[str, callable]]) -> None:  # type: ignore[valid-type]
        for tag, write in pairs:
            w(0x00000402)  # LISTSXP with a tag
            sym(tag)
            write()
        w(254)

    w(2, 0x030000, 0x020300)
    for name, cols in frames.items():
        w(0x00000402)
        sym(name)
        w(0x00000213, len(cols))  # VECSXP with attributes
        for vals in cols.values():
            if isinstance(vals[0], str):
                levels = sorted(set(vals))
                w(0x0000030D, len(vals), *[levels.index(v) + 1 for v in vals])  # INTSXP, object, attributes
                attrs([("levels", lambda lv=levels: strs(lv)), ("class", lambda: strs(["factor"]))])
            elif isinstance(vals[0], int):
                w(13, len(vals), *vals)
            else:
                w(14, len(vals))
                out.extend(struct.pack(f">{len(vals)}d", *vals))
        n = len(next(iter(cols.values())))
        attrs([("names", lambda c=list(cols): strs(c)), ("row.names", lambda m=n: w(13, 2, -(2**31), -m)),
               ("class", lambda: strs(["data.frame"]))])
    w(254)
    return gzip.compress(bytes(out))


FRAME = {"t": [1.5, 2.25, 3.0], "dead": [1, 0, 1], "arm": ["b", "a", "b"]}


def test_reads_an_r_data_frame():
    df = read_rda(_rda({"trial": FRAME}))["trial"]
    assert list(df.columns) == ["t", "dead", "arm"]
    assert df["t"].tolist() == FRAME["t"] and df["dead"].tolist() == FRAME["dead"]
    assert df["arm"].tolist() == FRAME["arm"]  # a factor reads as its labels
    with pytest.raises(RDataError, match="RDX2"):
        read_rda(b"not an R file")


def _with(monkeypatch, rep_id: str, ext: ExternalData) -> None:
    rep = ops.get_replication(rep_id).model_copy(update={"external_data": [ext]})
    monkeypatch.setattr(ops, "get_replication", lambda r: rep)


def test_fetches_once_checks_the_checksum_and_converts(monkeypatch):
    raw = _rda({"trial": FRAME, "other": {"x": [1, 2, 3]}})
    ext = ExternalData(name="trial", url="https://example.org/trial.rda", sha256=hashlib.sha256(raw).hexdigest(),
                       format="rda", object="trial", columns=["arm", "t"], citation="a trial", licence="GPL")
    _with(monkeypatch, "asia", ext)
    calls = []
    (path,) = ops.fetch_external("asia", download=lambda url: calls.append(url) or raw)
    assert pd.read_csv(path).to_dict("list") == {"arm": FRAME["arm"], "t": FRAME["t"]}
    assert ops.fetch_external("asia", download=lambda url: calls.append(url) or raw) == [path]
    assert calls == ["https://example.org/trial.rda"]  # cached after the first time
    assert ops.dataset_names("asia") == ["trial.csv"]


def test_a_changed_or_unreachable_file_is_refused_and_check_skips(monkeypatch):
    raw = b"a,b\n1,2\n"
    ext = ExternalData(name="tiny", url="https://example.org/tiny.csv", sha256="0" * 64, citation="x", licence="GPL")
    _with(monkeypatch, "kn-cancer", ext)
    with pytest.raises(ops.ExternalDataError, match="has changed"):
        ops.fetch_external("kn-cancer", download=lambda url: raw)

    def offline(url):
        raise OSError("no network")

    with pytest.raises(ops.ExternalDataError, match="isn't shipped with Latris .GPL."):
        ops.fetch_external("kn-cancer", download=offline)
    monkeypatch.setattr(ops, "fetch_external", lambda rep_id: (_ for _ in ()).throw(ops.ExternalDataError("offline")))
    report = ops.check_replication("kn-cancer")
    assert report.unavailable == "offline" and not report.outcomes


def test_the_library_names_fetched_data_without_fetching():
    entry = library.get_entry("flexsurv-bc")
    assert entry.datasets == ["bc.csv"]
    assert not ops.data_files("flexsurv-bc")  # nothing shipped


def test_cli_reports_a_skip(monkeypatch, git_identity):
    from typer.testing import CliRunner

    from latris.cli.app import app

    def unavailable(rep_id, root=None):
        rep = ops.get_replication(rep_id)
        return ops.ReplicationReport(id=rep.id, title=rep.title, model_type=rep.model_type,
                                     source=rep.source.citation, passed=False, unavailable="couldn't fetch bc")

    monkeypatch.setattr(ops, "check_replication", unavailable)
    out = CliRunner().invoke(app, ["replicate", "check", "flexsurv-bc"])
    assert out.exit_code == 0, out.output
    assert "SKIP" in out.output and "1 skipped" in out.output
