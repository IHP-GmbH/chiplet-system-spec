# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""``chiplet-system-description show --json``: the source as one document a
diagram reads, after the same tiers ``check`` runs.

Outcome space, written before the code. On a source tiers 0 and 1 take,
placed or not, exit 0 and the document: its instances in the file's order
with each die's port inventory, its nets in ``planned_nets`` order with their
ports as ``<id>.<terminal>`` references, and the file's items. On a refused
source, exit 1 and the same document with check's findings and no model. The
digest is of the bytes parsed. Nothing physical (positions, turns, methods,
thicknesses, pads, folders) is in it. A wrong command line exits 2 and prints
nothing.
"""
from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import shutil
from pathlib import Path

import pytest

from chiplet_system_description.source import read_source
from chiplet_system_description.source.check import main
from chiplet_system_description.source.elaborate import elaborate_source
from chiplet_system_description.source.plan import plan, planned_nets
from chiplet_system_description.source.show import SHOW_FORMAT, SHOW_VERSION

from tests.source_dies import DECLARED, DRIVER, ECHO, SOURCE, SUPPLY, write_die, write_source
from tests.test_source_plan import Resolver

#: The help line approved for show, byte for byte.
HELP = ("check the source file, then print its instances, nets and ports as one JSON "
        "document (chiplet_system.show)")
KEYS = {"format", "version", "file", "source_sha256", "findings", "instances", "nets",
        "rails", "buses", "links", "alone", "open"}
MODEL = ("instances", "nets", "rails", "buses", "links", "alone", "open")
#: Keys of the physical domain and of the die folders, never in the document.
PHYSICAL = {"at", "rotation", "method", "thickness", "pads", "pad", "pad_index", "folder",
            "size", "top_cell", "technology", "inventory"}
#: :data:`SOURCE` as a classic import leaves it: format 1.3, U1 not placed, no carrier size.
UNPLACED = (SOURCE.replace('format_version: "1.1"', 'format_version: "1.3"')
            .replace(", size: [2000, 3200]", "")
            .replace("at: [1000, 2200], rotation: 0, ", ""))
#: :data:`SOURCE` with two links in place of the bus's r lanes, one naming its
#: net, U1.CLK leaving by the south edge, and U2.TEST (:func:`_items`) left open.
ITEMS = (SOURCE.replace('ports: ["d2d_f[0..2]", "d2d_r[0..1]"]', 'ports: ["d2d_f[0..2]"]')
         .replace("  rails:\n", "  links:\n    - {a: U2.d2d_r0, b: U1.d2d_r0}\n"
                                "    - {a: U2.d2d_r1, b: U1.d2d_r1, net: R1}\n  rails:\n")
         .replace("    - U2.STATUS\n    - U1.CLK\n", "    - U2.STATUS\n  open:\n    - U2.TEST\n")
         .replace("\nflow:\n", "\n  external:\n    profile: intm4tm2_wire_bond_v0\n"
                               "    edges:\n      south: [U1.CLK, VDD, VSS]\nflow:\n"))


def _items(root):
    """:data:`ITEMS` over dies whose echo also has a TEST port, which it leaves open."""
    path = write_source(root, ITEMS)
    write_die(root / "dies" / "ECHO", "ECHO", (*ECHO, ("TEST", "INPUT", "SIGNAL", "TEST", 1)))
    return path


def _written(root, text):
    return _items(root) if text is ITEMS else write_source(root, text)


def _show(path, *more):
    out = io.StringIO()
    code = main(["show", "--json", *more, str(path)], out=out)
    return code, out.getvalue()


def _document(path):
    code, text = _show(path)
    return code, json.loads(text)


def _keys(value):
    """Every mapping key anywhere in ``value``."""
    if isinstance(value, dict):
        return set(value) | set().union(*map(_keys, value.values()))
    if isinstance(value, list):
        return set().union(*map(_keys, value)) if value else set()
    return set()


# 1. Form.

@pytest.mark.parametrize("text", [SOURCE, UNPLACED], ids=["placed", "unplaced"])
def test_a_source_tiers_take_gives_the_document_and_exit_0(tmp_path, text):
    path = write_source(tmp_path, text)
    code, doc = _document(path)
    assert code == 0
    assert set(doc) == KEYS
    assert (doc["format"], doc["version"], doc["file"]) == (SHOW_FORMAT, SHOW_VERSION, str(path))
    assert (SHOW_FORMAT, SHOW_VERSION) == ("chiplet_system.show", 1)
    assert all(doc[key] is not None for key in MODEL)


# 2. The digest of the bytes parsed.

def test_the_digest_is_of_the_bytes_read(tmp_path):
    path = write_source(tmp_path)
    assert _document(path)[1]["source_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_digest_and_the_model_are_of_the_one_read_never_a_second(tmp_path, monkeypatch):
    """The file is read once: a read that returns A while the path holds B
    gives A's digest and A's model."""
    path = write_source(tmp_path, ITEMS)
    read = SOURCE.encode("utf-8")
    real = Path.read_bytes

    def first_read(self):
        return read if self == path else real(self)

    monkeypatch.setattr(Path, "read_bytes", first_read)
    code, doc = _document(path)
    assert code == 0
    assert doc["source_sha256"] == hashlib.sha256(read).hexdigest()
    assert doc["links"] == [] and doc["open"] == []


# 3. Findings are check's.

@pytest.mark.parametrize("change", [
    ("die: dies/ECHO", "die: dies/NOPE"),
    ("method: cupillar_opt1, thickness: 750}\n  buses", "method: off, thickness: 750}\n  buses"),
    ("    - U1.CLK\n", ""),
], ids=["die-folder-missing", "tier-0", "port-unaccounted"])
def test_a_refused_source_gives_checks_findings_and_no_model(tmp_path, change):
    path = write_source(tmp_path, SOURCE.replace(*change))
    code, doc = _document(path)
    out = io.StringIO()
    checked = main(["check", "--json", str(path)], out=out)
    assert (code, checked) == (1, 1)
    assert json.dumps(doc["findings"]) == json.dumps(json.loads(out.getvalue())["findings"])
    assert [doc[key] for key in MODEL] == [None] * len(MODEL)
    assert doc["source_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()


def test_a_clean_source_with_notes_carries_them_beside_the_model(tmp_path):
    path = write_source(tmp_path)
    out = io.StringIO()
    main(["check", "--json", str(path)], out=out)
    code, doc = _document(path)
    assert code == 0 and doc["findings"] == json.loads(out.getvalue())["findings"] != []
    assert all(f["note"] for f in doc["findings"])


# 4. Instances.

def test_instances_are_the_dies_in_file_order_with_their_inventory_ports(tmp_path):
    path = write_source(tmp_path)
    doc = _document(path)[1]
    assert [(i["id"], i["kind"], i["die"]) for i in doc["instances"]] == [
        ("U1", "die", "dies/DRIVER"), ("U2", "die", "dies/ECHO")]
    folders = plan(read_source(path)).folders
    for instance in doc["instances"]:
        assert instance["ports"] == [
            {"terminal": p.name, "direction": p.direction, "role": p.role}
            for p in folders[instance["id"]].ports]
    assert {p["terminal"] for p in doc["instances"][0]["ports"]} == {p[0] for p in DRIVER}
    assert {p["terminal"] for p in doc["instances"][1]["ports"]} == {p[0] for p in ECHO}


@pytest.mark.parametrize("text", [SOURCE, ITEMS], ids=["source", "items"])
def test_nothing_physical_is_in_the_document(tmp_path, text):
    doc = _document(_written(tmp_path, text))[1]
    assert _keys(doc) & PHYSICAL == set()
    assert "dies/" not in json.dumps(doc["nets"]) + json.dumps(doc["instances"][0]["ports"])


# 5. Nets are ports.

@pytest.mark.parametrize("text", [SOURCE, ITEMS], ids=["source", "items"])
def test_nets_are_planned_nets_with_their_ports_once_in_instance_then_inventory_order(
        tmp_path, text):
    path = _written(tmp_path, text)
    doc = _document(path)[1]
    topology, nets = planned_nets(read_source(path), unplaced=True)
    assert [(n["name"], n["class"], n["leaves"]) for n in doc["nets"]] == [
        (n.name, n.net_class, n.origin if n.leaves else None) for n in nets]
    order = [(i["id"], p["terminal"]) for i in doc["instances"] for p in i["ports"]]
    port_of = {(die, pad): port.name for die, folder in topology.folders.items()
               for port in folder.ports for pad in port.pads}
    for net, planned in zip(doc["nets"], nets):
        want = {(die, port_of[(die, pad)]) for die, pad in planned.endpoints}
        assert net["ports"] == [f"{die}.{t}" for die, t in order if (die, t) in want]


def test_a_port_with_two_pads_on_a_net_is_one_reference(tmp_path):
    doc = _document(write_source(tmp_path))[1]
    (vdd,) = [n for n in doc["nets"] if n["name"] == "VDD"]
    assert vdd["ports"] == ["U1.VDD", "U2.VDD"]
    assert vdd["item"] == {"kind": "rail", "index": 0}


# 6. Items.

def test_items_follow_the_file_with_their_references_as_written(tmp_path):
    doc = _document(_items(tmp_path))[1]
    assert doc["rails"] == [{"name": "VDD", "class": "power", "ports": ["U1.VDD", "U2.VDD"]},
                            {"name": "VSS", "class": "ground", "ports": ["U1.VSS", "U2.VSS"]}]
    assert doc["links"] == [{"a": "U2.d2d_r0", "b": "U1.d2d_r0", "net": None},
                            {"a": "U2.d2d_r1", "b": "U1.d2d_r1", "net": "R1"}]
    assert (doc["alone"], doc["open"]) == (["U2.STATUS"], ["U2.TEST"])
    (bus,) = doc["buses"]
    assert bus == {"ends": ["U1", "U2"], "ports": ["d2d_f0", "d2d_f1", "d2d_f2"],
                   "nets": [["d2d_f0_n"], ["d2d_f1_n"], ["d2d_f2_n"]]}


def test_a_bus_port_with_two_pads_lists_its_two_lane_nets_in_its_place(tmp_path):
    """A bus's nets are one list per port, in the ports' order, each list the
    port's lane nets in lane order: a two-pad port gives two."""
    path = write_source(tmp_path, SOURCE.replace('ports: ["d2d_f[0..2]", "d2d_r[0..1]"]',
                                                 'ports: ["d2d_f[0..2]", W, "d2d_r[0..1]"]'))
    write_die(tmp_path / "dies" / "DRIVER", "DRIVER", (*DRIVER, ("W", "OUTPUT", "SIGNAL", "W", 2)))
    write_die(tmp_path / "dies" / "ECHO", "ECHO", (*ECHO, ("W", "INPUT", "SIGNAL", "W", 2)))
    code, doc = _document(path)
    assert code == 0
    (bus,) = doc["buses"]
    assert bus["ports"] == ["d2d_f0", "d2d_f1", "d2d_f2", "W", "d2d_r0", "d2d_r1"]
    assert len(bus["nets"]) == len(bus["ports"])
    assert bus["nets"][3] == ["W_n0", "W_n1"]
    assert [len(lanes) for lanes in bus["nets"]] == [1, 1, 1, 2, 1, 1]
    lanes = [n for n in doc["nets"] if n["name"] in ("W_n0", "W_n1")]
    assert [(n["ports"], n["item"]) for n in lanes] == [
        (["U1.W", "U2.W"], {"kind": "bus", "index": 0})] * 2
    # Lane j joins pad j of the port's inventory pads at both ends.
    topology, nets = planned_nets(read_source(path), unplaced=True)
    pads = {die: next(p.pads for p in folder.ports if p.name == "W")
            for die, folder in topology.folders.items()}
    by_name = {n.name: n for n in nets}
    for lane, name in enumerate(bus["nets"][3]):
        assert by_name[name].endpoints == {("U1", pads["U1"][lane]), ("U2", pads["U2"][lane])}


