# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""A carrier device entry's ``at`` against the package's manufacturing grid.

Outcome space, written before the code. An ``at`` on the grid is no finding,
also at a value a float cannot hold. One off it is one tier-1 finding,
``entry_off_grid``, that names the nearest position on the grid inside the
carrier in numbers that pass when pasted. An entry outside the carrier, or on
a carrier with no size, keeps that finding alone. A package that lists devices
and states no grid is refused for a file with an entry, and for no other. The
arithmetic is on decimals, never a float remainder. A die is outside the rule.
"""
from __future__ import annotations

import io
import json

import pytest

from chiplet_system_description.source import SourceError, read_source
from chiplet_system_description.source.check import main
from chiplet_system_description.source.checked import read_checked, read_package_devices
from chiplet_system_description.source.elaborate import elaborate_provisional
from chiplet_system_description.source.patch import EditRefused
from chiplet_system_description.source.place import placement_edits
from chiplet_system_description.source.plan import plan

from tests.source_dies import SOURCE, write_source
from tests.test_source_entries_placed import PLACED, _placement
from tests.test_source_macros import DEVICES, MANIFEST, _line_of, _manifest
from tests.test_source_plan import Resolver

#: The approved texts, byte for byte.
OFF_GRID = ("macros: {id} at {x}, {y} is off the manufacturing grid ({grid} um); the nearest "
            "position on the grid is {nx}, {ny}")
OFF_GRID_INSIDE = ("macros: {id} at {x}, {y} is off the manufacturing grid ({grid} um); the nearest "
                   "position on the grid inside the carrier is {nx}, {ny}")
NO_GRID = ("--package {root}: {manifest} has carrier_devices but no manufacturing_grid_um above 0. "
           "Their positions are checked against that grid, so add it to that file")
OFF_CARRIER = ("macros: X1 at {x}, {y} is outside the carrier (0, 0 to {cw}, {ch}); move its at "
               "inside the carrier by hand in the .chiplet")


def _package(tmp_path, grid="0.005", devices=True):
    """A package root; ``grid`` is written as the manifest's JSON text, None for no key."""
    members = ['"schema_version": "1.5"', '"id": "intm4tm2"']
    members += [f'"carrier_devices": {json.dumps(DEVICES)}'] if devices else []
    members += [f'"manufacturing_grid_um": {grid}'] if grid is not None else []
    _manifest(tmp_path).write_text("{" + ", ".join(members) + "}", encoding="utf-8")
    return tmp_path / "package"


def _devices(tmp_path, grid="0.005"):
    devices, refused = read_package_devices(_package(tmp_path, grid))
    assert refused is None
    return devices


def _at(x, y):
    """:data:`PLACED` with X1 at (``x``, ``y``)."""
    return PLACED.replace("at: [1500, 1600], rotation: 90", f"at: [{x}, {y}], rotation: 90")


def _sized(x, y, width, height):
    """:func:`_at` on a carrier of another size."""
    return _at(x, y).replace("size: [2000, 3200]", f"size: [{width}, {height}]")


def _found(tmp_path, text, grid="0.005"):
    """The refusals of where the entries sit: (line, message, code)."""
    topology = plan(read_source(write_source(tmp_path, text)), unplaced=True,
                    devices=_devices(tmp_path, grid))
    return [(f.line, f.message, f.code) for f in topology.refusals]


# 1. Off the grid.

@pytest.mark.parametrize("x, y, nx, ny", [
    ("1500.001", "1600", "1500", "1600"), ("1500", "1600.004", "1500", "1600.005"),
    ("1234.567", "1600.001", "1234.565", "1600")], ids=["x", "y", "both"])
def test_an_entry_off_the_grid_is_one_finding_naming_the_nearest_position(tmp_path, x, y, nx, ny):
    text = _at(x, y)
    said = OFF_GRID.format(id="X1", x=x, y=y, grid="0.005", nx=nx, ny=ny)
    assert _found(tmp_path, text) == [(_line_of(text, "{id: X1,"), said, "entry_off_grid")]


@pytest.mark.parametrize("value", ["0.005", "0.015", "0.035", "1234.565", "1.005", "1999.995"])
def test_a_value_a_float_cannot_hold_is_on_the_grid(tmp_path, value):
    assert _found(tmp_path, _at(value, value)) == []


@pytest.mark.parametrize("grid, x, nx", [("0.005", "10.0025", "10"), ("0.01", "10.005", "10"),
                                         ("0.01", "10.006", "10.01"), ("5e-3", "10.0075", "10.005"),
                                         ("1", "10.5", "10")])
def test_halfway_takes_the_lower_position(tmp_path, grid, x, nx):
    ((_, said, _),) = _found(tmp_path, _at(x, "1600"), grid)
    shown = {"5e-3": "0.005"}.get(grid, grid)
    assert said == OFF_GRID.format(id="X1", x=x, y="1600", grid=shown, nx=nx, ny="1600")


def test_each_entry_off_the_grid_has_its_own_finding(tmp_path):
    text = _at("1500.001", "1600").replace("at: [500, 1600]", "at: [500, 1600.001]")
    assert [said.split()[1] for _, said, _ in _found(tmp_path, text)] == ["C1", "X1"]


# 2. The position named passes.

