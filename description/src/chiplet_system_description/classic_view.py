# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The classic view of a project file: the classic sheet it reads back from.

:mod:`.classic_import` reads a classic sheet into its project file;
:func:`classic_view` is its inverse. It reads the project file alone, never
the elaborated copy, and returns the sheet that file reads back from, with
nothing on it the file does not state. A drawing tool draws the view; the
same file read back from the untouched drawing gives no edit. The layout,
``classic/1``::

    {"view": "classic/1", "body_form": "1.4", "body": {...},
     "bare": [[ref, terminal], ...], "stamp": "sheet-digest/1:<hex>"}

- ``body`` is a connectivity form 1.4 body, or 1.5 when the file has a carrier
  device, as ``body_form`` says: ``symbols``, ``nets``, ``rails``
  and ``open``, as :mod:`.connectivity` gives them meaning. It sits under one
  key and the view has no ``format``, so no form reader takes a view.
- A die is a symbol whose ``ref`` and ``instance_id`` are its id, ``part``
  ``{chiplet_dies, <top cell>}``, ``fields`` ``Die`` (the file's ``die:``
  text), ``Method`` and ``Thickness_um`` (as the system holds it,
  :func:`.source.scalars.exact`, or ``""`` where the file leaves it open), and
  ``pins`` every terminal of its folder. Then each carrier device in file
  order: ``part`` ``{carrier_devices, <device>}``, ``device``, ``params`` with
  every parameter of its package row, the default where the file states none,
  and ``pins`` its terminals, all of them ``bare``. Then one ``EXT_PAD`` per external
  entry, ``J1``, ``J2``, ... in the edge order (north, south, west, east),
  then ``unplaced.pins``, each row as the file writes it, its ``Edge`` the row
  (``""`` when unplaced).
- A lane's net is named as the planner names it, so a bus or a range comes out
  lane by lane; a rail's net is the rail's name, with its ``EXT_PAD`` when it
  leaves the carrier; an external port's net is
  :func:`.source.plan.external_net`, with its ``EXT_PAD``. ``rails`` carry
  ``volts`` as the system holds them, null for a rail that states none.
