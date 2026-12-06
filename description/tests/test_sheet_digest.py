# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The sheet digest (:mod:`.source.sheet_digest`): the source file's sheet
fields, digested so that neither the order of items in a block nor the form
that writes them (a bus or its lanes, a range or its lines, 750 or 750.0)
moves it, while every field a sheet carries does. Each order and form case
also runs against a plant that digests the system block in file order, as the
projections do today, and goes red there."""
from __future__ import annotations

import hashlib
import inspect
import math
import json
import re
import shutil
from pathlib import Path

import pytest

from chiplet_system_description.source import sheet_digest as module
from chiplet_system_description.source.document import loads_source, read_source
from chiplet_system_description.source.scalars import KEPT_AS_WRITTEN
from chiplet_system_description.source.sheet_digest import (
    SHEET_DIGEST_VERSION, lanes, number, read_stamp, refs, sheet_digest, sheet_items)

FIXTURES = Path(__file__).parent / "fixtures" / "sheet_digest"
#: sheet-digest/1 of the reference example; a new canonical form is a new version, not a new value here.
PINNED = "sheet-digest/1:663683fdedd7756994d4a2c282ec5cf5d336d311542a5946f1088d48a3002bbf"
BASE = '''\
format_version: "1.5"
_metadata:
  finalize_required: true
  finalizer: "packaging-flow run"
assembly: {name: digest, units: um}
interposer: {adapter: intm4tm2}
system:
  carrier: {technology: intm4tm2, top_cell: CF_CARRIER, size: [2000, 3500]}
  registry: inputs/registry
  dies:
    - {id: U1, die: dies/DRIVER, at: [1000, 2500], rotation: 90, method: cupillar_opt1, thickness: 750, admission: admit/U1.json}
    - {id: U2, die: dies/ECHO, at: [1000, 1000], method: cupillar_opt1, thickness: 725.5}
  buses:
    - {ends: [U1, U2], ports: ["d2d_f[0..1]", d2d_fclk], net_suffix: _n}
  links:
    - {a: "U1.d2d_r[0..1]", b: "U2.d2d_r[0..1]", net: "d2d_r[0..1]_n"}
    - {a: U2.d2d_s, b: U1.d2d_s, net: d2d_s_n}
  rails:
    - {name: GND, class: ground, width_um: 40, ports: [U1.VSS, U2.VSS]}
    - {name: VDD, class: power, volts: 1.2, ports: [U1.VDD, U2.VDD]}
  alone:
    - "U1.spare[0..1]"
    - U2.spare0
  open:
    - U2.TEST
  external:
    profile: intm4tm2_wire_bond_v0
    edges:
      north: [U1.CLK, U1.STATUS]
      west: [VDD, GND]
  fill_keepout: {halo_um: {M4: 20}}
unplaced:
  pins: [U2.STATUS]
flow:
  packaging_flow:
    route: {tech: ihp_sg13g2_intm4tm2_rdl2}
'''


def _digest(text: str) -> str:
    return sheet_digest(loads_source(text))


def _file_order_plant(text: str) -> str:
    """Today's projection form: the system block as written, in file order."""
    system = loads_source(text).data["system"]
    return hashlib.sha256(json.dumps(system, sort_keys=True).encode()).hexdigest()


def _dies_only_plant(text: str) -> str:
    """A canonical form that drops too much: the dies alone."""
    return hashlib.sha256(json.dumps(
        sheet_items(loads_source(text))["dies"], sort_keys=True).encode()).hexdigest()


def _swap(text: str, *pairs) -> str:
    for old, new in pairs:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


def _reversed_lines(text: str, first: str, count: int) -> str:
    """``text`` with the ``count`` lines starting at the line ``first`` reversed."""
    lines = text.splitlines(keepends=True)
    at = lines.index(first + "\n")
    lines[at:at + count] = reversed(lines[at:at + count])
    return "".join(lines)


