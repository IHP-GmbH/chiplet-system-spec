# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""``patch_system`` on a carrier device entry (format 1.6): a number written
into one of its ``params``, and nothing else of it. Its id, device, position
and rotation are other writers' (C12: no writer writes both an entry's
parameters and its position), so they are refused."""
from __future__ import annotations

from decimal import Decimal

import pytest

from chiplet_system_description.source import check_text
from chiplet_system_description.source.patch import Replace, patch_system
from tests.source_dies import SOURCE
from tests.test_source_macros import MACROS


def _patched(text: str, *edits):
    """The patched text, the patch, and each entry's params as the reader
    reads them from it."""
    patch = patch_system(text.encode(), edits)
    source, findings = check_text(patch.text.decode())
    assert findings == [], findings
    return patch.text.decode(), patch, {m.id: dict(m.params) for m in source.macros}


def _w(entry, value):
    return Replace("macros", entry, "params.w", value)


def _one_line(before: str, after: str):
    changed = [(a, b) for a, b in zip(before.splitlines(), after.splitlines()) if a != b]
    assert len(before.splitlines()) == len(after.splitlines()) and len(changed) == 1
    return changed[0]


@pytest.mark.parametrize("value, written", [(12.5, "12.5"), (12, "12"), (Decimal("12.50"), "12.5"),
                                            (-0.25, "-0.25"), (1e-7, "0.0000001")])
def test_a_value_the_entry_states_is_replaced_in_place(value, written):
    text, patch, params = _patched(MACROS, _w("C1", value))
    assert _one_line(MACROS, text)[1].endswith(f"params: {{w: {written}}}, at: [500, 1600]}}")
    assert params["C1"] == {"w": float(value)}
    (change,) = patch.changes
    assert (change.block, change.item, change.field, change.old, change.new) == (
        "macros", "C1", "params.w", "10.0", written)


def test_a_value_the_entry_leaves_to_the_default_is_added():
    text, _, params = _patched(MACROS, _w("C2", 8.0), Replace("macros", "C2", "params.l", 7.5))
    assert "- {id: C2, device: cap_cmim, params: {w: 8, l: 7.5}}" in text
    assert params["C2"] == {"w": 8.0, "l": 7.5}


def test_a_second_value_joins_the_ones_the_entry_states():
    text, _, params = _patched(MACROS, Replace("macros", "C1", "params.l", 7.5))
    assert "params: {w: 10.0, l: 7.5}, at: [500, 1600]" in text
    assert params["C1"] == {"w": 10.0, "l": 7.5}


@pytest.mark.parametrize("written, comment", [("{w: 10.0,}", ""), ("{ w: 10.0 }", ""),
                                              ("{w: 10.0}", "  # the plate")])
def test_a_value_joins_whatever_the_flow_mapping_s_spacing(written, comment):
    text = MACROS.replace("params: {w: 10.0}, at: [500, 1600]}",
                          f"params: {written}, at: [500, 1600]}}{comment}")
    assert written in text
    _, _, read = _patched(text, Replace("macros", "C1", "params.l", 7.5))
    assert read["C1"] == {"w": 10.0, "l": 7.5}


def test_one_value_replaced_and_another_added_in_one_patch():
    text, _, params = _patched(MACROS, _w("C1", 12.0), Replace("macros", "C1", "params.l", 7.5))
    assert "params: {w: 12, l: 7.5}, at: [500, 1600]" in text
    assert params["C1"] == {"w": 12.0, "l": 7.5}


def test_two_entries_and_a_die_in_one_patch():
    text, _, params = _patched(MACROS, _w("C1", 12.0), _w("C2", 8.0),
                               Replace("dies", "U1", "at", (1000, 2100)))
    assert (params["C1"], params["C2"]) == ({"w": 12.0}, {"w": 8.0})
    assert "at: [1000, 2100]" in text and 'format_version: "1.6"' in text


def test_a_crlf_file_keeps_its_line_ends():
    data = MACROS.replace("\n", "\r\n").encode()
    patch = patch_system(data, [_w("C2", 8.0)])
    assert patch.text == patch_system(MACROS.encode(), [_w("C2", 8.0)]).text.replace(b"\n", b"\r\n")


def test_a_name_yaml_reads_as_a_word_is_quoted():
    text, _, params = _patched(MACROS, Replace("macros", "C2", "params.on", 1))
    assert 'params: {"on": 1}' in text and params["C2"] == {"on": 1.0}


def test_an_empty_params_takes_its_first_value():
    text = MACROS.replace("params: {w: 10.0}", "params: {}")
    patched, _, _ = _patched(text, _w("C1", 9.0))
    assert "params: {w: 9}, at: [500, 1600]" in patched


@pytest.mark.parametrize("written, after", [("&a {}", "&a {w: 9}"), ("!!map {}", "!!map {w: 9}")],
                         ids=["anchor", "tag"])
def test_an_empty_params_takes_its_first_value_inside_its_braces_after_an_anchor_or_a_tag(written, after):
    text = MACROS.replace("params: {w: 10.0}", f"params: {written}")
    patched, _, params = _patched(text, _w("C1", 9.0))
    assert f"params: {after}, at: [500, 1600]" in patched
    assert params["C1"] == {"w": 9.0}


def test_the_same_value_changes_no_byte():
    patch = patch_system(MACROS.encode(), [_w("C1", 10)])
    assert patch.text == MACROS.encode() and patch.changes == ()


@pytest.mark.parametrize("field, value", [
    ("id", "C9"), ("device", "cap_cmim"), ("at", (1.0, 2.0)), ("rotation", 90),
    ("params", {"w": 1.0}), ("params.", 1.0), ("w", 1.0)])
def test_only_a_parameter_of_an_entry_is_written(field, value):
    with pytest.raises(ValueError, match="macros: field .* cannot be replaced"):
        patch_system(MACROS.encode(), [Replace("macros", "C1", field, value)])


@pytest.mark.parametrize("value", ["12.5", True, None, float("nan"), float("inf"), 10 ** 400,
                                   Decimal("NaN"), Decimal("1e400")])
def test_only_a_number_is_written_into_a_parameter(value):
    with pytest.raises(ValueError, match="params.w takes a number"):
        patch_system(MACROS.encode(), [_w("C1", value)])


@pytest.mark.parametrize("text", [MACROS, SOURCE], ids=["another-entry", "no-entry"])
def test_an_entry_the_file_lacks_is_refused(text):
    with pytest.raises(ValueError, match="macros has no item 'C9'"):
        patch_system(text.encode(), [_w("C9", 1.0)])


def test_an_edit_of_a_die_leaves_the_entries_as_they_are():
    text, _, _ = _patched(MACROS, Replace("dies", "U1", "at", (1000, 2100)))
    before, after = _one_line(MACROS, text)
    assert "{id: U1," in before and "at: [1000, 2100]" in after


@pytest.mark.parametrize("entry", ["C1", "C2"], ids=["stated", "left-to-the-default"])
def test_one_parameter_set_twice_is_refused(entry):
    with pytest.raises(ValueError, match="is set twice"):
        patch_system(MACROS.encode(), [_w(entry, 1.5), _w(entry, 2.5)])


@pytest.mark.parametrize("c1, c2", [
    ("params: &p {w: 10.0}", "device: cap_cmim, params: *p"),
    ("params: {w: 10.0}", "device: *d")], ids=["shared-params", "shared-device"])
@pytest.mark.parametrize("entry", ["C1", "C2"])
def test_a_value_held_by_reference_is_not_written(entry, c1, c2):
    """Writing it would change the other entry too, or write into it."""
    text = MACROS.replace("params: {w: 10.0}", c1).replace("{id: C2, device: cap_cmim}",
                                                         f"{{id: C2, {c2}}}")
    if "*d" in c2:
        text = text.replace("{id: C1, device: cap_cmim", "{id: C1, device: &d cap_cmim")
    source, findings = check_text(text)
    assert source is not None and findings == []
    with pytest.raises(ValueError, match="uses YAML aliases"):
        patch_system(text.encode(), [_w(entry, 12.0)])


def test_a_value_is_compared_as_the_reader_reads_it():
    text = MACROS.replace("params: {w: 10.0}", "params: {w: 010}")
    _, _, params = _patched(text, _w("C1", 10))
    assert params["C1"] == {"w": 10.0}
