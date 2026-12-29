# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Validator for technology packages (``schemas/technology_package.schema.json``).

A technology package is how a technology enters the flow as data: one manifest,
``libs.tech/adk/technology.json``, names the package's files, and the directory
tree that holds it is the package root. The validator answers one question per
capability set, A (geometry and assembly), B (automated design) and C
(analysis): does this package carry every fact the set needs? A technology is
offered only for the sets its package passes.

Two kinds of outcome, kept apart on purpose:

* **A refusal** stops the read: no manifest, a manifest that is not JSON, a
  schema major this reader does not accept, a manifest the schema rejects or that
  breaks a rule of the format it states, or a role this version does not model.
  Nothing about the sets can be said then.
* **A finding** fails a set and names the missing or wrong fact, where it is
  and a stable message id. Findings are collected, not raised one at a time, so
  a package author sees every gap in one run.

What is checked here, and what is not:

* Every member path is relative to the package root, has no ``..``, drive,
  ``~`` or variable, does not lead out of the root through a link, and names a
  file (or, for a folder member, a folder) that exists. A path that resolves
  elsewhere on another machine is the silent case this format exists to
  remove. The schema marks which strings are member paths, and the walk over
  them is derived from it, so a new member is covered without a new check.
* Each routing descriptor variant is bound by sha256, and its
  ``schema_version`` falls in the manifest's accepted range. The descriptor's
  own schema is interposer-pnr's and is enforced by its loader when it reads the
  file; this validator does not keep a second copy, reads only the keys it
  judges, and refuses to vouch for a shape it does not recognise.
* Names the manifest gives for layers are looked up in the package's layer
  sheet, so a pad layer that the sheet does not define fails set A here and not
  as an empty layer in some later GDS.
* ``escape_capacity``, when present, is held to its own facts: one entry per
  (method, crossing axis, supply), a method of ``attach``, a failing depth
  above the clean one, the edge load it derives from them, and the one routing
  variant it names, which routes with the multi-layer router (more than one
  route layer) and has a route layer on the axis. Its pitch is the method's,
  which only the interconnect method registry knows: given the registry
  (``methods=``), a different pitch is a finding; without it, the report notes
  the pitch as not checked, and the set's verdict carries the count.
* ``attach`` names methods of that registry, a separate package, so the ids
  are resolved only when the registry is given; ``seal_ring`` and ``pcells``
  name cells of a library that only a layout tool can open. The schema checks
  their shape and nothing more is checked.
* :func:`method_fab_params` reads a method's pad parameters from that registry
  under the names of contract 1.2, and refuses a method whose two names of one
  parameter give two values; :func:`load_method_pitches` applies it to every
  method that states pad parameters.
