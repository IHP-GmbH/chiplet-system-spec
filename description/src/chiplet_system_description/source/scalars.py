# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Scalars as a source file writes them, shared by the writer and the check.

A number the system keeps as read (a rail's ``volts``, a die's ``thickness``)
is compared and written as it holds it (:func:`exact`), so 1.2 and 1.20 read
alike and 1.2004 does not. A position or a size is geometry, which the
carrier's layout writes on its database unit, so it is compared on that 1 nm
grid (:func:`quantized`, :func:`same_number`)."""
from __future__ import annotations

import json
import math
import re
from decimal import Context, Decimal, InvalidOperation, localcontext
from typing import Any

#: The carrier's database unit, um: placements are compared at this grain.
DBU_UM = Decimal("0.001")

#: The number fields the system keeps as read, so compared by :func:`exact`.
KEPT_AS_WRITTEN = frozenset({"thickness", "volts"})

_LINE_BREAKS = {"\u0085": "\\N", " ": "\\L", " ": "\\P"}


def is_number(value: Any) -> bool:
    """A finite int or float. ``bool`` is not a number, and neither is a non-finite
    float or an int too large for a float."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def quote(text: str) -> str:
    """``text`` as a double-quoted scalar every reader reads back exactly."""
    out = json.dumps(text, ensure_ascii=False)
    for raw, escape in _LINE_BREAKS.items():
        out = out.replace(raw, escape)
    return out


#: A string a source may write bare: both YAML reader families (1.1 loaders such
#: as PyYAML, 1.2 core such as yaml-cpp) read every such word as the same string,
#: once the bool and null words are taken out.
BARE = re.compile(r"[A-Za-z_][A-Za-z0-9_./-]*\Z")
#: The words a YAML 1.1 reader takes for a bool or a null, in every case form.
RETYPED_WORDS = frozenset({"y", "n", "yes", "no", "true", "false", "on", "off", "null"})


def bare(text: str) -> bool:
    """Whether ``text`` may be written without quotes in a source."""
    return bool(BARE.match(text)) and text.lower() not in RETYPED_WORDS


def scalar(text: str) -> str:
    """``text`` as a source writes it: bare when :func:`bare` allows, else quoted."""
    return text if bare(text) else quote(text)


def _decimal(value) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise TypeError(f"not a number: {value!r}")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"not a finite number: {value!r}")
    return Decimal(repr(value)) if isinstance(value, float) else Decimal(value)


def number(value) -> str:
    """The shortest decimal reading back to ``value``: no exponent, no ``.0``.
    A caller's decimal context does not change it."""
    held = _decimal(value)
    if held == 0:
        return "0"
    # A precision of the value's own digits: normalizing it never rounds.
    with localcontext(Context(prec=max(1, len(held.as_tuple().digits)))):
        if held == held.to_integral_value():
            return format(held.to_integral_value(), "f")
        return format(held.normalize(), "f")


def quantized(value) -> Decimal:
    """``value`` on the 1 nm grid."""
    return _decimal(value).quantize(DBU_UM)


def same_number(a, b) -> bool:
    """Whether ``a`` and ``b`` are the same number on the 1 nm grid, the
    database unit the layout writes a position or a size on. Text that is no
    number is the same as nothing; a number too long for the grid is compared
    exactly."""
    try:
        x, y = (Decimal(v.strip()) if isinstance(v, str) else _decimal(v) for v in (a, b))
    except (InvalidOperation, TypeError, ValueError):
        return False
    try:
        return x.quantize(DBU_UM) == y.quantize(DBU_UM)
    except InvalidOperation:
        return x == y


def exact(value) -> str:
    """The one written form of a number the system keeps as read: the shortest
    decimal of the float the reader gives it, so 1.2, 1.20 and 1.200 read
    alike and 1.2004 does not. ``value`` is a number or its text."""
    held = float(value.strip()) if isinstance(value, str) else float(_decimal(value))
    return number(held)


def same_exact(a, b) -> bool:
    """Whether ``a`` and ``b`` are the same number by :func:`exact`. Text that
    is no number is the same as nothing."""
    try:
        return exact(a) == exact(b)
    except (InvalidOperation, TypeError, ValueError):
        return False
