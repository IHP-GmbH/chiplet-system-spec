# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The classic view of a project file, read back as the sheet drawn from it.

The fixture (``tests/fixtures/classic_view``) holds one case of each thing a
classic sheet draws: a two-lane port, a one-lane link, a rail on an edge and
one whose external entry waits for placement, an external die port, an open
port, a bare port and an open thickness. Its view is kept as ``view.json``,
the file a drawing tool's tests copy. Tests assert codes and keys, and the
two refusals that are the view's own by their words, which are approved.
"""
from __future__ import annotations

import json
import shutil

import pytest

from chiplet_system_description.classic_import import classic_edits
from chiplet_system_description.classic_view import ClassicViewRefused, classic_view
from chiplet_system_description.connectivity import EXT_PAD, CLASSIC, load_form
from chiplet_system_description.source.patch import EditRefused

from tests.conftest import FIXTURES_DIR
from tests.source_dies import write_die

FIXTURE = FIXTURES_DIR / "classic_view"
SHA = "0" * 64


def _copy(tmp_path):
    shutil.copytree(FIXTURE, tmp_path, dirs_exist_ok=True)
    return tmp_path / "system.chiplet"


def drawn(view):
    """The connectivity form a KiCad reader writes for the untouched sheet
    drawn from ``view``: the body, each symbol's value, and an auto-named
    one-pin net on every pin no net reaches, bare or open."""
    symbols = [dict(s, value="~" if s["part"]["name"] == EXT_PAD else s["part"]["name"])
               for s in view["body"]["symbols"]]
    used = {tuple(e) for net in view["body"]["nets"] for e in net["endpoints"]}
    loose = [{"name": f"unconnected-({ref}-Pad{pin})", "auto_named": True,
              "endpoints": [[ref, pin]]}
             for s in symbols for ref, pin in ((s["ref"], p) for p in s["pins"])
             if (ref, pin) not in used]
    return {
        "format": "chiplet_system.connectivity", "version": view["body_form"],
        "sheet": "classic", "base_sha256": None, "generator_report": None,
        "library": {"path": "classic/chiplet_dies.kicad_sym", "sha256": SHA},
        "system_library": {"path": "classic/chiplet_system.kicad_sym", "sha256": SHA},
        "front_end": {"tool": "kicad", "tool_version": "9.99", "reader": "test 1",
                      "inputs": []},
        "symbols": symbols, "nets": view["body"]["nets"] + loose,
        "rails": view["body"]["rails"], "open": view["body"]["open"], "refusals": [],
    }


def _edits(path, view, tmp_path):
    form = tmp_path / "sheet" / "connectivity.json"
    form.parent.mkdir(exist_ok=True)
    form.write_text(json.dumps(drawn(view)), encoding="utf-8")
    return classic_edits(path.read_bytes(), path=path, form=form)


def test_the_view_is_the_file_s(tmp_path):
    """The untouched sheet drawn from the view reads back as no edit."""
    path = _copy(tmp_path)
    view = classic_view(path)
    assert _edits(path, view, tmp_path) == ()
    assert load_form(tmp_path / "sheet" / "connectivity.json", CLASSIC).classic


def test_a_view_of_the_elaborated_copy_is_an_edit(tmp_path):
    """Elaboration gives the open thickness a value; a view taken from that
    copy writes it into the file."""
    path = _copy(tmp_path)
    text = path.read_text(encoding="utf-8")
    elaborated = tmp_path / "elaborated.chiplet"
    elaborated.write_text(text.replace("method: cupillar_opt1}", "method: cupillar_opt1, "
                                       "thickness: 725}"), encoding="utf-8")
    edits = _edits(path, classic_view(elaborated), tmp_path)
    assert [(e.item, e.field, e.value) for e in edits] == [("U2", "thickness", 725)]


def test_the_kept_view_is_what_classic_view_writes():
    """``view.json`` is the copy a drawing tool's tests take; it moves only
    with this function."""
    kept = json.loads((FIXTURE / "view.json").read_text(encoding="utf-8"))
    assert classic_view(FIXTURE / "system.chiplet") == kept


def test_the_fixture_dies_are_the_test_writer_s(tmp_path):
    """The fixture's die folders are :func:`write_die`'s output, so their
    bytes are reproducible."""
    write_die(tmp_path / "WIDE_TX", "WIDE_TX", (
        ("bus", "OUTPUT", "SIGNAL", "bus", 2), ("d2d", "OUTPUT", "SIGNAL", "d2d", 1),
        ("CLK", "INPUT", "SIGNAL", "CLK", 1), ("SPARE", "INPUT", "SIGNAL", "SPARE", 1),
        ("DBG", "OUTPUT", "SIGNAL", "DBG", 2), ("VDD", "INOUT", "POWER", "VDD", 1),
        ("VIO", "INOUT", "POWER", "VIO", 1), ("VSS", "INOUT", "GROUND", "VSS", 1)))
    write_die(tmp_path / "WIDE_RX", "WIDE_RX", (
        ("bus", "INPUT", "SIGNAL", "bus", 2), ("d2d", "INPUT", "SIGNAL", "d2d", 1),
        ("VDD", "INOUT", "POWER", "VDD", 1), ("VSS", "INOUT", "GROUND", "VSS", 1)))
    for die in ("WIDE_TX", "WIDE_RX"):
        for name in ("die-contract.json", "pins.json"):
            assert ((tmp_path / die / name).read_bytes()
                    == (FIXTURE / "dies" / die / name).read_bytes())


def test_the_view_has_five_keys_and_no_form_key():
    view = classic_view(FIXTURE / "system.chiplet")
    assert sorted(view) == ["bare", "body", "body_form", "stamp", "view"]
    assert sorted(view["body"]) == ["nets", "open", "rails", "symbols"]
    assert view["view"] == "classic/1" and view["body_form"] == "1.4"
    assert all(s["instance_id"] == s["ref"] for s in view["body"]["symbols"])
    assert view["bare"] == [["U1", "PAD_DBG_0"], ["U1", "PAD_DBG_1"]]   # a whole port
    assert view["stamp"].startswith("sheet-digest/1:")


def test_volts_and_thickness_are_written_as_the_system_holds_them(tmp_path):
    path = _copy(tmp_path)
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("thickness: 750}", "thickness: 750.0}")
                    .replace("volts: 1.2,", "volts: 1.20,"), encoding="utf-8")
    view = classic_view(path)
    assert view["body"]["symbols"][0]["fields"]["Thickness_um"] == "750"
    assert view["body"]["rails"][0]["volts"] == "1.2"
    assert _edits(path, view, tmp_path) == ()


@pytest.mark.parametrize("alone, words", [
    ("    - U1.DBG\n",
     "1 port: U1.DBG. A classic sheet cannot draw an alone port, so a sheet drawn from this "
     "file would lose it. Move it to open or to an external entry, or draw this file on a "
     "blank sheet, which keeps it."),
    ("    - U1.DBG\n    - U1.SPARE\n",
     "2 ports: U1.DBG, U1.SPARE. A classic sheet cannot draw an alone port, so a sheet drawn "
     "from this file would lose them. Move each one to open or to an external entry, or draw "
     "this file on a blank sheet, which keeps them."),
])
def test_an_alone_port_is_refused(tmp_path, alone, words):
    path = _copy(tmp_path)
    text = path.read_text(encoding="utf-8")
    if "SPARE" in alone:
        text = text.replace("  open:\n    - U1.SPARE\n", "")
    after = "  open:\n" if "  open:\n" in text else "  external:\n"
    path.write_text(text.replace(after, "  alone:\n" + alone + after), encoding="utf-8")
    with pytest.raises(ClassicViewRefused) as refused:
        classic_view(path)
    assert str(refused.value) == f"system.chiplet: the alone block lists {words}"


@pytest.mark.parametrize("old, new, words", [
    ("net: d2d}", "net: U1_CLK}",
     "a link's net already has that name. Give the link another net name."),
    ("{name: VIO,", "{name: U1_CLK,",
     "a rail already has that name. Rename the rail."),
])
def test_an_external_net_name_held_by_a_link_or_a_rail_is_refused(tmp_path, old, new, words):
    path = _copy(tmp_path)
    text = path.read_text(encoding="utf-8").replace(old, new)
    path.write_text(text.replace("pins: [VIO]", "pins: [U1_CLK]") if "VIO" in old else text,
                    encoding="utf-8")
    with pytest.raises(ClassicViewRefused) as refused:
        classic_view(path)
    assert str(refused.value) == (
        "system.chiplet: on a classic sheet the external entry J1 is drawn on a net named "
        f"U1_CLK, and {words}")


def test_a_bare_port_wired_on_the_sheet_is_an_edit(tmp_path):
    """The view leaves a bare port unwired; a person who wires it writes it
    into the file, so the view does not pin the file."""
    path = _copy(tmp_path)
    view = classic_view(path)
    view["body"]["nets"].append({"name": "DBG", "auto_named": False,
                                 "endpoints": [["U1", "PAD_DBG_0"], ["U1", "PAD_DBG_1"],
                                               ["J1", "1"]]})
    with pytest.raises(EditRefused):
        _edits(path, view, tmp_path)
