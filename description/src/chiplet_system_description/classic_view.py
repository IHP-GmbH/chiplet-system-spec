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

- ``body`` is a connectivity form 1.4 body: ``symbols``, ``nets``, ``rails``
  and ``open``, as :mod:`.connectivity` gives them meaning. It sits under one
  key and the view has no ``format``, so no form reader takes a view.
- A die is a symbol whose ``ref`` and ``instance_id`` are its id, ``part``
  ``{chiplet_dies, <top cell>}``, ``fields`` ``Die`` (the file's ``die:``
  text), ``Method`` and ``Thickness_um`` (as the system holds it,
  :func:`.source.scalars.exact`, or ``""`` where the file leaves it open), and
  ``pins`` every terminal of its folder. Then one ``EXT_PAD`` per external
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
``bare``) are refused with their own words. Two are the view's own: an
``alone`` port, which a classic sheet cannot draw, and an external entry
whose net name a link or a rail already holds.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Mapping, NamedTuple, Sequence, Union

from .connectivity import EXT_PAD
from .errors import SystemSpecError
from .model import PortRef
from .source.document import EDGES, Source, SourceError, check_text, ref_text
from .source.inventory import DieFolder
from .source.plan import Plan, PlanRefused, external_net, link_net, plan
from .source.scalars import exact
from .source.sheet_digest import sheet_digest

#: The layout's name; a change to the meaning of any key is ``classic/2``.
VIEW = "classic/1"
#: The connectivity form version the body follows: the lowest minor a keyless
#: classic symbol, which carries ``instance_id``, needs.
BODY_FORM = "1.4"
DIE_LIBRARY = "chiplet_dies"
SYSTEM_LIBRARY = "chiplet_system"

Pin = List[str]


class ClassicViewRefused(SystemSpecError):
    """A project file a classic sheet cannot draw."""


class _Pad(NamedTuple):
    """One external entry as the view draws it."""

    ref: str                        # J1, J2, ...
    entry: Union[PortRef, str]      # a die port, or a rail's name
    edge: str                       # the row, "" when unplaced


def classic_view(source_path: Union[str, Path]) -> Dict[str, Any]:
    """The classic view of the project file at ``source_path``, or
    :class:`~.source.document.SourceError` (it does not read as a source),
    :class:`~.source.plan.PlanRefused` or :class:`ClassicViewRefused`."""
    path = Path(source_path)
    source, findings = check_text(path.read_text(encoding="utf-8"), path)
    if source is None or findings:
        raise SourceError(path, findings)
    _refuse_alone(path.name, source)
    topology = plan(source, unplaced=True)
    folders = topology.folders
    left = _unaccounted(source, topology)
    refusals = topology.refusals_leaving({ref_text(r) for r in left})
    if refusals:
        raise PlanRefused(source.path, refusals)
    pads = _pads(source)
    return {"view": VIEW, "body_form": BODY_FORM,
            "body": {"symbols": _die_symbols(source, folders) + _pad_symbols(pads),
                     "nets": _nets(path.name, source, topology, pads),
                     "rails": [{"name": rail.name, "class": rail.net_class,
                                "volts": None if rail.volts is None else exact(rail.volts)}
                               for rail in source.rails],
                     "open": [pin for item in source.open for ref in item.refs
                              for pin in _pins(folders, ref)]},
            "bare": [pin for ref in left for pin in _pins(folders, ref)],
            "stamp": sheet_digest(source)}


def _refuse_alone(name: str, source: Source) -> None:
    alone = [r for item in source.alone for r in item.refs]
    if not alone:
        return
    refs = ", ".join(ref_text(r) for r in alone)
    raise ClassicViewRefused(
        f"{name}: the alone block lists 1 port: {refs}. A classic sheet cannot draw an "
        "alone port, so a sheet drawn from this file would lose it. Move it to open or to "
        "an external entry, or draw this file on a blank sheet, which keeps it."
        if len(alone) == 1 else
        f"{name}: the alone block lists {len(alone)} ports: {refs}. A classic sheet cannot "
        "draw an alone port, so a sheet drawn from this file would lose them. Move each one "
        "to open or to an external entry, or draw this file on a blank sheet, which keeps "
        "them.")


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
    rows = {edge.edge: edge.entries for edge in (source.external.edges
                                                 if source.external else ())}
    entries = [(entry, row) for row in EDGES for entry in rows.get(row, ())]
    entries += [(entry, "") for entry in (source.unplaced.pins if source.unplaced else ())]
    return [_Pad(f"J{i}", entry, edge) for i, (entry, edge) in enumerate(entries, 1)]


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


def _pad_symbols(pads: Sequence[_Pad]) -> List[Dict[str, Any]]:
    return [{"ref": pad.ref, "instance_id": pad.ref,
             "part": {"lib": SYSTEM_LIBRARY, "name": EXT_PAD},
             "fields": {"Edge": pad.edge}, "pins": ["1"]} for pad in pads]


def _nets(name: str, source: Source, topology: Plan,
          pads: Sequence[_Pad]) -> List[Dict[str, Any]]:
    """The lanes, then the external die ports, then the rails."""
    folders = topology.folders
    lanes = []
    for link in topology.links:
        count = len(link.a_pads)
        for i, (a, b) in enumerate(zip(link.a_pads, link.b_pads)):
            lanes.append(_net(link_net(link.net, count, i),
                              [[link.a.instance, a], [link.b.instance, b]]))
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
        if net in holder:
            raise ClassicViewRefused(_taken(name, pad.ref, net, holder[net]))
        holder[net] = "external"
        external.append(_net(net, _pins(folders, pad.entry) + [[pad.ref, "1"]]))
    return lanes + external + list(rails.values())


def _net(name: str, endpoints: List[Pin]) -> Dict[str, Any]:
    return {"name": name, "auto_named": False, "endpoints": endpoints}


def _taken(name: str, ref: str, net: str, holder: str) -> str:
    start = (f"{name}: on a classic sheet the external entry {ref} is drawn on a net named "
             f"{net}, and ")
    if holder == "link":
        return start + "a link's net already has that name. Give the link another net name."
    if holder == "rail":
        return start + "a rail already has that name. Rename the rail."
    raise AssertionError(f"no approved text for a net held by {holder!r}")


__all__ = ["BODY_FORM", "VIEW", "ClassicViewRefused", "classic_view"]
