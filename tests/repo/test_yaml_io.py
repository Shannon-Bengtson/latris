"""Tests for the YAML I/O chokepoint (repo/yaml_io.py).

Every piece of persistent state is read/written through this module.
These tests verify round-trip fidelity, atomic writes, JSONL handling,
and edge cases (empty files, blank lines, encoding).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from pydantic import BaseModel, Field

from latris.repo.yaml_io import (
    _normalise_for_yaml,
    dump_jsonl_append,
    dump_model,
    iter_jsonl,
    load_model,
    load_model_from_string,
)

# ── Tiny models for testing ─────────────────────────────────────────


class SimpleModel(BaseModel):
    name: str = ""
    count: int = 0


class NestedModel(BaseModel):
    label: str = ""
    tags: list[str] = Field(default_factory=list)
    meta: dict[str, str] = Field(default_factory=dict)


class DefaultsModel(BaseModel):
    """Model where every field has a default — loading an empty file should work."""

    items: list[str] = Field(default_factory=list)
    active: bool = True


# ── dump_model / load_model round-trip ──────────────────────────────


def test_round_trip_simple(tmp_path: Path) -> None:
    path = tmp_path / "simple.yaml"
    original = SimpleModel(name="hello", count=42)
    dump_model(original, path)
    loaded = load_model(SimpleModel, path)
    assert loaded.name == original.name
    assert loaded.count == original.count


def test_round_trip_nested(tmp_path: Path) -> None:
    path = tmp_path / "nested.yaml"
    original = NestedModel(label="test", tags=["a", "b"], meta={"k": "v"})
    dump_model(original, path)
    loaded = load_model(NestedModel, path)
    assert loaded.label == "test"
    assert loaded.tags == ["a", "b"]
    assert loaded.meta == {"k": "v"}


def test_round_trip_preserves_field_order(tmp_path: Path) -> None:
    """YAML keys should follow pydantic field declaration order, not alphabetical."""
    path = tmp_path / "order.yaml"
    dump_model(NestedModel(label="z", tags=["a"]), path)
    text = path.read_text(encoding="utf-8")
    label_pos = text.index("label")
    tags_pos = text.index("tags")
    meta_pos = text.index("meta")
    assert label_pos < tags_pos < meta_pos


def test_dump_writes_utf8_lf(tmp_path: Path) -> None:
    path = tmp_path / "encoding.yaml"
    dump_model(SimpleModel(name="caf\u00e9"), path)
    raw = path.read_bytes()
    assert b"caf\xc3\xa9" in raw  # UTF-8 encoding of é
    assert b"\r\n" not in raw  # no CRLF, even on Windows
    assert raw.endswith(b"\n")  # trailing newline


def test_dump_ends_with_newline(tmp_path: Path) -> None:
    path = tmp_path / "newline.yaml"
    dump_model(SimpleModel(), path)
    text = path.read_text(encoding="utf-8")
    assert text.endswith("\n")


# ── Atomic write ────────────────────────────────────────────────────


def test_atomic_write_no_tmp_left(tmp_path: Path) -> None:
    path = tmp_path / "atomic.yaml"
    dump_model(SimpleModel(name="ok"), path)
    assert path.exists()
    assert not path.with_suffix(".yaml.tmp").exists()


def test_dump_creates_parent_dirs(tmp_path: Path) -> None:
    path = tmp_path / "a" / "b" / "deep.yaml"
    dump_model(SimpleModel(name="deep"), path)
    assert path.exists()
    loaded = load_model(SimpleModel, path)
    assert loaded.name == "deep"


def test_dump_retries_transient_permission_error(tmp_path: Path, monkeypatch) -> None:
    """A transient WinError-5 lock on the destination should be retried, not raised.

    Simulates antivirus/indexer/OneDrive momentarily holding a handle on the
    file we just wrote — os.replace fails the first time, succeeds on retry.
    """
    import latris.repo.yaml_io as yaml_io

    real_replace = os.replace
    calls = {"n": 0}

    def flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] == 1:
            raise PermissionError(5, "Access is denied")
        return real_replace(src, dst)

    monkeypatch.setattr(yaml_io.os, "replace", flaky_replace)
    monkeypatch.setattr(yaml_io.time, "sleep", lambda _s: None)  # no real delay

    path = tmp_path / "retry.yaml"
    dump_model(SimpleModel(name="resilient", count=9), path)

    assert calls["n"] == 2  # failed once, succeeded on retry
    assert load_model(SimpleModel, path).name == "resilient"
    assert not path.with_suffix(".yaml.tmp").exists()


def test_dump_raises_after_persistent_permission_error(tmp_path: Path, monkeypatch) -> None:
    """A lock that never clears should still surface as PermissionError."""
    import latris.repo.yaml_io as yaml_io

    def always_locked(src, dst):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(yaml_io.os, "replace", always_locked)
    monkeypatch.setattr(yaml_io.time, "sleep", lambda _s: None)

    path = tmp_path / "stuck.yaml"
    try:
        dump_model(SimpleModel(name="nope"), path)
        raised = False
    except PermissionError:
        raised = True
    assert raised


def test_atomic_replace_is_public_and_retries(tmp_path: Path, monkeypatch) -> None:
    """The shared helper is callable directly and retries transient locks."""
    import latris.repo.yaml_io as yaml_io
    from latris.repo.yaml_io import atomic_replace

    real_replace = os.replace
    calls = {"n": 0}

    def flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] == 1:
            raise PermissionError(5, "Access is denied")
        return real_replace(src, dst)

    monkeypatch.setattr(yaml_io.os, "replace", flaky_replace)
    monkeypatch.setattr(yaml_io.time, "sleep", lambda _s: None)

    src = tmp_path / "src.txt"
    src.write_text("payload", encoding="utf-8")
    dst = tmp_path / "dst.txt"
    atomic_replace(src, dst)

    assert calls["n"] == 2
    assert dst.read_text(encoding="utf-8") == "payload"


def test_atomic_replace_is_the_only_raw_os_replace() -> None:
    """Guard: every atomic write routes through atomic_replace.

    Raw ``os.replace`` for file replacement must live ONLY in yaml_io.py
    (the chokepoint). Any other occurrence in the package bypasses the
    Windows file-lock retry — regression-guard the four sites we just fixed.
    """
    import latris

    pkg_root = Path(latris.__file__).parent
    offenders = []
    for py in pkg_root.rglob("*.py"):
        if py.name == "yaml_io.py":
            continue
        text = py.read_text(encoding="utf-8")
        if "os.replace(" in text:
            offenders.append(py.relative_to(pkg_root).as_posix())
    assert offenders == [], f"raw os.replace outside yaml_io.py: {offenders}"


# ── Empty / missing content ─────────────────────────────────────────


def test_load_empty_yaml_returns_defaults(tmp_path: Path) -> None:
    """An empty YAML file should produce a model with all defaults."""
    path = tmp_path / "empty.yaml"
    path.write_text("", encoding="utf-8")
    loaded = load_model(DefaultsModel, path)
    assert loaded.items == []
    assert loaded.active is True


def test_load_model_from_string_valid() -> None:
    text = "name: world\ncount: 7\n"
    loaded = load_model_from_string(SimpleModel, text)
    assert loaded.name == "world"
    assert loaded.count == 7


def test_load_model_from_string_empty() -> None:
    loaded = load_model_from_string(DefaultsModel, "")
    assert loaded.items == []


# ── JSONL round-trip ────────────────────────────────────────────────


def test_jsonl_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "records.jsonl"
    dump_jsonl_append(SimpleModel(name="a", count=1), path)
    dump_jsonl_append(SimpleModel(name="b", count=2), path)
    records = list(iter_jsonl(SimpleModel, path))
    assert len(records) == 2
    assert records[0].name == "a"
    assert records[1].name == "b"
    assert records[1].count == 2


def test_iter_jsonl_nonexistent_file(tmp_path: Path) -> None:
    path = tmp_path / "nope.jsonl"
    assert list(iter_jsonl(SimpleModel, path)) == []


def test_iter_jsonl_skips_blank_lines(tmp_path: Path) -> None:
    path = tmp_path / "blanks.jsonl"
    path.write_text(
        '{"name": "a", "count": 1}\n\n  \n{"name": "b", "count": 2}\n',
        encoding="utf-8",
    )
    records = list(iter_jsonl(SimpleModel, path))
    assert len(records) == 2


def test_jsonl_creates_parent_dirs(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "dir" / "log.jsonl"
    dump_jsonl_append(SimpleModel(name="nested"), path)
    assert path.exists()
    records = list(iter_jsonl(SimpleModel, path))
    assert len(records) == 1


# ── _normalise_for_yaml ─────────────────────────────────────────────


def test_normalise_returns_plain_types() -> None:
    data = {"items": [{"key": "val"}], "count": 3, "flag": True}
    result = _normalise_for_yaml(data)
    assert type(result) is dict
    assert type(result["items"]) is list
    assert type(result["items"][0]) is dict
    assert result["count"] == 3
    assert result["flag"] is True


def test_normalise_passes_through_scalars() -> None:
    assert _normalise_for_yaml("hello") == "hello"
    assert _normalise_for_yaml(42) == 42
    assert _normalise_for_yaml(None) is None


# ── Byte-identical round-trip ───────────────────────────────────────


def test_dump_is_byte_identical_on_double_dump(tmp_path: Path) -> None:
    """dump → load → dump produces identical bytes."""
    path1 = tmp_path / "first.yaml"
    path2 = tmp_path / "second.yaml"
    model = NestedModel(label="test", tags=["x", "y"], meta={"a": "b"})
    dump_model(model, path1)
    reloaded = load_model(NestedModel, path1)
    dump_model(reloaded, path2)
    assert path1.read_bytes() == path2.read_bytes()


def test_load_model_reports_text_that_isnt_yaml_as_a_value_error(tmp_path: Path) -> None:
    # Like load_model_from_string: callers (and the server's 422) handle ValueError, not ruamel's errors.
    import pytest

    path = tmp_path / "broken.yaml"
    path.write_text("name: [unclosed\n", encoding="utf-8")
    with pytest.raises(ValueError, match="broken.yaml: not valid YAML"):
        load_model(SimpleModel, path)


_TRICKY = """\
words: [no, yes, on, off, y, n, ~, null, true, True, '=', '<<']
numbers: [010, 0o10, 0x1f, 1e3, 1.0e3, .inf, -.inf, 1_000, +1]
sexagesimal:
  - 1:30
  - 190:20:30
