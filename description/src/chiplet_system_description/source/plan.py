# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Tier 1: a source read against its dies, and the topology it elaborates to.

:func:`plan` resolves every port ref against the die folders' inventories and
derives the nets in the order the format fixes (the spec, "System (format
1.1)"): buses then links, each in file order, a lane oriented OUTPUT end first;
then one tie per pad of every ``alone`` port and every port ref on an external
edge, in inventory order (dies in ``dies`` order, ports as the inventory first
names them, pads by ordinal); then the one-pad rails as ties of their class, in
``rails`` order; then every other rail as a supply, in ``rails`` order, its pads
in the order its ports are written.

The same walk is the checker and the elaborator's input, so a file that passes
tier 1 is the file that elaborates. Every defect is a :class:`Finding` on the
line that causes it; a die folder that cannot be read is one finding on its
``dies`` line, and its ports are then not checked one by one.

A port the file leaves unaccounted is a finding too, with a line ready to paste
(:class:`Suggestion`). The guess, in this order: a signal port served on another
die whose same-named port is also unaccounted, with the opposite direction and
the same pad count, goes in ``buses`` on that pair; a POWER or GROUND port goes
in ``rails``, added to the rail named after its inventory net if one of that
class exists, else as a new rail of that name; any other port goes in
``alone``. When the file has an ``external`` block, a rail no edge names is a
finding (nothing outside the carrier supplies it), so the rail guess changes:
the named rail only if an edge carries it, else the one rail of its class an
edge carries; when several are carried, one line per rail, of which the author
pastes one, since the file holds no voltage to choose by; with none, a new rail
together with the edge line that carries it, on the carrier edge nearest the die. Nothing is guessed into ``open``. Runs of indexed names collapse into
one ``[a..b]``.

An unplaced source (format 1.3: a die with no ``at``, a carrier with no
``size``, entries in ``unplaced.pins``, or no dies yet) is refused here, one
finding per unplaced thing, each naming the fix, unless the caller opts in with
``plan(source, unplaced=True)``: then each is a note, and every other rule runs
on what is placed. An ``unplaced.pins`` entry is accounted for as an edge entry
is, and a rail it carries escapes the carrier; where no edge can be chosen yet
(no carrier size, or the die is not placed) a new rail's line goes in
``unplaced.pins`` instead of on an edge.

A die's admission file (format 1.4) is read relative to the source, and one
that is absent or malformed is one finding on its ``dies`` line.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import (AbstractSet, Any, Dict, FrozenSet, Iterator, List, Literal, Mapping,
                    Optional, Sequence, Tuple)

from ..model import PortRef
from .document import (
    Finding,
    MacroItem,
    RailItem,
    Source,
    SourceError,
    entry_text,
    expand,
    ref_text,
)
from .admission import read_admissions
from .die_power import unknown_domains
from .geometry import die_box, overlaps, turned
from .inventory import DieFolder, InventoryPort, read_folders
from .net_names import check_net_names
from .scalars import scalar
from .plan_entries import (TERMINAL_ROLE, PackageDevices, anchored_entries, carriers_package,
                           package_grid, planned_entries, terminal_port)
from .supply_paths import check_supply_paths, supplied_from
from .unplaced import PLACE

#: The note a source with no dies carries. Elaboration promotes it to a refusal.
NO_DIES = "no_dies"

#: Directions a lane end may have, and which of them drives.
_DRIVES = {"OUTPUT": True, "INPUT": False}


#: The kinds of source item a planned record can come from.
ItemKind = Literal["bus", "link", "rail", "alone"]
#: The source item a planned record comes from: its kind and its index in
#: that list of the source (``buses``, ``links``, ``rails`` or ``alone``).
#: A record's ``item`` is given by keyword, None by default, and takes no part
#: in the record's equality or hash, so two plans of one source compare as
#: they did before records carried it.
Item = Tuple[ItemKind, int]


@dataclass(frozen=True)
class PlannedLink:
    """One typed link: ``a`` drives (the MANAGER end), lanes paired by ordinal."""

    a: PortRef
    b: PortRef
    a_pads: Tuple[str, ...]
    b_pads: Tuple[str, ...]
    net: str  # the link's net name; lane-indexed when it has two or more lanes
    line: int
    item: Optional[Item] = field(default=None, compare=False, kw_only=True)

    def lane_nets(self) -> Tuple[str, ...]:
        """The net of each lane, in lane order: lane j joins pad j at both ends."""
        lanes = len(self.a_pads)
        return tuple(link_net(self.net, lanes, lane) for lane in range(lanes))


#: Where a tie sits. A rail or a port that does not leave the carrier has none.
EDGE: Literal["edge"] = "edge"
UNPLACED: Literal["unplaced"] = "unplaced"
ALONE: Literal["alone"] = "alone"
Origin = Literal["edge", "unplaced", "alone"]


class _Leaves:
    """Whether this tie leaves the carrier. The one predicate."""

    origin: Optional[Origin]

    @property
    def leaves(self) -> bool:
        return self.origin in (EDGE, UNPLACED)


@dataclass(frozen=True)
class PlannedTie(_Leaves):
    instance: str
    pad: str
    net: str
    net_class: str
    line: int
    port: str
    #: ``edge``, ``unplaced`` or ``alone``. A one-pad rail that does not leave
    #: the carrier has none.
    origin: Optional[Origin]
    #: None for a port only an external edge or ``unplaced.pins`` names.
    item: Optional[Item] = field(default=None, compare=False, kw_only=True)


