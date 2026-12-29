# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""A source elaborated to a frozen :class:`~chiplet_system_description.model.System`.

Everything the file and the die folders state is derived here, through
:func:`~chiplet_system_description.source.plan.plan`: the topology and its order, each die's
top cell, box and technology, and the instance placements. What depends on the
host the run happens on comes through a :class:`Resolver` the flow implements:
the technology records (with the viewer paths of that host), each method's
record and connection stack, the attach plane, and the external pad row. A die
sits at the plane plus its method's stack, added in decimal so the sum is the
one the frame contract names; the carrier is centred, at z 0, and declares the
plane as its ``attachment_surface_z``. No body is known here, so its thickness
stays the plane too.

A carrier device entry (format 1.6) becomes a component of its own beside the
dies, at the ``at`` and ``rotation`` the file states, with every parameter
filled, each of its terminals on the metal the technology package gives it, and
the package's revision on the carrier's technology. The package is the caller's
to give, as :func:`~.checked.read_package_devices` read it.

A refusal of this package is a :class:`SourceError` carrying the file and the
line; an error the resolver raises passes through untranslated, so the flow
keeps its own refusals. The source's notes (tier 1, never refusing) come back on
:class:`Extras` with what else the flow takes from the file and the model has
no field for.

The carrier is the host's to read. A resolver with ``carrier(id)`` answers for
every carrier id, IntM4TM2 included, with a :class:`CarrierRecord` (the
technology record and the attach plane, read from the carrier's technology
package) or ``None``, and ``None`` refuses the carrier
(``carrier_unsupported_technology``, its message led by
``CARRIER_UNSUPPORTED_TECHNOLOGY``, the id packaging-flow and the plugin refuse
the same carrier with). A resolver without ``carrier`` keeps the one carrier
this package models itself, IntM4TM2, on ``plane()``, and refuses any other
the same way: its host reads IntM4TM2's files downstream, so another carrier
would elaborate to a System that looks valid.

A source that leaves its placement open (format 1.3) never elaborates through
:func:`elaborate_source`. :func:`elaborate_provisional` elaborates it for one
reader, interposer-pnr's ``place``, which decides the dies from their sizes,
pins and links: each die with no ``at`` sits at a provisional position (in one
row, file order, rotation 0, above every die the file places, edge to edge), and
an unsized carrier is sized to the far corner of those boxes. A kept die whose
box leaves the first quadrant is refused: move it to non-negative coordinates
or size the carrier.
On a carrier whose size the file states the row stays inside it: it runs from
the origin when there is no room above, and a die that would leave past the
east edge is drawn back to it, over other dies if need be, since place seeds
every unplaced die again; a die that fits that carrier only turned sits at
rotation 90, and one that fits it neither way is refused (``carrier_too_small``). The ports in ``unplaced.pins`` are on no net (a rail
there keeps its net between the dies). External pads are written only on a
carrier whose size the file states, since a pad's position follows from that
size. The document carries the format's own intermediate marker, ``_metadata:
{finalize_required: true, finalizer: "packaging-flow place"}``: every reader
refuses it unless the caller allows intermediate files, and the finalizer names
the verb that turns it into a placed design, so nothing mistakes it for one.
:attr:`Extras.provisional` names the dies at provisional positions; the others
are where the file puts them.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from typing import (Any, Dict, List, NamedTuple, Optional, Protocol, Sequence, Tuple,
                    Union)

from ..builder import SystemBuilder
from ..elaborate import elaborate
from ..errors import SystemSpecError
from ..model import (
    Die,
    Dimensions,
    InterconnectMethod,
    InterfaceDefinition,
    Interposer,
    InterposerIoPad,
    INTM4TM2,
    PlacedDevice,
    Port,
    Position,
    Role,
    System,
    Technology,
)
from .document import Finding, Source, SourceError, read_source, ref_text
from .macros import refuse_entries
from .rail_requirement import RequiredRail
from .geometry import _grid_extent, die_box, turned
from .plan import NO_DIES, Plan, PlannedTie, plan
from .plan_entries import PACKAGE_NO_REVISION, PackageDevices, unplaced_entries
from .scalars import number, quantized
from .unplaced import PLACE

