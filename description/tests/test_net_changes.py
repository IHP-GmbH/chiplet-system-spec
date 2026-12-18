# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""net_changes: a sheet against its source file as rows a person and a program
read alike, one per net that differs (added, removed or changed)."""
from __future__ import annotations

from chiplet_system_description.source.compare import NetChange, net_changes

from tests.source_dies import write_source
from tests.test_compare_connections import BUS, MOVED, REFERENCE, UNPLACED, _volts


def _rows(tmp_path, sheet, source=REFERENCE):
    got = write_source(tmp_path / "sheet", sheet)
    ref = write_source(tmp_path / "source", source)
    return [change.as_row() for change in net_changes(got, ref)]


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


def test_a_net_the_sheet_does_not_draw_is_removed_with_the_files_pins(tmp_path):
    lanes = '    - {ends: [U1, U2], ports: ["d2d_f[0..2]", d2d_r0], net_suffix: _n}\n'
    sheet = UNPLACED.replace(BUS, lanes)
    assert _rows(tmp_path, sheet) == [
        {"net": "d2d_r1_n", "change": "removed", "pins": ["U1.d2d_r1", "U2.d2d_r1"]},
    ]


def test_joining_two_ports_the_file_leaves_alone_adds_one_net_and_removes_two(tmp_path):
    lanes = '    - {ends: [U1, U2], ports: ["d2d_f[0..2]", d2d_r0], net_suffix: _n}\n'
    # A source file is whole: a port it connects to nothing is alone, on a net
    # of its own, named as compare_nets names it.
    file = (UNPLACED.replace(BUS, lanes)
            .replace("    - U2.STATUS\n", "    - U2.STATUS\n    - U1.d2d_r1\n    - U2.d2d_r1\n"))
    assert _rows(tmp_path, UNPLACED, source=file) == [
        {"net": "U1_PAD_d2d_r1_0", "change": "removed", "pins": ["U1.d2d_r1"]},
        {"net": "U2_PAD_d2d_r1_0", "change": "removed", "pins": ["U2.d2d_r1"]},
        {"net": "d2d_r1_n", "change": "added", "pins": ["U1.d2d_r1", "U2.d2d_r1"]},
    ]


def test_what_is_not_a_net_gives_no_row(tmp_path):
    # Volts differ: compare_nets reports a class difference; a row is a net.
    assert _rows(tmp_path, _volts(MOVED, 3.3), _volts(REFERENCE, 1.2)) == []


def test_a_row_is_frozen_and_its_form_is_a_fresh_dict(tmp_path):
    change = NetChange("N", "added", ("U2.B", "U1.A"))
    assert change.as_row() == {"net": "N", "change": "added", "pins": ["U1.A", "U2.B"]}
    row = change.as_row()
    row["pins"].append("U3.C")
    assert change.as_row()["pins"] == ["U1.A", "U2.B"]
