# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Tier 1 over a source's carrier device entries (format 1.6), against the
technology package's ``carrier_devices``.

An entry's terminal is read as a one-pad port with no direction and no supply
class (:data:`TERMINAL_ROLE`): a link pairs it with a signal end without asking
which end drives, and a rail of either class takes it. An entry is held in the
plan with each of its device's parameters filled, its own value or the
package default.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable, Dict, List, Mapping, Optional, Tuple

from ..model import PortRef
from .document import MacroItem, Source, ref_text
from .items import Finding
from .inventory import InventoryPort


@dataclass(frozen=True)
class CarrierDevice:
    """What tier 1 reads of one row of the package's ``carrier_devices``."""

    name: str
    terminals: Tuple[str, ...]
    #: Each parameter's default, in the row's order.
    defaults: Dict[str, float]


#: The role tier 1 gives a carrier device entry's terminal: it has no
#: direction and no supply class, so a link pairs it with any signal end and a
#: rail of either class takes it.
TERMINAL_ROLE = "TERMINAL"
#: An entry has no extent until its cell is drawn, so where it sits is judged
#: on its ``at`` alone, against a carrier that states its size; the hand route,
#: until ``edit --move`` takes entries.
ENTRY_UNPLACED = ("macros: {id} has no position; place does not place carrier entries, so give it "
                  "one (its at key) by hand in the .chiplet")
ENTRY_OFF_CARRIER = ("macros: {id} at {x:g}, {y:g} is outside the carrier (0, 0 to {cw:g}, {ch:g}); "
                     "move its at inside the carrier by hand in the .chiplet")
ENTRY_CARRIER_UNSIZED = ("macros: {id} is placed by hand, and the carrier states no size to place "
                         "it against; state the carrier's size by hand in the .chiplet")

#: How a check records a finding: the planner's own ``finding``.
Record = Callable[..., object]


def terminal_port(entry: MacroItem, devices: Optional[Mapping[str, CarrierDevice]],
                  ref: PortRef, line: int,
                  where: str, finding: Record, accounted: Dict[Tuple[str, str], int]
                  ) -> Optional[InventoryPort]:
    """A carrier device entry's terminal as a one-pad port with no
    direction, or a finding and None. An entry whose device the package
    does not have is refused once, at the entry (:func:`planned_entries`)."""
    device = (devices or {}).get(entry.device)
    if device is None:
        return None
    if ref.port not in device.terminals:
        finding(line, f"{where}: {ref_text(ref)}: macros entry {entry.id} (device "
                      f"{entry.device}) serves no terminal {ref.port!r}", code="terminal_unknown")
        return None
    # A terminal on no net is legal here; a later minor may ask that each
    # one be accounted, as a die port is.
    accounted.setdefault((ref.instance, ref.port), line)
    return InventoryPort(ref.port, "", TERMINAL_ROLE, ref.port, (ref.port,))


def planned_entries(source: Source, devices: Optional[Mapping[str, CarrierDevice]],
                    finding: Record) -> List[MacroItem]:
    """Each entry against the package: its device, its parameters among the
    device's, and every parameter filled, its own value or the default."""
    if not source.macros:
        return []
    if devices is None:
        finding(source.key_lines.get("macros", source.macros[0].line),
                "macros: this file has carrier entries, which are checked against the "
                "technology package's carrier devices; give the package with "
                "--package <package root>", code="package_not_given")
        return []
    out = []
    for entry in source.macros:
        device = devices.get(entry.device)
        if device is None:
            finding(entry.line, f"macros: {entry.id}: the package has no carrier device "
                                f"{entry.device!r} (its carrier devices: "
                                f"{', '.join(devices) or 'none'})", code="device_unknown")
            continue
        unknown = [name for name in entry.params if name not in device.defaults]
        for name in unknown:
            finding(entry.line, f"macros: {entry.id}: device {entry.device} has no parameter "
                                f"{name!r} (its parameters: {', '.join(device.defaults) or 'none'})",
                    code="parameter_unknown")
        if unknown:
            continue
        filled = {name: entry.params.get(name, default)
                  for name, default in device.defaults.items()}
        out.append(replace(entry, params=filled))
    return out


def anchored_entries(source: Source, finding: Record) -> None:
    """Each entry that states its ``at`` against the carrier: on a carrier with
    no size it is refused (place would move the dies under it), and outside a
    stated carrier it is refused, both by its anchor alone."""
    size = source.carrier.size
    for entry in source.macros:
        if entry.at is None:
            continue
        if size is None:
            finding(entry.line, ENTRY_CARRIER_UNSIZED.format(id=entry.id),
                    code="entry_carrier_unsized")
            continue
        (x, y), (width, height) = entry.at, size
        if not (0 <= x <= width and 0 <= y <= height):
            finding(entry.line, ENTRY_OFF_CARRIER.format(id=entry.id, x=float(x), y=float(y),
                                                         cw=float(width), ch=float(height)),
                    code="entry_off_carrier")


def unplaced_entries(source: Source) -> List[Finding]:
    """A finding on each entry with no ``at``: placement never gives an entry
    one, so a file that reaches the placer states it. Reading a file for
    ``check`` leaves it a file to complete, as an unplaced die is."""
    return [Finding(entry.line, ENTRY_UNPLACED.format(id=entry.id), tier=1,
                    code="entry_unplaced")
            for entry in source.macros if entry.at is None]
