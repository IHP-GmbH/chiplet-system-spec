# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Format 1.8: the currents of a die and the voltage drop limit of a rail, as a
source reads, writes, checks and edits them."""
from __future__ import annotations

import dataclasses
import json

import pytest

from chiplet_system_description.source import SourceError, read_source
from chiplet_system_description.source.checked import read_checked
from chiplet_system_description.source.document import check_text
from chiplet_system_description.source.items import Carrier
from chiplet_system_description.source.lift import Rail, item_edits, lost_limits
from chiplet_system_description.source.patch import (Delete, EditRefused, Insert, Replace,
                                                     patch_system)
from chiplet_system_description.source.plan import plan
from chiplet_system_description.source.show import show_document
from chiplet_system_description.source.unplaced import content_minor
from chiplet_system_description.source.writer import dumps_source

from tests.test_classic_import import example8
from tests.test_rail_rename import _rename
from tests.test_source_lift import BASE, TEXT, _wanted
from tests.test_source_plan import U1_SUPPLY, U2_SUPPLY, VOLTED, _volted

POWER = ('power: {VDD: {avg_amps: 0.05, peak_amps: 0.12, basis: assumed}, '
         'VSS: {avg_amps: 0.05, basis: stated}}')
#: VOLTED with every key of 1.8: currents on U1, a limit on V12 and on GND.
FULL = (VOLTED.replace('format_version: "1.2"', 'format_version: "1.8"')
        .replace("thickness: 750}", f"thickness: 750, {POWER}}}", 1)
        .replace("volts: 1.2,", "volts: 1.2, ir_drop_limit_percent: 5,")
        .replace("{name: GND, class: ground,",
                 "{name: GND, class: ground, ir_drop_limit_percent: 2.5, power_rail: V12,"))


def _read(text):
    source, findings = check_text(text)
    assert not findings, findings
    return source


def _said(text):
    return [f.message for f in check_text(text)[1]]


# --- reading and writing ----------------------------------------------------------------------
def test_a_source_reads_the_currents_and_the_limits():
    source = _read(FULL)
    assert source.die("U1").power == {"VDD": (0.05, 0.12, "assumed"), "VSS": (0.05, None, "stated")}
    assert source.die("U2").power == {}
    rails = {r.name: (r.ir_drop_limit_percent, r.power_rail) for r in source.rails}
    assert rails == {"GND": (2.5, "V12"), "V12": (5, None), "V33": (None, None)}
    assert content_minor(source) == "1.8"


def test_the_currents_are_written_as_they_read():
    source = _read(FULL)
    text = dumps_source(name="s", carrier=Carrier("intm4tm2", "CF", (2000, 3200), 0),
                        dies=source.dies)
    assert 'format_version: "1.8"' in text and POWER in text
    assert _read(text).die("U1").power == source.die("U1").power


def test_a_new_rail_is_written_with_its_limit():
    rail = (("name", "VSS"), ("class", "ground"), ("ir_drop_limit_percent", 2.5),
            ("power_rail", "VDD"), ("ports", ["U1.CLK"]))
    patch = patch_system(TEXT.encode(), [Insert("rails", rail)])
    text = patch.text.decode()
    assert ("- {name: VSS, class: ground, ir_drop_limit_percent: 2.5, power_rail: VDD, "
            "ports: [U1.CLK]}") in text
    assert 'format_version: "1.8"' in text          # the content moved the stamp


def test_a_new_die_is_written_with_its_currents():
    power = _read(FULL).die("U1").power
    die = (("id", "U3"), ("die", "dies/ECHO"), ("method", "cupillar_opt1"), ("power", power))
    assert POWER in patch_system(TEXT.encode(), [Insert("dies", die)]).text.decode()


@pytest.mark.parametrize("old, new, said", [
    ("peak_amps: 0.12", "peak_amps: 0.01",
     "dies: U1: power 'VDD': peak_amps 0.01 is below avg_amps 0.05"),
    ("avg_amps: 0.05, peak_amps: 0.12", "peak_amps: 0.12",
     "dies: U1: power 'VDD': peak_amps and basis stated without avg_amps"),
    ("0.05, basis: stated", "0.05", "dies: U1: power 'VSS': avg_amps is stated without basis"),
    ("basis: assumed", "basis: guess", "dies: U1: power 'VDD': basis is 'guess'"),
    ("avg_amps: 0.05, basis", "avg_amps: -1, basis", "dies: U1: power 'VSS': avg_amps is -1"),
    ("0.05, basis: stated", "0.05, note: 3, basis: stated",
     "dies.power.VSS: unknown key 'note' (keys: avg_amps, peak_amps, basis)"),
    (POWER, "power: {}", "dies: U1: power is stated but names no supply domain; name one with its current, "
     "or take power out"),
    (POWER, "power: 3", "dies.power must be a mapping"),
    ("ir_drop_limit_percent: 5,", "ir_drop_limit_percent: 101,",
     "rails: V12: ir_drop_limit_percent must be a number above 0 and at most 100, not 101"),
    ("ir_drop_limit_percent: 5,", "ir_drop_limit_percent: 0,",
     "rails: V12: ir_drop_limit_percent must be a number above 0 and at most 100, not 0"),
    ("{VDD: {avg", '{"": {avg', "dies: U1: power names a supply domain with an empty name"),
    ("power_rail: V12", "power_rail: VX",
     "rails: GND: power_rail names 'VX', which is not a rail of this source"),
    ("power_rail: V12", "power_rail: GND",
     "rails: GND: power_rail names GND, which is not a power rail"),
    ("ir_drop_limit_percent: 5,", "power_rail: V33,",
     "rails: V12: power_rail belongs on a ground rail, and V12 is not one"),
])
def test_what_breaks_a_rule_is_refused_by_name(old, new, said):
    assert old in FULL
    found = _said(FULL.replace(old, new, 1))
    # A rail refused for a value is not read, so the edge that names it says so too.
    follows = [m for m in found if m.startswith("external.edges.west: 'V12' is neither")]
    assert len(follows) == ("ir_drop_limit_percent must" in said), found
    assert len(found) - len(follows) == 1 and found[0].startswith(said), found


def test_a_source_below_1_8_with_a_key_of_it_is_refused_by_key_and_minor():
    for text in (VOLTED.replace("thickness: 750}", f"thickness: 750, {POWER}}}", 1),
                 VOLTED.replace("volts: 1.2,", "volts: 1.2, ir_drop_limit_percent: 5,")):
        found = _said(text)
        assert len(found) == 1 and "is format 1.8; this source is stamped '1.2'" in found[0]


# --- against the die contracts ----------------------------------------------------------------
def test_currents_over_a_contract_that_states_none_are_accepted(tmp_path):
    """The contracts are 1.2: the source states what they cannot."""
    assert _volted(tmp_path, FULL).findings == ()


def test_a_domain_the_contract_does_not_name_is_refused(tmp_path):
    p = _volted(tmp_path, FULL.replace("power: {VDD:", "power: {VDDX:"))
    assert [(f.code, f.message) for f in p.findings] == [
        ("power_domain_unknown",
         "dies: U1: power names the supply domain 'VDDX', not in the contract of dies/DRIVER, "
         "which has IOVDD, VDD, VSS")]
    p = _volted(tmp_path / "none", FULL, u1=None)
    refused = [f.message for f in p.findings if f.code == "power_domain_unknown"]
    assert len(refused) == 2 and all("which names no supply domain" in m for m in refused)


def test_show_gives_the_limit_of_a_rail_and_no_current_of_a_die(tmp_path):
    _volted(tmp_path, FULL)
    path = tmp_path / "system.chiplet"
    document = show_document(path, read_checked(path))
    rails = {r["name"]: r for r in document["rails"]}
    assert rails["GND"]["ir_drop_limit_percent"] == 2.5 and rails["GND"]["power_rail"] == "V12"
    assert "power_rail" not in rails["V12"] and "avg_amps" not in json.dumps(document)


# --- edited from a sheet ----------------------------------------------------------------------
def _stated(root):
    """Example 8 imported, then every key of 1.8 written by hand."""
    d = example8(root)
    text = d.write()
    for old, new in (("{name: GND, class: ground,",
                      "{name: GND, class: ground, ir_drop_limit_percent: 2.5, power_rail: V12,"),
                     ("volts: 1.2,", "volts: 1.2, ir_drop_limit_percent: 5,")):
        assert text.count(old) == 1
        text = text.replace(old, new)
    row = next(line for line in text.splitlines() if "id: U1," in line)
    text = text.replace(row, row[:-1] + f", {POWER}}}")
    stamp = text.splitlines()[next(n for n, line in enumerate(text.splitlines())
                                   if line.startswith("format_version"))]
    d.path.write_text(text.replace(stamp, 'format_version: "1.8"'), encoding="utf-8")
    return d


def test_a_sheet_that_shows_none_of_them_changes_none(tmp_path):
    assert _stated(tmp_path).edits() == ()


def test_a_rename_moves_the_limit_and_what_names_the_rail(tmp_path):
    """V12's line keeps its limit, GND's power_rail follows the new name, and
    the die's currents, keyed by its own domains, do not move."""
    d = _stated(tmp_path)
    before = d.path.read_text(encoding="utf-8")
    _rename(d, "V12", "VCORE")
    assert d.edits() == (Replace("rails", "V12", "name", "VCORE"),)
    after = d.write()
    assert after == before.replace("V12", "VCORE")
    assert "power_rail: VCORE" in after and POWER in after


