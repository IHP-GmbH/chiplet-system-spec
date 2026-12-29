# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Technology package 2.0: a carrier states its own assembly rules.

``assembly_rules`` names the file, and a reader that skips it would place and
check dies by other distances. So the key exists only in major 2, which an
older reader refuses, and a later key of that kind comes with
``requires_reader``. Every case changes one thing in a copy of the synthetic
carrier; the copy with nothing changed is the control.
"""

import copy
import json
import math
import shutil
import sys
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "reference" / "python"))

from chiplet_format_io import technology_package as tp  # noqa: E402
from chiplet_format_io import technology_package_version as tpv  # noqa: E402

FIXTURES = ROOT / "conformance" / "fixtures" / "technology_package"
RULES = "libs.tech/adk/assembly_rules.json"
STATED = {"description": "Assembly rules of the synthetic carrier, which describes no process.",
          "version": "0.3",
          "rules": {"ASM_b": 120.0, "ASM_e": 10000.0, "ASM_g": 200.0},
          "rule_descriptions": {"ASM_b": "Smallest distance between two dies, invented."}}
DEVICES = {"tap": {"pcell": {"library": "Synthetic", "cell": "tap"},
                   "terminals": {"A": {"layer": "R1"}, "T": {"layer": "R2"}},
                   "params": {"w": {"unit": "um", "default": 3.0}}}}


def _write(root, manifest):
    tp.manifest_path(root).write_text(json.dumps(manifest, indent=2) + "\n")


def _copy(tmp_path, name="synthetic_carrier", folder="kit", **change):
    root = tmp_path / folder
    shutil.copytree(FIXTURES / name, root)
    manifest = json.loads(tp.manifest_path(root).read_text())
    manifest.update(change)
    _write(root, manifest)
    return root


@pytest.fixture
def kit(tmp_path):
    root = _copy(tmp_path, schema_version="2.0", assembly_rules={"path": RULES})
    (root / RULES).write_text(json.dumps(STATED))
    return root


def _edit(root, **change):
    manifest = json.loads(tp.manifest_path(root).read_text())
    for key, value in change.items():
        if value is None:
            manifest.pop(key)
        else:
            manifest[key] = value
    _write(root, manifest)


def _refused(call, *args, **kwargs):
    with pytest.raises(tp.TechnologyPackageError) as caught:
        call(*args, **kwargs)
    return caught.value.message_id, caught.value.text


def _rules(root, **kwargs):
    return tp.read_assembly_rules(root, tp.load_manifest(root), **kwargs)


# --- the file ----------------------------------------------------------------

def test_the_rules_are_read_as_the_kit_states_them(kit):
    rules = _rules(kit)
    assert rules.path == kit / RULES
    assert rules.values == {"ASM_b": 120.0, "ASM_e": 10000.0, "ASM_g": 200.0}
    assert (rules.member, rules.version) == (RULES, "0.3")
    assert rules.raw == (kit / RULES).read_bytes()
    assert tp.check_package(kit).passes("A")


def test_a_package_that_states_no_rules_has_none(tmp_path):
    for version in ("1.5", "2.0"):
        root = _copy(tmp_path, folder=version, schema_version=version)
        assert _rules(root) is None
        assert tp.check_package(root).passes("A")


def _with(change):
    stated = copy.deepcopy(STATED)
    change(stated)
    return json.dumps(stated)


NUMBER = " It must be a number larger than 0."
WRONG_FILES = {
    "invented rule": (_with(lambda f: f["rules"].update(ASM_h=1.0)),
                      "states the rule ASM_h, which this tool does not know, so it could not be "
                      "checked. Nothing was run. It knows ASM_b, ASM_e and ASM_g. Correct the "
                      "name, or use a newer version of the tool."),
    "invented rule described": (_with(lambda f: f["rule_descriptions"].update(ASM_h="x")),
                                "states the rule ASM_h, which this tool does not know"),
    "unknown key": (_with(lambda f: f.update(by_method={})),
                    "has the key by_method, which this tool does not know. Nothing was run. The "
                    "file may have description, version, rules and rule_descriptions."),
    "zero": (_with(lambda f: f["rules"].update(ASM_b=0)), "states ASM_b as 0." + NUMBER),
    "below zero": (_with(lambda f: f["rules"].update(ASM_e=-1.5)), "states ASM_e as -1.5." + NUMBER),
    "text": (_with(lambda f: f["rules"].update(ASM_b="120")), 'states ASM_b as "120".' + NUMBER),
    "true": (_with(lambda f: f["rules"].update(ASM_b=True)), "states ASM_b as true." + NUMBER),
    "NaN": (_with(lambda f: f["rules"].update(ASM_g=math.nan)), "states ASM_g as NaN." + NUMBER),
    "Infinity": (_with(lambda f: f["rules"].update(ASM_e=math.inf)),
                 "states ASM_e as Infinity." + NUMBER),
    "no distance": (_with(lambda f: f["rules"].pop("ASM_b")),
                    "does not state ASM_b. An interposer's own file is used whole, and no value "
                    "is taken from the ADK in its place. Add ASM_b."),
    "no area": (_with(lambda f: f["rules"].pop("ASM_e")), "does not state ASM_e."),
    "no pad distance": (_with(lambda f: f["rules"].pop("ASM_g")), "does not state ASM_g."),
    "no rules": (_with(lambda f: f.pop("rules")), "has no object rules."),
    "rules a list": (_with(lambda f: f.update(rules=[])), "has no object rules."),
    "no version": (_with(lambda f: f.pop("version")), "missing required key: version"),
    "another major": (_with(lambda f: f.update(version="1.0")), "unsupported version '1.0'"),
    "no object": ("[]", "is not a JSON object."),
    "no JSON": ("{", "cannot be read:"),
}


@pytest.mark.parametrize("case", WRONG_FILES)
def test_a_wrong_file_is_refused_and_fails_set_a(kit, case):
    text, words = WRONG_FILES[case]
    (kit / RULES).write_text(text)
    message_id, said = _refused(_rules, kit)
    assert message_id == "PACKAGE_ASSEMBLY_RULES"
    assert said.startswith(str(kit / RULES)) and words in said
    report = tp.check_package(kit)
    assert [(f.message_id, f.where, f.text) for f in report.findings["A"]] == [
        ("PACKAGE_ASSEMBLY_RULES", "assembly_rules.path", said)]
    assert report.passes("B") and report.passes("C")


def test_the_pad_distance_may_be_missing_without_wire_bond_pads(kit):
    (kit / RULES).write_text(_with(lambda f: f["rules"].pop("ASM_g")))
    _edit(kit, external=None)
    assert _rules(kit).values == {"ASM_b": 120.0, "ASM_e": 10000.0}


def test_a_file_of_a_newer_form_is_read_with_a_warning_that_says_what_is_refused(kit):
    (kit / RULES).write_text(_with(lambda f: f.update(version="0.4")))
    seen = []
    with pytest.warns(tp.ContractVersionWarning):
        assert _rules(kit, on_warn=seen.append).values["ASM_b"] == 120.0
    (text,) = seen
    assert "version '0.4' is newer than the supported '0.3'" in text
    assert text.endswith("; anything in it that this version does not know is refused")
    (kit / RULES).write_text(_with(lambda f: (f.update(version="0.4"), f["rules"].update(ASM_h=1))))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert "ASM_h" in _refused(_rules, kit)[1]


@pytest.mark.parametrize("raw, message_id", [
    ("../rules.json", "PACKAGE_MEMBER_PATH"), ("/rules.json", "PACKAGE_MEMBER_PATH"),
    ("libs.tech/adk/none.json", "PACKAGE_MEMBER_MISSING"), ("libs.tech/adk", "PACKAGE_MEMBER_MISSING")])
def test_a_file_that_is_not_there_is_never_no_file(kit, raw, message_id):
    _edit(kit, assembly_rules={"path": raw})
    said = _refused(_rules, kit)
    assert said[0] == message_id and repr(raw) in said[1]
    assert [(f.message_id, f.where) for f in tp.check_package(kit).findings["A"]] == [
        (message_id, "assembly_rules.path")]


def test_the_list_of_rules_is_the_schemas():
    schema = json.loads((ROOT / "schemas" / "rule_params.schema.json").read_text())
    names = ["ASM_b", "ASM_e", "ASM_g"]
    assert sorted(schema["properties"]["rules"]["properties"]) == names
    assert sorted(schema["properties"]["rule_descriptions"]["properties"]) == names
    assert schema["additionalProperties"] is False
    for part in ("rules", "rule_descriptions"):
        assert schema["properties"][part]["additionalProperties"] is False


# --- the version that goes with the key --------------------------------------

@pytest.mark.parametrize("version", ["1.0", "1.5", "1.6"])
def test_the_key_needs_major_2(kit, version):
    _edit(kit, schema_version=version)
    message_id, said = _refused(tp.load_manifest, kit)
    assert message_id == "PACKAGE_SCHEMA_VERSION"
    assert said == (f"{tp.manifest_path(kit)}: assembly_rules needs schema_version 2.0 or later, "
                    f"and this package states {version}. An older tool would skip it and use other "
                    "distances. Raise schema_version to 2.0.")


def test_the_rules_need_the_adapter_they_belong_to(kit):
    _edit(kit, adapters=None)
    message_id, said = _refused(tp.load_manifest, kit)
    assert message_id == "PACKAGE_SCHEMA_INVALID"
    assert said.endswith("assembly_rules needs adapters beside it. A tool compares the interposer "
                         "adapter in use with the one named there before it uses these rules.")


def test_a_package_that_needs_a_newer_reader_is_refused(kit):
    """Before the schema: the newer key may stand inside a closed member."""
    _edit(kit, schema_version="2.1", requires_reader="2.1",
          assembly_rules={"path": RULES, "by_method": {}})
    message_id, said = _refused(tp.load_manifest, kit)
    assert message_id == "PACKAGE_SCHEMA_VERSION"
    assert said == (f"{tp.manifest_path(kit)}: requires_reader: this package needs a reader of "
                    "schema 2.1 or later, and this chiplet_format_io reads up to 2.0. Use a newer "
                    "chiplet_format_io.")


@pytest.mark.parametrize("floor, words", [
    ("two", 'requires_reader "two" is not a version. Write it as "MAJOR.MINOR", for example "2.1".'),
    (2.0, 'requires_reader 2.0 is not a version. Write it as "MAJOR.MINOR", for example "2.1".'),
    ("2.1", "requires_reader 2.1 is above this package's schema_version 2.0. A package never needs "
            "a newer reader than its own version. Lower requires_reader or raise schema_version.")])
def test_a_floor_that_says_nothing_is_refused(kit, floor, words):
    _edit(kit, requires_reader=floor)
    assert _refused(tp.load_manifest, kit) == (
        "PACKAGE_SCHEMA_INVALID", f"{tp.manifest_path(kit)}: {words}")


def test_the_floor_needs_major_2(tmp_path):
    root = _copy(tmp_path, schema_version="1.5", requires_reader="1.5")
    message_id, said = _refused(tp.load_manifest, root)
    assert message_id == "PACKAGE_SCHEMA_VERSION"
    assert "requires_reader needs schema_version 2.0 or later" in said


def test_a_floor_this_reader_meets_is_read(kit):
    _edit(kit, requires_reader="2.0")
    assert tp.load_manifest(kit)["requires_reader"] == "2.0"
    _edit(kit, schema_version="2.1")
    with pytest.warns(tp.ContractVersionWarning):
        assert _rules(kit).values["ASM_b"] == 120.0


def test_a_later_key_to_obey_needs_the_floor(kit, monkeypatch):
    """No such key exists yet, so the rule is held on an invented one."""
    monkeypatch.setitem(tpv.OBEYED_SINCE, "invented", "2.1")
    monkeypatch.setattr(tpv, "ACCEPTED_TECHNOLOGY_PACKAGE_VERSIONS", ("1.5", "2.1"))
    _edit(kit, schema_version="2.1", invented={})
    message_id, said = _refused(tp.load_manifest, kit)
    assert message_id == "PACKAGE_SCHEMA_VERSION"
    assert said.endswith('a tool that does not know invented must not read this package, so the '
                         'package needs requires_reader "2.1" or later. Add it beside '
                         "schema_version.")
    _edit(kit, requires_reader="2.1")
    assert _refused(tp.load_manifest, kit)[0] == "PACKAGE_SCHEMA_INVALID"  # past the guard


def test_a_major_neither_knows_is_refused_with_both_named(kit):
    _edit(kit, schema_version="3.0")
    message_id, said = _refused(tp.load_manifest, kit)
    assert message_id == "PACKAGE_SCHEMA_VERSION"
    assert "1.5" in said and "2.0" in said


# --- both majors side by side ------------------------------------------------

@pytest.mark.parametrize("name, extra", [
    ("synthetic_carrier", {}), ("synthetic_carrier", {"carrier_devices": DEVICES}),
    ("intm4tm2", {})])
def test_a_package_at_the_last_minor_of_1_means_the_same_as_2_0(tmp_path, name, extra):
    """What lets one reader keep both majors with one code path."""
    read, found = [], []
    for version in ("1.5", "2.0"):
        root = _copy(tmp_path, name, version, schema_version=version, **extra)
        manifest = tp.load_manifest(root)
        assert manifest.pop("schema_version") == version
        read.append(manifest)
        report = tp.check_package(root)
        found.append(json.dumps(report._replace(root="")).replace(str(root), "ROOT"))
    assert read[0] == read[1] and found[0] == found[1]
    assert not extra or "carrier_devices" in read[0]


@pytest.mark.parametrize("version, last", [("1.6", "1.5"), ("2.1", "2.0")])
def test_newer_is_judged_by_the_packages_own_major(tmp_path, version, last):
    root = _copy(tmp_path, schema_version=version, later={"a": 1})
    seen = []
    with pytest.warns(tp.ContractVersionWarning):
        assert "later" not in tp.load_manifest(root, on_warn=seen.append)
    assert any(f"'later' is not known to technology package {last} and is ignored" in text
               for text in seen)


@pytest.mark.parametrize("version", ["1.5", "2.0"])
def test_an_unknown_key_at_a_known_version_is_refused(tmp_path, version):
    root = _copy(tmp_path, schema_version=version, later={"a": 1})
    assert _refused(tp.load_manifest, root)[0] == "PACKAGE_SCHEMA_INVALID"
