# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""One read of a source file through tiers 0 and 1, as ``check`` and ``show``
both take it: the bytes read, the findings, the suggested lines, and the plan
when nothing refuses; and a finding as their JSON documents carry it."""
from __future__ import annotations

import json
import warnings
from pathlib import Path
from typing import (Callable, Dict, FrozenSet, List, Mapping, NamedTuple, Optional, Sequence,
                    Tuple)

from .._vendor.chiplet_format_io.technology_package_version import (
    TechnologyPackageError, check_obeyed, check_package_version)
from .document import Finding, Source, check_text
from .plan import Plan, Suggestion, plan
from .plan_entries import (MANIFEST_PATH, PACKAGE_IS_FILE, PACKAGE_NO_GRID, PACKAGE_NO_REVISION,
                           PACKAGE_UNREADABLE, CarrierDevice, PackageDevices)
from .scalars import is_number

__all__ = ["Checked", "FindDevices", "MANIFEST_PATH", "PACKAGE_IS_FILE", "PACKAGE_NO_GRID",
           "PACKAGE_NO_REVISION", "PACKAGE_UNREADABLE", "finding_row", "read_checked",
           "read_package_devices", "refuses"]


class Checked(NamedTuple):
    """What the tiers make of one read of a file: the bytes read (None when the
    file cannot be read, or not as UTF-8), the findings, the suggested lines, and the
    plan when tier 1 ran and refused nothing."""

    data: Optional[bytes]
    findings: List[Finding]
    suggestions: Tuple[Suggestion, ...]
    plan: Optional[Plan]
    #: The source tier 0 read, or None when it read none.
    source: Optional[Source] = None

    @property
    def refused(self) -> bool:
        return refuses(self.findings)


def refuses(findings: Sequence[Finding]) -> bool:
    """Whether any finding refuses (a note does not)."""
    return any(not f.note for f in findings)


#: How a caller finds the package's devices for a source: the devices, or None
#: with the finding that refuses the source.
FindDevices = Callable[[Source], Tuple[Optional[PackageDevices], Optional[Finding]]]


def read_checked(path: Path, *, tier: int = 1,
                 devices: Optional[PackageDevices] = None,
                 find_devices: Optional[FindDevices] = None) -> Checked:
    """The tiers up to ``tier`` over one read of ``path``; ``devices`` is the
    technology package's ``carrier_devices`` (:func:`read_package_devices`).
    ``find_devices``, in its place, is called with the source once tier 0 takes
    it, and only when tier 1 is to read carrier device entries, so a package no
    entry needs is never opened."""
    if devices is not None and find_devices is not None:
        raise TypeError("read_checked takes devices or find_devices, not both")
    try:
        data = path.read_bytes()
    except OSError as exc:
        return Checked(None, [_unreadable(exc)], (), None)
    return _checked(path, data, tier=tier, devices=devices, find_devices=find_devices)


def _checked(path: Path, data: bytes, *, tier: int,
             devices: Optional[PackageDevices],
             find_devices: Optional[FindDevices]) -> Checked:
    """The tiers up to ``tier`` over ``data``, the bytes read from ``path``. Bytes
    that are not UTF-8 are a file that cannot be read: the result keeps none."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        return Checked(None, [_unreadable(exc)], (), None)
    source, findings = check_text(text, path)
    if source is None or tier < 1 or refuses(findings):
        return Checked(data, findings, (), None, source)
    if find_devices is not None and source.macros:
        devices, refused = find_devices(source)
        if refused is not None:
            return Checked(data, [*findings, refused], (), None, source)
    topology: Plan = plan(source, unplaced=True, devices=devices)
    found = [*findings, *(() if devices is None else devices.notes), *topology.findings]
    return Checked(data, found, topology.suggestions, None if refuses(found) else topology,
                   source)


#: The keys of a package a tool must obey that :func:`read_package_devices` has no use for:
#: it takes the devices and the grid, and nothing here goes by the package's outline, its
#: landings or its distances between dies. A package that states another such key is refused.
OBEYED_KEYS = ("assembly_rules", "attach.landings", "outline_layer")


