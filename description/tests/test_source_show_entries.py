# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""``show --json`` on a source with carrier device entries (format 1.6).

Outcome space, written before the code. With the technology package, exit 0:
one instance per entry after the dies, in the file's order, with the values
the file states and the device's terminals, and each terminal on a net named
beside the die ports. With no package, or one the entries do not fit, exit 1,
check's finding and no model. The package is opened only for a file with
entries that tier 0 takes, so a file with none gives the same document
whatever ``--package`` names.
"""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pytest

from chiplet_system_description.source.check import main
from chiplet_system_description.source.checked import read_checked, read_package_devices
from chiplet_system_description.source.document import Finding

from tests.source_dies import DECLARED, SOURCE, SUPPLY, write_source
from tests.test_source_macros import (DEVICES, MACROS, NO_DEVICE, NO_PACKAGE, NO_TERMINAL,
                                      PACKAGE_HELP, _package)
from tests.test_source_show import ITEMS, MODEL, UNPLACED, _items

C2 = "    - {id: C2, device: cap_cmim}\n"


def _show(path, *more):
    out = io.StringIO()
    code = main(["show", "--json", *more, str(path)], out=out)
    return code, out.getvalue()


def _document(tmp_path, text=MACROS, member=DEVICES):
    path = write_source(tmp_path, text)
    code, shown = _show(path, "--package", str(_package(tmp_path, member)))
    return code, json.loads(shown)


def _terminals(*names):
    return [{"terminal": name, "direction": None, "role": "TERMINAL"} for name in names]


def _refused(doc, path):
    """The document of a refused file: no model, and the digest of its bytes."""
    assert [doc[key] for key in MODEL] == [None] * len(MODEL)
    assert doc["source_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    return [f["message"] for f in doc["findings"] if not f["note"]]


# 1. Instances.

def test_each_entry_is_an_instance_after_the_dies_with_only_the_values_it_states(tmp_path):
    code, doc = _document(tmp_path)
    assert code == 0, doc["findings"]
    assert [i["kind"] for i in doc["instances"]] == ["die", "die"] + ["carrier_entry"] * 4
    assert doc["instances"][2:] == [
        {"id": "C1", "kind": "carrier_entry", "device": "cap_cmim", "params": {"w": 10.0},
         "ports": _terminals("PLUS", "MINUS")},
        {"id": "C2", "kind": "carrier_entry", "device": "cap_cmim", "params": {},
         "ports": _terminals("PLUS", "MINUS")},
        {"id": "X1", "kind": "carrier_entry", "device": "tst_shunt", "params": {},
         "ports": _terminals("A", "B")},
        {"id": "T1", "kind": "carrier_entry", "device": "tst_tap", "params": {},
         "ports": _terminals("A", "B", "T")}]
    assert doc["version"] == 1


def test_entries_keep_the_file_s_order_not_their_ids(tmp_path):
    text = MACROS.replace(C2, "").replace("  macros:\n", "  macros:\n" + C2)
    _, doc = _document(tmp_path, text)
    assert [i["id"] for i in doc["instances"]] == ["U1", "U2", "C2", "C1", "X1", "T1"]


def test_an_entry_s_place_is_not_in_the_document(tmp_path):
    _, doc = _document(tmp_path)
    assert all(set(i) == {"id", "kind", "device", "params", "ports"}
               for i in doc["instances"][2:])


# 2. Nets.

def test_every_terminal_the_file_names_is_on_one_net_after_the_die_ports(tmp_path):
    _, doc = _document(tmp_path)
    nets = {n["name"]: n["ports"] for n in doc["nets"]}
    assert nets["VDD"] == ["U1.VDD", "U2.VDD", "C1.PLUS", "T1.A"]
    assert nets["VSS"] == ["U1.VSS", "U2.VSS", "C1.MINUS"]
    held = [p for ports in nets.values() for p in ports if p.split(".")[0] in ("C1", "X1", "T1")]
    assert sorted(held) == ["C1.MINUS", "C1.PLUS", "T1.A", "X1.A"]


@pytest.mark.parametrize("link", ["{a: U1.CLK, b: X1.A}", "{a: X1.A, b: U1.CLK}"],
                         ids=["die-first", "terminal-first"])
def test_a_link_s_net_lists_the_die_port_first(tmp_path, link):
    _, doc = _document(tmp_path, MACROS.replace("{a: U1.CLK, b: X1.A}", link))
    (net,) = [n for n in doc["nets"] if "X1.A" in n["ports"]]
    assert net["ports"] == ["U1.CLK", "X1.A"]
    assert net["item"] == {"kind": "link", "index": 0}


# 3. Refusals.

def test_entries_and_no_package_give_check_s_finding_and_no_model(tmp_path):
    path = write_source(tmp_path, MACROS)
    code, shown = _show(path)
    assert code == 1 and _refused(json.loads(shown), path) == [NO_PACKAGE]


@pytest.mark.parametrize("change, said", [
    (("{id: C2, device: cap_cmim}", "{id: C2, device: nope}"),
     NO_DEVICE.format(id="C2", device="nope", names="cap_cmim, tst_shunt, tst_tap")),
    (("C1.MINUS]", "C1.GATE]"),
     NO_TERMINAL.format(where="rails", ref="C1.GATE", id="C1", device="cap_cmim",
                        terminal="GATE")),
], ids=["device", "terminal"])
def test_an_entry_the_package_does_not_fit_is_refused_as_check_does(tmp_path, change, said):
    code, doc = _document(tmp_path, MACROS.replace(*change))
    assert code == 1 and _refused(doc, tmp_path / "system.chiplet") == [said]


def test_a_package_that_cannot_be_read_is_one_finding(tmp_path):
    path = write_source(tmp_path, MACROS)
    code, shown = _show(path, "--package", str(tmp_path / "nowhere"))
    (said,) = _refused(json.loads(shown), path)
    assert code == 1 and said.startswith(f"--package {tmp_path / 'nowhere'}: ")


def test_a_file_tier_0_refuses_never_opens_the_package(tmp_path):
    path = write_source(tmp_path, MACROS.replace('requires_reader: "1.6"\n', ""))
    code, shown = _show(path, "--package", str(tmp_path / "nowhere"))
    (said,) = _refused(json.loads(shown), path)
    assert code == 1 and said.startswith("macros: ")


@pytest.mark.parametrize("package", [True, False], ids=["shown", "refused"])
def test_the_record_holds_the_same_bytes_as_stdout(tmp_path, package):
    path, record = write_source(tmp_path, MACROS), tmp_path / "show.json"
    more = ("--package", str(_package(tmp_path))) if package else ()
    code, shown = _show(path, "--json-out", str(record), *more)
    assert code == (0 if package else 1)
    assert record.read_text(encoding="utf-8") == shown


# 4. A file with no entry.

@pytest.mark.parametrize("text", [SOURCE, UNPLACED, ITEMS, DECLARED],
                         ids=["source", "unplaced", "items", "declared"])
def test_a_file_with_no_entry_never_opens_the_package(tmp_path, text):
    if text is ITEMS:
        path = _items(tmp_path)
    else:
        path = write_source(tmp_path, text, **({"supply": SUPPLY} if text is DECLARED else {}))
    code, _ = shown = _show(path)
    assert code == 0
    assert _show(path, "--package", str(tmp_path / "nowhere")) == shown


# 5. The devices found from the source read.

def test_the_devices_are_asked_for_once_with_the_source_that_was_read(tmp_path, monkeypatch):
    path, root, asked, reads = write_source(tmp_path, MACROS), _package(tmp_path), [], []
    real = Path.read_bytes

    def read_bytes(self):
        reads.append(self)
        return real(self)

    def find(source):
        asked.append(source)
        return read_package_devices(root)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    result = read_checked(path, find_devices=find)
    assert not result.refused
    assert len(asked) == 1 and asked[0] is result.source
    assert reads.count(path) == 1


def test_a_finder_s_finding_refuses_the_file_alone(tmp_path):
    said = Finding(0, "no package is known for this carrier")
    result = read_checked(write_source(tmp_path, MACROS), find_devices=lambda _: (None, said))
    assert [f for f in result.findings if not f.note] == [said]
    assert result.refused and result.plan is None and result.data is not None


@pytest.mark.parametrize("text, tier", [(SOURCE, 1), (MACROS, 0)], ids=["no-entry", "tier-0"])
def test_devices_nothing_reads_are_not_asked_for(tmp_path, text, tier):
    def find(_):
        raise AssertionError("asked for the devices")

    assert not read_checked(write_source(tmp_path, text), tier=tier, find_devices=find).refused


def test_the_devices_and_a_way_to_find_them_are_not_both_given(tmp_path):
    path = write_source(tmp_path, SOURCE)
    with pytest.raises(TypeError, match="not both"):
        read_checked(path, devices={}, find_devices=lambda _: ({}, None))


# 6. Help.

def test_show_s_package_option_is_check_s(capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "300")
    with pytest.raises(SystemExit):
        main(["show", "--help"])
    shown = capsys.readouterr().out
    assert PACKAGE_HELP in shown and "--package PACKAGE_ROOT" in shown
