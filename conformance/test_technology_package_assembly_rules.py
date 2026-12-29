# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Technology package 2.0: a carrier states its own assembly rules.

``assembly_rules`` names the file, and a reader that skips it would place and
check dies by other distances. So the key exists only in major 2, which an
older reader refuses, and a later key of that kind comes with
``requires_reader``. Every case changes one thing in a copy of the synthetic
carrier; the copy with nothing changed is the control.
"""

import json
import shutil
import sys
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "reference" / "python"))

from chiplet_format_io import technology_package as tp  # noqa: E402
from chiplet_format_io import technology_package_assembly_rules as tpar  # noqa: E402
from chiplet_format_io import technology_package_version as tpv  # noqa: E402

FIXTURES = ROOT / "conformance" / "fixtures" / "technology_package"
RULES = "libs.tech/adk/assembly_rules.json"
STATED = {"description": "Assembly rules of the synthetic carrier, which describes no process.",
          "version": "0.3",
          "rules": {"ASM_b": 120.0, "ASM_e": 10000.0, "ASM_g": 200.0},
          "rule_descriptions": {"ASM_b": "Smallest distance between two dies, invented."}}
OBEYS = tpv.OBEYED_KEYS
DEVICES = {"tap": {"pcell": {"library": "Synthetic", "cell": "tap"},
                   "terminals": {"A": {"layer": "R1"}, "T": {"layer": "R2"}},
                   "params": {"w": {"unit": "um", "default": 3.0}}}}


def _write(root, manifest):
    tp.manifest_path(root).write_text(json.dumps(manifest, indent=2) + "\n")


#: The outline layer each fixture's own layer sheet has.
OUTLINES = {"synthetic_carrier": "Outline", "intm4tm2": "prBoundary"}


def _copy(tmp_path, name="synthetic_carrier", folder="kit", **change):
    """A copy of a fixture; from 2.0 on with the three keys every package of 2.x states."""
    root = tmp_path / folder
    shutil.copytree(FIXTURES / name, root)
    manifest = json.loads(tp.manifest_path(root).read_text())
    manifest.update(change)
    if manifest["schema_version"].startswith("2."):
        manifest.setdefault("assembly_rules", "adk")
        manifest["outline_layer"] = OUTLINES[name]
        manifest["attach"]["landings"] = {
            method: {"pad_metal_shape": "circle", "passivation_opening_shape": "circle"}
            for method in manifest["attach"]["methods"]}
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
    return tp.read_assembly_rules(root, _load(root), **kwargs)


def _load(root, **kwargs):
    """The manifest, for a tool that uses every key a tool must obey."""
    return tp.load_manifest(root, obeys=OBEYS, **kwargs)


# --- the file ----------------------------------------------------------------

def test_the_rules_are_read_as_the_kit_states_them(kit):
    rules = _rules(kit)
    assert rules.path == kit / RULES
    assert rules.values == {"ASM_b": 120.0, "ASM_e": 10000.0, "ASM_g": 200.0}
    assert (rules.member, rules.version) == (RULES, "0.3")
    assert rules.raw == (kit / RULES).read_bytes()
    assert tp.check_package(kit).passes("A")


def test_a_package_with_the_rules_of_the_adk_has_none_of_its_own(tmp_path):
    for version in ("1.5", "2.0"):
        root = _copy(tmp_path, folder=version, schema_version=version)
        assert _rules(root) is None
        assert tp.check_package(root).passes("A")


CASES = json.loads((FIXTURES.parent / "assembly_rules_cases.json").read_text())


def test_the_cases_are_of_the_form_this_reader_reads():
    assert CASES["form"] == tpar.SUPPORTED_ASSEMBLY_RULES_VERSION


@pytest.mark.parametrize("case", CASES["cases"], ids=[case["name"] for case in CASES["cases"]])
def test_a_file_is_read_or_refused_as_every_reader_does(kit, case):
    """The cases other tools run too. A refusal also fails set A."""
    path = kit / RULES
    path.write_text(case["text"])
    if not case.get("wire_bond_pads", True):
        _edit(kit, external=None)
    seen = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if "values" in case:
            assert _rules(kit, on_warn=seen.append).values == case["values"]
            assert "PACKAGE_ASSEMBLY_RULES" not in [
                f.message_id for f in tp.check_package(kit).findings["A"]]
        else:
            message_id, said = _refused(_rules, kit, on_warn=seen.append)
            assert message_id == "PACKAGE_ASSEMBLY_RULES" and str(path) in said
            if case["refused"] is not None:
                assert said == f"{path}{case['refused']}"
            assert [(f.message_id, f.where, f.text) for f in tp.check_package(kit).findings["A"]] == [
                ("PACKAGE_ASSEMBLY_RULES", "assembly_rules.path", said)]
    assert seen == ([f"{path}{case['warned']}"] if "warned" in case else [])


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
    message_id, said = _refused(_load, kit)
    assert message_id == "PACKAGE_SCHEMA_VERSION"
    assert said == (f"{tp.manifest_path(kit)}: assembly_rules needs schema_version 2.0 or later, "
                    f"and this package states {version}. An older tool would skip it and use other "
                    "distances. Raise schema_version to 2.0.")


def test_a_package_that_needs_a_newer_reader_is_refused(kit):
    """Before the schema: the newer key may stand inside a closed member."""
    _edit(kit, schema_version="2.1", requires_reader="2.1",
          assembly_rules={"path": RULES, "by_method": {}})
    message_id, said = _refused(_load, kit)
    assert message_id == "PACKAGE_SCHEMA_VERSION"
    assert said == (f"{tp.manifest_path(kit)}: requires_reader: this package needs a reader of "
                    "schema 2.1 or later, and this tool reads up to 2.0. Use a newer "
                    "version of the tool.")


@pytest.mark.parametrize("floor, words", [
    ("two", 'requires_reader "two" is not a version. Write it as "MAJOR.MINOR", for example "2.1".'),
    (2.0, 'requires_reader 2.0 is not a version. Write it as "MAJOR.MINOR", for example "2.1".'),
    ("2.1", "requires_reader 2.1 is above this package's schema_version 2.0. A package never needs "
            "a newer reader than its own version. Lower requires_reader or raise schema_version.")])
def test_a_floor_that_is_no_version_of_this_package_is_refused(kit, floor, words):
    _edit(kit, requires_reader=floor)
    assert _refused(_load, kit) == (
        "PACKAGE_SCHEMA_INVALID", f"{tp.manifest_path(kit)}: {words}")


def test_the_floor_needs_major_2(tmp_path):
    root = _copy(tmp_path, schema_version="1.5", requires_reader="1.5")
    message_id, said = _refused(tp.load_manifest, root)
    assert message_id == "PACKAGE_SCHEMA_VERSION"
    assert "requires_reader needs schema_version 2.0 or later" in said


def test_a_floor_this_reader_meets_is_read(kit, monkeypatch):
    """No reader of a later minor exists yet, so the rule is held on an invented one."""
    monkeypatch.setattr(tpv, "ACCEPTED_TECHNOLOGY_PACKAGE_VERSIONS", ("1.5", "2.1"))
    _edit(kit, schema_version="2.1", requires_reader="2.1")
    assert _load(kit)["requires_reader"] == "2.1"


def test_a_newer_minor_that_needs_no_newer_reader_is_read(kit):
    _edit(kit, schema_version="2.1")
    with pytest.warns(tp.ContractVersionWarning):
        assert _rules(kit).values["ASM_b"] == 120.0


def test_a_later_key_to_obey_needs_the_floor(kit, monkeypatch):
    """No such key exists yet, so the rule is held on an invented one."""
    monkeypatch.setitem(tpv.LATER_KEYS, "invented", tpv.LaterKey("2.1"))
    monkeypatch.setattr(tpv, "OBEYED_KEYS", (*OBEYS, "invented"))
    monkeypatch.setattr(tpv, "ACCEPTED_TECHNOLOGY_PACKAGE_VERSIONS", ("1.5", "2.1"))
    _edit(kit, schema_version="2.1", invented={})
    message_id, said = _refused(_load, kit)
    assert message_id == "PACKAGE_SCHEMA_VERSION"
    assert said.endswith('a tool that does not know invented must not read this package, so the '
                         'package needs requires_reader "2.1" or later. Add it beside '
                         "schema_version.")
    _edit(kit, requires_reader="2.1")
    message_id, said = _refused(_load, kit)
    assert message_id == "PACKAGE_SCHEMA_VERSION" and "this tool does not use it yet" in said
    assert _refused(tp.load_manifest, kit, obeys=(*OBEYS, "invented"))[0] == (
        "PACKAGE_SCHEMA_INVALID")  # past the guards


@pytest.fixture
def major_3(monkeypatch):
    """A reader of an invented 3.0 with a key of its own, beside 2.0."""
    monkeypatch.setitem(tpv.LATER_KEYS, "invented", tpv.LaterKey("3.0"))
    monkeypatch.setattr(tpv, "OBEYED_KEYS", (*OBEYS, "invented"))
    monkeypatch.setattr(tpv, "ACCEPTED_TECHNOLOGY_PACKAGE_VERSIONS", ("1.5", "2.0", "3.0"))


def test_the_first_of_a_major_needs_no_floor_for_its_own_keys(major_3):
    tpv.check_package_version(Path("kit"), {"schema_version": "3.0", "invented": 1})


def test_the_floor_is_held_to_what_the_reader_knows_of_that_major(major_3):
    with pytest.raises(tp.TechnologyPackageError) as caught:
        tpv.check_package_version(Path("kit"), {"schema_version": "2.7", "requires_reader": "2.7"})
    assert caught.value.text == (
        "kit: requires_reader: this package needs a reader of schema 2.7 or later, and this tool "
        "reads up to 2.0. Use a newer version of the tool.")


def test_a_name_that_is_not_a_key_to_obey_is_a_fault_of_the_caller(kit):
    with pytest.raises(ValueError, match="obeys names requires_reader"):
        tp.load_manifest(kit, obeys=("requires_reader",))


def test_a_major_neither_knows_is_refused_with_both_named(kit):
    _edit(kit, schema_version="3.0")
    message_id, said = _refused(_load, kit)
    assert message_id == "PACKAGE_SCHEMA_VERSION"
    assert "1.5" in said and "2.0" in said


# --- the word for the ADK's rules --------------------------------------------

HOW = ('"adk" for the rules the ADK ships, or {"path": ...} with the file of the interposer\'s '
       "own rules.")


def test_a_package_of_2_says_which_rules_hold(kit):
    """One that says nothing would work with the ADK's distances and nobody would see it."""
    _edit(kit, assembly_rules=None)
    said = _refused(_load, kit)
    assert said == ("PACKAGE_SCHEMA_INVALID", f"{tp.manifest_path(kit)}: The package does not say "
                    f"which assembly rules hold. Add assembly_rules: {HOW}")
    assert _refused(tp.check_package, kit) == said


