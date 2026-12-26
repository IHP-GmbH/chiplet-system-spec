# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""A classic sheet carries a carrier device and gives its values back.

The file is the classic view's fixture with two capacitors on no net. Each
device is a symbol of the view; the form drawn from the view reads back as no
edit, a value changed on the sheet is the edit ``edit --param`` makes, and
everything else a sheet could say of a device is refused by name with nothing
written.
"""
from __future__ import annotations

import copy
import json
import shutil
from decimal import Decimal

import pytest

from chiplet_system_description import classic_import, classic_writeback
from chiplet_system_description.classic_view import ClassicViewRefused, classic_view
from chiplet_system_description.source import SourceError, lift, read_source
from chiplet_system_description.source.checked import read_package_devices
from chiplet_system_description.source.compare import composition_changes, import_changes
from chiplet_system_description.source.edit import (board_edits, classic_edits, schematic_edits,
                                                    table_edits)
from chiplet_system_description.source.patch import EditRefused, Replace, patch_system
from chiplet_system_description.source.sheet_digest import sheet_digest, sheet_items
from tests.classic_forms import drawn
from tests.conftest import FIXTURES_DIR
from tests.test_connectivity_form import blank, generated
from tests.test_source_macros import DEVICES, NO_PACKAGE, _package
from tests.test_source_plan import Resolver

FIXTURE = FIXTURES_DIR / "classic_view"
C1 = "    - {id: C1, device: cap_cmim, params: {w: 10, l: 5}, at: [500, 1600]}  # input\n"
C2 = "    - {id: C2, device: cap_cmim, params: {w: 7}}\n"
#: A device with other names, other terminals and a parameter called ``Die``.
OTHER = {"tst_coil": {"pcell": {"library": "Synthetic", "cell": "coil"},
                      "terminals": {"TAP": {"layer": "R1"}, "1": {"layer": "R2"}},
                      "params": {"Die": {"unit": "count", "default": 2},
                                 "layout": {"unit": "um", "default": 4.5}},
                      "dc_groups": []}}
F = "system.chiplet"


def _file(tmp_path, *edits, entries=C1 + C2):
    shutil.copytree(FIXTURE, tmp_path, dirs_exist_ok=True)
    path = tmp_path / F
    text = path.read_text(encoding="utf-8")
    for old, new in (('format_version: "1.3"', 'format_version: "1.6"\nrequires_reader: "1.6"'),
                     ("top_cell: CF_CARRIER}", "top_cell: CF_CARRIER, size: [4000, 3000]}"),
                     ("  links:\n", f"  macros:\n{entries}  links:\n"), *edits):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")
    return path


def _devices(tmp_path, member=DEVICES):
    devices, refused = read_package_devices(_package(tmp_path, member))
    assert refused is None
    return devices


def _form(path, form):
    out = path.parent / "sheet.json"
    out.write_text(json.dumps(form), encoding="utf-8")
    return out


def _sheet(path, devices, change=None):
    """The form of the sheet drawn from ``path``, after ``change`` on it."""
    form = copy.deepcopy(drawn(classic_view(path, devices)))
    if change is not None:
        change(form)
    return form


def _edits(path, devices, form, **more):
    return classic_edits(path.read_bytes(), path=path, form=_form(path, form), devices=devices,
                         **more)


def _symbol(form, ref):
    return next(s for s in form["symbols"] if s["ref"] == ref)


def _set(ref, **params):
    return lambda form: _symbol(form, ref)["params"].update(params)


# Untouched, nothing changes.

def test_each_device_is_a_symbol_between_the_dies_and_the_pads(tmp_path):
    path = _file(tmp_path)
    view = classic_view(path, _devices(tmp_path))
    assert view["body_form"] == "1.5"
    assert [s["ref"] for s in view["body"]["symbols"]] == [
        "U1", "U2", "C1", "C2", "J1", "J2", "J3", "J4"]
    assert view["body"]["symbols"][2] == {
        "ref": "C1", "instance_id": "C1", "part": {"lib": "carrier_devices", "name": "cap_cmim"},
        "device": "cap_cmim", "params": {"w": "10", "l": "5", "m": "1"}, "value": "cap_cmim",
        "fields": {}, "pins": ["MINUS", "PLUS"]}
    assert view["body"]["symbols"][3]["params"] == {"w": "7", "l": "6.99", "m": "1"}
    assert view["bare"][-4:] == [["C1", "MINUS"], ["C1", "PLUS"], ["C2", "MINUS"], ["C2", "PLUS"]]
    assert view["stamp"] == sheet_digest(read_source(path))


def test_the_untouched_sheet_is_no_edit(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)
    assert _edits(path, devices, _sheet(path, devices)) == ()


def test_a_number_spelled_otherwise_is_no_edit(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)
    assert _edits(path, devices, _sheet(path, devices, _set("C1", w="1e1", l=" 5.00 "))) == ()


def test_a_pad_does_not_take_a_device_s_designator(tmp_path):
    path = _file(tmp_path, entries=C1.replace("C1", "J1"))
    devices = _devices(tmp_path)
    form = _sheet(path, devices)
    assert [s["ref"] for s in form["symbols"]] == ["U1", "U2", "J1", "J2", "J3", "J4", "J5"]
    assert _edits(path, devices, form) == ()


def test_the_view_shows_a_value_the_package_would_refuse(tmp_path):
    path = _file(tmp_path, entries=C1.replace("w: 10", "w: 0.1"))   # below the row's min
    assert classic_view(path, _devices(tmp_path))["body"]["symbols"][2]["params"]["w"] == "0.1"


def test_a_file_without_a_device_gives_the_view_it_gave(tmp_path):
    kept = json.loads((FIXTURE / "view.json").read_text(encoding="utf-8"))
    assert classic_view(FIXTURE / F, _devices(tmp_path)) == kept
    assert "devices" not in sheet_items(read_source(FIXTURE / F))


def test_a_view_with_no_package_is_refused_in_the_check_s_words(tmp_path):
    with pytest.raises(SourceError) as refused:
        classic_view(_file(tmp_path))
    assert [(f.message, f.code) for f in refused.value.findings] == [
        (NO_PACKAGE, "package_not_given")]


def test_an_import_with_no_package_is_refused_in_the_check_s_words(tmp_path):
    path = _file(tmp_path)
    form = _sheet(path, _devices(tmp_path))
    with pytest.raises(EditRefused) as refused:
        _edits(path, None, form)
    assert [(f.code, f.message) for f in refused.value.findings] == [
        ("package_not_given", NO_PACKAGE)]
    assert refused.value.findings[0].line > 0


# A changed value.

@pytest.mark.parametrize("ref, name, text", [
    ("C1", "w", "12"), ("C1", "w", "1.145"), ("C1", "w", "+1.2e1"), ("C1", "m", "4"),
    ("C2", "l", "8"), ("C1", "w", "6.99")])
def test_a_changed_value_is_the_edit_that_edit_param_makes(tmp_path, ref, name, text):
    path, devices = _file(tmp_path), _devices(tmp_path)
    data = path.read_bytes()
    edits = _edits(path, devices, _sheet(path, devices, _set(ref, **{name: text})))
    by_hand = Replace("macros", ref, f"params.{name}", Decimal(text))
    assert edits == (by_hand,)
    assert patch_system(data, edits).text == patch_system(data, [by_hand]).text != data


def test_a_value_changes_beside_the_rest_of_the_sheet(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)

    def change(form):
        _set("C1", w="12")(form)
        _symbol(form, "U1")["fields"]["Thickness_um"] = "700"
    edits = _edits(path, devices, _sheet(path, devices, change))
    text = path.read_text(encoding="utf-8")
    assert patch_system(path.read_bytes(), edits).text.decode() == text.replace(
        "w: 10", "w: 12").replace("thickness: 750", "thickness: 700")


def test_a_file_with_aliases_is_refused_not_an_error(tmp_path):
    path = _file(tmp_path, entries=C1.replace("w: 10", "w: &w 10") + C2.replace("w: 7", "w: *w"))
    devices = _devices(tmp_path)
    assert _refused(path, devices, _set("C1", w="12"), second=False)[0][0] == "not_expressible"


# How a change is listed.

def _rows(path, devices, change):
    # The rows read each file's nets, so the port the fixture leaves bare is stated.
    path.write_text(path.read_text(encoding="utf-8").replace(
        "    - U1.SPARE\n", "    - U1.SPARE\n    - U1.DBG\n"), encoding="utf-8")
    form = _form(path, _sheet(path, devices, change))
    found = import_changes(path.read_bytes(), path=path, resolver=Resolver(), form=form,
                           devices=devices)
    assert found.nets == ()
    return [row.as_row() for row in found.composition]


@pytest.mark.parametrize("ref, name, text, before, unit", [
    ("C1", "w", "12", "10", "um"), ("C2", "l", "8", None, "um"), ("C2", "m", "2", None, "count"),
    ("C1", "w", "6.99", "10", "um")])
def test_a_changed_value_is_one_row_with_its_unit(tmp_path, ref, name, text, before, unit):
    path, devices = _file(tmp_path), _devices(tmp_path)
    assert _rows(path, devices, _set(ref, **{name: text})) == [
        {"id": ref, "field": name, "change": "changed", "from": before, "to": text, "unit": unit}]


def test_a_default_shown_is_no_row(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)
    assert _rows(path, devices, None) == []


def test_only_a_device_value_has_a_unit(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)

    def change(form):
        _symbol(form, "U1")["fields"]["Thickness_um"] = "700"
    assert _rows(path, devices, change) == [
        {"id": "U1", "field": "thickness", "change": "changed", "from": "750", "to": "700"}]


def test_two_files_with_other_devices_differ_by_the_device(tmp_path):
    devices = _devices(tmp_path)
    one = _file(tmp_path / "one")
    two = _file(tmp_path / "two", entries=C1.replace("cap_cmim, params: {w: 10, l: 5}", "tst_tap")
                + C2.replace("C2", "C3"))
    assert [row.as_row() for row in composition_changes(one, two, devices=devices)] == [
        {"id": "C1", "field": "device", "change": "changed", "from": "tst_tap", "to": "cap_cmim"},
        {"id": "C2", "field": "device", "change": "added", "from": None, "to": "cap_cmim"},
        {"id": "C3", "field": "device", "change": "removed", "from": "cap_cmim", "to": None}]


# What a sheet cannot say of a device.

def _refused(path, devices, change, *, second=True, **more):
    """The findings of the sheet after ``change``, with another change on it,
    and nothing written."""
    data = path.read_bytes()

    def both(form):
        change(form)
        if second:
            _symbol(form, "U1")["fields"]["Thickness_um"] = "700"
    with pytest.raises(EditRefused) as refused:
        _edits(path, devices, _sheet(path, devices, both), **more)
    assert path.read_bytes() == data
    return [(f.code, f.message) for f in refused.value.findings]


def _without(*refs):
    def change(form):
        form["symbols"] = [s for s in form["symbols"] if s["ref"] not in refs]
        form["nets"] = [n for n in form["nets"] if not {r for r, _ in n["endpoints"]} & set(refs)]
    return change


REMOVED = ("The sheet has no symbol for device {id} (cap_cmim), and system.chiplet has that "
           "device. A sheet cannot remove a device. If you deleted it on the sheet, undo that. "
           "If it is new in system.chiplet, draw the sheet again. To remove it, delete {id} under "
           "macros in system.chiplet and draw the sheet again.")
ADDED = ("The sheet has a device {id} (cap_cmim), and system.chiplet has no such device. A sheet "
         "cannot add a device, and a copy counts as a new one. Delete {id} from the sheet. To add "
         "it, write it under macros in system.chiplet and draw the sheet again.")
RENAMED = "Device C1 is named C9 on the sheet. A sheet cannot rename a device. Set the name back to C1."


def test_a_device_missing_on_the_sheet_is_refused(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)
    assert _refused(path, devices, _without("C2")) == [("device_removed", REMOVED.format(id="C2"))]


@pytest.mark.parametrize("version", ["1.4", "1.5"])
def test_a_sheet_with_no_device_left_is_refused_for_each(tmp_path, version):
    path, devices = _file(tmp_path), _devices(tmp_path)

    def change(form):
        _without("C1", "C2")(form)
        form["version"] = version
    assert _refused(path, devices, change) == [
        ("device_removed", REMOVED.format(id=i)) for i in ("C1", "C2")]


def _copied(ref, ident):
    def change(form):
        form["symbols"].append(dict(_symbol(form, "C1"), ref=ref, instance_id=ident))
    return change


def test_a_device_new_on_the_sheet_is_refused(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)
    assert _refused(path, devices, _copied("C9", "C9")) == [
        ("device_added", ADDED.format(id="C9"))]


def test_a_device_drawn_into_a_file_that_has_none_is_refused(tmp_path):
    with_one, devices = _file(tmp_path / "a", entries=C1), _devices(tmp_path)
    form = _sheet(with_one, devices)
    path = tmp_path / "b" / F
    shutil.copytree(FIXTURE, path.parent)
    with pytest.raises(EditRefused) as refused:
        _edits(path, None, form)
    assert [(f.code, f.message) for f in refused.value.findings] == [
        ("device_added", ADDED.format(id="C1"))]


def test_a_device_of_another_kind_under_the_same_id_is_refused(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)

    def change(form):
        _symbol(form, "C1").update(device="tst_shunt", params={"l": "2"}, pins=["A", "B"])
    assert _refused(path, devices, change) == [("device_changed", (
        "C1 is a tst_shunt on the sheet and a cap_cmim in system.chiplet. A sheet cannot replace "
        "a device by another kind. Put the cap_cmim symbol back, or change C1 under macros in "
        "system.chiplet and draw the sheet again."))]


def test_a_renamed_device_is_refused(tmp_path):
    """Also what is left of C1 when it was copied and then deleted."""
    path, devices = _file(tmp_path), _devices(tmp_path)

    def change(form):
        _symbol(form, "C1")["ref"] = "C9"
        form["nets"] = [n for n in form["nets"] if n["endpoints"][0][0] != "C1"]
    assert _refused(path, devices, change) == [("device_changed", RENAMED)]


def test_a_device_renamed_together_with_its_id_is_refused(tmp_path):
    """A tool that knows an instance by its name only: one gone, one new."""
    path, devices = _file(tmp_path), _devices(tmp_path)

    def change(form):
        _without("C1")(form)
        form["symbols"].append(dict(_symbol(form, "C2"), ref="C9", instance_id="C9"))
    assert _refused(path, devices, change) == [
        ("device_added", ADDED.format(id="C9")), ("device_removed", REMOVED.format(id="C1"))]


def test_a_copy_that_took_the_name_is_not_said_to_be_missing_in_the_file(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)

    def change(form):
        _symbol(form, "C1")["ref"] = "C9"
        form["symbols"].append(dict(_symbol(form, "C9"), ref="C1", instance_id="X"))
    assert _refused(path, devices, change) == [("device_changed", RENAMED)]


def test_a_tool_s_own_ids_without_a_previous_form_match_by_reference(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)

    def change(form):
        for sym in form["symbols"]:
            sym["instance_id"] = "id-" + sym["ref"]
        _set("C1", w="12")(form)
    assert _edits(path, devices, _sheet(path, devices, change)) == (
        Replace("macros", "C1", "params.w", Decimal("12")),)


def test_a_package_with_no_grid_is_a_fault_of_the_package(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)
    form = _sheet(path, devices)
    devices.grid = None
    with pytest.raises(EditRefused) as refused:
        _edits(path, devices, form)
    assert [f.code for f in refused.value.findings] == ["package_grid_missing"]


def test_two_names_exchanged_are_two_renames(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)

    def change(form):
        one, two = _symbol(form, "C1"), _symbol(form, "C2")
        one["ref"], two["ref"] = "C2", "C1"
    assert [code for code, _ in _refused(path, devices, change)] == ["device_changed"] * 2


def test_a_tool_s_own_ids_match_by_the_previous_form(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)

    def own(form):
        for sym in form["symbols"]:
            sym["instance_id"] = "id-" + sym["ref"]
    before = tmp_path / "before.json"
    before.write_text(json.dumps(_sheet(path, devices, own)), encoding="utf-8")
    assert _edits(path, devices, _sheet(path, devices, own), previous=before) == ()

    def change(form):
        own(form)
        _symbol(form, "C1")["ref"] = "C9"
        form["nets"] = [n for n in form["nets"] if n["endpoints"][0][0] != "C1"]
    assert _refused(path, devices, change, previous=before) == [("device_changed", RENAMED)]


def test_two_devices_of_one_name_are_refused_by_the_name(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)
    assert [code for code, _ in _refused(path, devices, _copied("C1", "X"))] == [
        "duplicate_reference"]


def _values_not_read(drawn_as, **more):
    """The symbol as a program that knows no device gives it."""
    def change(form):
        sym = _symbol(form, drawn_as)
        for key in ("device", "params"):
            sym.pop(key)
        sym.update(more)
    return change


def test_a_device_read_without_its_values_is_one_refusal(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)

    def change(form):
        _values_not_read("C1")(form)
        _without("C2")(form)
    assert _refused(path, devices, change) == [
        ("device_values_missing", (
            "C1 is a device (cap_cmim) in system.chiplet, but the program that read the sheet did "
            "not pass on its values. Update that program, then import the sheet again.")),
        ("device_removed", REMOVED.format(id="C2"))]


def test_another_symbol_that_took_a_device_s_name_is_not_a_device_without_values(tmp_path):
    """The program passed the other device's values on, so it knows devices."""
    path, devices = _file(tmp_path), _devices(tmp_path)
    change = _values_not_read("C1", part={"lib": "Device", "name": "C"}, instance_id="new")
    assert [code for code, _ in _refused(path, devices, change)] == [
        "unknown_symbol", "device_removed"]


