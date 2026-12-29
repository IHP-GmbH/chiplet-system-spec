# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""What every carrier package states from 2.0 on: which assembly rules hold for it, the
layer of its outline and the shape of the landing under each attachment method.

One schema serves both majors, so it cannot ask for these keys. They are held here when
the manifest is loaded, because the tools that draw and route load it and do not run
the package check.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, NamedTuple, Optional, Tuple

from .technology_package_version import ADK_RULES, TechnologyPackageError, major_of

#: The shapes a landing can have.
SHAPES = ("square", "octagon", "circle")


class Landing(NamedTuple):
    """The shapes of one landing, each of :data:`SHAPES`. Its sizes are the method's
    (``method_fab_params``), as widths across, for the octagon across its flats."""

    pad_metal_shape: str
    passivation_opening_shape: str


def check_stated(path: Path, manifest: Dict[str, Any]) -> None:
    """Refuse the 2.x manifest read from ``path`` when it leaves out its assembly rules or the
    outline's layer, or does not describe exactly its attach methods. Runs before the schema, whose words
    for the same faults do not say what to add; another form is left to the schema."""
    problems = list(_problems(manifest))
    if problems:
        raise TechnologyPackageError(
            problems[0][0], f"{path}: {' '.join(text for _, text in problems)}")


def _problems(manifest: Dict[str, Any]) -> Iterator[Tuple[str, str]]:
    rules = manifest.get("assembly_rules")
    how = (f'"{ADK_RULES}" for the rules the ADK ships, or {{"path": ...}} with the file of the '
           "interposer's own rules")
    if "assembly_rules" not in manifest:
        yield ("PACKAGE_SCHEMA_INVALID",
               f"The package does not say which assembly rules hold. Add assembly_rules: {how}.")
    elif isinstance(rules, str) and rules != ADK_RULES:
        yield ("PACKAGE_SCHEMA_INVALID", f'assembly_rules is "{rules}". Write {how}.')
    if "outline_layer" not in manifest:
        yield ("PACKAGE_SCHEMA_INVALID",
               "The package does not say on which layer its outline is. Add outline_layer with "
               "the name of a layer of its layer file.")
    attach = manifest.get("attach")
    methods = attach.get("methods") if isinstance(attach, dict) else None
    landings = attach.get("landings", {}) if isinstance(attach, dict) else None
    if not (isinstance(methods, list) and all(isinstance(m, str) for m in methods)
            and isinstance(landings, dict)):
        return
    for method in methods:
        if method not in landings:
            yield ("PACKAGE_LANDINGS",
                   f"The package lists the attachment method {method} and does not say which "
                   f"shape its landing has. Add attach.landings.{method} with "
                   f"{' and '.join(Landing._fields)}: {_known('or')}.")
    for method, landing in landings.items():
        if method not in methods:
            yield ("PACKAGE_LANDINGS",
                   f"attach.landings describes {method}, which is not one of the attachment "
                   f"methods ({', '.join(methods)}). Correct the name, or remove the entry.")
        for key in Landing._fields:
            shape = landing.get(key) if isinstance(landing, dict) else None
            if isinstance(shape, str) and shape not in SHAPES:
                yield ("PACKAGE_LANDINGS",
                       f'attach.landings.{method}.{key} is "{shape}". Known are {_known("and")}.')


def _known(word: str) -> str:
    quoted = [f'"{shape}"' for shape in SHAPES]
    return f"{', '.join(quoted[:-1])} {word} {quoted[-1]}"


def read_landing(manifest: Dict[str, Any], method: str) -> Optional[Landing]:
    """The landing a loaded ``manifest`` states for the attach method ``method``, or None
    for a package of 1.x, which cannot state one: there each tool goes on as before. A
    package of 2.x that says nothing of ``method`` is refused, also one without ``attach``."""
    if major_of(manifest) < 2:
        return None
    landings = manifest.get("attach", {}).get("landings", {})
    if not landings:
        raise TechnologyPackageError(
            "PACKAGE_LANDINGS",
            f"The interposer package {manifest['id']} lists no attachment method, so it does "
            f"not say which shape the landing of {method} has. Add the method to the package, "
            "under attach.")
    if method not in landings:
        raise TechnologyPackageError(
            "PACKAGE_LANDINGS",
            f"The interposer package {manifest['id']} does not list the attachment method "
            f"{method}, so it does not say which shape its landing has. It lists "
            f"{', '.join(landings)}. Use one of these, or add the method to the package.")
    return Landing(**landings[method])