def test_the_word_needs_no_adapter(kit):
    """The ADK's rules hold with whatever adapter is in use; only a file is tied to one."""
    _edit(kit, assembly_rules="adk", adapters=None)
    assert _rules(kit) is None
    assert tp.check_package(kit).passes("A")


def test_the_word_asks_nothing_of_a_tool(kit):
    """A tool that skips the key uses the ADK's rules, which is what the word says."""
    _edit(kit, assembly_rules="adk")
    others = tuple(key for key in OBEYS if key != "assembly_rules")
    assert tp.load_manifest(kit, obeys=others)["assembly_rules"] == "adk"


def test_the_word_needs_major_2_too(tmp_path):
    root = _copy(tmp_path, schema_version="1.5", assembly_rules="adk")
    message_id, said = _refused(_load, root)
    assert message_id == "PACKAGE_SCHEMA_VERSION"
    assert "assembly_rules needs schema_version 2.0 or later" in said


# --- a tool that knows the reader and not the key ----------------------------

def test_a_tool_that_does_not_use_the_rules_is_stopped(kit):
    """Taking this reader is not using the key: without the guard such a tool works
    with the ADK's distances."""
    others = tuple(key for key in OBEYS if key != "assembly_rules")
    message_id, said = _refused(tp.load_manifest, kit, obeys=others)
    assert message_id == "PACKAGE_SCHEMA_VERSION"
    assert said == (f"{tp.manifest_path(kit)} states assembly_rules, and this tool does not use "
                    "it yet. It would go on without it and could use values that this interposer "
                    "does not have. Use a newer version of the tool. In the tool's "
                    "code: use assembly_rules, then name it in "
                    'load_manifest(..., obeys=("assembly_rules",)).')


