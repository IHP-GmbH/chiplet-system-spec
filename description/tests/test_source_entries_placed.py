# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Carrier device entries where a file is placed (format 1.6): the anchor of
each entry checked against the carrier, and the provisional read for the
placer, which takes the package's devices and leaves the entries out.

An entry has no extent until its cell is drawn, so it is judged on its `at`
alone: outside a stated carrier is a tier-1 finding for every reader, and an
entry with no `at` refuses the provisional read. The placer is handed no
entry and no tie that ends at one; every other tie is the same as for the
file without its entries."""
from __future__ import annotations

import hashlib

import pytest

from chiplet_system_description.source import SourceError, read_source
from chiplet_system_description.source.checked import read_package_devices
from chiplet_system_description.source.elaborate import elaborate_provisional
from chiplet_system_description.source.patch import EditRefused
from chiplet_system_description.source.place import placement_edits
from chiplet_system_description.source.plan import plan
from tests.source_dies import SOURCE, write_source
from tests.test_source_macros import MACROS, _line_of, _package
from tests.test_source_plan import Resolver

#: The approved texts of the two findings, with the hand route until edit
#: --move takes entries.
ENTRY_UNPLACED = ("macros: {id} has no position; place does not place carrier entries, so give it "
                  "one (its at key) by hand in the .chiplet")
ENTRY_OFF_CARRIER = ("macros: {id} at {x}, {y} is outside the carrier (0, 0 to {cw}, {ch}); move its "
                     "at inside the carrier by hand in the .chiplet")
ENTRY_CARRIER_UNSIZED = ("macros: {id} is placed by hand, and the carrier states no size to place it "
                         "against; state the carrier's size by hand in the .chiplet")
#: :data:`MACROS` with every entry placed.
PLACED = (MACROS.replace("{id: C2, device: cap_cmim}", "{id: C2, device: cap_cmim, at: [500, 400]}")
          .replace("{id: T1, device: tst_tap}", "{id: T1, device: tst_tap, at: [1500, 400]}"))


def _devices(tmp_path):
    devices, refused = read_package_devices(_package(tmp_path))
    assert refused is None
    return devices


# J12: an entry's at outside the carrier, a tier-1 finding.

@pytest.mark.parametrize("at", ["[2500, 1600]", "[1500, -10]", "[2000.5, 0]"])
def test_an_entry_outside_the_carrier_is_a_tier_1_finding(tmp_path, at):
    text = PLACED.replace("at: [1500, 1600], rotation: 90", f"at: {at}, rotation: 90")
    topology = plan(read_source(write_source(tmp_path, text)), devices=_devices(tmp_path))
    x, y = (float(v) for v in at.strip("[]").split(","))
    said = ENTRY_OFF_CARRIER.format(id="X1", x=f"{x:g}", y=f"{y:g}", cw="2000", ch="3200")
    assert [(f.line, f.message, f.code) for f in topology.refusals] == [
        (_line_of(text, "{id: X1,"), said, "entry_off_carrier")]


@pytest.mark.parametrize("at", ["[0, 0]", "[2000, 3200]", "[1000, 1600]"])
def test_an_entry_on_or_inside_the_carrier_s_edge_is_no_finding(tmp_path, at):
    text = PLACED.replace("at: [1500, 1600], rotation: 90", f"at: {at}, rotation: 90")
    topology = plan(read_source(write_source(tmp_path, text)), devices=_devices(tmp_path))
    assert topology.refusals == ()


# J12c: a file with an entry states its carrier's size.

def test_an_entry_on_a_carrier_with_no_size_is_a_tier_1_finding(tmp_path):
    """The placer would shift the dies to the margins, which a hand-written at
    does not follow, so the file is refused before place runs."""
    text = PLACED.replace(", size: [2000, 3200]", "")
    topology = plan(read_source(write_source(tmp_path, text)), unplaced=True,
                    devices=_devices(tmp_path))
    assert [(f.line, f.message, f.code) for f in topology.refusals] == [
        (_line_of(text, f"{{id: {i},"), ENTRY_CARRIER_UNSIZED.format(id=i), "entry_carrier_unsized")
        for i in ("C1", "C2", "X1", "T1")]


def test_a_file_with_no_entry_may_leave_the_carrier_s_size_open(tmp_path):
    text = (SOURCE.replace('format_version: "1.1"', 'format_version: "1.3"')
            .replace(", size: [2000, 3200]", ""))
    topology = plan(read_source(write_source(tmp_path, text)), unplaced=True)
    assert not [f for f in topology.findings if f.code == "entry_carrier_unsized"]


# J11: an entry with no at refuses the provisional read.

def test_an_entry_with_no_at_refuses_the_provisional_read(tmp_path):
    path = write_source(tmp_path, MACROS)
    with pytest.raises(SourceError) as refused:
        elaborate_provisional(path, Resolver(), devices=_devices(tmp_path))
    assert [(f.line, f.message, f.code) for f in refused.value.findings] == [
        (_line_of(MACROS, f"{{id: {i},"), ENTRY_UNPLACED.format(id=i), "entry_unplaced")
        for i in ("C2", "T1")]


# J11b: the placer is handed no entry and no tie that ends at one.

def _connections(document):
    """Every (net, component, pin, layer) the provisional's netlist ties."""
    return sorted((net["name"], c["component"], c["pin"], c.get("layer"))
                  for net in document["netlist"]["nets"] for c in net["connections"])


