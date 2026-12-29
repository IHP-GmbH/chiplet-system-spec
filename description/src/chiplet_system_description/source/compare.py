# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Two sources compared as the systems they describe: which ports connect.

:func:`compare_nets` reads a file and a reference and reports, one
:class:`NetDifference` each, every way the file's nets differ: a net the file names otherwise, a net
whose ports are joined differently, a port the file leaves unconnected, a class
that differs. Ports are named as the die serves them (``U1.d2d_f3``), not by
pad. The comparison is of the systems, not of the text: two files that write
the same connections as a bus and as links are equal. The file is read as a
sheet base (:attr:`~.plan.Plan.sheet_base_refusals`), so one whose links are not
drawn yet reports each port as not connected; the reference must be whole, but for
the ``links`` scope.

The scope says what else must be equal. ``system`` (the default) elaborates
both files: everything outside the netlist (the dies, their placement, the
carrier, the assembly, the technologies) must be equal too, so a file wired
right on dies moved or swapped is not equal; ``_metadata`` is left out.
``connections`` compares the systems as connections only, read from the tier
1 topology rather than elaborated, so either file may be unplaced (format 1.3):
the die set (each instance's technology and top cell), the carrier devices
(each one's device and its value of every parameter), the nets, each rail's
volts where both files declare one, each rail's routing requirement where
either states one (a width the other lacks routes another way), and how many
external pads reach each net.
Placement, rotation, carrier size, which edge a pad is on and its order there,
fill keep-out, method and thickness are left out, and so are the current of a die
and the voltage drop limit of a rail (format 1.8), which route nothing, so a classic file placed by
``packaging-flow place``, or not placed yet, equals the reference it was drawn
from when it connects the same pins and its rails state the same requirements
(the sheet shows none; a re-import carries the file's own).
``links`` compares only which die ports are joined: the die set, and the ports on each
signal net that joins two or more, which :func:`die_links` gives. How the pads of one
port are joined follows from the dies' pin tables and not from a link, so it is not
compared. A difference is said by port and not by net, a row for each port joined
otherwise unless the rows before it said the same from the other end, so two lanes
exchanged between two dies are two rows. The reference may leave out rails,
external pads and the ports on no link, as one taken from the simulation's own
top does, which knows no rail, outside pad, name or volts: a port it does not
account for is on no net. Net names, rails, external pads, a port on a net of its
own and the terminals of carrier devices are left out. Pads are compared by name,
so the dies of both files must name their pads alike. A signal pad put on a rail is
refused when the file is read, and a reference with no such net is refused too,
since no link would be compared.
Two die ports that only carrier devices join are refused in either file: a pair
exchanged behind a device would not be seen here. Devices are followed over signal
nets and over a rail that only devices are on and that reaches no external pad; two
pull-ups to such a rail are refused too. Any other rail is a supply and is not
followed; :func:`links_not_compared` names the ports that reach one through a
device, where there are two or more. What a device does between its terminals is
not read.

:func:`net_changes` lists a sheet against its source file as nets only, one
:class:`NetChange` per net name that differs: one the sheet adds, one it
removes, or one it joins to other pins. :func:`composition_changes` lists the
rest of what the sheet digest covers, one :class:`CompositionChange` per die, rail or
carrier device setting that differs. :func:`import_changes` is the one lift of a sheet's
form into a file, with both lists of what it would write, for every importer. Together they are the form a stale sheet's refusal
is printed and read in, by every importer: two sources whose sheet digests
differ give at least one row of either kind.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import (TYPE_CHECKING, Callable, Dict, FrozenSet, Iterable, Iterator, List, Mapping, Optional,
                    Tuple, Union, TypeVar)

from .._cfio import cfio
from ..elaborate import elaborate
from .document import Source, SourceError, check_text, entry_text, read_source
from .elaborate import Resolver, build, with_entry_refusals
from .items import Finding
from .plan import Plan, natural, planned_nets
from .plan_entries import PackageDevices, filled_entries
from .rail_requirement import RailRequirement
from .scalars import exact
from .sheet_digest import sheet_items

if TYPE_CHECKING:
    from .patch import Patch

__all__ = ["CompositionChange", "NetChange", "NetDifference", "SCOPES", "SheetImport",
           "compare_nets", "composition_changes", "die_links", "import_changes",
           "links_not_compared", "net_changes"]

Terminal = Tuple[str, str]
Nets = Dict[str, Tuple[str, FrozenSet[Terminal]]]
Say = Callable[[str, str, str], None]
_Part = TypeVar("_Part")
#: What :func:`compare_nets` may compare, the default first.
SCOPES = ("system", "connections", "links")
#: Said of a reference in the ``links`` scope that has no link: a file with none
#: either would be equal, and no link would have been compared.
NO_LINK = ("this reference has no signal link between two die ports, so there are no links to "
           "compare; write them under system.links, or name another reference")
#: Said in the ``links`` scope of die ports that only carrier devices join.
THROUGH_DEVICE = ("{ports} are joined through {devices} on the carrier, not by metal routing alone. "
                  "The links scope does not follow carrier devices, so it cannot tell which of these "
                  "ports are linked. Compare the whole design instead, with a full reference in the "
                  "connections scope.")
#: Said by :func:`links_not_compared` of the die ports that reach a supply through devices.
AT_A_SUPPLY = ("Not compared: {ports} each reach a supply ({rails}) through a device on the carrier. "
               "If two of them are meant to be linked there, compare the whole design in the "
               "connections scope.")
#: Top-level keys of an elaborated system the comparison leaves out.
LEFT_OUT = ("netlist", "_metadata")


@dataclass(frozen=True)
class NetDifference:
    """One way a file differs from its reference.

    ``code`` is one of ``system_differs`` (a top-level key), ``component_differs``,
    ``die_differs`` (an instance the other file lacks or serves from another
    die; connections and links scopes), ``device_differs`` (a carrier device the other
    file lacks, or states another device or value for; connections scope),
    ``named_otherwise`` (the same ports, another net
    name; not in the links scope), ``class_differs`` (the net's class, or a rail's volts or routing
    requirement),
    ``external_differs`` (another count of external pads on the net;
    connections scope), ``joined_otherwise`` (a net the reference does not
    have; in the links scope a port on a link it does not have) and
    ``not_connected`` (a port the reference connects); ``subject`` is
    the key, component, instance, net or port it is about."""
    code: str
    subject: str
    message: str


@dataclass(frozen=True)
class NetChange:
    """One net a sheet draws otherwise than its source file.

    ``change`` is ``added`` (a net name only the sheet has), ``removed`` (one
    only the file has) or ``changed`` (both have it, joining other pins);
    ``pins`` are ``<instance>.<port>``, the sheet's for ``added`` and
    ``changed`` and the file's for ``removed``."""
    net: str
    change: str
    pins: Tuple[str, ...]

    def as_row(self) -> Dict[str, object]:
        """The row printed and read: ``{"net", "change", "pins"}``, the pins
        sorted."""
        return {"net": self.net, "change": self.change, "pins": sorted(self.pins)}


@dataclass(frozen=True)
class CompositionChange:
    """One die, rail or carrier device setting a sheet states otherwise than its
    source file.

    ``id`` is a die's instance, a rail's name, or a port or entry as written
    (``U1.CLK``, ``VDD``). ``field`` is ``die`` (the folder), ``method`` or
    ``thickness`` of a die, ``class`` or ``volts`` of a rail, ``leaves`` (the
    entry leaves the carrier) or ``open`` (the port is left open). On a carrier
    device it is the name of one of its parameters, and then, and only then,
    ``unit`` is that parameter's unit in the package, or ``device`` (its name in
    the package) with no unit.

    ``change`` is ``changed``, ``added`` or ``removed``; ``from`` is the file's
    value and ``to`` the sheet's, as written, null where that side states none
    (a device value it leaves to the package's default, a rail with no volts).
    A die or a rail that only one side has gives one ``added`` or ``removed``
    row for each of the fields above that it states, so a renamed rail gives
    ``removed`` rows under its old name and ``added`` rows under its new one. A
    device that only one side has gives one row, with its name in the package.
    An entry that starts or stops leaving the carrier has its edge as the value, or
    ``unplaced`` when it is on none yet; one that only moves, between edges or
    from ``unplaced`` to an edge, gives no row, since that is placement. A port
    that starts or stops being open has no value."""
    id: str
    change: str
    field: str
    before: Optional[str] = None
    after: Optional[str] = None
    unit: Optional[str] = None

    def as_row(self) -> Dict[str, Optional[str]]:
        """The row printed and read: ``{"id", "change", "field", "from", "to"}``,
        and ``"unit"`` on a device's value."""
        row = {"id": self.id, "change": self.change, "field": self.field,
               "from": self.before, "to": self.after}
        return row if self.unit is None else {**row, "unit": self.unit}


#: A die row of the sheet digest's form, field by field after its id.
_DIE_FIELDS = ("die", "method", "thickness")
#: A rail row's fields after its name that are settings; its ports are nets.
_RAIL_FIELDS = ("class", "volts")
#: The value of a ``leaves`` row for an entry in the file's ``unplaced`` block.
_UNPLACED = "unplaced"


@dataclass(frozen=True)
class _Side:
    """One file as compared: its nets, each (instance, pad)'s port name, and
    what else the scope compares."""
    nets: Nets
    ports: Dict[Terminal, str]
    doc: Optional[Mapping] = None  # system scope: the elaborated system
    dies: Dict[str, Tuple[str, str]] = field(default_factory=dict)  # id -> (technology, top cell)
    #: Each carrier device: its name in the package and every value, filled.
    devices: Dict[str, Tuple[str, Dict[str, float]]] = field(default_factory=dict)
    volts: Dict[str, float] = field(default_factory=dict)  # rail -> volts, where declared
    requirements: Dict[str, RailRequirement] = field(default_factory=dict)  # where stated
    reach: Mapping[str, int] = field(default_factory=dict)  # net -> external pads on it


#: The die-to-die links of a file, each as the ports it joins.
Links = FrozenSet[FrozenSet[str]]
#: A file to read, or a source already read (from text, at the file's path).
Readable = Union[str, Path, Source]


def _read(given: Readable) -> Source:
    return given if isinstance(given, Source) else read_source(given)


def _with_devices(given: Readable, devices: Optional[PackageDevices]) -> Source:
    """``given`` as read, refused when its carrier devices do not read against
    ``devices``."""
    source = _read(given)
    findings = filled_entries(source, devices)[1]
    if findings:
        raise SourceError(source.path, findings)
    return source


def _planned(path: Readable, *, sheet_base: bool, unplaced: bool = False, unwired: bool = False,
             devices: Optional[PackageDevices] = None):
    """The source, its plan and the nets that plan names. With ``unwired`` a
    port the file does not account for is on no net. A refusal is
    :class:`~.plan.PlanRefused`, which is a :class:`SourceError`."""
    source = _read(path)
    topology, nets = planned_nets(source, unplaced=unplaced, sheet_base=sheet_base,
                                  unwired=None if unwired else frozenset(), devices=devices)
    return source, topology, nets


def _port_names(source: Source, topology: Plan) -> Dict[Terminal, str]:
    return {(die.id, pad): port.name for die in source.dies
            for port in topology.folders[die.id].ports for pad in port.pads}


def _elaborated(path: Union[str, Path], resolver: Resolver, *, sheet_base: bool = False,
                devices: Optional[PackageDevices] = None) -> _Side:
    source, topology, _nets_planned = _planned(path, sheet_base=sheet_base, devices=devices)
    refused = with_entry_refusals(source, topology, (), devices)
    if refused:
        raise SourceError(source.path, refused)
    doc = elaborate(build(source, topology, resolver))
    return _Side(_nets(doc), _port_names(source, topology), doc=doc)


def _nets(doc: Mapping) -> Nets:
    return {row["name"]: (row.get("class", "signal"),
                          frozenset((c["component"], c["pin"]) for c in row["connections"]))
            for row in (doc.get("netlist") or {}).get("nets") or []}


def _connections(path: Readable, *, sheet_base: bool = False, unwired: bool = False,
                 devices: Optional[PackageDevices] = None) -> _Side:
    """The file at ``path`` as connections, from its plan with the unplaced
    opt-in: the nets the elaborator would draw, and what reaches them."""
    source, topology, planned = _planned(path, sheet_base=sheet_base, unplaced=True,
                                         unwired=unwired, devices=devices)
    nets: Nets = {net.name: (net.net_class, net.endpoints) for net in planned}
    # A tie or a supply the planner recorded as leaving the carrier. The name
    # is the one the planner gave the tie, not one rebuilt from the pad.
    reach = Counter(item.net for item in (*topology.ties, *topology.supplies) if item.leaves)
    dies = {die.id: (topology.folders[die.id].technology, topology.folders[die.id].top_cell)
            for die in source.dies}
    volts = {rail.name: rail.volts for rail in source.rails if rail.volts is not None}
    requirements = {rail.name: rail.requirement for rail in source.rails if rail.requirement}
    entries = {entry.id: (entry.device, dict(entry.params)) for entry in topology.macros}
    return _Side(nets, _port_names(source, topology), dies=dies, devices=entries, volts=volts,
                 requirements=requirements, reach=reach)


def _die_ports(side: _Side, terms: Iterable[Terminal]) -> FrozenSet[str]:
    return frozenset(f"{term[0]}.{side.ports[term]}" for term in terms if term[0] in side.dies)


def _listed(names: Iterable[str], key: Optional[Callable] = None) -> str:
    """The names sorted, by ``key`` where given, as a sentence lists them: ``C1, C2 and T1``."""
    *most, last = sorted(names, key=key)
    return f"{', '.join(most)} and {last}" if most else last


def _is_supply(side: _Side, name: str) -> bool:
    """Whether ``name`` is a rail with a die port or an external pad. A rail with
    neither is a node between devices, written so since a link has two ends."""
    net_class, terms = side.nets[name]
    return net_class != "signal" and bool(_die_ports(side, terms) or side.reach.get(name))


def _device_groups(side: _Side) -> List[Tuple[FrozenSet[str], FrozenSet[Terminal]]]:
    """The devices and the die pads of each group of nets that carrier devices
    join, supplies not followed."""
    groups: List[Tuple[FrozenSet[str], FrozenSet[Terminal]]] = []
    for name, (_, terms) in side.nets.items():
        devices = frozenset(term[0] for term in terms if term[0] in side.devices)
        if not devices or _is_supply(side, name):
            continue
        pads = frozenset(term for term in terms if term[0] in side.dies)
        for group in [group for group in groups if devices & group[0]]:
            groups.remove(group)
            devices, pads = devices | group[0], pads | group[1]
        groups.append((devices, pads))
    return groups


def links_not_compared(path: Readable, *,
                       devices: Optional[PackageDevices] = None) -> Optional[str]:
    """What the ``links`` scope of :func:`compare_nets` cannot see in the file at
    ``path``, a compared file or its reference: the signal ports that reach a supply
    through carrier devices, in one sentence, or None with fewer than two. It is no
    difference: pull-ups look so too."""
    side = _connections(path, unwired=True, devices=devices)
    ports, rails = set(), set()
    for ids, pads in _device_groups(side):
        at = {name for name, (_, terms) in side.nets.items()
              if _is_supply(side, name) and ids & {term[0] for term in terms}}
        if at and pads:
            ports |= _die_ports(side, pads)
            rails |= at
    if len(ports) < 2:
        return None
    return AT_A_SUPPLY.format(ports=_listed(ports), rails=_listed(rails))


def _links(path: Readable, side: _Side) -> Links:
    """The ports, ``<instance>.<port>``, on each signal net of ``side`` that joins pads of
    two or more die ports, once where a port of several pads has a net for each. Refused
    where carrier devices join two die ports, supplies not followed."""
    refused = [Finding(0, THROUGH_DEVICE.format(ports=_listed(ports), devices=_listed(devices)),
                       code="link_through_device")
               for devices, pads in _device_groups(side)
               if len(ports := _die_ports(side, pads)) > 1]
    if refused:
        raise SourceError(path.path if isinstance(path, Source) else path, refused)
    return frozenset(ports for net_class, terms in side.nets.values()
                     if net_class == "signal" and len(ports := _die_ports(side, terms)) > 1)


def die_links(path: Readable, *, devices: Optional[PackageDevices] = None) -> Links:
    """The die-to-die links of the file at ``path``, each as the ports it joins,
    ``<instance>.<port>``, and one link for two ports of several pads each. It is what the
    ``links`` scope of :func:`compare_nets` compares, with its refusal of ports that only
    carrier devices join. The file is read as that scope reads its reference: it may
    state its dies and links alone."""
    return _links(path, _connections(path, unwired=True, devices=devices))


def _joined_to(links: Links) -> Dict[str, FrozenSet[str]]:
    """The other ports each port of ``links`` is joined to."""
    joined: Dict[str, FrozenSet[str]] = {}
    for link in links:
        for port in link:
            joined[port] = joined.get(port, frozenset()) | (link - {port})
    return joined


def _compare_links(got: Links, ref: Links, say: Say) -> None:
    """A row for each port joined otherwise, in the order of their names, unless the rows
    before it said all of it: two lanes exchanged between two dies are two rows and not
    four. Two sets of links that differ always have a row, also where every two ports are
    joined on both sides."""
    def order(port: str) -> Tuple:
        return natural(port), port      # ``d1`` and ``d01`` are one to ``natural``

    def words(ports: FrozenSet[str]) -> str:
        return _listed(ports, key=order) if ports else "no die pad"

    mine, theirs, said = _joined_to(got), _joined_to(ref), set()
    for port in sorted(mine.keys() | theirs.keys(), key=order):
        here, there = mine.get(port, frozenset()), theirs.get(port, frozenset())
        pairs = {frozenset((port, other)) for other in here ^ there}
        if pairs - said:
            said |= pairs
            say("joined_otherwise" if here else "not_connected", port,
                f"{port} joins {words(here)}; the reference joins it to {words(there)}")
    if got != ref and not said:
        # Three ports joined two by two on one side, and all on one net on the other.
        link = max(got ^ ref, key=lambda ports: (len(ports), sorted(ports)))
        inside, outside = (("the file", "the reference") if link in got
                           else ("the reference", "the file"))
        say("joined_otherwise", min(link, key=order),
            f"in {inside} one net joins {words(link)} and no other die port; "
            f"in {outside} none does")


def compare_nets(path: Union[str, Path], reference: Union[str, Path],
                 resolver: Optional[Resolver], *, scope: str = "system",
                 devices: Optional[PackageDevices] = None) -> Tuple[NetDifference, ...]:
    """How ``path`` differs from ``reference`` in ``scope`` (one of
    :data:`SCOPES`), one difference each; none when it connects what the
    reference connects. Either file failing to read raises its
    :class:`SourceError`, and so does a reference without a link in the ``links``
    scope (``reference_joins_nothing``) and, there, die ports that only carrier
    devices join in either file (``link_through_device``). The ``connections`` and
    ``links`` scopes elaborate nothing, so their ``resolver`` may be None. A file with
    carrier devices is read with ``devices``, its package's, and refused without."""
    if scope not in SCOPES:
        raise ValueError(f"scope {scope!r} is not one of {', '.join(SCOPES)}")
    if scope == "connections":
        got, ref = (_connections(path, sheet_base=True, devices=devices),
                    _connections(reference, devices=devices))
    elif scope == "links":
        got = _connections(path, sheet_base=True, devices=devices)
        links = _links(path, got)
        ref = _connections(reference, unwired=True, devices=devices)
        wanted = _links(reference, ref)
        if not wanted:
            raise SourceError(reference, [Finding(0, NO_LINK, code="reference_joins_nothing")])
    else:
        got, ref = (_elaborated(path, resolver, sheet_base=True, devices=devices),
                    _elaborated(reference, resolver, devices=devices))
    ports = {**got.ports, **ref.ports}

    def word(term: Terminal) -> str:
        return f"{term[0]}.{ports.get(term, term[1])}"

    def joined(terms) -> str:
        return _listed({word(t) for t in terms})

    found: List[NetDifference] = []

    def say(code: str, subject: str, message: str) -> None:
        found.append(NetDifference(code, subject, message))

    if scope == "system":
        _compare_system(got.doc, ref.doc, say)
        _compare_netlists(got.nets, ref.nets, word, joined, say, None)
        return tuple(found)
    _compare_parts(got.dies, ref.dies, "die_differs", _die_words, "instance ", say)
    if scope == "links":
        _compare_links(links, wanted, say)
        return tuple(found)
    _compare_parts(got.devices, ref.devices, "device_differs", _device_words, "", say)
    _compare_netlists(got.nets, ref.nets, word, joined, say, _connections_matched(got, ref, say))
    return tuple(found)


def net_changes(sheet: Readable, source: Readable, *,
                devices: Optional[PackageDevices] = None) -> Tuple[NetChange, ...]:
    """How the nets of ``sheet`` differ from those of ``source``, the file it
    would be imported into, as :class:`NetChange` rows sorted by net and then
    change; none when every net name joins the same pins in both.

    Both are read as connections (the scope of that name in
    :func:`compare_nets`), the sheet as a sheet base, so neither need be placed.
    Nets are matched by name: a net renamed is one removed and one added. What
    is not a net (a die, a rail's volts or requirement, external pads) gives no
    row. A signal port alone on one side and joined on the other gives only the
    joining net's row; a rail always has its own. Either may be a
    :class:`Source` already read, such as the text an importer would write
    read at the file's path, so die folders resolve as the file's. A file with
    carrier devices is read with ``devices``, its package's. A port
    ``source`` does not account for yet is on no net there, since the sheet is
    what connects it. Any other fault of either file raises its
    :class:`SourceError`."""
    got = _connections(sheet, sheet_base=True, devices=devices)
    ref = _connections(source, unwired=True, devices=devices)
    mine, theirs = _port_nets(got), _port_nets(ref)
    on_mine = {pin for pins in mine.values() for pin in pins}
    on_theirs = {pin for pins in theirs.values() for pin in pins}

    def lone_joined(side: _Side, name: str, pins: FrozenSet[str], other_side: set) -> bool:
        return side.nets[name][0] == "signal" and len(pins) == 1 and pins <= other_side

    rows = []
    for name in set(mine) | set(theirs):
        now, was = mine.get(name), theirs.get(name)
        if was is None:
            if not lone_joined(got, name, now, on_theirs):
                rows.append(NetChange(name, "added", tuple(sorted(now))))
        elif now is None:
            if not lone_joined(ref, name, was, on_mine):
                rows.append(NetChange(name, "removed", tuple(sorted(was))))
        elif now != was:
            rows.append(NetChange(name, "changed", tuple(sorted(now))))
    return tuple(sorted(rows, key=lambda row: (row.net, row.change)))


def _port_nets(side: _Side) -> Dict[str, FrozenSet[str]]:
    """Each net of ``side`` as the ports it joins (``U1.VDD``), not the pads:
    a port with several pads is one pin, so two dies serving the same ports
    on other pads join the same pins."""
    return {name: frozenset(f"{t[0]}.{side.ports.get(t, t[1])}" for t in terms)
            for name, (_cls, terms) in side.nets.items()}


def composition_changes(sheet: Readable, source: Readable, *,
                        devices: Optional[PackageDevices] = None
                        ) -> Tuple[CompositionChange, ...]:
    """How the dies, rails and carrier devices of ``sheet`` differ from those of ``source``, in
    what the sheet digest covers beside the nets, as
    :class:`CompositionChange` rows sorted by id, field and change.

    Both are read as written (:func:`.sheet_digest.sheet_items`, the digest's
    own canonical form), so placement, context and constraints give no row and
    750 and 750.0 are one thickness. A die or a rail on one side only gives a
    row for each setting it states of those the digest covers, so an importer
    lists what it would write.
    A ``leaves`` row also has the entry's edge, which the digest leaves out.
    A rail's ports and the ``alone`` ports are nets (:func:`net_changes`). A
    device's row takes its unit from ``devices``, the package's, without which a
    file that has devices is refused. Either may be a :class:`Source` already read.
    Either file failing to read raises its :class:`SourceError`."""
    sides = [_with_devices(side, devices) for side in (sheet, source)]
    got, ref = (sheet_items(side) for side in sides)
    rows: List[CompositionChange] = []

    def rows_by_id(fields, kind: str) -> None:
        mine, theirs = ({row[0]: dict(zip(fields, row[1:])) for row in side[kind]}
                        for side in (got, ref))
        for key in set(mine) | set(theirs):
            change = "added" if key not in theirs else "removed" if key not in mine else "changed"
            now, was = mine.get(key, {}), theirs.get(key, {})
            rows.extend(CompositionChange(key, change, name, was.get(name), now.get(name))
                        for name in fields if now.get(name) != was.get(name))

    rows_by_id(_DIE_FIELDS, "dies")
    rows_by_id(_RAIL_FIELDS, "rails")
    rows.extend(_device_rows(got.get("devices", ()), ref.get("devices", ()), devices or {}))
    now_on, was_on = map(_edges, sides)
    rows.extend(CompositionChange(entry, "added", "leaves", None, now_on[entry])
                for entry in now_on.keys() - was_on.keys())
    rows.extend(CompositionChange(entry, "removed", "leaves", was_on[entry], None)
                for entry in was_on.keys() - now_on.keys())
    now_open, was_open = set(got["open"]), set(ref["open"])
    rows.extend(CompositionChange(entry, "added", "open") for entry in now_open - was_open)
    rows.extend(CompositionChange(entry, "removed", "open") for entry in was_open - now_open)
    return tuple(sorted(rows, key=lambda row: (row.id, row.field, row.change)))


def _edges(source: Source) -> Dict[str, str]:
    """Where each entry that leaves the carrier does so: its edge, or
    :data:`_UNPLACED` for one the file has on no edge yet."""
    edges = source.external.edges if source.external is not None else ()
    pins = source.unplaced.pins if source.unplaced is not None else ()
    return {**{entry_text(entry): edge.edge for edge in edges for entry in edge.entries},
            **{entry_text(pin): _UNPLACED for pin in pins}}


def _device_rows(got, ref, devices: Mapping) -> Iterator[CompositionChange]:
    """One row for each device value, or device, the two sides state otherwise."""
    mine, theirs = ({ident: (device, params) for ident, device, params in side}
                    for side in (got, ref))
    for ident in set(mine) | set(theirs):
        (kind, now), (was_kind, was) = (side.get(ident, (None, {})) for side in (mine, theirs))
        if kind != was_kind:
            yield CompositionChange(ident, "added" if was_kind is None else "removed"
                                    if kind is None else "changed", "device", was_kind, kind)
            continue
        for name in set(now) | set(was):
            if now.get(name) != was.get(name):
                yield CompositionChange(ident, "changed", name, was.get(name), now.get(name),
                                        devices[kind].units.get(name))


@dataclass(frozen=True)
class SheetImport:
    """A sheet's form lifted into a file, not written: the patch the edits
    make, and what it changes as :class:`NetChange` and
    :class:`CompositionChange` rows."""
    patch: "Patch"
    nets: Tuple[NetChange, ...]
    composition: Tuple[CompositionChange, ...]


def import_changes(data: bytes, *, path: Union[str, Path], resolver: Resolver,
                   form: Union[str, Path], design: Optional[bytes] = None,
                   previous: Optional[Union[str, Path]] = None,
                   note: Optional[Callable[[str], None]] = None,
                   devices: Optional[PackageDevices] = None) -> SheetImport:
    """The sheet whose connectivity form is ``form`` lifted into the file
    ``data`` read from ``path``, with the rows it would write.

    The edits are :func:`.edit.schematic_edits`' with these arguments, the
    patch :func:`.patch.patch_system`'s, and the rows :func:`net_changes` and
    :func:`composition_changes` of the patched text against ``data``, both
    read at ``path`` so the file's die folders resolve. Every importer lifts
    through here, so the rows a refusal lists are the same whichever tool
    read the sheet. What the edits refuse is raised as they raise it
    (:class:`.patch.EditRefused`); nothing is written."""
    from .edit import schematic_edits
    from .patch import decode, not_a_source, patch_system

    edits = schematic_edits(data, path=path, resolver=resolver, form=form, design=design,
                            previous=previous, note=note, devices=devices)
    patch = patch_system(data, edits, name=Path(path).name)
    sides = []
    for text in (patch.text, data):
        source, findings = check_text(decode(text)[0], path)
        if findings or source is None:
            raise not_a_source(findings)
        sides.append(source)
    sheet, file = sides
    return SheetImport(patch, net_changes(sheet, file, devices=devices),
                       composition_changes(sheet, file, devices=devices))


def _compare_system(got_doc: Mapping, ref_doc: Mapping, say: Say) -> None:
    for key in sorted((set(got_doc) | set(ref_doc)) - set(LEFT_OUT)):
        if key == "components":
            got_c = {c.get("id"): c for c in got_doc.get(key) or []}
            ref_c = {c.get("id"): c for c in ref_doc.get(key) or []}
            for cid in sorted(set(got_c) | set(ref_c), key=str):
                if got_c.get(cid) == ref_c.get(cid):
                    continue
                device = cfio.CARRIER_DEVICE_TYPE in (c.get(cid, {}).get("type")
                                                      for c in (got_c, ref_c))
                say("component_differs", str(cid), f"{cid} differs from the reference " + (
                    "(its device, values or placement)" if device else
                    "(its die, placement or carrier record); the connections are compared on "
                    "the reference's dies"))
        elif got_doc.get(key) != ref_doc.get(key):
            say("system_differs", key, f"{key} differs from the reference")


def _compare_parts(got: Mapping[str, _Part], ref: Mapping[str, _Part], code: str,
                   words: Callable[[_Part], str], no_part: str, say: Say) -> None:
    """The parts of one kind that differ, by id; ``no_part`` names a missing one."""
    for ident in sorted(set(got) | set(ref)):
        mine, theirs = got.get(ident), ref.get(ident)
        if mine == theirs:
            continue
        if theirs is None:
            say(code, ident, f"{ident} is {words(mine)}; the reference has no {no_part}{ident}")
        elif mine is None:
            say(code, ident,
                f"{ident} is not in the file; the reference's {ident} is {words(theirs)}")
        else:
            say(code, ident, f"{ident} is {words(mine)}; the reference's {ident} is {words(theirs)}")


def _die_words(identity: Tuple[str, str]) -> str:
    return f"die {identity[1]} ({identity[0]})"


def _device_words(entry: Tuple[str, Dict[str, float]]) -> str:
    name, values = entry
    return " ".join([f"device {name}", *(f"{k}={exact(v)}" for k, v in values.items())])


def _connections_matched(got: _Side, ref: _Side, say: Say) -> Callable[[str, str], None]:
    """What the connections scope compares on a net the file and the reference
    both have: a rail's volts where both declare them, its routing requirement
    where either states one, and the external pads."""
    def matched(name: str, other: str) -> None:
        mine, theirs = got.volts.get(name), ref.volts.get(other)
        if mine is not None and theirs is not None and mine != theirs:
            say("class_differs", name,
                f"rail {name} is {mine:g} V; the reference's {other} is {theirs:g} V")
        mine, theirs = got.requirements.get(name), ref.requirements.get(other)
        if mine != theirs:
            say("class_differs", name,
                f"rail {name} {_requirement(mine)}; the reference's {other} {_requirement(theirs)}")
        mine, theirs = got.reach.get(name, 0), ref.reach.get(other, 0)
        if mine != theirs:
            say("external_differs", name,
                f"net {name} has {_pads(mine)}; the reference's {other} has {_pads(theirs)}")
    return matched


def _requirement(stated: Optional[RailRequirement]) -> str:
    if stated is None:
        return "states no routing requirement"
    return "states " + ", ".join(f"{key} {value:g}" for key, value
                                 in stated._asdict().items() if value is not None)


def _pads(count: int) -> str:
    return f"{count} external pad" + ("" if count == 1 else "s") if count else "no external pad"


def _compare_netlists(got: Nets, ref: Nets, word: Callable[[Terminal], str],
                      joined: Callable, say: Say,
                      matched: Optional[Callable[[str, str], None]]) -> None:
    ref_by_terms = {terms: name for name, (_, terms) in ref.items()}
    matched_got, matched_ref = set(), set()
    for name, (cls, terms) in sorted(got.items()):
        other = ref_by_terms.get(terms)
        if other is None:
            continue
        matched_got.add(name)
        matched_ref.add(other)
        if other != name:
            say("named_otherwise", name,
                f"{joined(terms)} are joined as {name}; the reference calls the net {other}")
        if ref[other][0] != cls:
            say("class_differs", name,
                f"net {name} is {cls}; the reference's {other} is {ref[other][0]}")
        if matched is not None:
            matched(name, other)

    ref_of = {t: n for n, (_, ts) in ref.items() for t in ts}
    got_of = {t: n for n, (_, ts) in got.items() for t in ts}

    def in_reference(term: Terminal) -> str:
        net = ref_of.get(term)
        if net is None:
            return f"{word(term)} is not connected"
        peers = ref[net][1] - {term}
        return f"{word(term)} joins {joined(peers)} on {net}" if peers else \
            f"{word(term)} is alone on {net}"

    for name in sorted(set(got) - matched_got):
        terms = got[name][1]
        say("joined_otherwise", name,
            f"net {name} joins {joined(terms)}; in the reference "
            + "; ".join(in_reference(t) for t in sorted(terms, key=word)))
    for name in sorted(set(ref) - matched_ref):
        for term in sorted(ref[name][1], key=word):
            if term in got_of:
                continue        # reported with the file's net it is on
            peers = ref[name][1] - {term}
            say("not_connected", word(term),
                f"{word(term)} is not connected; the reference joins it to {joined(peers)} "
                f"on {name}" if peers else
                f"{word(term)} is not connected; the reference has it alone on {name}")