"""

from __future__ import annotations

import argparse
import functools
import json
import math
import re
import sys
import traceback
import warnings
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath
from typing import (Any, Callable, Collection, Dict, Iterator, List, NamedTuple, Optional, Sequence,
                    Tuple)

from . import ContractVersionWarning, _parse_contract_version, check_contract_version
from .die_contract import _read_packaged_schema
from .technology_package_assembly_rules import (SUPPORTED_ASSEMBLY_RULES_VERSION, AssemblyRules,
                                                read_rules_file)
from .technology_package_devices import check_devices
from .technology_package_landings import Landing, check_stated, read_landing
from .technology_package_routing import (RoutingChecks, _Unreadable, _Variant, _by_identity,
                                         _dig, _positive)
from .technology_package_version import (ACCEPTED_TECHNOLOGY_PACKAGE_VERSIONS, ADK_RULES,
                                         OBEYED_SINCE,
                                         SUPPORTED_TECHNOLOGY_PACKAGE_VERSION,
                                         PackageVersion, TechnologyPackageError, check_obeyed,
                                         check_package_version, keys_to_obey)

__all__ = [
    "MANIFEST_PATH",
    "SUPPORTED_TECHNOLOGY_PACKAGE_VERSION",
    "ACCEPTED_TECHNOLOGY_PACKAGE_VERSIONS",
    "SUPPORTED_ASSEMBLY_RULES_VERSION",
    "MODELLED_ROLES",
    "SET_MEMBERS",
    "OPTIONAL_MEMBERS",
    "MESSAGE_IDS",
    "SUPPORTED_METHODS_VERSION",
    "TechnologyPackageError",
    "AssemblyRules",
    "Landing",
    "Finding",
    "PackageReport",
    "manifest_path",
    "stated_keys",
    "load_manifest",
    "package_value",
    "package_member",
    "read_assembly_rules",
    "read_landing",
    "load_method_pitches",
    "FAB_PARAMS_RENAMED",
    "method_fab_params",
    "check_package",
    "validate_package",
    "main",
]

#: Where the manifest sits inside a package root.
MANIFEST_PATH = PurePosixPath("libs.tech/adk/technology.json")

TECHNOLOGY_PACKAGE_SCHEMA = "technology-package"

#: The package format from which ``carrier_devices`` needs ``manufacturing_grid_um``.
_GRID_SINCE = "1.3"

#: The keys a ``carrier_devices`` row gained after 1.2, by their path in the
#: row, with the package format that adds each. ``*`` is every name there.
_DEVICE_KEY_SINCE = {"pcell.fixed": "1.3", "derived": "1.4", "xschem": "1.4",
                     "derived.*.assumed": "1.5", "derived.*.backside": "1.5"}

#: The interconnect method registry minor this reader reads a method's pitch and
#: pad parameters from.
SUPPORTED_METHODS_VERSION = "1.2"

#: A method's pad parameters under the names of registry 1.2 -> (the 1.1 name
#: it replaces, the words a refusal uses for it). The old names stay required
#: through every 1.x, so a 1.1 reader keeps finding them; they go at 2.0.
_FAB_PARAMS = {
    "passivation_opening_um": ("passiv_opening_um", "passivation opening"),
    "pad_metal_enclosure_um": ("tm2_enclosure_um", "pad metal enclosure"),
}

#: New name -> the 1.1 name it replaces.
FAB_PARAMS_RENAMED = {new: old for new, (old, _) in _FAB_PARAMS.items()}

#: Roles this version validates. The die half of the format is a later minor.
MODELLED_ROLES = frozenset({"carrier"})

#: The members each capability set needs, for the carrier role. The schema
#: carries the same sets on each member (``x-capability-set``) and conformance
#: holds the two equal.
SET_MEMBERS: Dict[str, Tuple[str, ...]] = {
    "A": ("dbu_um", "manufacturing_grid_um", "layer_properties", "routing",
          "stack", "attach", "external", "occupied_pairs"),
    "B": ("drc", "fill", "seal_ring"),
    "C": ("routing", "em_limits"),
}

#: Members a set reads when present and does not need, with that set. Without
#: ``pcells`` the export draws vias and pads as rectangles from the descriptor;
#: without ``escape_capacity`` the bump planner says the escape is not measured;
#: without ``assembly_rules``, in a package of 1.x, the ADK's own rules are used;
#: without ``kicad_template`` the package has no KiCad view, which the report
#: notes, because the flow still writes a KiCad board.
OPTIONAL_MEMBERS: Dict[str, str] = {"pcells": "B", "escape_capacity": "A", "assembly_rules": "A",
                                    "outline_layer": "A",
                                    "kicad_template": "B", "adapters": "B",
                                    "default_top_cell": "B", "carrier_devices": "B"}

#: Every message id this module emits, its kind and what it means. A GUI or a
#: log reader keys on these, so an id is added here before it is used, and
#: never renamed. A refusal stops the read, a verdict is ``validate_package``
#: refusing a set that failed, a finding fails one set, and a note is said
#: without failing anything.
MESSAGE_IDS: Dict[str, Tuple[str, str]] = {
    "PACKAGE_MANIFEST_MISSING": ("refusal", "no manifest at libs.tech/adk/technology.json inside the root"),
    "PACKAGE_MANIFEST_UNREADABLE": ("refusal", "the manifest is not a JSON object"),
    "PACKAGE_SCHEMA_VERSION": ("refusal", "the manifest's schema_version is malformed, of another major, or older than a key it states, or asks for a newer reader"),
    "PACKAGE_SCHEMA_INVALID": ("refusal", "the manifest does not match the schema, or lacks what its format requires"),
    "PACKAGE_LANDINGS": ("refusal", "attach.landings does not describe the landing of each attach method, or not of the one asked for"),
    "PACKAGE_SCHEMA_ABSENT": ("refusal", "this installation cannot validate (schema or jsonschema missing)"),
    "PACKAGE_ROLE_NOT_MODELLED": ("refusal", "the manifest names a role this version does not model"),
    "PACKAGE_METHODS_UNREADABLE": ("refusal", "the interconnect method registry given cannot be read"),
    "PACKAGE_VALUE_MISSING": ("refusal", "the manifest states no text at a key a reader asked for"),
    "PACKAGE_METHODS_FAB_PARAMS_DISAGREE": ("refusal", "a method gives two values under the two names of one pad parameter"),
    "PACKAGE_METHODS_FAB_PARAMS_MISSING": ("refusal", "a method lacks the 1.x name of a pad parameter"),
    "PACKAGE_VALIDATOR_FAILED": ("refusal", "the validator itself failed; a defect to report, not a verdict"),
    "PACKAGE_SET_INCOMPLETE": ("verdict", "validate_package: a required set has findings"),
    "PACKAGE_MEMBER_ABSENT": ("finding", "a member the set needs is not declared"),
    "PACKAGE_MEMBER_PATH": ("finding", "a member path would not travel with the package"),
    "PACKAGE_MEMBER_MISSING": ("finding", "a member path names nothing, or the wrong kind of entry"),
    "PACKAGE_MEMBER_UNREADABLE": ("finding", "a member file cannot be read or parsed"),
    "PACKAGE_DIGEST_MISMATCH": ("finding", "a descriptor's bytes differ from the recorded sha256"),
    "PACKAGE_DEFAULT_VARIANT": ("finding", "default_variant is not one of the variants"),
    "PACKAGE_DEFAULT_METHOD": ("finding", "attach.default_method is not one of attach.methods"),
    "PACKAGE_OUTLINE_LAYER": ("finding", "the manifest and a profile name two layers for the outline"),
    "PACKAGE_DEFAULT_PROFILE": ("finding", "external.default_profile is not one of the methods' profiles"),
    "PACKAGE_DESCRIPTOR_VERSION": ("finding", "a descriptor's schema_version is absent or outside the accepted range"),
    "PACKAGE_DESCRIPTOR_READER": ("finding", "a descriptor's requires_reader names another major"),
    "PACKAGE_DESCRIPTOR_DISAGREES": ("finding", "a descriptor's dbu or grid differs from the manifest's"),
    "PACKAGE_DESCRIPTOR_NAME": ("finding", "two routing variants share one identity.name"),
    "PACKAGE_ASSEMBLY_RULES": ("finding", "the package's assembly rules file cannot be used as it is written"),
    "PACKAGE_STACK_KEY": ("finding", "the stack file lacks a positive number the consumers read"),
    "PACKAGE_LAYER_UNKNOWN": ("finding", "a layer name is not in the package's layer sheet"),
    "PACKAGE_PAIRS_DECLARED": ("finding", "occupied pairs are not measured"),
    "PACKAGE_RESISTANCE_MISSING": ("finding", "a routing layer or via has no resistance, or cannot be checked"),
    "PACKAGE_ESCAPE_KEY": ("finding", "two escape capacity entries share (method, crossing_axis, supply)"),
    "PACKAGE_ESCAPE_METHOD": ("finding", "an escape capacity entry's method is not an attach method"),
    "PACKAGE_ESCAPE_MEASURE": ("finding", "an entry's depths or derived edge load do not agree"),
    "PACKAGE_ESCAPE_AXIS": ("finding", "an entry's descriptor is not one multi-layer variant with a route layer on the axis"),
    "PACKAGE_ESCAPE_PITCH": ("finding", "an entry's pitch is not its method's pitch in the registry"),
    "PACKAGE_DEVICE_LAYER": ("finding", "a carrier device's terminal layer is not a metal of the stack file"),
    "PACKAGE_DEVICE_DEFAULT": ("finding", "a carrier device parameter's default is outside its range"),
    "PACKAGE_DEVICE_FIXED": ("finding", "a carrier device both fixes a cell argument and lets an entry set it"),
    "PACKAGE_DEVICE_ARG": ("finding", "a carrier device's refusal or derived value names a parameter the device does not have"),
    "PACKAGE_DEVICE_DC_GROUPS_FORM": ("finding", "a carrier device's dc_groups is not a list of terminal lists"),
    "PACKAGE_DEVICE_DC_GROUPS_TERMINAL": ("finding", "a carrier device's dc_groups names a terminal it does not have"),
    "PACKAGE_DEVICE_DC_GROUPS_OVERLAP": ("finding", "a carrier device terminal is in two dc_groups"),
    "PACKAGE_DEVICE_DC_GROUPS_SIZE": ("finding", "a carrier device dc_group has fewer than two terminals"),
    "PACKAGE_DEVICE_XSCHEM_TERMINAL": ("finding", "a carrier device's Xschem pins do not name each of its terminals once"),
    "PACKAGE_DEVICE_XSCHEM_PARAM": ("finding", "a carrier device's Xschem params do not name each of its parameters once"),
    "PACKAGE_DEVICE_XSCHEM_RESERVED": ("finding", "a carrier device's Xschem params use an attribute name that the tools write themselves"),
    "PACKAGE_DEVICE_XSCHEM_PIN": ("finding", "a carrier device's Xschem pins are not the pins of its symbol file"),
    "PACKAGE_PITCH_NOT_CHECKED": ("note", "no registry was given, so an entry's pitch was not checked"),
    "PACKAGE_EXTERNAL_NOT_DESCRIBED": ("note", "the carrier has a way out that this format does not describe yet"),
    "PACKAGE_NO_KICAD_VIEW": ("note", "the package has no KiCad view; the flow cannot run on it yet"),
}

#: The notes that stand for a fact the check could not decide. Another note
#: reports a fact it did decide, so it never makes a pass read as partial.
NOT_CHECKED_NOTES = frozenset({"PACKAGE_PITCH_NOT_CHECKED",
                               "PACKAGE_EXTERNAL_NOT_DESCRIBED"})

_SCHEMA_RESOURCE = "technology_package.schema.json"
_RULES_SCHEMA_RESOURCE = "rule_params.schema.json"

def _home_sets() -> Dict[str, str]:
    """The set a member's path and file findings go to: its first set. Set C
    reports an unreadable routing variant again, on its own terms."""
    homes = dict(OPTIONAL_MEMBERS)
    for set_name, members in SET_MEMBERS.items():
        for member in members:
            homes.setdefault(member, set_name)
    return homes


_HOME_SET = _home_sets()

#: The keys of an external method that name a layer of the layer sheet. Its
#: profiles and their default are files and ids, not layers.
_EXTERNAL_LAYER_ROLES = ("opening_layer", "pad_layer")


def _external_methods(external: Dict[str, Any]) -> Dict[str, Any]:
    """The connection methods of ``external``, without its default profile and without
    the sentence on what is not described. Every reader of ``external`` goes through here."""
    return {key: value for key, value in external.items()
            if key not in ("default_profile", "not_described")}

#: Keys of the stack file that consumers read for the body and the mount plane.
_STACK_KEYS = (("substrate", "thickness_um"), ("beol", "attachment_surface_z_um"))

#: The two schema definitions whose strings are member paths, and what each names.
_PATH_KINDS = {"#/$defs/member_path": "file", "#/$defs/member_folder": "folder"}

_DRIVE = re.compile(r"^[A-Za-z]:")


class Finding(NamedTuple):
    """One fact a set is missing or has wrong; ``where`` is a dotted manifest location."""

    message_id: str
    capability_set: str
    where: str
    text: str

    def line(self, path: Optional[Path] = None) -> str:
        """The finding on one line; ``path``, the manifest's, goes before its place."""
        kind = "note, " if MESSAGE_IDS[self.message_id][0] == "note" else ""
        where = self.where if path is None else f"{path}: {self.where}"
        return f"{self.message_id}: {kind}set {self.capability_set}, {where}: {self.text}"