def test_an_unknown_symbol_that_is_no_device_of_the_file_keeps_its_text(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)

    def change(form):
        _values_not_read("C1", ref="R1", instance_id="R1")(form)
        form["nets"] = [n for n in form["nets"] if n["endpoints"][0][0] != "C1"]
    found = _refused(path, devices, change)
    assert [code for code, _ in found] == ["unknown_symbol", "device_removed"]
    assert found[0][1].startswith("R1 is a carrier_devices:cap_cmim symbol, which is neither a die")


@pytest.mark.parametrize("change, words", [
    (lambda p: p.pop("w"), "C1 has no value for w on the sheet. Give w a value on the symbol."),
    (lambda p: p.update(w=" "),
     "C1 has no value for w on the sheet. Give w a value on the symbol."),
    (lambda p: p.update(w="7q"),
     "C1's w is '7q' on the sheet, and that is not a number. Correct it on the symbol."),
    (lambda p: p.update(w="nan"),
     "C1's w is 'nan' on the sheet, and that is not a number. Correct it on the symbol."),
    (lambda p: p.update(w="1e999"),
     "C1's w is '1e999' on the sheet, and that is not a number. Correct it on the symbol."),
    (lambda p: p.update(w="1_0"),
     "C1's w is '1_0' on the sheet, and that is not a number. Correct it on the symbol."),
    (lambda p: p.update(x="1"),
     "C1 has a value named x on the sheet, and a cap_cmim has no such value (it has w, l, m). "
     "Remove x from the symbol."),
])
def test_a_value_the_file_cannot_take_is_refused(tmp_path, change, words):
    path, devices = _file(tmp_path), _devices(tmp_path)
    assert _refused(path, devices, lambda form: change(_symbol(form, "C1")["params"])) == [
        ("device_value", words)]


