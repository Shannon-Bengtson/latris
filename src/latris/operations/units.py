"""pint adapter — the ONLY module that owns the unit registry.

Every SD unit string is parsed against this one registry, so quantities from
different equations are always comparable (pint refuses to mix registries).
pint's defaults already cover time, mass, length, volume, money-free physical
units and ``dimensionless``; the definitions below add the non-physical
quantities SD models routinely count.
"""

from __future__ import annotations

import re

import pint
from pint.facets.plain import PlainUnit

# Custom base dimensions for things SD models count but physics doesn't.
# Extending the set is a one-line addition here.
_CUSTOM_UNITS = (
    "person = [population] = people = persons",
    "dollar = [money] = USD = dollars",
    "item = [item] = items",
)

# Annotated: pint 0.25 (the newest on Python 3.11) types the registry as generic.
_ureg: pint.UnitRegistry = pint.UnitRegistry()
for _definition in _CUSTOM_UNITS:
    _ureg.define(_definition)

Quantity = _ureg.Quantity
PINT_ERRORS: tuple[type[Exception], ...] = (pint.errors.PintError,)


class UnitError(ValueError):
    """A unit string that the registry can't interpret."""


def registry() -> pint.UnitRegistry:
    return _ureg


def parse_unit(spec: str) -> pint.Unit:
    """Parse a unit string, raising :class:`UnitError` with a model-facing message."""
    text = (spec or "").strip()
    if not text:
        raise UnitError("units must not be empty (use 'dimensionless' for a pure number)")
    try:
        return _ureg.parse_units(text)
    except Exception as exc:  # user input: pint surfaces malformed text as many error types (incl. TokenError)
        raise UnitError(
            f"unknown or malformed units {spec!r} — use pint syntax such as "
            f"'liter', 'person/year', '1/year', 'dollar/month' or 'dimensionless'; count other things "
            f"(bikes, patients, trees) as 'item', e.g. 'item/year'"
        ) from exc


def quantity(value: float, units: str) -> pint.Quantity:
    return Quantity(value, parse_unit(units))


def is_compatible(a: PlainUnit, b: PlainUnit) -> bool:
    return _ureg.Quantity(1.0, a).is_compatible_with(b)


def describe(unit: PlainUnit) -> str:
    """Human-readable unit text (``dimensionless`` rather than an empty string)."""
    return str(unit) or "dimensionless"


_SUPERSCRIPT = {"2": "²", "3": "³"}


def display(spec: str) -> str:
    """A unit string as a reader sees it: ``m**3/s`` → ``m³/s``, ``s/m**(1/3)`` → ``s/m^(1/3)``, and nothing
    for ``dimensionless``. For text shown to people; the stored string stays in pint syntax."""
    text = (spec or "").strip()
    if text == "dimensionless":
        return ""
    text = re.sub(r"\*\*\s*([23])(?![\d.])", lambda m: _SUPERSCRIPT[m.group(1)], text)
    return text.replace("**", "^")


def with_units(number: str, spec: str) -> str:
    """``number`` followed by its displayed units (just the number when dimensionless)."""
    shown = display(spec)
    return f"{number} {shown}" if shown else number


# Prefixes that turn a metre into a length no model of ordinary things squares or cubes.
_HUGE_LENGTH_PREFIXES = frozenset({"mega", "giga", "tera", "peta", "exa", "zetta", "yotta", "ronna", "quetta"})
_LITER_PREFIX_FOR = {"mega": "megaliter (a million litres, 1,000 m³)", "giga": "gigaliter (a million m³)"}


def caution(spec: str) -> str | None:
    """A plain warning when a unit string parses but is very likely not what was meant, else None.

    One case today: a mega- or larger metre, squared or cubed. ``megametre ** 3`` is a cube a thousand
    kilometres a side (10¹⁸ m³), which reads like "megalitre" and is off by eighteen orders of magnitude;
    the model still runs and its numbers are quietly wrong.
    """
    try:
        unit = parse_unit(spec)
    except UnitError:
        return None  # not this function's to report
    for name, power in dict(unit._units).items():  # noqa: SLF001 — pint has no public way to list a unit's parts
        if abs(power) not in (2, 3):
            continue
        for prefix, base, _suffix in _ureg.parse_unit_name(name):
            if base == "meter" and prefix in _HUGE_LENGTH_PREFIXES:
                side = _ureg.Quantity(1, name).to("kilometer").magnitude
                cubed = abs(power) == 3
                shape = "the volume of a cube" if cubed else "the area of a square"
                meant = _LITER_PREFIX_FOR.get(prefix, "megaliter or gigaliter") if cubed else "hectare or kilometer**2"
                return (
                    f"units {spec!r}: {name}**{3 if cubed else 2} is {shape} {side:,.0f} km on a side. If you meant "
                    f"{meant}, change the units; results that use this will be off by many orders of magnitude."
                )
    return None


def cautions(specs: list[str]) -> list[str]:
    """``caution`` for each distinct unit string that has one, in order."""
    return [c for c in dict.fromkeys(c for s in specs if s for c in [caution(s)] if c)]


def library_version() -> str:
    return pint.__version__
