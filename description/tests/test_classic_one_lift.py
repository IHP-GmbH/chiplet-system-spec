# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""A classic sheet read again goes through the same item-level lift as a blank
sheet or a pin table: it edits the items that changed and leaves every other
item's bytes as they are. ``test_classic_import.py`` holds what the import
writes; these tests hold how much of the file it touches."""
from __future__ import annotations

import shutil

from chiplet_system_description.source.document import check_text
from chiplet_system_description.source.patch import Insert, Replace
from chiplet_system_description.source.plan import planned_nets

from tests.source_dies import write_die
from tests.test_classic_import import LANES, _place, two_die

KEEP = "  # kept by hand"
#: A die with one supply pin each, so adding it wires nothing but the rails.
POWER_ONLY = (("VDD", "INOUT", "POWER", "VDD", 1), ("VSS", "INOUT", "GROUND", "VSS", 1))
RAILS = {"VDD": "PAD_VDD_0", "GND": "PAD_VSS_0"}


def _marked(d, needle: str) -> str:
    """The file with a comment after the one line that holds ``needle``."""
    text = d.path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    hit = [n for n, line in enumerate(lines) if needle in line]
    assert len(hit) == 1, needle
    lines[hit[0]] = lines[hit[0]].rstrip("\n") + KEEP + "\n"
    marked = "".join(lines)
    d.path.write_text(marked, encoding="utf-8")
    return marked


def test_one_link_renamed_on_the_sheet_is_one_edit(tmp_path):
    d = two_die(tmp_path)
    d.write()
    _place(d)
    for net in d.nets:
        if net["name"] == "d2d_f1_n":
            net["name"] = "d2d_f1_x"
    edits = d.edits()
    assert len(edits) == 1
    edit, = edits
    assert isinstance(edit, Replace) and edit.block == "links" and edit.value == "d2d_f1_x"


def test_a_link_renamed_on_the_sheet_keeps_the_other_links_bytes(tmp_path):
    d = two_die(tmp_path)
    d.write()
    _place(d)
    marked = _marked(d, "net: d2d_f0_n}")
    for net in d.nets:
        if net["name"] == "d2d_f1_n":
            net["name"] = "d2d_f1_x"
    text = d.write()
    assert text == marked.replace("net: d2d_f1_n}", "net: d2d_f1_x}")


def test_a_die_added_on_the_sheet_is_one_row_and_the_others_keep_their_bytes(tmp_path):
    d = two_die(tmp_path)
    d.write()
    _place(d)
    marked = _marked(d, "{id: U1, die: dies/DRIVER")
    kept = next(line for line in marked.splitlines() if KEEP in line)
    write_die(tmp_path / "dies" / "PWR", "PWR", POWER_ONLY)
    d.die("U3", "dies/PWR")
    for net in d.nets:
        if net["name"] in RAILS:
            net["endpoints"].append(["U3", RAILS[net["name"]]])
    edits = d.edits()
    dies = [e for e in edits if e.block == "dies"]
    assert len(dies) == 1 and isinstance(dies[0], Insert)
    text = d.write()
    assert kept in text.splitlines()
    assert "{id: U3, die: dies/PWR, method: cupillar_opt1, thickness: 750}" in text


#: The blocks whose order inside the file carries no meaning. The rows of an
#: edge are left out: their order may be the pads' physical order.
UNORDERED = ("dies", "links", "rails", "alone", "open")


def permuted(text: str) -> str:
    """``text`` with the item lines of each unordered block in reverse order."""
    lines = text.splitlines(keepends=True)
    out, n = [], 0
    while n < len(lines):
        out.append(lines[n])
        if lines[n].strip().rstrip(":") in UNORDERED and lines[n].rstrip().endswith(":"):
            depth = len(lines[n]) - len(lines[n].lstrip())
            items = []
            while (n + 1 < len(lines) and lines[n + 1].lstrip().startswith("- ")
                   and len(lines[n + 1]) - len(lines[n + 1].lstrip()) > depth):
                n += 1
                items.append(lines[n])
            out.extend(reversed(items))
        n += 1
    return "".join(out)


def _nets(path):
    source, findings = check_text(path.read_text(encoding="utf-8"), path)
    assert not findings
    return {net.name: net.endpoints for net in planned_nets(source, unplaced=True)[1]}


def test_the_order_of_items_inside_a_block_is_not_data(tmp_path):
    d = two_die(tmp_path)
    text = d.write()
    nets = _nets(d.path)
    turned = permuted(text)
    assert turned != text and sorted(turned.splitlines()) == sorted(text.splitlines())
    d.path.write_text(turned, encoding="utf-8")
    assert _nets(d.path) == nets
    assert d.edits() == ()


def test_a_volts_change_is_one_edit_and_the_other_rail_keeps_its_bytes(tmp_path):
    d = two_die(tmp_path)
    d.write()
    marked = _marked(d, "{name: GND, class: ground")
    for rail in d.rails:
        if rail["name"] == "VDD":
            rail["volts"] = "1.5"
    edits = d.edits()
    assert len(edits) == 1 and isinstance(edits[0], Replace) and edits[0].block == "rails"
    assert d.write() == marked.replace("volts: 1.2,", "volts: 1.5,")


def test_a_method_change_on_a_die_that_is_not_the_last_is_one_edit(tmp_path):
    d = two_die(tmp_path)
    d.write()
    _place(d)
    marked = _marked(d, "{id: U2, die: dies/ECHO")
    d.fields("U1", method="cupillar_opt2")
    edits = d.edits()
    assert len(edits) == 1 and isinstance(edits[0], Replace) and edits[0].block == "dies"
    old = "{id: U1, die: dies/DRIVER, at: [1000, 2200], method: cupillar_opt1,"
    assert d.write() == marked.replace(old, old.replace("opt1", "opt2"))


RANGE = '    - {a: "U1.d2d_f[0..2]", b: "U2.d2d_f[0..2]", net: "d2d_f[0..2]_n"}\n'


def test_a_range_link_line_read_again_unchanged_writes_nothing(tmp_path):
    d = two_die(tmp_path)
    text = d.write()
    lines = [f"    - {{a: U1.d2d_f{n}, b: U2.d2d_f{n}, net: d2d_f{n}_n}}\n" for n in range(3)]
    text = text.replace("".join(lines), RANGE)
    assert RANGE in text
    d.path.write_text(text, encoding="utf-8")
    assert len(_nets(d.path)) == 9
    assert d.edits() == ()
    assert d.path.read_text(encoding="utf-8") == text


def test_a_die_gone_from_the_sheet_and_from_disk_takes_its_links(tmp_path):
    d = two_die(tmp_path)
    d.write()
    d.symbols = [s for s in d.symbols if s["ref"] not in ("U2", "J4")]
    for net in d.nets:
        net["endpoints"] = [e for e in net["endpoints"] if e[0] != "U2"]
    d.nets = [n for n in d.nets if len(n["endpoints"]) > 1 or n["name"] in ("VDD", "GND")]
    d.unwire("Net-(J4-Pad1)")
    d.open = [f"U1.PAD_{lane}_0" for lane in LANES]
    shutil.rmtree(tmp_path / "dies" / "ECHO")
    text = d.write()
    assert "U2" not in text and "  links:" not in text
    source, findings = check_text(text, d.path)
    assert not findings
