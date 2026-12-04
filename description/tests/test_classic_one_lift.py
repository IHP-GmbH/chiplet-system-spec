# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""A classic sheet read again goes through the same item-level lift as a blank
sheet or a pin table: it edits the items that changed and leaves every other
item's bytes as they are. ``test_classic_import.py`` holds what the import
writes; these tests hold how much of the file it touches."""
from __future__ import annotations

from chiplet_system_description.source.document import check_text
from chiplet_system_description.source.patch import Insert, Replace
from chiplet_system_description.source.plan import planned_nets

from tests.source_dies import write_die
from tests.test_classic_import import _place, two_die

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
