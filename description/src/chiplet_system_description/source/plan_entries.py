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

import math
from dataclasses import dataclass, field, replace
from fractions import Fraction
from typing import Callable, Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple

from ..model import PortRef
from .document import MacroItem, Source, ref_text
from .items import Finding
from .inventory import InventoryPort
from .scalars import exact


@dataclass(frozen=True)
class CarrierDevice:
    """What tier 1 reads of one row of the package's ``carrier_devices``."""

    name: str
    #: The metal of each terminal, in the row's order.
    terminals: Mapping[str, str]
    #: Each parameter's default, in the row's order.
    defaults: Dict[str, float]
    #: Each parameter's unit, as the row states it.
    units: Mapping[str, str] = field(default_factory=dict)
    #: The sets of terminals direct current passes between, () when there are
    #: none, None when the row does not say.
    dc_groups: Optional[Tuple[Tuple[str, ...], ...]] = None
    #: The units of the values the row derives from the parameters.
    derived_units: FrozenSet[str] = frozenset()

    @property
    def letter(self) -> Optional[str]:
        """What the device is, as SPICE names it: C, L or R by the values its row
        states, None when it states none of them. A coil states a resistance
        too, so H counts before ohm."""
        stated = {*self.derived_units, *self.units.values()}
        return next((letter for unit, letter in (("F", "C"), ("H", "L"), ("ohm", "R"))
                     if unit in stated), None)

    @property
    def is_metal(self) -> bool:
        """Whether a DC group of this device is a wire: always, but in a resistor."""
        return self.letter != "R"


class PackageDevices(Dict[str, CarrierDevice]):
    """A package's ``carrier_devices`` by name, with what else one read of the
    package says of them: ``technology``, the id of the technology it describes,
    ``revision``, which a design file records once, on the carrier's technology,
    and the manufacturing ``grid`` an entry's position is checked against. Each is
    None for a package that does not state it. ``root`` is the package as it was
    given, for a refusal to name. ``notes`` are the findings of that read which
    refuse nothing: the package is of a newer minor than this reader."""

    def __init__(self, devices: Mapping[str, CarrierDevice], *, root: str,
                 technology: Optional[str], revision: Optional[str],
                 grid: Optional[float], notes: Sequence[Finding] = ()) -> None:
        super().__init__(devices)
        self.notes = tuple(notes)
        self.root = root
        self.technology = technology
        self.revision = revision
        self.grid = grid

    def refusal(self, text: str, **more: object) -> str:
        """``text``, one of the ``PACKAGE_`` sentences below, about this package."""
        return text.format(root=self.root, manifest=MANIFEST_PATH, **more)


#: The role tier 1 gives a carrier device entry's terminal: it has no
#: direction and no supply class, so a link pairs it with any signal end and a
#: rail of either class takes it.
TERMINAL_ROLE = "TERMINAL"
#: An entry has no extent until its cell is drawn, so where it sits is judged
#: on its ``at`` alone, against a carrier that states its size; the hand route,
#: until ``edit --move`` takes entries.
ENTRY_UNPLACED = ("macros: {id} has no position; place does not place carrier entries, so give it "
                  "one (its at key) by hand in the .chiplet")
ENTRY_OFF_CARRIER = ("macros: {id} at {x}, {y} is outside the carrier (0, 0 to {cw}, {ch}); "
                     "move its at inside the carrier by hand in the .chiplet")
ENTRY_CARRIER_UNSIZED = ("macros: {id} is placed by hand, and the carrier states no size to place "
                         "it against; state the carrier's size by hand in the .chiplet")
#: An entry off the package's manufacturing grid, with a position to paste.
#: ``where`` is :data:`INSIDE` when the nearest one of all is off the carrier.
ENTRY_OFF_GRID = ("macros: {id} at {x}, {y} is off the manufacturing grid ({grid} um); the nearest "
                  "position on the grid{where} is {nx}, {ny}")
INSIDE = " inside the carrier"
#: Where a technology package keeps its manifest under its root: the reference
#: validator's ``MANIFEST_PATH``, which the vendored reader does not carry.
MANIFEST_PATH = "libs.tech/adk/technology.json"

#: The refusal of a ``--package`` this checker cannot read. It reads the
#: package as it stands; the reference validator is the check of the package.
PACKAGE_UNREADABLE = ("--package {root}: {manifest} {reason}; this checker reads the package as it "
                      "stands and does not validate it. Check the package with python -m "
                      "chiplet_format_io.technology_package {root}, then give it again")
#: The refusal of a ``--package`` that names a file, most often the manifest
#: itself, where the package root is wanted.
PACKAGE_IS_FILE = ("--package {root}: is a file; give the package root, the folder that holds "
                   "{manifest}")
#: The refusal of a package that lists carrier devices and states no grid, given
#: only for a source that holds an entry.
PACKAGE_NO_GRID = ("--package {root}: {manifest} has carrier_devices but no manufacturing_grid_um "
                   "above 0. Their positions are checked against that grid, so add it to that file")
#: The refusal of a package that states no revision, given only where a design
#: with carrier devices is written.
PACKAGE_NO_REVISION = ("--package {root}: {manifest} states no revision. The design file records "
                       "which revision its carrier devices were read from, so add revision to that "
                       "file")
#: A package of another technology than the carrier's: its devices are not the
#: carrier's, whatever their names.
PACKAGE_OTHER_TECHNOLOGY = ("--package {root}: this package describes technology {id}, and the "
                            "carrier is {technology}. Give the carrier's own package")

