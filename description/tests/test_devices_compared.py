# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""compare and convert on files with carrier devices: each value, place and
connection of a device counts, and nothing of it is lost."""
from __future__ import annotations

from dataclasses import replace

import pytest

from chiplet_system_description.model import Tie
from chiplet_system_description.source import SourceError
from chiplet_system_description.source.compare import (SCOPES, compare_nets, die_links,
                                                       links_not_compared)
from chiplet_system_description.source.convert import (ConversionError, same_design,
                                                       source_from_system)
from tests.source_dies import SOURCE, write_source
from tests.test_compare_connections import BUS, LANES
from tests.test_source_convert import FOLDERS
from tests.test_source_entries_elaborated import _devices, _system
from tests.test_source_entries_placed import PLACED
from tests.test_source_plan import Resolver


def _compared(tmp_path, got, reference, scope):
    paths = (write_source(tmp_path / "got", got), write_source(tmp_path / "reference", reference))
    (tmp_path / "package").mkdir(exist_ok=True)
    return [(d.code, d.subject) for d in compare_nets(
        *paths, Resolver(), scope=scope, devices=_devices(tmp_path))]


def _named(tmp_path, text):
    (tmp_path / "package").mkdir(exist_ok=True)
    return links_not_compared(write_source(tmp_path / "named", text), devices=_devices(tmp_path))


@pytest.mark.parametrize("scope", SCOPES)
def test_a_file_with_devices_equals_itself(tmp_path, scope):
    assert _compared(tmp_path, PLACED, PLACED, scope) == []


@pytest.mark.parametrize("scope", SCOPES)
def test_a_default_written_out_is_no_difference(tmp_path, scope):
    stated = PLACED.replace("params: {w: 10.0}", "params: {w: 10, l: 6.99, m: 1}")
    assert stated != PLACED and _compared(tmp_path, stated, PLACED, scope) == []


#: What is changed, and what each scope says of it: system, connections. The
#: links scope says nothing of any: it reads no value and no place, and none of them puts
#: two die ports on devices that meet.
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
    want = {"system": system, "connections": connections, "links": []}[scope]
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


#: :data:`PLACED` with two die pads joined through X1 and C2, each on its own net.
THROUGH = PLACED.replace("    - {a: U1.CLK, b: X1.A}\n",
                         "    - {a: U1.CLK, b: X1.A}\n    - {a: X1.B, b: C2.PLUS}\n"
                         "    - {a: C2.MINUS, b: U2.STATUS}\n").replace(
    "  alone:\n    - U2.STATUS\n", "")


@pytest.mark.parametrize("at", ["got", "reference"])
def test_the_links_scope_refuses_a_link_through_devices(tmp_path, at):
    """The scope does not follow a device, so a pair exchanged behind one would pass."""
    files = {"got": PLACED, "reference": PLACED, at: THROUGH}
    said = "U1.CLK and U2.STATUS are joined through C2 and X1"
    with pytest.raises(SourceError, match=said) as no:
        _compared(tmp_path, files["got"], files["reference"], "links")
    assert no.value.path == str(tmp_path / at / "system.chiplet")
    assert [f.code for f in no.value.findings] == ["link_through_device"]


def test_a_link_through_devices_is_refused_before_the_reference_is_read(tmp_path):
    (tmp_path / "package").mkdir()
    with pytest.raises(SourceError) as refused:
        compare_nets(write_source(tmp_path / "got", THROUGH), tmp_path / "none.chiplet",
                     Resolver(), scope="links", devices=_devices(tmp_path))
    assert [f.code for f in refused.value.findings] == ["link_through_device"]


def test_the_links_of_a_file_with_devices_are_those_between_dies(tmp_path):
    (tmp_path / "package").mkdir()
    devices = _devices(tmp_path)
    assert die_links(write_source(tmp_path / "placed", PLACED), devices=devices) == {
        frozenset({f"U1.{lane}", f"U2.{lane}"}) for lane in LANES}
    with pytest.raises(SourceError, match="U1.CLK and U2.STATUS are joined through C2 and X1"):
        die_links(write_source(tmp_path / "through", THROUGH), devices=devices)


#: :data:`PLACED` without its bus, and the rows of the lanes but the first two as links.
BUSLESS = PLACED.replace("  buses:\n" + BUS, "")
OTHER_LANES = "".join(f"    - {{a: U1.{lane}, b: U2.{lane}}}\n" for lane in LANES
                      if lane not in ("d2d_f0", "d2d_f1"))


def _in_series(far_f0, far_f1):
    """:data:`PLACED` with lane d2d_f0 of U1 through X1 to ``far_f0`` of U2, and d2d_f1 through C2
    to ``far_f1``; the other lanes direct."""
    rows = (OTHER_LANES
            + f"    - {{a: U1.d2d_f0, b: X1.A}}\n    - {{a: U2.{far_f0}, b: X1.B}}\n"
            + f"    - {{a: U1.d2d_f1, b: C2.PLUS}}\n    - {{a: U2.{far_f1}, b: C2.MINUS}}\n")
    text = BUSLESS.replace("    - {a: U1.CLK, b: X1.A}\n", rows)
    text = text.replace("  alone:\n", "  alone:\n    - U1.CLK\n")
    assert text.count("X1.A") == 1 and "buses:" not in text
    return text


def test_two_lanes_exchanged_behind_series_devices_are_found(tmp_path):
    """Refused in the links scope, which cannot see it, and named in the scope its text points to."""
    straight, crossed = _in_series("d2d_f0", "d2d_f1"), _in_series("d2d_f1", "d2d_f0")
    with pytest.raises(SourceError) as refused:
        _compared(tmp_path, crossed, straight, "links")
    assert [f.message.split(" on the carrier")[0] for f in refused.value.findings] == [
        "U1.d2d_f0 and U2.d2d_f1 are joined through X1",
        "U1.d2d_f1 and U2.d2d_f0 are joined through C2"]
    assert _compared(tmp_path, straight, straight, "connections") == []
    found = _compared(tmp_path, crossed, straight, "connections")
    assert [code for code, _ in found] == ["joined_otherwise", "joined_otherwise"]


#: :data:`PLACED` with U1.CLK on X1 and U2.STATUS on C2, the other terminal of each free.
PULLED = PLACED.replace("    - {a: U1.CLK, b: X1.A}\n",
                        "    - {a: U1.CLK, b: X1.A}\n    - {a: U2.STATUS, b: C2.PLUS}\n").replace(
    "  alone:\n    - U2.STATUS\n", "")
#: :data:`PULLED` with those two free terminals on a rail of their own.
OVER_A_RAIL = PULLED.replace(
    "  rails:\n", "  rails:\n    - {name: MID, class: ground, ports: [X1.B, C2.MINUS]}\n")
#: With each of the two on a supply: one rail with die ports, one with an external pad, and two rails.
SUPPLIES = {
    "VDD": PULLED.replace("U1.VDD, U2.VDD", "U1.VDD, U2.VDD, C2.MINUS, X1.B"),
    "MID": OVER_A_RAIL.replace(
        "\nflow:\n", "\n  external:\n    profile: intm4tm2_wire_bond_v0\n    edges:\n"
        "      east: [VDD, MID, VSS]\nflow:\n"),
    "VDD and VSS": PULLED.replace("U1.VDD, U2.VDD", "U1.VDD, U2.VDD, X1.B").replace(
        "U1.VSS, U2.VSS", "U1.VSS, U2.VSS, C2.MINUS"),
}


def test_the_links_scope_follows_a_rail_that_only_devices_are_on(tmp_path):
    with pytest.raises(SourceError, match="U1.CLK and U2.STATUS are joined through C2 and X1"):
        _compared(tmp_path, OVER_A_RAIL, PLACED, "links")


@pytest.mark.parametrize("rails", SUPPLIES)
def test_the_links_scope_does_not_follow_a_supply(tmp_path, rails):
    """Two pull-ups join no two lanes. Two lanes exchanged there would look the same, so the
    ports are named."""
    assert _compared(tmp_path, SUPPLIES[rails], PLACED, "links") == []
    assert _named(tmp_path, SUPPLIES[rails]) == (
        f"Not compared: U1.CLK and U2.STATUS each reach a supply ({rails}) through a device on the "
        "carrier. If two of them are meant to be linked there, compare the whole design in the "
        "connections scope.")


def test_a_supply_that_none_of_the_named_ports_reaches_is_not_listed(tmp_path):
    """C3 is between VSS and a node that no other part is on."""
    text = SUPPLIES["VDD"].replace(
        "    - {id: C2,", "    - {id: C3, device: cap_cmim, at: [200, 1600]}\n    - {id: C2,").replace(
        "U1.VSS, U2.VSS", "U1.VSS, U2.VSS, C3.MINUS").replace(
        "  rails:\n", "  rails:\n    - {name: NODE, class: ground, ports: [C3.PLUS]}\n")
    assert "C3.MINUS" in text and "C3.PLUS" in text and "id: C3" in text
    assert "each reach a supply (VDD) through" in _named(tmp_path, text)


def _across_supplies(*ends):
    """:data:`PLACED` with four lane ends on a device each, the first two to VDD and the others
    to VSS; the other lanes direct."""
    ids = ("C3", "C4", "C5", "C6")
    rows = OTHER_LANES + "".join(f"    - {{a: {end}, b: {id}.PLUS}}\n" for id, end in zip(ids, ends))
    entries = "".join(f"    - {{id: {id}, device: cap_cmim, at: [{200 * n}, 1600]}}\n"
                      for n, id in enumerate(ids, 1))
    text = BUSLESS.replace("  links:\n", entries + "  links:\n" + rows)
    return text.replace("U1.VDD, U2.VDD", "U1.VDD, U2.VDD, C3.MINUS, C4.MINUS").replace(
        "U1.VSS, U2.VSS", "U1.VSS, U2.VSS, C5.MINUS, C6.MINUS")


@pytest.mark.parametrize("ends", [
    ("U1.d2d_f0", "U2.d2d_f1", "U1.d2d_f1", "U2.d2d_f0"),
    ("U1.d2d_f0", "U1.d2d_f1", "U2.d2d_f0", "U2.d2d_f1")], ids=["far-ends", "one-die-at-each"])
def test_lanes_exchanged_across_a_supply_are_named_as_not_compared(tmp_path, ends):
    straight = _across_supplies("U1.d2d_f0", "U2.d2d_f0", "U1.d2d_f1", "U2.d2d_f1")
    crossed = _across_supplies(*ends)
    assert _compared(tmp_path, crossed, straight, "links") == []
    found = _compared(tmp_path, crossed, straight, "connections")
    assert found and {code for code, _ in found} == {"joined_otherwise"}
    assert _named(tmp_path, crossed).startswith(
        "Not compared: U1.d2d_f0, U1.d2d_f1, U2.d2d_f0 and U2.d2d_f1 each reach a supply "
        "(VDD and VSS) through a device")


#: One port on a device to a supply: no two ports that could be meant as a link.
ONE_PULLED = PLACED.replace("U1.VDD, U2.VDD", "U1.VDD, U2.VDD, X1.B")


@pytest.mark.parametrize("text", [SOURCE, PLACED, ONE_PULLED],
                         ids=["no-device", "no-port-on-a-device", "one-port"])
def test_nothing_is_named_where_no_two_ports_reach_a_supply(tmp_path, text):
    assert _named(tmp_path, text) is None