#: The ``_metadata`` of a provisional elaboration: the format's intermediate
#: marker, naming the verb that places it.
PROVISIONAL_METADATA = {"finalize_required": True, "finalizer": PLACE}
#: The code of a carrier the resolver does not read (the module docstring).
CARRIER_UNSUPPORTED = "carrier_unsupported_technology"


class CarrierRecord(NamedTuple):
    """What a resolver's ``carrier(id)`` answers for a carrier it reads."""

    technology: Technology
    #: The attach surface the dies mount on, in um.
    plane: Decimal


class Resolver(Protocol):
    """What a source needs from the host it is elaborated on."""

    def technology(self, id: str) -> Technology:
        """The record of technology ``id``."""

    def method(self, id: str, registry: Optional[Path]
               ) -> Tuple[InterconnectMethod, Decimal]:
        """Method ``id`` and its connection stack height in um, from ``registry``
        (absolute, already held to the path rule) or the host's own when None."""

    def plane(self) -> Decimal:
        """The attach surface the dies mount on, in um: IntM4TM2's, asked only
        of a resolver without ``carrier``.

        A resolver may also have ``carrier(id) -> Optional[CarrierRecord]``,
        left out of this protocol so a resolver without it still satisfies
        it; with it, every carrier is read through it (the module docstring)."""

    def io_pads(self, profile: Union[str, Path], body: Tuple[float, float],
                edges: Sequence[Tuple[str, Sequence[str]]]) -> Tuple[InterposerIoPad, ...]:
        """The external pad row: ``profile`` is a shipped name, or an absolute
        Path for a ``.json`` the file names; ``body`` is the carrier's width and
        height; ``edges`` is (north|south|west|east, the net of each pad) in
        file order."""


@dataclass(frozen=True)
class Extras:
    """What the flow takes from the source beside the System."""

    interposer_adapter: Optional[str]
    io_profile: Optional[str]
    dies: Tuple[Tuple[str, Path], ...]  # (instance, die folder), in file order
    flow: Optional[Dict[str, Any]]  # flow.packaging_flow, parsed
    fill_keepout: Optional[Dict[str, float]]  # layer -> halo um
    notes: Tuple[str, ...]  # rendered "file:line: note: ...", in line order
    #: The dies a provisional elaboration put at a provisional position, in
    #: file order; empty for every other elaboration.
    provisional: Tuple[str, ...] = ()
    #: (instance, admission file) of each die whose row names one (format
    #: 1.4), in file order; what the admission allows is the flow's to decide.
    admissions: Tuple[Tuple[str, Path], ...] = ()
    #: Each rail that states a routing requirement (format 1.5), in file order;
    #: the width a current needs is the router's to compute.
    rail_requirements: Tuple[RequiredRail, ...] = ()
    #: On a provisional elaboration, what the placer is not told that bears on
    #: where a die goes, as sentences for a person.
    unseen_by_place: Tuple[str, ...] = ()


def _profile(source: Source) -> Union[str, Path]:
    profile = source.external.profile
    if profile.endswith(".json"):
        return source.folder / profile
    return profile


def _num(value) -> float:
    return float(value)


def _carrier(source: Source, resolver: Resolver) -> CarrierRecord:
    """The record of the source's carrier, read as the module docstring says."""
    technology = source.carrier.technology
    read = getattr(resolver, "carrier", None)
    if read is not None:
        record = read(technology)
    elif technology == INTM4TM2.id:
        record = CarrierRecord(resolver.technology(technology), resolver.plane())
    else:
        record = None
    if record is None:
        raise SourceError(source.path, [Finding(
            source.carrier.line, f"CARRIER_UNSUPPORTED_TECHNOLOGY: carrier: technology is "
                                 f"{technology!r}; IntM4TM2 ({INTM4TM2.id!r}) is the only "
                                 f"carrier modelled until carriers are read from their "
                                 f"technology package", tier=1, code=CARRIER_UNSUPPORTED)])
    return record


