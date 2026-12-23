# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The carrier device list checks of the technology package validator
(``carrier_devices``, package formats 1.2 to 1.5): plain functions its checker
calls with the member, the stack it read, the member files it found and its
way to record a finding."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .technology_package_routing import _dig
from .xschem_symbol import symbol_pins

#: How a check records a finding: (message id, set, where, text).
Add = Callable[[str, str, str, str], None]


def check_devices(devices: Optional[Dict[str, Any]], stack: Optional[Dict[str, Any]],
                  files: Mapping[str, Path], add: Add) -> None:
    """Each carrier device row against the package: its terminals on metals
    the stack file names (``stack`` as the stack check read it; None, when it
    could not, judges no terminal), its defaults in their ranges, its cell's
    fixed arguments apart from its parameters, its
    refusal's and derived values' arguments among its parameters (their files
    are member paths, resolved with the others and never run), its dc_groups
    as sets of its own terminals, and its Xschem symbol. ``files`` holds the
    member paths that were found, by place. ``add`` records a finding as the checker does."""
    if not devices:
        return
    metals = None if stack is None else [
        m.get("name") for m in _dig(stack, ("beol", "metals")) or () if isinstance(m, dict)]
    for name, row in sorted(devices.items()):
        where = f"carrier_devices.{name}"
        for terminal, spec in row["terminals"].items():
            if metals is not None and spec["layer"] not in metals:
                add("PACKAGE_DEVICE_LAYER", "B", f"{where}.terminals.{terminal}.layer",
                         f"{spec['layer']!r} is not a metal the stack file names "
                         f"(its metals: {', '.join(map(str, metals)) or 'none'})")
        for param, spec in row["params"].items():
            low, high = spec.get("min", float("-inf")), spec.get("max", float("inf"))
            if not low <= spec["default"] <= high:
                add("PACKAGE_DEVICE_DEFAULT", "B", f"{where}.params.{param}.default",
                         f"the default {spec['default']} is outside [{low}, {high}]")
        for argument in sorted(set(row["pcell"].get("fixed", ())) & set(row["params"])):
            add("PACKAGE_DEVICE_FIXED", "B", f"{where}.pcell.fixed",
                     f"{argument!r} is in both fixed and params. Keep it in only one of them: "
                     "an entry cannot set a fixed value.")
        called = {"refusal": row.get("refusal") or {},
                  **{f"derived.{value}": spec for value, spec in row.get("derived", {}).items()}}
        for key, spec in called.items():
            for arg in spec.get("args", ()):
                if arg not in row["params"]:
                    add("PACKAGE_DEVICE_ARG", "B", f"{where}.{key}.args",
                        f"{arg!r} is not one of the device's params "
                        f"({', '.join(row['params'])})")
        if "dc_groups" in row:
            check_dc_groups(f"{where}.dc_groups", row["dc_groups"], list(row["terminals"]), add)
        if "xschem" in row:
            _check_xschem(f"{where}.xschem", row, files, add)


def _check_xschem(where: str, row: Dict[str, Any], files: Mapping[str, Path], add: Add) -> None:
    """The row's Xschem symbol: its pins are the pins of the symbol file and
    stand for each terminal once, and its attributes stand for each parameter
    once, under names the tools do not write themselves."""
    pins, params = row["xschem"]["pins"], row["xschem"]["params"]
    _check_once(where, "pins", pins, row["terminals"], ("terminals", "terminal", "a pin"),
                "PACKAGE_DEVICE_XSCHEM_TERMINAL", add)
    _check_once(where, "params", params, row["params"], ("params", "parameter", "an attribute"),
                "PACKAGE_DEVICE_XSCHEM_PARAM", add)
    for attribute in params:
        if attribute == "name" or attribute.startswith("chiplet_"):
            add("PACKAGE_DEVICE_XSCHEM_RESERVED", "B", f"{where}.params",
                f"{attribute!r} cannot be used for a parameter: the tools write 'name' and every "
                "attribute that begins with 'chiplet_' themselves. Give the symbol's attribute "
                "another name.")
    symbol = files.get(f"{where}.symbol")
    if symbol is None:
        return
    try:
        drawn = symbol_pins(symbol.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        add("PACKAGE_MEMBER_UNREADABLE", "B", f"{where}.symbol", str(exc))
        return
    for pin in pins:
        if pin not in drawn:
            add("PACKAGE_DEVICE_XSCHEM_PIN", "B", f"{where}.pins",
                f"{pin!r} is not a pin of the symbol file "
                f"(its pins: {', '.join(drawn) or 'none'})")
    for pin in drawn:
        if pin not in pins:
            add("PACKAGE_DEVICE_XSCHEM_PIN", "B", f"{where}.pins",
                f"the symbol file has the pin {pin!r}, and pins leaves it out. Name the "
                "device's terminal that this pin stands for.")


def _check_once(where: str, member: str, given: Mapping[str, str], own: Mapping[str, Any],
                words: Tuple[str, str, str], message_id: str, add: Add) -> None:
    """``given``, the row's ``member`` (a symbol's name to the device's), names
    each of ``own`` once. ``words`` are the row's own member, one name of it, and
    the symbol's side with its article."""
    several, one, a_side = words
    side = a_side.split()[1]
    for name in dict.fromkeys(given.values()):
        if name not in own:
            add(message_id, "B", f"{where}.{member}",
                f"{name!r} is not one of the device's {several} ({', '.join(own)})")
    for name in own:
        holders = [key for key, value in given.items() if value == name]
        if not holders:
            add(message_id, "B", f"{where}.{member}", f"{member} leaves out the {one} {name!r}. "
                f"Give it {a_side} of the symbol.")
        elif len(holders) > 1:
            add(message_id, "B", f"{where}.{member}", f"{member} gives the {one} {name!r} to more "
                f"than one {side} ({', '.join(holders)}). Give each {one} to one {side}.")


def check_dc_groups(where: str, groups: Any, terminals: List[str], add: Add) -> None:
    """``groups`` as a list of DC-connected sets of the device's own terminals."""
    if not (isinstance(groups, list) and all(
            isinstance(g, list) and all(isinstance(t, str) for t in g) for g in groups)):
        add("PACKAGE_DEVICE_DC_GROUPS_FORM", "B", where,
                 f"{groups!r} is not a list of lists of terminal names; leave dc_groups "
                 "out when the package does not say")
        return
    seen: Dict[str, int] = {}
    for number, group in enumerate(groups, 1):
        distinct = list(dict.fromkeys(group))
        if len(distinct) < 2:
            add("PACKAGE_DEVICE_DC_GROUPS_SIZE", "B", where,
                     f"group {number} holds {len(distinct)} terminal(s); a DC group joins two "
                     "or more, and a terminal in no group is on no DC path")
        for terminal in distinct:
            if terminal not in terminals:
                add("PACKAGE_DEVICE_DC_GROUPS_TERMINAL", "B", where,
                         f"{terminal!r} is not one of the device's terminals "
                         f"({', '.join(terminals)})")
            elif terminal in seen and seen[terminal] != number:
                add("PACKAGE_DEVICE_DC_GROUPS_OVERLAP", "B", where,
                         f"{terminal!r} is in groups {seen[terminal]} and {number}; a "
                         "terminal is in one DC group at most")
            else:
                seen[terminal] = number
