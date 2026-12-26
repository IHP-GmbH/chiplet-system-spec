# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""compare and convert on files with carrier devices: each value, place and
connection of a device counts, and nothing of it is lost."""
from __future__ import annotations

from dataclasses import replace

import pytest

from chiplet_system_description.model import Tie
from chiplet_system_description.source import SourceError
from chiplet_system_description.source.compare import SCOPES, compare_nets
from chiplet_system_description.source.convert import (ConversionError, same_design,
                                                       source_from_system)
from tests.source_dies import SOURCE, write_source
from tests.test_source_convert import FOLDERS
from tests.test_source_entries_elaborated import _devices, _system
from tests.test_source_entries_placed import PLACED
from tests.test_source_plan import Resolver


def _compared(tmp_path, got, reference, scope):
    paths = (write_source(tmp_path / "got", got), write_source(tmp_path / "reference", reference))
    (tmp_path / "package").mkdir(exist_ok=True)
    return [(d.code, d.subject) for d in compare_nets(
        *paths, Resolver(), scope=scope, devices=_devices(tmp_path))]


@pytest.mark.parametrize("scope", SCOPES)
def test_a_file_with_devices_equals_itself(tmp_path, scope):
    assert _compared(tmp_path, PLACED, PLACED, scope) == []


@pytest.mark.parametrize("scope", SCOPES)
def test_a_default_written_out_is_no_difference(tmp_path, scope):
    stated = PLACED.replace("params: {w: 10.0}", "params: {w: 10, l: 6.99, m: 1}")
    assert stated != PLACED and _compared(tmp_path, stated, PLACED, scope) == []


#: What is changed, and what each scope says of it: system, connections.
CHANGES = {
    "value": (("params: {w: 10.0}", "params: {w: 10.5}"),
              [("component_differs", "C1")], [("device_differs", "C1")]),
    "place": (("at: [500, 1600]", "at: [500, 1601]"), [("component_differs", "C1")], []),
    "net": (("U2.VDD, C1.PLUS", "U2.VDD, C1.MINUS"), {"joined_otherwise"}, {"joined_otherwise"}),
    "link": (("b: X1.A", "b: X1.B"), {"joined_otherwise", "not_connected"},
             {"joined_otherwise", "not_connected"}),
}


@pytest.mark.parametrize("name", CHANGES)
@pytest.mark.parametrize("scope", SCOPES)
def test_one_change_to_a_device_is_reported(tmp_path, name, scope):
    (old, new), system, connections = CHANGES[name]
    changed = PLACED.replace(old, new)
    if name == "net":
        changed = changed.replace("U2.VSS, C1.MINUS", "U2.VSS, C1.PLUS")
    assert changed != PLACED
    want = system if scope == "system" else connections
    found = _compared(tmp_path, changed, PLACED, scope)
    assert ({code for code, _ in found} if isinstance(want, set) else found) == want


@pytest.mark.parametrize("scope, code", [("system", "component_differs"),
                                         ("connections", "device_differs")])
def test_a_device_one_file_lacks_is_reported(tmp_path, scope, code):
    # C2 is on no net, so no net says that it is missing.
    line = next(line for line in PLACED.splitlines(True) if "{id: C2," in line)
    without = PLACED.replace(line, "")
    assert (code, "C2") in _compared(tmp_path, without, PLACED, scope)
    assert (code, "C2") in _compared(tmp_path, PLACED, without, scope)


@pytest.mark.parametrize("scope", SCOPES)
def test_compare_asks_for_the_package(tmp_path, scope):
    with_devices = write_source(tmp_path / "with", PLACED)
    plain = write_source(tmp_path / "plain", SOURCE)
    for sides in ((with_devices, plain), (plain, with_devices)):
        with pytest.raises(SourceError) as refused:
            compare_nets(*sides, Resolver(), scope=scope)
        assert [f.code for f in refused.value.findings] == ["package_not_given"]


def test_compare_names_a_package_with_no_revision(tmp_path):
    path = write_source(tmp_path / "got", PLACED)
    (tmp_path / "package").mkdir()
    devices = _devices(tmp_path, revision=None)
    with pytest.raises(SourceError) as refused:
        compare_nets(path, path, Resolver(), devices=devices)
    assert [f.code for f in refused.value.findings] == ["package_no_revision"]


# convert

def _converted(tmp_path, system):
    text = source_from_system(system, FOLDERS, base=tmp_path)
    path = tmp_path / "converted.chiplet"
    path.write_text(text, encoding="utf-8")
    return path, text


def test_convert_writes_every_device(tmp_path):
    system = _system(tmp_path)
    path, text = _converted(tmp_path, system)
    assert same_design(system, path, Resolver(), devices=_devices(tmp_path)) is None
    assert 'requires_reader: "1.6"' in text
    for line in ("{id: C1, device: cap_cmim, params: {w: 10", "{id: X1, device: tst_shunt",
                 "a: U1.CLK, b: X1.A"):
        assert line in text


def test_a_changed_device_is_not_the_same_design(tmp_path):
    system = _system(tmp_path)
    path, text = _converted(tmp_path, system)
    path.write_text(text.replace("w: 10,", "w: 10.5,"), encoding="utf-8")
    assert "10.5" in path.read_text(encoding="utf-8")
    assert "10.5" in same_design(system, path, Resolver(), devices=_devices(tmp_path))


def test_convert_keeps_a_value_as_it_is(tmp_path):
    system = _system(tmp_path)
    first = system.devices[0]
    fine = replace(first, params={**first.params, "w": 6.9912345678})
    changed = replace(system, devices=(fine, *system.devices[1:]))
    path, _ = _converted(tmp_path, changed)
    assert same_design(changed, path, Resolver(), devices=_devices(tmp_path)) is None


def test_convert_refuses_a_device_turned_off_the_axes(tmp_path):
    system = _system(tmp_path)
    turned = replace(system.devices[0], rotation_z=45.0)
    with pytest.raises(ConversionError, match="C1.*45"):
        source_from_system(replace(system, devices=(turned, *system.devices[1:])), FOLDERS,
                           base=tmp_path)


def test_convert_refuses_a_terminal_alone_on_a_net(tmp_path):
    system = _system(tmp_path)
    alone = replace(system, ties=(*system.ties, Tie("C2_PLUS", "C2", "PLUS", net_class="signal")))
    with pytest.raises(ConversionError, match="no line for a terminal of carrier device C2"):
        source_from_system(alone, FOLDERS, base=tmp_path)
