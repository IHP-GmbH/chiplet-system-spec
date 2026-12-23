# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""import_changes: the one lift of a classic sheet's form into a source file,
with the rows the importer lists before it writes, so every importer lists the
same rows for the same sheet and file."""
from __future__ import annotations

import pytest

from chiplet_system_description.source.compare import import_changes
from chiplet_system_description.source.edit import EditRefused, patch_system, schematic_edits

from tests.source_dies import ECHO, write_die
from tests.test_classic_import import two_die
from tests.test_source_plan import Resolver


def _lift(d):
    return import_changes(d.path.read_bytes(), path=d.path, resolver=Resolver(), form=d.save())


def test_the_lift_is_the_patch_the_edits_make(tmp_path):
    d = two_die(tmp_path)
    data = d.path.read_bytes()
    lifted = _lift(d)
    assert lifted.patch == patch_system(data, schematic_edits(
        data, path=d.path, resolver=Resolver(), form=d.form_path), name=d.path.name)
    # A first import into a file with no dies adds every net and every die.
    assert {row.change for row in lifted.nets} == {"added"}
    assert {(row.id, row.change) for row in lifted.composition if row.field == "die"} == {
        ("U1", "added"), ("U2", "added")}


def test_the_same_sheet_again_lists_nothing(tmp_path):
    d = two_die(tmp_path)
    d.write()
    lifted = _lift(d)
    assert (lifted.patch.diff, lifted.nets, lifted.composition) == ("", (), ())


def test_crossed_lanes_and_a_thickness_are_listed_before_anything_is_written(tmp_path):
    d = two_die(tmp_path)
    before = d.write()
    d.unwire("d2d_f0_n")
    d.unwire("d2d_f1_n")
    d.net("d2d_f0_n", "U1.PAD_d2d_f0_0", "U2.PAD_d2d_f1_0")
    d.net("d2d_f1_n", "U1.PAD_d2d_f1_0", "U2.PAD_d2d_f0_0")
    d.fields("U2", thickness="700")
    lifted = _lift(d)
    assert [row.as_row() for row in lifted.nets] == [
        {"net": "d2d_f0_n", "change": "changed", "pins": ["U1.d2d_f0", "U2.d2d_f1"]},
        {"net": "d2d_f1_n", "change": "changed", "pins": ["U1.d2d_f1", "U2.d2d_f0"]}]
    assert [row.as_row() for row in lifted.composition] == [
        {"id": "U2", "change": "changed", "field": "thickness", "from": "725.5", "to": "700"}]
    assert d.path.read_text(encoding="utf-8") == before


def test_a_sheet_the_file_cannot_hold_is_refused_as_the_edits_are(tmp_path):
    d = two_die(tmp_path)
    d.write()
    # A die moved to another folder is a new die: a blank thickness there
    # takes nothing from the file.
    write_die(tmp_path / "dies" / "ECHO_B", "ECHO", ECHO)
    d.fields("U2", die="dies/ECHO_B", thickness=None)
    with pytest.raises(EditRefused):
        _lift(d)


def test_a_renamed_rail_on_one_pin_is_a_row_for_each_name(tmp_path):
    d = two_die(tmp_path)
    d.unwire("VDD")
    d.rails[0]["name"] = "U1_VDD"
    d.net("U1_VDD", "U1.PAD_VDD_0", "U1.PAD_VDD_1", "J1.1")
    d.pad("J5")
    d.rail("U2_VDD", "power", "1.2", "U2.PAD_VDD_0", "J5.1")
    d.write()
    for item in (*d.rails, *d.nets):
        if item["name"] == "U1_VDD":
            item["name"] = "VCORE"
    assert [row.as_row() for row in _lift(d).nets] == [
        {"net": "U1_VDD", "change": "removed", "pins": ["U1.VDD"]},
        {"net": "VCORE", "change": "added", "pins": ["U1.VDD"]}]
