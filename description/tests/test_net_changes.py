# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""net_changes and composition_changes: a sheet against its source file as
rows a person and a program read alike, one per net that differs and one per
die or rail setting that differs. Between them they cover the sheet digest:
two sources whose digests differ give at least one row."""
from __future__ import annotations

import pytest

from chiplet_system_description.source.compare import (CompositionChange, NetChange,
                                                        composition_changes, net_changes)
from chiplet_system_description.source.document import read_source
from chiplet_system_description.source.plan import PlanRefused
from chiplet_system_description.source.sheet_digest import sheet_digest

from tests.source_dies import DRIVER, ECHO, SOURCE, write_die, write_source
from tests.test_compare_connections import BUS, LANES, MOVED, REFERENCE, UNPLACED, _volts


def _rows(tmp_path, sheet, source=REFERENCE):
    got = write_source(tmp_path / "sheet", sheet)
    ref = write_source(tmp_path / "source", source)
    return [change.as_row() for change in net_changes(got, ref)]


def _split_vdd(text):
    """``text`` with U2's VDD on a rail of its own, VCC."""
    both = "    - {name: VDD, class: power, ports: [U1.VDD, U2.VDD]}\n"
    assert both in text
    return text.replace(both, "    - {name: VDD, class: power, ports: [U1.VDD]}\n"
                              "    - {name: VCC, class: power, ports: [U2.VDD]}\n")


def test_a_sheet_that_connects_what_its_file_connects_has_no_rows(tmp_path):
    assert _rows(tmp_path, UNPLACED) == []
    assert _rows(tmp_path, MOVED) == []


def test_crossed_lanes_are_two_changed_nets_with_the_sheets_pins(tmp_path):
    crossed = ('    - {ends: [U1, U2], ports: [d2d_f2, "d2d_r[0..1]"], net_suffix: _n}\n'
               "  links:\n"
               "    - {a: U1.d2d_f0, b: U2.d2d_f1, net: d2d_f0_n}\n"
               "    - {a: U1.d2d_f1, b: U2.d2d_f0, net: d2d_f1_n}\n")
    assert _rows(tmp_path, UNPLACED.replace(BUS, crossed)) == [
        {"net": "d2d_f0_n", "change": "changed", "pins": ["U1.d2d_f0", "U2.d2d_f1"]},
        {"net": "d2d_f1_n", "change": "changed", "pins": ["U1.d2d_f1", "U2.d2d_f0"]},
    ]


def test_a_renamed_rail_is_one_net_added_and_one_removed(tmp_path):
    sheet = (MOVED.replace("{name: VDD,", "{name: VCC,")
             .replace("VSS, VDD, U1.CLK", "VSS, VCC, U1.CLK"))
    assert _rows(tmp_path, sheet) == [
        {"net": "VCC", "change": "added", "pins": ["U1.VDD", "U2.VDD"]},
        {"net": "VDD", "change": "removed", "pins": ["U1.VDD", "U2.VDD"]},
    ]


def test_a_port_only_the_file_may_leave_out(tmp_path):
    """The file may not account for a port yet: the sheet connects it. A sheet
    that leaves one out is refused."""
    whole = "ports: [U1.VDD, U2.VDD]"
    assert REFERENCE.count(whole) == 1
    short = REFERENCE.replace(whole, "ports: [U1.VDD]")
    assert _rows(tmp_path / "file", REFERENCE, short) == [
        {"net": "VDD", "change": "changed", "pins": ["U1.VDD", "U2.VDD"]}]
    with pytest.raises(PlanRefused) as refused:
        _rows(tmp_path / "sheet", short, REFERENCE)
    assert [finding.code for finding in refused.value.findings] == ["ports_unaccounted"]


def test_a_net_the_sheet_does_not_draw_is_removed_with_the_files_pins(tmp_path):
    lanes = '    - {ends: [U1, U2], ports: ["d2d_f[0..2]", d2d_r0], net_suffix: _n}\n'
    sheet = UNPLACED.replace(BUS, lanes)
    assert _rows(tmp_path, sheet) == [
        {"net": "d2d_r1_n", "change": "removed", "pins": ["U1.d2d_r1", "U2.d2d_r1"]},
    ]


