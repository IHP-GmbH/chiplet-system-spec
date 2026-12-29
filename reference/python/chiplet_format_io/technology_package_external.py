# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The ways out of a carrier and its outline: the layers they name, held to the package's
layer sheet and to each other.

:mod:`.technology_package` mixes :class:`ExternalChecks` into its checker, which supplies
``manifest``, ``files``, ``add``, ``note`` and ``json_file``; ``run()`` there stays the one
data flow. Nothing here is public.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any, Dict

from .technology_package_routing import _dig

#: The keys of an external method that name a layer of the layer sheet. Its
#: profiles and their default are files and ids, not layers.
_EXTERNAL_LAYER_ROLES = ("opening_layer", "pad_layer")


def _external_methods(external: Dict[str, Any]) -> Dict[str, Any]:
    """The connection methods of ``external``, without its default profile and without
    the sentence on what is not described. Every reader of ``external`` goes through here."""
    return {key: value for key, value in external.items()
            if key not in ("default_profile", "not_described")}


class ExternalChecks:
    """The checks of ``external``, ``outline_layer`` and the layer sheet (set A)."""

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