@pytest.mark.parametrize("net", ["VDD", "d2d", "U1_CLK", "NEW"])
def test_a_wired_terminal_is_refused_whatever_the_net(tmp_path, net):
    path, devices = _file(tmp_path), _devices(tmp_path)

    def change(form):
        form["nets"] = [n for n in form["nets"] if n["endpoints"] != [["C1", "PLUS"]]]
        held = next((n for n in form["nets"] if n["name"] == net), None)
        if held is None:
            form["nets"].append({"name": net, "auto_named": True,
                                 "endpoints": [["C1", "PLUS"], ["C2", "MINUS"]]})
        else:
            held["endpoints"].append(["C1", "PLUS"])
    found = _refused(path, devices, change)
    assert found[0] == ("device_on_net", (
        f"Terminal PLUS of device C1 is on net {net} on the sheet. A sheet cannot wire a device "
        "yet. Remove the wire from that terminal."))
    assert {code for code, _ in found} == {"device_on_net"}


def _rail_alone(ref, pin):
    """A rail symbol on one pin and nothing else: the net has no label of its own."""
    def change(form):
        form["nets"] = [n for n in form["nets"] if n["endpoints"] != [[ref, pin]]]
        form["rails"].append({"name": "VAUX", "class": "power", "volts": "1.2"})
        form["nets"].append({"name": "VAUX", "auto_named": True, "endpoints": [[ref, pin]]})
    return change