def test_joining_two_ports_the_file_leaves_alone_is_one_net_added(tmp_path):
    lanes = '    - {ends: [U1, U2], ports: ["d2d_f[0..2]", d2d_r0], net_suffix: _n}\n'
    # A source file is whole: a port it connects to nothing is alone, on a
    # one-pin net of its own. A sheet that joins it to another port adds that
    # net, and the one-pin net is not a removal (compare_nets skips it too),
    # so a sheet that only draws links lists additions only.
    file = (UNPLACED.replace(BUS, lanes)
            .replace("    - U2.STATUS\n", "    - U2.STATUS\n    - U1.d2d_r1\n    - U2.d2d_r1\n"))
    assert _rows(tmp_path, UNPLACED, source=file) == [
        {"net": "d2d_r1_n", "change": "added", "pins": ["U1.d2d_r1", "U2.d2d_r1"]},
    ]
    # The other way round, the port left alone again is the lane removed.
    assert _rows(tmp_path, file, source=UNPLACED) == [
        {"net": "d2d_r1_n", "change": "removed", "pins": ["U1.d2d_r1", "U2.d2d_r1"]},
    ]


def test_a_rail_on_one_pin_is_a_row_when_its_pin_goes_elsewhere(tmp_path):
    split = _split_vdd(REFERENCE).replace("[U1.CLK, VDD,", "[U1.CLK, VDD, VCC,")
    assert _rows(tmp_path, split) == [
        {"net": "VCC", "change": "added", "pins": ["U2.VDD"]},
        {"net": "VDD", "change": "changed", "pins": ["U1.VDD"]}]
    assert _rows(tmp_path, REFERENCE, source=split) == [
        {"net": "VCC", "change": "removed", "pins": ["U2.VDD"]},
        {"net": "VDD", "change": "changed", "pins": ["U1.VDD", "U2.VDD"]}]
    assert _rows(tmp_path, split.replace("VCC,", "VCORE,"), source=split) == [
        {"net": "VCC", "change": "removed", "pins": ["U2.VDD"]},
        {"net": "VCORE", "change": "added", "pins": ["U2.VDD"]}]


def test_a_die_with_other_pads_on_the_same_ports_changes_no_net(tmp_path):
    # Rows are of ports: a die swapped for one with three VDD pads joins the
    # same ports, so no net row; its folder is a setting.
    write_die(tmp_path / "sheet" / "dies" / "DRIVER_B", "DRIVER_B",
              [spec if spec[0] != "VDD" else spec[:4] + (3,) for spec in DRIVER])
    sheet = REFERENCE.replace("die: dies/DRIVER,", "die: dies/DRIVER_B,")
    assert _rows(tmp_path, sheet) == []
    assert _settings(tmp_path, sheet) == [_row("U1", "changed", "die", "dies/DRIVER",
                                               "dies/DRIVER_B")]


def test_what_is_not_a_net_gives_no_row(tmp_path):
    # Volts differ: compare_nets reports a class difference; a row is a net.
    assert _rows(tmp_path, _volts(MOVED, 3.3), _volts(REFERENCE, 1.2)) == []


def test_a_row_is_frozen_and_its_form_is_a_fresh_dict(tmp_path):
    change = NetChange("N", "added", ("U2.B", "U1.A"))
    assert change.as_row() == {"net": "N", "change": "added", "pins": ["U1.A", "U2.B"]}
    row = change.as_row()
    row["pins"].append("U3.C")
    assert change.as_row()["pins"] == ["U1.A", "U2.B"]


def test_a_file_that_leaves_its_bus_to_a_blank_sheet_is_compared_as_its_base(tmp_path):
    # A blank sheet's file leaves the bus ports unaccounted: the sheet wires
    # them. It is compared as the sheet's base, and the drawn bus is added.
    blank = UNPLACED.replace(BUS, "").replace("  buses:\n", "")
    rows = _rows(tmp_path, UNPLACED, source=blank)
    assert {row["change"] for row in rows} == {"added"}
    assert [row["net"] for row in rows] == [f"d2d_{lane}_n" for lane in
                                            ("f0", "f1", "f2", "r0", "r1")]


