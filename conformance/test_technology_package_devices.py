# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The package's carrier device list (``carrier_devices``, package formats 1.2 and 1.3).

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