def test_a_rail_symbol_alone_on_a_terminal_is_refused(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)
    assert _refused(path, devices, _rail_alone("C1", "PLUS")) == [("device_on_net", (
        "Terminal PLUS of device C1 is on net VAUX on the sheet. A sheet cannot wire a device "
        "yet. Remove the wire from that terminal."))]


def test_a_rail_symbol_alone_on_a_die_pin_is_that_rail(tmp_path):
    """The same as a rail net with a label: the port's other pin is still bare."""
    path, devices = _file(tmp_path), _devices(tmp_path)
    change = _rail_alone("U1", "PAD_DBG_0")

    def labelled(form):
        change(form)
        form["nets"][-1]["auto_named"] = False
    found = _refused(path, devices, change)
    assert found and found == _refused(path, devices, labelled)


def test_a_net_of_a_die_pin_and_a_device_is_refused_for_the_device_only(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)

    def change(form):
        gone = (["C1", "PLUS"], ["U1", "PAD_DBG_0"])
        form["nets"] = [n for n in form["nets"] if n["endpoints"] not in ([gone[0]], [gone[1]])]
        form["nets"].append({"name": "TAP", "auto_named": False, "endpoints": list(gone)})
    assert [code for code, _ in _refused(path, devices, change)] == ["device_on_net"]


