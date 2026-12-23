# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The package's carrier device list (``carrier_devices``, package formats 1.2 to 1.5).

The synthetic carrier gains three rows: ``cap_cmim`` (two terminals, no DC
path), ``tst_shunt`` (another name, terminals ``A`` and ``B``, ``A`` on the
other metal, no DC path) and ``tst_tap`` (three terminals, one DC-connected
pair). Each refusal is one thing changed in a copy that passes, so the copy
is the control. The validator names the PDK's own refusal function and never
imports it, so the fixture's function writes a marker if it is ever run.
"""

import copy
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "reference" / "python"))

from chiplet_format_io import technology_package as tp  # noqa: E402

FIXTURE = ROOT / "conformance" / "fixtures" / "technology_package" / "synthetic_carrier"
#: The synthetic carrier's validation output at the 1.1 reader (the base of this change), so a 1.1
#: package reads the same, byte for byte, after the device list arrives.
REPORT_1_1 = ROOT / "conformance" / "fixtures" / "technology_package" / "synthetic_carrier.report_1_1.json"
REFUSAL = "libs.tech/adk/devices/refusal.py"
DEVICES = {
    "cap_cmim": {
        "pcell": {"library": "Synthetic", "cell": "cmim"},
        "terminals": {"PLUS": {"layer": "R2"}, "MINUS": {"layer": "R1"}},
        "params": {"w": {"unit": "um", "default": 6.99, "min": 1.14},
                   "l": {"unit": "um", "default": 6.99, "min": 1.14}},
        "refusal": {"file": REFUSAL, "function": "cmim_refusal", "args": ["w", "l"]},
        "dc_groups": [],
    },
    "tst_shunt": {
        "pcell": {"library": "Synthetic", "cell": "shunt"},
        "terminals": {"A": {"layer": "R1"}, "B": {"layer": "R2"}},
        "params": {"l": {"unit": "um", "default": 2.0, "min": 0.5, "max": 50.0}},
        "dc_groups": [],
    },
    "tst_tap": {
        "pcell": {"library": "Synthetic", "cell": "tap"},
        "terminals": {"A": {"layer": "R1"}, "B": {"layer": "R1"}, "T": {"layer": "R2"}},
        "params": {"w": {"unit": "um", "default": 3.0}},
        "dc_groups": [["A", "B"]],
    },
}


def report_text(report):
    """A report as plain data: what a caller of the validator reads."""
    return json.dumps({
        "findings": {name: [[f.message_id, f.where, f.text] for f in found]
                     for name, found in sorted(report.findings.items())},
        "notes": [[f.message_id, f.where, f.text] for f in report.notes],
    }, indent=1) + "\n"


@pytest.fixture
def package(tmp_path):
    root = tmp_path / "synthetic_carrier"
    shutil.copytree(FIXTURE, root)
    (root / "libs.tech" / "adk" / "devices").mkdir()
    (root / REFUSAL).write_text(
        "from pathlib import Path\n"
        "Path(__file__).with_name('RAN').write_text('imported')\n"
        "def cmim_refusal(w, l):\n    return None\n", encoding="utf-8")
    _edit(root, lambda m: m.update(schema_version="1.2", carrier_devices=copy.deepcopy(DEVICES)))
    return root


def _edit(root, change):
    path = tp.manifest_path(root)
    manifest = json.loads(path.read_text())
    change(manifest)
    path.write_text(json.dumps(manifest, indent=2) + "\n")


def _device(root, name, change):
    _edit(root, lambda m: change(m["carrier_devices"][name]))


def _found(root):
    """The one finding of set B, every other set passing."""
    report = tp.check_package(root)
    others = [name for name in tp.SET_MEMBERS if name != "B" and not report.passes(name)]
    assert others == []
    (finding,) = report.findings["B"]
    return finding.message_id, finding.where, finding.text


def test_the_device_list_passes_every_set_and_its_refusal_is_never_run(package):
    report = tp.check_package(package)
    assert [name for name in tp.SET_MEMBERS if not report.passes(name)] == []
    assert not (package / "libs.tech" / "adk" / "devices" / "RAN").exists()


def test_a_1_1_package_reads_as_it_did():
    assert report_text(tp.check_package(FIXTURE)) == REPORT_1_1.read_text()


def test_a_terminal_on_a_layer_the_stack_does_not_name(package):
    _device(package, "cap_cmim", lambda d: d["terminals"]["PLUS"].update(layer="M9"))
    assert _found(package) == (
        "PACKAGE_DEVICE_LAYER", "carrier_devices.cap_cmim.terminals.PLUS.layer",
        "'M9' is not a metal the stack file names (its metals: R1, R2)")


@pytest.mark.parametrize("param, change, bounds", [
    ("w", {"default": 0.5}, "[1.14, inf]"),
    ("l", {"default": 60.0}, "[0.5, 50.0]"),
], ids=["below-min", "above-max"])
def test_a_default_outside_its_range(package, param, change, bounds):
    device = "cap_cmim" if param == "w" else "tst_shunt"
    _device(package, device, lambda d: d["params"][param].update(change))
    default = change["default"]
    assert _found(package) == (
        "PACKAGE_DEVICE_DEFAULT", f"carrier_devices.{device}.params.{param}.default",
        f"the default {default} is outside {bounds}")


def test_a_refusal_argument_the_device_has_no_parameter_for(package):
    _device(package, "cap_cmim", lambda d: d["refusal"].update(args=["w", "x"]))
    assert _found(package) == (
        "PACKAGE_DEVICE_ARG", "carrier_devices.cap_cmim.refusal.args",
        "'x' is not one of the device's params (w, l)")


@pytest.mark.parametrize("raw, message_id", [
    ("libs.tech/adk/devices/absent.py", "PACKAGE_MEMBER_MISSING"),
    ("../refusal.py", "PACKAGE_MEMBER_PATH"),
], ids=["missing", "outside-the-root"])
def test_a_refusal_file_is_a_member_path(package, raw, message_id):
    _device(package, "cap_cmim", lambda d: d["refusal"].update(file=raw))
    assert _found(package)[:2] == (message_id, "carrier_devices.cap_cmim.refusal.file")


@pytest.mark.parametrize("value, message_id, text", [
    ("AB", "PACKAGE_DEVICE_DC_GROUPS_FORM",
     "'AB' is not a list of lists of terminal names; leave dc_groups out when the package does not say"),
    ([["A", 1]], "PACKAGE_DEVICE_DC_GROUPS_FORM",
     "[['A', 1]] is not a list of lists of terminal names; leave dc_groups out when the package does not say"),
    ([["A", "Z"]], "PACKAGE_DEVICE_DC_GROUPS_TERMINAL",
     "'Z' is not one of the device's terminals (A, B, T)"),
    ([["A", "B"], ["B", "T"]], "PACKAGE_DEVICE_DC_GROUPS_OVERLAP",
     "'B' is in groups 1 and 2; a terminal is in one DC group at most"),
    ([["A", "B"], ["T"]], "PACKAGE_DEVICE_DC_GROUPS_SIZE",
     "group 2 holds 1 terminal(s); a DC group joins two or more, and a terminal in no group is on no DC path"),
    ([["A", "A"]], "PACKAGE_DEVICE_DC_GROUPS_SIZE",
     "group 1 holds 1 terminal(s); a DC group joins two or more, and a terminal in no group is on no DC path"),
], ids=["not-a-list", "not-strings", "unknown-terminal", "two-groups", "one-terminal", "one-terminal-twice"])
def test_dc_groups_are_sets_of_the_device_s_own_terminals(package, value, message_id, text):
    _device(package, "tst_tap", lambda d: d.update(dc_groups=value))
    assert _found(package) == (message_id, "carrier_devices.tst_tap.dc_groups", text)


def _fixed(root, fixed, version="1.3"):
    _edit(root, lambda m: m.update(schema_version=version))
    _device(root, "cap_cmim", lambda d: d["pcell"].update(fixed=fixed))


def _refused(root):
    with pytest.raises(tp.TechnologyPackageError) as refused:
        tp.load_manifest(root)
    return refused.value.message_id, str(refused.value)


def test_a_cell_s_fixed_arguments_are_read_as_they_stand(package):
    fixed = {"mode": "size", "fingers": 2, "guard": False}
    _fixed(package, fixed)
    seen = []
    report = tp.check_package(package, on_warn=seen.append)
    assert seen == [] and [name for name in tp.SET_MEMBERS if not report.passes(name)] == []
    assert tp.load_manifest(package)["carrier_devices"]["cap_cmim"]["pcell"]["fixed"] == fixed


@pytest.mark.parametrize("fixed", [{}, {"": 1}, {"mode": None}, {"mode": ["size"]}, "size"],
                         ids=["empty", "no-name", "null", "list", "not-an-object"])
def test_fixed_arguments_are_named_strings_numbers_or_booleans(package, fixed):
    _fixed(package, fixed)
    message_id, text = _refused(package)
    assert message_id == "PACKAGE_SCHEMA_INVALID" and "carrier_devices/cap_cmim/pcell/fixed" in text


@pytest.mark.parametrize("version", ["1.0", "1.2", "1.2.7"])
def test_fixed_arguments_need_the_format_that_adds_them(package, version):
    _fixed(package, {"mode": "size"}, version)
    message_id, text = _refused(package)
    assert message_id == "PACKAGE_SCHEMA_VERSION"
    assert text.endswith(
        "technology.json: carrier_devices.cap_cmim.pcell.fixed needs package format 1.3, and this "
        f'package states {version}. Set its schema_version to "1.3".')


GRID_REFUSED = (
    "technology.json: from package format 1.3 on, a package with carrier_devices needs a "
    "manufacturing_grid_um above 0. The positions of the devices are checked against that "
    "grid. Set it to the manufacturing grid of the process, such as 0.005.")


@pytest.mark.parametrize("grid", [None, float("nan"), float("inf")], ids=["absent", "nan", "inf"])
@pytest.mark.parametrize("version", ["1.3", "1.10"])
def test_from_1_3_on_a_package_with_devices_states_its_grid(package, grid, version):
    _edit(package, lambda m: m.pop("manufacturing_grid_um") if grid is None
          else m.update(manufacturing_grid_um=grid))
    before = tp.load_manifest(package)
    assert before["schema_version"] == "1.2" and before["carrier_devices"] == DEVICES
    _edit(package, lambda m: m.update(schema_version=version))
    message_id, text = _refused(package)
    assert message_id == "PACKAGE_SCHEMA_INVALID" and text.endswith(GRID_REFUSED)
    _edit(package, lambda m: m.update(carrier_devices={}))
    assert tp.load_manifest(package)["schema_version"] == version


def test_a_grid_too_large_for_a_float_is_read_not_a_crash(package):
    _edit(package, lambda m: m.update(schema_version="1.3", manufacturing_grid_um=10 ** 400))
    assert tp.load_manifest(package)["manufacturing_grid_um"] == 10 ** 400


@pytest.mark.parametrize("value, shown", [(float("nan"), "nan"), (float("-inf"), "-inf")])
def test_a_fixed_number_is_finite(package, value, shown):
    _fixed(package, {"mode": "size", "guard": True, "turns": 10 ** 400})
    assert tp.check_package(package).passes("B")
    _fixed(package, {"mode": "size", "length": value})
    message_id, text = _refused(package)
    assert message_id == "PACKAGE_SCHEMA_INVALID" and text.endswith(
        f"carrier_devices.cap_cmim.pcell.fixed.length is {shown}. Set it to a finite number.")


def test_the_two_rules_of_1_3_are_told_one_after_the_other(package):
    _fixed(package, {"mode": "size"}, "1.2")
    _edit(package, lambda m: m.pop("manufacturing_grid_um"))
    assert _refused(package)[1].endswith('Set its schema_version to "1.3".')
    _edit(package, lambda m: m.update(schema_version="1.3"))
    assert _refused(package)[1].endswith(GRID_REFUSED)
    _edit(package, lambda m: m.update(manufacturing_grid_um=0.005))
    assert tp.check_package(package).passes("B")


def test_a_name_is_fixed_or_a_parameter_never_both(package):
    _fixed(package, {"mode": "size", "w": 5})
    assert _found(package) == (
        "PACKAGE_DEVICE_FIXED", "carrier_devices.cap_cmim.pcell.fixed",
        "'w' is in both fixed and params. Keep it in only one of them: an entry cannot "
        "set a fixed value.")


def test_a_device_that_does_not_say_its_dc_groups_passes(package):
    _device(package, "tst_tap", lambda d: d.pop("dc_groups"))
    report = tp.check_package(package)
    assert [name for name in tp.SET_MEMBERS if not report.passes(name)] == []



def test_an_unreadable_stack_is_reported_once_and_judges_no_terminal(package):
    """The device check reads the stack the stack check read: one finding for
    the file, and no terminal judged against metals it could not read."""
    stack = package / "libs.tech" / "synthetic_carrier_stack.json"
    stack.write_text("{not json")
    report = tp.check_package(package)
    ids = [f.message_id for name in report.findings for f in report.findings[name]]
    assert ids.count("PACKAGE_MEMBER_UNREADABLE") == 1
    assert "PACKAGE_DEVICE_LAYER" not in ids


def test_an_unreadable_stack_still_judges_defaults_args_and_dc_groups(package):
    """Only the terminal layers need the stack: a bad default is still found."""
    (package / "libs.tech" / "synthetic_carrier_stack.json").write_text("{not json")
    _device(package, "cap_cmim", lambda d: d["params"]["w"].update(default=0.5))
    report = tp.check_package(package)
    ids = [f.message_id for f in report.findings["B"]]
    assert "PACKAGE_DEVICE_DEFAULT" in ids and not report.passes("B")


SYMBOL = "libs.tech/adk/devices/cap.sym"
#: A symbol file as Xschem writes one. A line in its texts that looks like a pin is none,
#: nor is a box on another layer.
SYMBOL_TEXT = """v {xschem version=3.4.8RC file_version=1.3
B 5 0 0 1 1 {name=in_a_comment}
}
G {}
K {type=capacitor
format="@name @pinlist @model w=@w l=@l"
template="name=C1 w=7.0e-6 l=7.0e-6"
B 5 0 0 1 1 \\{name=in_a_text\\}
}
V {}
S {}
E {}
L 4 0 2.5 0 30 {}
B 4 -5 -5 5 5 {name=a_box}
B 5 -2.5 -32.5 2.5 -27.5 {name=c0 dir=inout}
B 5 -2.5 27.5 2.5 32.5 {dir=inout goto="name=not_this" name="c1"}
T {@name} 15 -28.75 0 0 0.2 0.2 {}
"""
DERIVED = {"capacitance": {"file": REFUSAL, "function": "cmim_capacitance",
                           "args": ["w", "l"], "unit": "F"}}
XSCHEM = {"symbol": SYMBOL, "pins": {"c0": "PLUS", "c1": "MINUS"}, "params": {"w": "w", "l": "l"}}


@pytest.fixture
def package_1_4(package):
    """``cap_cmim`` with both members of 1.4; the control of every refusal below."""
    (package / SYMBOL).write_text(SYMBOL_TEXT, encoding="utf-8")
    _edit(package, lambda m: m.update(schema_version="1.4"))
    _device(package, "cap_cmim", lambda d: d.update(copy.deepcopy(
        {"derived": DERIVED, "xschem": XSCHEM})))
    return package


def test_a_row_with_a_derived_value_and_a_symbol_passes_and_runs_nothing(package_1_4):
    seen = []
    report = tp.check_package(package_1_4, on_warn=seen.append)
    assert seen == [] and [name for name in tp.SET_MEMBERS if not report.passes(name)] == []
    assert not (package_1_4 / "libs.tech" / "adk" / "devices" / "RAN").exists()


def test_a_package_with_neither_member_reads_the_same_at_1_4(package):
    _edit(package, lambda m: m.update(schema_version="1.3"))
    before = report_text(tp.check_package(package))
    _edit(package, lambda m: m.update(schema_version="1.4"))
    assert report_text(tp.check_package(package)) == before


@pytest.mark.parametrize("version", ["1.2", "1.3"])
@pytest.mark.parametrize("key", ["derived", "xschem"])
def test_a_member_of_1_4_needs_its_format(package_1_4, key, version):
    other = {"derived": "xschem", "xschem": "derived"}[key]
    _device(package_1_4, "cap_cmim", lambda d: d.pop(other))
    _edit(package_1_4, lambda m: m.update(schema_version=version))
    message_id, text = _refused(package_1_4)
    assert message_id == "PACKAGE_SCHEMA_VERSION" and text.endswith(
        f"technology.json: carrier_devices.cap_cmim.{key} needs package format 1.4, and this "
        f'package states {version}. Set its schema_version to "1.4".')


def test_the_newest_format_a_package_needs_is_told_first(package_1_4):
    _fixed(package_1_4, {"mode": "size"}, "1.2")
    assert _refused(package_1_4)[1].endswith('Set its schema_version to "1.4".')


@pytest.mark.parametrize("change", [
    lambda d: d["derived"]["capacitance"].update(unit="fF"),
    lambda d: d["derived"]["capacitance"].pop("unit"),
    lambda d: d["derived"].update({"": copy.deepcopy(DERIVED["capacitance"])}),
    lambda d: d["xschem"].pop("symbol"),
    lambda d: d["xschem"].update(units="um"),
    lambda d: d["xschem"].update(pins={"": "PLUS", "c1": "MINUS"}),
], ids=["unit-unknown", "unit-absent", "no-name", "symbol-absent", "another-key", "unnamed-pin"])
def test_the_members_of_1_4_are_closed(package_1_4, change):
    _device(package_1_4, "cap_cmim", change)
    message_id, text = _refused(package_1_4)
    assert message_id == "PACKAGE_SCHEMA_INVALID"
    assert "cap_cmim" in text and ("derived" in text or "xschem" in text)


def test_a_derived_value_s_argument_is_a_parameter(package_1_4):
    _device(package_1_4, "cap_cmim",
            lambda d: d["derived"]["capacitance"].update(args=["w", "d"]))
    assert _found(package_1_4) == (
        "PACKAGE_DEVICE_ARG", "carrier_devices.cap_cmim.derived.capacitance.args",
        "'d' is not one of the device's params (w, l)")


@pytest.mark.parametrize("member", ["derived.capacitance.file", "xschem.symbol"])
@pytest.mark.parametrize("raw, message_id", [("../outside", "PACKAGE_MEMBER_PATH"),
                                             ("libs.tech/gone", "PACKAGE_MEMBER_MISSING")])
def test_a_file_of_1_4_is_inside_the_package_and_there(package_1_4, member, raw, message_id):
    def change(device):
        *parents, last = member.split(".")
        for key in parents:
            device = device[key]
        device[last] = raw

    _device(package_1_4, "cap_cmim", change)
    assert _found(package_1_4)[:2] == (message_id, f"carrier_devices.cap_cmim.{member}")


@pytest.mark.parametrize("pins, message_id, text", [
    ({"c0": "PLUS", "c1": "GND"}, "PACKAGE_DEVICE_XSCHEM_TERMINAL",
     ["'GND' is not one of the device's terminals (PLUS, MINUS)",
      "pins leaves out the terminal 'MINUS'. Give it a pin of the symbol."]),
    ({"c0": "PLUS", "c1": "PLUS"}, "PACKAGE_DEVICE_XSCHEM_TERMINAL",
     ["pins gives the terminal 'PLUS' to more than one pin (c0, c1). Give each terminal to "
      "one pin.", "pins leaves out the terminal 'MINUS'. Give it a pin of the symbol."]),
    ({"c0": "PLUS", "c2": "MINUS"}, "PACKAGE_DEVICE_XSCHEM_PIN",
     ["'c2' is not a pin of the symbol file (its pins: c0, c1)",
      "the symbol file has the pin 'c1', and pins leaves it out. Name the device's terminal "
      "that this pin stands for."]),
], ids=["not-a-terminal", "twice", "not-a-pin"])
def test_the_symbol_s_pins_are_the_terminals_once_each(package_1_4, pins, message_id, text):
    _device(package_1_4, "cap_cmim", lambda d: d["xschem"].update(pins=pins))
    assert [(f.message_id, f.where, f.text) for f in tp.check_package(package_1_4).findings["B"]] \
        == [(message_id, "carrier_devices.cap_cmim.xschem.pins", line)
            for line in text]


@pytest.mark.parametrize("params, text", [
    ({"w": "w", "l": "l", "d": "d"}, "'d' is not one of the device's params (w, l)"),
    ({"w": "w"}, "params leaves out the parameter 'l'. Give it an attribute of the symbol."),
    ({"w": "w", "l": "l", "width": "w"}, "params gives the parameter 'w' to more than one "
     "attribute (w, width). Give each parameter to one attribute."),
], ids=["not-a-parameter", "left-out", "twice"])
def test_the_symbol_s_attributes_are_the_parameters_once_each(package_1_4, params, text):
    _device(package_1_4, "cap_cmim", lambda d: d["xschem"].update(params=params))
    assert _found(package_1_4) == (
        "PACKAGE_DEVICE_XSCHEM_PARAM", "carrier_devices.cap_cmim.xschem.params", text)


@pytest.mark.parametrize("attribute", ["name", "chiplet_w"])
def test_an_attribute_the_tools_write_is_no_parameter(package_1_4, attribute):
    _device(package_1_4, "cap_cmim",
            lambda d: d["xschem"].update(params={attribute: "w", "l": "l"}))
    assert _found(package_1_4) == (
        "PACKAGE_DEVICE_XSCHEM_RESERVED", "carrier_devices.cap_cmim.xschem.params",
        f"{attribute!r} cannot be used for a parameter: the tools write 'name' and every "
        "attribute that begins with 'chiplet_' themselves. Give the symbol's attribute another "
        "name.")


def test_a_symbol_file_that_is_not_text_is_named_and_judges_no_pin(package_1_4):
    (package_1_4 / SYMBOL).write_bytes(b"B 5 0 0 1 1 {name=\xff}\n")
    assert _found(package_1_4)[:2] == (
        "PACKAGE_MEMBER_UNREADABLE", "carrier_devices.cap_cmim.xschem.symbol")


def test_another_device_takes_the_members_with_its_own_names(package_1_4):
    symbol = SYMBOL.replace("cap", "shunt")
    (package_1_4 / symbol).write_text(SYMBOL_TEXT.replace("c0", "P[1]").replace("c1", "N"),
                                      encoding="utf-8")
    _device(package_1_4, "tst_shunt", lambda d: d.update(
        derived={"resistance": {"file": REFUSAL, "function": "shunt_ohm", "args": ["l"],
                                "unit": "ohm"}},
        xschem={"symbol": symbol, "pins": {"P[1]": "B", "N": "A"}, "params": {"len": "l"}}))
    report = tp.check_package(package_1_4)
    assert [name for name in tp.SET_MEMBERS if not report.passes(name)] == []


@pytest.fixture
def package_1_5(package_1_4):
    """``capacitance`` marked with both keys of 1.5; the control of every refusal below."""
    _edit(package_1_4, lambda m: m.update(schema_version="1.5"))
    _mark(package_1_4, assumed=True, backside="none")
    return package_1_4


def _mark(root, **keys):
    _device(root, "cap_cmim", lambda d: d["derived"]["capacitance"].update(keys))


def _capacitance(root, seen):
    manifest = tp.load_manifest(root, on_warn=seen.append)
    return manifest["carrier_devices"]["cap_cmim"]["derived"]["capacitance"]


@pytest.mark.parametrize("backside", ["none", "grounded", "not_connected"])
@pytest.mark.parametrize("assumed", [True, False])
def test_a_derived_value_says_if_it_is_assumed_and_for_which_backside(
        package_1_5, assumed, backside):
    _mark(package_1_5, assumed=assumed, backside=backside)
    seen = []
    stated = _capacitance(package_1_5, seen)
    assert (stated["assumed"], stated["backside"]) == (assumed, backside)
    assert seen == []
    assert tp.check_package(package_1_5).passes("B")


def test_an_unmarked_package_reads_the_same_at_1_5(package_1_4):
    before = report_text(tp.check_package(package_1_4))
    _edit(package_1_4, lambda m: m.update(schema_version="1.5"))
    assert report_text(tp.check_package(package_1_4)) == before


@pytest.mark.parametrize("key, word", [("assumed", True), ("assumed", False),
                                       ("backside", "none")])
def test_a_mark_needs_its_format(package_1_4, key, word):
    _mark(package_1_4, **{key: word})
    message_id, text = _refused(package_1_4)
    assert message_id == "PACKAGE_SCHEMA_VERSION" and text.endswith(
        f"technology.json: carrier_devices.cap_cmim.derived.capacitance.{key} needs package "
        'format 1.5, and this package states 1.4. Set its schema_version to "1.5".')


def _higher_minor():
    major, minor = tp.SUPPORTED_TECHNOLOGY_PACKAGE_VERSION.split(".")
    return f"{major}.{int(minor) + 1}"


BAD_MARKS = {"another-word": {"backside": "floating"}, "null": {"backside": None},
             "text": {"assumed": "yes"}, "number": {"assumed": 1}, "another-key": {"asumed": True}}


@pytest.mark.parametrize("keys", BAD_MARKS.values(), ids=BAD_MARKS)
def test_the_marks_are_closed_at_the_reader_s_own_format(package_1_5, keys):
    _mark(package_1_5, **keys)
    message_id, text = _refused(package_1_5)
    assert message_id == "PACKAGE_SCHEMA_INVALID"
    assert "carrier_devices/cap_cmim/derived/capacitance" in text


@pytest.mark.parametrize("keys, named", [
    ({"holds_up_to_ghz": 5}, ["holds_up_to_ghz"]),
    ({"backside": "thinned"}, ["backside 'thinned'"]),
    ({"backside": "thinned", "corner": "typ"}, ["backside 'thinned'", "corner"]),
], ids=["key", "word", "both"])
def test_a_newer_package_s_mark_is_passed_on_and_named(package_1_5, keys, named):
    _edit(package_1_5, lambda m: m.update(schema_version=_higher_minor()))
    _mark(package_1_5, **keys)
    seen = []
    stated = _capacitance(package_1_5, seen)
    assert {key: stated[key] for key in keys} == keys and stated["assumed"] is True
    assert [text.split("derived.capacitance.")[1] for text in seen
            if "derived.capacitance." in text] == [
        f"{each} is not known to technology package {tp.SUPPORTED_TECHNOLOGY_PACKAGE_VERSION}"
        for each in named]


@pytest.mark.parametrize("change", [
    lambda d: d["derived"]["capacitance"].update(backside=None),
    lambda d: d["derived"]["capacitance"].update(assumed="yes"),
    lambda d: d["derived"]["capacitance"].update(unit="fF"),
    lambda d: d["derived"]["capacitance"].pop("function"),
    lambda d: d["derived"].update(capacitance="1 fF"),
    lambda d: d.update(derived=[]),
    lambda d: d["xschem"].update(units="um"),
    lambda d: d["refusal"].update(assumed=True),
    lambda d: d["params"]["w"].update(assumed=True),
    lambda d: d.update(assumed=True),
], ids=["word-null", "not-a-boolean", "unit", "no-function", "not-an-object", "derived-is-a-list",
        "in-xschem", "in-refusal", "in-a-parameter", "in-the-row"])
def test_a_newer_package_is_open_only_for_what_a_derived_value_adds(package_1_5, change):
    _edit(package_1_5, lambda m: m.update(schema_version=_higher_minor()))
    assert tp.check_package(package_1_5).passes("B")
    _device(package_1_5, "cap_cmim", change)
    assert _refused(package_1_5)[0] == "PACKAGE_SCHEMA_INVALID"
