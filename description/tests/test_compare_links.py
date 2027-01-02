# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""compare_nets in the links scope: which die pads are joined to a pad of
another port, against a reference that states its dies and its links only."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from chiplet_system_description.source.compare import (_compare_links, compare_nets, die_links,
                                                       links_not_compared)
from chiplet_system_description.source.document import SourceError

from tests.source_dies import DRIVER, ECHO, SOURCE, write_die, write_source
from tests.test_compare_connections import BUS, LANES, UNPLACED, _codes

#: The dies and the links of :data:`SOURCE`, each lane on its own row and with
#: no name; no rail, no outside pad, nothing alone and nothing open.
ROWS = "".join(f"    - {{a: U1.{lane}, b: U2.{lane}}}\n" for lane in LANES)


def _links_only(rows=ROWS):
    head = SOURCE[:SOURCE.index("  buses:\n")]
    return head.replace('format_version: "1.1"', 'format_version: "1.3"') + "  links:\n" + rows


def _compare(tmp_path, text, reference=None, scope="links"):
    got = write_source(tmp_path / "file", text)
    ref = write_source(tmp_path / "reference", _links_only() if reference is None else reference)
    return compare_nets(got, ref, None, scope=scope)


def _as_links(text, to):
    """``text`` with its bus written lane by lane, each to the far lane ``to`` names or its own."""
    rows = "".join(f"    - {{a: U1.{lane}, b: U2.{to.get(lane, lane)}, net: {lane}_n}}\n"
                   for lane in LANES)
    changed = text.replace("  buses:\n" + BUS, "  links:\n" + rows)
    assert changed != text
    return changed


def _crossed(text, first, second):
    """``text`` as links, with the far ends of two lanes exchanged."""
    return _as_links(text, {first: second, second: first})


#: :data:`UNPLACED` as links, without the row of its first lane.
F0_UNLINKED = _as_links(UNPLACED, {}).replace(
    "    - {a: U1.d2d_f0, b: U2.d2d_f0, net: d2d_f0_n}\n", "")


@pytest.mark.parametrize("text", [SOURCE, UNPLACED], ids=["placed", "unplaced"])
def test_a_reference_of_dies_and_links_only_equals_the_file(tmp_path, text):
    assert _compare(tmp_path, text) == ()


def test_the_connections_scope_refuses_that_reference(tmp_path):
    with pytest.raises(SourceError):
        _compare(tmp_path, SOURCE, scope="connections")


def test_a_reference_the_tool_wrote_is_read_on_every_path(tmp_path):
    # Written by links-from-rtl from two_die.v beside it, for SOURCE with its die folders:
    # links_from_rtl(system, top="top", instances={"U1": "u_1", "U2": "u_2"}, files=["two_die.v"])
    folder = Path(__file__).parent / "fixtures" / "links_from_rtl"
    written = (folder / "links_from_rtl.chiplet").read_text(encoding="utf-8")
    assert hashlib.sha256((folder / "two_die.v").read_bytes()).hexdigest() in written
    assert _codes(_compare(tmp_path, SOURCE, reference=written)) == [
        ("joined_otherwise", "U1.d2d_f0"), ("joined_otherwise", "U1.d2d_f2")]
    assert _compare(tmp_path, _crossed(UNPLACED, "d2d_f0", "d2d_f2"), reference=written) == ()
    assert links_not_compared(write_source(tmp_path / "alone", written)) is None


def test_two_exchanged_lanes_are_named_and_no_other(tmp_path):
    found = _compare(tmp_path, _crossed(UNPLACED, "d2d_f0", "d2d_f2"))
    assert [(d.code, d.subject, d.message) for d in found] == [
        ("joined_otherwise", "U1.d2d_f0",
         "U1.d2d_f0 joins U2.d2d_f2; the reference joins it to U2.d2d_f0"),
        ("joined_otherwise", "U1.d2d_f2",
         "U1.d2d_f2 joins U2.d2d_f0; the reference joins it to U2.d2d_f2")]


def test_a_lane_the_reference_lacks_is_reported(tmp_path):
    found = _compare(tmp_path, UNPLACED, reference=_links_only(ROWS.split("\n", 1)[1]))
    assert [(d.code, d.message) for d in found] == [
        ("joined_otherwise", "U1.d2d_f0 joins U2.d2d_f0; the reference joins it to no die pad")]


def test_a_lane_the_file_lacks_is_reported_once(tmp_path):
    alone = F0_UNLINKED.replace("  alone:\n", "  alone:\n    - U1.d2d_f0\n    - U2.d2d_f0\n")
    assert alone.count("d2d_f0") == 2
    found = _compare(tmp_path, alone)
    # The pad may well reach an external pad, so it is not said to be unconnected.
    assert [(d.code, d.subject, d.message) for d in found] == [
        ("not_connected", "U1.d2d_f0",
         "U1.d2d_f0 joins no die pad; the reference joins it to U2.d2d_f0")]


@pytest.mark.parametrize("text", [SOURCE, UNPLACED, _links_only()],
                         ids=["placed", "unplaced", "links-only"])
