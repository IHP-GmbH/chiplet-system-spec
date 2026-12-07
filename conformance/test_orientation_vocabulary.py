# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Executable gate for the closed components[].orientation vocabulary.

The coordinate frame contract (2.4) defines two values, ``face_up`` and
``flip_chip``; ``face_down`` is not one of them and is written ``flip_chip``.
The list has three machine-readable copies: the enum in
``schemas/chiplet.schema.json``, ``kKnownOrientations`` in the C++ reference
header and ``chiplet_format_io.KNOWN_ORIENTATIONS``. This file reads the three
and compares them (the spec's prose is not read here), then runs the Python
reader's behaviour on the face_down fixture: it loads, carries the value as
written and reports it exactly once on the warn channel, under either setting
of ``validate``.

What a green here does NOT cover: the C++ reader's behaviour, which its own test
binary owns (test_face_down_orientation_is_carried_with_one_note), and any
consumer's refusal of the die, which is the consumer's own gate and is what the
exported list is for.
"""
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "reference" / "python"))

import chiplet_format_io as cfio  # noqa: E402

FIXTURE = ROOT / "conformance" / "fixtures" / "v1_0_face_down_orientation.chiplet"
CPP_HEADER = (ROOT / "reference" / "cpp" / "include" / "chiplet_format_io"
              / "chiplet_format_io.hpp")
CHIPLET_SCHEMA = json.loads(
    (ROOT / "schemas" / "chiplet.schema.json").read_text(encoding="utf-8"))

#: The one note the reference readers give, word for word, for U1 of the fixture.
FACE_DOWN_NOTE = (
    "component U1: orientation 'face_down' is neither face_up nor flip_chip, "
    "the two values the format defines (coordinate frame contract 2.4). The "
    "value is kept as written. Write face_up or flip_chip; face_down is written "
    "flip_chip.")


def _cpp_orientations():
    text = CPP_HEADER.read_text(encoding="utf-8")
    found = re.search(
        r"std::array<const char\*,\s*(\d+)>\s*kKnownOrientations\s*=\s*\{(.*?)\};",
        text, re.DOTALL)
    assert found, f"no kKnownOrientations in {CPP_HEADER}"
    members = tuple(re.findall(r'"([^"]+)"', found.group(2)))
    assert int(found.group(1)) == len(members), "declared size drifts from contents"
    return members


def test_the_python_reference_exports_the_two_values():
    assert "KNOWN_ORIENTATIONS" in cfio.__all__
    assert cfio.KNOWN_ORIENTATIONS == ("face_up", "flip_chip")


def test_schema_cpp_and_python_hold_one_list():
    schema = tuple(
        CHIPLET_SCHEMA["definitions"]["component"]["properties"]["orientation"]["enum"])
    assert schema == cfio.KNOWN_ORIENTATIONS
    assert _cpp_orientations() == cfio.KNOWN_ORIENTATIONS


@pytest.mark.parametrize("validate", [True, False])
def test_face_down_loads_with_exactly_one_note(validate):
    notes = []
    doc = cfio.loads(FIXTURE.read_text(encoding="utf-8"), validate=validate,
                     on_warn=notes.append)
    assert notes == [FACE_DOWN_NOTE]
    by_id = {c["id"]: c for c in doc["components"]}
    assert by_id["U1"]["orientation"] == "face_down"   # carried as written


@pytest.mark.parametrize("value", ["face_up", "flip_chip", None])
def test_the_two_values_and_an_absent_one_raise_no_note(value):
    die = "  - id: D\n    type: die\n"
    if value is not None:
        die += f"    orientation: {value}\n"
    notes = []
    cfio.loads(f'format_version: "1.0"\nassembly:\n  name: a\ncomponents:\n{die}',
               on_warn=notes.append)
    assert notes == []


def test_any_other_string_gets_the_same_note():
    notes = []
    cfio.loads('format_version: "1.0"\nassembly:\n  name: a\ncomponents:\n'
               '  - id: X\n    type: interposer\n    orientation: upside_down\n',
               on_warn=notes.append)
    assert notes == [
        "component X: orientation 'upside_down' is neither face_up nor "
        "flip_chip, the two values the format defines (coordinate frame "
        "contract 2.4). The value is kept as written. Write face_up or "
        "flip_chip; face_down is written flip_chip."]


@pytest.mark.parametrize("value, shown", [("5", "5"), ("[a]", "['a']")])
def test_a_value_that_is_not_a_string_gets_the_note_too(value, shown):
    # Read as absent it would place the die face_up with no word.
    notes = []
    cfio.loads('format_version: "1.0"\nassembly:\n  name: a\ncomponents:\n'
               f'  - id: D\n    type: die\n    orientation: {value}\n',
               validate=False, on_warn=notes.append)
    assert len(notes) == 1
    assert notes[0].startswith(f"component D: orientation {shown} is neither")
