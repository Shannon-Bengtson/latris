"""A section's claims with every result's technical claims, as a modeller's section gets them.

Since #409 the interpretation sections someone deciding reads (``InterpretSectionSpec.reader_form``) take each
result's reader's form. A test of what a kind's technical claims say still reads them through the section, with
the section's ``reader_form`` set aside; ``tests/exporters/test_reader_form_report.py`` holds the reader's form.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from latris.operations import interpret_registry
from latris.operations.interpret import extract_claims


def technical_claims(section_type: str, model_type: str, *, root: Path) -> list[str]:
    """``extract_claims(section_type, model_type)`` as a section that isn't read by someone deciding gets them."""
    registry = interpret_registry.INTERPRET_SECTION_REGISTRY
    spec = registry[section_type]
    registry[section_type] = replace(spec, reader_form=False)
    try:
        return extract_claims(section_type, model_type, root=root)
    finally:
        registry[section_type] = spec
