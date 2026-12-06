# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The classic view of a project file, read back as the sheet drawn from it.

The fixture (``tests/fixtures/classic_view``) holds one case of each thing a
classic sheet draws: a two-lane port, a one-lane link, a rail on an edge and
one whose external entry waits for placement, an external die port, an open
port, a bare port of two pins and an open thickness. Its view is kept as
``view.json``, the file a drawing tool's tests copy. Tests assert codes and
keys, and the two refusals that are the view's own by their words, which are
approved.
"""
from __future__ import annotations

import json
import shutil

import pytest

from chiplet_system_description.classic_import import _stated_ports, classic_edits
from chiplet_system_description.classic_view import ClassicViewRefused, classic_view
from chiplet_system_description.connectivity import CLASSIC, load_form
from chiplet_system_description.source.document import check_text
from chiplet_system_description.source.patch import EditRefused
from chiplet_system_description.source.plan import plan

from tests.classic_forms import drawn
from tests.conftest import FIXTURES_DIR
from tests.source_dies import write_die

FIXTURE = FIXTURES_DIR / "classic_view"
WIDE_TX = (("bus", "OUTPUT", "SIGNAL", "bus", 2), ("d2d", "OUTPUT", "SIGNAL", "d2d", 1),
           ("CLK", "INPUT", "SIGNAL", "CLK", 1), ("SPARE", "INPUT", "SIGNAL", "SPARE", 1),
           ("DBG", "OUTPUT", "SIGNAL", "DBG", 2), ("VDD", "INOUT", "POWER", "VDD", 1),
           ("VIO", "INOUT", "POWER", "VIO", 1), ("VSS", "INOUT", "GROUND", "VSS", 1))
WIDE_RX = (("bus", "INPUT", "SIGNAL", "bus", 2), ("d2d", "INPUT", "SIGNAL", "d2d", 1),
           ("VDD", "INOUT", "POWER", "VDD", 1), ("VSS", "INOUT", "GROUND", "VSS", 1))


def _copy(tmp_path, *edits):
    """The fixture in ``tmp_path``, its source with each (old, new) applied."""
    shutil.copytree(FIXTURE, tmp_path, dirs_exist_ok=True)
    path = tmp_path / "system.chiplet"
    text = path.read_text(encoding="utf-8")
    for old, new in edits:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")
    return path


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
    elaborated = tmp_path / "elaborated.chiplet"
    elaborated.write_text(path.read_text(encoding="utf-8").replace(
        "method: cupillar_opt1}", "method: cupillar_opt1, thickness: 725}"), encoding="utf-8")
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
    write_die(tmp_path / "WIDE_TX", "WIDE_TX", WIDE_TX)
    write_die(tmp_path / "WIDE_RX", "WIDE_RX", WIDE_RX)
    for die in ("WIDE_TX", "WIDE_RX"):
        for name in ("die-contract.json", "pins.json"):
            assert ((tmp_path / die / name).read_bytes()
                    == (FIXTURE / "dies" / die / name).read_bytes())


def test_the_import_and_the_planner_agree_on_what_the_file_states():
    """The import keeps a port the file leaves unstated; the view draws the
    ports the planner finds unaccounted as bare. Both name the same ports."""
    path = FIXTURE / "system.chiplet"
    source, _ = check_text(path.read_text(encoding="utf-8"), path)
    topology = plan(source, unplaced=True)
    ports = {(die.id, port.name) for die in source.dies
             for port in topology.folders[die.id].ports}
    assert _stated_ports(source) & ports == set(topology.accounted) & ports
    assert ports - set(topology.accounted) == {("U1", "DBG")}


def test_the_view_has_five_keys_and_no_form_key():
    view = classic_view(FIXTURE / "system.chiplet")
    assert sorted(view) == ["bare", "body", "body_form", "stamp", "view"]
    assert sorted(view["body"]) == ["nets", "open", "rails", "symbols"]
    assert view["view"] == "classic/1" and view["body_form"] == "1.4"
    assert all(s["instance_id"] == s["ref"] for s in view["body"]["symbols"])
    assert view["bare"] == [["U1", "PAD_DBG_0"], ["U1", "PAD_DBG_1"]]   # a whole port
    assert view["stamp"].startswith("sheet-digest/1:")


def test_volts_and_thickness_are_written_as_the_system_holds_them(tmp_path):
    path = _copy(tmp_path, ("thickness: 750}", "thickness: 750.0}"),
                 ("volts: 1.2,", "volts: 1.20,"))
    view = classic_view(path)
    assert view["body"]["symbols"][0]["fields"]["Thickness_um"] == "750"
    assert view["body"]["rails"][0]["volts"] == "1.2"
    assert _edits(path, view, tmp_path) == ()


@pytest.mark.parametrize("edits, words", [
    ([("  open:\n", "  alone:\n    - U1.DBG\n  open:\n")],
     "1 port: U1.DBG. A classic sheet cannot draw an alone port, so a sheet drawn from this "
     "file would lose it. Move it to open or to an external entry, or draw this file on a "
     "blank sheet, which keeps it."),
    ([("  open:\n    - U1.SPARE\n", "  alone:\n    - U1.DBG\n    - U1.SPARE\n")],
     "2 ports: U1.DBG, U1.SPARE. A classic sheet cannot draw an alone port, so a sheet drawn "
     "from this file would lose them. Move each one to open or to an external entry, or draw "
     "this file on a blank sheet, which keeps them."),
])
def test_an_alone_port_is_refused(tmp_path, edits, words):
    with pytest.raises(ClassicViewRefused) as refused:
        classic_view(_copy(tmp_path, *edits))
    assert str(refused.value) == f"system.chiplet: the alone block lists {words}"


@pytest.mark.parametrize("edits, words", [
    ([("net: d2d}", "net: U1_CLK}")],
     "a link's net already has that name. Give the link another net name."),
    ([("{name: VIO,", "{name: U1_CLK,"), ("pins: [VIO]", "pins: [U1_CLK]")],
     "a rail already has that name. Rename the rail."),
])
def test_an_external_net_name_held_by_a_link_or_a_rail_is_refused(tmp_path, edits, words):
    with pytest.raises(ClassicViewRefused) as refused:
        classic_view(_copy(tmp_path, *edits))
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
