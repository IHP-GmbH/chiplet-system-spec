# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""One read of a source file through tiers 0 and 1, as ``check`` and ``show``
both take it: the bytes read, the findings, the suggested lines, and the plan
when nothing refuses; and a finding as their JSON documents carry it."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

from .document import Finding, check_text
from .plan import Plan, Suggestion, plan

__all__ = ["Checked", "finding_row", "read_checked", "refuses"]


class Checked(NamedTuple):
    """What the tiers make of one read of a file: the bytes read (None when the
    file cannot be read, or not as UTF-8), the findings, the suggested lines, and the
    plan when tier 1 ran and refused nothing."""

    data: Optional[bytes]
    findings: List[Finding]
    suggestions: Tuple[Suggestion, ...]
    plan: Optional[Plan]

    @property
    def refused(self) -> bool:
        return refuses(self.findings)


def refuses(findings: Sequence[Finding]) -> bool:
    """Whether any finding refuses (a note does not)."""
    return any(not f.note for f in findings)


def read_checked(path: Path, *, tier: int = 1) -> Checked:
    """The tiers up to ``tier`` over one read of ``path``."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        return Checked(None, [_unreadable(exc)], (), None)
    return _checked(path, data, tier=tier)


def _checked(path: Path, data: bytes, *, tier: int) -> Checked:
    """The tiers up to ``tier`` over ``data``, the bytes read from ``path``. Bytes
    that are not UTF-8 are a file that cannot be read: the result keeps none."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        return Checked(None, [_unreadable(exc)], (), None)
    source, findings = check_text(text, path)
    if source is None or tier < 1 or refuses(findings):
        return Checked(data, findings, (), None)
    topology: Plan = plan(source, unplaced=True)
    found = [*findings, *topology.findings]
    return Checked(data, found, topology.suggestions, None if refuses(found) else topology)


def _unreadable(exc: BaseException) -> Finding:
    return Finding(0, f"cannot be read: {exc}")


def finding_row(f: Finding) -> Dict[str, object]:
    """One finding as the JSON documents carry it, check's and show's."""
    return {"line": f.line, "tier": f.tier, "note": f.note, "message": f.message}