@pytest.mark.parametrize("key", OBEYS)
def test_every_key_to_obey_stops_a_tool_that_does_not_name_it(kit, key):
    """The cases are the list itself, so a new key is held without a new test."""
    others = tuple(other for other in OBEYS if other != key)
    message_id, said = _refused(tp.load_manifest, kit, obeys=others)
    assert message_id == "PACKAGE_SCHEMA_VERSION" and f"states {key}, and this tool" in said


def test_a_program_learns_which_keys_its_tools_must_obey(kit, tmp_path):
    """It cannot load the package before it has asked the tools it starts."""
    assert tp.stated_keys(kit) == OBEYS
    assert tp.load_manifest(kit, obeys=tp.stated_keys(kit)) == _load(kit)
    assert tp.stated_keys(_copy(tmp_path, folder="old", schema_version="1.5")) == ()
    _edit(kit, assembly_rules="adk")
    assert tp.stated_keys(kit) == tuple(key for key in OBEYS if key != "assembly_rules")
    _edit(kit, schema_version="3.0")
    assert _refused(tp.stated_keys, kit)[0] == "PACKAGE_SCHEMA_VERSION"


def test_a_package_without_such_a_key_asks_nothing_of_a_tool(tmp_path):
    root = _copy(tmp_path, schema_version="1.5")
    assert tp.load_manifest(root) == _load(root)