# --- D1: order -------------------------------------------------------------
REORDERED = _reversed_lines(_reversed_lines(_reversed_lines(_reversed_lines(
    BASE, "    - {id: U1, die: dies/DRIVER, at: [1000, 2500], rotation: 90, method: cupillar_opt1, "
          "thickness: 750, admission: admit/U1.json}", 2),
    '    - {a: "U1.d2d_r[0..1]", b: "U2.d2d_r[0..1]", net: "d2d_r[0..1]_n"}', 2),
    "    - {name: GND, class: ground, width_um: 40, ports: [U1.VSS, U2.VSS]}", 2),
    '    - "U1.spare[0..1]"', 2)
REORDERED = _swap(REORDERED, ("ports: [U1.VDD, U2.VDD]", "ports: [U2.VDD, U1.VDD]"),
                  ("north: [U1.CLK, U1.STATUS]", "north: [U1.STATUS, U1.CLK]"))


def test_the_order_of_items_and_of_a_rails_ports_is_not_data():
    assert REORDERED != BASE
    assert _digest(REORDERED) == _digest(BASE)


def test_the_order_case_is_red_under_a_file_order_digest():
    assert _file_order_plant(REORDERED) != _file_order_plant(BASE)


# --- D2: form --------------------------------------------------------------
BUS_AS_LINKS = _swap(
    BASE, ('  buses:\n    - {ends: [U1, U2], ports: ["d2d_f[0..1]", d2d_fclk], net_suffix: _n}\n',
           ""),
    ("  links:\n", "  links:\n"
     "    - {a: U1.d2d_f0, b: U2.d2d_f0, net: d2d_f0_n}\n"
     "    - {a: U1.d2d_f1, b: U2.d2d_f1, net: d2d_f1_n}\n"
     "    - {a: U1.d2d_fclk, b: U2.d2d_fclk, net: d2d_fclk_n}\n"))
RANGE_AS_LINES = _swap(BASE, ('    - {a: "U1.d2d_r[0..1]", b: "U2.d2d_r[0..1]", net: "d2d_r[0..1]_n"}\n',
                              "    - {a: U1.d2d_r0, b: U2.d2d_r0, net: d2d_r0_n}\n"
                              "    - {a: U1.d2d_r1, b: U2.d2d_r1, net: d2d_r1_n}\n"))
REFS_AS_LINES = _swap(BASE, ('    - "U1.spare[0..1]"\n', "    - U1.spare0\n    - U1.spare1\n"))
ENDS_SWAPPED = _swap(BASE, ("{a: U2.d2d_s, b: U1.d2d_s, net: d2d_s_n}",
                            "{a: U1.d2d_s, b: U2.d2d_s, net: d2d_s_n}"))
THICKNESS_AS_FLOAT = _swap(BASE, ("thickness: 750,", "thickness: 750.0,"))
VOLTS_LONGER = _swap(BASE, ("volts: 1.2,", "volts: 1.20,"))
OPEN_RANGE = _swap(BASE, ("    - U2.TEST\n", '    - "U2.TEST[0..1]"\n'))
OPEN_LINES = _swap(BASE, ("    - U2.TEST\n", "    - U2.TEST0\n    - U2.TEST1\n"))


def test_an_open_range_and_its_lines_are_one_form():
    assert _digest(OPEN_RANGE) == _digest(OPEN_LINES) != _digest(BASE)
    assert _file_order_plant(OPEN_RANGE) != _file_order_plant(OPEN_LINES)


FORMS = {"bus as links": BUS_AS_LINKS, "range as lines": RANGE_AS_LINES,
         "refs as lines": REFS_AS_LINES, "ends swapped": ENDS_SWAPPED,
         "750.0": THICKNESS_AS_FLOAT, "1.20": VOLTS_LONGER}


@pytest.mark.parametrize("form", sorted(FORMS))
def test_the_form_that_writes_a_field_is_not_data(form):
    assert _digest(FORMS[form]) == _digest(BASE)


@pytest.mark.parametrize("form", sorted(set(FORMS) - {"1.20"}))
def test_each_form_case_is_red_under_a_file_order_digest(form):
    # 1.20 and 1.2 load as one float, so a file-order digest cannot tell them apart either
    assert _file_order_plant(FORMS[form]) != _file_order_plant(BASE)