def read_package_devices(root: Path
                         ) -> Tuple[Optional[PackageDevices], Optional[Finding]]:
    """The ``carrier_devices`` of the manifest of the technology package at
    ``root`` (no member: no devices) with its technology id, its revision and its
    manufacturing grid, or the one finding that refuses it. The package is held to its
    version by the format's own rule, whose word on a package newer than this reader is a
    note (``PackageDevices.notes``), and not validated beyond what this reader needs. One
    of those three that the package does not state comes back as None: only a source with
    an entry is refused for it (:class:`~.plan_entries.PackageDevices`)."""
    def refused(reason: str, text: str = PACKAGE_UNREADABLE):
        return None, Finding(0, text.format(root=root, manifest=MANIFEST_PATH, reason=reason))

    root = Path(root)
    if root.is_file():
        return refused("", PACKAGE_IS_FILE)
    try:
        text = (root / MANIFEST_PATH).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return refused(f"cannot be read ({exc})")
    try:
        document = json.loads(text)
    except ValueError as exc:
        return refused(f"is not JSON ({exc})")
    if not isinstance(document, dict):
        return refused("is not a JSON object")
    newer: List[str] = []
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # the same words come through on_warn
            check_package_version(root / MANIFEST_PATH, document, newer.append)
        check_obeyed(root / MANIFEST_PATH, document, OBEYED_KEYS)
    except TechnologyPackageError as exc:
        return None, Finding(0, exc.text)
    devices = document.get("carrier_devices", {})
    if not isinstance(devices, dict) or not all(isinstance(row, dict) for row in devices.values()):
        return refused("has carrier_devices that is not an object of devices")
    read: Dict[str, CarrierDevice] = {}
    for name, row in devices.items():
        terminals = row.get("terminals")
        if not isinstance(terminals, dict) or not all(isinstance(t, str) for t in terminals):
            return refused(f"has carrier_devices.{name}.terminals that is not an object of "
                           "terminal names")
        metals = {terminal: spec.get("layer") if isinstance(spec, dict) else None
                  for terminal, spec in terminals.items()}
        params = row.get("params")
        if not isinstance(params, dict) or not all(
                isinstance(spec, dict) and isinstance(spec.get("default"), (int, float))
                and not isinstance(spec.get("default"), bool) for spec in params.values()):
            return refused(f"has carrier_devices.{name}.params that is not an object of "
                           "parameters with defaults")
        unmetalled = [terminal for terminal, metal in metals.items() if not _named(metal)]
        if unmetalled:
            return refused(f"has carrier_devices.{name}.terminals.{unmetalled[0]} with no layer")
        groups = row.get("dc_groups")
        if groups is not None and not _groups_of(groups, metals):
            return refused(f"has carrier_devices.{name}.dc_groups that is not a list of sets of "
                           "its terminals, each terminal in one set at most")
        read[name] = CarrierDevice(name, metals,
                                   {param: spec["default"] for param, spec in params.items()},
                                   {param: spec["unit"] for param, spec in params.items()
                                    if _named(spec.get("unit"))},
                                   None if groups is None else tuple(map(tuple, groups)),
                                   _derived_units(row.get("derived")))

    technology, revision = document.get("id"), document.get("revision")
    grid = document.get("manufacturing_grid_um")
    return PackageDevices(
        read, root=str(root), technology=technology if _named(technology) else None,
        revision=revision if _named(revision) else None,
        grid=grid if is_number(grid) and grid > 0 else None,
        notes=[Finding(0, words, note=True, code="package_newer_than_reader")
               for words in newer]), None


def _groups_of(groups: object, terminals: Mapping[str, object]) -> bool:
    """Whether ``groups`` is a ``dc_groups`` of ``terminals``. A wrong name here
    would hide a short circuit, so it refuses the package."""
    if not isinstance(groups, list) or not all(isinstance(group, list) and len(group) > 1
                                               for group in groups):
        return False
    names = [name for group in groups for name in group]
    return (all(isinstance(name, str) and name in terminals for name in names)
            and len(set(names)) == len(names))


def _derived_units(derived: object) -> FrozenSet[str]:
    """The units a row's ``derived`` values state."""
    values = derived.values() if isinstance(derived, dict) else ()
    return frozenset(value["unit"] for value in values
                     if isinstance(value, dict) and _named(value.get("unit")))


def _named(value: object) -> bool:
    return isinstance(value, str) and bool(value)


def _unreadable(exc: BaseException) -> Finding:
    return Finding(0, f"cannot be read: {exc}")


def finding_row(f: Finding) -> Dict[str, object]:
    """One finding as the JSON documents carry it, check's and show's. ``code``
    names the kind of finding, so a caller never reads the words for it; null
    for a finding that has none."""
    return {"line": f.line, "tier": f.tier, "note": f.note, "message": f.message,
            "code": f.code}
