# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The sheet digest: one value for what a source's sheet carries.

A sheet carries the dies (folder, method, thickness), the die-to-die lanes
with their nets, the rails (class, volts, ports), the ``alone`` and ``open``
ports, which pins leave the carrier, and the carrier devices of a file that has
them (the device and the values the file writes). The digest is computed over those
fields in one canonical form, so that the order of items in a block, the
order of a rail's ports and the form that writes a field (a bus or its lanes
as links, a range line or its lines, ``750`` or ``750.0``) do not move it,
while a change to any of the fields does. Placement, context and constraint
fields (``at``, ``rotation``, the carrier size, the edge an entry sits on,
``technology``, ``registry``, ``flow``, a rail's ``width_um``, a die's
``admission`` and the like) are outside it.

The canonicalizers :func:`lanes`, :func:`refs` and :func:`number`, with the
private ``_rows`` that orders the dies, rails and devices by id or name, are the only
place that orders or rewrites a field; :func:`sheet_items` composes them.
Thickness and volts are written as the system holds them (:mod:`.scalars`).
A consumer that needs a lane's ends as written (the keys) calls :func:`lanes`
with ``ends="ordered"``; the digest uses ``"unordered"``, as the lift matches a
link by its two ends in either order.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, Iterable, List, Literal, Optional, Sequence

from ..model import PortRef
from .document import RefItem, Source, entry_text
from .scalars import exact

__all__ = ["SHEET_DIGEST_VERSION", "lanes", "number", "read_stamp", "refs",
           "sheet_digest", "sheet_items"]

#: The canonical form's version. Any change to the form is a new version, so
#: a stored stamp of another version is never compared as equal or unequal.
SHEET_DIGEST_VERSION = 1
_PREFIX = "sheet-digest/"
_STAMP = re.compile(re.escape(_PREFIX) + r"(\d+):([0-9a-f]{64})")
_ENDS = ("unordered", "ordered")


def number(value) -> Optional[str]:
    """One written form of a thickness or volts, as the system holds them
    (:func:`.scalars.exact`): 750 and 750.0 read alike, 750.0004 does not.
    None stays None (the field is absent)."""
    return None if value is None else exact(value)


def refs(items: Iterable[Any]) -> List[str]:
    """The ports or entries ``items`` name, as a sorted list of their text.

    An item is a :class:`RefItem` (an ``alone`` or ``open`` line, its range
    already expanded by the reader), a port reference, or an external entry
    (a rail name). The list keeps a name written twice.
    """
    names: List[str] = []
    for item in items:
        if isinstance(item, RefItem):
            names.extend(entry_text(ref) for ref in item.refs)
        else:
            names.append(entry_text(item))
    return sorted(names)


def lanes(source: Source, *, ends: Literal["unordered", "ordered"]) -> List[List[str]]:
    """Every die-to-die lane of ``source``, as ``[end, end, net]``, sorted.

    Links come one per lane (the reader expands a range line) and buses lane
    by lane; a lane's net is the written one or the default, which is named
    after end ``a`` (``<instance>_<port>``), so swapping the ends of a link
    with no net changes its net. ``ends`` is the consumer's identity rule and
    has no default: ``"unordered"`` sorts a lane's two ends (the sheet draws a
    wire, not its direction);
    ``"ordered"`` keeps them as written (``a`` then ``b``; a bus's first end
    first).
    """
    if ends not in _ENDS:
        raise ValueError(f"ends must be one of {_ENDS}, not {ends!r}")
    rows: List[List[str]] = []
    for link in source.links:
        net = link.net if link.net is not None else f"{link.a.instance}_{link.a.port}"
        rows.append(_lane(link.a, link.b, net, ends))
    for bus in source.buses:
        first, second = bus.ends
        for port in bus.ports:
            rows.append(_lane(PortRef(instance=first, port=port),
                              PortRef(instance=second, port=port),
                              f"{bus.net_prefix}{port}{bus.net_suffix}", ends))
    return sorted(rows)


def _lane(a: PortRef, b: PortRef, net: str, ends: str) -> List[str]:
    pair = [entry_text(a), entry_text(b)]
    return (sorted(pair) if ends == "unordered" else pair) + [net]


def _rows(rows: Sequence[List[Any]]) -> List[List[Any]]:
    """A block's rows by their first field, a die's or a device's id or a rail's name,
    which the reader keeps unique in the block."""
    return sorted(rows, key=lambda row: row[0])


def sheet_items(source: Source) -> Dict[str, List[Any]]:
    """The canonical form (version 1) of what ``source``'s sheet carries.

    ``devices`` is there only for a file with carrier devices, so the digest of
    any other file is the one it had before devices existed. A value the file
    leaves to the package's default is left out: no package is read here."""
    edges = source.external.edges if source.external is not None else ()
    pins = source.unplaced.pins if source.unplaced is not None else ()
    items: Dict[str, List[Any]] = {
        "dies": _rows([[d.id, d.die, d.method, number(d.thickness)] for d in source.dies]),
        "lanes": lanes(source, ends="unordered"),
        "rails": _rows([[r.name, r.net_class, number(r.volts), refs(r.ports)]
                        for r in source.rails]),
        "alone": refs(source.alone),
        "open": refs(source.open),
        "leaves": refs([entry for edge in edges for entry in edge.entries] + list(pins)),
    }
    if source.macros:
        items["devices"] = _rows([[entry.id, entry.device,
                                   {name: number(value) for name, value in entry.params.items()}]
                                  for entry in source.macros])
    return items


def sheet_digest(source: Source) -> str:
    """``sheet-digest/1:`` and the SHA-256 of :func:`sheet_items` as compact
    JSON with sorted keys. It reads nothing but the source's fields: no path,
    host or time."""
    body = json.dumps(sheet_items(source), sort_keys=True, separators=(",", ":"))
    return f"{_PREFIX}{SHEET_DIGEST_VERSION}:" + hashlib.sha256(body.encode("ascii")).hexdigest()


def read_stamp(text: str) -> Optional[str]:
    """The hex digest of a version 1 stamp, or None for any other version or
    shape (a stamp of another version is not comparable)."""
    match = _STAMP.fullmatch(text) if isinstance(text, str) else None
    if match is None or match.group(1) != str(SHEET_DIGEST_VERSION):
        return None
    return match.group(2)
