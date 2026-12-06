# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The item edits every front end shares (:mod:`.source.lift`): one test per
policy field shows that the field, not the front end, decides; and the patch
writer takes the fields a classic sheet sets in place."""
from __future__ import annotations

import dataclasses
from decimal import Decimal

import pytest

from chiplet_system_description.source.document import check_text
from chiplet_system_description.source.lift import Policy, Rail, Wanted, item_edits
from chiplet_system_description.source.patch import (Delete, EditRefused, Insert, Replace,
                                                     patch_system)
from chiplet_system_description.source.scalars import exact, same_exact

TEXT = '''\
format_version: "1.3"
_metadata:
  finalize_required: true
  finalizer: "packaging-flow run"
assembly: {name: lift, units: um}
interposer: {adapter: intm4tm2}
system:
  carrier: {technology: intm4tm2, top_cell: CF_CARRIER}
  dies:
    - {id: U1, die: dies/DRIVER, at: [1000, 2200], rotation: 90, method: cupillar_opt1, thickness: 750}
    - {id: U2, die: dies/ECHO, method: cupillar_opt1, thickness: 725.5}
  links:
    - {a: "U1.d2d_f[0..1]", b: "U2.d2d_f[0..1]", net: "d2d_f[0..1]_n"}
    - {a: U2.d2d_r0, b: U1.d2d_r0, net: d2d_r0_n}
  rails:
    - {name: GND, class: ground, ports: [U1.VSS, U2.VSS]}
    - {name: VDD, class: power, volts: 1.2, ports: [U1.VDD, U2.VDD]}
'''
BASE = Policy(dies="file", rails="ports", lines="refuse", refs="ranges",
              phrases={"edit": "the sheet"})
DIES = [(("id", "U1"), ("die", "dies/DRIVER"), ("at", (1000, 2200)), ("rotation", 90),
         ("method", "cupillar_opt1"), ("thickness", Decimal("750")), ("admission", None)),
        (("id", "U2"), ("die", "dies/ECHO"), ("at", None), ("rotation", None),
         ("method", "cupillar_opt1"), ("thickness", Decimal("725.5")), ("admission", None))]


def _source(tmp_path):
    source, findings = check_text(TEXT, tmp_path / "system.chiplet")
    assert not findings
    return source


def _wanted(**changes):
    pairs = {frozenset({f"U1.d2d_f{n}", f"U2.d2d_f{n}"}):
             (f"U1.d2d_f{n}", f"U2.d2d_f{n}", f"d2d_f{n}_n") for n in range(2)}
    pairs[frozenset({"U2.d2d_r0", "U1.d2d_r0"})] = ("U2.d2d_r0", "U1.d2d_r0", "d2d_r0_n")
    fields = dict(
        rails={"GND": Rail("ground", None, ["U1.VSS", "U2.VSS"]),
               "VDD": Rail("power", Decimal("1.2"), ["U1.VDD", "U2.VDD"])},
        pairs=pairs, alone=[], open=[], dies=[tuple(d) for d in DIES])
    fields.update(changes)
    return Wanted(**fields)


def test_the_file_read_as_it_is_needs_no_edit_under_any_policy(tmp_path):
    for policy in (BASE, Policy("sheet", "whole", "rewrite", "each", {"edit": "the sheet"})):
        assert item_edits(_source(tmp_path), _wanted(), policy) == ()


def test_the_dies_field_decides_whether_the_dies_follow(tmp_path):
    dies = [tuple((k, "cupillar_opt2" if k == "method" else v) for k, v in DIES[0]), DIES[1]]
    wanted = _wanted(dies=dies)
    assert item_edits(_source(tmp_path), wanted, BASE) == ()
    sheet = dataclasses.replace(BASE, dies="sheet")
    assert item_edits(_source(tmp_path), wanted, sheet) == (
        Replace("dies", "U1", "method", "cupillar_opt2"),)


def test_the_rails_field_decides_volts_and_the_order_of_a_changed_port_list(tmp_path):
    wanted = _wanted(rails={
        "GND": Rail("ground", None, ["U2.VSS", "U1.VSS", "U1.VDD2"]),
        "VDD": Rail("power", Decimal("1.5"), ["U1.VDD", "U2.VDD"])})
    assert item_edits(_source(tmp_path), wanted, BASE) == (
        Replace("rails", "GND", "ports", ["U1.VSS", "U2.VSS", "U1.VDD2"]),)
    whole = dataclasses.replace(BASE, rails="whole")
    assert item_edits(_source(tmp_path), wanted, whole) == (
        Replace("rails", "GND", "ports", ["U2.VSS", "U1.VSS", "U1.VDD2"]),
        Replace("rails", "VDD", "volts", Decimal("1.5")))


def test_volts_and_thickness_under_the_grid_are_still_an_edit(tmp_path):
    """The system keeps a rail's volts and a die's thickness as written, so a
    change under a millivolt or a nanometre is an edit, and another way of
    writing the same value is not."""
    sheet = Policy("sheet", "whole", "refuse", "ranges", {"edit": "the sheet"})

    def thick(value):
        return [DIES[0], tuple((k, value if k == "thickness" else v) for k, v in DIES[1])]

    def volts(value):
        return {"GND": Rail("ground", None, ["U1.VSS", "U2.VSS"]),
                "VDD": Rail("power", value, ["U1.VDD", "U2.VDD"])}

    assert item_edits(_source(tmp_path), _wanted(dies=thick(Decimal("725.5004")),
                                                 rails=volts(Decimal("1.2004"))), sheet) == (
        Replace("dies", "U2", "thickness", Decimal("725.5004")),
        Replace("rails", "VDD", "volts", Decimal("1.2004")))
    assert item_edits(_source(tmp_path), _wanted(dies=thick(Decimal("725.50")),
                                                 rails=volts(Decimal("1.200"))), sheet) == ()


def test_the_lines_field_decides_a_range_of_links_changed_apart(tmp_path):
    wanted = _wanted()
    wanted.pairs[frozenset({"U1.d2d_f1", "U2.d2d_f1"})] = ("U1.d2d_f1", "U2.d2d_f1", "fast1")
    with pytest.raises(EditRefused) as info:
        item_edits(_source(tmp_path), wanted, BASE)
    assert [f.code for f in info.value.findings] == ["not_expressible"]
    rewrite = dataclasses.replace(BASE, lines="rewrite")
    assert item_edits(_source(tmp_path), wanted, rewrite) == (
        Delete("links", "U1.d2d_f[0..1]"),
        Insert("links", (("a", "U1.d2d_f0"), ("b", "U2.d2d_f0"), ("net", "d2d_f0_n"))),
        Insert("links", (("a", "U1.d2d_f1"), ("b", "U2.d2d_f1"), ("net", "fast1"))))


def test_the_refs_field_decides_whether_new_ports_collapse(tmp_path):
    wanted = _wanted(open=["U2.d2d_r2", "U2.d2d_r3"])
    assert item_edits(_source(tmp_path), wanted, BASE) == (Insert("open", "U2.d2d_r[2..3]"),)
    each = dataclasses.replace(BASE, refs="each")
    assert item_edits(_source(tmp_path), wanted, each) == (
        Insert("open", "U2.d2d_r2"), Insert("open", "U2.d2d_r3"))


def test_a_policy_value_outside_its_field_is_a_caller_defect():
    with pytest.raises(ValueError, match="Policy.lines"):
        dataclasses.replace(BASE, lines="sort")


# --- the fields the patch writer sets in place for a classic sheet ---------------------------
def test_a_new_rail_is_written_with_the_fields_it_states():
    ports = ["U1.VSS", "U2.VSS"]
    # a blank sheet states no volts: its insert is the one it wrote before the lift moved
    assert Rail("ground", None, ports).item("GND") == (
        ("name", "GND"), ("class", "ground"), ("ports", ports))
    assert Rail("power", Decimal("1.2"), ports, (("width_um", 20),)).item("VDD") == (
        ("name", "VDD"), ("class", "power"), ("volts", Decimal("1.2")), ("width_um", 20),
        ("ports", ports))


def test_a_sheet_policy_without_the_dies_is_a_caller_defect(tmp_path):
    sheet = dataclasses.replace(BASE, dies="sheet")
    with pytest.raises(ValueError, match="Wanted.dies must be given"):
        item_edits(_source(tmp_path), _wanted(dies=None), sheet)


def test_a_thickness_past_a_float_s_digits_is_the_float_the_system_holds(tmp_path):
    """The system keeps the float the reader gives, so a thickness with more
    digits than a float holds is compared and written as that float."""
    held, written = "1" + "0" * 30, "1" + "0" * 29 + "1"    # 10**30 + 1 reads as 1e30
    assert exact(written) == held and same_exact(written, held)
    assert not same_exact(held, held + "0") and not same_exact("750", "seven")
    text = patch_system(TEXT.encode(), [Replace("dies", "U1", "thickness", Decimal(written))]).text
    assert text == TEXT.replace("thickness: 750}", f"thickness: {held}}}").encode()


def test_an_unplaced_die_takes_a_new_folder_and_method_in_place():
    text = patch_system(TEXT.encode(), [Replace("dies", "U2", "die", "dies/ECHO_B"),
                                        Replace("dies", "U2", "method", "cupillar_opt2")]).text
    assert text == TEXT.replace("{id: U2, die: dies/ECHO, method: cupillar_opt1",
                                "{id: U2, die: dies/ECHO_B, method: cupillar_opt2").encode()


def test_a_die_s_place_is_dropped_with_its_rotation():
    text = patch_system(TEXT.encode(), [Replace("dies", "U1", "at", None),
                                        Replace("dies", "U1", "rotation", None)]).text
    assert text == TEXT.replace("at: [1000, 2200], rotation: 90, ", "").encode()


def test_a_thickness_written_another_way_is_the_same_number():
    edits = [Replace("dies", "U2", "thickness", Decimal("725.50"))]
    assert patch_system(TEXT.encode(), edits).text == TEXT.encode()
    edits = [Replace("dies", "U2", "thickness", Decimal("700"))]
    assert patch_system(TEXT.encode(), edits).text == TEXT.replace("725.5", "700").encode()
    edits = [Replace("dies", "U2", "thickness", Decimal("725.5004"))]
    assert patch_system(TEXT.encode(), edits).text == TEXT.replace("725.5", "725.5004").encode()


def test_placing_still_needs_a_place():
    with pytest.raises(ValueError, match="has no at"):
        patch_system(TEXT.encode(), [Replace("dies", "U2", "rotation", 90)])
