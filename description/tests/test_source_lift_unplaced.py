# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""A blank sheet or a pin table lifted onto a file that leaves its placement open.

The lift sets nets, and nets need no position: an unplaced base (format 1.3,
dies with no ``at``, a carrier with no ``size``) is read as ``place`` reads
it, and the patched file is still unplaced. The pins the file binds to the
carrier, on an edge or in ``unplaced.pins``, are held as on a placed file.
Tests assert codes and what the file says, never messages.
"""
from __future__ import annotations

import pytest

from chiplet_system_description.source import SourceError
from chiplet_system_description.source.elaborate import elaborate_provisional, elaborate_source

from tests.test_source_blank_sheet import BUS, GIVEN, LANES, Sheet
from tests.test_source_edit import EXTERNAL
from tests.test_source_plan import Resolver
from tests.test_source_table import Table


def _unplaced(text):
    """``text`` with its placement left open: format 1.3, no die position and
    no carrier size."""
    out = (text.replace('format_version: "1.1"', 'format_version: "1.3"')
           .replace(", size: [2000, 3200]}", "}")
           .replace("at: [1000, 2200], rotation: 0, ", "")
           .replace("at: [1000, 1000], rotation: 180, ", ""))
    assert out != text and "at: [" not in out and "rotation" not in out and "size:" not in out
    return out


UNSIZED = _unplaced(GIVEN)
#: U1.CLK, VDD and VSS leave the carrier on its south edge.
ON_EDGE = _unplaced(EXTERNAL.replace(BUS, ""))
#: VDD and VSS leave the carrier on its south edge, and U1.CLK on an edge
#: not yet chosen.
HELD = ON_EDGE.replace("south: [U1.CLK, VDD, VSS]", "south: [VDD, VSS]").replace(
    "\nflow:\n", "\nunplaced:\n  pins: [U1.CLK]\nflow:\n")


def _still_unplaced(path, text):
    assert 'format_version: "1.3"' in text
    assert "at: [" not in text and "size:" not in text
    with pytest.raises(SourceError):
        elaborate_source(path, Resolver())
    document, extras = elaborate_provisional(path, Resolver())
    nets = {net["name"] for net in document["netlist"]["nets"]}
    assert {f"{lane}_n" for lane in LANES} <= nets
    assert set(extras.provisional) == {"U1", "U2"}


@pytest.mark.parametrize("text", [UNSIZED, HELD, ON_EDGE], ids=["unsized", "held", "on_edge"])
def test_a_blank_sheet_lifts_onto_an_unplaced_base(tmp_path, text):
    sheet = Sheet(tmp_path, text)
    _still_unplaced(sheet.path, sheet.write())


@pytest.mark.parametrize("text", [UNSIZED, HELD, ON_EDGE], ids=["unsized", "held", "on_edge"])
def test_a_table_lifts_onto_an_unplaced_base(tmp_path, text):
    table = Table(tmp_path, text)
    _still_unplaced(table.path, table.write())


@pytest.mark.parametrize("text", [UNSIZED, HELD, ON_EDGE], ids=["unsized", "held", "on_edge"])
def test_the_sheet_and_the_table_write_the_same_edits(tmp_path, text):
    assert Sheet(tmp_path / "sheet", text).edits() == Table(tmp_path / "table", text).edits()


@pytest.mark.parametrize("text", [HELD, ON_EDGE], ids=["held", "on_edge"])
def test_a_pin_the_file_binds_to_the_carrier_is_held(tmp_path, text):
    sheet = Sheet(tmp_path, text)
    sheet.nets[0]["endpoints"].append(["U1", "PAD_CLK_0"])
    assert ("held_pin_changed", "U1.CLK") in sheet.refusal()


def test_the_unplaced_pins_stay_as_the_file_has_them(tmp_path):
    sheet = Sheet(tmp_path, HELD)
    assert "unplaced:\n  pins: [U1.CLK]\n" in sheet.write()


def test_a_base_whose_dies_the_stated_carrier_cannot_hold_is_not_a_source(tmp_path):
    small = UNSIZED.replace("top_cell: CF_CARRIER}", "top_cell: CF_CARRIER, size: [10, 10]}")
    assert small != UNSIZED
    sheet = Sheet(tmp_path / "sheet", small)
    table = Table(tmp_path / "table", small)
    assert {code for code, _ in sheet.refusal()} == {"not_a_source"}
    assert {code for code, _, _ in table.found()} == {"not_a_source"}


ON_SYNTHETIC = UNSIZED.replace("technology: intm4tm2, top_cell", "technology: synthetic_carrier, "
                                                                 "top_cell")


@pytest.mark.parametrize("front", ["sheet", "table"])
def test_a_carrier_the_resolver_does_not_read_is_refused_as_before(tmp_path, front):
    """The lift lays an unplaced file out, and only that layout's refusals
    are the file's; the carrier refusal stays the elaboration's own."""
    assert ON_SYNTHETIC != UNSIZED
    edits = (Sheet if front == "sheet" else Table)(tmp_path, ON_SYNTHETIC).edits
    with pytest.raises(SourceError) as info:
        edits()
    assert [f.code for f in info.value.findings] == ["carrier_unsupported_technology"]


def test_a_board_revision_still_needs_a_placed_file(tmp_path):
    from chiplet_system_description.source.edit import board_edits
    from chiplet_system_description.source.patch import EditRefused

    sheet = Sheet(tmp_path, UNSIZED)
    with pytest.raises(EditRefused) as info:
        board_edits(sheet.path.read_bytes(), path=sheet.path, resolver=Resolver(),
                    reconciliation={})
    assert {f.code for f in info.value.findings} == {"not_a_source"}