class PackageReport(NamedTuple):
    """What a package passes: findings per set, empty for a passing set."""

    id: str
    root: str
    findings: Dict[str, List[Finding]]
    notes: List[Finding]

    def passes(self, set_name: str) -> bool:
        return not self.findings[set_name]

    def not_checked(self, set_name: str) -> int:
        """How many facts of the set were noted as not checked; a pass with
        any is not a plain pass."""
        return sum(1 for note in self.notes if note.capability_set == set_name
                   and note.message_id in NOT_CHECKED_NOTES)

    def verdict(self, set_name: str) -> str:
        """``set A: pass``, ``set A: fail``, or a pass with what it did not check."""
        word = "pass" if self.passes(set_name) else "fail"
        unchecked = self.not_checked(set_name)
        return f"set {set_name}: {word}" + (f", {unchecked} not checked" if unchecked else "")

    def failing(self, require: Sequence[str]) -> List[str]:
        """The sets of ``require`` that do not pass, in order."""
        return [name for name in _known_sets(require) if not self.passes(name)]

    def as_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "root": self.root,
            "sets": {
                name: {"passes": not found, "not_checked": self.not_checked(name),
                       "findings": [f._asdict() for f in found]}
                for name, found in self.findings.items()
            },
            "notes": [n._asdict() for n in self.notes],
            "refused": None,
        }


def _refused_report(root, message_id: str, text: str) -> Dict[str, Any]:
    """The report of a package that could not be judged, in the same envelope."""
    return {"id": None, "root": str(root), "sets": {}, "notes": [],
            "refused": {"message_id": message_id, "text": text}}


def _known_sets(require: Sequence[str]) -> Sequence[str]:
    unknown = sorted(set(require) - set(SET_MEMBERS))
    if unknown:
        raise ValueError(f"unknown capability set {', '.join(unknown)}")
    if not require:
        raise ValueError("no capability set is required")
    return require


def manifest_path(root) -> Path:
    """The manifest of the package rooted at ``root``."""
    return Path(root).joinpath(*MANIFEST_PATH.parts)