def build(source: Source, topology: Plan, resolver: Resolver) -> System:
    """The System of a source whose plan has no refusal (or, for a blank sheet's
    base, none but unaccounted ports, which are then on no net). A plan lets an
    entry with no ``at`` pass, so one is refused here."""
    unplaced = unplaced_entries(source)
    if unplaced:
        raise SourceError(source.path, unplaced)
    data = source.data
    assembly = data.get("assembly") or {}
    carrier = source.carrier
    record = _carrier(source, resolver)
    width, height = (_num(v) for v in carrier.size)
    plane = record.plane
    io_pads: Tuple[InterposerIoPad, ...] = ()
    if source.external is not None:
        io_pads = tuple(resolver.io_pads(_profile(source), (width, height), topology.edges))
    interposer = Interposer(
        technology=carrier.technology, top_cell=carrier.top_cell,
        dimensions=Dimensions(width, height, float(plane)),
        position=Position(width / 2.0, height / 2.0), io_pads=io_pads,
        attachment_surface_z=float(plane))
    builder = SystemBuilder(str(assembly.get("name", "")), interposer,
                            description=str(assembly.get("description", "") or ""))

    technology = record.technology
    if topology.macros:
        technology = replace(technology, package_revision=topology.package.revision)
    builder.add_technology(technology)
    tech_ids: List[str] = [carrier.technology]
    for die in source.dies:
        technology = topology.folders[die.id].technology
        if technology not in tech_ids:
            tech_ids.append(technology)
            builder.add_technology(resolver.technology(technology))

    registry = source.folder / source.registry if source.registry else None
    stacks: Dict[str, Decimal] = {}
    for die in source.dies:
        if die.method not in stacks:
            method, stack = resolver.method(die.method, registry)
            builder.add_method(method)
            stacks[die.method] = Decimal(stack)

    ports: Dict[str, List[Port]] = {end.id: [] for end in (*source.dies, *topology.macros)}
    for link in topology.links:
        definition = InterfaceDefinition(
            f"{link.a.instance}.{link.a.port}-{link.b.instance}.{link.b.port}",
            lane_count=len(link.a_pads))
        ports[link.a.instance].append(Port(link.a.port, definition, Role.MANAGER, link.a_pads))
        ports[link.b.instance].append(Port(link.b.port, definition, Role.SUBORDINATE, link.b_pads))

    for die in source.dies:
        folder = topology.folders[die.id]
        thickness = float(die.thickness) if die.thickness is not None else 0.0
        blueprint = Die(
            name=folder.name, technology=folder.technology, top_cell=folder.top_cell,
            dimensions=Dimensions(folder.width, folder.height, thickness),
            pins=folder.pins, ports=tuple(ports[die.id]), connection=die.method,
            pins_source=str(folder.inventory))
        z = float(plane + stacks[die.method])
        builder.add_die(blueprint, die.id, Position(_num(die.at[0]), _num(die.at[1]), z),
                        rotation_z=float(die.rotation))
    for entry in topology.macros:
        builder.add_device(PlacedDevice(
            id=entry.id, device=entry.device, params=entry.params,
            terminals=topology.terminals[entry.id],
            position=Position(_num(entry.at[0]), _num(entry.at[1])),
            rotation_z=float(entry.rotation), ports=tuple(ports[entry.id])))

    for link in topology.links:
        builder.connect((link.a.instance, link.a.port), (link.b.instance, link.b.port),
                        net_prefix=link.net)
    for tie in topology.ties:
        builder.tie(tie.instance, tie.pad, tie.net, net_class=tie.net_class)
    for supply in topology.supplies:
        builder.supply(supply.net, supply.endpoints, net_class=supply.net_class)
    return builder.build()


def elaborate_source(path: Union[str, Path], resolver: Resolver, *,
                     sheet_base: bool = False, devices: Optional[PackageDevices] = None
                     ) -> Tuple[System, Extras]:
    """Read, check (tiers 0 and 1) and elaborate the source at ``path``.

    ``sheet_base`` is for the base of a blank system sheet only: a file whose
    one refusal is that die ports are unaccounted elaborates, with those ports
    on no net, since the sheet drawn against it is what accounts for them. Every
    other caller leaves it off, and such a file is refused as tier 1 refuses it.
    A source that leaves its placement open (format 1.3) is refused whatever
    ``sheet_base`` says, one finding per unplaced thing, each naming the fix:
    a run never places by itself.

    ``devices`` is the technology package's ``carrier_devices``, as
    :func:`~.checked.read_package_devices` returned it. A source with carrier
    device entries (format 1.6) is refused without it, with an entry that states
    no ``at``, and with a package that states no revision for the design to
    record. The base of a blank sheet takes no such source, devices or not: the
    sheet draws no entry.
    """
    source = read_source(path)
    if sheet_base:
        refuse_entries(source, "elaborate")
    topology = plan(source, devices=devices)
    refusals = topology.sheet_base_refusals if sheet_base else topology.refusals
    refusals = with_entry_refusals(source, topology, refusals, devices)
    if refusals:
        raise SourceError(source.path, refusals)
    return _built(source, topology, resolver), _extras(source, topology, devices)


