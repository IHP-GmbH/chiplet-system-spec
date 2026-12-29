# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Carrier device entries elaborated into a design file (format 1.7): one
``carrier_macro`` component for each entry, its terminals on the nets the file
gives them, and the package's revision on the carrier's technology.

Whatever cannot write an entry refuses the file or the system by name; nothing
leaves one out."""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from chiplet_system_description import elaborate
from chiplet_system_description._cfio import cfio
from chiplet_system_description.connectivity import SchematicImportRefused
from chiplet_system_description.errors import DuplicateId, SystemSpecError, UnknownPin
from chiplet_system_description.interposer_reference import (EXIT_REFUSED,
                                                              InterposerReferenceRefused)
from chiplet_system_description.interposer_reference import main as reference_main
from chiplet_system_description.interposer_reference import reference_text
from chiplet_system_description.model import PlacedDevice, Position
from chiplet_system_description.revision import BoardRevisionError, revise_system
from chiplet_system_description.source import SourceError, read_source
from chiplet_system_description.source.checked import read_package_devices
from chiplet_system_description.source.elaborate import elaborate_provisional, elaborate_source
from chiplet_system_description.source.patch import EditRefused
from chiplet_system_description.source.place import placement_edits
from chiplet_system_description.source.plan import plan
from tests.source_dies import SOURCE, write_source
from tests.test_schematic_import import Case
from tests.test_source_entries_placed import ENTRY_UNPLACED, PLACED, _placement
from tests.test_source_macros import (DEVICES, MACROS, MANIFEST, NO_PACKAGE, NOT_HANDLED, PACKAGE,
                                      UNREADABLE_PACKAGE, _check, _line_of, _manifest)
from tests.test_source_plan import Resolver
from tests.test_source_show_entries import _show

#: The approved texts, byte for byte.
NO_REVISION = ("--package {root}: libs.tech/adk/technology.json states no revision. The design "
               "file records which revision its carrier devices were read from, so add revision to "
               "that file")
OTHER_TECHNOLOGY = ("--package {root}: this package describes technology {id}, and the carrier is "
                    "{technology}. Give the carrier's own package")
DESIGN_NOT_HANDLED = ("{command}: this design has carrier devices ({ids}), which {command} does "
                      "not handle yet; it refuses the design rather than leave them out")
ENTRIES = ("C1", "C2", "X1", "T1")
#: Terminals on a metal no die lands on, so the layer of a connection cannot be
#: right by chance.
SHUNT_METALS = {"A": "R1", "B": "R2"}


def _package(tmp_path, **stated):
    """A package root that states :data:`PACKAGE` and :data:`DEVICES`, less each
    key given as None and with each other one replaced."""
    manifest = {**PACKAGE, "carrier_devices": DEVICES, **stated}
    _manifest(tmp_path).write_text(
        json.dumps({key: value for key, value in manifest.items() if value is not None}),
        encoding="utf-8")
    return tmp_path / "package"


def _devices(tmp_path, **stated):
    devices, refused = read_package_devices(_package(tmp_path, **stated))
    assert refused is None
    return devices


def _system(tmp_path, text=PLACED, **stated):
    return elaborate_source(write_source(tmp_path, text), Resolver(),
                            devices=_devices(tmp_path, **stated))[0]


def _refused(tmp_path, text=PLACED, **stated):
    with pytest.raises(SourceError) as refused:
        _system(tmp_path, text, **stated)
    return [(f.line, f.message, f.code) for f in refused.value.findings]


def _connections(document):
    return [(net["name"], end["component"], end["pin"], end["layer"])
            for net in document["netlist"]["nets"] for end in net["connections"]]


# One component for each entry.

def test_each_entry_is_a_component_with_its_values_and_its_place(tmp_path):
    document = elaborate(_system(tmp_path))
    assert document["components"][-4:] == [
        {"id": "C1", "type": "carrier_macro", "device": "cap_cmim",
         "params": {"w": 10.0, "l": 6.99, "m": 1}, "anchor": "bbox_center",
         "position": {"x": 500.0, "y": 1600.0, "z": 0.0}, "rotation": {"z": 0.0}},
        {"id": "C2", "type": "carrier_macro", "device": "cap_cmim",
         "params": {"w": 6.99, "l": 6.99, "m": 1}, "anchor": "bbox_center",
         "position": {"x": 500.0, "y": 400.0, "z": 0.0}, "rotation": {"z": 0.0}},
        {"id": "X1", "type": "carrier_macro", "device": "tst_shunt",
         "params": {"l": 2.0}, "anchor": "bbox_center",
         "position": {"x": 1500.0, "y": 1600.0, "z": 0.0}, "rotation": {"z": 90.0}},
        {"id": "T1", "type": "carrier_macro", "device": "tst_tap",
         "params": {"w": 3.0}, "anchor": "bbox_center",
         "position": {"x": 1500.0, "y": 400.0, "z": 0.0}, "rotation": {"z": 0.0}}]


def test_the_design_is_format_1_7_and_states_the_package_revision_once(tmp_path):
    document = elaborate(_system(tmp_path))
    assert document["format_version"] == "1.7"
    assert list(document)[0] == "format_version"
    stated = {id: tech.get("package_revision") for id, tech in document["technologies"].items()}
    assert stated == {"intm4tm2": "2.1", "sg13g2": None}


def test_the_reader_takes_the_design_and_writes_it_back_the_same(tmp_path):
    text = cfio.dumps(elaborate(_system(tmp_path)))
    assert cfio.dumps(cfio.loads(text)) == text


# Its connections.

def test_a_connection_names_the_entry_its_terminal_and_the_terminal_s_metal(tmp_path):
    system = _system(tmp_path)
    ends = [c for c in _connections(elaborate(system)) if c[1] in ENTRIES]
    assert sorted((component, pin, layer) for _, component, pin, layer in ends) == [
        ("C1", "MINUS", "R1"), ("C1", "PLUS", "R2"), ("T1", "A", "R1"),
        ("X1", "A", SHUNT_METALS["A"])]
    assert {layer for _, _, _, layer in ends}.isdisjoint({system.routing_layer})
    nets = {(component, pin): net for net, component, pin, _ in ends}
    assert nets["C1", "PLUS"] == nets["T1", "A"] == "VDD" and nets["C1", "MINUS"] == "VSS"


def test_a_die_s_end_of_a_shared_net_keeps_its_own_layer(tmp_path):
    system = _system(tmp_path)
    linked = [c for c in _connections(elaborate(system)) if c[1] == "U1" and "CLK" in c[2]]
    assert [layer for _, _, _, layer in linked] == [system.routing_layer]
    # Every connection of the dies is the file's without its entries.
    plain = elaborate_source(write_source(tmp_path / "plain", SOURCE), Resolver())[0]
    dies = {c[1:] for c in _connections(elaborate(system)) if c[1] not in ENTRIES}
    assert dies == {c[1:] for c in _connections(elaborate(plain))}


def test_the_other_terminal_of_the_control_device_follows_the_file(tmp_path):
    document = elaborate(_system(tmp_path, PLACED.replace("b: X1.A", "b: X1.B")))
    assert [(pin, layer) for _, component, pin, layer in _connections(document)
            if component == "X1"] == [("B", SHUNT_METALS["B"])]


def test_a_rail_with_one_terminal_is_a_net_of_one_end(tmp_path):
    text = PLACED.replace("  rails:\n", "  rails:\n"
                          "    - {name: SENSE, class: power, ports: [X1.B]}\n")
    document = elaborate(_system(tmp_path, text))
    assert [c for c in _connections(document) if c[0] == "SENSE"] == [
        ("SENSE", "X1", "B", SHUNT_METALS["B"])]


# What it refuses.

def test_check_and_show_give_each_finding_s_code(tmp_path):
    """A caller tells a file that needs its package from any other refusal by the
    code, never by the words; a finding with no code says null."""
    path = write_source(tmp_path, PLACED)
    for documents in (_check(path, "--json"), _show(path)):
        status, text = documents
        assert status == 1
        refused = [f for f in json.loads(text)["findings"] if not f["note"]]
        assert [(f["message"], f["code"]) for f in refused] == [(NO_PACKAGE, "package_not_given")]
        assert list(refused[0]) == ["line", "tier", "note", "message", "code"]
    path.write_text(PLACED.replace("C2, device: cap_cmim", "C2, device: cap_cmim, spare: 1"),
                    encoding="utf-8")
    for status, text in (_check(path, "--json"), _show(path)):
        assert status == 1 and [f["code"] for f in json.loads(text)["findings"]] == [None]


def test_with_no_package_the_file_is_refused_with_the_check_s_sentence_alone(tmp_path):
    path = write_source(tmp_path, MACROS)
    with pytest.raises(SourceError) as refused:
        elaborate_source(path, Resolver())
    assert [(f.message, f.code) for f in refused.value.findings] == [
        (NO_PACKAGE, "package_not_given")]


def test_an_entry_with_no_position_is_refused(tmp_path):
    assert _refused(tmp_path, MACROS) == [
        (_line_of(MACROS, f"{{id: {i},"), ENTRY_UNPLACED.format(id=i), "entry_unplaced")
        for i in ("C2", "T1")]


def test_a_package_with_no_revision_is_refused_only_where_a_design_is_written(tmp_path):
    root = tmp_path / "package"
    assert _refused(tmp_path, revision=None) == [
        (0, NO_REVISION.format(root=root), "package_no_revision")]
    path = write_source(tmp_path, PLACED)
    assert _check(path, "--package", str(root))[0] == 0
    elaborate_provisional(path, Resolver(), devices=_devices(tmp_path, revision=None))


def _said_by_every_reader(tmp_path, said, code, **stated):
    """Check, show, place and elaborate each refuse the package with ``said``
    and nothing else: its devices are not judged against the entries."""
    path = write_source(tmp_path, PLACED)
    root = _package(tmp_path, **stated)
    status, out = _check(path, "--package", str(root))
    assert status == 1 and [row for row in out.splitlines() if ": note:" not in row] == [
        f"{path}:0: {said}"]
    status, shown = _show(path, "--package", str(root))
    assert [f["message"] for f in json.loads(shown)["findings"] if not f["note"]] == [said]
    devices = _devices(tmp_path, **stated)
    found = [plan(read_source(path), devices=devices).refusals]
    for read in (elaborate_source, elaborate_provisional):
        with pytest.raises(SourceError) as refused:
            read(path, Resolver(), devices=devices)
        found.append(refused.value.findings)
    with pytest.raises(EditRefused) as refused:
        placement_edits(path, _placement(path, [("U1", (1000.0, 2200.0), 0),
                                                ("U2", (1000.0, 1000.0), 180)]),
                        None, again=True, devices=devices)
    found.append(refused.value.findings)
    for findings in found:
        assert [(f.message, f.code) for f in findings] == [(said, code)]


def test_a_package_of_another_technology_is_refused_by_every_reader(tmp_path):
    # Its devices bear the same names with other terminals: none is reported.
    other = {"cap_cmim": {**DEVICES["cap_cmim"], "terminals": {"P": {"layer": "R1"}}}}
    said = OTHER_TECHNOLOGY.format(root=tmp_path / "package", id="tst_carrier",
                                   technology="intm4tm2")
    _said_by_every_reader(tmp_path, said, "package_other_technology", id="tst_carrier",
                          carrier_devices=other)


def test_a_package_that_names_no_technology_is_refused_by_every_reader(tmp_path):
    said = UNREADABLE_PACKAGE.format(root=tmp_path / "package", manifest=MANIFEST,
                                     reason="states no id")
    _said_by_every_reader(tmp_path, said, "package_no_technology", id=None)


def test_a_file_with_no_entry_does_not_ask_whose_package_it_is(tmp_path):
    path = write_source(tmp_path, SOURCE)
    other = _devices(tmp_path, id="tst_carrier", revision=None)
    given, plain = (elaborate_source(path, Resolver(), devices=other),
                    elaborate_source(path, Resolver()))
    assert given == plain
    assert cfio.dumps(elaborate(given[0])) == cfio.dumps(elaborate(plain[0]))
    assert elaborate(plain[0])["format_version"] == cfio.SUPPORTED_FORMAT_VERSION


def test_a_package_newer_than_the_reader_is_named_in_the_notes(tmp_path):
    path, devices = write_source(tmp_path, PLACED), _devices(tmp_path, schema_version="1.6")
    (newer,) = devices.notes
    _, extras = elaborate_source(path, Resolver(), devices=devices)
    _, provisional = elaborate_provisional(path, Resolver(), devices=devices)
    for notes in (extras.notes, provisional.notes):
        assert [newer.message in said for said in notes].count(True) == 1


def test_a_terminal_with_no_layer_refuses_the_package(tmp_path):
    bare = {**DEVICES, "tst_shunt": {**DEVICES["tst_shunt"],
                                     "terminals": {"A": {"layer": "R1"}, "B": {}}}}
    devices, refused = read_package_devices(_package(tmp_path, carrier_devices=bare))
    assert devices is None
    assert refused.message == UNREADABLE_PACKAGE.format(
        root=tmp_path / "package", manifest=MANIFEST,
        reason="has carrier_devices.tst_shunt.terminals.B with no layer")


def test_the_base_of_a_blank_sheet_is_refused_with_or_without_the_package(tmp_path):
    path = write_source(tmp_path, PLACED)
    for devices in (None, _devices(tmp_path)):
        with pytest.raises(SourceError) as refused:
            elaborate_source(path, Resolver(), sheet_base=True, devices=devices)
        assert [f.message for f in refused.value.findings] == [
            NOT_HANDLED.format(command="elaborate", ids="C1, C2, X1, T1")]


# Nothing downstream leaves a device out.

def test_board_revision_refuses_a_system_with_a_device(tmp_path):
    with pytest.raises(BoardRevisionError) as refused:
        revise_system(_system(tmp_path), placements=[], nets=[])
    assert refused.value.code == "carrier_entries_not_handled"
    assert str(refused.value) == DESIGN_NOT_HANDLED.format(command="board revision",
                                                           ids="C1, C2, X1, T1")


def test_schematic_import_refuses_a_base_with_a_device(tmp_path):
    document = elaborate(_system(tmp_path))
    pins = {die: sorted({pin for _, component, pin, _ in _connections(document)
                         if component == die}) for die in ("U1", "U2")}
    case = Case(tmp_path / "sheet", cfio.dumps(document), pins)
    with pytest.raises(SchematicImportRefused) as refused:
        case.run()
    assert refused.value.codes == ["carrier_entries_not_handled"]
    assert NOT_HANDLED.format(command="schematic import",
                              ids="C1, C2, X1, T1") in str(refused.value)


#: What each row must derive for its device to have a line, by device.
DERIVED = {"cap_cmim": ["F"], "tst_shunt": ["ohm"], "tst_tap": ["ohm", "H"]}


def _reference_devices(tmp_path, **stated):
    rows = {name: {**row, "derived": {unit: {"file": "f.py", "function": "f", "args": [],
                                              "unit": unit} for unit in DERIVED[name]}}
            for name, row in DEVICES.items()}
    return _devices(tmp_path, **{"carrier_devices": rows, **stated})


def _reference(tmp_path, document, **stated):
    return reference_text(cfio.dumps(document).encode("utf-8"), "CF_CARRIER",
                          _reference_devices(tmp_path, **stated))


def _reference_codes(tmp_path, document, **stated):
    with pytest.raises(InterposerReferenceRefused) as refused:
        _reference(tmp_path, document, **stated)
    return refused.value.codes


def _device_of(document, id):
    return next(comp for comp in document["components"] if comp["id"] == id)


def test_the_interposer_reference_has_a_line_for_each_device(tmp_path):
    document = elaborate(_system(tmp_path))
    clock = next(net for net, comp, pin, _ in _connections(document) if (comp, pin) == ("X1", "A"))
    lines = _reference(tmp_path, document).splitlines()
    assert lines[2:] == [
        "C1 VDD VSS cap_cmim w=10u l=6.99u m=1",
        "C2 C2.PLUS C2.MINUS cap_cmim w=6.99u l=6.99u m=1",
        f"R_X1 {clock} X1.B tst_shunt l=2u",
        "L_T1 VDD T1.B T1.T tst_tap w=3u",
        ".ENDS CF_CARRIER"]
    ports = lines[1].split()[2:]
    assert {"VDD", "VSS", clock} <= set(ports)
    assert not [port for port in ports if "." in port]


def test_a_net_between_devices_only_is_no_port(tmp_path):
    document = elaborate(_system(tmp_path))
    document["netlist"]["nets"].append({"name": "MID", "connections": [
        {"component": "C2", "pin": "PLUS", "layer": "R2"},
        {"component": "X1", "pin": "B", "layer": "R2"}]})
    lines = _reference(tmp_path, document).splitlines()
    assert "MID" not in lines[1].split()
    assert lines[3].startswith("C2 MID C2.MINUS ") and lines[4].split()[2] == "MID"


def test_a_free_terminal_never_takes_the_name_of_a_net(tmp_path):
    document = elaborate(_system(tmp_path))
    next(net for net in document["netlist"]["nets"] if net["name"] == "VDD")["name"] = "c2.plus"
    lines = _reference(tmp_path, document).splitlines()
    assert lines[2].startswith("C1 c2.plus VSS ")
    assert lines[3].startswith("C2 C2.PLUS_ C2.MINUS ")


def test_a_free_terminal_never_takes_the_name_of_a_port_with_no_connection(tmp_path):
    document = elaborate(_system(tmp_path))
    document["netlist"]["nets"].append({"name": "C2.PLUS", "connections": []})
    carrier = next(comp for comp in document["components"] if comp["type"] == "interposer")
    carrier.setdefault("io_pads", []).append({"id": "PAD_1", "net": "C2.PLUS"})
    lines = _reference(tmp_path, document).splitlines()
    assert "C2.PLUS" in lines[1].split()
    assert lines[3].startswith("C2 C2.PLUS_ C2.MINUS ")


def test_the_interposer_reference_needs_the_package_of_the_devices(tmp_path):
    document = elaborate(_system(tmp_path))
    raw = cfio.dumps(document).encode("utf-8")
    with pytest.raises(InterposerReferenceRefused) as refused:
        reference_text(raw, "CF_CARRIER")
    assert refused.value.codes == ["package_not_given"]
    assert "C1, C2, X1, T1" in str(refused.value)
    assert _reference_codes(tmp_path, document, revision="2.2") == ["package_other"]
    assert _reference_codes(tmp_path, document, id="other") == ["package_other"]


def test_the_interposer_reference_refuses_what_the_package_does_not_know(tmp_path):
    def changed(id, **more):
        document = elaborate(_system(tmp_path))
        _device_of(document, id).update(more)
        return _reference_codes(tmp_path, document)
    assert changed("C2", device="tst_none") == ["device_unknown"]
    assert changed("C2", params={"w": 6.99, "l": 6.99}) == ["device_not_of_package"]
    assert changed("C2", params={"w": 6.99, "l": 6.99, "m": 1, "z": 1}) == ["device_not_of_package"]
    assert changed("C1", device="tst_shunt", params={"l": 2.0}) == ["device_not_of_package"]
    # A row that derives no value has no letter.
    assert _reference_codes(tmp_path, elaborate(_system(tmp_path)),
                            carrier_devices=DEVICES) == ["device_unknown"]


def test_two_devices_never_share_a_line_name(tmp_path):
    document = elaborate(_system(tmp_path))
    clash = {**_device_of(document, "X1"), "id": "R_X1"}
    document["components"].append(clash)
    assert _reference_codes(tmp_path, document) == ["device_name"]


def test_a_device_named_by_its_letter_alone_gets_a_longer_line_name(tmp_path):
    # KLayout's SPICE reader refuses an element that is only its letter.
    document = elaborate(_system(tmp_path))
    _device_of(document, "X1")["id"] = "R"
    for net in document["netlist"]["nets"]:
        for end in net["connections"]:
            if end["component"] == "X1":
                end["component"] = "R"
    text = _reference(tmp_path, document)
    assert [line.split()[0] for line in text.splitlines() if "tst_shunt" in line] == ["R_R"]


def test_the_interposer_reference_command_reads_the_package(tmp_path, capsys):
    design, out = tmp_path / "design.chiplet", tmp_path / "reference.cir"
    design.write_text(cfio.dumps(elaborate(_system(tmp_path))), encoding="utf-8")
    _reference_devices(tmp_path)
    argv = ["--design", str(design), "--top", "CF_CARRIER", "--out", str(out)]
    assert reference_main(argv) == EXIT_REFUSED and not out.exists()
    assert "refused (package_not_given)" in capsys.readouterr().err
    assert reference_main([*argv, "--package", str(tmp_path / "nowhere")]) == EXIT_REFUSED
    assert "refused (package_unreadable)" in capsys.readouterr().err
    assert reference_main([*argv, "--package", str(tmp_path / "package")]) == 0
    assert "\nC1 VDD VSS cap_cmim " in out.read_text(encoding="ascii")


# The model.

def _device(id="C9", **more):
    return PlacedDevice(id=id, device="tst_shunt", params={"l": 2.0}, terminals=SHUNT_METALS,
                        position=Position(10.0, 10.0), **more)


@pytest.mark.parametrize("taken", ["U1", "C1", "interposer"])
def test_a_device_and_a_die_share_one_set_of_ids(tmp_path, taken):
    system = _system(tmp_path)
    taken = system.interposer.id if taken == "interposer" else taken
    with pytest.raises(DuplicateId):
        replace(system, devices=(*system.devices, _device(taken)))


def test_a_system_with_a_device_states_its_packages_revision(tmp_path):
    system = _system(tmp_path)
    bare = tuple(replace(tech, package_revision=None) for tech in system.technologies)
    with pytest.raises(SystemSpecError) as refused:
        replace(system, technologies=bare)
    assert "package_revision" in str(refused.value)
    replace(system, technologies=bare, devices=(), links=(), ties=(), supplies=())


def test_a_port_on_no_terminal_is_refused(tmp_path):
    port = _system(tmp_path).devices[2].ports[0]
    with pytest.raises(UnknownPin):
        _device(ports=(replace(port, lanes=("NO",)),))