- ``open`` is every pin of each port the file states open; ``bare`` every pin
  of each port the file states in no block (the planner's unaccounted ports),
  left unwired on the sheet.
- ``stamp`` is the file's :func:`.source.sheet_digest.sheet_digest`, from the
  same read.

A file that does not read as a source, a die folder that does not read and a
planner refusal (other than a port the file leaves unaccounted, which is
``bare``) are refused with their own words. So is a die folder the classic
import refuses (its contract and inventory disagree, or a port's pads share
one name where the sheet would draw them on two nets or flag them open),
with the import's words. The rest are the view's own, each a file whose
sheet would not read back: an ``alone`` port, which a classic sheet cannot
draw; a thickness of 0; a rail name a classic sheet cannot carry; and an
external entry whose net name a link, a rail or another external entry
already holds; and a file that wires a carrier device, which a sheet cannot
show (code ``device_wired``, before anything else in the file is judged). A pad
designator a die or a device already holds as its id is skipped.
"""
from __future__ import annotations

from itertools import count
from pathlib import Path
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Sequence, Union

from ._vendor.chiplet_format_io.sheet_names import SHEET_NAME_WORDS, is_sheet_name
from ._vendor.chiplet_format_io.die_contract import DieContractError
from .classic_devices import DEVICE_WIRED, wired_terminals
from .classic_import import PadsDiffer, _agree
from .connectivity import EXT_PAD, is_name
from .errors import SystemSpecError
from .model import PortRef
from .source.document import EDGES, Source, SourceError, check_text, ref_text
from .source.inventory import DieFolder
from .source.plan import Plan, PlanRefused, external_net, link_net, plan
from .source.plan_entries import PackageDevices
from .source.scalars import exact
from .source.sheet_digest import sheet_digest

#: The layout's name; a change to the meaning of any key is ``classic/2``.
VIEW = "classic/1"
#: The connectivity form version the body follows: the lowest minor a keyless
#: classic symbol, which carries ``instance_id``, needs.
BODY_FORM = "1.4"
#: The one the body of a file with carrier devices follows.
DEVICE_BODY_FORM = "1.5"
DIE_LIBRARY = "chiplet_dies"
DEVICE_LIBRARY = "carrier_devices"
SYSTEM_LIBRARY = "chiplet_system"

Pin = List[str]


class ClassicViewRefused(SystemSpecError):
    """A project file a classic sheet cannot draw. ``code`` names the kind of
    refusal where a caller tells it from the others, else None; the message has
    one line for each thing refused."""

    def __init__(self, message: str, code: Optional[str] = None) -> None:
        self.code = code
        super().__init__(message)


class _Pad(NamedTuple):
    """One external entry as the view draws it."""

    ref: str                        # J1, J2, ...
    entry: Union[PortRef, str]      # a die port, or a rail's name
    edge: str                       # the row, "" when unplaced


def classic_view(source_path: Union[str, Path],
                 devices: Optional[PackageDevices] = None) -> Dict[str, Any]:
    """The classic view of the project file at ``source_path``, or
    :class:`~.source.document.SourceError` (it does not read as a source),
    :class:`~.source.plan.PlanRefused` or :class:`ClassicViewRefused`.
    ``devices`` is the carrier devices of the file's technology package
    (:func:`~.source.checked.read_package_devices`), without which a file that
    has a device is refused; a value the package's own check would refuse is
    drawn as it is, since the sheet is where a person corrects it. The view has no
    place for ``devices.notes``; the caller, who read the package, says them."""
    path = Path(source_path)
    source, findings = check_text(path.read_text(encoding="utf-8"), path)
    wired = wired_terminals(source, path.name) if source is not None else []
    if wired:
        raise ClassicViewRefused("\n".join(r["message"] for r in wired), DEVICE_WIRED)
    if source is None or findings:
        raise SourceError(path, findings)
    _refuse_alone(path.name, source)
    topology = plan(source, unplaced=True, devices=devices)
    folders = topology.folders
    left = _unaccounted(source, topology)
    refusals = topology.refusals_leaving({ref_text(r) for r in left})
    if refusals:
        raise PlanRefused(source.path, refusals)
    _refuse_unreadable(path.name, source, folders)
    pads = _pads(source)
    drawn = _device_symbols(topology)
    return {"view": VIEW, "body_form": DEVICE_BODY_FORM if drawn else BODY_FORM,
            "body": {"symbols": _die_symbols(source, folders) + drawn + _pad_symbols(pads),
                     "nets": _nets(path.name, source, topology, pads),
                     "rails": [{"name": rail.name, "class": rail.net_class,
                                "volts": None if rail.volts is None else exact(rail.volts)}
                               for rail in source.rails],
                     "open": [pin for item in source.open for ref in item.refs
                              for pin in _pins(folders, ref)]},
            "bare": ([pin for ref in left for pin in _pins(folders, ref)]
                     + [[sym["ref"], pin] for sym in drawn for pin in sym["pins"]]),
            "stamp": sheet_digest(source)}


def _refuse_alone(name: str, source: Source) -> None:
    alone = [r for item in source.alone for r in item.refs]
    if not alone:
        return
    refs = ", ".join(ref_text(r) for r in alone)
    raise ClassicViewRefused(
        f"{name}: the alone block lists 1 port: {refs}. A classic sheet cannot draw an "
        "alone port, so a sheet drawn from this file would lose it. Move it to open or to "
        "an external entry first."
        if len(alone) == 1 else
        f"{name}: the alone block lists {len(alone)} ports: {refs}. A classic sheet cannot "
        "draw an alone port, so a sheet drawn from this file would lose them. Move each one "
        "to open or to an external entry first.")


def _refuse_unreadable(name: str, source: Source, folders: Mapping[str, DieFolder]) -> None:
    """What the classic import would refuse on a sheet drawn from this file,
    in the import's words where it has them."""
    for die in source.dies:
        try:
            _agree(folders[die.id])
        except (PadsDiffer, DieContractError) as exc:
            raise ClassicViewRefused(f"{name}: {exc}") from exc
        if die.thickness is not None and die.thickness == 0:
            raise ClassicViewRefused(
                f"{name}: die {die.id} states thickness 0, and a classic sheet reads only a "
                "thickness above 0, so a sheet drawn from this file would not read back. Write "
                "a thickness above 0, or leave it open.")
    for rail in source.rails:
        if not is_name(rail.name) or "." in rail.name:
            raise ClassicViewRefused(
                f"{name}: on a classic sheet the rail {rail.name} cannot be written as a rail "
                "name, so a sheet drawn from this file would not read back. Rename the rail "
                "using only letters, digits, _, + and -.")
    for item in source.open:
        for ref in item.refs:
            pads = folders[ref.instance].port(ref.port).pads
            if len(set(pads)) != len(pads):
                raise ClassicViewRefused(
                    f"{name}: {ref_text(ref)} is left open and its pads share one name; "
                    "connect it or tie it to a rail")


def _unaccounted(source: Source, topology: Plan) -> List[PortRef]:
    """Each die port no block of the file names, dies in file order, ports in
    inventory order."""
    return [PortRef(die.id, port.name) for die in source.dies
            for port in topology.folders[die.id].ports
            if (die.id, port.name) not in topology.accounted]


def _pins(folders: Mapping[str, DieFolder], ref: PortRef) -> List[Pin]:
    """Every pin of ``ref``, in pad order, each once."""
    pads = folders[ref.instance].port(ref.port).pads
    return [[ref.instance, pad] for pad in dict.fromkeys(pads)]


def _pads(source: Source) -> List[_Pad]:
    """Each external entry, designated J1, J2, ... in the view's order,
    skipping a designator a die or a carrier device holds as its id."""
    rows = {edge.edge: edge.entries for edge in (source.external.edges
                                                 if source.external else ())}
    entries = [(entry, row) for row in EDGES for entry in rows.get(row, ())]
    entries += [(entry, "") for entry in (source.unplaced.pins if source.unplaced else ())]
    held = {item.id for item in (*source.dies, *source.macros)}
    free = (ref for ref in (f"J{n}" for n in count(1)) if ref not in held)
    return [_Pad(next(free), entry, edge) for entry, edge in entries]


def _die_symbols(source: Source, folders: Mapping[str, DieFolder]) -> List[Dict[str, Any]]:
    symbols = []
    for die in source.dies:
        folder = folders[die.id]
        thickness = "" if die.thickness is None else exact(die.thickness)
        symbols.append({
            "ref": die.id, "instance_id": die.id,
            "part": {"lib": DIE_LIBRARY, "name": folder.top_cell},
            "fields": {"Die": die.die, "Method": die.method, "Thickness_um": thickness},
            "pins": sorted({pin.name for pin in folder.pins})})
    return symbols


def _device_symbols(topology: Plan) -> List[Dict[str, Any]]:
    return [{"ref": entry.id, "instance_id": entry.id,
             "part": {"lib": DEVICE_LIBRARY, "name": entry.device},
             "device": entry.device,
             "params": {name: exact(value) for name, value in entry.params.items()},
             "value": entry.device, "fields": {},
             "pins": sorted(topology.terminals[entry.id])} for entry in topology.macros]


def _pad_symbols(pads: Sequence[_Pad]) -> List[Dict[str, Any]]:
    return [{"ref": pad.ref, "instance_id": pad.ref,
             "part": {"lib": SYSTEM_LIBRARY, "name": EXT_PAD},
             "fields": {"Edge": pad.edge}, "pins": ["1"]} for pad in pads]


def _nets(name: str, source: Source, topology: Plan,
          pads: Sequence[_Pad]) -> List[Dict[str, Any]]:
    """The lanes, then the external die ports, then the rails."""
    folders = topology.folders
    lanes, owner = [], {}
    buses = {bus.line: bus for bus in source.buses}
    for link in topology.links:
        if not is_sheet_name(link.net):
            raise ClassicViewRefused(_unwritable(name, source, link, buses.get(link.line)))
        width = len(link.a_pads)
        for i, (a, b) in enumerate(zip(link.a_pads, link.b_pads)):
            net = link_net(link.net, width, i)
            for end, pad in ((link.a, a), (link.b, b)):
                held = owner.setdefault((end.instance, pad), net)
                if held != net:
                    raise ClassicViewRefused(
                        f"{name}: {ref_text(end)} is on net {held} and on net {net}")
            lanes.append(_net(net, [[link.a.instance, a], [link.b.instance, b]]))
    rails = {rail.name: _net(rail.name, [pin for ref in rail.ports
                                         for pin in _pins(folders, ref)])
             for rail in source.rails}
    holder = {net["name"]: "link" for net in lanes}
    holder.update(dict.fromkeys(rails, "rail"))
    external = []
    for pad in pads:
        if isinstance(pad.entry, str):
            rails[pad.entry]["endpoints"].append([pad.ref, "1"])
            continue
        net = external_net(pad.entry)
        if not is_sheet_name(net):
            raise ClassicViewRefused(_port_unwritable(name, source, pad.entry))
        entry = ref_text(pad.entry)
        if net in holder:
            raise ClassicViewRefused(_taken(name, entry, net, holder[net]))
        holder[net] = entry
        external.append(_net(net, _pins(folders, pad.entry) + [[pad.ref, "1"]]))
    return lanes + external + list(rails.values())


def _net(name: str, endpoints: List[Pin]) -> Dict[str, Any]:
    return {"name": name, "auto_named": False, "endpoints": endpoints}


def _unwritable(name: str, source: Source, link, bus) -> str:
    """The refusal for a lane net no sheet label can carry: the link's or
    the bus's words, or the die folder's when the port's own name is the
    cause and nothing in the file can fix it."""
    rule = f"a {SHEET_NAME_WORDS}"
    if bus is None:
        return (f"{name}: on a classic sheet the link's net {link.net} cannot be written as a "
                "net name, so a sheet drawn from this file would not read back. Give the link "
                f"a net name that is {rule}.")
    if not is_sheet_name(link.a.port):
        return _port_unwritable(name, source, link.a)
    return (f"{name}: on a classic sheet the bus on {bus.ends[0]} and {bus.ends[1]} draws port "
            f"{link.a.port} on a net named {link.net}, which cannot be written as a net name, "
            "so a sheet drawn from this file would not read back. Change the bus's net_prefix "
            f"or net_suffix so the net is {rule}.")


def _port_unwritable(name: str, source: Source, ref: PortRef) -> str:
    folder = next(die.die for die in source.dies if die.id == ref.instance)
    return (f"{name}: on a classic sheet die {ref.instance}'s port {ref.port}, from {folder}, "
            "cannot be written in a net name, so a sheet drawn from this file would not read "
            "back. The port's name comes from the die folder; change it there to a plain "
            "[A-Za-z0-9_.+-] name.")


def _taken(name: str, entry: str, net: str, holder: str) -> str:
    """The refusal for external entry ``entry``'s net ``net``, which
    ``holder`` already holds: "link", "rail", or another entry, each entry
    as the file writes it."""
    start = (f"{name}: on a classic sheet the external entry {entry} is drawn on a net named "
             f"{net}, and ")
    if holder == "link":
        return start + "a link's net already has that name. Give the link another net name."
    if holder == "rail":
        return start + "a rail already has that name. Rename the rail."
    return (f"{name}: on a classic sheet the external entries {holder} and {entry} are both "
            f"drawn on a net named {net}. Change the id of one of the two dies.")


__all__ = ["BODY_FORM", "VIEW", "ClassicViewRefused", "classic_view"]