def test_a_rails_optional_values_appear_only_when_the_file_states_them(tmp_path):
    doc = _document(write_source(tmp_path, DECLARED, supply=SUPPLY))[1]
    assert doc["rails"][0] == {"name": "VDD", "class": "power", "ports": ["U1.VDD", "U2.VDD"],
                               "volts": 1.2}
    assert "volts" not in doc["rails"][1]


@pytest.mark.parametrize("text", [SOURCE, ITEMS], ids=["source", "items"])
def test_each_net_s_item_is_an_entry_of_its_list_or_none_for_a_net_that_only_leaves(
        tmp_path, text):
    doc = _document(_written(tmp_path, text))[1]
    lists = {"rail": "rails", "bus": "buses", "link": "links", "alone": "alone"}
    for net in doc["nets"]:
        item = net["item"]
        if item is None:
            assert net["leaves"] in ("edge", "unplaced"), net
            continue
        assert set(item) == {"kind", "index"}
        assert 0 <= item["index"] < len(doc[lists[item["kind"]]]), net
    for index, bus in enumerate(doc["buses"]):
        assert [name for lanes in bus["nets"] for name in lanes] == [
            n["name"] for n in doc["nets"] if n["item"] == {"kind": "bus", "index": index}]


def test_a_net_named_only_by_an_edge_has_no_item_and_says_it_leaves(tmp_path):
    doc = _document(_items(tmp_path))[1]
    (clk,) = [n for n in doc["nets"] if n["ports"] == ["U1.CLK"]]
    assert (clk["item"], clk["leaves"]) == (None, "edge")
    (link,) = [n for n in doc["nets"] if n["ports"] == ["U1.d2d_r0", "U2.d2d_r0"]]
    assert link["item"] == {"kind": "link", "index": 0} and link["leaves"] is None