def test_a_no_connect_flag_on_a_terminal_is_no_edit(tmp_path):
    path, devices = _file(tmp_path), _devices(tmp_path)
    form = _sheet(path, devices, lambda form: form["open"].append(["C1", "PLUS"]))
    assert _edits(path, devices, form) == ()


# A file that already wires a device.

LINE = "{f}: line {line} names terminal {t} of device C1. A sheet cannot show that yet, and " \
       "reading the sheet back would lose it. Make your change in {f} itself. To use a sheet, " \
       "first take C1.{t} out of {f}, then draw the sheet again."
WIRED = {
    "rail": ("ports: [U1.VIO]", "ports: [U1.VIO, C1.PLUS]"),
    "link": ("    - {a: U1.d2d, b: U2.d2d, net: d2d}\n",
             "    - {a: U1.d2d, b: U2.d2d, net: d2d}\n    - {a: U1.DBG, b: C1.PLUS}\n"),
    "external": ("[U1.CLK, VDD]", "[U1.CLK, VDD, C1.PLUS]"),
    "waiting": ("pins: [VIO]", "pins: [VIO, C1.PLUS]"),
    "open": ("    - U1.SPARE\n", "    - U1.SPARE\n    - C1.PLUS\n"),
    "alone": ("  open:\n", "  alone:\n    - C1.PLUS\n  open:\n"),
    "bus": ("  links:\n", "  buses:\n    - {ends: [U1, C1], ports: [PLUS]}\n  links:\n"),
}


