# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""How every tool opens a technology package's ``technology.json``: one function, so no two
of them take or refuse a package for different reasons. It needs no schema package, since
the tools that draw and route have none.
"""

from __future__ import annotations

import errno
import os
from pathlib import Path
from typing import Any, Callable, Collection, Dict, Optional, Tuple

from . import _parse_contract_version
from .technology_package_stated import check_stated
from .technology_package_rules_file import loads_once, stated_twice
from .technology_package_version import (PackageVersion, TechnologyPackageError, check_obeyed,
                                         check_package_version)


def is_inside(root: Path, path: Path) -> bool:
    """Whether ``path`` is in the package at ``root`` once every link in it is followed. A
    file outside is not the package's own, and does not travel with it. OSError for a link
    that leads to itself."""
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    except RuntimeError as exc:  # what Python before 3.13 raises for such a link
        raise OSError(errno.ELOOP, os.strerror(errno.ELOOP), str(path)) from exc
    return True


def check_own_manifest(root: Path, path: Path) -> None:
    """Refuse the manifest at ``path`` when a link in it leads out of the package at ``root``."""
    if not is_inside(root, path):
        raise TechnologyPackageError(
            "PACKAGE_MANIFEST_MISSING",
            f"{path} leads out of the package root through a link; the manifest "
            "is part of the package it describes")


def open_manifest(path: Path, raw: bytes, *, obeys: Optional[Collection[str]],
                  on_warn: Optional[Callable[[str], None]] = None
                  ) -> Tuple[Dict[str, Any], PackageVersion]:
    """The object in ``raw``, the bytes a tool read from ``path``, and its version.

    Refused when it is no JSON object, is of a version this reader does not take, states a
    key the tool must obey and does not name in ``obeys``, or, from 2.0 on, leaves out or
    misstates what every package states. ``obeys`` is None for a program that only asks
    which keys the package states."""
    try:
        manifest, repeated = loads_once(raw.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise TechnologyPackageError("PACKAGE_MANIFEST_UNREADABLE", f"{path}: {exc}") from exc
    if not isinstance(manifest, dict):
        raise TechnologyPackageError(
            "PACKAGE_MANIFEST_UNREADABLE", f"{path}: the manifest is not a JSON object")
    _check_stated_once(path, manifest, repeated)
    version = check_package_version(path, manifest, on_warn)
    if obeys is not None:
        check_obeyed(path, manifest, obeys)
    if version.major >= 2:
        check_stated(path, manifest)
    return manifest, version


def _check_stated_once(path: Path, manifest: Dict[str, Any], repeated: Collection[str]) -> None:
    """Refuse a name stated twice in a package of 2.x. One of 1.x is read as before, with the
    last value, unless it is the version itself: then it is not known which package it is."""
    stated = _parse_contract_version(manifest.get("schema_version"))
    if repeated and ("schema_version" in repeated or (stated is not None and stated[0] >= 2)):
        name = "schema_version" if "schema_version" in repeated else repeated[0]
        raise TechnologyPackageError("PACKAGE_SCHEMA_INVALID", stated_twice(path, name))