dates:
  - 2026-01-01
  - 2026-01-01T10:00:00Z
quoted: ['010', '1e3', 'null', "multi\\nline"]
block: |
  kept
   as is
nested: {a: [1, {b: c}], d: ''}
"""


def test_reads_give_what_the_pure_python_parser_gives() -> None:
    """Reads use the C parser; YAML 1.1 readings (``no`` as false, ``010`` as eight) must not creep in."""
    from ruamel.yaml import YAML

    from latris.repo.yaml_io import _make_loader, load_raw_text

    pure = YAML(typ="safe", pure=True).load(_TRICKY)
    assert _make_loader().load(_TRICKY) == pure == load_raw_text(_TRICKY)
    assert pure["words"][:4] == ["no", "yes", "on", "off"] and pure["numbers"][0] == 10


def test_yaml_the_c_parser_refuses_is_read_as_before() -> None:
    """libyaml refuses a ``:`` inside a plain scalar in a flow list; YAML 1.2 doesn't. Invalid text
    still raises the pure parser's error."""
    import pytest
    from ruamel.yaml.error import YAMLError

    from latris.repo.yaml_io import load_raw_text

    assert load_raw_text("at: [2026-01-01T10:00:00Z, a:b]\n")["at"][1] == "a:b"
    with pytest.raises(YAMLError, match="flow sequence"):
        load_raw_text("name: [unclosed\n")


