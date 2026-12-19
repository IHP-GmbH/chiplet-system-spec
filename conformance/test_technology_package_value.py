# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""One value of a technology package manifest, by its dotted key.

``package_value`` is the reader every tool asks for a value a package may
leave out, so the refusal is the same whichever tool needed it:
``PACKAGE_VALUE_MISSING``, naming the key, the package and its manifest.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "reference" / "python"))

from chiplet_format_io import technology_package as tp  # noqa: E402

FIXTURE = ROOT / "conformance" / "fixtures" / "technology_package" / "synthetic_carrier"


def _manifest():
    return json.loads(tp.manifest_path(FIXTURE).read_text())


@pytest.mark.parametrize("key, value", [("external.wire_bond.pad_layer", "R2"),
                                        ("attach.default_method", "vendorx_microbump"),
                                        ("id", "synthetic_carrier")])
def test_a_stated_value_is_returned(key, value):
    assert tp.package_value(_manifest(), key, root=FIXTURE) == value


@pytest.mark.parametrize("key, edit", [
    ("default_top_cell", lambda m: None),                                     # absent
    ("external.wire_bond.nowhere", lambda m: None),                           # absent, deep
    ("attach.side.top", lambda m: None),                                      # a text on the way
    ("attach.methods", lambda m: None),                                       # not text
    ("attach.default_method", lambda m: m["attach"].update(default_method="")),  # empty
    ("adapters.interposer", lambda m: m.pop("adapters")),                     # parent gone
], ids=["absent", "deep", "through_text", "not_text", "empty", "parent_gone"])
def test_a_value_the_package_does_not_state_is_refused(key, edit):
    manifest = _manifest()
    edit(manifest)
    with pytest.raises(tp.TechnologyPackageError) as caught:
        tp.package_value(manifest, key, root=FIXTURE)
    assert caught.value.message_id == "PACKAGE_VALUE_MISSING"
    for part in (key, "synthetic_carrier", str(tp.manifest_path(FIXTURE))):
        assert part in caught.value.text


def test_the_id_is_listed_with_the_module_messages():
    assert tp.MESSAGE_IDS["PACKAGE_VALUE_MISSING"][0] == "refusal"


def test_it_is_exported_with_the_module_readers():
    assert "package_value" in tp.__all__
