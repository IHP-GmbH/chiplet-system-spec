# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The carrier device list checks of the technology package validator
(``carrier_devices``, package formats 1.2 and 1.3): plain functions its checker
calls with the member, the stack it read and its way to record a finding."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from .technology_package_routing import _dig

#: How a check records a finding: (message id, set, where, text).
Add = Callable[[str, str, str, str], None]


def check_devices(devices: Optional[Dict[str, Any]], stack: Optional[Dict[str, Any]],
                  add: Add) -> None:
    """Each carrier device row against the package: its terminals on metals
    the stack file names (``stack`` as the stack check read it; None, when it
    could not, judges no terminal), its defaults in their ranges, its cell's
    fixed arguments apart from its parameters, its
    refusal's arguments among its parameters (the refusal file is a member
    path, resolved with the others and never run), and its dc_groups as sets
    of its own terminals. ``add`` records a finding as the checker does."""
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
        for arg in (row.get("refusal") or {}).get("args", ()):
            if arg not in row["params"]:
                add("PACKAGE_DEVICE_ARG", "B", f"{where}.refusal.args",
                         f"{arg!r} is not one of the device's params "
                         f"({', '.join(row['params'])})")
        if "dc_groups" in row:
            check_dc_groups(f"{where}.dc_groups", row["dc_groups"], list(row["terminals"]), add)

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