# --- D3: outside the sheet -------------------------------------------------
OUTSIDE = {
    "at": ("at: [1000, 1000], method", "at: [1200, 900], method"),
    "rotation": ("rotation: 90, ", "rotation: 180, "),
    "carrier size": ("size: [2000, 3500]", "size: [2400, 3500]"),
    "technology": ("technology: intm4tm2,", "technology: intm4tm2_b,"),
    "top cell": ("top_cell: CF_CARRIER", "top_cell: CF_OTHER"),
    "registry": ("registry: inputs/registry", "registry: inputs/registry2"),
    "admission": ("admission: admit/U1.json", "admission: admit/U1b.json"),
    "rail width": ("width_um: 40,", "width_um: 60,"),
    "profile": ("profile: intm4tm2_wire_bond_v0", "profile: intm4tm2_wire_bond_v1"),
    "fill keepout": ("halo_um: {M4: 20}", "halo_um: {M4: 30}"),
    "flow": ("tech: ihp_sg13g2_intm4tm2_rdl2", "tech: ihp_sg13g2_intm4tm2_rdl3"),
    "metadata": ('finalizer: "packaging-flow run"', 'finalizer: "packaging-flow run again"'),
    "interposer": ("interposer: {adapter: intm4tm2}", "interposer: {adapter: intm4tm2_b}"),
    "rail amps and current density": ("volts: 1.2,",
                                      "volts: 1.2, amps: 0.5, current_density_ma_per_um: 2,"),
    "assembly name": ("name: digest,", "name: digest2,"),
    "entry to another edge": ("north: [U1.CLK, U1.STATUS]\n      west: [VDD, GND]",
                              "north: [U1.CLK]\n      west: [VDD, GND, U1.STATUS]"),
    "entry moved in its row": ("west: [VDD, GND]", "west: [GND, VDD]"),
    "entry placed from unplaced": ("north: [U1.CLK, U1.STATUS]\n",
                                   "north: [U1.CLK, U1.STATUS, U2.STATUS]\n"),
}


def _outside(case: str) -> str:
    text = _swap(BASE, OUTSIDE[case])
    if case == "entry placed from unplaced":
        text = _swap(text, ("unplaced:\n  pins: [U2.STATUS]\n", ""))
    return text


@pytest.mark.parametrize("case", sorted(OUTSIDE))
def test_a_field_the_sheet_does_not_carry_leaves_the_digest(case):
    assert _digest(_outside(case)) == _digest(BASE)


#: Cases outside the system block, which the file-order plant does not digest either.
OUTSIDE_THE_SYSTEM_BLOCK = {"flow", "assembly name", "metadata", "interposer"}


@pytest.mark.parametrize("case", sorted(set(OUTSIDE) - OUTSIDE_THE_SYSTEM_BLOCK))
def test_each_outside_case_is_red_under_a_file_order_digest(case):
    assert _file_order_plant(_outside(case)) != _file_order_plant(BASE)


