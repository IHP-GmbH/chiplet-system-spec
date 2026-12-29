# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The assembly rules file a technology package states (``assembly_rules``, package
format 2.0): the smallest distance between two dies, the smallest die area and the
distance from a die to a wire-bond pad, for this carrier.

What the file may hold is decided in :mod:`.technology_package_rules_file`; here its
refusal becomes one of the package's.
"""

from __future__ import annotations

import warnings
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional

from . import ContractVersionWarning
from .technology_package_rules_file import (SUPPORTED_ASSEMBLY_RULES_VERSION, RulesFileError,
                                            read_rules)
from .technology_package_version import TechnologyPackageError

__all__ = ["SUPPORTED_ASSEMBLY_RULES_VERSION", "AssemblyRules", "read_rules_file"]


class AssemblyRules(NamedTuple):
    """A package's own assembly rules: the file, its path in the package, the bytes that
    were read, the version of its form and the value of each rule."""

    path: Path
    member: str
    raw: bytes
    version: str
    values: Dict[str, float]


def read_rules_file(path: Path, member: str, schema: Dict[str, Any], *, pads: bool,
                    on_warn: Optional[Callable[[str], None]] = None) -> AssemblyRules:
    """The rules in the file at ``path``, held to ``schema``; ``pads`` says whether the
    carrier has wire-bond pads. Refused with ``PACKAGE_ASSEMBLY_RULES``. A file of a later
    minor form is reported to ``on_warn`` and as a warning, as every governed document is."""
    later: List[str] = []
    try:
        read = read_rules(path, schema, pads=pads, on_warn=later.append)
    except RulesFileError as exc:
        raise TechnologyPackageError("PACKAGE_ASSEMBLY_RULES", str(exc)) from exc
    finally:
        for text in later:
            if on_warn is not None:
                on_warn(text)
            warnings.warn(text, ContractVersionWarning, stacklevel=3)
    return AssemblyRules(path, member, *read)
