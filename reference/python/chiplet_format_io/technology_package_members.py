# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The member paths of a technology package: which strings of a manifest are paths, whether
one travels with the package, and where it leads.

The schema marks the strings, and the walk is derived from it, so a new member is covered
without a new check.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterator, Optional, Tuple

from .technology_package_manifest import is_inside

#: The two schema definitions whose strings are member paths, and what each names.
PATH_KINDS = {"#/$defs/member_path": "file", "#/$defs/member_folder": "folder"}

_DRIVE = re.compile(r"^[A-Za-z]:")


def member_paths(value: Any, node: Dict[str, Any], defs: Dict[str, Any],
                  where: str) -> Iterator[Tuple[str, str, str]]:
    """Yield ``(where, raw, kind)`` for every member path in a schema-valid ``value``."""
    ref = node.get("$ref")
    if ref in PATH_KINDS:
        yield where, value, PATH_KINDS[ref]
        return
    if ref:
        node = defs[ref.rsplit("/", 1)[1]]
    for branch in node.get("oneOf", ()):
        if isinstance(value, dict) and branch.get("type") == "object":
            yield from member_paths(value, branch, defs, where)
    if isinstance(value, list) and isinstance(node.get("items"), dict):
        for k, item in enumerate(value):
            yield from member_paths(item, node["items"], defs, f"{where}[{k}]")
    if isinstance(value, dict):
        props = node.get("properties", {})
        extra = node.get("additionalProperties")
        for key, item in sorted(value.items()):
            sub = props.get(key, extra if isinstance(extra, dict) else None)
            if sub is not None:
                yield from member_paths(item, sub, defs, f"{where}.{key}")


def _unportable(raw: str) -> Optional[str]:
    """Why a member path would not travel with the package, as written, or None."""
    if "\0" in raw:
        return "carries a NUL byte, which no file system takes"
    if "\\" in raw:
        return "uses a backslash; member paths use forward slashes"
    if "$" in raw or "%" in raw:
        return "carries a variable; member paths are literal"
    if raw.startswith("~"):
        return "starts at a home folder; member paths are relative to the package root"
    if _DRIVE.match(raw):
        return "names a drive; member paths are relative to the package root"
    path = PurePosixPath(raw)
    if path.is_absolute():
        return "is absolute; member paths are relative to the package root"
    if ".." in path.parts:
        return "climbs out of the package root"
    return None


def resolve_member(root: Path, raw: str, kind: str) -> Tuple[Optional[Path], Tuple[str, str]]:
    """A member's path inside ``root``, or None and (message id, reason)."""
    reason = _unportable(raw)
    if reason:
        return None, ("PACKAGE_MEMBER_PATH", reason)
    path = root.joinpath(*PurePosixPath(raw).parts)
    try:
        if not is_inside(root, path):
            return None, ("PACKAGE_MEMBER_PATH", "leads out of the package root through a link")
    except (OSError, RuntimeError) as exc:
        return None, ("PACKAGE_MEMBER_MISSING", f"cannot be resolved: {exc}")
    try:
        present = path.exists()
        right_kind = path.is_dir() if kind == "folder" else path.is_file()
    except OSError as exc:
        return None, ("PACKAGE_MEMBER_MISSING", f"cannot be inspected: {exc}")
    if not present:
        return None, ("PACKAGE_MEMBER_MISSING", "does not exist under the package root")
    if not right_kind:
        return None, ("PACKAGE_MEMBER_MISSING", f"is not a {kind}")
    return path, ("", "")
