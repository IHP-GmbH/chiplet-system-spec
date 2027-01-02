# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The net names the interposer's LVS cannot hold, in a source with a device on a net."""
from __future__ import annotations

import pytest

from chiplet_system_description.source import read_source
from chiplet_system_description.source.checked import read_package_devices
from chiplet_system_description.source.plan import plan

from tests.source_dies import write_source
from tests.test_source_macros import _package
from tests.test_supply_paths import DEVICES, _source

COMMA = ("net 'BUS,0' has a comma in its name, which the interposer's LVS reads as two names on "
         "one net. A design with a device on a net has to pass that check, so take the comma out")
TAIL = ("net 'N$1' ends in $1, which the interposer's LVS leaves out of a name. A design with a "
        "device on a net has to pass that check, so give the net a name with another end")
CASE = ("net 'mid' and net 'MID' on line {line} differ only in upper and lower case, and the "
        "interposer's LVS reads them as one net. A design with a device on a net has to pass that "
        "check, so give one of them another name")
CODES = {"net_name_comma", "net_name_dollar_number", "net_names_differ_in_case"}
CAPS = {"C1": "cap", "C2": "cap"}


def _named(tmp_path, first, second="OTHER"):
    """The findings on names of a source whose two capacitors sit between two nets."""
    links = [(f"'{first}'", "C1.PLUS", "C2.PLUS"), (f"'{second}'", "C1.MINUS", "C2.MINUS")]
    path = write_source(tmp_path, _source(CAPS, {}, links=links))
    package, refused = read_package_devices(_package(tmp_path, DEVICES))
    assert refused is None, refused
    found = plan(read_source(path), unplaced=True, devices=package).findings
    return [(f.code, f.note, f.line, f.message) for f in found if f.code in CODES], path


def _line(path, needle):
    [line] = [n for n, text in enumerate(path.read_text().splitlines(), 1) if needle in text]
    return line


@pytest.mark.parametrize("name, code, message", [
    ("BUS,0", "net_name_comma", COMMA), ("N$1", "net_name_dollar_number", TAIL)])
def test_a_name_the_lvs_does_not_keep_is_refused_on_its_line(tmp_path, name, code, message):
    found, path = _named(tmp_path, name)
    assert found == [(code, False, _line(path, name), message)]


def test_two_names_that_differ_only_in_case_are_refused(tmp_path):
    found, path = _named(tmp_path, "MID", "mid")
    assert found == [("net_names_differ_in_case", False, _line(path, "net: 'mid'"),
                      CASE.format(line=_line(path, "net: 'MID'")))]


@pytest.mark.parametrize("name", ["U1_IO[0].pad", "a/b", "x-y", "clk<3>", "N$1x", "N$", "$1N"])
def test_a_name_the_lvs_keeps_passes(tmp_path, name):
    assert _named(tmp_path, name)[0] == []


def test_a_name_with_two_faults_is_said_once_for_each(tmp_path):
    assert [code for code, *_ in _named(tmp_path, "A,B$2")[0]] == [
        "net_name_comma", "net_name_dollar_number"]


@pytest.mark.parametrize("links, codes", [
    ([("MID", "C1.PLUS", "C2.PLUS")], ["net_name_comma"]), ([], [])],
    ids=["a-device-on-a-net", "devices-on-no-net"])
def test_only_a_design_with_a_device_on_a_net_is_held_to_it(tmp_path, links, codes):
    """A rail's name counts as a link's does. Without a wired device nothing
    changes for a file: such names were taken before."""
    text = _source(CAPS, {}, links=links).replace("name: VDD,", "name: 'VDD,0',")
    path = write_source(tmp_path, text)
    package, _ = read_package_devices(_package(tmp_path, DEVICES))
    found = plan(read_source(path), unplaced=True, devices=package).findings
    assert [f.code for f in found if f.code in CODES] == codes


def test_a_bus_is_said_once_for_all_its_nets(tmp_path):
    text = _source(CAPS, {}, links=[("MID", "C1.PLUS", "C2.PLUS")])
    path = write_source(tmp_path, text.replace("net_suffix: _n", "net_suffix: ',n'"))
    package, _ = read_package_devices(_package(tmp_path, DEVICES))
    topology = plan(read_source(path), unplaced=True, devices=package)
    assert sum("," in net for link in topology.links for net in link.lane_nets()) > 1
    [found] = [f for f in topology.findings if f.code in CODES]
    assert (found.code, found.line) == ("net_name_comma", _line(path, "net_suffix"))