def with_entry_refusals(source: Source, topology: Plan, refusals: Sequence[Finding],
                        devices: Optional[PackageDevices]) -> Sequence[Finding]:
    """``refusals`` and what a design with ``source``'s entries needs beside
    them: a position for each entry, and the revision of their package. With no
    ``devices`` the missing package is the one refusal of the entries."""
    if not source.macros or devices is None:
        return refusals
    out = [*refusals, *unplaced_entries(source)]
    if topology.package is not None and topology.package.revision is None:
        out.append(Finding(0, topology.package.refusal(PACKAGE_NO_REVISION), tier=1, code="package_no_revision"))
    return sorted(out, key=lambda f: f.line)


def _built(source: Source, topology: Plan, resolver: Resolver) -> System:
    try:
        return build(source, topology, resolver)
    except SourceError:
        raise
    except SystemSpecError as exc:
        # The model's own refusal, after every file rule passed: name the file,
        # since the model knows no line.
        raise SourceError(source.path, [Finding(0, f"{type(exc).__name__}: {exc}", tier=1,
                                                code="model_refused")]) from exc


DEVICE_LINKS_UNSEEN = (
    "place chooses the positions of the dies without the connections that end at a carrier "
    "device: {links}. If a die is too far from its device, move the die or the device yourself.")


def _device_links(topology: Plan) -> Tuple[str, ...]:
    """The links from a die to a carrier device, said once. The placer pulls a
    die along its signal links only, so a rail or a tie that
    :func:`_without_entries` drops changes no position."""
    devices = topology.terminals
    links = [f"{ref_text(link.a)} to {ref_text(link.b)}" for link in topology.links
             if (link.a.instance in devices) != (link.b.instance in devices)]
    return (DEVICE_LINKS_UNSEEN.format(links=", ".join(links)),) if links else ()


def _extras(source: Source, topology: Plan, devices: Optional[PackageDevices],
            provisional: Tuple[str, ...] = ()) -> Extras:
    data = source.data
    flow = data.get("flow")
    of_package = () if devices is None else devices.notes
    return Extras(
        interposer_adapter=(data.get("interposer") or {}).get("adapter"),
        io_profile=source.external.profile if source.external else None,
        dies=tuple((d.id, source.folder / d.die) for d in source.dies),
        flow=flow.get("packaging_flow") if isinstance(flow, dict) else None,
        fill_keepout=dict(source.fill_keepout.halo_um) if source.fill_keepout else None,
        notes=tuple(f.render(source.path) for f in (*source.notes, *of_package, *topology.notes)),
        provisional=provisional,
        admissions=tuple((d.id, source.folder / d.admission) for d in source.dies
                         if d.admission is not None),
        rail_requirements=tuple(RequiredRail(r.name, *r.requirement, r.line)
                                for r in source.rails if r.requirement),
    )


# ----------------------------------------------------------------------
# The provisional elaboration
# ----------------------------------------------------------------------
def _turned(source: Source, sizes, stated) -> Dict[str, int]:
    """The rotation each unplaced die takes in the provisional row on a stated
    carrier: 0 when it fits as drawn, 90 when it fits only turned, since place
    turns every die anyway. A die that fits neither way is refused."""
    turns, larger = {}, []
    for die in source.dies:
        if die.id not in sizes:
            continue
        w, h = sizes[die.id]
        if w <= stated[0] and h <= stated[1]:
            turns[die.id] = 0
        elif h <= stated[0] and w <= stated[1]:
            turns[die.id] = 90
        else:
            larger.append(Finding(die.line, f"dies: {die.id} is {number(w)} x {number(h)} um, "
                                            f"larger than the {number(stated[0])} x "
                                            f"{number(stated[1])} um carrier the file states "
                                            f"either way it turns; state a larger size, or "
                                            f"drop size to let {PLACE} choose",
                                  tier=1, code="carrier_too_small"))
    if larger:
        raise SourceError(source.path, larger)
    return turns