def _settings(tmp_path, sheet, source=REFERENCE):
    got = write_source(tmp_path / "sheet", sheet)
    ref = write_source(tmp_path / "source", source)
    return [change.as_row() for change in composition_changes(got, ref)]


def _row(id_, change, field, from_=None, to=None):
    return {"id": id_, "change": change, "field": field, "from": from_, "to": to}


def test_placement_is_no_setting_but_thickness_is(tmp_path):
    # MOVED is placed otherwise and its dies are thinner.
    assert _settings(tmp_path, MOVED) == [_row("U1", "changed", "thickness", "750", "700"),
                                          _row("U2", "changed", "thickness", "750", "700")]
    assert _settings(tmp_path, UNPLACED) == []


def test_a_die_from_another_folder_and_another_method(tmp_path):
    write_die(tmp_path / "sheet" / "dies" / "DRIVER_B", "DRIVER_B", DRIVER)
    sheet = (REFERENCE.replace("die: dies/DRIVER,", "die: dies/DRIVER_B,")
             .replace("rotation: 180, method: cupillar_opt1", "rotation: 180, method: microbump_x"))
    assert _settings(tmp_path, sheet) == [_row("U1", "changed", "die", "dies/DRIVER", "dies/DRIVER_B"),
                                          _row("U2", "changed", "method", "cupillar_opt1",
                                               "microbump_x")]


def test_a_rails_volts_and_class(tmp_path):
    sheet = _volts(REFERENCE, 3.3).replace("{name: VSS, class: ground,", "{name: VSS, class: power,")
    assert _settings(tmp_path, sheet, _volts(REFERENCE, 1.2)) == [
        _row("VDD", "changed", "volts", "1.2", "3.3"),
        _row("VSS", "changed", "class", "ground", "power")]


def test_a_pin_that_stops_leaving_the_carrier(tmp_path):
    sheet = (REFERENCE.replace("south: [U1.CLK, VDD, VSS]", "south: [VDD, VSS]")
             .replace("    - U2.STATUS\n", "    - U2.STATUS\n    - U1.CLK\n"))
    assert _settings(tmp_path, sheet) == [_row("U1.CLK", "removed", "leaves", "south")]
    assert _settings(tmp_path, REFERENCE, sheet) == [
        _row("U1.CLK", "added", "leaves", None, "south")]


def test_a_pin_on_another_edge_gives_no_row(tmp_path):
    # An edge is placement: MOVED has the same pins on the north edge.
    assert "north: [VSS, VDD, U1.CLK]" in MOVED
    assert not [row for row in _settings(tmp_path, MOVED) if row["field"] == "leaves"]


def test_a_port_left_open_rather_than_alone(tmp_path):
    sheet = REFERENCE.replace("  alone:\n    - U2.STATUS\n", "  open:\n    - U2.STATUS\n")
    assert _settings(tmp_path, sheet) == [_row("U2.STATUS", "added", "open")]


def test_a_die_the_sheet_adds(tmp_path):
    write_die(tmp_path / "sheet" / "dies" / "ECHO", "ECHO", ECHO)
    sheet = (REFERENCE.replace("size: [2000, 3200]", "size: [2000, 4000]")
             .replace("  buses:\n", "    - {id: U3, die: dies/ECHO, at: [1000, 3400], rotation: 0, "
                      "method: cupillar_opt1, thickness: 750}\n  buses:\n", 1)
             .replace("    - U2.STATUS\n", "    - U2.STATUS\n    - U3.STATUS\n"
                      + "".join(f"    - U3.{p}\n" for p in LANES))
             .replace("ports: [U1.VDD, U2.VDD]", "ports: [U1.VDD, U2.VDD, U3.VDD]")
             .replace("ports: [U1.VSS, U2.VSS]", "ports: [U1.VSS, U2.VSS, U3.VSS]"))
    settings = (("die", "dies/ECHO"), ("method", "cupillar_opt1"), ("thickness", "750"))
    assert _settings(tmp_path, sheet) == [
        _row("U3", "added", field, None, value) for field, value in settings]
    assert _settings(tmp_path, REFERENCE, sheet) == [
        _row("U3", "removed", field, value, None) for field, value in settings]


