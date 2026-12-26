# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The direct current paths carrier devices make between the rails of a source.

Each case is the two-die SOURCE with devices on its nets, read by ``check``
with a package that has a capacitor, a resistor, a coil and a tapped coil as
the interposer PDK states them, and rows made to leave something out.
"""
from __future__ import annotations

import pytest

from chiplet_system_description.source import read_source
from chiplet_system_description.source.checked import read_package_devices
from chiplet_system_description.source.plan import plan

from tests.source_dies import SOURCE, write_source
from tests.test_source_macros import _package

OHM = {"file": "v.py", "function": "r", "args": ["w"], "unit": "ohm"}
HENRY = {"file": "v.py", "function": "l", "args": ["w"], "unit": "H"}


def _row(terminals, groups, **derived):
    row = {"pcell": {"library": "Synthetic", "cell": "x"},
           "terminals": {name: {"layer": "R2"} for name in terminals},
           "params": {"w": {"unit": "um", "default": 2.0}}, "dc_groups": groups}
    if derived:
        row["derived"] = derived
    if groups is None:
        del row["dc_groups"]
    return row


DEVICES = {
    "cap": _row(["PLUS", "MINUS"], []),
    "res": _row(["PLUS", "MINUS"], [["PLUS", "MINUS"]], resistance=OHM),
    "coil": _row(["LA", "LB"], [["LA", "LB"]], inductance=HENRY, resistance=OHM),
    "tapped": _row(["LA", "LB", "LC"], [["LA", "LB", "LC"]], inductance=HENRY, resistance=OHM),
    "wire": _row(["A", "B"], [["A", "B"]]),
    "silent": _row(["A", "B"], None),
}

SHORT = ("rails: {a} and {b} are joined by metal, which is a short circuit: {path}. Take one of "
         "these devices off, or connect it between nets of one voltage")
VOLTS_MISSING = ("rails: {a} and {b} are joined by metal: {path}. That is right only when both have "
                 "the same voltage, so state volts on {missing}")
RESISTOR = ("rails: {a} and {b} are joined through a resistor, so a current flows between them all "
            "the time: {path}")
GROUPS_NOT_STATED = ("macros: {id}: the package does not say whether direct current passes through "
                     "device {device}, so it cannot be checked for a short circuit. Add dc_groups "
                     "to its row in carrier_devices: the sets of terminals that current passes "
                     "between, [] when there are none")
CODES = {"supplies_joined_by_metal", "supply_path_volts_missing", "supplies_joined_by_resistor",
         "device_groups_not_stated", "terminal_on_no_net"}


def _source(entries, rails, links=()):
    """SOURCE with ``entries`` (id: device), ``rails`` (name: class, volts,
    device ends) after its VDD and VSS, whose own ends come first, and links."""
    text = SOURCE.replace('format_version: "1.1"', 'format_version: "1.6"\nrequires_reader: "1.6"')
    macros = "".join(f"    - {{id: {ident}, device: {device}}}\n"
                     for ident, device in entries.items())
    text = text.replace("  buses:\n", f"  macros:\n{macros}  buses:\n", 1)
    more = ""
    for name, (net_class, volts, ends) in rails.items():
        if name in ("VDD", "VSS"):
            old = f"ports: [U1.{name}, U2.{name}]"
            assert old in text
            text = text.replace(old, f"ports: [{', '.join([f'U1.{name}', f'U2.{name}', *ends])}]")
            if volts is not None:
                text = text.replace(f"name: {name}, class: {net_class},",
                                    f"name: {name}, class: {net_class}, volts: {volts},")
                assert f"volts: {volts}" in text
        else:
            stated = "" if volts is None else f" volts: {volts},"
            more += (f"    - {{name: {name}, class: {net_class},{stated} "
                     f"ports: [{', '.join(ends)}]}}\n")
    lines = "".join(f"    - {{a: {a}, b: {b}, net: {net}}}\n" for net, a, b in links)
    head = f"  links:\n{lines}  rails:\n{more}" if lines else f"  rails:\n{more}"
    return text.replace("  rails:\n", head, 1)


def _found(tmp_path, text, devices=None):
    path = write_source(tmp_path, text)
    package, refused = read_package_devices(_package(tmp_path, devices or DEVICES))
    assert refused is None, refused
    topology = plan(read_source(path), unplaced=True, devices=package)
    other = [f.message for f in topology.refusals if f.code not in CODES]
    assert not [m for m in other if "external" not in m], other
    return [(f.code, f.note, f.message) for f in topology.findings if f.code in CODES]


def test_a_coil_from_a_supply_to_a_ground_is_refused(tmp_path):
    text = _source({"L1": "coil"}, {"VDD": ("power", 1.2, ["L1.LA"]),
                                    "VSS": ("ground", None, ["L1.LB"])})
    assert _found(tmp_path, text) == [("supplies_joined_by_metal", False, SHORT.format(
        a="VDD (1.2 V)", b="VSS (ground)", path="VDD, L1 from LA to LB, VSS"))]


def test_a_supply_with_no_volts_is_still_a_short_to_ground(tmp_path):
    text = _source({"L1": "coil"}, {"VDD": ("power", None, ["L1.LA"]),
                                    "VSS": ("ground", None, ["L1.LB"])})
    assert [code for code, _, _ in _found(tmp_path, text)] == ["supplies_joined_by_metal"]


def test_two_coils_in_a_chain_through_a_signal_net_are_both_named(tmp_path):
    text = _source({"L1": "coil", "L2": "tapped"},
                   {"VDD": ("power", 1.2, ["L1.LA"]), "VSS": ("ground", None, ["L2.LC"])},
                   links=[("MID", "L1.LB", "L2.LA")])
    refused = [message for code, note, message in _found(tmp_path, text) if not note]
    assert refused == [SHORT.format(
        a="VDD (1.2 V)", b="VSS (ground)",
        path="VDD, L1 from LA to LB, MID, L2 from LA to LC, VSS")]


def test_a_coil_to_a_supply_with_no_volts_asks_for_them(tmp_path):
    text = _source({"L1": "coil"}, {"VDD": ("power", 1.2, ["L1.LA"]),
                                    "VPLL": ("power", None, ["L1.LB"])})
    [(code, note, message)] = _found(tmp_path, text)
    assert (code, note) == ("supply_path_volts_missing", False)
    # The rails are named in the file's order, and VPLL's line is first.
    assert message == VOLTS_MISSING.format(a="VPLL (no volts stated)", b="VDD (1.2 V)",
                                           path="VPLL, L1 from LB to LA, VDD", missing="VPLL")


def test_a_coil_between_supplies_of_the_same_volts_passes(tmp_path):
    text = _source({"L1": "coil"}, {"VDD": ("power", 1.2, ["L1.LA"]),
                                    "VPLL": ("power", 1.2, ["L1.LB"])})
    assert _found(tmp_path, text) == []


def test_a_coil_between_supplies_of_other_volts_is_refused(tmp_path):
    text = _source({"L1": "coil"}, {"VDD": ("power", 1.2, ["L1.LA"]),
                                    "VPLL": ("power", 1.8, ["L1.LB"])})
    [(code, note, message)] = _found(tmp_path, text)
    assert (code, note) == ("supplies_joined_by_metal", False)
    assert "VDD (1.2 V)" in message and "VPLL (1.8 V)" in message


def test_a_path_through_a_third_rail_is_judged_on_each_side_of_it(tmp_path):
    text = _source({"L1": "coil", "L2": "coil"},
                   {"VDD": ("power", 1.2, ["L1.LA"]),
                    "VPLL": ("power", 1.2, ["L1.LB", "L2.LA"]),
                    "VSS": ("ground", None, ["L2.LB"])})
    [(code, _, message)] = _found(tmp_path, text)
    assert code == "supplies_joined_by_metal"
    assert "VPLL (1.2 V)" in message and "VDD" not in message


def test_a_capacitor_joins_nothing(tmp_path):
    text = _source({"C1": "cap"}, {"VDD": ("power", 1.2, ["C1.PLUS"]),
                                   "VSS": ("ground", None, ["C1.MINUS"])})
    assert _found(tmp_path, text) == []


def test_a_resistor_from_a_supply_to_ground_passes_and_is_said(tmp_path):
    text = _source({"R1": "res"}, {"VDD": ("power", 1.2, ["R1.PLUS"]),
                                   "VSS": ("ground", None, ["R1.MINUS"])})
    assert _found(tmp_path, text) == [("supplies_joined_by_resistor", True, RESISTOR.format(
        a="VDD (1.2 V)", b="VSS (ground)", path="VDD, R1 from PLUS to MINUS, VSS"))]


def test_a_resistor_beside_a_coil_does_not_hide_the_coil(tmp_path):
    text = _source({"R1": "res", "L1": "coil"},
                   {"VDD": ("power", 1.2, ["R1.PLUS", "L1.LA"]),
                    "VSS": ("ground", None, ["R1.MINUS", "L1.LB"])})
    [(code, _, message)] = _found(tmp_path, text)
    assert code == "supplies_joined_by_metal" and "R1" not in message


def test_a_resistor_in_series_with_a_coil_is_a_note(tmp_path):
    text = _source({"R1": "res", "L1": "coil"},
                   {"VDD": ("power", 1.2, ["R1.PLUS"]), "VSS": ("ground", None, ["L1.LB"])},
                   links=[("MID", "R1.MINUS", "L1.LA")])
    [(code, note, _)] = _found(tmp_path, text)
    assert (code, note) == ("supplies_joined_by_resistor", True)


def test_a_row_that_states_no_value_is_metal(tmp_path):
    text = _source({"X1": "wire"}, {"VDD": ("power", 1.2, ["X1.A"]),
                                    "VSS": ("ground", None, ["X1.B"])})
    assert [code for code, _, _ in _found(tmp_path, text)] == ["supplies_joined_by_metal"]


def test_a_device_whose_row_does_not_say_is_refused_only_on_a_net(tmp_path):
    rails = {"VDD": ("power", 1.2, ["X1.A"]), "VSS": ("ground", None, ["X1.B"])}
    assert _found(tmp_path, _source({"X1": "silent"}, rails)) == [
        ("device_groups_not_stated", False, GROUPS_NOT_STATED.format(id="X1", device="silent"))]
    assert _found(tmp_path / "off", _source({"X1": "silent"}, {})) == []


def test_a_terminal_left_on_no_net_is_a_note(tmp_path):
    text = _source({"L1": "tapped"}, {"VDD": ("power", 1.2, ["L1.LA"]),
                                      "VPLL": ("power", 1.2, ["L1.LB"])})
    assert _found(tmp_path, text) == [(
        "terminal_on_no_net", True,
        "macros: L1: LC is on no net, and LA and LB are on one. If that is not meant, connect "
        "it in links or rails")]


@pytest.mark.parametrize("groups", ["AB", [["PLUS", "GATE"]], [["PLUS"], ["PLUS", "MINUS"]],
                                    [["PLUS", 1]], ["PLUS"], [["PLUS"], ["MINUS"]], [["PLUS"]], [[]]])
def test_groups_a_package_states_wrong_refuse_it(tmp_path, groups):
    devices, refused = read_package_devices(
        _package(tmp_path, {**DEVICES, "res": {**DEVICES["res"], "dc_groups": groups}}))
    assert devices is None
    assert ("has carrier_devices.res.dc_groups that is not a list of sets of its terminals, "
            "each terminal in one set at most") in refused.message


def _on_no_edge(tmp_path, entries, rails, links=()):
    """The rails refused for being on no external edge, where only VDD and VSS are on one."""
    text = _source(entries, rails, links).replace(
        "flow:\n", "  external:\n    profile: intm4tm2_wire_bond_v0\n    edges:\n"
        "      west: [VDD]\n      east: [VSS]\nflow:\n", 1)
    package, _ = read_package_devices(_package(tmp_path, DEVICES))
    topology = plan(read_source(write_source(tmp_path, text)), unplaced=True, devices=package)
    return [f.message.split("'")[1] for f in topology.refusals if f.code == "rail_not_external"]


def test_a_rail_behind_a_coil_is_supplied_by_the_rail_before_it(tmp_path):
    chain = {"VPLL": ("power", 1.2, ["L1.LB", "L2.LA"]), "VVCO": ("power", 1.2, ["L2.LB", "C1.PLUS"]),
             "VDD": ("power", 1.2, ["L1.LA"]), "VSS": ("ground", None, ["C1.MINUS"])}
    assert _on_no_edge(tmp_path, {"L1": "coil", "L2": "coil", "C1": "cap"}, chain) == []


def test_a_rail_behind_a_resistor_is_supplied_too(tmp_path):
    assert _on_no_edge(tmp_path, {"R1": "res"}, {"VDD": ("power", 1.2, ["R1.PLUS"]),
                                                 "VPLL": ("power", 1.2, ["R1.MINUS"])}) == []


@pytest.mark.parametrize("device, rail", [
    ("cap", ("power", 1.2)), ("res", ("power", 0.9)), ("res", ("ground", None))])
def test_a_rail_no_equal_supply_reaches_still_needs_an_edge(tmp_path, device, rail):
    assert _on_no_edge(tmp_path, {"X1": device}, {"VDD": ("power", 1.2, ["X1.PLUS"]),
                                                  "VX": (*rail, ["X1.MINUS"])}) == ["VX"]