@functools.lru_cache(maxsize=None)
def _schema_text(resource: str = _SCHEMA_RESOURCE) -> str:
    text = _read_packaged_schema(resource)
    if text is None:
        raise TechnologyPackageError(
            "PACKAGE_SCHEMA_ABSENT",
            f"{resource} is not present in this installation of "
            "chiplet_format_io, so a package cannot be validated; refusing "
            "rather than passing on a partial check")
    return text


def _schema() -> Dict[str, Any]:
    return json.loads(_schema_text())


def _jsonschema():
    try:
        import jsonschema
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise TechnologyPackageError(
            "PACKAGE_SCHEMA_ABSENT",
            "jsonschema is required to validate a technology package (install "
            "chiplet-format-io[strict]); refusing rather than passing on a "
            "partial check") from exc
    return jsonschema


def _warn(text: str, on_warn: Optional[Callable[[str], None]]) -> None:
    """Deliver as :func:`check_contract_version` does: ``on_warn`` and the warnings channel."""
    if on_warn is not None:
        on_warn(text)
    warnings.warn(text, ContractVersionWarning, stacklevel=4)


def _read_manifest(root, on_warn: Optional[Callable[[str], None]]
                   ) -> Tuple[Path, Dict[str, Any], PackageVersion]:
    """The manifest file of the package at ``root``, its object and its version, which
    this reader takes; nothing else of it is checked."""
    path = manifest_path(root)
    if not path.is_file():
        raise TechnologyPackageError(
            "PACKAGE_MANIFEST_MISSING",
            f"{path} does not exist; a technology package is a directory tree "
            f"with its manifest at {MANIFEST_PATH}")
    try:
        path.resolve().relative_to(Path(root).resolve())
    except ValueError:
        raise TechnologyPackageError(
            "PACKAGE_MANIFEST_MISSING",
            f"{path} leads out of the package root through a link; the manifest "
            "is part of the package it describes") from None
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TechnologyPackageError(
            "PACKAGE_MANIFEST_UNREADABLE", f"{path}: {exc}") from exc
    if not isinstance(manifest, dict):
        raise TechnologyPackageError(
            "PACKAGE_MANIFEST_UNREADABLE", f"{path}: the manifest is not a JSON object")
    return path, manifest, check_package_version(path, manifest, on_warn)


def stated_keys(root, *, on_warn: Optional[Callable[[str], None]] = None) -> Tuple[str, ...]:
    """The keys the package at ``root`` states and a tool must obey, for a program that
    starts other tools: it asks each of them for the keys it obeys before it loads the
    package. Empty for a package of 1.x. A program that loads the package as well gives
    ``on_warn`` to one of the two calls, since both report a newer minor."""
    return keys_to_obey(_read_manifest(root, on_warn)[1])