def test_a_setting_row_is_its_fields_in_one_form():
    assert CompositionChange("U1", "changed", "method", "a", "b").as_row() == _row(
        "U1", "changed", "method", "a", "b")


_PAIRS = {
    "equal_unplaced": (UNPLACED, REFERENCE),
    "moved_thinner": (MOVED, REFERENCE),
    "volts": (_volts(REFERENCE, 3.3), _volts(REFERENCE, 1.2)),
    "renamed_rail": (REFERENCE.replace("{name: VDD,", "{name: VCC,")
                     .replace("U1.CLK, VDD, VSS", "U1.CLK, VCC, VSS"), REFERENCE),
    # With no pads outside, no entry leaves the carrier.
    "renamed_one_pin_rail": (_split_vdd(SOURCE).replace("{name: VCC,", "{name: VCORE,"),
                             _split_vdd(SOURCE)),
    "crossed": (REFERENCE.replace(BUS, '    - {ends: [U1, U2], ports: [d2d_f2, "d2d_r[0..1]"], '
                                       'net_suffix: _n}\n  links:\n'
                                       '    - {a: U1.d2d_f0, b: U2.d2d_f1, net: d2d_f0_n}\n'
                                       '    - {a: U1.d2d_f1, b: U2.d2d_f0, net: d2d_f1_n}\n'),
                REFERENCE),
    "stops_leaving": (REFERENCE.replace("south: [U1.CLK, VDD, VSS]", "south: [VDD, VSS]")
                      .replace("    - U2.STATUS\n", "    - U2.STATUS\n    - U1.CLK\n"), REFERENCE),
    "open": (REFERENCE.replace("  alone:\n    - U2.STATUS\n", "  open:\n    - U2.STATUS\n"),
             REFERENCE),
}


@pytest.mark.parametrize("name", sorted(_PAIRS))
def test_a_differing_digest_always_gives_a_row(tmp_path, name):
    sheet_text, source_text = _PAIRS[name]
    sheet = write_source(tmp_path / "sheet", sheet_text)
    source = write_source(tmp_path / "source", source_text)
    rows = net_changes(sheet, source) + composition_changes(sheet, source)
    differs = sheet_digest(read_source(sheet)) != sheet_digest(read_source(source))
    assert bool(rows) == differs


def test_a_sheet_given_as_text_read_at_the_files_path(tmp_path):
    """An importer compares what it would write before it writes it: the
    sheet comes as a source read from text at the file's own path, so the
    file's die folders resolve for both."""
    from chiplet_system_description.source.document import check_text

    source = write_source(tmp_path / "source", REFERENCE)
    sheet, findings = check_text(MOVED.replace("{name: VDD,", "{name: VCC,")
                                 .replace("VSS, VDD, U1.CLK", "VSS, VCC, U1.CLK"), source)
    assert sheet is not None and not findings
    assert [c.as_row() for c in net_changes(sheet, source)] == [
        {"net": "VCC", "change": "added", "pins": ["U1.VDD", "U2.VDD"]},
        {"net": "VDD", "change": "removed", "pins": ["U1.VDD", "U2.VDD"]}]
    # The renamed rail has its class and leaves the carrier under its new name.
    assert [c.as_row() for c in composition_changes(sheet, source)] == [
        _row("U1", "changed", "thickness", "750", "700"),
        _row("U2", "changed", "thickness", "750", "700"),
        _row("VCC", "added", "class", None, "power"), _row("VCC", "added", "leaves", None, "north"),
        _row("VDD", "removed", "class", "power"), _row("VDD", "removed", "leaves", "south")]