def _kept_boxes(source: Source, topology: Plan):
    """Each kept die and its box. Width and height are on the nanometre grid
    before the box is taken, which is what the row is laid out on."""
    boxes = []
    for die in source.dies:
        if die.at is None:
            continue
        at = (quantized(die.at[0]), quantized(die.at[1]))
        boxes.append((die, die_box(_grid_extent(topology.folders[die.id]), at, die.rotation)))
    return boxes


def _lay_out(source: Source, topology: Plan):
    """The dies in one provisional row, their boxes, and which dies moved.

    Unplaced dies sit edge to edge, rotation 0 unless a stated carrier only
    holds one turned, above every die the file places. On a stated carrier the
    row runs from the origin when there is no room above, and a die that would
    leave past the east edge is drawn back to it."""
    kept = _kept_boxes(source, topology)
    boxes = [box for _, box in kept]
    sizes = {d.id: _grid_extent(topology.folders[d.id])
             for d in source.dies if d.at is None}
    x, top = Decimal(0), max((b[3] for b in boxes), default=Decimal(0))
    stated, turns = source.carrier.size, {}
    if stated is not None and sizes:
        stated = (quantized(stated[0]), quantized(stated[1]))
        turns = _turned(source, sizes, stated)
        if top + max(turned(wh, turns[i])[1] for i, wh in sizes.items()) > stated[1]:
            top = Decimal(0)    # no room above: the row runs from the origin
    dies, moved = [], []
    for die in source.dies:
        if die.at is None:
            rotation = turns.get(die.id, 0)
            w, h = turned(sizes[die.id], rotation)
            bx = x if stated is None else min(x, stated[0] - w)
            center = (bx + w / 2, top + h / 2)
            die = replace(die, at=(float(center[0]), float(center[1])), rotation=rotation)
            boxes.append(die_box(sizes[die.id], center, rotation))
            moved.append(die.id)
            x += w
        dies.append(die)
    return dies, boxes, kept, tuple(moved)


def _size_carrier(source: Source, boxes, kept):
    """The carrier and the external block after the row is laid out.

    A stated size stays. An unsized carrier takes the far corner of the boxes,
    and a kept die whose box leaves the first quadrant is refused: the size
    ``(max x, max y)`` would not cover it, and place would then legalize the
    free dies against a position the carrier does not hold."""
    if source.carrier.size is not None:
        return source.carrier, source.external
    outside = []
    for die, box in kept:
        if box[0] < 0 or box[1] < 0:
            outside.append(Finding(
                die.line,
                f"dies: {die.id} lies outside the first quadrant of an unsized carrier; "
                f"move it to non-negative coordinates or size the carrier",
                tier=1, code="kept_outside"))
    if outside:
        raise SourceError(source.path, outside)
    size = (float(max(b[2] for b in boxes)), float(max(b[3] for b in boxes)))
    return replace(source.carrier, size=size), None


def _drop_unplaced_ties(source: Source, topology: Plan, placed: Source) -> Plan:
    """``topology`` on ``placed``, with the ports in ``unplaced.pins`` on no net.
    A rail named there keeps its net between the dies."""
    held = set()
    for entry in (source.unplaced.pins if source.unplaced else ()):
        if not isinstance(entry, str):
            pads = topology.folders[entry.instance].port(entry.port).pads
            held.update((entry.instance, pad) for pad in pads)
    ties = tuple(t for t in topology.ties if (t.instance, t.pad) not in held)
    return replace(topology, source=placed, ties=ties)


