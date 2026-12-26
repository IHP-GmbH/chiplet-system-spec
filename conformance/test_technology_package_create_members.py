# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The values a new system file takes from its carrier package (schema 1.1).

The synthetic carrier states each of them under names of its own, with a
wire-bond profile and pad rules that are as invented as the rest of it. Each
refusal changes one thing in a copy, and the copy with nothing changed is the
control. A 1.0 package, without the members, still reads as it does today.
"""

import json
import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "reference" / "python"))

from chiplet_format_io import technology_package as tp  # noqa: E402

FIXTURE = ROOT / "conformance" / "fixtures" / "technology_package" / "synthetic_carrier"
PROFILE = "libs.tech/adk/profiles/synthetic_wire_bond_v0.json"
RULES = "libs.tech/adk/pad_rules.json"
# The members schema 1.1 adds, kept by hand: a member added to the schema has
# to be added here too, or the 1.0 case strips less than it says.
CREATE_KEYS = (("attach", "default_method"), ("adapters",), ("external", "default_profile"),
               ("external", "wire_bond", "profiles"))


@pytest.fixture
def package(tmp_path):
    root = tmp_path / "synthetic_carrier"
    shutil.copytree(FIXTURE, root)
    return root


def _manifest(root):
    return json.loads(tp.manifest_path(root).read_text())


def _edit_manifest(root, edit):
    manifest = _manifest(root)
    edit(manifest)
    tp.manifest_path(root).write_text(json.dumps(manifest, indent=2) + "\n")


def _ids(report, set_name):
    return [(f.message_id, f.where) for f in report.findings[set_name]]


def _only(report, set_name):
    """The findings of one set, after checking every other set passes."""
    others = [name for name in tp.SET_MEMBERS if name != set_name and not report.passes(name)]
    assert others == [], {name: _ids(report, name) for name in others}
    return _ids(report, set_name)


def _refusal(root):
    with pytest.raises(tp.TechnologyPackageError) as caught:
        tp.check_package(root)
    return caught.value.message_id


def _sheet_names(root):
    """The layer names of the package's layer sheet."""
    sheet = ET.parse(root / _manifest(root)["layer_properties"]["lyp"])
    return {p.findtext("name") for p in sheet.getroot().iter("properties")}


def _without_create_members(root):
    """The package as a 1.0 one: none of the values a new file takes."""
    def edit(m):
        m["schema_version"] = "1.0"
        for *parents, key in CREATE_KEYS:
            node = m
            for parent in parents:
                node = node[parent]
            node.pop(key)

    _edit_manifest(root, edit)


def test_the_synthetic_carrier_states_every_create_value_under_its_own_names():
    manifest = _manifest(FIXTURE)
    assert manifest["schema_version"] == "1.1"
    assert manifest["attach"]["default_method"] == "vendorx_microbump"
    assert manifest["adapters"] == {"interposer": manifest["id"],
                                    "interconnect": "vendorx_microbump"}
    assert manifest["external"]["wire_bond"]["profiles"] == {"synthetic_wire_bond_v0": PROFILE}
    assert manifest["external"]["default_profile"] == "synthetic_wire_bond_v0"


def test_the_synthetic_profile_is_wired_to_this_package():
    """The profile's format is its reader's (packaging-flow), not this spec's.
    What the package owns is checked: the profile names this package's layer
    sheet and a rules file of it, its pad metal and opening are the drawing
    layers of the package's wire-bond layers, its pad marker is not the
    opening (a pad is read as metal and marker, so it must cover the whole
    pad), every layer it names is in the sheet, and every rule key it reads is
    in the rules file."""
    manifest = _manifest(FIXTURE)
    profile = json.loads((FIXTURE / PROFILE).read_text())
    wire_bond = manifest["external"]["wire_bond"]
    assert profile["id"] == manifest["external"]["default_profile"]
    assert profile["pdk_layers"] == manifest["layer_properties"]["lyp"]
    assert profile["pdk_rules"] == RULES
    assert profile["layer"]["value"] == wire_bond["pad_layer"]
    layers = profile["gds_layers"]
    assert (layers["metal"], layers["opening"]) == (
        f"{wire_bond['pad_layer']}.drawing", f"{wire_bond['opening_layer']}.drawing")
    assert layers["pad_mark"] not in (layers["metal"], layers["opening"])
    assert sorted(set(layers.values()) - _sheet_names(FIXTURE)) == []
    rules = json.loads((FIXTURE / RULES).read_text())["rules"]
    assert sorted(set(profile["pdk"].values()) - set(rules)) == []


