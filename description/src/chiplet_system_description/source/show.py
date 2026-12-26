# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""``chiplet-system-description show --json``: a source as the one document a
system diagram reads, after the tiers ``check`` runs.

The document is ``{"format": "chiplet_system.show", "version": 1, "file",
"source_sha256", "findings", "instances", "nets", "rails", "buses", "links",
"alone", "open"}``:

- ``source_sha256`` is the digest of the bytes parsed, read once (null when the
  file cannot be read, or not as UTF-8);
- ``findings`` are check's rows (:func:`~.check.finding_row`); when one refuses,
  every model key is null and the exit is 1;
- ``instances`` are the dies in the file's order, each ``{"id", "kind": "die",
  "die", "ports"}`` with the die's port inventory in its own order, each port
  ``{"terminal", "direction", "role"}``; then the carrier device entries (format
  1.6) in the file's order, each ``{"id", "kind": "carrier_entry", "device",
  "params", "ports"}``: ``params`` holds only the values the file states, never a
  default, and ``ports`` the device's terminals in the technology package's
  order, each with a null ``direction`` and the role ``TERMINAL``;
- ``nets`` are the planned nets in their order, each ``{"name", "class", "item",
  "ports", "leaves"}``: ``item`` is the source item that makes the net
  (``{"kind", "index"}`` into ``rails``, ``buses``, ``links`` or ``alone``), null
  for a port that only an external edge or ``unplaced.pins`` names; ``ports``
  are ``<id>.<terminal>`` references, each once, in instance order and then
  inventory order; ``leaves`` is ``edge`` or ``unplaced``, else null;
- ``rails``, ``buses``, ``links``, ``alone`` and ``open`` are the file's items in
  its order. A rail's ``volts``, ``width_um``, ``amps``,
  ``current_density_ma_per_um``, ``ir_drop_limit_percent`` and ``power_rail``
  appear only when the file states them. A bus
  gives its ports expanded, and ``nets[i]`` is the list of ``ports[i]``'s lane
  nets in lane order: lane j joins pad j of the port's inventory pads at both
  ends. A link written with a range is one entry per lane, as the reader
  expands it, its ``net`` the lane's. ``alone`` and ``open`` give each item as
  written.

A file with entries needs the technology package their devices are in
(``--package``), and without it is refused as ``check`` refuses it.

Nothing physical is in it: no position, turn, method, thickness, carrier size,
pad or die folder. The currents a die line states are not in it either. An
entry's ``params`` are its values as the file states them.
The same bytes, over the same die folders and package, give the same document;
``source_sha256`` covers the source file only, not the die inventories and the
package its ports come from.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

from .checked import Checked, finding_row
from .document import RailItem, ref_text
from .plan import Plan, PlannedNet, nets_of
from .plan_entries import TERMINAL_ROLE

#: The document's format id and version; a reader compares these names.
SHOW_FORMAT = "chiplet_system.show"
SHOW_VERSION = 1

#: The document's keys that hold the model, all null on a refused source.
MODEL_KEYS = ("instances", "nets", "rails", "buses", "links", "alone", "open")
#: A rail's optional values, in the order the document gives them.
RAIL_VALUES = ("volts", "width_um", "amps", "current_density_ma_per_um",
               "ir_drop_limit_percent", "power_rail")

__all__ = ["SHOW_FORMAT", "SHOW_VERSION", "show_document"]

#: An instance's port by (instance, pad), and each (instance, port)'s place in
#: the document's instance-then-inventory order.
PortOf = Mapping[Tuple[str, str], str]
Order = Mapping[Tuple[str, str], int]


def show_document(path: Path, result: Checked) -> Dict[str, Any]:
    """The document of what the tiers made of one read of ``path``."""
    model = (dict.fromkeys(MODEL_KEYS) if result.refused or result.plan is None
             else _model(result.plan))
    return {
        "format": SHOW_FORMAT, "version": SHOW_VERSION, "file": str(path),
        "source_sha256": None if result.data is None else hashlib.sha256(result.data).hexdigest(),
        "findings": [finding_row(f) for f in result.findings],
        **model,
    }


def _model(topology: Plan) -> Dict[str, Any]:
    source, folders = topology.source, topology.folders
    instances = [{"id": die.id, "kind": "die", "die": die.die,
                  "ports": [{"terminal": p.name, "direction": p.direction, "role": p.role}
                            for p in folders[die.id].ports]}
                 for die in source.dies]
    instances += [{"id": entry.id, "kind": "carrier_entry", "device": entry.device,
                   "params": dict(entry.params),
                   "ports": [{"terminal": name, "direction": None, "role": TERMINAL_ROLE}
                             for name in topology.terminals[entry.id]]}
                  for entry in source.macros]
    order = {(i["id"], p["terminal"]): n for n, (i, p) in
             enumerate((i, p) for i in instances for p in i["ports"])}
    # Known limit: a net's ports are found by pad name in the die inventories. A
    # pad tier 1 lets through always serves one port there; an inventory that
    # names one pad under two ports is malformed, and the last port wins.
    port_of = {(die, pad): port.name for die, folder in folders.items()
               for port in folder.ports for pad in port.pads}
    port_of.update({(ident, name): name for ident, names in topology.terminals.items()
                    for name in names})
    nets = nets_of(topology)
    lanes: Dict[int, Dict[str, List[str]]] = {}
    for link in topology.links:
        if link.item is not None and link.item[0] == "bus":
            lanes.setdefault(link.item[1], {})[link.a.port] = list(link.lane_nets())
    return {
        "instances": instances,
        "nets": [_net(net, port_of, order) for net in nets],
        "rails": [_rail(rail) for rail in source.rails],
        "buses": [{"ends": list(bus.ends), "ports": list(bus.ports),
                   "nets": [lanes[index][port] for port in bus.ports]}
                  for index, bus in enumerate(source.buses)],
        "links": [{"a": ref_text(link.a), "b": ref_text(link.b), "net": link.net}
                  for link in source.links],
        "alone": [item.written for item in source.alone],
        "open": [item.written for item in source.open],
    }


def _net(net: PlannedNet, port_of: PortOf, order: Order) -> Dict[str, Any]:
    ports = sorted({(die, port_of[(die, pad)]) for die, pad in net.endpoints}, key=order.get)
    return {"name": net.name, "class": net.net_class,
            "item": None if net.item is None else {"kind": net.item[0], "index": net.item[1]},
            "ports": [f"{die}.{terminal}" for die, terminal in ports],
            "leaves": net.origin if net.leaves else None}


def _rail(rail: RailItem) -> Dict[str, Any]:
    out: Dict[str, Any] = {"name": rail.name, "class": rail.net_class,
                           "ports": [ref_text(ref) for ref in rail.ports]}
    for key in RAIL_VALUES:
        value = getattr(rail, key)
        if value is not None:
            out[key] = value
    return out

