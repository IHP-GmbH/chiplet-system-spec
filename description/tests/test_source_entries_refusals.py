# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""What refuses a carrier device says so with one code and leaves nothing out."""
from __future__ import annotations

from dataclasses import replace

import pytest

from chiplet_system_description import SystemBuilder
from chiplet_system_description.connectivity import SchematicImportRefused
from chiplet_system_description.errors import DuplicateId, SystemSpecError
from chiplet_system_description.model import Position
from chiplet_system_description.source import SourceError, read_source, sheet_net_names
from chiplet_system_description.source.compare import compare_nets
from chiplet_system_description.source.convert import (ConversionError, same_design,
                                                       source_from_system)
from chiplet_system_description.source.edit import revision_edits, table_edits
from chiplet_system_description.source.elaborate import build
from chiplet_system_description.source.lift import Wanted, item_edits
from chiplet_system_description.source.patch import EditRefused
from chiplet_system_description.source.place import placement_edits
from chiplet_system_description.source.plan import plan
from chiplet_system_description.source.sheet_digest import sheet_items
from chiplet_system_description.source.supply import supply_pins
from chiplet_system_description.source.writer import SourceWriteError, write_revision
from tests.source_dies import SOURCE, write_source
from tests.test_source_entries_elaborated import (DESIGN_NOT_HANDLED, DEVICES, ENTRIES,
                                                  OTHER_TECHNOLOGY, _devices, _system)
from tests.test_source_entries_placed import PLACED, _placement
from tests.test_source_macros import MACROS, NOT_HANDLED
from tests.test_source_plan import Resolver

CODE = "carrier_entries_not_handled"
IDS = ", ".join(ENTRIES)


# One code for one refusal.

READERS = {
    "compare": lambda path, tmp: compare_nets(path, path, Resolver()),
    "supply pins": lambda path, tmp: supply_pins(path),
    "same design": lambda path, tmp: same_design(None, path, Resolver()),
    "table edit": lambda path, tmp: table_edits(
        path.read_bytes(), path=path, resolver=Resolver(), table=b"die,pin,net\n",
        table_name="pins.csv"),
    "lift": lambda path, tmp: item_edits(read_source(path), Wanted({}, {}, [], []), None),
}


@pytest.mark.parametrize("reader", READERS)
def test_every_reader_that_does_not_handle_entries_gives_one_code(tmp_path, reader):
    path = write_source(tmp_path, MACROS)
    with pytest.raises((SourceError, EditRefused)) as refused:
        READERS[reader](path, tmp_path)
    assert [f.code for f in refused.value.findings] == [CODE]


def test_convert_gives_the_code_with_a_system(tmp_path):
    with pytest.raises(ConversionError) as refused:
        source_from_system(_system(tmp_path), {}, base=tmp_path)
    assert refused.value.code == CODE
    assert str(refused.value) == DESIGN_NOT_HANDLED.format(command="convert", ids=IDS)


# A revision of a design with devices.

def _moved(system):
    return replace(system, devices=tuple(replace(d, position=Position(1.0, 2.0))
                                         for d in system.devices))


@pytest.mark.parametrize("change", [_moved, lambda s: replace(
    s, devices=(s.devices[0], *s.devices[2:]))], ids=["moved", "removed"])
def test_a_revision_does_not_lose_what_changed_on_a_device(tmp_path, change):
    old, devices = _system(tmp_path), _devices(tmp_path)
    source = read_source(tmp_path / "system.chiplet")
    topology, new = plan(source, devices=devices), change(old)
    for write in (lambda: write_revision(source, old, new, topology),
                  lambda: write_revision(source, old, new),
                  lambda: revision_edits(source, topology, old, new)):
        with pytest.raises(SourceWriteError) as refused:
            write()
        assert refused.value.code == CODE
        assert str(refused.value) == DESIGN_NOT_HANDLED.format(command="board revision", ids=IDS)


# The sheet's own readers.

def test_sheet_net_names_does_not_ask_for_a_package_it_cannot_take(tmp_path):
    source = read_source(write_source(tmp_path, MACROS))
    with pytest.raises(SchematicImportRefused) as refused:
        sheet_net_names(source, None)
    assert refused.value.codes == [CODE]
    assert NOT_HANDLED.format(command="sheet net names", ids=IDS) in str(refused.value)


# The package at fault, not the file.

def test_place_blames_the_package_and_keeps_its_code(tmp_path):
    path = write_source(tmp_path, PLACED)
    placement = _placement(path, [("U1", (1000.0, 2200.0), 0), ("U2", (1000.0, 1000.0), 180)])
    root = tmp_path / "package"
    with pytest.raises(EditRefused) as refused:
        placement_edits(path, placement, None, again=True,
                        devices=_devices(tmp_path, id="tst_carrier"))
    assert [(f.message, f.code) for f in refused.value.findings] == [
        (OTHER_TECHNOLOGY.format(root=root, id="tst_carrier", technology="intm4tm2"),
         "package_other_technology")]
    with pytest.raises(EditRefused) as refused:
        placement_edits(path, placement, None, again=True)
    assert [f.code for f in refused.value.findings] == ["package_not_given"]


def test_place_still_says_when_the_file_is_at_fault(tmp_path):
    path = write_source(tmp_path, PLACED)
    with pytest.raises(EditRefused) as refused:
        placement_edits(path, _placement(path, [("U1", (1000.0, 2200.0), 0),
                                                ("U2", (1000.0, 1000.0), 180)]), None, again=True,
                        devices=_devices(tmp_path, carrier_devices={
                            name: row for name, row in DEVICES.items() if name != "tst_tap"}))
    assert {f.code for f in refused.value.findings} == {"not_a_source"}


# The model.

@pytest.mark.parametrize("revision", [2, 2.1, "", True, ["2.1"]])
def test_a_package_revision_is_a_text(tmp_path, revision):
    technology = next(t for t in _system(tmp_path).technologies if t.package_revision)
    with pytest.raises(SystemSpecError) as refused:
        replace(technology, package_revision=revision)
    assert str(refused.value) == (f"technologies.{technology.id}: package_revision must be a "
                                  "non-empty text")


def test_a_used_id_names_what_was_added(tmp_path):
    system = _system(tmp_path)
    builder, device = SystemBuilder("x", system.interposer), system.devices[0]
    with pytest.raises(DuplicateId, match="^carrier device id 'interposer' collides"):
        builder.add_device(replace(device, id=system.interposer.id))
    builder.add_device(device)
    with pytest.raises(DuplicateId, match="^duplicate carrier device id 'C1'"):
        builder.add_device(device)
    with pytest.raises(DuplicateId, match="^duplicate die instance id 'C1'"):
        builder.add_die(system.instances[0].die, "C1", Position(0.0, 0.0, 0.0))


def test_an_entry_with_no_position_is_a_refusal_of_build_too(tmp_path):
    source = read_source(write_source(tmp_path, MACROS))
    with pytest.raises(SourceError) as refused:
        build(source, plan(source, devices=_devices(tmp_path)), Resolver())
    assert [f.code for f in refused.value.findings] == ["entry_unplaced"] * 2


def test_a_file_without_entries_keeps_its_sheet_items(tmp_path):
    assert set(sheet_items(read_source(write_source(tmp_path, SOURCE)))) == {
        "dies", "lanes", "rails", "alone", "open", "leaves"}