def _without_entries(topology: Plan) -> Plan:
    """``topology`` with no carrier entry and no link, tie or supply end at
    one: what the placer, which knows no entry, is handed. Every field that
    names an instance is filtered here, so a field added to :class:`Plan` that
    does must be too. A rail left with one pad is a tie, as :func:`.plan.plan`
    makes one, and a rail left with none is gone."""
    entries = {entry.id for entry in topology.macros}
    if not entries:
        return topology
    ties = [tie for tie in topology.ties if tie.instance not in entries]
    supplies = []
    for supply in topology.supplies:
        ends = tuple(end for end in supply.endpoints if end[0] not in entries)
        if len(ends) == 1:
            ((instance, pad),) = ends
            port = next(p.name for p in topology.folders[instance].ports if pad in p.pads)
            ties.append(PlannedTie(instance, pad, supply.net, supply.net_class, supply.line, port,
                                   supply.origin, item=supply.item))
        elif ends:
            supplies.append(replace(supply, endpoints=ends))
    return replace(
        topology, macros=(), terminals={}, package=None,
        links=tuple(link for link in topology.links
                    if link.a.instance not in entries and link.b.instance not in entries),
        ties=tuple(ties), supplies=tuple(supplies))


def _placed(source: Source, topology: Plan) -> Tuple[Source, Tuple[str, ...]]:
    """``source`` with its dies and carrier where the provisional row puts them
    (the module docstring), and the dies it moved. No dies at all is refused."""
    if not source.dies:
        raise SourceError(source.path, [replace(f, note=False) for f in topology.notes
                                        if f.code == NO_DIES])
    dies, boxes, kept, moved = _lay_out(source, topology)
    carrier, external = _size_carrier(source, boxes, kept)
    return replace(source, dies=tuple(dies), carrier=carrier, external=external,
                   unplaced=None), moved


def laid_out(source: Source, topology: Plan) -> Tuple[Source, Plan]:
    """A source that may leave its placement open, and its plan, for a reader
    of its nets: a placed source as it stands, an unplaced one with its dies
    and carrier where :func:`elaborate_provisional` puts them. ``topology`` is
    the source's plan read with ``unplaced=True``. A layout the source cannot
    hold is its :class:`SourceError`; the result is built with :func:`build`.

    Unlike that elaboration, every net stays, the ports in ``unplaced.pins``
    included: a reader of nets, such as a sheet lifted onto the file, holds
    them as the file binds them, and positions are not its to read."""
    placed, _ = _placed(source, topology)
    return placed, replace(topology, source=placed)


def elaborate_provisional(path: Union[str, Path], resolver: Resolver,
                          devices: Optional[PackageDevices] = None
                          ) -> Tuple[Dict[str, Any], Extras]:
    """The ``.chiplet`` mapping of the source at ``path`` elaborated
    provisionally, for interposer-pnr's ``place`` (the module docstring), with
    :data:`PROVISIONAL_METADATA` as its ``_metadata``, and the Extras naming
    the dies at provisional positions.

    The source is read as tier 1 reads an unplaced one: what it leaves to
    placement is a note, and any other finding refuses, as do no dies at all.
    A placed source elaborates the same way, with no die provisional, so a
    re-placement reads it too.

    Carrier device entries (format 1.6) are checked against ``devices``, the
    package's ``carrier_devices`` as :func:`~.checked.read_package_devices`
    returned them (any other mapping is a TypeError for a file with entries),
    and are never placed: an entry with no ``at`` is refused, and the placer is
    handed no entry and no tie that ends at one, since it cannot see an entry
    until its cell is drawn. :attr:`Extras.unseen_by_place` says which links of a
    die it was not told of.
    """
    source = read_source(path)
    topology = plan(source, unplaced=True, devices=devices)
    refusals = sorted([*topology.refusals, *unplaced_entries(source)], key=lambda f: f.line)
    if not source.dies:
        refusals += [replace(f, note=False) for f in topology.notes if f.code == NO_DIES]
    if refusals:
        raise SourceError(source.path, refusals)
    placed, moved = _placed(source, topology)
    provisional = _without_entries(_drop_unplaced_ties(source, topology, placed))
    document = elaborate(_built(placed, provisional, resolver))
    document = {"format_version": document.pop("format_version"),
                "_metadata": dict(PROVISIONAL_METADATA), **document}
    return document, replace(_extras(source, topology, devices, moved),
                             unseen_by_place=_device_links(topology))
