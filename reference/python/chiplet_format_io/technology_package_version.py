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

#: The keys a reader must obey, by their dotted path in the manifest, with the package
#: format that added each. One added after 2.0 comes with ``requires_reader``.
OBEYED_SINCE: Dict[str, str] = {"assembly_rules": "2.0", "requires_reader": "2.0",
                                "outline_layer": "2.0", "attach.landings": "2.0"}

#: The keys below the top level that only a report uses, with the format that added each.
_REPORTED_SINCE: Dict[str, str] = {"external.not_described": "2.0"}

#: What an older reader would do besides skipping the key, for the refusal's text.
_IF_SKIPPED = {"assembly_rules": " and use other distances"}

#: The word of ``assembly_rules`` for the rules the ADK ships.
ADK_RULES = "adk"

#: A value that asks nothing of a tool: with it, a tool that skips the key does the same.
_ASKS_NOTHING = {"assembly_rules": ADK_RULES}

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
    for key, since in {**OBEYED_SINCE, **_REPORTED_SINCE}.items():
        if _states(manifest, key) and stated < _parsed(since):
            why = (f" An older tool would skip it{_IF_SKIPPED.get(key, '')}."
                   if key in OBEYED_SINCE else "")
            raise TechnologyPackageError(
                "PACKAGE_SCHEMA_VERSION",
                f"{path}: {key} needs schema_version {since} or later, and this package states "
                f"{manifest['schema_version']}.{why} Raise schema_version to {since}.")
    floor = _reader_floor(path, manifest, stated) if "requires_reader" in manifest else (0, 0)
    for key, since in OBEYED_SINCE.items():
        if _states(manifest, key) and _parsed(since) > (2, 0) and floor < _parsed(since):
            raise TechnologyPackageError(
                "PACKAGE_SCHEMA_VERSION",
                f"{path}: a tool that does not know {key} must not read this package, so the "
                f'package needs requires_reader "{since}" or later. Add it beside schema_version.')
    known = accepted[stated[0]]
    return PackageVersion(known, stated > _parsed(known), stated[0])


def keys_to_obey(manifest: Dict[str, Any]) -> Tuple[str, ...]:
    """The keys of ``OBEYED_SINCE`` that ``manifest`` states and the tools have to obey.
    ``requires_reader`` is obeyed by this reader, and ``assembly_rules`` that names the
    ADK's rules asks for nothing."""
    return tuple(key for key in OBEYED_SINCE
                 if key != "requires_reader" and _states(manifest, key)
                 and (key not in _ASKS_NOTHING or manifest[key] != _ASKS_NOTHING[key]))


def check_obeyed(path: Path, manifest: Dict[str, Any], obeys: Collection[str]) -> None:
    """Refuse the manifest read from ``path`` when it states a key a tool must obey that is
    not in ``obeys``: the keys the calling tool uses, and those it has no use for.
    ``requires_reader`` is obeyed here."""
    unknown = sorted(set(obeys) - set(OBEYED_SINCE))
    if unknown:
        raise ValueError(f"obeys names {', '.join(unknown)}; the keys a tool must obey are "
                         f"{', '.join(sorted(OBEYED_SINCE))}")
    for key in keys_to_obey(manifest):
        if key not in obeys:
            raise TechnologyPackageError(
                "PACKAGE_SCHEMA_VERSION",
                f"{path} states {key}, and this tool does not use it yet. It would go on "
                "without it and could use values that this interposer does not have. Use a newer "
                f"version of the tool. In the tool's code: use {key}, then name it in "
                f'load_manifest(..., obeys=("{key}",)).')


def _reader_floor(path: Path, manifest: Dict[str, Any], stated: Tuple[int, int]) -> Tuple[int, int]:
    """``requires_reader`` parsed, when it is a version above the first of the package's
    major, not above the package's own, and one this reader meets."""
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
    newest = ACCEPTED_TECHNOLOGY_PACKAGE_VERSIONS[-1]
    if _parsed(floor) > _parsed(newest):
        raise TechnologyPackageError(
            "PACKAGE_SCHEMA_VERSION",
            f"{path}: requires_reader: this package needs a reader of schema {floor} or later, "
            f"and this tool reads up to {newest}. Use a newer version of the tool.")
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