def test_a_renamed_ground_rail_keeps_its_power_rail(tmp_path):
    d = _stated(tmp_path)
    before = d.path.read_text(encoding="utf-8")
    _rename(d, "GND", "VSS")
    assert d.write() == before.replace("name: GND", "name: VSS").replace("GND]", "VSS]").replace(
        "GND,", "VSS,")


def test_the_rename_of_a_named_rail_is_reported_on_both_lines():
    text = TEXT.replace('"1.3"', '"1.8"').replace("class: ground,",
                                                  "class: ground, power_rail: VDD,")
    patch = patch_system(text.encode(), [Replace("rails", "VDD", "name", "3V3")])
    assert [(c.item, c.field, c.old, c.new) for c in patch.changes] == [
        ("GND", "power_rail", "VDD", '"3V3"'), ("VDD", "name", "VDD", '"3V3"')]
    assert 'power_rail: "3V3"' in patch.text.decode()


def test_a_removed_rail_another_still_names_is_refused_with_both_names():
    source = _read(TEXT.replace('"1.3"', '"1.8"').replace("class: ground,",
                                                          "class: ground, power_rail: VDD,"))
    kept = Rail("ground", None, ["U1.VSS", "U2.VSS"])
    with pytest.raises(EditRefused) as refused:
        item_edits(source, _wanted(rails={"GND": kept}), BASE)
    [finding] = refused.value.findings
    assert (finding.code, finding.line) == ("power_rail_removed", source.rails[0].line)
    assert finding.message == (
        "Rail VDD is removed, and rail GND states its voltage drop limit against it "
        "(power_rail: VDD). Name another power rail in GND, or take power_rail out of it.")
    # Both removed: nothing names it any more.
    assert item_edits(source, _wanted(rails={}), BASE) == (Delete("rails", "GND"),
                                                           Delete("rails", "VDD"))