def load_manifest(root, *, obeys: Collection[str] = (),
                  on_warn: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """Read and schema-check the manifest of the package at ``root``.

    ``obeys`` names the keys of ``OBEYED_SINCE`` the calling tool uses, and those it has no
    use for. A package that states another of them is refused, so a tool that takes this
    reader and does not use ``assembly_rules`` stops, and does not work with the ADK's
    distances in silence.

    Raises :class:`TechnologyPackageError` for every refusal listed in the
    module docstring. A manifest at a higher minor of the supported major is
    read with its unknown top-level members ignored and reported, as the
    version policy reports them for every governed document. Only the top level
    is opened: the members are closed objects, so a key added inside one needs
    this reader's next minor. A die contract's per-node rules would be
    machinery a manifest of a dozen members does not need. The one exception is
    a derived value of a carrier device (:func:`_open_derived`).
    """
    path, manifest, version = _read_manifest(root, on_warn)
    known_version, newer = version.known, version.newer
    check_obeyed(path, manifest, obeys)
    if version.major >= 2:
        check_stated(path, manifest)
    if isinstance(manifest.get("assembly_rules"), dict) and "adapters" not in manifest:
        raise TechnologyPackageError(
            "PACKAGE_SCHEMA_INVALID",
            f"{path}: assembly_rules needs adapters beside it. A tool compares the interposer "
            "adapter in use with the one named there before it uses these rules.")

    schema = _schema()
    # Only a higher minor may carry members this reader does not know; an
    # older minor is read by this minor's schema, whose additions are optional.
    if newer:
        known = schema["properties"]
        for key in sorted(set(manifest) - set(known)):
            _warn(f"{path}: member {key!r} is not known to technology package "
                  f"{known_version} and is ignored", on_warn)
        manifest = {k: v for k, v in manifest.items() if k in known}
        _open_derived(schema)
    errors = sorted(_jsonschema().Draft202012Validator(schema).iter_errors(manifest),
                    key=lambda e: list(map(str, e.absolute_path)))
    if errors:
        where = "/".join(str(p) for p in errors[0].absolute_path) or "(top level)"
        raise TechnologyPackageError(
            "PACKAGE_SCHEMA_INVALID",
            f"{path}: {where}: {errors[0].message}"
            + (f" (and {len(errors) - 1} more)" if len(errors) > 1 else ""))

    if newer:
        _report_new_derived(path, manifest, known_version, on_warn)
    _check_carrier_devices_format(path, manifest)

    unmodelled = sorted(set(manifest["roles"]) - MODELLED_ROLES)
    if unmodelled:
        raise TechnologyPackageError(
            "PACKAGE_ROLE_NOT_MODELLED",
            f"{path}: role {', '.join(unmodelled)} is not modelled by technology "
            f"package {known_version}; only "
            f"{', '.join(sorted(MODELLED_ROLES))} is")
    return manifest


def _derived_schema(schema: Dict[str, Any]) -> Dict[str, Any]:
    """The node of ``schema`` that one entry of a device's ``derived`` meets."""
    return schema["$defs"]["carrier_device"]["properties"]["derived"]["additionalProperties"]


def _open_derived(schema: Dict[str, Any]) -> None:
    """Let ``schema`` take what a newer format adds to a derived value: another
    key, and another word for ``backside``."""
    value = _derived_schema(schema)
    value["additionalProperties"] = True
    value["properties"]["backside"] = {"type": "string"}


def _report_new_derived(path: Path, manifest: Dict[str, Any], known_version: str,
                        on_warn: Optional[Callable[[str], None]]) -> None:
    """Report each key of a derived value, and each word for ``backside``, that
    only a newer format has. They stay in ``manifest``, for the tool that shows
    the value: they may say when it holds."""
    known = _derived_schema(_schema())["properties"]
    for name, row in sorted((manifest.get("carrier_devices") or {}).items()):
        for value, stated in sorted(row.get("derived", {}).items()):
            new = {key: key for key in stated if key not in known}
            word = stated.get("backside")
            if word is not None and word not in known["backside"]["enum"]:
                new["backside"] = f"backside {word!r}"
            for key in sorted(new):
                _warn(f"{path}: carrier_devices.{name}.derived.{value}.{new[key]} is not known "
                      f"to technology package {known_version}", on_warn)


def _stated_at(row: Any, keys: Sequence[str]) -> Optional[str]:
    """The path in ``row`` where ``keys`` leads to a value, or None. A ``*``
    stands for every name at its place, and the first in order answers."""
    if not keys:
        return None if row is None else ""
    if not isinstance(row, dict):
        return None
    for name in sorted(row) if keys[0] == "*" else keys[:1]:
        rest = _stated_at(row.get(name), keys[1:])
        if rest is not None:
            return f"{name}.{rest}" if rest else name
    return None


def _check_carrier_devices_format(path: Path, manifest: Dict[str, Any]) -> None:
    """What the package format says of ``carrier_devices``: a row states a key
    only from the format that adds it, and from 1.3 on a package with devices
    states the grid their positions are checked against. JSON as Python reads
    it may hold NaN or Infinity, which the schema lets through."""
    devices = manifest.get("carrier_devices")
    if not devices:
        return
    version = manifest["schema_version"]
    stated = _parse_contract_version(version)
    # The newest first, so that the format a refusal names takes every key of the package.
    for key, since in sorted(_DEVICE_KEY_SINCE.items(), reverse=True,
                             key=lambda row: _parse_contract_version(row[1])):
        # A reader of an older format refuses the key by its schema, so a package
        # that states one would be read here and refused there.
        if stated >= _parse_contract_version(since):
            continue
        for name, row in sorted(devices.items()):
            stated_at = _stated_at(row, key.split("."))
            if stated_at is not None:
                raise TechnologyPackageError(
                    "PACKAGE_SCHEMA_VERSION",
                    f"{path}: carrier_devices.{name}.{stated_at} needs package format "
                    f"{since}, and this package states {version}. Set its "
                    f'schema_version to "{since}".')
    if stated < _parse_contract_version(_GRID_SINCE):
        return
    if not _finite(manifest.get("manufacturing_grid_um", math.nan)):
        raise TechnologyPackageError(
            "PACKAGE_SCHEMA_INVALID",
            f"{path}: from package format {_GRID_SINCE} on, a package with "
            "carrier_devices needs a manufacturing_grid_um above 0. The positions of the "
            "devices are checked against that grid. Set it to the manufacturing grid of the "
            "process, such as 0.005.")
    for name, row in sorted(devices.items()):
        for argument, value in sorted(row["pcell"].get("fixed", {}).items()):
            if isinstance(value, float) and not _finite(value):
                raise TechnologyPackageError(
                    "PACKAGE_SCHEMA_INVALID",
                    f"{path}: carrier_devices.{name}.pcell.fixed.{argument} is {value}. "
                    "Set it to a finite number.")


def _finite(number: float) -> bool:
    """False for NaN and the infinities; an integer of any size is finite."""
    return -math.inf < number < math.inf


def package_value(manifest: Dict[str, Any], key: str, *, root) -> str:
    """The text ``manifest`` states at the dotted ``key``, such as
    ``external.wire_bond.pad_layer``; ``manifest`` is the one read from the
    package at ``root`` (:func:`load_manifest`).

    Refused with ``PACKAGE_VALUE_MISSING``, naming the key, the package and its
    manifest, when a part of the path is absent or not an object, or the value
    is not a non-empty string. The caller says what needed the value and what
    to do; this reader is the one every tool asks, so the refusal is the same
    whichever tool needed the key.
    """
    found: Any = manifest
    for part in key.split("."):
        found = found.get(part) if isinstance(found, dict) else None
    if not isinstance(found, str) or not found:
        raise TechnologyPackageError(
            "PACKAGE_VALUE_MISSING",
            f"where={key}: the package {manifest.get('id')} at {root} names no {key} "
            f"in {manifest_path(root)}")
    return found


def package_member(root, manifest: Dict[str, Any], key: str) -> Path:
    """The path of the file or folder ``manifest`` names at the dotted ``key``, such as
    ``drc.runner``; ``manifest`` is the one read from the package at ``root``.

    Refused as :func:`package_value` does when the manifest names none, and with the
    message id :func:`check_package` reports for it when the path would not travel with
    the package, leads out of it or is not there. So a tool never opens a file that is
    not the package's own. Whether a file or a folder is meant is the schema's to say; a
    key that is no path there is a mistake in the calling tool (ValueError).
    """
    raw = package_value(manifest, key, root=root)
    top, schema = key.split(".")[0], _schema()
    kinds = {where: kind for where, _, kind in _member_paths(
        manifest[top], schema["properties"].get(top, {}), schema["$defs"], top)}
    if key not in kinds:
        raise ValueError(f"{key} is not the path of a member of a technology package")
    path, (message_id, reason) = _resolve(Path(root), raw, kinds[key])
    if path is None:
        raise TechnologyPackageError(message_id, f"{manifest_path(root)}: {key}: {raw!r} {reason}")
    return path


def read_assembly_rules(root, manifest: Dict[str, Any], *,
                        on_warn: Optional[Callable[[str], None]] = None
                        ) -> Optional[AssemblyRules]:
    """The assembly rules the package at ``root`` states for itself, or None when the ADK's
    own are used: the package says so (``ADK_RULES``), or is of 1.x, which cannot state
    any. ``manifest`` is the one read from it.

    A file that is named and cannot be used is refused with the message id
    :func:`check_package` reports for it, and never reads as no file.
    """
    if manifest.get("assembly_rules", ADK_RULES) == ADK_RULES:
        return None
    path = package_member(root, manifest, "assembly_rules.path")
    return read_rules_file(path, manifest["assembly_rules"]["path"],
                           json.loads(_schema_text(_RULES_SCHEMA_RESOURCE)),
                           pads="wire_bond" in manifest.get("external", {}),
                           on_warn=on_warn)


def load_method_pitches(path, *, on_warn: Optional[Callable[[str], None]] = None
                        ) -> Dict[str, Optional[float]]:
    """Each method's pitch (``pitch_rules.IXN_pitch``) from an interconnect
    method registry, None where the registry states none. Raises
    :class:`TechnologyPackageError` when the registry cannot be read, or when a
    method's pad parameters have no single reading (:func:`method_fab_params`)."""
    path = Path(path)
    try:
        registry = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(registry, dict) or not isinstance(registry.get("methods"), dict):
            raise ValueError("not a registry: no methods object")
        check_contract_version(registry.get("schema_version"), SUPPORTED_METHODS_VERSION,
                               name=str(path), on_warn=on_warn)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        # json.JSONDecodeError and ContractVersionError are both ValueErrors.
        raise TechnologyPackageError("PACKAGE_METHODS_UNREADABLE", f"{path}: {exc}") from exc
    pitches: Dict[str, Optional[float]] = {}
    for method, spec in registry["methods"].items():
        if isinstance(spec, dict) and "fab_params" in spec:
            method_fab_params(method, spec, where=str(path))
        pitch = _dig(spec, ("pitch_rules", "IXN_pitch"))
        pitches[method] = pitch if _positive(pitch) else None
    return pitches


def method_fab_params(method: str, spec: Dict[str, Any], *, where: str) -> Dict[str, Any]:
    """A method's pad parameters (``fab_params``) under the names of registry
    1.2, ``passivation_opening_um`` and ``pad_metal_enclosure_um``.

    A 1.2 method may state a parameter under both names, and the 1.1 name is
    required through every 1.x. A method whose two names give two values has
    no single reading and is refused here, since the schema cannot compare two
    values (docs/VERSION_POLICY.md, Deprecating a key). ``where`` names the
    registry in the refusal. Anything that is not a method object reads as a
    method without pad parameters. Raises :class:`TechnologyPackageError`.
    """
    fab_params = spec.get("fab_params") if isinstance(spec, dict) else None
    if not isinstance(fab_params, dict):
        fab_params = {}
    params: Dict[str, Any] = {}
    for new, (old, words) in _FAB_PARAMS.items():
        if old not in fab_params:
            if new in fab_params:
                raise TechnologyPackageError(
                    "PACKAGE_METHODS_FAB_PARAMS_MISSING",
                    f"{where}: method {method} has no fab_params.{old}. Interconnect "
                    f"methods 1.x keeps the old name beside {new}, so that readers older "
                    f"than 1.2 still find it. Add it with the same value.")
            raise TechnologyPackageError(
                "PACKAGE_METHODS_FAB_PARAMS_MISSING",
                f"{where}: method {method} has no {words}: "
                f"fab_params.{old} and {new} are both missing. Add both, with the "
                f"same value.")
        if new in fab_params and fab_params[new] != fab_params[old]:
            raise TechnologyPackageError(
                "PACKAGE_METHODS_FAB_PARAMS_DISAGREE",
                f"{where}: method {method} gives {old} {fab_params[old]} and {new} "
                f"{fab_params[new]}. Since interconnect methods 1.2 these are two names "
                f"for one value, so the file has no single reading. Make them equal.")
        params[new] = fab_params.get(new, fab_params[old])
    return params


# --- member paths -------------------------------------------------------------

def _member_paths(value: Any, node: Dict[str, Any], defs: Dict[str, Any],
                  where: str) -> Iterator[Tuple[str, str, str]]:
    """Yield ``(where, raw, kind)`` for every member path in a schema-valid ``value``."""
    ref = node.get("$ref")
    if ref in _PATH_KINDS:
        yield where, value, _PATH_KINDS[ref]
        return
    if ref:
        node = defs[ref.rsplit("/", 1)[1]]
    for branch in node.get("oneOf", ()):
        if isinstance(value, dict) and branch.get("type") == "object":
            yield from _member_paths(value, branch, defs, where)
    if isinstance(value, list) and isinstance(node.get("items"), dict):
        for k, item in enumerate(value):
            yield from _member_paths(item, node["items"], defs, f"{where}[{k}]")
    if isinstance(value, dict):
        props = node.get("properties", {})
        extra = node.get("additionalProperties")
        for key, item in sorted(value.items()):
            sub = props.get(key, extra if isinstance(extra, dict) else None)
            if sub is not None:
                yield from _member_paths(item, sub, defs, f"{where}.{key}")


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


def _resolve(root: Path, raw: str, kind: str) -> Tuple[Optional[Path], Tuple[str, str]]:
    """A member's path inside ``root``, or None and (message id, reason)."""
    reason = _unportable(raw)
    if reason:
        return None, ("PACKAGE_MEMBER_PATH", reason)
    path = root.joinpath(*PurePosixPath(raw).parts)
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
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


class _Checker(RoutingChecks):
    """Collects the findings of one package.

    The order in :meth:`run` is the data flow: member paths are resolved once,
    the routing descriptors are read once from them, and each check after that
    reads those results and records under its own set.
    """

    def __init__(self, root: Path, manifest: Dict[str, Any],
                 pitches: Optional[Dict[str, Optional[float]]] = None,
                 on_warn: Optional[Callable[[str], None]] = None):
        self.root = root
        self.pitches = pitches
        self.on_warn = on_warn
        self.notes: List[Finding] = []
        self.real_root = root.resolve()
        self.manifest = manifest
        self.findings: Dict[str, List[Finding]] = {name: [] for name in SET_MEMBERS}
        self.files: Dict[str, Path] = {}
        #: The stack file as the stack check read it, None until then or when unreadable.
        self.stack: Optional[Dict[str, Any]] = None

    def add(self, message_id: str, set_name: str, where: str, text: str) -> None:
        self.findings[set_name].append(Finding(message_id, set_name, where, text))

    def note(self, message_id: str, set_name: str, where: str, text: str) -> None:
        self.notes.append(Finding(message_id, set_name, where, text))

    def run(self) -> None:
        self.check_absent()
        self.resolve_member_paths()
        variants = self.read_variants()
        names = _by_identity(variants)
        self.check_layer_sheet()
        self.check_stack()
        self.check_pairs()
        self.check_assembly_rules()
        self.check_default_method()
        self.check_outline()
        self.check_not_described()
        self.check_default_profile()
        self.check_routing(variants, names)
        self.check_resistances(variants)
        self.check_escape(variants, names)
        self.check_em_limits()
        self.check_kicad_view(variants)
        check_devices(self.manifest.get("carrier_devices"), self.stack, self.files, self.add)

    def check_absent(self) -> None:
        for set_name, members in SET_MEMBERS.items():
            for member in members:
                if member not in self.manifest:
                    self.add("PACKAGE_MEMBER_ABSENT", set_name, member,
                             "the manifest does not declare it")

    # Paths, for every set --------------------------------------------------

    def resolve_member_paths(self) -> None:
        schema = _schema()
        for key, value in sorted(self.manifest.items()):
            node = schema["properties"].get(key, {})
            for where, raw, kind in _member_paths(value, node, schema["$defs"], key):
                path, problem = _resolve(self.root, raw, kind)
                if path is not None:
                    self.files[where] = path
                else:
                    self.add(problem[0], _HOME_SET[key], where, f"{raw!r} {problem[1]}")

    def json_file(self, member: str, where: str) -> Optional[Dict[str, Any]]:
        """The JSON object at a resolved path of ``member``, or None with a finding."""
        path = self.files.get(where)
        if path is None:
            return None
        set_name = _HOME_SET[member]
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            self.add("PACKAGE_MEMBER_UNREADABLE", set_name, where, str(exc))
            return None
        if not isinstance(data, dict):
            self.add("PACKAGE_MEMBER_UNREADABLE", set_name, where, "not a JSON object")
            return None
        return data

    # Defaults a new system file takes (set A, since 1.1) ----------------------

    def check_default_method(self) -> None:
        attach = self.manifest.get("attach") or {}
        default = attach.get("default_method")
        if default is not None and default not in attach["methods"]:
            self.add("PACKAGE_DEFAULT_METHOD", "A", "attach.default_method",
                     f"{default!r} is not one of the attach methods "
                     f"({', '.join(attach['methods'])})")

    def check_outline(self) -> None:
        """The profiles name the outline's layer too, for the readers of the terminals."""
        layer = self.manifest.get("outline_layer")
        if layer is None:
            return
        external = self.manifest.get("external") or {}
        for method, spec in sorted(_external_methods(external).items()):
            for name in sorted(spec.get("profiles", {})):
                profile = self.json_file("external", f"external.{method}.profiles.{name}")
                stated = _dig(profile or {}, ("gds_layers", "boundary"))
                if isinstance(stated, str) and stated.split(".", 1)[0] != layer:
                    self.add("PACKAGE_OUTLINE_LAYER", "A", "outline_layer",
                             f"The package names two layers for its outline: {layer} in "
                             f"technology.json and {stated.split('.', 1)[0]} in the wire-bond "
                             f"profile {name}. Name the same layer in both.")

    def check_not_described(self) -> None:
        sentence = (self.manifest.get("external") or {}).get("not_described")
        if sentence is not None:
            self.note("PACKAGE_EXTERNAL_NOT_DESCRIBED", "A", "external.not_described",
                      "This interposer has a way out that the package format cannot describe "
                      f"yet, so it was not checked: {sentence}")

    def check_default_profile(self) -> None:
        """One default across the methods. While only wire_bond is modelled,
        a profile id is unique across methods by construction."""
        external = self.manifest.get("external") or {}
        default = external.get("default_profile")
        profiles = {pid for spec in _external_methods(external).values()
                    for pid in spec.get("profiles", {})}
        if default is not None and default not in profiles:
            self.add("PACKAGE_DEFAULT_PROFILE", "A", "external.default_profile",
                     f"{default!r} is not one of the profiles "
                     f"({', '.join(sorted(profiles)) or 'none listed'})")

    # Layer sheet, stack and pairs (set A) -------------------------------------

    def check_layer_sheet(self) -> None:
        lyp = self.files.get("layer_properties.lyp")
        named = {f"external.{method}.{role}": spec[role] for method, spec
                 in sorted(_external_methods(self.manifest.get("external") or {}).items())
                 for role in _EXTERNAL_LAYER_ROLES}
        if "outline_layer" in self.manifest:
            named["outline_layer"] = self.manifest["outline_layer"]
        if lyp is None or not named:
            return
        try:
            tree = ET.parse(lyp)
        except (OSError, ET.ParseError) as exc:
            self.add("PACKAGE_MEMBER_UNREADABLE", "A", "layer_properties.lyp", str(exc))
            return
        # A layer's name is the part before its purpose: "Metal.drawing" is "Metal".
        layers = {name.strip().split(".", 1)[0]
                  for name in (p.findtext("name") for p in tree.getroot().iter("properties"))
                  if name}
        for where, name in named.items():
            if name not in layers:
                self.add("PACKAGE_LAYER_UNKNOWN", "A", where,
                         f"The package names {name} as the layer of its outline, but its layer "
                         f"file {self.manifest['layer_properties']['lyp']} has no such layer."
                         if where == "outline_layer" else
                         f"{name!r} is not a layer of the package's layer sheet")

    def check_stack(self) -> None:
        stack = self.json_file("stack", "stack.path")
        self.stack = stack
        if stack is None:
            return
        for keys in _STACK_KEYS:
            if not _positive(_dig(stack, keys)):
                self.add("PACKAGE_STACK_KEY", "A", "stack.path",
                         f"{self.manifest['stack']['path']} has no positive number "
                         f"at {'.'.join(keys)}")

    def check_pairs(self) -> None:
        pairs = self.manifest.get("occupied_pairs")
        if pairs is not None and (pairs["state"] != "measured" or not pairs.get("measured_by")):
            self.add("PACKAGE_PAIRS_DECLARED", "A", "occupied_pairs",
                     "set A needs the pairs measured, with measured_by naming the run or test")

    # Assembly rules of the carrier's own (set A, optional, since 2.0) ----------

    def check_assembly_rules(self) -> None:
        if "assembly_rules.path" not in self.files:
            return  # the ADK's rules, or its path already has a finding
        try:
            read_assembly_rules(self.root, self.manifest, on_warn=self.on_warn)
        except TechnologyPackageError as exc:
            self.add(exc.message_id, "A", "assembly_rules.path", exc.text)

    # EM limits (set C) ---------------------------------------------------------

    def check_em_limits(self) -> None:
        self.json_file("em_limits", "em_limits.path")

    # KiCad view (set B, optional) ----------------------------------------------

    def check_kicad_view(self, variants: Dict[str, _Variant]) -> None:
        """Notes a KiCad view that is absent or not whole. The view is the
        template and a KiCad layer on every routing layer; without both the
        flow cannot write its KiCad board, though no set needs either."""
        if "kicad_template" not in self.manifest:
            self.note("PACKAGE_NO_KICAD_VIEW", "B", "kicad_template",
                      _no_kicad_view(self.root, "kicad_template"))
            return
        for variant, descriptor in sorted(variants.items()):
            if isinstance(descriptor, _Unreadable):
                continue
            for k, layer in enumerate(descriptor.get("routing_layers") or ()):
                layer = layer if isinstance(layer, dict) else {}
                if not layer.get("kicad_copper_layer"):
                    name = layer.get("emitter_name", f"routing_layers[{k}]")
                    self.note("PACKAGE_NO_KICAD_VIEW", "B",
                              f"routing.variants.{variant}.routing_layers[{k}]",
                              _no_kicad_view(self.root,
                                             f"layers[{name}].kicad_copper_layer"))


def _no_kicad_view(root: Path, missing: str) -> str:
    return (f"{root}: this technology package has no KiCad view ({missing} is not set). "
            "The package checks pass without one, but the flow still writes a KiCad board, "
            "so packaging-flow refuses to run on this technology. To run the flow on it, add "
            "kicad_template and a kicad_copper_layer for every routing layer.")


# --- entry points -------------------------------------------------------------

def check_package(root, *, methods=None,
                  on_warn: Optional[Callable[[str], None]] = None) -> PackageReport:
    """Validate the package at ``root`` and report every set, without raising
    for a set that fails. A refusal (see the module docstring) still raises.
    ``methods`` is the path of an interconnect method registry, read for the
    pitches ``escape_capacity`` is held to."""
    root = Path(root)
    manifest = load_manifest(root, obeys=OBEYED_SINCE, on_warn=on_warn)
    pitches = load_method_pitches(methods, on_warn=on_warn) if methods is not None else None
    checker = _Checker(root, manifest, pitches, on_warn)
    checker.run()
    return PackageReport(manifest["id"], str(root), checker.findings, checker.notes)


def validate_package(root, *, require: Sequence[str] = ("A", "B"), methods=None,
                     on_warn: Optional[Callable[[str], None]] = None) -> PackageReport:
    """Like :func:`check_package`, but refuse unless every set in ``require``
    passes, naming every finding of those sets."""
    _known_sets(require)
    report = check_package(root, methods=methods, on_warn=on_warn)
    failing = report.failing(require)
    if failing:
        raise TechnologyPackageError(
            "PACKAGE_SET_INCOMPLETE",
            f"package {report.id!r} at {root} does not pass set {', '.join(failing)}:\n  "
            + "\n  ".join(f.line() for name in failing for f in report.findings[name]))
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    """``python -m chiplet_format_io.technology_package ROOT``.

    Exit 0 when every required set passes, 1 when one does not, 2 when the
    package is refused before any set can be judged, 3 when the validator
    itself fails. Notes, findings and the set verdicts go to stdout, warnings
    and a refusal to stderr; ``--report`` writes the same as JSON in every
    case, with ``refused`` set when nothing could be judged.
    """
    parser = argparse.ArgumentParser(
        prog="python -m chiplet_format_io.technology_package",
        description="Validate a technology package and report its capability sets.")
    parser.add_argument("root", help=f"package root, the tree holding {MANIFEST_PATH}")
    parser.add_argument("--require", default="A,B",
                        help="sets that must pass, comma separated (default A,B)")
    parser.add_argument("--methods", help="interconnect method registry (interconnect_methods.json), "
                                          "to check escape capacity pitches against")
    parser.add_argument("--report", help="write the report as JSON to this file")
    args = parser.parse_args(argv)
    require = [s for s in args.require.split(",") if s]
    try:
        _known_sets(require)
    except ValueError as exc:
        parser.error(str(exc))

    def write(data: Dict[str, Any]) -> None:
        if args.report:
            Path(args.report).write_text(json.dumps(data, indent=2) + "\n")

    try:
        with warnings.catch_warnings():
            # on_warn prints each warning already; the channel would print it twice.
            warnings.simplefilter("ignore", ContractVersionWarning)
            report = check_package(
                args.root, methods=args.methods,
                on_warn=lambda text: print(f"PACKAGE_WARNING: {text}", file=sys.stderr))
    except TechnologyPackageError as exc:
        print(exc, file=sys.stderr)
        write(_refused_report(args.root, exc.message_id, exc.text))
        return 2
    except Exception as exc:  # a defect here must not read as a failing set
        traceback.print_exc()
        text = f"{type(exc).__name__}: {exc}"
        print(f"PACKAGE_VALIDATOR_FAILED: {text}", file=sys.stderr)
        write(_refused_report(args.root, "PACKAGE_VALIDATOR_FAILED", text))
        return 3
    path = manifest_path(args.root)
    for note in report.notes:
        print(note.line(path))
    for name in SET_MEMBERS:
        for finding in report.findings[name]:
            print(finding.line(path))
        print(report.verdict(name))
    write(report.as_dict())
    return 1 if report.failing(require) else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
