# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""``_metadata.taken_from``, what a reference of links was taken from, in schemas/chiplet.schema.json.

``fixtures/taken_from/`` is a real case: the design of two dies without its links
(``system.chiplet``), the Verilog that wires the dies for a simulation (``rtl/``), and
the reference of links a tool took from it (``reference.chiplet``).
"""
import copy
import hashlib

import pytest
import yaml

from test_chiplet_schema import FIXTURES, _errors, _reader_accepts, _valid

CASE = FIXTURES / "taken_from"
REFERENCE = yaml.safe_load((CASE / "reference.chiplet").read_text(encoding="utf-8"))


def test_a_reference_of_links_with_its_origin_is_valid():
    assert _errors(REFERENCE) == []
    assert _reader_accepts(REFERENCE)


def test_the_reference_differs_from_the_design_by_its_links_and_their_origin():
    design = yaml.safe_load((CASE / "system.chiplet").read_text(encoding="utf-8"))
    reference = copy.deepcopy(REFERENCE)
    del reference["_metadata"]["taken_from"], reference["system"]["links"], design["system"]["rails"]
    assert reference == design


def test_the_case_holds_the_files_its_origin_names():
    files = REFERENCE["_metadata"]["taken_from"]["files"]
    assert [row["path"] for row in files] == sorted(
        path.relative_to(CASE).as_posix() for path in (CASE / "rtl").iterdir())
    for row in files:
        assert hashlib.sha256((CASE / row["path"]).read_bytes()).hexdigest() == row["sha256"], row["path"]


def test_only_the_tool_and_the_files_are_needed():
    document = copy.deepcopy(REFERENCE)
    origin = document["_metadata"]["taken_from"]
    document["_metadata"]["taken_from"] = {"tool": origin["tool"], "files": origin["files"]}
    assert _valid(document)
    # No defines given, and a tool that is not installed.
    document["_metadata"]["taken_from"].update(defines=[], tool_version="")
    assert _valid(document)


@pytest.mark.parametrize("change,where", [
    (lambda meta: meta["taken_from"].update(date="x"), ["_metadata", "taken_from"]),
    (lambda meta: meta["taken_from"]["files"][0].update(size=1), ["_metadata", "taken_from", "files", 0]),
    (lambda meta: meta["taken_from"].pop("tool"), ["_metadata", "taken_from"]),
    (lambda meta: meta["taken_from"].pop("files"), ["_metadata", "taken_from"]),
    (lambda meta: meta["taken_from"].update(files=[]), ["_metadata", "taken_from", "files"]),
    (lambda meta: meta["taken_from"]["files"][0].pop("sha256"), ["_metadata", "taken_from", "files", 0]),
    (lambda meta: meta["taken_from"]["files"][0].update(sha256="a" * 63),
     ["_metadata", "taken_from", "files", 0, "sha256"]),
    (lambda meta: meta["taken_from"]["files"][0].update(sha256="a" * 64 + "\n"),
     ["_metadata", "taken_from", "files", 0, "sha256"]),
    (lambda meta: meta["taken_from"]["files"][0].update(path="/x/top.v"),
     ["_metadata", "taken_from", "files", 0, "path"]),
    (lambda meta: meta["taken_from"]["files"][0].update(path="../top.v"),
     ["_metadata", "taken_from", "files", 0, "path"]),
    (lambda meta: meta["taken_from"]["files"][0].pop("path"), ["_metadata", "taken_from", "files", 0]),
    (lambda meta: meta["taken_from"].update(tool=""), ["_metadata", "taken_from", "tool"]),
    (lambda meta: meta["taken_from"].update(tool_version=1), ["_metadata", "taken_from", "tool_version"]),
    (lambda meta: meta["taken_from"].update(simulator=""), ["_metadata", "taken_from", "simulator"]),
    (lambda meta: meta["taken_from"].update(top=""), ["_metadata", "taken_from", "top"]),
    (lambda meta: meta["taken_from"].update(instances={}), ["_metadata", "taken_from", "instances"]),
    (lambda meta: meta["taken_from"].update(instances={"U1": ""}), ["_metadata", "taken_from", "instances", "U1"]),
    (lambda meta: meta["taken_from"].update(defines=[1]), ["_metadata", "taken_from", "defines", 0]),
    (lambda meta: meta["taken_from"].update(defines=[""]), ["_metadata", "taken_from", "defines", 0]),
], ids=["a key in it", "a key in a file", "no tool", "no files", "an empty list of files",
        "a file without its sha256", "a sha256 one digit short", "a sha256 and a line break", "an absolute path",
        "a path out of the folder", "a file without its path", "an empty tool", "a version that is a number",
        "an empty simulator", "an empty top", "no instance", "an instance without a path", "a define that is a number",
        "an empty define"])
def test_a_wrong_origin_is_refused_where_it_is_wrong(change, where):
    document = copy.deepcopy(REFERENCE)
    change(document["_metadata"])
    assert [list(error.path) for error in _errors(document)] == [where]
