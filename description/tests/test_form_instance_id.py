# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Form 1.4: a symbol's ``instance_id``, and the classic symbol that carries it
in place of ``key`` and ``footprint``.

The forms are the two-die classic sheet of ``test_classic_import.py``, restated
at 1.4. A neutral symbol is one a tool that keeps no KiCad uuid would write: an
``instance_id`` and no ``key`` or ``footprint``. The messages of the four
identity refusals are asserted here, since the rule they state is new.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

from chiplet_system_description._vendor import chiplet_format_io as cfio
from chiplet_system_description.classic_import import read_classic_sheet
from chiplet_system_description.connectivity import (
    VERSION, SchematicImportRefused, parse_form)

from tests.conftest import READER_1_3
from tests.test_classic_import import two_die
from tests.test_classic_import_refusals import _rename

PREFIX = "connectivity form: "


def _neutral(sym, instance_id=None):
    sym.pop("key")
    sym.pop("footprint")
    sym["instance_id"] = instance_id or f"inst-{sym['ref']}"
    return sym


def _doc(d, version="1.4"):
    doc = d.form()
    doc["version"] = version
    return doc


def _messages(doc):
    with pytest.raises(SchematicImportRefused) as info:
        parse_form(doc)
    assert info.value.codes == ["malformed_form"]
    return [r["message"][len(PREFIX):] for r in info.value.refusals]


def _quiet(doc):
    """Parse with the version warnings reset, failing on any warning."""
    cfio._reset_version_warnings()
    with warnings.catch_warnings():
        warnings.simplefilter("error", cfio.ContractVersionWarning)
        return parse_form(doc)


# --- the version -------------------------------------------------------------------------------
def test_the_reader_is_at_1_4():
    assert VERSION == "1.4"


def test_a_kicad_form_at_1_4_reads_with_no_warning(tmp_path):
    form = _quiet(_doc(two_die(tmp_path)))
    assert [s.instance_id for s in form.symbols] == [s.key for s in form.symbols]


def test_a_form_at_1_5_reads_with_one_warning_and_the_1_4_rules(tmp_path):
    d = two_die(tmp_path)
    _neutral(d.symbol("U2"))
    cfio._reset_version_warnings()
    with pytest.warns(cfio.ContractVersionWarning):
        form = parse_form(_doc(d, "1.5"))
    assert next(s for s in form.symbols if s.ref == "U2").instance_id == "inst-U2"


# --- derivation --------------------------------------------------------------------------------
@pytest.mark.parametrize("version", ["1.2", "1.3"])
def test_below_1_4_the_key_is_the_instance_id_and_a_written_one_is_ignored(tmp_path, version):
    d = two_die(tmp_path)
    d.symbol("U1")["instance_id"] = "not the key"
    form = parse_form(_doc(d, version))
    assert all(s.instance_id == s.key for s in form.symbols)


def test_an_instance_id_equal_to_its_key_parses(tmp_path):
    d = two_die(tmp_path)
    sym = d.symbol("U1")
    sym["instance_id"] = sym["key"]
    assert parse_form(_doc(d)).symbols[0].instance_id == sym["key"]


# --- the classic symbol rule -------------------------------------------------------------------
def test_a_neutral_classic_symbol_parses(tmp_path):
    d = two_die(tmp_path)
    _neutral(d.symbol("U2"))
    sym = next(s for s in parse_form(_doc(d)).symbols if s.ref == "U2")
    assert (sym.instance_id, sym.key, sym.footprint) == ("inst-U2", None, None)


RULE = ("needs value and fields (a map of raw strings), and either key (`/` plus the "
        "symbol uuid) with footprint, or instance_id without them")


def test_a_classic_symbol_with_neither_key_nor_instance_id_is_malformed(tmp_path):
    d = two_die(tmp_path)
    sym = d.symbol("U2")
    sym.pop("key")
    sym.pop("footprint")
    assert _messages(_doc(d)) == [f"symbol {sym!r} {RULE}"]


@pytest.mark.parametrize("instance_id", [False, True])
def test_a_key_without_its_footprint_is_malformed(tmp_path, instance_id):
    d = two_die(tmp_path)
    sym = d.symbol("U2")
    sym.pop("footprint")
    if instance_id:
        sym["instance_id"] = sym["key"]
    assert _messages(_doc(d)) == [f"symbol {sym!r} {RULE}"]


def test_a_footprint_without_its_key_is_malformed(tmp_path):
    d = two_die(tmp_path)
    sym = d.symbol("U2")
    sym.pop("key")
    sym["instance_id"] = "inst-U2"
    assert _messages(_doc(d)) == [f"symbol {sym!r} {RULE}"]


