# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The assembly rules file a technology package states (``assembly_rules``, package
format 2.0): the smallest distance between two dies, the smallest die area and the
distance from a die to a wire-bond pad, for this carrier.

It has the form of the ADK's own ``rule_params.json`` (``schemas/rule_params.schema.json``)
and is used whole in its place: a rule it leaves out is never taken from the ADK. What
this reader does not know in it is refused, since a rule that nobody checks is worse than
a run that does not start. The names it knows are the schema's.
"""

from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, NoReturn, Optional, Tuple

from . import (ContractVersionError, ContractVersionWarning, _parse_contract_version,
               check_contract_version)
from .technology_package_version import TechnologyPackageError

#: The form of a package's assembly rules file this reader reads. Not the ADK's release.
SUPPORTED_ASSEMBLY_RULES_VERSION = "0.3"

#: The rule that only a carrier with wire-bond pads has to state.
_PAD_RULE = "ASM_g"


class AssemblyRules(NamedTuple):
    """A package's own assembly rules: the file, its path in the package, the bytes that
    were read, the version of its form and the value of each rule."""

    path: Path
    member: str
    raw: bytes
    version: str
    values: Dict[str, float]


def _refuse(text: str) -> NoReturn:
    raise TechnologyPackageError("PACKAGE_ASSEMBLY_RULES", text)


def _listed(names) -> str:
    *most, last = names
    return f"{', '.join(most)} and {last}"


def _once(path: Path, pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    """One JSON object, refused when it states a name twice: ``json`` keeps the last
    value and does not say so."""
    stated: Dict[str, Any] = {}
    for name, value in pairs:
        if name in stated:
            _refuse(f"{path} states {name} twice. Nothing was run. Keep the one that holds.")
        stated[name] = value
    return stated


def read_rules_file(path: Path, member: str, schema: Dict[str, Any], *, pads: bool,
                    on_warn: Optional[Callable[[str], None]] = None) -> AssemblyRules:
    """The rules in the file at ``path``, held to ``schema``; ``pads`` says whether the
    carrier has wire-bond pads. Refused with ``PACKAGE_ASSEMBLY_RULES``."""
    try:
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=lambda pairs: _once(path, pairs))
    except TechnologyPackageError:  # a ValueError too, with its own words
        raise
    except (OSError, ValueError) as exc:
        _refuse(f"{path} cannot be read: {exc}")
    if not isinstance(data, dict):
        _refuse(f"{path} is not a JSON object.")
    version = _check_form(path, data.get("version"), on_warn)
    for key in sorted(set(data) - set(schema["properties"])):
        _refuse(f"{path} has the key {key}, which this tool does not know. Nothing was run. "
                f"The file may have {_listed(schema['properties'])}.")
    rules = data.get("rules")
    if not isinstance(rules, dict):
        _refuse(f"{path} has no object rules.")
    known = schema["properties"]["rules"]["properties"]
    described = data.get("rule_descriptions")
    for name in sorted(set(rules) | set(described if isinstance(described, dict) else ())):
        if name not in known:
            _refuse(f"{path} states the rule {name}, which this tool does not know, so it could "
                    f"not be checked. Nothing was run. It knows {_listed(known)}. Correct the "
                    "name, or use a newer version of the tool.")
    for name, value in sorted(rules.items()):
        # NaN compares false with every number, and true is an int to Python.
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not (
                0 < value <= sys.float_info.max):
            _refuse(f"{path} states {name} as {json.dumps(value)}. It must be a number larger "
                    "than 0.")
    for name in known:
        if name not in rules and (pads or name != _PAD_RULE):
            _refuse(f"{path} does not state {name}. An interposer's own file is used whole, and "
                    f"no value is taken from the ADK in its place. Add {name}.")
    _check_shape(path, data, schema)
    return AssemblyRules(path, member, raw, version,
                         {name: float(rules[name]) for name in known if name in rules})


def _check_form(path: Path, version: Any, on_warn: Optional[Callable[[str], None]]) -> str:
    """The version of the file's form. A higher minor is read with a warning of its own
    words, since here an unknown addition is refused and not ignored."""
    stated, known = map(_parse_contract_version, (version, SUPPORTED_ASSEMBLY_RULES_VERSION))
    if stated and stated[0] == known[0] and stated > known:
        text = (f"{path}: version {version!r} is newer than the supported "
                f"{SUPPORTED_ASSEMBLY_RULES_VERSION!r} (same major {known[0]}); reading it as "
                f"{SUPPORTED_ASSEMBLY_RULES_VERSION!r}; anything in it that this version does not "
                "know is refused")
        if on_warn is not None:
            on_warn(text)
        warnings.warn(text, ContractVersionWarning, stacklevel=4)
        return f"{stated[0]}.{stated[1]}"
    try:
        return check_contract_version(version, SUPPORTED_ASSEMBLY_RULES_VERSION, name=str(path))
    except ContractVersionError as exc:
        _refuse(str(exc))


def _check_shape(path: Path, data: Dict[str, Any], schema: Dict[str, Any]) -> None:
    """What is left to the schema: the texts of the file."""
    import jsonschema  # load_manifest has refused an installation without it
    for error in jsonschema.Draft202012Validator(schema).iter_errors(data):
        _refuse(f"{path}: {'/'.join(map(str, error.absolute_path))}: {error.message}")
