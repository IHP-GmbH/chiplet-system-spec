# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The routing descriptors of a technology package, and the escape capacity
measured with them: read once, judged by sets A and C.

:class:`RoutingChecks` holds the part of the package check that opens the
descriptors a manifest binds. :mod:`.technology_package` mixes it into its
checker, which supplies ``manifest``, ``files``, ``pitches``, ``add``,
``note`` and ``json_file``; ``run()`` there stays the one data flow. Nothing
here is public: the module only keeps the package check under one file's
reach.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Union

from . import _parse_contract_version
from .die_contract import digest_file



def _dig(data: Any, keys: Sequence[str]) -> Any:
    for key in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def _route_layers(descriptor: Dict[str, Any]) -> List[str]:
    """The descriptor's ``routability.route_layers`` names; empty when absent."""
    route = _dig(descriptor, ("routability", "route_layers"))
    return [name for name in route if isinstance(name, str)] if isinstance(route, list) else []


def _axis_layers(descriptor: Dict[str, Any], axis: str) -> List[str]:
    """The descriptor's route layers whose preferred direction is ``axis``."""
    layers = descriptor.get("routing_layers")
    if not isinstance(layers, list):
        return []
    direction = {layer.get("abstract_name"): layer.get("preferred_direction")
                 for layer in layers
                 if isinstance(layer, dict) and isinstance(layer.get("abstract_name"), str)}
    return [name for name in _route_layers(descriptor) if direction.get(name) == axis.upper()]


def _finite(value: Any) -> bool:
    """A number that a float holds; a bool is not a number here."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an int beyond the float range
        return False


def _positive(value: Any) -> bool:
    return _finite(value) and value > 0


def _same(a: float, b: float) -> bool:
    """Equal within the 1e-9 relative the escape capacity contract states."""
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=0.0)


def _measure_problems(entry: Dict[str, Any]) -> List[str]:
    """What disagrees among an escape capacity entry's own numbers; empty when nothing does."""
    clean, failing = entry["depth_clean"], entry["depth_failing"]
    pitch, load = entry["pitch_um"], entry["edge_load_per_mm"]
    if not all(_finite(v) for v in (clean, failing, pitch, load)):
        return ["a depth, the pitch or the edge load is too large to be a measured value"]
    problems = []
    if failing <= clean:
        problems.append(f"depth_failing {failing} is not above depth_clean {clean}")
    derived = float(clean) * 1000 / pitch
    if not _same(load, derived):
        problems.append(f"edge_load_per_mm is {load!r}, depth_clean x 1000 / pitch_um is "
                        f"{derived!r}; the entry was edited by hand")
    return problems


class _Unreadable(NamedTuple):
    """A routing variant this reader cannot vouch for, and why (set A says how)."""

    reason: str


_Variant = Union[Dict[str, Any], _Unreadable]


def _by_identity(variants: Dict[str, _Variant]) -> Dict[str, List[str]]:
    """The readable variants under each ``identity.name`` they carry."""
    names: Dict[str, List[str]] = {}
    for variant, descriptor in sorted(variants.items()):
        if not isinstance(descriptor, _Unreadable):
            name = _dig(descriptor, ("identity", "name"))
            if isinstance(name, str):
                names.setdefault(name, []).append(variant)
    return names


