# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""``chiplet-system-description show --json``: a source as the one document a
system diagram reads, after the tiers ``check`` runs.

The document is ``{"format": "chiplet_system.show", "version": 1, "file",
"source_sha256", "findings", "instances", "nets", "rails", "buses", "links",
"alone", "open"}``:

- ``source_sha256`` is the digest of the bytes parsed, read once (null when the
  file cannot be read at all);
- ``findings`` are check's rows (:func:`~.check.finding_row`); when one refuses,
  every model key is null and the exit is 1;
- ``instances`` are the dies in the file's order, each ``{"id", "kind": "die",
  "die", "ports"}`` with the die's port inventory in its own order, each port
  ``{"terminal", "direction", "role"}``;
- ``nets`` are the planned nets in their order, each ``{"name", "class", "item",
  "ports", "leaves"}``: ``item`` is the source item that makes the net
  (``{"kind", "index"}`` into ``rails``, ``buses``, ``links`` or ``alone``), null
  for a port that only an external edge or ``unplaced.pins`` names; ``ports``
  are ``<id>.<terminal>`` references, each once, in instance order and then
  inventory order; ``leaves`` is ``edge`` or ``unplaced``, else null;
- ``rails``, ``buses``, ``links``, ``alone`` and ``open`` are the file's items in
  its order. A rail's ``volts``, ``width_um``, ``amps`` and
  ``current_density_ma_per_um`` appear only when the file states them. A bus
  gives its ports expanded, and ``nets[i]`` is the list of ``ports[i]``'s lane
  nets in lane order: lane j joins pad j of the port's inventory pads at both
  ends. ``alone`` and ``open`` give each item as written.

Nothing physical is in it: no position, turn, method, thickness, carrier size,
pad or die folder. The same bytes give the same document.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from .check import checked, finding_row, unreadable
from .document import Finding, ref_text
from .plan import Plan, PlannedNet, link_net, nets_of

#: The document's format id and version; a reader compares these names.
SHOW_FORMAT = "chiplet_system.show"
SHOW_VERSION = 1

#: The document's keys that hold the model, all null on a refused source.
MODEL_KEYS = ("instances", "nets", "rails", "buses", "links", "alone", "open")
#: A rail's optional values, in the order the document gives them.
RAIL_VALUES = ("volts", "width_um", "amps", "current_density_ma_per_um")

__all__ = ["SHOW_FORMAT", "SHOW_VERSION", "document", "read_and_show"]


def read_and_show(path: Path) -> Dict[str, Any]:
    """The document of the file at ``path``, read once."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        return _document(path, None, [unreadable(exc)], None)
    return document(path, data)


def document(path: Path, data: bytes) -> Dict[str, Any]:
    """The document of ``data``, the bytes read from ``path``."""
    findings, _, topology = checked(path, data)
    return _document(path, data, findings, topology)


def _document(path: Path, data: Optional[bytes], findings: Sequence[Finding],
              topology: Optional[Plan]) -> Dict[str, Any]:
    refused = topology is None or any(not f.note for f in findings)
    model = dict.fromkeys(MODEL_KEYS) if refused else _model(topology)
    return {
        "format": SHOW_FORMAT, "version": SHOW_VERSION, "file": str(path),
        "source_sha256": None if data is None else hashlib.sha256(data).hexdigest(),
        "findings": [finding_row(f) for f in findings],
        **model,
    }


def _model(topology: Plan) -> Dict[str, Any]:
    source, folders = topology.source, topology.folders
    instances = [{"id": die.id, "kind": "die", "die": die.die,
                  "ports": [{"terminal": p.name, "direction": p.direction, "role": p.role}
                            for p in folders[die.id].ports]}
                 for die in source.dies]
    order = {(i["id"], p["terminal"]): n for n, (i, p) in
             enumerate((i, p) for i in instances for p in i["ports"])}
    port_of = {(die, pad): port.name for die, folder in folders.items()
               for port in folder.ports for pad in port.pads}
    nets = nets_of(topology)
    return {
        "instances": instances,
        "nets": [_net(net, port_of, order) for net in nets],
        "rails": [_rail(rail) for rail in source.rails],
        "buses": [{"ends": list(bus.ends), "ports": list(bus.ports),
                   "nets": _bus_lanes(topology, index, bus.ports)}
                  for index, bus in enumerate(source.buses)],
        "links": [{"a": ref_text(link.a), "b": ref_text(link.b), "net": link.net}
                  for link in source.links],
        "alone": [item.written for item in source.alone],
        "open": [item.written for item in source.open],
    }


def _net(net: PlannedNet, port_of, order) -> Dict[str, Any]:
    ports = sorted({(die, port_of[(die, pad)]) for die, pad in net.endpoints}, key=order.get)
    return {"name": net.name, "class": net.net_class,
            "item": None if net.item is None else {"kind": net.item[0], "index": net.item[1]},
            "ports": [f"{die}.{terminal}" for die, terminal in ports],
            "leaves": net.origin if net.leaves else None}


def _rail(rail) -> Dict[str, Any]:
    out: Dict[str, Any] = {"name": rail.name, "class": rail.net_class,
                           "ports": [ref_text(ref) for ref in rail.ports]}
    for key in RAIL_VALUES:
        value = getattr(rail, key)
        if value is not None:
            out[key] = value
    return out


def _bus_lanes(topology: Plan, index: int, ports: Sequence[str]) -> List[List[str]]:
    """Each bus port's lane nets, in the bus's port order."""
    lanes = {link.a.port: [link_net(link.net, len(link.a_pads), lane)
                           for lane in range(len(link.a_pads))]
             for link in topology.links if link.item == ("bus", index)}
    return [lanes[port] for port in ports]