def test_the_placer_s_provisional_leaves_the_entries_and_their_ties_out(tmp_path):
    document, extras = elaborate_provisional(write_source(tmp_path / "a", PLACED), Resolver(),
                                             devices=_devices(tmp_path / "a"))
    entries = {"C1", "C2", "X1", "T1"}
    assert not entries & {c["id"] for c in document["components"]}
    assert not entries & {component for _, component, _, _ in _connections(document)}
    # Every other tie is the file's without its entries: U1.CLK, linked to X1 here,
    # is alone in SOURCE, so its tie is the one difference.
    plain, _ = elaborate_provisional(write_source(tmp_path / "b", SOURCE), Resolver())
    assert _connections(document) == [c for c in _connections(plain)
                                      if not (c[1] == "U1" and "CLK" in c[2])]
    assert extras.provisional == ()


def test_a_rail_left_with_one_pad_by_an_entry_is_a_tie(tmp_path):
    """A capacitor on a rail that reaches one pad of one die: with the entry
    left out, the rail is that pad's tie, as a one-pad rail is, not a supply
    of one end, which the model refuses."""
    text = PLACED.replace(
        "    - {name: VSS, class: ground, ports: [U1.VSS, U2.VSS, C1.MINUS]}\n",
        "    - {name: GND, class: ground, ports: [U1.VSS]}\n"
        "    - {name: VSS, class: ground, ports: [U2.VSS, C1.MINUS]}\n")
    assert "name: GND" in text
    document, _ = elaborate_provisional(write_source(tmp_path, text), Resolver(),
                                        devices=_devices(tmp_path))
    assert [(net, component) for net, component, _, _ in _connections(document)
            if net == "VSS"] == [("VSS", "U2")]


# Placement: an entry is never placed, and stays as written.

def _placement(path, dies):
    data = path.read_bytes()
    return {"format": "interposer_pnr.placement", "version": "1.0",
            "file_sha256": hashlib.sha256(data).hexdigest(),
            "dies": [{"id": i, "at": list(at), "rotation": r} for i, at, r in dies], "reasons": []}


def test_a_file_with_entries_is_placed_and_its_entries_kept_as_written(tmp_path):
    path = write_source(tmp_path, PLACED)
    placed = placement_edits(path, _placement(path, [("U1", (1000.0, 2100.0), 0),
                                                     ("U2", (1000.0, 1000.0), 180)]),
                             None, again=True, devices=_devices(tmp_path))
    text = placed.text.decode()
    assert "at: [1000, 2100]" in text
    entries = [line for line in PLACED.splitlines() if "device:" in line]
    assert len(entries) == 4 and [line for line in text.splitlines()
                                  if "device:" in line] == entries