class RoutingChecks:
    """The descriptor and escape capacity checks of :class:`._Checker`."""

    # Routing descriptors: read once, judged by sets A and C -------------------

    def read_variants(self) -> Dict[str, _Variant]:
        if "routing" not in self.manifest:
            return {}
        variants: Dict[str, _Variant] = {}
        for variant, spec in sorted(self.manifest["routing"]["variants"].items()):
            where = f"routing.variants.{variant}.path"
            path = self.files.get(where)
            if path is None:
                variants[variant] = _Unreadable("its file cannot be used")
                continue
            try:
                actual = digest_file(path)
            except OSError as exc:
                self.add("PACKAGE_MEMBER_UNREADABLE", "A", where, str(exc))
                variants[variant] = _Unreadable("it cannot be read")
                continue
            if actual != spec["sha256"]:
                self.add("PACKAGE_DIGEST_MISMATCH", "A", where,
                         f"{spec['path']} hashes to {actual}, the manifest "
                         f"records {spec['sha256']}")
                variants[variant] = _Unreadable("its bytes are not the ones the manifest binds")
                continue
            data = self.json_file("routing", where)
            if data is None:
                variants[variant] = _Unreadable("it does not parse")
            elif not self.accepted(variant, data):
                variants[variant] = _Unreadable("its schema_version is not one this package accepts")
            else:
                variants[variant] = data
        return variants

    def accepted(self, variant: str, descriptor: Dict[str, Any]) -> bool:
        """Whether the descriptor's schema_version is in the accepted range,
        with a finding when it is not: a shape this reader does not know is
        one it does not vouch for, in any set."""
        accepted = self.manifest["routing"]["accepted"]
        major, min_minor = accepted["major"], accepted["min_minor"]
        version = _parse_contract_version(descriptor.get("schema_version"))
        if version is not None and version[0] == major and version[1] >= min_minor:
            return True
        self.add("PACKAGE_DESCRIPTOR_VERSION", "A", f"routing.variants.{variant}",
                 f"schema_version {descriptor.get('schema_version')!r} is not "
                 f"{major}.{min_minor} or a later minor of major {major}")
        return False

    def check_routing(self, variants: Dict[str, _Variant], names: Dict[str, List[str]]) -> None:
        routing = self.manifest.get("routing")
        if routing is None:
            return
        if routing["default_variant"] not in routing["variants"]:
            self.add("PACKAGE_DEFAULT_VARIANT", "A", "routing.default_variant",
                     f"{routing['default_variant']!r} is not one of the variants "
                     f"({', '.join(sorted(routing['variants']))})")
        for name, holders in sorted(names.items()):
            if len(holders) > 1:
                self.add("PACKAGE_DESCRIPTOR_NAME", "A", "routing.variants",
                         f"variants {', '.join(holders)} all carry identity.name {name!r}; "
                         "a measurement that names its descriptor could be either")
        major = routing["accepted"]["major"]
        for variant, descriptor in sorted(variants.items()):
            if isinstance(descriptor, _Unreadable):
                continue
            where = f"routing.variants.{variant}"
            if "requires_reader" in descriptor:
                reader = _parse_contract_version(descriptor["requires_reader"])
                if reader is None or reader[0] != major:
                    self.add("PACKAGE_DESCRIPTOR_READER", "A", where,
                             f"requires_reader {descriptor['requires_reader']!r} is not a "
                             f"version of major {major}")
            identity = descriptor.get("identity")
            identity = identity if isinstance(identity, dict) else {}
            for key in ("dbu_um", "manufacturing_grid_um"):
                if key in self.manifest and identity.get(key) != self.manifest[key]:
                    self.add("PACKAGE_DESCRIPTOR_DISAGREES", "A", where,
                             f"identity.{key} is {identity.get(key)!r}, the "
                             f"manifest states {self.manifest[key]!r}")

    def check_resistances(self, variants: Dict[str, _Variant]) -> None:
        for variant, descriptor in sorted(variants.items()):
            where = f"routing.variants.{variant}"
            if isinstance(descriptor, _Unreadable):
                self.add("PACKAGE_RESISTANCE_MISSING", "C", where,
                         f"its resistances cannot be checked: {descriptor.reason} (set A)")
                continue
            for group, slot in (("routing_layers", "resistance_ohm_per_sq"),
                                ("vias", "resistance_ohm_per_cut")):
                entries = descriptor.get(group)
                if not isinstance(entries, list) or not entries:
                    self.add("PACKAGE_RESISTANCE_MISSING", "C", where, f"has no {group}")
                    continue
                for k, entry in enumerate(entries):
                    entry = entry if isinstance(entry, dict) else {}
                    if not _positive(entry.get(slot)):
                        name = entry.get("emitter_name", f"{group}[{k}]")
                        self.add("PACKAGE_RESISTANCE_MISSING", "C", where,
                                 f"{name} has no positive {slot}")

    # Escape capacity (set A, optional) ----------------------------------------

    def check_escape(self, variants: Dict[str, _Variant], names: Dict[str, List[str]]) -> None:
        seen = set()
        for k, entry in enumerate(self.manifest.get("escape_capacity", ())):
            where = f"escape_capacity[{k}]"
            method, axis, supply = entry["method"], entry["crossing_axis"], entry["supply"]
            if (method, axis, supply) in seen:
                self.add("PACKAGE_ESCAPE_KEY", "A", where,
                         f"another entry already has method {method!r}, crossing_axis "
                         f"{axis!r} and supply {supply!r}")
            seen.add((method, axis, supply))
            if method not in self.manifest.get("attach", {}).get("methods", ()):
                self.add("PACKAGE_ESCAPE_METHOD", "A", where,
                         f"method {method!r} is not one of attach.methods")
            for problem in _measure_problems(entry):
                self.add("PACKAGE_ESCAPE_MEASURE", "A", where, problem)
            problem = self.escape_descriptor_problem(entry, variants, names)
            if problem:
                self.add("PACKAGE_ESCAPE_AXIS", "A", where, problem)
            if self.pitches is None:
                self.note("PACKAGE_PITCH_NOT_CHECKED", "A", where,
                          "no interconnect method registry was given")
            elif self.pitches.get(method) is None:
                self.add("PACKAGE_ESCAPE_PITCH", "A", where,
                         f"the registry gives no pitch for method {method!r}")
            elif _finite(entry["pitch_um"]) and not _same(entry["pitch_um"], self.pitches[method]):
                self.add("PACKAGE_ESCAPE_PITCH", "A", where,
                         f"pitch_um {entry['pitch_um']!r} is not method {method!r}'s pitch "
                         f"{self.pitches[method]!r}")

    @staticmethod
    def escape_descriptor_problem(entry: Dict[str, Any], variants: Dict[str, _Variant],
                                  names: Dict[str, List[str]]) -> Optional[str]:
        """Why the entry's descriptor cannot carry it, or None.

        The entry names the descriptor its coupon was routed with; that must be
        exactly one readable variant, routing with the multi-layer router (more
        than one route layer, as interposer-pnr selects it) and with a route
        layer on the entry's axis."""
        name, axis = entry["router"]["setting"]["descriptor"], entry["crossing_axis"]
        holders = names.get(name, [])
        if not holders:
            return (f"router.setting.descriptor {name!r} is not a readable routing "
                    "variant of this package")
        if len(holders) > 1:
            return f"router.setting.descriptor {name!r} is variants {', '.join(holders)}"
        descriptor = variants[holders[0]]
        if len(_route_layers(descriptor)) < 2:
            return (f"{name} routes with the single-layer backend (fewer than two "
                    "routability.route_layers); the measurement is of the multi-layer router")
        if not _axis_layers(descriptor, axis):
            return (f"{name} has no routability.route_layers entry with preferred "
                    f"direction {axis}")
        return None