def test_a_misspelled_key_of_a_tool_is_an_error_of_its_code(kit):
    with pytest.raises(ValueError, match="obeys names asembly_rules; the keys a tool must obey"):
        tp.load_manifest(kit, obeys=("asembly_rules",))


# --- both majors side by side ------------------------------------------------

@pytest.mark.parametrize("name, extra", [
    ("synthetic_carrier", {}), ("synthetic_carrier", {"carrier_devices": DEVICES}),
    ("intm4tm2", {})])
def test_a_package_at_the_last_minor_of_1_means_the_same_as_2_0(tmp_path, name, extra):
    """What lets one reader keep both majors with one code path."""
    read, found = [], []
    for version in ("1.5", "2.0"):
        root = _copy(tmp_path, name, version, schema_version=version, **extra)
        manifest = _load(root)
        assert manifest.pop("schema_version") == version
        for key in ("assembly_rules", "outline_layer"):
            assert (key in manifest) == (version == "2.0")
            manifest.pop(key, None)
        manifest["attach"].pop("landings", None)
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
        assert "later" not in _load(root, on_warn=seen.append)
    assert any(f"'later' is not known to technology package {last} and is ignored" in text
               for text in seen)


@pytest.mark.parametrize("version", ["1.5", "2.0"])
def test_an_unknown_key_at_a_known_version_is_refused(tmp_path, version):
    root = _copy(tmp_path, schema_version=version, later={"a": 1})
    assert _refused(_load, root)[0] == "PACKAGE_SCHEMA_INVALID"