def _wired(tmp_path, where):
    path = _file(tmp_path, WIRED[where])
    needle = "ends: [U1, C1]" if where == "bus" else "C1.PLUS"
    lines = path.read_text(encoding="utf-8").splitlines()
    return path, next(n for n, line in enumerate(lines, 1) if needle in line)


@pytest.mark.parametrize("package", [True, False], ids=["package", "no package"])
@pytest.mark.parametrize("where", WIRED)
def test_a_file_that_wires_a_device_is_refused_by_the_view_and_the_import(
        tmp_path, where, package):
    untouched = _file(tmp_path / "plain")
    devices = _devices(tmp_path)
    form = _sheet(untouched, devices)
    path, line = _wired(tmp_path, where)
    data, words = path.read_bytes(), LINE.format(f=F, line=line, t="PLUS")
    given = devices if package else None
    with pytest.raises(ClassicViewRefused) as refused:
        classic_view(path, given)
    assert (refused.value.code, str(refused.value)) == ("device_wired", words)
    with pytest.raises(EditRefused) as refused:
        _edits(path, given, form)
    assert [(f.code, f.line, f.message) for f in refused.value.findings] == [
        ("device_wired", line, words)]
    assert path.read_bytes() == data


def test_two_wired_terminals_are_two_lines_under_one_code(tmp_path):
    path = _file(tmp_path, WIRED["rail"], ("ports: [U1.VSS, U2.VSS]",
                                           "ports: [U1.VSS, U2.VSS, C1.MINUS]"))
    with pytest.raises(ClassicViewRefused) as refused:
        classic_view(path, _devices(tmp_path))
    assert refused.value.code == "device_wired"
    lines = str(refused.value).split("\n")
    assert ["PLUS" in line for line in lines] == [True, False]


def test_a_refusal_of_another_kind_has_no_code(tmp_path):
    with pytest.raises(ClassicViewRefused) as refused:
        classic_view(_file(tmp_path, ("thickness: 750}", "thickness: 0}")), _devices(tmp_path))
    assert refused.value.code is None


