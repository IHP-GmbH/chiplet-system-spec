# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""What a project file says of the dies it already draws, as a classic
sheet's re-import reads it (:mod:`.classic_import`).

An empty field on the sheet states nothing. What the file leaves open stays
open, whatever folder the sheet now draws the die from: a thickness the file
gives no value, and a port it states in no block. What the file writes, its
method and thickness, holds only for a die the sheet draws from the same
folder. A die from another folder is a new die, and its fields are read as
such.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Dict, FrozenSet, Optional, Tuple, Union

from .model import PortRef
from .source.document import Source

Port = Tuple[str, str]  # (instance, port name)


def stated_ports(source: Source) -> FrozenSet[Port]:
    """Every die port the file states in a block: a link, a bus, a rail,
    ``open``, ``alone``, an external edge or ``unplaced.pins``. A port in
    none of them is one the file leaves unwired."""
    refs = [r for link in source.links for r in (link.a, link.b)]
    refs += [PortRef(end, name) for bus in source.buses for name in bus.ports
             for end in bus.ends]
    refs += [r for rail in source.rails for r in rail.ports]
    refs += [r for item in source.alone + source.open for r in item.refs]
    entries = [e for edge in (source.external.edges if source.external else ())
               for e in edge.entries]
    entries += list(source.unplaced.pins) if source.unplaced else []
    refs += [e for e in entries if isinstance(e, PortRef)]
    return frozenset((r.instance, r.port) for r in refs)


@dataclass(frozen=True)
class Written:
    """The folder, method and thickness the file writes for a die. They
    hold only for a die the sheet draws from that same folder."""

    die: str
    method: str
    thickness: Optional[Decimal]    # um; None: the file leaves it open


@dataclass(frozen=True)
class Held:
    """A die the file already draws under an id: the ports it states, and
    what it writes."""

    stated: FrozenSet[str]
    written: Written

    @property
    def thickness_open(self) -> bool:
        return self.written.thickness is None


def held_dies(source: Optional[Source]) -> Dict[str, Held]:
    """Each die the file draws, by id; none when there is no file yet."""
    if source is None:
        return {}
    stated = stated_ports(source)
    return {d.id: Held(frozenset(port for inst, port in stated if inst == d.id),
                       Written(d.die, d.method,
                               None if d.thickness is None else Decimal(str(d.thickness))))
            for d in source.dies}


def fill_blanks(held: Optional[Held], die: str, method: Optional[str],
                thickness: Optional[str]
                ) -> Tuple[Optional[str], Union[str, Decimal, None], bool]:
    """The sheet's ``method`` and ``thickness`` for a die drawn from
    ``die``, with what the file holds standing in for an empty field
    (None): the method, and whether the thickness stays open (the third
    value) or takes the file's (a Decimal). A thickness the sheet writes is
    returned as its text, for the caller to check; None is still missing."""
    kept = held.written if held is not None and held.written.die == die else None
    if method is None and kept is not None:
        method = kept.method
    if thickness is None and held is not None and held.thickness_open:
        return method, None, True
    if thickness is None and kept is not None:
        return method, kept.thickness, False
    return method, thickness, False