@pytest.mark.parametrize("field", ["value", "fields"])
def test_a_neutral_symbol_still_needs_value_and_fields(tmp_path, field):
    d = two_die(tmp_path)
    sym = _neutral(d.symbol("U2"))
    sym.pop(field)
    assert _messages(_doc(d)) == [f"symbol {sym!r} {RULE}"]


def test_below_1_4_the_classic_rule_and_its_text_are_unchanged(tmp_path):
    d = two_die(tmp_path)
    sym = _neutral(d.symbol("U2"))
    assert _messages(_doc(d, "1.3")) == [
        f"symbol {sym!r} needs key (`/` plus the symbol uuid), value, footprint "
        "and fields (a map of raw strings)"]


def test_a_blank_symbol_keeps_all_four_or_none(tmp_path):
    d = two_die(tmp_path)
    doc = _doc(d)
    doc["sheet"] = "blank"
    for key in ("system_library", "rails", "open"):
        doc.pop(key)
    sym = doc["symbols"][0]
    sym.pop("footprint")
    sym["instance_id"] = sym["key"]
    assert _messages(doc)[0] == (f"symbol {sym!r} carries some of key, value, footprint "
                                 "and fields; it needs all four or none")


# --- the instance_id itself --------------------------------------------------------------------
@pytest.mark.parametrize("instance_id", [7, "", None])
def test_an_instance_id_that_is_empty_or_not_a_string_is_malformed(tmp_path, instance_id):
    d = two_die(tmp_path)
    _neutral(d.symbol("U2"))["instance_id"] = instance_id
    assert _messages(_doc(d)) == ["symbol U2 has an instance_id that is empty or not a string"]


def test_an_instance_id_that_differs_from_its_key_is_malformed(tmp_path):
    d = two_die(tmp_path)
    sym = d.symbol("U2")
    sym["instance_id"] = "other"
    assert _messages(_doc(d)) == [
        f"symbol U2 has instance_id 'other' but key {sym['key']!r}; "
        "when both are given they must be equal"]


def test_two_symbols_with_one_instance_id_are_malformed(tmp_path):
    d = two_die(tmp_path)
    _neutral(d.symbol("U1"), "same")
    _neutral(d.symbol("U2"), "same")
    assert _messages(_doc(d)) == [
        "symbol instance_id same appears twice (a symbol's key counts as its instance_id)"]


def test_an_instance_id_equal_to_another_symbols_key_is_malformed(tmp_path):
    d = two_die(tmp_path)
    taken = d.symbol("U1")["key"]
    _neutral(d.symbol("U2"), taken)
    assert _messages(_doc(d)) == [
        f"symbol instance_id {taken} appears twice (a symbol's key counts as its instance_id)"]


def test_two_equal_keys_keep_the_key_text(tmp_path):
    d = two_die(tmp_path)
    d.symbol("U2")["key"] = d.symbol("U1")["key"]
    assert _messages(_doc(d)) == [f"symbol key {d.symbol('U1')['key']} appears twice"]


# --- reference_changed -------------------------------------------------------------------------
def _neutral_sheet(tmp_path):
    d = two_die(tmp_path)
    for sym in d.symbols:
        _neutral(sym)
    return d


def _previous(d, tmp_path, version="1.4"):
    prior = tmp_path / "previous.json"
    prior.write_text(json.dumps(_doc(d, version)), encoding="utf-8")
    return prior


def _save(d, version="1.4"):
    d.form_path.parent.mkdir(exist_ok=True)
    d.form_path.write_text(json.dumps(_doc(d, version)), encoding="utf-8")
    return d.form_path


def _changed(d, tmp_path, prior, version="1.4"):
    with pytest.raises(SchematicImportRefused) as info:
        read_classic_sheet(_save(d, version), tmp_path, "system.chiplet", previous=prior)
    assert info.value.codes == ["reference_changed"]
    return [r.get("was") for r in info.value.refusals]


def test_a_neutral_instance_renamed_is_a_reference_change(tmp_path):
    d = _neutral_sheet(tmp_path)
    prior = _previous(d, tmp_path)
    _rename(d, "U2", "U9")
    assert _changed(d, tmp_path, prior) == ["U2"]