def test_this_reader_reads_the_minor_that_adds_the_create_members():
    major, minor = map(int, tp.SUPPORTED_TECHNOLOGY_PACKAGE_VERSION.split("."))
    assert (major, minor) >= (1, 1)


def test_a_package_stating_the_create_members_passes_every_set_with_no_warning(package):
    """The members are read at their own minor, not ignored as a newer one.
    The fixture names no default top cell, having no cell to name, so the case
    adds one."""
    _edit_manifest(package, lambda m: m.update(default_top_cell="synthetic_carrier_top"))
    seen = []
    report = tp.check_package(package, on_warn=seen.append)
    assert seen == []
    assert all(report.passes(name) for name in tp.SET_MEMBERS), {
        name: _ids(report, name) for name in tp.SET_MEMBERS}


def test_a_package_without_the_create_members_still_passes(package):
    """Every member is optional: a 1.0 package is read as it is today."""
    _without_create_members(package)
    seen = []
    report = tp.check_package(package, on_warn=seen.append)
    assert seen == []
    assert all(report.passes(name) for name in tp.SET_MEMBERS)


def test_a_default_method_that_is_not_an_attach_method_fails_set_a(package):
    _edit_manifest(package, lambda m: m["attach"].update(default_method="no_such_method"))
    assert _only(tp.check_package(package), "A") == [
        ("PACKAGE_DEFAULT_METHOD", "attach.default_method")]


def test_a_default_profile_that_is_not_a_profile_fails_set_a(package):
    _edit_manifest(package, lambda m: m["external"].update(default_profile="no_such_profile"))
    assert _only(tp.check_package(package), "A") == [
        ("PACKAGE_DEFAULT_PROFILE", "external.default_profile")]


@pytest.mark.parametrize("break_it, message_id", [
    (lambda root: (root / PROFILE).unlink(), "PACKAGE_MEMBER_MISSING"),
    (lambda root: _edit_manifest(root, lambda m: m["external"]["wire_bond"]["profiles"].update(
        synthetic_wire_bond_v0="../outside.json")), "PACKAGE_MEMBER_PATH"),
], ids=["names-nothing", "out-of-the-root"])
def test_a_profile_is_a_member_path(package, break_it, message_id):
    """A profile file travels with the package."""
    break_it(package)
    where = "external.wire_bond.profiles.synthetic_wire_bond_v0"
    assert _only(tp.check_package(package), "A") == [(message_id, where)]


def test_an_adapter_id_may_be_any_registry_id(package):
    """The adapters are registry ids, which may carry capitals, dots and dashes."""
    _edit_manifest(package, lambda m: m.update(
        adapters={"interposer": "IntM4TM2", "interconnect": "ihp-cupillar.v2"}))
    report = tp.check_package(package)
    assert all(report.passes(name) for name in tp.SET_MEMBERS)


@pytest.mark.parametrize("edit", [
    lambda m: m["attach"].update(default_method=""),
    lambda m: m.update(adapters={"interposer": "synthetic_carrier"}),
    lambda m: m.update(adapters={"interposer": "synthetic_carrier", "interconnect": "x",
                                 "other": "y"}),
    lambda m: m.update(default_top_cell=""),
    lambda m: m.update(default_top_cell="two words"),
    lambda m: m.update(adapters={"interposer": "adapters/intm4tm2", "interconnect": "x"}),
    lambda m: m.update(adapters={"interposer": "x", "interconnect": "../x"}),
    lambda m: m["external"]["wire_bond"].update(profiles={}),
    lambda m: m["external"]["wire_bond"].update(default_profile="synthetic_wire_bond_v0"),
    lambda m: m["external"].pop("wire_bond"),
], ids=["empty-method", "one-adapter", "third-adapter", "empty-top-cell", "spaced-top-cell", "adapter-path",
        "adapter-up-path", "no-profiles", "default-under-the-method", "default-and-no-method"])
def test_a_create_member_of_the_wrong_shape_is_refused(package, edit):
    _edit_manifest(package, edit)
    assert _refusal(package) == "PACKAGE_SCHEMA_INVALID"
