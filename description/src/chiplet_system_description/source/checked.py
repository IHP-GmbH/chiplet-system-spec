# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""One read of a source file through tiers 0 and 1, as ``check`` and ``show``
both take it: the bytes read, the findings, the suggested lines, and the plan
when nothing refuses; and a finding as their JSON documents carry it."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from .document import Finding, Source, check_text
from .macros import entries_not_handled
from .plan import Plan, Suggestion, plan
from .plan_entries import CarrierDevice

__all__ = ["Checked", "MANIFEST_PATH", "PACKAGE_IS_FILE", "PACKAGE_UNREADABLE", "finding_row",
           "read_checked", "read_package_devices", "refuses"]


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


def read_checked(path: Path, *, tier: int = 1,
                 devices: Optional[Mapping[str, CarrierDevice]] = None,
                 unhandled: Optional[str] = None) -> Checked:
    """The tiers up to ``tier`` over one read of ``path``; ``devices`` is the
    technology package's ``carrier_devices`` (:func:`read_package_devices`).
    A ``command`` named as ``unhandled`` does not handle carrier device
    entries yet, so a source with one is refused in its words alone."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        return Checked(None, [_unreadable(exc)], (), None)
    return _checked(path, data, tier=tier, devices=devices, unhandled=unhandled)


def _checked(path: Path, data: bytes, *, tier: int,
             devices: Optional[Mapping[str, CarrierDevice]], unhandled: Optional[str]) -> Checked:
    """The tiers up to ``tier`` over ``data``, the bytes read from ``path``. Bytes
    that are not UTF-8 are a file that cannot be read: the result keeps none."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        return Checked(None, [_unreadable(exc)], (), None)
    source, findings = check_text(text, path)
    held = entries_not_handled(source, unhandled) if source and unhandled else None
    if held is not None:
        return Checked(data, [held, *findings], (), None, source)
    if source is None or tier < 1 or refuses(findings):
        return Checked(data, findings, (), None, source)
    topology: Plan = plan(source, unplaced=True, devices=devices)
    found = [*findings, *topology.findings]
    return Checked(data, found, topology.suggestions, None if refuses(found) else topology,
                   source)


#: Where a technology package keeps its manifest under its root: the reference
#: validator's ``MANIFEST_PATH``, which the vendored reader does not carry.
MANIFEST_PATH = "libs.tech/adk/technology.json"

#: The refusal of a ``--package`` this checker cannot read. It reads the
#: package as it stands; the reference validator is the check of the package.
PACKAGE_UNREADABLE = ("--package {root}: {manifest} {reason}; this checker reads the package as it "
                      "stands and does not validate it. Check the package with python -m "
                      "chiplet_format_io.technology_package {root}, then give it again")
#: The refusal of a ``--package`` that names a file, most often the manifest
#: itself, where the package root is wanted.
PACKAGE_IS_FILE = ("--package {root}: is a file; give the package root, the folder that holds "
                   "{manifest}")


def read_package_devices(root: Path
                         ) -> Tuple[Optional[Dict[str, CarrierDevice]], Optional[Finding]]:
    """The ``carrier_devices`` of the manifest of the technology package at
    ``root`` (no member: no devices), or the one finding that refuses it,
    without validating the package beyond what this reader needs."""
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
    devices = document.get("carrier_devices", {})
    if not isinstance(devices, dict) or not all(isinstance(row, dict) for row in devices.values()):
        return refused("has carrier_devices that is not an object of devices")
    read: Dict[str, CarrierDevice] = {}
    for name, row in devices.items():
        terminals = row.get("terminals")
        if not isinstance(terminals, dict) or not all(isinstance(t, str) for t in terminals):
            return refused(f"has carrier_devices.{name}.terminals that is not an object of "
                           "terminal names")
        params = row.get("params")
        if not isinstance(params, dict) or not all(
                isinstance(spec, dict) and isinstance(spec.get("default"), (int, float))
                and not isinstance(spec.get("default"), bool) for spec in params.values()):
            return refused(f"has carrier_devices.{name}.params that is not an object of "
                           "parameters with defaults")
        read[name] = CarrierDevice(name, tuple(terminals),
                                   {param: spec["default"] for param, spec in params.items()})
    return read, None


def _unreadable(exc: BaseException) -> Finding:
    return Finding(0, f"cannot be read: {exc}")


def finding_row(f: Finding) -> Dict[str, object]:
    """One finding as the JSON documents carry it, check's and show's."""
    return {"line": f.line, "tier": f.tier, "note": f.note, "message": f.message}
