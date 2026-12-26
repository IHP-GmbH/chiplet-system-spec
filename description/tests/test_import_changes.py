# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""import_changes: the one lift of a classic sheet's form into a source file,
with the rows the importer lists before it writes, so every importer lists the
same rows for the same sheet and file."""
from __future__ import annotations

import pytest

from chiplet_system_description.source.compare import import_changes
from chiplet_system_description.source.document import SourceError
from chiplet_system_description.source.edit import EditRefused, patch_system, schematic_edits

from tests.source_dies import DRIVER, ECHO, SUPPLY, write_die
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
    # A first import into a file with no dies adds every net.
    assert {row.change for row in lifted.nets} == {"added"}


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


def _rows_on(lifted, *fields):
    """The composition rows on ``fields`` as (id, change, field, from, to)."""
    return [(row.id, row.change, row.field, row.before, row.after)
            for row in lifted.composition if row.field in fields]


def test_a_renamed_rail_is_listed_with_its_class_and_its_new_volts(tmp_path):
    d = two_die(tmp_path)
    before = d.write()
    for item in (*d.rails, *d.nets):
        if item["name"] == "VDD":
            item["name"] = "VCORE"
    d.rails[0]["volts"] = "1.8"
    lifted = _lift(d)
    assert "name: VCORE, class: power, volts: 1.8" in lifted.patch.text.decode("utf-8")
    assert _rows_on(lifted, "class", "volts") == [
        ("VCORE", "added", "class", None, "power"), ("VCORE", "added", "volts", None, "1.8"),
        ("VDD", "removed", "class", "power", None), ("VDD", "removed", "volts", "1.2", None)]
    assert d.path.read_text(encoding="utf-8") == before


def test_a_first_import_lists_every_setting_it_writes(tmp_path):
    # A ground states no volts, so it has no row for them.
    lifted = _lift(two_die(tmp_path))
    assert _rows_on(lifted, "die", "method", "thickness", "class", "volts") == [
        ("GND", "added", "class", None, "ground"),
        ("U1", "added", "die", None, "dies/DRIVER"),
        ("U1", "added", "method", None, "cupillar_opt1"),
        ("U1", "added", "thickness", None, "750"),
        ("U2", "added", "die", None, "dies/ECHO"),
        ("U2", "added", "method", None, "cupillar_opt1"),
        ("U2", "added", "thickness", None, "725.5"),
        ("VDD", "added", "class", None, "power"),
        ("VDD", "added", "volts", None, "1.2")]


def test_a_pin_that_leaves_the_carrier_is_listed_with_its_edge(tmp_path):
    # J4 states no edge, so its pin waits in the file's unplaced block.
    lifted = _lift(two_die(tmp_path))
    text = lifted.patch.text.decode("utf-8")
    assert "west: [VDD, U1.CLK]" in text and "unplaced:\n  pins: [U2.STATUS]" in text
    assert _rows_on(lifted, "leaves") == [
        ("GND", "added", "leaves", None, "east"), ("U1.CLK", "added", "leaves", None, "west"),
        ("U2.STATUS", "added", "leaves", None, "unplaced"), ("VDD", "added", "leaves", None, "west")]


def test_a_waiting_pin_the_sheet_puts_on_an_edge_is_said_in_a_note(tmp_path):
    # The pin only moves, so no row shows it; the note is what a person reads.
    d = two_die(tmp_path)
    d.write()
    d.fields("J4", edge="north")
    notes = []
    lifted = import_changes(d.path.read_bytes(), path=d.path, resolver=Resolver(), form=d.save(),
                            note=notes.append)
    assert "north: [U2.STATUS]" in lifted.patch.text.decode("utf-8")
    assert (lifted.nets, lifted.composition) == ((), ())
    assert notes == ["U2.STATUS goes to the north edge, as the sheet says. In the file it was in "
                     "unplaced, on no edge yet."]
    d.path.write_bytes(lifted.patch.text)
    notes.clear()
    assert _lift(d).patch.diff == "" and notes == []


def test_a_waiting_rail_renamed_and_put_on_an_edge_has_rows_and_no_note(tmp_path):
    # The file never held the new name, so a note that it waited there would be false.
    d = two_die(tmp_path)
    d.fields("J1", edge="")
    d.write()
    for item in d.nets + d.rails:
        if item["name"] == "VDD":
            item["name"] = "VCORE"
    d.fields("J1", edge="north")
    notes = []
    lifted = import_changes(d.path.read_bytes(), path=d.path, resolver=Resolver(), form=d.save(),
                            note=notes.append)
    assert notes == []
    assert {(row.id, row.change, row.before, row.after) for row in lifted.composition
            if row.field == "leaves"} == {
        ("VDD", "removed", "unplaced", None), ("VCORE", "added", None, "north")}


def _dies_only(d, rails=""):
    """The file as :func:`two_die`'s sheet writes it, with its dies and ``rails``
    and its pad profile and no other connection: a project whose sheet was not
    read yet."""
    text = d.write()
    head, rest = text.split("  links:\n", 1)
    profile = next(line for line in rest.splitlines() if line.startswith("    profile: "))
    left = head + rails + f"  external:\n{profile}\nflow:\n" + rest.split("\nflow:\n", 1)[1]
    d.path.write_text(left, encoding="utf-8")
    return left


def test_a_file_that_names_its_dies_and_no_connection_takes_the_sheet(tmp_path):
    d = two_die(tmp_path)
    whole = d.write()
    left = _dies_only(d)
    assert "links:" not in left and "rails:" not in left and "U1" in left
    lifted = _lift(d)
    assert {row.change for row in lifted.nets} == {"added"}
    assert {row.net: row.pins for row in lifted.nets if row.net in ("VDD", "d2d_f0_n")} == {
        "VDD": ("U1.VDD", "U2.VDD"), "d2d_f0_n": ("U1.d2d_f0", "U2.d2d_f0")}
    assert "die" not in {row.field for row in lifted.composition}
    d.path.write_text(lifted.patch.text.decode("utf-8"), encoding="utf-8")
    assert (_lift(d).nets, _lift(d).composition) == ((), ())
    assert whole.split("system:\n")[1].split("  links:\n")[1].split("\nflow:")[0] in \
        lifted.patch.text.decode("utf-8")


def test_any_other_finding_of_the_file_still_refuses(tmp_path):
    d = two_die(tmp_path)
    for name, ports in (("DRIVER", DRIVER), ("ECHO", ECHO)):
        write_die(tmp_path / "dies" / name, name, ports, supply=SUPPLY)
    _dies_only(d, "  rails:\n    - {name: VDD, class: power, volts: 3.3, ports: [U1.VDD]}\n")
    with pytest.raises(SourceError) as refused:
        _lift(d)
    codes = {finding.code for finding in refused.value.findings}
    assert "rail_volts_mismatch" in codes and "ports_unaccounted" not in codes