# --- D4: inside the sheet --------------------------------------------------
INSIDE = {
    "die added": ("    - {id: U2,", "    - {id: U3, die: dies/ECHO, method: cupillar_opt1}\n"
                                       "    - {id: U2,"),
    "die folder": ("die: dies/ECHO,", "die: dies/ECHO2,"),
    "die method": ("at: [1000, 1000], method: cupillar_opt1", "at: [1000, 1000], method: cupillar_opt2"),
    "die thickness": ("thickness: 725.5", "thickness: 725.6"),
    "lane net": ("net: d2d_s_n}", "net: d2d_s_m}"),
    "lane removed": ("    - {a: U2.d2d_s, b: U1.d2d_s, net: d2d_s_n}\n", ""),
    "bus lane removed": ('ports: ["d2d_f[0..1]", d2d_fclk]', 'ports: ["d2d_f[0..1]"]'),
    "bus net": ("net_suffix: _n", "net_suffix: _m"),
    "bus prefix": ("net_suffix: _n", "net_prefix: x_, net_suffix: _n"),
    "lane added": ("    - {a: U2.d2d_s,", "    - {a: U1.d2d_t, b: U2.d2d_t, net: t}\n    - {a: U2.d2d_s,"),
    "rail class": ("{name: GND, class: ground,", "{name: GND, class: power,"),
    "rail volts": ("volts: 1.2,", "volts: 1.3,"),
    "rail port": ("ports: [U1.VDD, U2.VDD]", "ports: [U1.VDD, U2.VDD, U2.VDD2]"),
    "rail name": ("{name: VDD, class: power", "{name: VCC, class: power"),
    "alone port": ("    - U2.spare0\n", "    - U2.spare0\n    - U2.spare1\n"),
    "open port": ("    - U2.TEST\n", "    - U2.TEST\n    - U2.TEST2\n"),
    "entry added": ("north: [U1.CLK, U1.STATUS]", "north: [U1.CLK, U1.STATUS, U1.RSTN]"),
    "entry removed": ("unplaced:\n  pins: [U2.STATUS]\n", ""),
}


@pytest.mark.parametrize("case", sorted(INSIDE))
def test_a_field_the_sheet_carries_moves_the_digest(case):
    text = _swap(BASE, INSIDE[case])
    if case == "rail name":
        text = _swap(text, ("west: [VDD, GND]", "west: [VCC, GND]"))
    assert _digest(text) != _digest(BASE)


#: A change under the grid for each number the system keeps as read.
UNDER_THE_GRID = {"thickness": ("thickness: 750,", "thickness: 750.0004,"),
                  "volts": ("volts: 1.2,", "volts: 1.2004,")}


@pytest.mark.parametrize("field", sorted(KEPT_AS_WRITTEN))
def test_a_number_the_system_keeps_as_read_moves_the_digest_under_the_grid(field):
    assert _digest(_swap(BASE, UNDER_THE_GRID[field])) != _digest(BASE)


@pytest.mark.parametrize("case", ["lane net", "lane removed", "bus net", "open port"])
def test_a_digest_of_the_dies_alone_misses_the_connections(case):
    assert _dies_only_plant(_swap(BASE, INSIDE[case])) == _dies_only_plant(BASE)


# --- D5: the stamp -----------------------------------------------------------
def test_the_stamp_names_its_version_and_reads_back():
    stamp = _digest(BASE)
    assert SHEET_DIGEST_VERSION == 1
    assert re.fullmatch(r"sheet-digest/1:[0-9a-f]{64}", stamp)
    assert read_stamp(stamp) == stamp.split(":", 1)[1]


@pytest.mark.parametrize("text", [
    "sheet-digest/0:" + "a" * 64, "sheet-digest/2:" + "a" * 64, "sheet-digest/1:" + "a" * 63,
    "sheet-digest/1:" + "A" * 64, " sheet-digest/1:" + "a" * 64, "sheet-digest/1:" + "a" * 64 + " ",
    "sheet-digest/1:" + "a" * 65, "sheet-digest/1" + "a" * 64, "", "row-key/1:" + "a" * 64])
def test_a_stamp_of_another_version_or_shape_reads_as_none(text):
    assert read_stamp(text) is None


