# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""One value of a technology package manifest, or the member it names, by its dotted key.

``package_value`` is the reader every tool asks for a value a package may
leave out, so the refusal is the same whichever tool needed it:
``PACKAGE_VALUE_MISSING``, naming the key, the package and its manifest.
``package_member`` is the same for a file or a folder: what it returns is inside the
package, and what it refuses carries the id ``check_package`` reports.
"""
from __future__ import annotations

import json
import shutil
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
    assert {"package_value", "package_member"} <= set(tp.__all__)


@pytest.mark.parametrize("key, member", [
    ("drc.runner", "drc/run_drc.py"), ("drc.deck_folder", "drc/rule_decks")])
def test_a_member_is_the_path_inside_the_package(key, member):
    assert tp.package_member(FIXTURE, _manifest(), key) == FIXTURE / member


@pytest.mark.parametrize("named, message_id", [
    ("../run_drc.py", "PACKAGE_MEMBER_PATH"),
    ("/run_drc.py", "PACKAGE_MEMBER_PATH"),
    ("$HOME/run_drc.py", "PACKAGE_MEMBER_PATH"),
    ("link/run_drc.py", "PACKAGE_MEMBER_PATH"),
    ("drc/gone.py", "PACKAGE_MEMBER_MISSING"),
    ("drc/rule_decks", "PACKAGE_MEMBER_MISSING"),
], ids=["climbs", "absolute", "variable", "link_out", "absent", "a_folder"])
def test_a_member_that_is_not_the_packages_is_refused_as_the_check_refuses_it(
        tmp_path, named, message_id):
    root = tmp_path / "kit"
    shutil.copytree(FIXTURE, root)
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "run_drc.py").write_text("")
    (root / "link").symlink_to(tmp_path / "outside")
    manifest = json.loads(tp.manifest_path(root).read_text())
    manifest["drc"]["runner"] = named
    tp.manifest_path(root).write_text(json.dumps(manifest))
    with pytest.raises(tp.TechnologyPackageError) as caught:
        tp.package_member(root, manifest, "drc.runner")
    assert caught.value.message_id == message_id
    assert caught.value.text.startswith(f"{tp.manifest_path(root)}: drc.runner: {named!r} ")
    assert (message_id, "drc.runner") in {
        (finding.message_id, finding.where)
        for findings in tp.check_package(root).findings.values() for finding in findings}


def test_a_member_the_package_does_not_name_is_a_missing_value():
    manifest = _manifest()
    del manifest["drc"]
    with pytest.raises(tp.TechnologyPackageError) as caught:
        tp.package_member(FIXTURE, manifest, "drc.runner")
    assert caught.value.message_id == "PACKAGE_VALUE_MISSING"


def test_a_key_that_names_no_path_is_a_mistake_of_the_caller():
    with pytest.raises(ValueError, match="attach.default_method is not the path of a member"):
        tp.package_member(FIXTURE, _manifest(), "attach.default_method")