def test_the_alone_items_nets_point_at_alone(tmp_path):
    doc = _document(write_source(tmp_path))[1]
    (clk,) = [n for n in doc["nets"] if n["ports"] == ["U1.CLK"]]
    assert clk["item"] == {"kind": "alone", "index": 1} and clk["leaves"] is None


# 7. Same bytes, same document.

def test_the_same_bytes_give_the_same_document_and_another_path_changes_only_file(tmp_path):
    path = _items(tmp_path / "a")
    first, again = _show(path), _show(path)
    assert first == again
    shutil.copytree(tmp_path / "a", tmp_path / "b")
    other = json.loads(_show(tmp_path / "b" / "system.chiplet")[1])
    mine = json.loads(first[1])
    assert other["file"] != mine["file"]
    assert {k: v for k, v in other.items() if k != "file"} == \
        {k: v for k, v in mine.items() if k != "file"}


# 8. Ids join the design.

def test_the_instance_ids_are_the_designs_component_ids(tmp_path):
    path = write_source(tmp_path)
    system, _ = elaborate_source(path, Resolver())
    assert {i["id"] for i in _document(path)[1]["instances"]} == \
        {inst.id for inst in system.instances}


# 9. Usage.

def test_show_without_json_is_a_usage_error_and_prints_no_document(tmp_path, capsys):
    path = write_source(tmp_path)
    out = io.StringIO()
    with pytest.raises(SystemExit) as info:
        main(["show", str(path)], out=out)
    assert info.value.code == 2 and out.getvalue() == "" and capsys.readouterr().out == ""


