# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""What every carrier package states from 2.0 on: which assembly rules hold for it, the
layer of its outline and the shape of the landing under each attachment method.

One schema serves both majors, so it cannot ask for these keys. They are held here when
the manifest is loaded, because the tools that draw and route load it and do not run
the package check.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Iterator, NamedTuple, Optional, Tuple

from .technology_package_version import ADK_RULES, TechnologyPackageError, major_of

#: The shapes a landing can have.
SHAPES = ("square", "octagon", "circle")

#: The two adapters a package names.
_ADAPTERS = ("interposer", "interconnect")

#: The forms of an attachment method's name and of an adapter's, those of the schema's
#: ``name`` and ``registry_id``, which the tools that open a package without it cannot ask.
_METHOD_NAME = re.compile(r"[a-z][a-z0-9_]*")
_ADAPTER_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


class Landing(NamedTuple):
    """The shapes of one landing, each of :data:`SHAPES`. Its sizes are the method's
    (``method_fab_params``), as widths across, for the octagon across its flats."""

    pad_metal_shape: str
    passivation_opening_shape: str


def check_stated(path: Path, manifest: Dict[str, Any]) -> None:
    """Refuse the 2.x manifest read from ``path`` when it leaves out or misstates its assembly
    rules or the outline's layer, misstates its adapters, or does not describe exactly its
    attach methods. Whole by itself: a tool without the schema package has no other check of
    these keys."""
    problems = [*_rules_problems(manifest), *_adapter_problems(manifest),
                *_outline_problems(manifest), *_attach_problems(manifest)]
    if problems:
        raise TechnologyPackageError(
            problems[0][0], f"{path}: {' '.join(text for _, text in problems)}")


def _rules_problems(manifest: Dict[str, Any]) -> Iterator[Tuple[str, str]]:
    how = (f'"{ADK_RULES}" for the rules the ADK ships, or {{"path": ...}} with the file of the '
           "interposer's own rules")
    if "assembly_rules" not in manifest:
        yield ("PACKAGE_SCHEMA_INVALID",
               f"The package does not say which assembly rules hold. Add assembly_rules: {how}.")
        return
    rules = manifest["assembly_rules"]
    if rules == ADK_RULES:
        return
    if not (isinstance(rules, dict) and set(rules) == {"path"} and _is_text(rules["path"])):
        yield ("PACKAGE_SCHEMA_INVALID", f"assembly_rules is {_shown(rules)}. Write {how}.")
    elif "adapters" not in manifest:
        yield ("PACKAGE_SCHEMA_INVALID",
               "assembly_rules needs adapters beside it. A tool compares the interposer "
               "adapter in use with the one named there before it uses these rules.")


def _adapter_problems(manifest: Dict[str, Any]) -> Iterator[Tuple[str, str]]:
    """Of the adapters wherever they are stated, since a tool takes the name of one from
    every package."""
    if "adapters" in manifest:
        for text in _adapters_misstated(manifest["adapters"]):
            yield "PACKAGE_SCHEMA_INVALID", text


def _adapters_misstated(adapters: Any) -> Iterator[str]:
    if not (isinstance(adapters, dict) and all(_is_text(adapters.get(one)) for one in _ADAPTERS)):
        yield (f"adapters is {_shown(adapters)}. Write an object with interposer and "
               "interconnect, each the name of a registered adapter.")
        return
    for one in _ADAPTERS:
        if not _ADAPTER_NAME.fullmatch(adapters[one]):
            yield (f"adapters.{one} is {_shown(adapters[one])}. Write the name of a registered "
                   "adapter: letters, digits, _, . and -, and no . or - at the start.")
    for key in sorted(set(adapters) - set(_ADAPTERS)):
        yield (f"adapters has the key {key}, which this tool does not know. It states "
               f"{' and '.join(_ADAPTERS)} and nothing else.")


def _outline_problems(manifest: Dict[str, Any]) -> Iterator[Tuple[str, str]]:
    if "outline_layer" not in manifest:
        yield ("PACKAGE_SCHEMA_INVALID",
               "The package does not say on which layer its outline is. Add outline_layer with "
               "the name of a layer of its layer file.")
    elif not _is_text(manifest["outline_layer"]):
        yield ("PACKAGE_SCHEMA_INVALID",
               f"outline_layer is {_shown(manifest['outline_layer'])}. Write the name of a layer "
               "of the package's layer file.")


def _attach_problems(manifest: Dict[str, Any]) -> Iterator[Tuple[str, str]]:
    if "attach" not in manifest:
        return
    attach = manifest["attach"]
    if not isinstance(attach, dict) or "methods" not in attach:
        yield ("PACKAGE_LANDINGS",
               f"attach is {_shown(attach)}. Write an object with methods and landings.")
        return
    methods, landings = attach["methods"], attach.get("landings", {})
    if not (isinstance(methods, list) and methods and all(map(_is_text, methods))):
        yield ("PACKAGE_LANDINGS", f"attach.methods is {_shown(methods)}. Write a list with the "
                                   "names of the attachment methods, at least one.")
        return
    for method in dict.fromkeys(methods):
        if methods.count(method) > 1:
            yield "PACKAGE_LANDINGS", f"attach.methods lists {method} more than once. Keep one."
        if not _METHOD_NAME.fullmatch(method):
            yield ("PACKAGE_LANDINGS",
                   f"attach.methods has {_shown(method)}, which is not a name. A name starts with "
                   "a lowercase letter; lowercase letters, digits and _ may follow.")
    if not isinstance(landings, dict):
        yield ("PACKAGE_LANDINGS", f"attach.landings is {_shown(landings)}. Write an object with "
                                   "one entry for each attachment method.")
        return
    for method in dict.fromkeys(methods):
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
        for text in _landing_problems(f"attach.landings.{method}", landing):
            yield "PACKAGE_LANDINGS", text


def _landing_problems(where: str, landing: Any) -> Iterator[str]:
    fields = " and ".join(Landing._fields)
    if not isinstance(landing, dict):
        yield f"{where} is {_shown(landing)}. Write an object with {fields}."
        return
    for key in Landing._fields:
        if key not in landing:
            yield f"{where} does not state {key}. Add it with {_known('or')}."
        elif landing[key] not in SHAPES:
            yield f"{where}.{key} is {_shown(landing[key])}. Known are {_known('and')}."
    for key in sorted(set(landing) - set(Landing._fields)):
        yield (f"{where} has the key {key}, which this tool does not know. A landing states "
               f"{fields} and nothing else.")


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


def _shown(value: Any) -> str:
    """``value`` as the file has it, cut where it would hide the sentence around it."""
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 60 else f"{text[:60]}..."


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