def test_the_links_of_a_file_are_the_ports_each_joins(tmp_path, text):
    """No rail, no external pad and no port alone is among them."""
    links = die_links(write_source(tmp_path / "file", text))
    assert links == {frozenset({f"U1.{lane}", f"U2.{lane}"}) for lane in LANES}


def test_a_port_of_several_pads_is_on_one_link(tmp_path):
    """Its pads are on a net each. Which pad meets which is the pin tables' to say: a die
    folder that numbers them the other way round, or names them otherwise, has the same links."""
    path = write_source(tmp_path / "file", SOURCE)
    turned = write_source(tmp_path / "turned", SOURCE)
    for file, pads in ((path, ("W0", "W1")), (turned, ("W1", "W0"))):
        for die, table in (("DRIVER", DRIVER), ("ECHO", ECHO)):
            table = [row[:4] + (2,) if row[0] == "d2d_f0" else row for row in table]
            folder = write_die(file.parent / "dies" / die, die, table)
            if die == "DRIVER":
                for name in ("pins.json", "die-contract.json"):
                    text = (folder / name).read_text()
                    for ordinal, pad in enumerate(pads):
                        assert f"PAD_d2d_f0_{ordinal}" in text
                        text = text.replace(f"PAD_d2d_f0_{ordinal}", pad)
                    (folder / name).write_text(text)
    assert die_links(path) == {frozenset({f"U1.{lane}", f"U2.{lane}"}) for lane in LANES}
    assert compare_nets(path, turned, None, scope="connections") != ()
    assert compare_nets(path, turned, None, scope="links") == ()


def test_a_net_of_three_ports_is_said_as_one_and_in_the_order_of_the_names():
    """No file can write such a net yet, so the rows are asked for directly."""
    rows = []
    _compare_links(frozenset(map(frozenset, (("B.D2", "A.D3", "C.D10"), ("A.D10", "B.D1"),
                                             ("B.d1", "C.d1"), ("B.d01", "C.d01")))),
                   frozenset({frozenset({"A.D3", "B.D2"})}), lambda *row: rows.append(row))
    assert rows == [
        ("joined_otherwise", "A.D3", "A.D3 joins B.D2 and C.D10; the reference joins it to B.D2"),
        ("joined_otherwise", "A.D10",
         "A.D10 joins B.D1; the reference joins it to no die pad"),
        ("joined_otherwise", "B.D2", "B.D2 joins A.D3 and C.D10; the reference joins it to A.D3"),
        ("joined_otherwise", "B.d01", "B.d01 joins C.d01; the reference joins it to no die pad"),
        ("joined_otherwise", "B.d1", "B.d1 joins C.d1; the reference joins it to no die pad")]


def test_links_that_differ_have_a_row_where_every_two_ports_are_joined_on_both_sides():
    """Ports of several pads, joined two by two or all on one net; no file can write it yet."""
    pairs = frozenset(map(frozenset, (("A.x", "B.x"), ("B.x", "C.x"), ("A.x", "C.x"))))
    whole = frozenset({frozenset({"A.x", "B.x", "C.x"})})
    for got, ref, said in (
            (whole, pairs, "in the file one net joins A.x, B.x and C.x and no other die port; "
             "in the reference none does"),
            (pairs, whole, "in the reference one net joins A.x, B.x and C.x and no other die port; "
             "in the file none does")):
        rows = []
        _compare_links(got, ref, lambda *row: rows.append(row))
        assert rows == [("joined_otherwise", "A.x", said)]


def test_another_die_is_still_a_difference(tmp_path):
    reference = _links_only().replace("id: U2", "id: U3").replace("b: U2.", "b: U3.")
    codes = {code for code, _ in _codes(_compare(tmp_path, UNPLACED, reference=reference))}
    assert "die_differs" in codes


def test_a_link_pad_put_on_a_rail_is_refused_as_the_file_is_read(tmp_path):
    on_rail = F0_UNLINKED.replace(
        "U1.VSS, U2.VSS]", "U1.VSS, U2.VSS, U1.d2d_f0, U2.d2d_f0]")
    assert on_rail.count("d2d_f0") == 2
    with pytest.raises(SourceError, match="U1.d2d_f0 is a SIGNAL port"):
        _compare(tmp_path, on_rail)


#: :data:`SOURCE` with every lane left open: a file that joins no two die pads.
UNJOINED = SOURCE.replace("  buses:\n" + BUS, "").replace("\nflow:\n", "\n  open:\n" + "".join(
    f"    - {die}.{lane}\n" for die in ("U1", "U2") for lane in LANES) + "flow:\n")


@pytest.mark.parametrize("text", [UNJOINED, UNPLACED], ids=["both-empty", "reference-empty"])
def test_a_reference_that_joins_nothing_is_refused(tmp_path, text):
    empty = _links_only("").replace("  links:\n", "")
    with pytest.raises(SourceError, match="no signal link between two die ports") as refused:
        _compare(tmp_path, text, reference=empty)
    assert refused.value.path == str(tmp_path / "reference" / "system.chiplet")
    assert [f.code for f in refused.value.findings] == ["reference_joins_nothing"]
