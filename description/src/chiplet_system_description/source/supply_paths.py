# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Tier 1 over the paths carrier devices make between the rails of a source.

A coil is a wire for direct current. Between a supply and a ground, or two
supplies of different volts, it is a short circuit, also when a second coil and
a signal net lie between them. From each rail this follows the nets through the
devices, by the ``dc_groups`` of the package, up to the next rail:

- a path of metal between rails of different volts is refused;
- one that ends on a power rail with no volts is refused and asks for them;
- a path with a resistor on it is a note, since its current is limited;
- a ground is 0 V, and rails of the same volts may be joined; what supplies one of
  them then supplies the other.

A path through a rail is two paths, one on each side of it, and each is judged.
"""
from __future__ import annotations

from collections import deque
from typing import Callable, Dict, Iterable, List, Mapping, NamedTuple, Optional, Sequence, Set, Tuple

from .._vendor.chiplet_format_io.carrier_device_groups import JoinedTerminal, joined_terminals
from .items import MacroItem, RailItem
from .plan_entries import CarrierDevice

SHORT = ("rails: {a} and {b} are joined by metal, which is a short circuit: {path}. Take one of "
         "these devices off, or connect it between nets of one voltage")
VOLTS_MISSING = ("rails: {a} and {b} are joined by metal: {path}. That is right only when both have "
                 "the same voltage, so state volts on {missing}")
RESISTOR = ("rails: {a} and {b} are joined through a resistor, so a current flows between them all "
            "the time: {path}")
GROUPS_NOT_STATED = ("macros: {id}: the package does not say whether direct current passes through "
                     "device {device}, so it cannot be checked for a short circuit. Add dc_groups "
                     "to its row in carrier_devices: the sets of terminals that current passes "
                     "between, [] when there are none")
TERMINAL_FREE = ("macros: {id}: {free} on no net, and {wired} on one. If that is not meant, connect "
                 "{it} in links or rails")

#: How a check records a finding: the planner's own ``finding``.
Record = Callable[..., object]
#: The device ends of each net, by the net's name: ``(entry id, terminal)``.
DeviceEnds = Mapping[str, Sequence[Tuple[str, str]]]


class _Step(NamedTuple):
    """One device on a path: in at a terminal, out at another, onto ``net``."""

    device: str
    into: str
    out: str
    net: str


def check_supply_paths(rails: Sequence[RailItem], entries: Sequence[MacroItem],
                       package: Mapping[str, CarrierDevice], nets: DeviceEnds,
                       finding: Record) -> List[Tuple[str, str]]:
    """Record what the devices of ``entries`` join between ``rails``. Returns the
    pairs of rails of one class that direct current passes between, but for those
    whose volts are known to differ."""
    devices = {entry.id: package[entry.device] for entry in entries}
    wired: Dict[str, List[str]] = {}
    for found in nets.values():
        for ident, terminal in found:
            wired.setdefault(ident, []).append(terminal)
    unstated = set()
    for entry in entries:
        if entry.id not in wired:
            continue
        device = devices[entry.id]
        free = [name for name in device.terminals if name not in wired[entry.id]]
        if free:
            on = [name for name in device.terminals if name in wired[entry.id]]
            finding(entry.line, TERMINAL_FREE.format(id=entry.id, free=_are(free), wired=_are(on),
                                                     it="it" if len(free) == 1 else "them"),
                    note=True, code="terminal_on_no_net")
        if device.dc_groups is None:
            unstated.add(entry.id)
            finding(entry.line, GROUPS_NOT_STATED.format(id=entry.id, device=entry.device),
                    code="device_groups_not_stated")
    # The others are still followed, so one run names every fault.
    known = {net: [end for end in found if end[0] not in unstated]
             for net, found in nets.items()}
    joined = joined_terminals(known, {ident: device.dc_groups
                                      for ident, device in devices.items()})
    metal = {ident for ident, device in devices.items() if device.is_metal}
    refused = set()
    for a, b, path in _paths(rails, joined, metal):
        if _same_volts(a, b):
            continue
        refused.add((a.name, b.name))
        missing = [rail.name for rail in (a, b) if _volts(rail) is None]
        if missing and a.net_class == b.net_class:
            finding(max(a.line, b.line), VOLTS_MISSING.format(
                a=_said(a), b=_said(b), path=_path(a, path), missing=" and ".join(missing)),
                    code="supply_path_volts_missing")
        else:
            finding(max(a.line, b.line), SHORT.format(a=_said(a), b=_said(b),
                                                      path=_path(a, path)),
                    code="supplies_joined_by_metal")
    pairs = []
    for a, b, path in _paths(rails, joined, None):
        if a.net_class == b.net_class and (_same_volts(a, b) or None in (_volts(a), _volts(b))):
            pairs.append((a.name, b.name))
        if (a.name, b.name) not in refused and not _same_volts(a, b):
            finding(max(a.line, b.line), RESISTOR.format(a=_said(a), b=_said(b),
                                                         path=_path(a, path)),
                    note=True, code="supplies_joined_by_resistor")
    return pairs


def supplied_from(names: Iterable[str], pairs: Sequence[Tuple[str, str]]) -> Set[str]:
    """``names`` and every rail that ``pairs`` join to one of them, in any number of steps."""
    out, before = set(names), -1
    while len(out) != before:
        before = len(out)
        for pair in pairs:
            if out.intersection(pair):
                out.update(pair)
    return out


def _paths(rails: Sequence[RailItem], joined: Mapping[str, Sequence[JoinedTerminal]],
           through: Optional[Set[str]]) -> List[Tuple[RailItem, RailItem, List[_Step]]]:
    """The shortest path between each two rails with no third rail on it, once
    per pair, in the rails' order; through the devices ``through``, None for all."""
    order = {rail.name: index for index, rail in enumerate(rails)}
    out = []
    for rail in rails:
        reached: Dict[str, List[_Step]] = {rail.name: []}
        todo = deque([rail.name])
        while todo:
            net = todo.popleft()
            if net != rail.name and net in order:
                if order[net] > order[rail.name]:
                    out.append((rail, rails[order[net]], reached[net]))
                continue
            for end in joined.get(net, ()):
                if through is not None and end.device not in through:
                    continue
                for other, onto in end.others:
                    if onto is not None and onto not in reached:
                        reached[onto] = [*reached[net],
                                         _Step(end.device, end.terminal, other, onto)]
                        todo.append(onto)
    return out


def _volts(rail: RailItem) -> Optional[float]:
    return 0.0 if rail.net_class == "ground" else rail.volts


def _same_volts(a: RailItem, b: RailItem) -> bool:
    return _volts(a) is not None and _volts(a) == _volts(b)


def _said(rail: RailItem) -> str:
    if rail.net_class == "ground":
        return f"{rail.name} (ground)"
    return f"{rail.name} ({'no volts stated' if rail.volts is None else f'{rail.volts:g} V'})"


def _path(rail: RailItem, steps: Sequence[_Step]) -> str:
    """``VDD, L1 from LA to LB, N1, L2 from LA to LB, VSS``."""
    out = [rail.name]
    for step in steps:
        out += [f"{step.device} from {step.into} to {step.out}", step.net]
    return ", ".join(out)


def _are(names: Sequence[str]) -> str:
    """``LC is``, ``LA and LB are``."""
    if len(names) == 1:
        return f"{names[0]} is"
    return f"{', '.join(names[:-1])} and {names[-1]} are"