#: How a check records a finding: the planner's own ``finding``.
Record = Callable[..., object]


def carriers_package(source: Source, devices: Optional[PackageDevices], finding: Record
                     ) -> Optional[PackageDevices]:
    """``devices`` when the entries of ``source`` may be read from it, else None:
    with no entry there is nothing to read, and no package, one that names no
    technology or one of another technology is refused with one finding. Every
    command that reads entries with a package asks here, through
    :func:`~.plan.plan` or :func:`filled_entries`."""
    if not source.macros:
        return None
    if devices is None:
        finding(source.key_lines.get("macros", source.macros[0].line),
                "macros: this file has carrier entries, which are checked against the "
                "technology package's carrier devices; give the package with "
                "--package <package root>", code="package_not_given")
        return None
    if not isinstance(devices, PackageDevices):
        raise TypeError("a source with carrier entries takes the devices read_package_devices "
                        "returned: any other mapping states no technology and no grid")
    if devices.technology is None:
        finding(0, devices.refusal(PACKAGE_UNREADABLE, reason="states no id"),
                code="package_no_technology")
        return None
    if devices.technology != source.carrier.technology:
        finding(0, devices.refusal(PACKAGE_OTHER_TECHNOLOGY, id=devices.technology,
                                   technology=source.carrier.technology),
                code="package_other_technology")
        return None
    return devices


def terminal_port(entry: MacroItem, devices: Optional[PackageDevices],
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
    return terminal_inventory_port(ref.port)


def terminal_inventory_port(name: str) -> InventoryPort:
    """A carrier device entry's terminal as a one-pad port with no direction."""
    return InventoryPort(name, "", TERMINAL_ROLE, name, (name,))


def planned_entries(source: Source, devices: PackageDevices, finding: Record) -> List[MacroItem]:
    """Each entry against the package: its device, its parameters among the
    device's, and every parameter filled, its own value or the default."""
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


def filled_entries(source: Source, devices: Optional[PackageDevices]
                   ) -> Tuple[List[MacroItem], List[Finding]]:
    """The entries of ``source`` as tier 1 holds them, every parameter filled
    from ``devices``, and what refuses them against that package: for a caller
    that reads the entries and not the nets."""
    findings: List[Finding] = []

    def finding(line: int, message: str, *, code: str) -> None:
        findings.append(Finding(line, message, tier=1, code=code))

    package = carriers_package(source, devices, finding)
    if package is None:
        return [], findings
    package_grid(package, finding)
    return planned_entries(source, package, finding), findings


def _fraction(value: float) -> Fraction:
    """``value`` exactly as a file writes it in decimals, so no float error enters."""
    return Fraction(exact(value))


def _nearest_on_grid(value: float, size: float, grid: float) -> Tuple[Fraction, bool]:
    """The position on ``grid`` nearest to ``value``, the lower one at a half,
    held to the last one inside ``size``; and whether it had to be held."""
    step = _fraction(grid)
    nearest = math.ceil(_fraction(value) / step - Fraction(1, 2))
    last = _fraction(size) // step
    return min(nearest, last) * step, nearest > last


def package_grid(devices: PackageDevices, finding: Record) -> Optional[float]:
    """The manufacturing grid the entries are checked against, or None, with one
    finding when the package lists devices and states no grid."""
    if devices and devices.grid is None:
        finding(0, devices.refusal(PACKAGE_NO_GRID), code="package_grid_missing")
    return devices.grid


def anchored_entries(source: Source, grid: Optional[float], finding: Record) -> None:
    """Each entry that states its ``at`` against the carrier: on a carrier with
    no size it is refused (place would move the dies under it), outside a
    stated carrier it is refused, and inside it, off ``grid``
    (:func:`package_grid`) it is refused with the nearest position on it; all
    by its anchor alone."""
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
            finding(entry.line, ENTRY_OFF_CARRIER.format(id=entry.id, x=exact(x), y=exact(y),
                                                         cw=exact(width), ch=exact(height)),
                    code="entry_off_carrier")
            continue
        if grid is None:
            continue
        (near_x, held_x), (near_y, held_y) = (_nearest_on_grid(x, width, grid),
                                              _nearest_on_grid(y, height, grid))
        # Compared as the numbers a file holds, so the position named passes
        # when pasted, also on a grid whose multiples no float holds.
        nx, ny = float(near_x), float(near_y)
        if (nx, ny) != (float(x), float(y)):
            finding(entry.line, ENTRY_OFF_GRID.format(
                id=entry.id, x=exact(x), y=exact(y), grid=exact(grid),
                where=INSIDE if held_x or held_y else "", nx=exact(nx), ny=exact(ny)),
                    code="entry_off_grid")


#: What is wrong with the package given beside the file, or with giving none:
#: nothing in the file mends one of these.
PACKAGE_CODES = frozenset(("package_not_given", "package_no_technology",
                           "package_other_technology", "package_grid_missing"))


def unplaced_entries(source: Source) -> List[Finding]:
    """A finding on each entry with no ``at``: placement never gives an entry
    one, so a file that reaches the placer states it. Reading a file for
    ``check`` leaves it a file to complete, as an unplaced die is."""
    return [Finding(entry.line, ENTRY_UNPLACED.format(id=entry.id), tier=1,
                    code="entry_unplaced")
            for entry in source.macros if entry.at is None]
