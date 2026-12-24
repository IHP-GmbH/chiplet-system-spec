# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The items a source reads as: its findings and refusal, each block's item,
and the source itself, with the constants their rules name. A leaf of the
source package: the reader (:mod:`.document`) and the entry reader
(:mod:`.macros`) both build on it, and it imports neither."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple, Union

import yaml

from .._vendor.chiplet_format_io.supply_domains import SupplyCurrent
from ..errors import SystemSpecError
from ..model import PortRef
from .rail_requirement import RailRequirement

EDGES = ("north", "south", "west", "east")
ROTATIONS = (0, 90, 180, 270)
RAIL_CLASSES = ("power", "ground")
INSTANCE_ID = re.compile(r"[A-Za-z][A-Za-z0-9_]*\Z")


def node_line(node: yaml.Node) -> int:
    """The 1-based line a YAML node starts on, as findings name it."""
    return node.start_mark.line + 1


# ----------------------------------------------------------------------
# Findings
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class Finding:
    """One defect, on one line of the file (0: the document as a whole)."""

    line: int
    message: str
    tier: int = 0
    #: A note reports and does not refuse (tier 1's "thickness not given").
    note: bool = False
    #: What kind of finding it is, for a caller that maps findings to its own
    #: codes. Every tier-1 finding has one (a contract from reader 1.36.0);
    #: tier 0 gives one only where a caller asked for it.
    code: Optional[str] = None

    def render(self, path: Union[str, Path]) -> str:
        return f"{path}:{self.line}: {'note: ' if self.note else ''}{self.message}"


class SourceError(SystemSpecError):
    """A source the reader refuses, with every finding that refuses it."""

    def __init__(self, path: Union[str, Path], findings: Sequence[Finding]):
        self.path = str(path)
        self.findings = tuple(findings)
        self.line = self.findings[0].line if self.findings else 0
        super().__init__("\n".join(f.render(self.path) for f in self.findings))


# ----------------------------------------------------------------------
# Items
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class Carrier:
    technology: str
    top_cell: str
    size: Optional[Tuple[float, float]]  # None: placement chooses it (format 1.3)
    line: int


@dataclass(frozen=True)
class DieItem:
    id: str
    die: str
    at: Optional[Tuple[float, float]]  # None: not placed yet (format 1.3)
    method: str
    rotation: int
    thickness: Optional[float]
    line: int
    #: The admission file, relative to the source (format 1.4), or None.
    admission: Optional[str] = None
    #: The current of each supply domain the file states one for (format 1.8),
    #: in place of the die contract's; empty when it states none.
    power: Mapping[str, SupplyCurrent] = field(default_factory=dict, hash=False)


@dataclass(frozen=True)
class MacroItem:
    """One carrier device entry (format 1.6). As the reader gives it
    (``Source.macros``) its params are the ones the file writes; as tier 1
    holds it (``Plan.macros``) every parameter of its device is filled, the
    file's value or the package default."""

    id: str
    device: str
    params: Dict[str, float]
    at: Optional[Tuple[float, float]]  # None: not placed yet
    rotation: int
    line: int


@dataclass(frozen=True)
class BusItem:
    ends: Tuple[str, str]
    ports: Tuple[str, ...]
    net_prefix: str
    net_suffix: str
    line: int


@dataclass(frozen=True)
class LinkItem:
    a: PortRef
    b: PortRef
    net: Optional[str]
    line: int


@dataclass(frozen=True)
class RailItem:
    name: str
    net_class: str
    ports: Tuple[PortRef, ...]
    line: int
    #: 0-based column of the ``]`` closing ``ports`` on the line, so a port can
    #: be added to the line as written.
    ports_close: int = -1
    #: The rail's nominal supply, a power rail's only (format 1.2); None when
    #: the file declares none.
    volts: Optional[float] = None
    #: The rail's routing requirement (format 1.5): ``width_um``, or ``amps``
    #: with ``current_density_ma_per_um``; each None when the file states none.
    width_um: Optional[float] = None
    amps: Optional[float] = None
    current_density_ma_per_um: Optional[float] = None
    #: The largest voltage drop allowed, percent (format 1.8), or None.
    ir_drop_limit_percent: Optional[float] = None
    #: A ground rail's only: the power rail whose volts the limit is a
    #: percentage of (format 1.8), or None.
    power_rail: Optional[str] = None

    @property
    def requirement(self) -> Optional[RailRequirement]:
        """The routing requirement the rail states, or None when it states none."""
        stated = RailRequirement(self.width_um, self.amps, self.current_density_ma_per_um)
        return None if stated == RailRequirement() else stated


@dataclass(frozen=True)
class RefItem:
    """One ``alone`` or ``open`` line: a port ref, expanded if it holds a range."""

    refs: Tuple[PortRef, ...]
    written: str
    line: int


@dataclass(frozen=True)
class EdgeItem:
    """One external edge: port refs (expanded) and rail names, in pad-row order."""

    edge: str
    entries: Tuple[Union[PortRef, str], ...]
    line: int


@dataclass(frozen=True)
class External:
    profile: str
    edges: Tuple[EdgeItem, ...]
    line: int


@dataclass(frozen=True)
class Unplaced:
    """The root ``unplaced`` block (format 1.3): external entries, port refs
    (expanded) and rail names, that no edge carries yet, in written order."""

    pins: Tuple[Union[PortRef, str], ...]
    line: int  # the ``unplaced`` key's
    pins_line: int


@dataclass(frozen=True)
class FillKeepout:
    halo_um: Tuple[Tuple[str, float], ...]
    line: int


@dataclass(frozen=True)
class Source:
    """A source document read and checked at tier 0. Lines are 1-based."""

    path: str
    text: str
    data: Dict[str, Any]
    carrier: Optional[Carrier]
    dies: Tuple[DieItem, ...]
    registry: Optional[str] = None
    #: The carrier device entries (format 1.6), after the dies.
    macros: Tuple[MacroItem, ...] = ()
    buses: Tuple[BusItem, ...] = ()
    links: Tuple[LinkItem, ...] = ()
    rails: Tuple[RailItem, ...] = ()
    alone: Tuple[RefItem, ...] = ()
    open: Tuple[RefItem, ...] = ()
    external: Optional[External] = None
    fill_keepout: Optional[FillKeepout] = None
    unplaced: Optional[Unplaced] = None
    #: The line of each system key that is present.
    key_lines: Dict[str, int] = field(default_factory=dict)
    #: Tier 0's notes, which report and do not refuse: the item keys of a
    #: newer minor that this reader skipped.
    notes: Tuple[Finding, ...] = ()
    #: Every terminal of a carrier device entry the file names, with its line,
    #: wherever it stands, one the reader refuses there included.
    entry_refs: Tuple[Tuple[PortRef, int], ...] = ()

    def die(self, instance: str) -> DieItem:
        for item in self.dies:
            if item.id == instance:
                return item
        raise KeyError(instance)

    @property
    def folder(self) -> Path:
        """The folder the file sits in: absolute, links kept as written."""
        return Path(os.path.abspath(self.path)).parent