@dataclass(frozen=True)
class PlannedSupply(_Leaves):
    net: str
    net_class: str
    endpoints: Tuple[Tuple[str, str], ...]  # (instance, pad)
    line: int
    #: ``edge`` or ``unplaced`` when the rail leaves the carrier, else none.
    origin: Optional[Origin] = None
    item: Optional[Item] = field(default=None, compare=False, kw_only=True)


@dataclass(frozen=True)
class Suggestion:
    """A line ready to paste for ports the file leaves unaccounted."""

    ports: Tuple[str, ...]  # the refs this line accounts for
    block: str
    line: str  # the item line, with the block's indentation
    replace_line: Optional[int] = None
    #: Set on each of several lines of which one is to be pasted: the sentence
    #: that says so, the same on every alternative.
    choice: Optional[str] = None

    def records(self) -> List[Dict[str, object]]:
        return [{"port": port, "block": self.block, "line": self.line,
                 "replace_line": self.replace_line, "choice": self.choice}
                for port in self.ports]


def _owned(suggestions: Sequence[Suggestion]) -> Iterator[Tuple[Suggestion, Tuple[str, ...]]]:
    """Each suggestion with the ports it is the first to account for: a port that
    several alternatives, or a new rail and its edge, account for is the first's."""
    seen = set()
    for s in suggestions:
        refs = tuple(ref for ref in dict.fromkeys(s.ports) if ref not in seen)
        seen.update(refs)
        yield s, refs


def unaccounted_ports(suggestions: Sequence[Suggestion]) -> List[str]:
    """Each unaccounted port a suggested line takes, once, in the lines' order."""
    return [ref for _, refs in _owned(suggestions) for ref in refs]


@dataclass(frozen=True)
class Plan:
    source: Source
    folders: Dict[str, DieFolder]
    links: Tuple[PlannedLink, ...]
    ties: Tuple[PlannedTie, ...]
    supplies: Tuple[PlannedSupply, ...]
    #: Per external edge, in file order: (edge, the net of each pad, in row order).
    edges: Tuple[Tuple[str, Tuple[str, ...]], ...]
    findings: Tuple[Finding, ...]
    suggestions: Tuple[Suggestion, ...] = ()
    #: The line that first names each (instance, port) the file accounts for.
    accounted: Mapping[Tuple[str, str], int] = field(default_factory=dict)
    #: The findings that only say ports a bus between two dies would take are
    #: unaccounted (part of ``findings``): what a blank sheet draws.
    drawable: Tuple[Finding, ...] = ()
    #: Each finding that says die ports are unaccounted, with those ports
    #: (``U1.CLK``).
    unaccounted: Tuple[Tuple[Finding, FrozenSet[str]], ...] = ()
    #: The carrier device entries (format 1.6) the package knows, with every
    #: parameter filled.
    macros: Tuple[MacroItem, ...] = ()
    #: The metal of each of those entries' terminals, by its id, in its device's order.
    terminals: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    #: The package those entries were read from; None with no entry or none given.
    package: Optional[PackageDevices] = None

    @property
    def refusals(self) -> Tuple[Finding, ...]:
        return tuple(f for f in self.findings if not f.note)

    @property
    def sheet_base_refusals(self) -> Tuple[Finding, ...]:
        """The refusals of a file read as the base of a blank sheet, which may
        leave unaccounted the ports a bus between two dies would take: the sheet
        is what wires them. A rail port or a port with no partner is still the
        file's to state."""
        return tuple(f for f in self.refusals if f not in self.drawable)

    def refusals_leaving(self, unwired: Optional[AbstractSet[str]]) -> Tuple[Finding, ...]:
        """The refusals of a file that leaves the die ports ``unwired``
        (``U1.CLK``, None for any port) unaccounted on purpose: a finding that
        only says some of them are unaccounted is not one."""
        excused = [f for f, refs in self.unaccounted if unwired is None or refs <= unwired]
        return tuple(f for f in self.refusals if f not in excused)

    @property
    def notes(self) -> Tuple[Finding, ...]:
        return tuple(f for f in self.findings if f.note)


def link_net(net: str, lane_count: int, lane: int) -> str:
    """The net of one lane, as :func:`chiplet_system_description.model.link_net_name` names it."""
    return net if lane_count == 1 else f"{net}{lane}"


def tie_net(instance: str, pad: str) -> str:
    """The net of one pad of a port on its own (``alone``, or an external
    entry), named after the pad."""
    return f"{instance}_{pad}"


def external_net(ref: PortRef) -> str:
    """The net a classic sheet draws an external die port on, every pad of
    the port and its ``EXT_PAD`` together, named after the port."""
    return f"{ref.instance}_{ref.port}"


@dataclass(frozen=True)
class PlannedNet(_Leaves):
    """One net :func:`plan` names. Endpoints are die pins only.

    ``origin`` is the tie's: ``edge`` or ``unplaced`` when the net leaves the
    carrier, ``alone`` when the pad stays on the die, and none for a link or a
    rail that does not leave. ``leaves`` is that fact (:class:`_Leaves`). A
    sheet net of a leaving net holds one carrier pad.
    """

    name: str
    net_class: str
    endpoints: FrozenSet[Tuple[str, str]]
    origin: Optional[Origin]
    #: The record's :data:`Item`, which the net carries over.
    item: Optional[Item] = field(default=None, compare=False, kw_only=True)


class PlanRefused(SourceError):
    """:func:`plan` refused the source, so no net list is returned."""