def test_a_missing_file_exits_as_check_does(tmp_path):
    missing = tmp_path / "missing.chiplet"
    code, doc = _document(missing)
    out = io.StringIO()
    assert code == main(["check", "--json", str(missing)], out=out) == 1
    assert doc["findings"] == json.loads(out.getvalue())["findings"]
    assert doc["source_sha256"] is None and [doc[k] for k in MODEL] == [None] * len(MODEL)


def test_a_file_that_is_not_utf8_has_no_digest_and_no_model(tmp_path):
    """A file the reader cannot decode is a file that cannot be read: check's
    finding, exit 1, and no digest, so no view acts on bytes the engine refused."""
    path = tmp_path / "system.chiplet"
    path.write_bytes(SOURCE.encode("utf-8").replace(b"two_die", b"two_\xffdie"))
    code, doc = _document(path)
    out = io.StringIO()
    assert code == main(["check", "--json", str(path)], out=out) == 1
    assert doc["findings"] == json.loads(out.getvalue())["findings"]
    assert doc["findings"][0]["message"].startswith("cannot be read: ")
    assert doc["source_sha256"] is None and [doc[k] for k in MODEL] == [None] * len(MODEL)


# 10. Help.

def test_show_help_carries_the_approved_line(capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "300")
    with pytest.raises(SystemExit) as info:
        main(["show", "--help"])
    assert info.value.code == 0
    assert HELP in capsys.readouterr().out


# The plan records' item is not part of their equality.

def test_two_plans_that_differ_only_in_item_compare_equal(tmp_path):
    topology = plan(read_source(write_source(tmp_path)))
    for record in (*topology.links, *topology.ties, *topology.supplies):
        assert record.item is not None
        other = dataclasses.replace(record, item=None)
        assert other == record and hash(other) == hash(record)
    _, nets = planned_nets(read_source(write_source(tmp_path / "again")))
    for net in nets:
        assert dataclasses.replace(net, item=None) == net