def test_a_name_only_instance_renamed_is_a_removal_and_an_addition(tmp_path):
    d = _neutral_sheet(tmp_path)
    prior = _previous(d, tmp_path)
    _rename(d, "U2", "U9")
    d.symbol("U9")["instance_id"] = "inst-U9"
    system = read_classic_sheet(_save(d), tmp_path, "system.chiplet", previous=prior)
    assert [die.id for die in system.dies] == ["U1", "U9"]


def test_an_unrenamed_neutral_pair_is_no_reference_change(tmp_path):
    d = _neutral_sheet(tmp_path)
    prior = _previous(d, tmp_path)
    system = read_classic_sheet(_save(d), tmp_path, "system.chiplet", previous=prior)
    assert [die.id for die in system.dies] == ["U1", "U2"]


def test_a_rename_between_a_1_3_and_a_1_4_kicad_form_is_a_reference_change(tmp_path):
    d = two_die(tmp_path)
    prior = _previous(d, tmp_path, "1.3")
    _rename(d, "U2", "U9")
    assert _changed(d, tmp_path, prior) == ["U2"]


def test_a_rename_between_a_kicad_cli_and_a_native_form_is_a_reference_change(tmp_path):
    d = two_die(tmp_path)
    prior = _previous(d, tmp_path, "1.3")
    _rename(d, "U2", "U9")
    native = _doc(d, "1.3")
    native["front_end"]["reader"] = "native"
    d.form_path.parent.mkdir(exist_ok=True)
    d.form_path.write_text(json.dumps(native), encoding="utf-8")
    with pytest.raises(SchematicImportRefused) as info:
        read_classic_sheet(d.form_path, tmp_path, "system.chiplet", previous=prior)
    assert info.value.codes == ["reference_changed"]


# --- the frozen 1.3 reader ---------------------------------------------------------------------
def _verified_reader_1_3_src():
    """The copy's ``src`` directory, once its files match SHA256SUMS."""
    listed = dict(reversed(line.split("  ", 1)) for line in
                  (READER_1_3 / "SHA256SUMS").read_text("utf-8").splitlines())
    present = {p.relative_to(READER_1_3).as_posix()
               for p in (READER_1_3 / "src").rglob("*") if p.is_file()
               and "__pycache__" not in p.parts}
    assert present == set(listed), "the 1.3 reader copy gained or lost a file"
    for name, digest in listed.items():
        assert hashlib.sha256((READER_1_3 / name).read_bytes()).hexdigest() == digest, name
    return READER_1_3 / "src"


READ_1_3 = """\
import json, sys, warnings
from pathlib import Path
import chiplet_system_description as package
from chiplet_system_description.connectivity import VERSION, SchematicImportRefused
from chiplet_system_description.classic_import import read_classic_sheet
out = [package.__file__, VERSION]
for form in sys.argv[2:]:
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        try:
            out.append(["read", repr(read_classic_sheet(Path(form), Path(sys.argv[1]),
                                                        "system.chiplet")), len(seen)])
        except SchematicImportRefused as exc:
            out.append(["refused", exc.codes, len(seen)])
print(json.dumps(out))
"""


def _read_1_3(root, *forms):
    src = _verified_reader_1_3_src()
    # No bytecode, so no __pycache__ appears in the hashed tree.
    env = dict(os.environ, PYTHONPATH=str(src), PYTHONDONTWRITEBYTECODE="1")
    run = subprocess.run([sys.executable, "-c", READ_1_3, str(root), *map(str, forms)],
                         capture_output=True, text=True, env=env, cwd=root, timeout=120)
    assert run.returncode == 0, run.stderr
    imported, version, *results = json.loads(run.stdout)
    assert Path(imported).is_relative_to(src) and version == "1.3", imported
    return results


def test_the_1_3_reader_reads_a_kicad_1_4_form_as_its_1_3_twin(tmp_path):
    d = two_die(tmp_path)
    twin, form = tmp_path / "twin.json", tmp_path / "form.json"
    twin.write_text(json.dumps(_doc(d, "1.3")), encoding="utf-8")
    form.write_text(json.dumps(_doc(d)), encoding="utf-8")
    at_13, at_14 = _read_1_3(tmp_path, twin, form)
    assert at_13[0] == at_14[0] == "read" and at_13[1] == at_14[1]
    assert (at_13[2], at_14[2]) == (0, 1)


def test_the_1_3_reader_refuses_a_neutral_1_4_form(tmp_path):
    form = tmp_path / "form.json"
    form.write_text(json.dumps(_doc(_neutral_sheet(tmp_path))), encoding="utf-8")
    assert _read_1_3(tmp_path, form) == [["refused", ["malformed_form"], 1]]