def planned_nets(source: Source, *, unplaced: bool = False, sheet_base: bool = False,
                 unwired: Optional[AbstractSet[str]] = frozenset(),
                 devices: Optional[PackageDevices] = None
                 ) -> Tuple[Plan, Tuple[PlannedNet, ...]]:
    """The nets :func:`plan` names, or :class:`PlanRefused` when it refuses.

    ``sheet_base`` keeps the refusals a blank sheet may leave undrawn out of
    the check (:attr:`Plan.sheet_base_refusals`), and ``unwired`` the ports
    the file leaves unaccounted on purpose, None for any port
    (:meth:`Plan.refusals_leaving`); each is then on no net. ``devices`` is
    the package's carrier devices, as :func:`plan` takes them.
    Nothing of the connectivity form is read here.
    """
    topology = plan(source, unplaced=unplaced, devices=devices)
    refusals = topology.sheet_base_refusals if sheet_base else topology.refusals
    if unwired is None or unwired:
        left = topology.refusals_leaving(unwired)
        refusals = tuple(f for f in refusals if f in left)
    if refusals:
        raise PlanRefused(source.path, refusals)
    return topology, nets_of(topology)


def _net_ends(links: Sequence[PlannedLink], ties: Sequence[PlannedTie],
              supplies: Sequence[PlannedSupply]
              ) -> Iterator[Tuple[str, str, Sequence[Tuple[str, str]], Any]]:
    """Each net's name, class and ends, in the plan's order, with the link, tie
    or supply that makes it: each link lane, then each tie, then each supply."""
    for link in links:
        for name, a, b in zip(link.lane_nets(), link.a_pads, link.b_pads):
            yield name, "signal", ((link.a.instance, a), (link.b.instance, b)), link
    for tie in ties:
        yield tie.net, tie.net_class, ((tie.instance, tie.pad),), tie
    for supply in supplies:
        yield supply.net, supply.net_class, supply.endpoints, supply


def nets_of(topology: Plan) -> Tuple[PlannedNet, ...]:
    """The nets of a plan that refuses nothing, in the plan's order."""
    return tuple(PlannedNet(name, net_class, frozenset(ends),
                            None if isinstance(made, PlannedLink) else made.origin, item=made.item)
                 for name, net_class, ends, made in _net_ends(topology.links, topology.ties,
                                                              topology.supplies))


def _device_ends(entries: Sequence[MacroItem], *made: Sequence[Any]
                 ) -> Dict[str, List[Tuple[str, str]]]:
    """The carrier device terminals on each net, by the net's name, of the
    links, ties and supplies ``made``."""
    ids = {entry.id for entry in entries}
    found: Dict[str, List[Tuple[str, str]]] = {}
    for name, _, ends, _ in _net_ends(*made):
        on = [end for end in ends if end[0] in ids]
        if on:
            found.setdefault(name, []).extend(on)
    return found


def collapse(names: Sequence[str]) -> List[str]:
    """``names`` with each run of consecutive indexed names as one ``[a..b]``."""
    out: List[str] = []
    i = 0
    split = [re.fullmatch(r"(.*?)(0|[1-9][0-9]*)(\D*)", n) for n in names]
    while i < len(names):
        m = split[i]
        j = i
        if m:
            while (j + 1 < len(names) and split[j + 1]
                   and split[j + 1].group(1) == m.group(1)
                   and split[j + 1].group(3) == m.group(3)
                   and int(split[j + 1].group(2)) == int(split[j].group(2)) + 1):
                j += 1
        if j > i:
            out.append(f"{m.group(1)}[{m.group(2)}..{split[j].group(2)}]{m.group(3)}")
        else:
            out.append(names[i])
        i = j + 1
    return out


def natural(name: str):
    """Sort key putting ``x2`` before ``x10``."""
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", name)]


def _listed(names: Sequence[str], verb: str, rest: str) -> str:
    """``names`` and ``verb`` agreeing in number with them, then ``rest``."""
    return f"{', '.join(names)} {verb}{'s' if len(names) == 1 else ''} {rest}"


@dataclass(frozen=True)
class _Departures:
    """One walk of alone, the external rows and ``unplaced.pins``.

    A port keeps the last place that names it. A rail name keeps the first.
    ``escaping`` is the rail names that leave, or None when the file has no
    external block, even if ``unplaced.pins`` names a rail.
    """

    wanted: Dict[Tuple[str, str], Tuple[int, Origin, Optional[Item]]]
    rail_at: Dict[str, Origin]
    edges: Tuple[Tuple[str, Tuple[str, ...]], ...]
    escaping: Optional[FrozenSet[str]]