def test_reads_use_the_c_parser_where_it_is_installed() -> None:
    import importlib.util
    import platform

    import pytest

    from latris.repo.yaml_io import _make_loader

    if platform.python_implementation() != "CPython" or importlib.util.find_spec("_ruamel_yaml") is None:
        pytest.skip("ruamel.yaml.clib is a dependency on CPython only")
    assert _make_loader().Parser.__name__ == "CParser"


_AWKWARD = {
    "version": 7,
    "entries": [
        {"id": "evidence_01", "statement": "x" * 200 + " wraps " * 30, "notes": None, "tags": []},
        {"id": "evidence_02", "statement": "no", "when": "1:30", "quote": "a: b # not a comment", "n": 1.5},
        {"id": "evidence_03", "statement": "multi\nline\n", "nested": {"list": [1, "two", {"three": 3}]}},
        {"id": "evidence_04", "statement": "ünïcödé — “quoted” 'single'", "empty": {}, "true": True},
    ],
    "empty": [],
    "scalars": ["a", "b"],
    "odd key: with colon": [{"k": "v"}],
    "mapping": {"inner": [{"a": 1}]},
}


@pytest.mark.parametrize(
    "data",
    [_AWKWARD, {}, {"entries": []}, {"entries": [{"a": 1}, {}]}, [{"a": 1}], "text", {"only": "scalar"}],
)
def test_the_dump_is_byte_for_byte_one_pure_dump(data) -> None:
    """#163: entries are emitted one by one (and cached); the text must be what one ruamel dump writes."""
    from latris.repo.yaml_io import _dump_text, _emit

    assert _dump_text(data) == _emit(data)
    assert _dump_text(data) == _emit(data)  # again, from the cache


def test_rewriting_a_growing_log_only_emits_the_new_entry(monkeypatch) -> None:
    """#163: rewriting a log after one append doesn't emit the entries already written."""
    from latris.repo import yaml_io

    entries = [{"id": f"evidence_{i:03}", "statement": f"source {i}"} for i in range(50)]
    yaml_io._dump_text({"entries": entries})
    emitted: list[object] = []
    real = yaml_io._emit
    monkeypatch.setattr(yaml_io, "_emit", lambda data: emitted.append(data) or real(data))
    entries.append({"id": "evidence_new", "statement": "source new"})
    text = yaml_io._dump_text({"entries": entries})
    assert text == real({"entries": entries})
    assert [d for d in emitted if d != {"entries": [{}]}] == [{"_": [entries[-1]]}]