def test_placement_refuses_an_entry_with_no_at(tmp_path):
    path = write_source(tmp_path, MACROS)
    with pytest.raises(EditRefused) as refused:
        placement_edits(path, _placement(path, [("U1", (1000.0, 2200.0), 0),
                                                ("U2", (1000.0, 1000.0), 180)]),
                        None, devices=_devices(tmp_path))
    said = [f.message for f in refused.value.findings]
    assert any(ENTRY_UNPLACED.format(id="C2") in m for m in said), said


def test_the_links_of_a_die_the_placer_does_not_see_are_said(tmp_path):
    text = PLACED.replace("    - {a: U1.CLK, b: X1.A}\n",
                          "    - {a: U1.CLK, b: X1.A}\n    - {a: X1.B, b: C2.PLUS}\n"
                          "    - {a: C2.MINUS, b: U2.STATUS}\n").replace("  alone:\n    - U2.STATUS\n", "")
    _, extras = elaborate_provisional(write_source(tmp_path / "a", text), Resolver(),
                                      devices=_devices(tmp_path / "a"))
    (said,) = extras.unseen_by_place
    assert "U1.CLK to X1.A" in said and "C2.MINUS to U2.STATUS" in said and "X1.B" not in said
    _, plain = elaborate_provisional(write_source(tmp_path / "b", SOURCE), Resolver())
    assert plain.unseen_by_place == ()


#: Rails to bring out: VDD names the device before the dies, VREF reaches no die.
WAITING = (PLACED.replace("[U1.VDD, U2.VDD, C1.PLUS, T1.A]", "[C1.PLUS, U1.VDD, U2.VDD, T1.A]")
           .replace("  rails:\n", "  rails:\n    - {name: VREF, class: power, ports: [C2.PLUS]}\n")
           .replace("\nflow:\n", "\n  external:\n    profile: intm4tm2_wire_bond_v0\n"
                                 "unplaced:\n  pins: [VDD, VSS, VREF]\nflow:\n"))
PROFILE = {"pad_size_um": 80, "pitch_um": 150, "edge_clearance_um": 100, "die_keepout_um": 200}


@pytest.mark.parametrize("again", [False, True])
def test_a_rail_goes_by_a_die_pin_and_by_a_device_only_when_it_reaches_no_die(tmp_path, again):
    text = WAITING if again else WAITING.replace("at: [1000, 1000], rotation: 180, ", "")
    assert again or text != WAITING
    path = write_source(tmp_path, text)
    placed = placement_edits(path, _placement(path, [("U1", (1000.0, 2100.0), 0),
                                                     ("U2", (1000.0, 1000.0), 180)]),
                             PROFILE, again=again, devices=_devices(tmp_path))
    by = {row["subject"]: row for row in placed.reasons if row["kind"] == "edge"}
    assert by["VDD"]["die"] == "U1" and "device" not in by["VDD"]
    # C2 is at 500, 400 on a carrier of 2000 x 3200.
    assert (by["VREF"]["device"], by["VREF"]["edge"]) == ("C2", "south")
    assert "die" not in by["VREF"]
    assert by["VREF"]["message"].endswith("the edge nearest carrier device C2")


# J12b: no devices keeps the existing refusal; no entry changes nothing.

def test_with_no_devices_a_file_with_entries_keeps_package_not_given(tmp_path):
    with pytest.raises(SourceError) as refused:
        elaborate_provisional(write_source(tmp_path, PLACED), Resolver())
    assert [f.code for f in refused.value.findings] == ["package_not_given"]


def test_a_file_with_no_entry_reads_the_same_with_or_without_devices(tmp_path):
    path = write_source(tmp_path, SOURCE)
    assert elaborate_provisional(path, Resolver()) == \
        elaborate_provisional(path, Resolver(), devices=_devices(tmp_path))