class _Planner:
    def __init__(self, source: Source, folders: Dict[str, DieFolder],
                 broken: Dict[str, str], package: Optional[PackageDevices]):
        self.source = source
        self.folders = folders
        #: The package the entries are read from; None when there is none to read.
        self.package = package
        self.entries = {entry.id: entry for entry in source.macros}
        self.broken = broken  # instance -> why its folder could not be read
        self.findings: List[Finding] = []
        self.accounted: Dict[Tuple[str, str], int] = {}
        self.drawable: List[Finding] = []
        self.unaccounted_ports: List[Tuple[Finding, FrozenSet[str]]] = []
        # The first walk to name a port sets its line in accounted.
        self.departed = self._departures()

    def finding(self, line: int, message: str, *, code: str, note: bool = False) -> Finding:
        self.findings.append(Finding(line, message, tier=1, note=note, code=code))
        return self.findings[-1]

    def port(self, ref: PortRef, line: int, where: str) -> Optional[InventoryPort]:
        """The inventory port ``ref`` names, or a finding and None."""
        if ref.instance in self.entries:
            return self.terminal(ref, line, where)
        if ref.instance in self.broken:
            return None
        folder = self.folders[ref.instance]
        self.accounted.setdefault((ref.instance, ref.port), line)
        if not folder.has_port(ref.port):
            self.finding(line, f"{where}: {ref_text(ref)}: die {folder.name} serves no port "
                               f"{ref.port!r}", code="port_unknown")
            return None
        return folder.port(ref.port)

    def terminal(self, ref: PortRef, line: int, where: str) -> Optional[InventoryPort]:
        return terminal_port(self.entries[ref.instance], self.package, ref, line, where,
                             self.finding, self.accounted)

    # --- signal pairs -------------------------------------------------------
    def orient(self, a: PortRef, pa: InventoryPort, b: PortRef, pb: InventoryPort,
               line: int, where: str) -> Optional[Tuple[PortRef, InventoryPort, PortRef, InventoryPort]]:
        """The lane written output end first, or a finding and None. A carrier
        device terminal at either end has no direction, so the pair keeps the
        order the file writes; each die end is still a signal port."""
        ok = True
        for ref, port in ((a, pa), (b, pb)):
            if port.role not in ("SIGNAL", TERMINAL_ROLE):
                self.finding(line, f"{where}: {ref_text(ref)} is a {port.role} port; "
                                   "a lane joins two signal ports (a supply goes in rails)",
                             code="lane_not_signal")
                ok = False
        if len(pa.pads) != len(pb.pads):
            self.finding(line, f"{where}: {ref_text(a)} has {len(pa.pads)} pad(s) and "
                               f"{ref_text(b)} has {len(pb.pads)}; the lane counts differ",
                         code="lane_count_mismatch")
            ok = False
        if not ok:
            return None
        if TERMINAL_ROLE in (pa.role, pb.role):
            return a, pa, b, pb
        da, db = _DRIVES.get(pa.direction), _DRIVES.get(pb.direction)
        # INOUT may be either end, but not both: the pair must still say which
        # end drives, since a lane is written output end first.
        if da is None and db is None or da is not None and da == db:
            self.finding(line, f"{where}: {ref_text(a)} is {pa.direction or 'undirected'} and "
                               f"{ref_text(b)} is {pb.direction or 'undirected'}; a lane needs "
                               "one output end and one input end", code="lane_direction_mismatch")
            return None
        if da is True or db is False:
            return a, pa, b, pb
        return b, pb, a, pa

    def buses(self) -> List[PlannedLink]:
        out = []
        for index, bus in enumerate(self.source.buses):
            for name in bus.ports:
                a, b = PortRef(bus.ends[0], name), PortRef(bus.ends[1], name)
                pa, pb = self.port(a, bus.line, "buses"), self.port(b, bus.line, "buses")
                if pa is None or pb is None:
                    continue
                pair = self.orient(a, pa, b, pb, bus.line, "buses")
                if pair is None:
                    continue
                x, px, y, py = pair
                out.append(PlannedLink(x, y, px.pads, py.pads,
                                       f"{bus.net_prefix}{name}{bus.net_suffix}", bus.line,
                                       item=("bus", index)))
        return out

    def links(self) -> List[PlannedLink]:
        out = []
        for index, link in enumerate(self.source.links):
            pa = self.port(link.a, link.line, "links")
            pb = self.port(link.b, link.line, "links")
            if pa is None or pb is None:
                continue
            pair = self.orient(link.a, pa, link.b, pb, link.line, "links")
            if pair is None:
                continue
            x, px, y, py = pair
            net = link.net if link.net is not None else f"{link.a.instance}_{link.a.port}"
            out.append(PlannedLink(x, y, px.pads, py.pads, net, link.line, item=("link", index)))
        return out

    def _departures(self) -> "_Departures":
        """One walk of alone, the external rows and ``unplaced.pins``.

        A port keeps the last place that names it (alone, then an edge, then
        unplaced). A rail name keeps the first: the edges are walked before
        unplaced, and a later row does not move it. A row carries its edge
        name or the unplaced label, and its origin. The rail names that leave
        are collected on the same walk.
        """
        wanted: Dict[Tuple[str, str], Tuple[int, Origin, Optional[Item]]] = {}
        for index, item in enumerate(self.source.alone):
            for ref in item.refs:
                if self.signal_single(ref, item.line, "alone"):
                    wanted[(ref.instance, ref.port)] = (item.line, ALONE, ("alone", index))
        rail_at: Dict[str, Origin] = {}
        external = self.source.external
        edges: List[Tuple[str, Tuple[str, ...]]] = []
        escaping: Optional[set] = None if external is None else set()
        rows = [(edge.edge, edge.entries, edge.line, EDGE)
                for edge in (external.edges if external else ())]
        if self.source.unplaced is not None:
            unplaced = self.source.unplaced
            rows.append(("unplaced.pins", unplaced.pins, unplaced.pins_line, UNPLACED))
        for label, entries, line, origin in rows:
            where = label if origin == UNPLACED else f"external.edges.{label}"
            edge_name = None if origin == UNPLACED else label
            nets: List[str] = []
            for entry in entries:
                if isinstance(entry, str):
                    rail_at.setdefault(entry, origin)
                    if escaping is not None:
                        escaping.add(entry)
                    nets.append(entry)
                    continue
                port = self.signal_single(entry, line, where)
                if port is None:
                    continue
                if len(port.pads) != 1:
                    self.finding(line, f"{where}: {ref_text(entry)} has "
                                       f"{len(port.pads)} pads; an edge entry is one pad",
                                 code="edge_entry_not_one_pad")
                    continue
                wanted[(entry.instance, entry.port)] = (line, origin, None)
                nets.append(tie_net(entry.instance, port.pads[0]))
            if edge_name is not None:
                edges.append((edge_name, tuple(nets)))
        return _Departures(wanted, rail_at, tuple(edges),
                           None if escaping is None else frozenset(escaping))

    # --- single-pad nets ------------------------------------------------------
    def singles(self) -> Tuple[List[PlannedTie], List[Tuple[str, str, Tuple[str, ...]]]]:
        """The alone and external-port ties, in inventory order, and the edges."""
        wanted, edges = self.departed.wanted, self.departed.edges
        ties = []
        for die in self.source.dies:
            if die.id in self.broken:
                continue
            for port in self.folders[die.id].ports:
                found = wanted.get((die.id, port.name))
                if found is None:
                    continue
                line, origin, item = found
                for pad in port.pads:
                    ties.append(PlannedTie(die.id, pad, tie_net(die.id, pad), "signal", line,
                                           port.name, origin, item=item))
        return ties, edges

    def signal_single(self, ref: PortRef, line: int, where: str) -> Optional[InventoryPort]:
        port = self.port(ref, line, where)
        if port is not None and port.role != "SIGNAL":
            self.finding(line, f"{where}: {ref_text(ref)} is a {port.role} port; it goes "
                               "in rails", code="port_not_signal")
            return None
        return port

    def rails(self) -> Tuple[List[PlannedTie], List[PlannedSupply]]:
        ties, supplies = [], []
        for index, rail in enumerate(self.source.rails):
            endpoints: List[Tuple[str, str]] = []
            joined: List[Tuple[PortRef, InventoryPort]] = []
            for ref in rail.ports:
                port = self.port(ref, rail.line, "rails")
                if port is None:
                    continue
                # A device terminal takes a rail of either class; its DC meaning
                # is the package's (dc_groups), not the rail's.
                if port.role != TERMINAL_ROLE and port.rail_class != rail.net_class:
                    self.finding(rail.line, f"rails: {ref_text(ref)} is a {port.role} port and "
                                            f"rail {rail.name!r} is {rail.net_class}",
                                 code="rail_class_mismatch")
                    continue
                endpoints.extend((ref.instance, pad) for pad in port.pads)
                joined.append((ref, port))
            self.volts(rail, [(r, p) for r, p in joined if p.role != TERMINAL_ROLE])
            origin = self.departed.rail_at.get(rail.name)
            if len(endpoints) == 1:
                ref, inv = joined[0]
                ties.append(PlannedTie(ref.instance, inv.pads[0], rail.name, rail.net_class,
                                       rail.line, inv.name, origin, item=("rail", index)))
            elif endpoints:
                supplies.append(PlannedSupply(rail.name, rail.net_class, tuple(endpoints),
                                              rail.line, origin, item=("rail", index)))
        return ties, supplies

    def volts(self, rail: RailItem, joined: Sequence[Tuple[PortRef, InventoryPort]]) -> None:
        """Hold ``rail`` to the volts of each supply domain its ports reach: a
        power rail's domains agree with each other and with the rail's own
        volts, and a ground rail's are 0. Values compare as written, with no
        tolerance, since they are nominal. What is not declared is a note
        naming it, never a refusal, so a source or a contract written before
        volts existed validates as it did."""
        reached, missing = self.reach(joined)
        if rail.net_class != "ground" and rail.volts is None:
            missing.insert(0, "the rail declares no volts")

        def said(values):
            return ", ".join(f"{instance} {domain} {volts:g} V"
                             for (instance, domain), volts in sorted(values.items()))

        if rail.net_class == "ground":
            hot = {key: volts for key, volts in reached.items() if volts != 0}
            if hot:
                self.finding(rail.line, f"rails: {rail.name} is a ground rail and reaches "
                                        f"{said(hot)}", code="ground_rail_reaches_supply")
        elif len(set(reached.values())) > 1:
            self.finding(rail.line, f"rails: {rail.name} joins supply domains of different "
                                    f"volts: {said(reached)}", code="rail_volts_mixed")
        elif reached and rail.volts is not None and {rail.volts} != set(reached.values()):
            self.finding(rail.line, f"rails: {rail.name} is {rail.volts:g} V and reaches "
                                    f"{said(reached)}", code="rail_volts_mismatch")
        if missing:
            self.finding(rail.line, f"rails: voltage not checked for {rail.name}: "
                                    f"{'; '.join(missing)}", note=True,
                         code="rail_volts_not_checked")

    def reach(self, joined: Sequence[Tuple[PortRef, InventoryPort]]
              ) -> Tuple[Dict[Tuple[str, str], float], List[str]]:
        """The volts of each (instance, domain) the pads of ``joined`` reach,
        and what keeps the others from being known, as the note says it."""
        reached: Dict[Tuple[str, str], float] = {}
        undeclared: List[str] = []  # instances whose contract states no volts
        unnamed: List[str] = []  # pads whose terminal names no domain
        for ref, port in joined:
            folder = self.folders[ref.instance]
            if folder.supply_volts is None:
                undeclared.append(ref.instance)
                continue
            for pad in port.pads:
                domain, volts = folder.supply(pad)
                if domain is None:
                    unnamed.append(f"{ref.instance}.{pad}")
                else:
                    reached[(ref.instance, domain)] = volts
        missing = []
        if undeclared:
            missing.append(_listed(list(dict.fromkeys(undeclared)), "declare", "no supply_domains"))
        if unnamed:
            missing.append(_listed(unnamed, "name", "no supply domain"))
        return reached, missing

    # --- whole-file checks ------------------------------------------------------
    def rails_escape(self, joined: Sequence[Tuple[str, str]]) -> None:
        """Each rail is on an external edge, or joined by devices to one that is."""
        if self.departed.escaping is None:
            return
        escaping = supplied_from(self.departed.escaping, joined)
        # A file that may leave its pins to placement may hold the rail there too.
        carrier = self.source.carrier
        held = self.source.unplaced is not None or (carrier is not None and carrier.size is None)
        for rail in self.source.rails:
            if rail.name not in escaping:
                self.finding(rail.line, f"rails: {rail.name!r} is on no external edge, so "
                                        "nothing outside the carrier supplies it; name it "
                                        "on an edge in external"
                                        + (" or in unplaced.pins" if held else ""),
                             code="rail_not_external")

    def nets_unique(self, links, ties, supplies) -> None:
        seen: Dict[str, int] = {}
        names: List[Tuple[str, int]] = []
        for link in links:
            names.extend((link_net(link.net, len(link.a_pads), i), link.line)
                         for i in range(len(link.a_pads)))
        names.extend((t.net, t.line) for t in ties)
        names.extend((s.net, s.line) for s in supplies)
        for net, line in names:
            if net in seen:
                self.finding(line, f"net {net!r} is also named on line {seen[net]}; "
                                   "net names are unique", code="net_name_repeated")
            else:
                seen[net] = line

    def placement(self) -> None:
        """Each placed die inside the carrier, when it has a size, and clear of
        every placed die before it."""
        carrier = self.source.carrier
        boxes = []
        for die in self.source.dies:
            if die.id in self.broken or die.at is None:
                continue
            folder = self.folders[die.id]
            extent = (folder.width, folder.height)
            w, h = turned(extent, die.rotation)
            box = die_box(extent, die.at, die.rotation)
            if carrier is not None and carrier.size is not None:
                cw, ch = carrier.size
                if box[0] < 0 or box[1] < 0 or box[2] > cw or box[3] > ch:
                    self.finding(die.line, f"dies: {die.id} ({w:g} x {h:g} um at "
                                           f"{die.at[0]:g}, {die.at[1]:g}) leaves the carrier "
                                           f"(0, 0 to {cw:g}, {ch:g})", code="die_off_carrier")
            for other_id, other in boxes:
                if overlaps(box, other):
                    self.finding(die.line, f"dies: {die.id} overlaps {other_id}",
                                 code="die_overlap")
            boxes.append((die.id, box))

    def unplaced(self, note: bool) -> None:
        """One finding per thing the source leaves to placement, each naming
        the fix: refusals, or notes when the caller reads an unplaced source."""
        source = self.source
        if not source.dies:
            self.finding(self.block_line("dies") or source.key_lines.get("carrier", 0),
                         "system: no dies yet; import the sheet (packaging-flow edit FILE "
                         "--sheet SHEET)", note=note, code=NO_DIES)
        if source.carrier is not None and source.carrier.size is None:
            self.finding(source.carrier.line, f"carrier: no size yet; run {PLACE}, which "
                                              "chooses it, or state size", note=note,
                         code="carrier_unsized")
        for die in source.dies:
            if die.at is None:
                self.finding(die.line, f"dies: {die.id} is not placed; run {PLACE}",
                             note=note, code="die_unplaced")
        if source.unplaced is not None:
            pins = [entry_text(e) for e in source.unplaced.pins]
            self.finding(source.unplaced.pins_line,
                         f"unplaced: {len(pins)} external pin(s) are on no edge yet: "
                         f"{', '.join(pins)}; run {PLACE}, which puts each on the carrier "
                         "edge nearest its die", note=note, code="pins_unplaced")

    def thickness(self) -> None:
        for die in self.source.dies:
            if die.thickness is None:
                self.finding(die.line, f"dies: {die.id}: thickness not given; 0.0 used",
                             note=True, code="thickness_not_given")

    # --- accounting and suggestions ------------------------------------------
    def edge_lines(self, rail_new, lines: List[str]) -> List[Suggestion]:
        """The external edge lines that carry each new rail: on the carrier edge
        nearest the first die it serves, appended to that edge's line if it has
        one. With no carrier size, or that die not placed, no edge can be chosen
        yet, and the rail goes in ``unplaced.pins`` for placement to put."""
        size = self.source.carrier.size
        by_edge: Dict[str, List[Tuple[str, Tuple[str, ...]]]] = {}
        for (name, _), refs in rail_new.items():
            at = self.source.die(refs[0].split(".", 1)[0]).at
            if size is None or at is None:
                by_edge.setdefault("unplaced", []).append((name, tuple(refs)))
                continue
            by_edge.setdefault(nearest_edge(at, size), []).append((name, tuple(refs)))
        out: List[Suggestion] = []
        held = by_edge.pop("unplaced", None)
        if held is not None:
            out.append(self.unplaced_line(held, lines))
        existing = {e.edge: e for e in self.source.external.edges}
        for edge, rails in by_edge.items():
            names = "".join(f", {scalar(n)}" for n, _ in rails)
            refs = tuple(r for _, rs in rails for r in rs)
            item = existing.get(edge)
            text = lines[item.line - 1].rstrip("\r").rstrip() if item else ""
            if item is not None and text.endswith("]"):
                out.append(Suggestion(refs, "external", text[:-1] + names + "]",
                                      replace_line=item.line))
            else:
                out.append(Suggestion(refs, "external",
                                      f"      {edge}: [{names[2:]}]"))
        return out

    def unplaced_line(self, rails, lines: List[str]) -> Suggestion:
        """The ``unplaced.pins`` line carrying ``rails``: the file's own with
        them appended, else a new one."""
        names = "".join(f", {scalar(n)}" for n, _ in rails)
        refs = tuple(r for _, rs in rails for r in rs)
        held = self.source.unplaced
        text = lines[held.pins_line - 1].rstrip("\r").rstrip() if held else ""
        if held is not None and text.endswith("]"):
            return Suggestion(refs, "unplaced", text[:-1] + names + "]",
                              replace_line=held.pins_line)
        return Suggestion(refs, "unplaced", f"  pins: [{names[2:]}]")

    def unaccounted(self) -> List[Suggestion]:
        """A finding per unaccounted port, and the lines that account for them."""
        missing: List[Tuple[str, InventoryPort]] = []
        for die in self.source.dies:
            if die.id in self.broken:
                continue
            for port in self.folders[die.id].ports:
                if (die.id, port.name) not in self.accounted:
                    missing.append((die.id, port))
        if not missing:
            return []
        open_ports = {(inst, port.name): port for inst, port in missing}
        order = [d.id for d in self.source.dies if d.id not in self.broken]
        buses: Dict[Tuple[str, str], List[str]] = {}
        taken = set()
        rail_new: Dict[Tuple[str, str], List[str]] = {}
        rail_add: Dict[int, List[str]] = {}
        alone: Dict[str, List[str]] = {}
        rails_by_name = {r.name: r for r in self.source.rails}
        escaping = self.departed.escaping
        #: Ports of a class two or more edge-carried rails could take: the
        #: file holds no voltage, so the author picks the rail.
        rail_pick: Dict[Tuple[int, ...], List[str]] = {}
        for inst, port in missing:
            if (inst, port.name) in taken:
                continue
            ref = f"{inst}.{port.name}"
            if port.rail_class:
                rail = rails_by_name.get(port.net)
                if rail is not None and (rail.net_class != port.rail_class or (
                        escaping is not None and rail.name not in escaping)):
                    rail = None
                if rail is None and escaping is not None:
                    fed = [r for r in self.source.rails
                           if r.net_class == port.rail_class and r.name in escaping]
                    if len(fed) > 1:
                        rail_pick.setdefault(tuple(r.line for r in fed), []).append(ref)
                        continue
                    rail = fed[0] if fed else None
                if rail is not None:
                    rail_add.setdefault(rail.line, []).append(ref)
                else:
                    name = port.net or port.name
                    if name in rails_by_name:
                        name = f"{inst}_{name}"
                    rail_new.setdefault((name, port.rail_class), []).append(ref)
                continue
            partner = None
            if port.role == "SIGNAL" and port.direction in _DRIVES:
                for other in order:
                    peer = open_ports.get((other, port.name))
                    if (other != inst and peer is not None and (other, port.name) not in taken
                            and peer.role == "SIGNAL" and peer.direction in _DRIVES
                            and peer.direction != port.direction
                            and len(peer.pads) == len(port.pads)):
                        partner = other
                        break
            if partner is not None:
                ends = tuple(sorted((inst, partner), key=order.index))
                buses.setdefault(ends, []).append(port.name)
                taken.add((inst, port.name))
                taken.add((partner, port.name))
            else:
                alone.setdefault(inst, []).append(port.name)
        out: List[Suggestion] = []
        for (a, b), names in buses.items():
            names = sorted(names, key=natural)
            ports = ", ".join(scalar(n) for n in collapse(names))
            out.append(Suggestion(tuple(f"{e}.{n}" for n in names for e in (a, b)), "buses",
                                  f"    - {{ends: [{scalar(a)}, {scalar(b)}], ports: [{ports}]}}"))
        lines = self.source.text.split("\n")
        def joined(rail, added) -> Optional[str]:
            text = lines[rail.line - 1].rstrip("\r")
            close = rail.ports_close
            if 0 <= close < len(text) and text[close] == "]":
                return text[:close] + "".join(f", {scalar(r)}" for r in added) + text[close:]
            return None

        for rail in self.source.rails:
            added = rail_add.get(rail.line)
            if not added:
                continue
            line = joined(rail, added)
            if line is not None:
                out.append(Suggestion(tuple(added), "rails", line, replace_line=rail.line))
            else:
                rail_new.setdefault((f"{rail.name}_more", rail.net_class), []).extend(added)
        by_line = {r.line: r for r in self.source.rails}
        for candidates, refs in rail_pick.items():
            rails = [by_line[n] for n in candidates]
            sentence = (f"{', '.join(refs)} {'joins' if len(refs) == 1 else 'join'} one of "
                        f"{', '.join(r.name for r in rails)}; the file holds no voltage, so "
                        "pick the one the die needs.")
            for rail in rails:
                line = joined(rail, rail_add.get(rail.line, []) + refs)
                if line is not None:
                    out.append(Suggestion(tuple(refs), "rails", line, replace_line=rail.line,
                                          choice=sentence))
        for (name, net_class), refs in rail_new.items():
            ports = ", ".join(scalar(r) for r in refs)
            out.append(Suggestion(tuple(refs), "rails",
                                  f"    - {{name: {scalar(name)}, class: {scalar(net_class)}, "
                                  f"ports: [{ports}]}}"))
        if escaping is not None and rail_new:
            out.extend(self.edge_lines(rail_new, lines))
        for inst, names in alone.items():
            names = sorted(names, key=natural)
            for name in collapse(names):
                out.append(Suggestion(tuple(f"{inst}.{n}" for n in _members(name, names)), "alone",
                                      f"    - {scalar(f'{inst}.{name}')}"))
        self.unaccounted_findings(out, [f"{i}.{p.name}" for i, p in missing])
        return out

    def unaccounted_findings(self, suggestions: Sequence[Suggestion],
                             refs: Sequence[str]) -> None:
        """One finding per suggested line, on the line it replaces, else on the
        key of the block it goes in, so each points where the ports go; a port
        two lines account for (a new rail and its edge) is reported once. A port
        no suggested line takes (a choice between rails none of whose lines can
        be extended as written) is reported on the rails key; the paste block,
        which counts what its lines take, does not count it."""
        reported = set()
        for s, owned in _owned(suggestions):
            if not owned:
                continue
            reported.update(owned)
            why = f"; {s.choice}" if s.choice else ""
            found = self.finding(s.replace_line or self.block_line(s.block),
                                 f"{len(owned)} die port(s) are not accounted for: "
                                 f"{', '.join(owned)}{why}", code="ports_unaccounted")
            self.unaccounted_ports.append((found, frozenset(owned)))
            if s.block == "buses":
                self.drawable.append(found)
        rest = [ref for ref in refs if ref not in reported]
        if rest:
            found = self.finding(
                self.block_line("rails"),
                f"{len(rest)} die port(s) are not accounted for: {', '.join(rest)}; "
                "no line is suggested, so add each to the rail it joins", code="ports_unaccounted")
            self.unaccounted_ports.append((found, frozenset(rest)))

    def block_line(self, block: str) -> int:
        """The line of ``block``'s key, or of ``dies`` when the file has no such
        block yet."""
        lines = self.source.key_lines
        if block == "unplaced" and self.source.unplaced is not None:
            return self.source.unplaced.line
        return lines.get(block) or lines.get("dies", 0)


