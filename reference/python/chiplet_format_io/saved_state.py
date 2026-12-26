# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Read a saved state's index through the shared version policy and its schema.

A saved state keeps one run of an assembly flow so that another run can be
compared with it. Its index (``schemas/saved_state.schema.json``) names every
file the state holds by sha256; the files live in a store beside it. The index
is canonical JSON with no floating-point number anywhere, so every writer gives
the same bytes for the same content, and its identity is the sha256 of those
bytes. This module reads and checks an index; it does not open the store.

The lists below are version 1.1's. The schema keeps reasons and function names
as plain strings so that a minor version can add one; a reader that meets a
name outside these lists shows it as written.
"""
import json
from pathlib import Path

from . import ChipletFormatError, check_contract_version
from .die_content import canonical_json
from .die_contract import _read_packaged_schema

SCHEMA = "saved-state"
SUPPORTED_VERSION = "1.1"

#: The functions a reference's ``tree_sha256`` may name in version 1.1:
#: ``tracked-with-links``, a git checkout's working tree without git's store,
#: venvs, caches and the paths the reference's ``without`` names, from 1.1.
TREE_FUNCTIONS = ("tree-with-links", "folder-digest", "tracked-with-links")

#: Why a file the state names is not held, in version 1.1 (as in 1.0).
REASONS = ("die_left_out", "technology_left_out", "key_document_changed", "source_changed")

#: The manifest members a state never carries: review, signing and the run's
#: own progress. The schema refuses each; a test holds the two lists equal.
DROPPED_RUN_MEMBERS = ("gates", "gate", "verdict", "halts", "state", "cosim_select",
                       "review_mode", "admitted_by", "current", "stages")


class SavedStateError(ChipletFormatError):
    """A saved state's index is missing, unreadable or not in its canonical form."""


def saved_state_schema():
    """Read the one authored schema, from the checkout or installed package."""
    raw = _read_packaged_schema("saved_state.schema.json")
    if raw is None:
        raise SavedStateError("saved state schema is not installed")
    return json.loads(raw)


def _first_float(value, at=""):
    """The JSON pointer of the first floating-point number in ``value``, or None."""
    if isinstance(value, float):
        return at or "/"
    if isinstance(value, dict):
        for key in sorted(value):
            found = _first_float(value[key], f"{at}/{key}")
            if found is not None:
                return found
    if isinstance(value, list):
        for index, item in enumerate(value):
            found = _first_float(item, f"{at}/{index}")
            if found is not None:
                return found
    return None


def _unnamed(data):
    """The first digest a row or reference names that ``objects`` does not list."""
    objects = data["objects"]
    for row in data["rows"]:
        named = [row["record_sha256"]] + [entry["sha256"] for entry in row["inputs"] + row["outputs"]]
        named += [row["key"]] if "key" in row else []
        for digest in named:
            if digest not in objects:
                return f"step {row['id']} names {digest}"
    for reference in data["references"]:
        if "listing" in reference and reference["listing"] not in objects:
            return f"the reference {reference['named_by']} names the listing {reference['listing']}"
    return None


def validate(data, *, name="saved state", on_warn=None):
    """Check a parsed index; return it.

    Applies the version policy, refuses a floating-point number anywhere,
    validates against the schema, and refuses a digest that a step or a
    reference names and ``objects`` does not list (held or named as not held).
    Raises ContractVersionError for an unsupported or malformed version and
    SavedStateError for anything else. Structural validation requires the
    package's strict (jsonschema) extra.
    """
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise SavedStateError(f"{name}: expected a {SCHEMA} document")
    check_contract_version(data.get("version"), SUPPORTED_VERSION, name=SCHEMA,
                           on_warn=on_warn)
    try:
        where = _first_float(data)
    except RecursionError:
        raise SavedStateError(f"{name}: nested too deeply to read") from None
    if where is not None:
        raise SavedStateError(f"{name}: {where}: a saved state holds no floating-point number")
    try:
        from jsonschema import Draft202012Validator
    except ImportError as exc:
        raise SavedStateError("reading a saved state requires jsonschema") from exc
    errors = sorted(Draft202012Validator(saved_state_schema()).iter_errors(data),
                    key=lambda error: list(map(str, error.absolute_path)))
    if errors:
        first = errors[0]
        pointer = "/".join(map(str, first.absolute_path))
        raise SavedStateError(f"{name}: /{pointer}: {first.message}")
    missing = _unnamed(data)
    if missing is not None:
        raise SavedStateError(f"{name}: {missing}, which objects does not list")
    return data


def load_saved_state(path, *, on_warn=None):
    """Read an index file, refusing bytes that are not its own canonical form.

    The identity of a state is the sha256 of the index bytes as found, so an
    index re-encoded in any other way (spacing, key order, escapes) is a
    different state, and is refused rather than read under a name it no longer
    has.
    """
    path = Path(path)
    try:
        raw = path.read_bytes()
        data = json.loads(raw.decode("ascii"))
    except (OSError, ValueError, RecursionError) as exc:
        raise SavedStateError(f"{path}: {exc}") from exc
    validate(data, name=str(path), on_warn=on_warn)
    if canonical_json(data) != raw:
        raise SavedStateError(f"{path}: the bytes are not the canonical JSON of their own content")
    return data
