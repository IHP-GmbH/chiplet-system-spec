# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""A generated sheet that shows the carrier devices, read back into its file.

The sheet connects and disconnects a device's terminals as it does a die's pins,
and neither adds nor removes a device. Tests assert codes, never messages.
"""
from __future__ import annotations

import hashlib
import json

import pytest

from chiplet_system_description import elaborate
from chiplet_system_description._cfio import cfio
from chiplet_system_description.connectivity import SchematicImportRefused
from chiplet_system_description.schematic_import import read_sheet
from chiplet_system_description.source.compare import import_changes
from chiplet_system_description.source.document import check_text
from chiplet_system_description.source.edit import (Delete, EditRefused, Insert, Replace,
                                                    patch_system, schematic_edits)
from chiplet_system_description.source.elaborate import elaborate_source

from tests.source_dies import SOURCE, write_source
from tests.test_schematic_import import Case
from tests.test_source_entries_elaborated import _devices
from tests.test_source_entries_placed import PLACED
from tests.test_source_plan import Resolver
from tests.test_source_sheet import PADS

TERMINALS = {"C1": ["PLUS", "MINUS"], "C2": ["PLUS", "MINUS"], "X1": ["A", "B"],
             "T1": ["A", "B", "T"]}
METALS = {"C1": {"PLUS": "R2", "MINUS": "R1"}, "C2": {"PLUS": "R2", "MINUS": "R1"},
          "X1": {"A": "R1", "B": "R2"}, "T1": {"A": "R1", "B": "R1", "T": "R2"}}


class Run:
    """PLACED, the design a run elaborated from it, and the sheet drawn from that."""

    def __init__(self, tmp_path, text=PLACED, drawn=TERMINALS):
        self.path = write_source(tmp_path, text)
        self.devices = _devices(tmp_path)
        system, _ = elaborate_source(self.path, Resolver(), devices=self.devices)
        self.design = cfio.dumps(elaborate(system))
        self.case = Case(tmp_path / "run", self.design, pins=PADS, devices=drawn)

    def arguments(self):
        self.case.form_path.write_text(json.dumps(self.case.form, indent=2))
        return dict(path=self.path, resolver=Resolver(), form=self.case.form_path,
                    design=self.design.encode("utf-8"), devices=self.devices)

    def edits(self, **more):
        return schematic_edits(self.path.read_bytes(), **{**self.arguments(), **more})

    def refusal(self, **more):
        with pytest.raises(EditRefused) as info:
            self.edits(**more)
        return [(f.code, f.port) for f in info.value.findings]

    def patched(self):
        return patch_system(self.path.read_bytes(), self.edits()).text.decode()


def test_an_unedited_sheet_with_devices_gives_no_edits(tmp_path):
    assert Run(tmp_path).edits() == ()


def test_a_change_between_dies_keeps_every_line_that_names_a_device(tmp_path):
    run = Run(tmp_path)
    run.case.rename("d2d_f0_n", "top_d2d_f0_n")
    for lane in ("f1", "f2", "r0", "r1"):
        run.case.rename(f"d2d_{lane}_n", f"top_d2d_{lane}_n")
    assert run.edits() == (Replace("buses", "U1.d2d_f0", "net_prefix", "top_"),)
    before, after = (set(t.splitlines()) for t in (PLACED, run.patched()))
    assert {line for line in before - after if "C1" in line or "X1" in line} == set()


def test_a_device_terminal_is_connected_on_the_sheet(tmp_path):
    run = Run(tmp_path)
    run.case.move("C2", "PLUS", "VDD")
    run.case.move("C2", "MINUS", "VSS")
    edits = run.edits()
    assert [(e.item, e.field, e.value[-1]) for e in edits] == [
        ("VDD", "ports", "C2.PLUS"), ("VSS", "ports", "C2.MINUS")]


def test_two_terminals_of_one_device_exchanged_on_the_sheet_are_exchanged_in_the_file(tmp_path):
    run = Run(tmp_path)
    run.case.move("C1", "PLUS", None)
    run.case.move("C1", "MINUS", "VDD")
    run.case.move("C1", "PLUS", "VSS")
    by_rail = {e.item: e.value for e in run.edits()}
    assert "C1.MINUS" in by_rail["VDD"] and "C1.PLUS" not in by_rail["VDD"]
    assert "C1.PLUS" in by_rail["VSS"] and "C1.MINUS" not in by_rail["VSS"]


def test_a_device_put_in_series_replaces_the_link(tmp_path):
    run = Run(tmp_path)
    run.case.move("X1", "B", "inner")
    run.case.move("C2", "PLUS", "inner")
    (edit,) = run.edits()
    assert isinstance(edit, Insert) and edit.block == "links"
    assert {dict(edit.item)["a"], dict(edit.item)["b"]} == {"X1.B", "C2.PLUS"}


def test_a_disconnected_device_leaves_the_die_pin_open_and_states_nothing_of_the_device(tmp_path):
    run = Run(tmp_path)
    run.case.move("X1", "A", None)
    run.case.move("U1", "PAD_CLK_0", None)
    assert run.edits() == (Delete("links", "U1.CLK"), Insert("open", "U1.CLK"))


def test_the_rows_of_the_change_name_the_device(tmp_path):
    run = Run(tmp_path)
    run.case.move("C2", "PLUS", "VDD")
    lifted = import_changes(run.path.read_bytes(), **run.arguments())
    assert "C2.PLUS" in str(lifted.nets)


# --- what the sheet cannot write -------------------------------------------------------
def test_a_net_on_one_device_terminal_only_is_refused(tmp_path):
    run = Run(tmp_path)
    run.case.move("X1", "B", "nowhere")
    assert run.refusal() == [("not_expressible", "X1.B")]


def test_a_device_whose_terminals_are_joined_is_refused(tmp_path):
    run = Run(tmp_path)
    run.case.move("C2", "PLUS", "ring")
    run.case.move("C2", "MINUS", "ring")
    assert run.refusal() == [("not_expressible", "C2.PLUS")]


def test_a_link_between_two_terminals_of_one_device_is_refused_in_the_file_too(tmp_path):
    text = PLACED.replace("    - {a: U1.CLK, b: X1.A}\n",
                          "    - {a: U1.CLK, b: X1.A}\n    - {a: C2.PLUS, b: C2.MINUS}\n")
    _, findings = check_text(text, tmp_path / "system.chiplet")
    assert any("are on one carrier device" in f.message for f in findings)


def test_a_device_beside_a_link_is_refused(tmp_path):
    run = Run(tmp_path)
    run.case.move("C2", "PLUS", "d2d_f0_n")
    assert run.refusal() == [("not_expressible", "U1.d2d_f0")]


def test_a_device_deleted_on_the_sheet_is_refused(tmp_path):
    run = Run(tmp_path)
    form = run.case.form
    form["symbols"] = [s for s in form["symbols"] if s["ref"] != "C2"]
    form["nets"] = [n for n in form["nets"] if n["endpoints"][0][0] != "C2"]
    assert ("missing_component", None) in run.refusal()


def test_a_device_added_on_the_sheet_is_refused(tmp_path):
    run = Run(tmp_path)
    run.case.form["symbols"].append({"ref": "C9", "identity": "C9", "pins": ["MINUS", "PLUS"]})
    assert {code for code, _ in run.refusal()} == {"unknown_symbol"}


def test_a_symbol_without_a_terminal_of_its_device_is_refused(tmp_path):
    run = Run(tmp_path)
    symbol = next(s for s in run.case.form["symbols"] if s["ref"] == "T1")
    symbol["pins"].remove("T")
    run.case.form["nets"] = [n for n in run.case.form["nets"] if n["endpoints"] != [["T1", "T"]]]
    assert {code for code, _ in run.refusal()} == {"terminal_set_changed"}


def test_a_sheet_drawn_with_other_terminals_than_the_package_has_is_refused(tmp_path):
    run = Run(tmp_path, drawn={**TERMINALS, "C2": ["PLUS", "MINUS", "SUB"]})
    assert ("pin_list_changed", None) in run.refusal()


@pytest.mark.parametrize("text", [
    "".join(line for line in PLACED.splitlines(True) if "{id: C2," not in line), SOURCE],
    ids=["one", "all"])
def test_a_device_taken_out_of_the_file_after_the_run_is_named(tmp_path, text):
    run = Run(tmp_path)
    run.path.write_text(text)
    with pytest.raises(EditRefused) as info:
        run.edits()
    gone = ["C2"] if "C1" in text else ["C1", "C2", "X1", "T1"]
    assert [f.message for f in info.value.findings] == [
        f"the sheet shows carrier device {name}, which the .chiplet does not have now; run the "
        "flow again, then edit the sheet it draws" for name in gone]


def test_a_report_that_leaves_out_a_connected_device_is_refused(tmp_path):
    drawn = {name: pins for name, pins in TERMINALS.items() if name != "X1"}
    assert {code for code, _ in Run(tmp_path, drawn=drawn).refusal()} == {"malformed_report"}


@pytest.mark.parametrize("shown", ["C1", [{"id": "C1"}], [{"id": "C9", "terminals": []}],
                                   [{"id": "U1", "terminals": []}],
                                   [{"id": "C1", "terminals": [1]}]])
def test_a_report_with_a_device_list_it_cannot_hold_is_refused(tmp_path, shown):
    run = Run(tmp_path)
    run.case.write_report(carrier_devices=shown)
    run.case.form["generator_report"]["sha256"] = \
        hashlib.sha256(run.case.report_path.read_bytes()).hexdigest()
    assert {code for code, _ in run.refusal()} == {"malformed_report"}


def test_a_sheet_of_a_file_with_devices_asks_for_the_package(tmp_path):
    assert Run(tmp_path).refusal(devices=None) == [("package_not_given", None)]


def test_a_sheet_that_shows_no_device_is_read_when_none_is_connected(tmp_path):
    text = (PLACED.replace(", C1.PLUS, T1.A]", "]").replace(", C1.MINUS]", "]")
            .replace("    - {a: U1.CLK, b: X1.A}\n", "").replace("  links:\n", "")
            .replace("  alone:\n", "  alone:\n    - U1.CLK\n"))
    run = Run(tmp_path, text, drawn={})
    assert run.edits() == ()
    run.case.rename("VDD", "VCC")
    assert run.edits() == (Replace("rails", "VDD", "name", "VCC"),)


# --- the netlist rows ------------------------------------------------------------------
def test_a_newly_connected_terminal_takes_the_metal_of_its_own(tmp_path):
    run = Run(tmp_path)
    run.case.move("C2", "PLUS", "VDD")
    run.case.move("T1", "T", "VDD")
    run.case.form_path.write_text(json.dumps(run.case.form))
    sheet = read_sheet(run.case.form_path, "design.chiplet", run.design.encode(), METALS)
    (vdd,) = [row for row in sheet.nets if row["name"] == "VDD"]
    layers = {(c["component"], c["pin"]): c["layer"] for c in vdd["connections"]}
    assert layers["C2", "PLUS"] == layers["T1", "T"] == "R2" and layers["T1", "A"] == "R1"


def test_a_reader_given_no_metals_refuses_the_design(tmp_path):
    run = Run(tmp_path)
    run.case.form_path.write_text(json.dumps(run.case.form))
    with pytest.raises(SchematicImportRefused) as refused:
        read_sheet(run.case.form_path, "design.chiplet", run.design.encode())
    assert "carrier_entries_not_handled" in refused.value.codes