_NEAREST = ("west", "east", "south", "north")


def nearest_edge(at: Sequence, size: Sequence) -> str:
    """The carrier edge nearest a point ``at`` on a carrier of ``size`` (um, the
    carrier frame): the one rule that puts an external entry on an edge, for the
    planner's suggested lines, placement and conversion alike. A tie goes to the
    first of west, east, south, north."""
    x, y = at
    gaps = (x, size[0] - x, y, size[1] - y)
    return _NEAREST[min(range(4), key=lambda i: gaps[i])]


def _members(written: str, names: Sequence[str]) -> List[str]:
    """The names of ``names`` one collapsed entry stands for."""
    expanded = set(expand(written))
    return [n for n in names if n in expanded]


def plan(source: Source, *, unplaced: bool = False,
         devices: Optional[PackageDevices] = None) -> Plan:
    """Tier 1 over ``source``: its topology and every finding, in line order.

    ``unplaced`` reads a source that leaves its placement to ``packaging-flow
    place`` (format 1.3): each unplaced thing is a note instead of a refusal.
    Only a reader that never elaborates passes it (``check``, validate, place);
    such a plan's topology is not one to elaborate.

    ``devices`` is the technology package's ``carrier_devices``, which a source
    with carrier device entries (format 1.6) is checked against, as
    :func:`~.checked.read_package_devices` returned it, with the package's
    manufacturing grid; without it such a source is refused, and for such a
    source any other mapping is a TypeError.
    """
    folders, broken, findings = read_folders(source)
    findings.extend(read_admissions(source))

    def finding(line: int, message: str, *, code: str) -> None:
        findings.append(Finding(line, message, tier=1, code=code))

    package = carriers_package(source, devices, finding)
    planner = _Planner(source, folders, broken, package)
    planner.findings.extend(findings)
    macros, grid = [], None
    if package is not None:
        macros = planned_entries(source, package, planner.finding)
        grid = package_grid(package, planner.finding)
    anchored_entries(source, grid, planner.finding)
    links = planner.buses() + planner.links()
    ties, edges = planner.singles()
    rail_ties, supplies = planner.rails()
    ties = ties + rail_ties
    joined, wired = [], _device_ends(macros, links, ties, supplies)
    if package is not None:
        joined = check_supply_paths(source.rails, macros, package, wired, planner.finding)
    if wired:
        check_net_names(((net, made) for net, _, _, made in _net_ends(links, ties, supplies)),
                        planner.finding)
    for item in source.open:
        for ref in item.refs:
            planner.port(ref, item.line, "open")
    planner.nets_unique(links, ties, supplies)
    for die, refusal in unknown_domains(source.dies, planner.folders, planner.broken):
        planner.finding(die.line, refusal, code="power_domain_unknown")
    planner.rails_escape(joined)
    planner.placement()
    planner.unplaced(note=unplaced)
    planner.thickness()
    suggestions = planner.unaccounted()
    return Plan(source=source, folders=folders, links=tuple(links), ties=tuple(ties),
                supplies=tuple(supplies), edges=tuple(edges),
                findings=tuple(sorted(planner.findings, key=lambda f: f.line)),
                suggestions=tuple(suggestions), accounted=dict(planner.accounted),
                drawable=tuple(planner.drawable),
                unaccounted=tuple(planner.unaccounted_ports), macros=tuple(macros),
                terminals={entry.id: package[entry.device].terminals for entry in macros},
                package=package)