@pytest.mark.parametrize("x, y, width, height, nx, ny, inside", [
    ("1500.001", "0.001", "2000", "3200", "1500", "0", False),
    ("1999.999", "3199.998", "2000", "3200", "2000", "3200", False),
    ("2000.003", "10", "2000.004", "3200", "2000", "10", True),
    ("10", "3200.0045", "2000", "3200.0045", "10", "3200", True),
    ("0.004", "0.004", "0.004", "0.004", "0", "0", True),
    ("0.004", "0.001", "0.004", "0.004", "0", "0", True),
], ids=["lower-edge", "upper-edge", "x-past-the-last-line", "y-past-the-last-line",
        "smaller-than-a-step", "smaller-on-one-axis"])
def test_the_position_named_is_inside_the_carrier_and_passes(tmp_path, x, y, width, height, nx, ny,
                                                             inside):
    text = _sized(x, y, width, height)
    placed = [f for f in _found(tmp_path, text) if f[1].startswith("macros: X1 ")]
    said = (OFF_GRID_INSIDE if inside else OFF_GRID).format(id="X1", x=x, y=y, grid="0.005",
                                                            nx=nx, ny=ny)
    assert placed == [(_line_of(text, "{id: X1,"), said, "entry_off_grid")]
    pasted = _found(tmp_path, _sized(nx, ny, width, height))
    assert not [f for f in pasted if f[1].startswith("macros: X1 ")]


@pytest.mark.parametrize("grid", ["0.0033333333333333335", "0.005000000000000001", "0.3", "1e-7"])
@pytest.mark.parametrize("at", [("1", "1"), ("1500", "1600"), ("1234.567", "0.1")], ids="/".join)
def test_a_position_named_passes_on_a_grid_whose_multiples_no_float_holds(tmp_path, grid, at):
    """Pasted as it is named, or it was on the grid already; never a refusal of
    the very numbers a refusal named."""
    for _, said, code in _found(tmp_path, _at(*at), grid):
        if said.startswith("macros: X1 "):
            assert code == "entry_off_grid"
            named = said.rsplit(" is ", 1)[1].split(", ")
            assert tuple(named) != at
            assert not [f for f in _found(tmp_path, _at(*named), grid)
                        if f[1].startswith("macros: X1 ")]


# 3. One finding for one position.

def test_outside_the_carrier_is_the_one_finding_in_exact_numbers(tmp_path):
    said = OFF_CARRIER.format(x="2000.0005", y="0", cw="2000", ch="3200")
    text = _at("2000.0005", "0")
    assert _found(tmp_path, text) == [(_line_of(text, "{id: X1,"), said, "entry_off_carrier")]


def test_a_carrier_with_no_size_is_the_one_finding(tmp_path):
    text = _at("1500.001", "1600").replace(", size: [2000, 3200]", "")
    assert {code for _, _, code in _found(tmp_path, text)} == {"entry_carrier_unsized"}


def test_a_die_off_the_grid_is_no_finding(tmp_path):
    text = PLACED.replace("at: [1000, 2200]", "at: [1000.001, 2200]")
    assert text != PLACED and _found(tmp_path, text) == []


# 4. A package with devices and no grid.

def _check(path, *more):
    out = io.StringIO()
    code = main(["check", *more, str(path)], out=out)
    return code, out.getvalue()


NOT_A_GRID = pytest.mark.parametrize("grid", [None, "0", "-0.005", '"0.005"', "true", "null", "NaN",
                                              "Infinity", "1e999"])


@NOT_A_GRID
def test_a_package_with_no_grid_refuses_a_file_with_an_entry(tmp_path, grid):
    root = _package(tmp_path, grid)
    path = write_source(tmp_path, PLACED)
    code, out = _check(path, "--package", str(root))
    refused = [line for line in out.splitlines() if ": note: " not in line]
    assert code == 1
    assert refused == [f"{path}:0: " + NO_GRID.format(root=root, manifest=MANIFEST)]
    result = read_checked(path, find_devices=lambda _: read_package_devices(root))
    assert [f.code for f in result.findings if not f.note] == ["package_grid_missing"]


@NOT_A_GRID
def test_a_package_with_no_grid_changes_nothing_for_a_file_with_no_entry(tmp_path, grid):
    path = write_source(tmp_path, SOURCE)
    root = _package(tmp_path, grid)
    assert _check(path, "--package", str(root)) == _check(path)


def test_a_package_with_no_devices_is_not_asked_for_a_grid(tmp_path):
    root = _package(tmp_path, None, devices=False)
    code, out = _check(write_source(tmp_path, PLACED), "--package", str(root))
    assert code == 1 and "manufacturing_grid_um" not in out


def test_devices_given_as_a_plain_dict_are_a_type_error_only_with_entries(tmp_path):
    devices = dict(_devices(tmp_path))
    with pytest.raises(TypeError, match="read_package_devices"):
        plan(read_source(write_source(tmp_path, PLACED)), devices=devices)
    plan(read_source(write_source(tmp_path, SOURCE)), devices=devices)


# 5. Every reader of the plan.

def test_the_provisional_read_and_the_placement_refuse_it_with_the_same_words(tmp_path):
    path = write_source(tmp_path, _at("1500.001", "1600"))
    said = OFF_GRID.format(id="X1", x="1500.001", y="1600", grid="0.005", nx="1500", ny="1600")
    devices = _devices(tmp_path)
    with pytest.raises(SourceError) as refused:
        elaborate_provisional(path, Resolver(), devices=devices)
    assert [(f.message, f.code) for f in refused.value.findings] == [(said, "entry_off_grid")]
    with pytest.raises(EditRefused) as refused:
        placement_edits(path, _placement(path, [("U1", (1000.0, 2100.0), 0),
                                                ("U2", (1000.0, 1000.0), 180)]),
                        None, again=True, devices=devices)
    assert any(said in f.message for f in refused.value.findings)
