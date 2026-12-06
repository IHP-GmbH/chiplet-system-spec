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
  entry, ``J1``, ``J2``, ... in the order north, south, west, east,
  ``unplaced.pins``, each row as the file writes it, its ``Edge`` the row
  (``""`` when unplaced).
- A lane's net is named as the planner names it, so a bus or a range comes out
  lane by lane; a rail's net is the rail's name, with its ``EXT_PAD`` when it
  leaves the carrier; an external port's net is ``<instance>_<port>``, with
  its ``EXT_PAD``. ``rails`` carry ``volts`` as the system holds them, null
  for a rail that states none.
- ``open`` is every pin of each port the file states open; ``bare`` every pin
  of each port the file states in no block
  (:func:`.classic_import.stated_ports`), left unwired on the sheet.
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
from typing import Any, Dict, List, Tuple, Union

from .classic_import import stated_ports
from .connectivity import EXT_PAD
from .errors import SystemSpecError
from .model import PortRef
from .source.document import SourceError, check_text
from .source.inventory import DieFolder
from .source.plan import PlanRefused, link_net, plan
from .source.scalars import exact
from .source.sheet_digest import sheet_digest

#: The layout's name; a change to the meaning of any key is ``classic/2``.
VIEW = "classic/1"
#: The connectivity form version the body follows: the lowest minor a keyless
#: classic symbol, which carries ``instance_id``, needs.
BODY_FORM = "1.4"
DIE_LIBRARY = "chiplet_dies"
SYSTEM_LIBRARY = "chiplet_system"
_ROWS = ("north", "south", "west", "east")


class ClassicViewRefused(SystemSpecError):
    """A project file a classic sheet cannot draw."""


def _pins(folder: DieFolder, ref: PortRef) -> List[List[str]]:
    return [[ref.instance, pad] for pad in dict.fromkeys(folder.port(ref.port).pads)]


def _pads(source) -> List[Tuple[str, Union[PortRef, str], str]]:
    """Each external entry as (designator, entry, Edge), in the view's order."""
    rows = {edge.edge: edge.entries for edge in (source.external.edges
                                                 if source.external else ())}
    entries = [(entry, row) for row in _ROWS for entry in rows.get(row, ())]
    entries += [(entry, "") for entry in (source.unplaced.pins if source.unplaced else ())]
    return [(f"J{i}", entry, edge) for i, (entry, edge) in enumerate(entries, 1)]


def classic_view(source_path: Union[str, Path]) -> Dict[str, Any]:
    """The classic view of the project file at ``source_path``, or
    :class:`~.source.document.SourceError` (it does not read as a source),
    :class:`~.source.plan.PlanRefused` or :class:`ClassicViewRefused`."""
    path = Path(source_path)
    source, findings = check_text(path.read_text(encoding="utf-8"), path)
    if source is None or findings:
        raise SourceError(path, findings)
    name = path.name
    alone = [r for item in source.alone for r in item.refs]
    if alone:
        refs = ", ".join(f"{r.instance}.{r.port}" for r in alone)
        raise ClassicViewRefused(
            f"{name}: the alone block lists 1 port: {refs}. A classic sheet cannot draw an "
            "alone port, so a sheet drawn from this file would lose it. Move it to open or to "
            "an external entry, or draw this file on a blank sheet, which keeps it."
            if len(alone) == 1 else
            f"{name}: the alone block lists {len(alone)} ports: {refs}. A classic sheet cannot "
            "draw an alone port, so a sheet drawn from this file would lose them. Move each one "
            "to open or to an external entry, or draw this file on a blank sheet, which keeps "
            "them.")
    topology = plan(source, unplaced=True)
    folders = topology.folders
    stated = stated_ports(source)
    left = [PortRef(die.id, port.name) for die in source.dies if die.id in folders
            for port in folders[die.id].ports if (die.id, port.name) not in stated]
    refusals = topology.refusals_leaving({f"{r.instance}.{r.port}" for r in left})
    if refusals:
        raise PlanRefused(source.path, refusals)

    symbols: List[Dict[str, Any]] = []
    for die in source.dies:
        folder = folders[die.id]
        thickness = "" if die.thickness is None else exact(die.thickness)
        symbols.append({
            "ref": die.id, "instance_id": die.id,
            "part": {"lib": DIE_LIBRARY, "name": folder.top_cell},
            "fields": {"Die": die.die, "Method": die.method, "Thickness_um": thickness},
            "pins": sorted({pin.name for pin in folder.pins})})

    nets: List[Dict[str, Any]] = []
    for link in topology.links:
        lanes = len(link.a_pads)
        for i, (a, b) in enumerate(zip(link.a_pads, link.b_pads)):
            nets.append({"name": link_net(link.net, lanes, i), "auto_named": False,
                         "endpoints": [[link.a.instance, a], [link.b.instance, b]]})
    rail_nets = {}
    for rail in source.rails:
        rail_nets[rail.name] = {"name": rail.name, "auto_named": False, "endpoints": [
            pin for ref in rail.ports for pin in _pins(folders[ref.instance], ref)]}
    taken = {net["name"]: "link" for net in nets}
    taken.update(dict.fromkeys(rail_nets, "rail"))
    for ref, entry, edge in _pads(source):
        symbols.append({"ref": ref, "instance_id": ref,
                        "part": {"lib": SYSTEM_LIBRARY, "name": EXT_PAD},
                        "fields": {"Edge": edge}, "pins": ["1"]})
        if isinstance(entry, str):
            rail_nets[entry]["endpoints"].append([ref, "1"])
            continue
        net = f"{entry.instance}_{entry.port}"
        if net in taken:
            what = taken[net]
            raise ClassicViewRefused(
                f"{name}: on a classic sheet the external entry {ref} is drawn on a net named "
                f"{net}, and " + ("a link's net already has that name. Give the link another "
                                  "net name." if what == "link" else
                                  "a rail already has that name. Rename the rail."))
        taken[net] = "external"
        nets.append({"name": net, "auto_named": False,
                     "endpoints": _pins(folders[entry.instance], entry) + [[ref, "1"]]})
    nets.extend(rail_nets.values())

    rails = [{"name": rail.name, "class": rail.net_class,
              "volts": None if rail.volts is None else exact(rail.volts)}
             for rail in source.rails]
    opened = [pin for item in source.open for ref in item.refs
              for pin in _pins(folders[ref.instance], ref)]
    bare = [pin for ref in left for pin in _pins(folders[ref.instance], ref)]
    return {"view": VIEW, "body_form": BODY_FORM,
            "body": {"symbols": symbols, "nets": nets, "rails": rails, "open": opened},
            "bare": bare, "stamp": sheet_digest(source)}


__all__ = ["BODY_FORM", "VIEW", "ClassicViewRefused", "classic_view"]
