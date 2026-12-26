# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""A rail renamed on a sheet keeps its line, its place and every key the sheet
does not show; anything less than a rename is a removal and an addition."""
from __future__ import annotations

import re
from decimal import Decimal

import pytest

from chiplet_system_description.source.document import check_text
from chiplet_system_description.source.lift import Rail, item_edits, renamed_rails
from chiplet_system_description.source.patch import (Delete, Insert, Replace, SetEntries,
                                                     patch_system)

from tests.test_classic_import import _tier1, example8
from tests.test_source_lift import BASE, TEXT, _source, _wanted

V12 = "{name: V12, class: power, volts: 1.2,"
WIDE = "{name: V12, class: power, volts: 1.2, width_um: 10,"


def _rename(d, old, new):
    for item in (*d.rails, *d.nets):
        if item["name"] == old:
            item["name"] = new


def _with_width(root):
    """Example 8 drawn and imported, then 10 um written on V12 by hand."""
    d = example8(root)
    text = d.write()
    text = re.sub(r'format_version: "[^"]+"', 'format_version: "1.5"', text)
    assert V12 in text
    d.path.write_text(text.replace(V12, WIDE), encoding="utf-8")
    assert d.edits() == ()
    return d


# --- by the classic path ----------------------------------------------------------------------
def test_a_rail_renamed_on_a_classic_sheet_keeps_its_line(tmp_path):
    d = _with_width(tmp_path)
    before = d.path.read_text(encoding="utf-8")
    _rename(d, "V12", "VCORE")
    assert d.edits() == (Replace("rails", "V12", "name", "VCORE"),)
    after = d.write()
    # the rail's line and its entry on the west edge, and not another byte
    assert after == before.replace("V12", "VCORE")
    assert "width_um: 10" in after and "west: [U1.RSTN, VCORE]" in after
    _tier1(d.path)
    assert d.edits() == ()


def test_a_rail_renamed_before_it_is_placed_keeps_its_waiting_entry(tmp_path):
    d = _with_width(tmp_path)
    for sym in d.symbols:
        sym["fields"].pop("Edge", None)
    text = d.path.read_text(encoding="utf-8")
    text = re.sub(r"    edges:\n(?:      \w+: .*\n)+", "", text)
    d.path.write_text(text, encoding="utf-8")
    before = d.write()
    assert "pins: [" in before and "width_um: 10" in before
    _rename(d, "V12", "VCORE")
    assert d.edits() == (Replace("rails", "V12", "name", "VCORE"),)
    assert d.write() == before.replace("V12", "VCORE")


def test_a_rename_and_another_change_on_the_same_edge_are_both_written(tmp_path):
    d = _with_width(tmp_path)
    _rename(d, "V12", "VCORE")
    d.unwire("Net-(J6-Pad1)")                 # U1.RSTN leaves the west edge
    d.symbols.remove(d.symbol("J6"))
    d.open.append("U1.PAD_RSTN")
    after = d.write()
    assert "width_um: 10" in after and "      west: [VCORE]\n" in after
    assert "V12" not in after
    assert d.edits() == ()


def test_a_rail_with_other_volts_under_a_new_name_is_another_rail(tmp_path):
    d = _with_width(tmp_path)
    _rename(d, "V12", "VCORE")
    next(r for r in d.rails if r["name"] == "VCORE")["volts"] = "1.0"
    after = d.write()
    assert re.search(r"\{name: VCORE, class: power, volts: 1(\.0)?, ports:", after)
    assert "width_um" not in after


def test_two_rails_that_swap_names_keep_the_line_of_each_name(tmp_path):
    d = _with_width(tmp_path)
    _rename(d, "V12", "x")
    _rename(d, "V33", "V12")
    _rename(d, "x", "V33")
    after = d.write()
    line = next(row for row in after.splitlines() if "name: V12," in row)
    assert "width_um: 10" in line and "U2.VDD" in line      # the name's line, the other's pins


# --- the rule ---------------------------------------------------------------------------------
def _rails(vdd, *, name="VCORE"):
    return {"GND": Rail("ground", None, ["U1.VSS", "U2.VSS"]), name: vdd}


@pytest.mark.parametrize("volts", (Decimal("1.2"), Decimal("1.20"), None))
def test_the_same_class_pins_and_volts_are_one_rail_renamed(tmp_path, volts):
    """Volts one side does not state are no difference; pins in another order
    are the same pins."""
    source = _source(tmp_path)
    wanted = _rails(Rail("power", volts, ["U2.VDD", "U1.VDD"]))
    assert renamed_rails(source.rails, wanted) == {"VDD": "VCORE"}
    assert item_edits(source, _wanted(rails=wanted), BASE) == (
        Replace("rails", "VDD", "name", "VCORE"),)


def test_volts_only_the_sheet_states_are_a_rename(tmp_path):
    source, findings = check_text(TEXT.replace(" volts: 1.2,", ""), tmp_path / "s.chiplet")
    assert not findings
    wanted = _rails(Rail("power", Decimal("1.2"), ["U1.VDD", "U2.VDD"]))
    assert renamed_rails(source.rails, wanted) == {"VDD": "VCORE"}


@pytest.mark.parametrize("rail", (
    Rail("ground", None, ["U1.VDD", "U2.VDD"]),
    Rail("power", Decimal("1.2004"), ["U1.VDD", "U2.VDD"]),
    Rail("power", Decimal("1.2"), ["U1.VDD", "U2.VDD", "U2.VDD2"]),
    Rail("power", Decimal("1.2"), ["U1.VDD"]),
), ids=("class", "volts", "one_pin_more", "one_pin_less"))
def test_any_other_difference_is_a_removal_and_an_addition(tmp_path, rail):
    source = _source(tmp_path)
    assert renamed_rails(source.rails, _rails(rail)) == {}
    edits = item_edits(source, _wanted(rails=_rails(rail)), BASE)
    assert edits == (Delete("rails", "VDD"), Insert("rails", rail.item("VCORE")))


def test_rails_with_no_pins_are_never_a_rename():
    class Bare:
        name, net_class, volts, ports = "VDD", "power", None, ()

    assert renamed_rails([Bare], {"VCORE": Rail("power", None, [])}) == {}


def test_a_name_both_sides_hold_is_not_part_of_a_rename(tmp_path):
    """GND takes VDD's pins and VDD takes GND's: no rail is gone."""
    source = _source(tmp_path)
    wanted = {"GND": Rail("ground", None, ["U1.VDD", "U2.VDD"]),
              "VDD": Rail("power", Decimal("1.2"), ["U1.VSS", "U2.VSS"])}
    assert renamed_rails(source.rails, wanted) == {}


def test_a_renamed_rail_in_a_row_written_whole_is_written_once(tmp_path):
    """The two edits name one entry: the row wins, in the new names."""
    text = TEXT + "  external:\n    profile: p\n    edges:\n      west: [VDD, GND]  # kept\n"
    for entries, row in ((("GND", "VCORE"), "[GND, VCORE]  # kept"),
                         (("VCORE", "GND"), "[VCORE, GND]  # kept"),
                         (("VCORE", "GND", "U1.CLK"), "[VCORE, GND, U1.CLK]  # kept")):
        edits = [Replace("rails", "VDD", "name", "VCORE"), SetEntries("west", entries)]
        for order in (edits, edits[::-1]):
            patch = patch_system(text.encode(), order)
            assert f"      west: {row}\n" in patch.text.decode()
            for change in patch.changes:
                assert change.block != "external" or "VDD" not in change.new


def test_a_rename_reports_each_edge_row_it_rewrites():
    text = TEXT + "  external:\n    profile: p\n    edges:\n      west: [VDD, GND]  # kept\n"
    patch = patch_system(text.encode(), [Replace("rails", "VDD", "name", "VCORE")])
    assert [(c.block, c.item, c.old, c.new) for c in patch.changes] == [
        ("rails", "VDD", "VDD", "VCORE"),
        ("external", "west", "[VDD, GND]", "[VCORE, GND]")]
