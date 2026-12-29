# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The versions of the technology package this reader takes, and the guards of a key
a reader must obey (docs/VERSION_POLICY.md).

A reader that skips such a key would work with other values and say nothing. Two
guards make it stop instead: the major that brought the key, and from then on
``requires_reader``, the version below which a reader must not read the package.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, Collection, Dict, NamedTuple, Optional, Tuple

from . import (ChipletFormatError, ContractVersionError, _parse_contract_version,
               check_contract_version)

#: The newest package format this reader implements.
SUPPORTED_TECHNOLOGY_PACKAGE_VERSION = "2.0"

#: The newest minor this reader implements of each major it takes. 1.5 is the last 1.x.
ACCEPTED_TECHNOLOGY_PACKAGE_VERSIONS = ("1.5", SUPPORTED_TECHNOLOGY_PACKAGE_VERSION)

#: The word of ``assembly_rules`` for the rules the ADK ships.
ADK_RULES = "adk"


class LaterKey(NamedTuple):
    """What the reader knows of a key that 1.0 did not have and an older reader skips."""

    #: The package format that added the key. One to obey that comes after the first of its
    #: major comes with ``requires_reader``.
    since: str
    #: Whether a tool must obey it. The others are for a report, or obeyed by this reader.
    obeyed: bool = True
    #: What an older tool would do, for the refusal of a package that states an older format.
    if_skipped: str = " An older tool would skip it."
    #: A value that asks nothing of a tool: with it, a tool that skips the key does the same.
    asks_nothing: Optional[str] = None


#: These keys by their dotted path in the manifest, those of 2.0 on.
LATER_KEYS: Dict[str, LaterKey] = {
    "assembly_rules": LaterKey(
        "2.0", if_skipped=" An older tool would skip it and use other distances.",
        asks_nothing=ADK_RULES),
    "outline_layer": LaterKey("2.0"),
    "attach.landings": LaterKey("2.0"),
    "requires_reader": LaterKey("2.0", obeyed=False),
    "external.not_described": LaterKey("2.0", obeyed=False, if_skipped=""),
}

#: The keys a tool must obey, which a caller names in ``obeys``.
OBEYED_KEYS: Tuple[str, ...] = tuple(key for key, known in LATER_KEYS.items() if known.obeyed)

_FLOOR = re.compile(r"[0-9]+\.[0-9]+")


class TechnologyPackageError(ChipletFormatError):
    """The package cannot be read, or a required set does not pass.

    ``message_id`` is stable and leads the message, so a log reader and a GUI
    can key on it without parsing prose.
    """

    def __init__(self, message_id: str, text: str):
        super().__init__(f"{message_id}: {text}")
        self.message_id = message_id
        self.text = text


class PackageVersion(NamedTuple):
    """The newest format this reader knows of the package's own major, whether the
    package is newer than that, and that major."""

    known: str
    newer: bool
    major: int


def check_package_version(path: Path, manifest: Dict[str, Any],
                          on_warn: Optional[Callable[[str], None]] = None) -> PackageVersion:
    """Hold the manifest read from ``path`` to the versions this reader takes, and each
    key a reader must obey to its guards. Before the schema is asked, since a package for
    a newer reader may hold what this schema refuses for another reason."""
    accepted = {_parsed(entry)[0]: entry for entry in ACCEPTED_TECHNOLOGY_PACKAGE_VERSIONS}
    if "schema_version" not in manifest:
        raise TechnologyPackageError("PACKAGE_SCHEMA_VERSION",
                                     f"{path}: missing required key: schema_version. Add the "
                                     'version the package was written for, for example "1.5".')
    try:
        stated = _parsed(check_contract_version(
            manifest.get("schema_version"), ACCEPTED_TECHNOLOGY_PACKAGE_VERSIONS,
            name=str(path), on_warn=on_warn))
    except ContractVersionError as exc:
        raise TechnologyPackageError("PACKAGE_SCHEMA_VERSION", str(exc)) from exc
    for key, later in LATER_KEYS.items():
        if _states(manifest, key) and stated < _parsed(later.since):
            raise TechnologyPackageError(
                "PACKAGE_SCHEMA_VERSION",
                f"{path}: {key} needs schema_version {later.since} or later, and this package "
                f"states {manifest['schema_version']}.{later.if_skipped} Raise schema_version to "
                f"{later.since}.")
    known, first = accepted[stated[0]], (stated[0], 0)
    floor = _reader_floor(path, manifest, stated, known) if "requires_reader" in manifest else first
    for key in OBEYED_KEYS:
        since = LATER_KEYS[key].since
        if _states(manifest, key) and floor < _parsed(since):
            raise TechnologyPackageError(
                "PACKAGE_SCHEMA_VERSION",
                f"{path}: a tool that does not know {key} must not read this package, so the "
                f'package needs requires_reader "{since}" or later. Add it beside schema_version.')
    return PackageVersion(known, stated > _parsed(known), stated[0])