def test_a_die_whose_new_folder_lacks_the_domain_is_refused_not_dropped(tmp_path):
    """The sheet draws U1 from another folder: its line keeps the currents,
    and the check names the domain that is not there."""
    _volted(tmp_path, FULL, u1=U1_SUPPLY, u2=U2_SUPPLY)
    path = tmp_path / "system.chiplet"
    text = FULL.replace("VSS: {avg_amps", "IOVDD: {avg_amps")
    patch = patch_system(text.encode(), [Replace("dies", "U1", "die", "dies/ECHO")])
    assert "IOVDD: {avg_amps" in patch.text.decode()
    path.write_bytes(patch.text)
    codes = {f.code: f.message for f in plan(read_source(path)).findings}
    assert "'IOVDD', not in the contract of dies/ECHO" in codes["power_domain_unknown"]


def test_a_class_change_that_strands_a_power_rail_is_refused():
    text = TEXT.replace('"1.3"', '"1.8"').replace("class: ground,",
                                                  "class: ground, power_rail: VDD,")
    with pytest.raises(SourceError, match="which is not a power rail"):
        patch_system(text.encode(), [Replace("rails", "VDD", "volts", None),
                                     Replace("rails", "VDD", "class", "ground")])


def _text(root, *swaps):
    d = _stated(root)
    text = d.path.read_text(encoding="utf-8")
    for old, new in swaps:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    d.path.write_text(text, encoding="utf-8")
    return d


@pytest.mark.parametrize("names, rail, now", [
    ((("V33", "VIO"), ("V12", "V33")), "V33", "V12"),            # one name given up and taken
    ((("V12", "x"), ("V33", "V12"), ("x", "V33")), "V12", "V33"),       # two names exchanged
])
def test_a_limit_never_moves_to_other_pins_with_a_name(tmp_path, names, rail, now):
    d = _text(tmp_path, ("power_rail: V12", "power_rail: V33"))
    for old, new in names:
        _rename(d, old, new)
    with pytest.raises(EditRefused) as refused:
        d.edits()
    found = {f.message.split(":")[0]: f for f in refused.value.findings}
    assert {f.code for f in found.values()} == {"rail_limit_unclear"}
    assert f"Rail {rail} keeps its name but none of its pins" in found
    assert f"it now has pins of {now}. " in found[
        f"Rail {rail} keeps its name but none of its pins"].message


@pytest.mark.parametrize("old, new", [
    ("power_rail: V12", "power_rail: *v"), ("RSTN, V12]", "RSTN, *v]")])