@pytest.mark.parametrize("edit", [WIRED["rail"], (
    "  rails:\n", "    - {a: C1.PLUS, b: C2.MINUS}\n  rails:\n")], ids=["rail", "link"])
def test_without_that_refusal_the_connection_would_go(tmp_path, monkeypatch, edit):
    """Why the import refuses the file: its edits would take the device off the
    net, and the proof that follows would find nothing wrong."""
    devices = _devices(tmp_path)
    form = _sheet(_file(tmp_path / "plain"), devices)
    path = _file(tmp_path, edit)
    for module in (classic_import, classic_writeback):
        monkeypatch.setattr(module, "wired_terminals", lambda *_: [])
    monkeypatch.setattr(lift, "refuse_unhandled_entries", lambda *_: None)
    edits = _edits(path, devices, form)
    assert b"C1.PLUS" in path.read_bytes()
    assert b"C1.PLUS" not in patch_system(path.read_bytes(), edits).text


# The stamp.

def test_the_stamp_follows_a_device_and_its_values(tmp_path):
    def digest(name, entries):
        return sheet_digest(read_source(_file(tmp_path / name, entries=entries)))
    held = digest("held", C1 + C2)
    same = {"moved": C1.replace("[500, 1600]", "[600, 1600], rotation: 90"),
            "10.0": C1.replace("w: 10", "w: 10.0"), "1e1": C1.replace("w: 10", "w: 1.0e+1"),
            "order": C1.replace("w: 10, l: 5", "l: 5, w: 10")}
    for name, entry in same.items():
        assert digest(name, entry + C2) == held, name
    assert digest("sorted", C2 + C1) == held
    other = {"value": C1.replace("w: 10", "w: 10.5"), "stated": C1.replace("l: 5", "l: 5, m: 1"),
             "kind": C1.replace("cap_cmim", "tst_tap"), "id": C1.replace("C1", "C3")}
    for name, entry in other.items():
        assert digest(name, entry + C2) != held, name
    assert digest("gone", C1) != held


def test_the_devices_are_listed_as_the_file_writes_them(tmp_path):
    assert sheet_items(read_source(_file(tmp_path)))["devices"] == [
        ["C1", "cap_cmim", {"w": "10", "l": "5"}], ["C2", "cap_cmim", {"w": "7"}]]


# Any other device, with no code of its own.

def test_a_device_with_other_names_goes_the_same_way(tmp_path):
    path = _file(tmp_path, entries="    - {id: L7, device: tst_coil, params: {Die: 3}}\n")
    devices = _devices(tmp_path, OTHER)
    form = _sheet(path, devices)
    assert _symbol(form, "L7")["params"] == {"Die": "3", "layout": "4.5"}
    assert _symbol(form, "L7")["pins"] == ["1", "TAP"]
    assert _edits(path, devices, form) == ()
    assert _rows(path, devices, _set("L7", Die="5", layout="6")) == [
        {"id": "L7", "field": "Die", "change": "changed", "from": "3", "to": "5", "unit": "count"},
        {"id": "L7", "field": "layout", "change": "changed", "from": None, "to": "6",
         "unit": "um"}]
    for change, code in ((_without("L7"), "device_removed"), (_set("L7", Die="x"), "device_value"),
                         (_set("L7", w="1"), "device_value")):
        assert [c for c, _ in _refused(path, devices, change)] == [code]


# Every other sheet still refuses the file.

@pytest.mark.parametrize("edit", [
    lambda data, path, form: table_edits(data, path=path, resolver=Resolver(),
                                         table=b"die,pin,net\n", table_name="pins.csv"),
    lambda data, path, form: schematic_edits(data, path=path, resolver=Resolver(),
                                             form=form(blank())),
    lambda data, path, form: schematic_edits(data, path=path, resolver=Resolver(),
                                             form=form(generated()), design=b"{}"),
    lambda data, path, form: board_edits(data, path=path, resolver=Resolver(),
                                         reconciliation={}),
], ids=["table", "blank sheet", "generated sheet", "board"])
def test_every_other_edit_still_refuses_a_file_with_devices(tmp_path, edit):
    """The file wires no device: what refuses it is that these read none."""
    path = _file(tmp_path)
    with pytest.raises(EditRefused) as refused:
        edit(path.read_bytes(), path, lambda form: _form(path, form))
    assert [f.code for f in refused.value.findings] == ["carrier_entries_not_handled"]