def keys_to_obey(manifest: Dict[str, Any]) -> Tuple[str, ...]:
    """The keys that ``manifest`` states and the tools have to obey, without one whose value
    asks for nothing, such as ``assembly_rules`` that names the ADK's rules."""
    return tuple(key for key in OBEYED_KEYS if _states(manifest, key) and (
        LATER_KEYS[key].asks_nothing is None or manifest[key] != LATER_KEYS[key].asks_nothing))


def check_obeyed(path: Path, manifest: Dict[str, Any], obeys: Collection[str]) -> None:
    """Refuse the manifest read from ``path`` when it states a key a tool must obey that is
    not in ``obeys``: the keys the calling tool uses, and those it has no use for."""
    unknown = sorted(set(obeys) - set(OBEYED_KEYS))
    if unknown:
        raise ValueError(f"obeys names {', '.join(unknown)}; the keys a tool must obey are "
                         f"{', '.join(sorted(OBEYED_KEYS))}")
    for key in keys_to_obey(manifest):
        if key not in obeys:
            raise TechnologyPackageError(
                "PACKAGE_SCHEMA_VERSION",
                f"{path} states {key}, and this tool does not use it yet. It would go on "
                "without it and could use values that this interposer does not have. Use a newer "
                f"version of the tool. In the tool's code: use {key}, then name it in "
                f'load_manifest(..., obeys=("{key}",)).')


def _reader_floor(path: Path, manifest: Dict[str, Any], stated: Tuple[int, int],
                  known: str) -> Tuple[int, int]:
    """``requires_reader`` parsed, when it is a version above the first of the package's
    major, not above the package's own, and not above ``known``, the newest of that major
    this reader implements."""
    floor = manifest["requires_reader"]
    if not isinstance(floor, str) or not _FLOOR.fullmatch(floor):
        raise TechnologyPackageError(
            "PACKAGE_SCHEMA_INVALID",
            f"{path}: requires_reader {json.dumps(floor)} is not a version. Write it as "
            '"MAJOR.MINOR", for example "2.1".')
    if _parsed(floor) <= (stated[0], 0):
        raise TechnologyPackageError(
            "PACKAGE_SCHEMA_INVALID",
            f"{path}: requires_reader {floor} says nothing here, since every tool that reads a "
            f"package of {stated[0]}.x knows {stated[0]}.0. Leave requires_reader out.")
    if _parsed(floor) > stated:
        raise TechnologyPackageError(
            "PACKAGE_SCHEMA_INVALID",
            f"{path}: requires_reader {floor} is above this package's schema_version "
            f"{manifest['schema_version']}. A package never needs a newer reader than its own "
            "version. Lower requires_reader or raise schema_version.")
    if _parsed(floor) > _parsed(known):
        raise TechnologyPackageError(
            "PACKAGE_SCHEMA_VERSION",
            f"{path}: requires_reader: this package needs a reader of schema {floor} or later, "
            f"and this tool reads up to {known}. Use a newer version of the tool.")
    return _parsed(floor)


def major_of(manifest: Dict[str, Any]) -> int:
    """The major of the package format a loaded ``manifest`` states."""
    return _parsed(manifest["schema_version"])[0]


def _states(manifest: Dict[str, Any], key: str) -> bool:
    """Whether ``manifest`` states something at the dotted ``key``."""
    node: Any = manifest
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return True


def _parsed(version: str) -> Tuple[int, int]:
    """A version already known to be well formed, as numbers."""
    parsed = _parse_contract_version(version)
    assert parsed is not None, version
    return parsed