def test_a_rename_in_a_file_with_aliases_is_refused_by_name(tmp_path, old, new):
    d = _text(tmp_path)
    text = d.path.read_text(encoding="utf-8")
    ground = next(line for line in text.splitlines() if "name: GND" in line)
    power = next(line for line in text.splitlines() if "name: V12" in line)
    # an anchor comes before its alias, so V12's line goes first
    text = text.replace(power + "\n", "").replace(ground, power + "\n" + ground)
    text = text.replace("name: V12", "name: &v V12").replace(old, new)
    assert "*v" in text
    d.path.write_text(text, encoding="utf-8")
    _rename(d, "V12", "VCORE")
    with pytest.raises(EditRefused, match="the new name of V12 cannot be written in a file that "
                                          "uses YAML aliases"):
        d.write()


def test_a_rail_that_moves_to_free_ports_keeps_its_limit(tmp_path):
    """No other rail had those pins, so no name was exchanged."""
    source = read_source(_stated(tmp_path).path)
    want = {r.name: Rail(r.net_class, r.volts, [f"{p.instance}.{p.port}" for p in r.ports])
            for r in source.rails}
    want["V12"] = want["V12"]._replace(ports=["U1.CLK"])
    edits = item_edits(source, _wanted(rails=want, pairs={}, alone=[], open=[]), BASE)
    assert [e for e in edits if e.block == "rails" and e.item != "V12"] == []


def _rails(source, **changes):
    """The file's own rails as wanted ones, those of ``changes`` instead; None removes one."""
    rails = {r.name: Rail(r.net_class, r.volts, [f"{p.instance}.{p.port}" for p in r.ports])
             for r in source.rails}
    rails.update(changes)
    return _wanted(rails={k: v for k, v in rails.items() if v is not None},
                   pairs={}, alone=[], open=[])


@pytest.mark.parametrize("volts", [1.2, 3.3])
@pytest.mark.parametrize("dropped", ["ir_drop_limit_percent: 5, ",
                                     "ir_drop_limit_percent: 2.5, power_rail: V12, ", None])
def test_a_new_rail_under_a_given_up_name_does_not_inherit_the_limit(tmp_path, volts, dropped):
    """V12 becomes VCORE, and a new V12 is drawn on a port that was open."""
    d = _text(tmp_path, *([(dropped, "")] if dropped else []))
    source = read_source(d.path)
    was = _rails(source).rails["V12"]
    want = _rails(source, VCORE=was, V12=Rail("power", volts, ["U1.CLK"]))
    with pytest.raises(EditRefused) as refused:
        item_edits(source, want, BASE)
    [finding] = [f for f in refused.value.findings if f.code == "rail_limit_unclear"]
    assert finding.message.startswith(
        "Rail V12 keeps its name but none of its pins: they are now on VCORE. The file states")


def test_a_held_rail_s_limit_counts_when_two_names_are_exchanged(tmp_path):
    d = _text(tmp_path, ("ir_drop_limit_percent: 5, ", ""))
    source = read_source(d.path)
    rails = _rails(source).rails
    want = dataclasses.replace(_rails(source, V12=rails["V33"], V33=rails["V12"], GND=None),
                               held=frozenset({"GND"}))
    with pytest.raises(EditRefused) as refused:
        item_edits(source, want, BASE)
    assert "rail_limit_unclear" in [f.code for f in refused.value.findings]


def test_a_limit_lost_with_its_rail_is_said(tmp_path):
    d = _text(tmp_path, ("power_rail: V12, ", ""))
    source = read_source(d.path)
    was = _rails(source).rails["V12"]
    renamed = _rails(source, V12=None, VCORE=was._replace(volts=1.8))
    assert lost_limits(source, item_edits(source, renamed, BASE)) == [
        "Rail V12 is removed from the file, and its voltage drop limit goes with it "
        "(ir_drop_limit_percent: 5). Its pins are now on VCORE. If the limit is meant for these "
        "pins, add it to that rail."]
    ground = _rails(source).rails["GND"]
    split = _rails(source, GND=None, VA=ground._replace(ports=ground.ports[:1]),
                   VB=ground._replace(ports=ground.ports[1:]))
    [note] = lost_limits(source, item_edits(source, split, BASE))
    assert note.endswith("Its pins are now on VA and VB. If the limit is meant for these pins, "
                         "add it to the right rail.")
    assert lost_limits(source, item_edits(source, _rails(source, V12=None), BASE)) == [
        "Rail V12 is removed from the file, and its voltage drop limit goes with it "
        "(ir_drop_limit_percent: 5)."]
    same = _rails(source, V12=None, VCORE=was)
    assert lost_limits(source, item_edits(source, same, BASE)) == []      # renamed, limit kept
    said = []
    _rename(d, "V12", "VCORE")
    next(r for r in d.rails if r["name"] == "VCORE")["volts"] = "1.8"
    d.edits(note=said.append)
    assert [line.split(",")[0] for line in said] == ["Rail V12 is removed from the file"]


def test_a_die_item_with_currents_can_be_hashed():
    assert len(set(_read(FULL).dies)) == 2