# --- D6: the pinned value ------------------------------------------------------
def test_the_reference_example_digest_is_pinned():
    """A change to the canonical form turns this red: that is a version step
    (sheet-digest/2), never an edit of this value."""
    for line in (FIXTURES / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split()
        assert hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest() == digest, name
    source = read_source(FIXTURES / "two_die_echo_shifted_gf180.chiplet")
    assert sheet_digest(source) == PINNED


# --- D7: no host or time ------------------------------------------------------
def test_the_digest_holds_no_path_or_time(tmp_path):
    name = "two_die_echo_shifted_gf180.chiplet"
    for folder in ("a", "b/c"):
        (tmp_path / folder).mkdir(parents=True)
        shutil.copy(FIXTURES / name, tmp_path / folder / "system.chiplet")
    one, two = (sheet_digest(read_source(tmp_path / f / "system.chiplet")) for f in ("a", "b/c"))
    assert one == two == sheet_digest(read_source(FIXTURES / name))


# --- D10: the identity rule per consumer ------------------------------------
def test_a_lanes_ends_are_unordered_for_the_digest_and_ordered_for_the_keys():
    base, swapped = loads_source(BASE), loads_source(ENDS_SWAPPED)
    assert lanes(base, ends="unordered") == lanes(swapped, ends="unordered")
    assert lanes(base, ends="ordered") != lanes(swapped, ends="ordered")
    for form in (BUS_AS_LINKS, RANGE_AS_LINES):
        for ends in ("unordered", "ordered"):
            assert lanes(loads_source(form), ends=ends) == lanes(base, ends=ends)


def test_no_identity_rule_is_a_default():
    with pytest.raises(TypeError):
        lanes(loads_source(BASE))
    with pytest.raises(ValueError):
        lanes(loads_source(BASE), ends="sorted")


# --- D11: one module ----------------------------------------------------------
def test_the_module_exports_the_canonicalizers_and_the_digest():
    assert sorted(module.__all__) == ["SHEET_DIGEST_VERSION", "lanes", "number", "read_stamp",
                                      "refs", "sheet_digest", "sheet_items"]


def test_sheet_items_canonicalizes_only_through_the_modules_canonicalizers():
    body = inspect.getsource(sheet_items)
    assert "sorted(" not in body and "expand(" not in body
    for name in ("lanes", "refs", "number"):
        assert f"{name}(" in body


def test_refs_and_number_give_one_form():
    assert refs(loads_source(BASE).alone) == refs(loads_source(REFS_AS_LINES).alone) == [
        "U1.spare0", "U1.spare1", "U2.spare0"]
    assert number(750) == number(750.0) == "750"
    assert number(750.0004) == "750.0004" and number(1.2004) == "1.2004"
    assert number(725.5) == "725.5" and number(1.2) == "1.2"
    assert number(None) is None


def test_a_large_number_is_written_exactly():
    assert number(1e30) == "1" + "0" * 30
    assert number(1e30) != number(math.nextafter(1e30, math.inf))


def test_a_callers_decimal_context_does_not_move_a_number():
    import decimal
    with decimal.localcontext(decimal.Context(prec=5, rounding=decimal.ROUND_UP)):
        assert number(750.123) == "750.123" and number(750.0001) == "750.0001"
        assert number(123456.789) == "123456.789"


def test_a_string_outside_ascii_digests():
    text = _swap(BASE, ("net: d2d_s_n}", 'net: "d2d_s_\\ud800"}'))
    assert re.fullmatch(r"sheet-digest/1:[0-9a-f]{64}", _digest(text))
    assert _digest(text) != _digest(BASE)


# --- a link with no net ----------------------------------------------------------
NETLESS = _swap(BASE, ("    - {a: U2.d2d_s, b: U1.d2d_s, net: d2d_s_n}\n",
                       "    - {a: U2.d2d_s, b: U1.d2d_s, net: d2d_s_n}\n"
                       "    - {a: U1.d2d_t, b: U2.d2d_t}\n"))


def test_a_default_net_written_out_is_the_same_lane():
    written = _swap(NETLESS, ("{a: U1.d2d_t, b: U2.d2d_t}", "{a: U1.d2d_t, b: U2.d2d_t, net: U1_d2d_t}"))
    assert _digest(written) == _digest(NETLESS)


def test_swapping_the_ends_of_a_netless_link_renames_its_net():
    swapped = _swap(NETLESS, ("{a: U1.d2d_t, b: U2.d2d_t}", "{a: U2.d2d_t, b: U1.d2d_t}"))
    assert _digest(swapped) != _digest(NETLESS)
    assert [l for l in lanes(loads_source(swapped), ends="unordered") if "U1.d2d_t" in l] == [
        ["U1.d2d_t", "U2.d2d_t", "U2_d2d_t"]]
