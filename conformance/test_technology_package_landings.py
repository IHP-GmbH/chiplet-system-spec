# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Technology package 2.0: the outline layer, the shape of each landing, and a way out
the format does not describe.

A router and an exporter that each assume a shape draw and check different metal and say
nothing, so every package of 2.x states both. Each case changes one thing in a package
that passes.
"""

import json

import pytest
from chiplet_format_io.technology_package_landings import SHAPES
from test_technology_package_assembly_rules import _copy, _edit, _load, _refused, tp

METHOD = "vendorx_microbump"
CIRCLES = {"pad_metal_shape": "circle", "passivation_opening_shape": "circle"}


@pytest.fixture
def kit(tmp_path):
    return _copy(tmp_path, schema_version="2.0")


def _attach(root, landings, methods=(METHOD,)):
    attach = {"side": "top", "methods": list(methods)}
    _edit(root, attach=attach if landings is None else {**attach, "landings": landings})


def _refusal(root):
    """What the loader says, which the package check has to say too."""
    said = _refused(_load, root)
    assert _refused(tp.check_package, root) == said
    return said[0], said[1].removeprefix(f"{tp.manifest_path(root)}: ")


def _reported(root, message_id):
    report = tp.check_package(root)
    found = [*report.notes, *(one for group in report.findings.values() for one in group)]
    return report, [item for item in found if item.message_id == message_id]


def test_a_package_that_states_all_passes(kit):
    assert tp.check_package(kit).passes("A")
    assert tp.read_landing(_load(kit), METHOD) == tp.Landing("circle", "circle")


def test_the_two_shapes_are_read_apart(kit):
    _attach(kit, {METHOD: {"pad_metal_shape": "octagon", "passivation_opening_shape": "square"}})
    assert tp.read_landing(_load(kit), METHOD) == tp.Landing(
        pad_metal_shape="octagon", passivation_opening_shape="square")


def test_a_landing_that_is_missing(kit):
    _attach(kit, None)
    assert _refusal(kit) == (
        "PACKAGE_LANDINGS",
        f"The package lists the attachment method {METHOD} and does not say which shape its "
        f"landing has. Add attach.landings.{METHOD} with pad_metal_shape and "
        'passivation_opening_shape: "square", "octagon" or "circle".')


def test_a_landing_too_many(kit):
    _attach(kit, {METHOD: CIRCLES, "b_pillar": CIRCLES})
    assert _refusal(kit) == (
        "PACKAGE_LANDINGS",
        f"attach.landings describes b_pillar, which is not one of the attachment methods "
        f"({METHOD}). Correct the name, or remove the entry.")


def test_a_shape_nobody_knows(kit):
    _attach(kit, {METHOD: {**CIRCLES, "passivation_opening_shape": "round"}})
    assert _refusal(kit) == (
        "PACKAGE_LANDINGS",
        f'attach.landings.{METHOD}.passivation_opening_shape is "round". '
        'Known are "square", "octagon" and "circle".')


def test_a_package_of_2_names_both_missing_keys(kit):
    _edit(kit, outline_layer=None)
    _attach(kit, None)
    message_id, said = _refusal(kit)
    assert message_id == "PACKAGE_SCHEMA_INVALID"
    assert "Add outline_layer with" in said and f"Add attach.landings.{METHOD} with" in said


@pytest.mark.parametrize("attach", [
    [], {}, {"methods": 3}, {"methods": [METHOD, 3]}, {"methods": [METHOD], "landings": []},
    {"side": "top", "methods": [METHOD], "landings": {METHOD: "circle"}},
    {"side": "top", "methods": [METHOD], "landings": {METHOD: {"pad_metal_shape": "circle"}}},
    {"side": "top", "methods": [METHOD], "landings": {METHOD: {**CIRCLES, "size_um": 3}}},
    {"side": "top", "methods": [METHOD],
     "landings": {METHOD: {**CIRCLES, "pad_metal_shape": ["circle"]}}}])
def test_another_form_is_left_to_the_schema(kit, attach):
    _edit(kit, attach=attach)
    assert _refused(_load, kit)[0] == "PACKAGE_SCHEMA_INVALID"


@pytest.mark.parametrize("key, value", [
    ("outline_layer", "Outline"),
    ("attach", {"side": "top", "methods": [METHOD], "landings": {METHOD: CIRCLES}}),
    ("external", {"not_described": "Solder balls below."})])
def test_1_x_does_not_take_the_new_keys(tmp_path, key, value):
    root = _copy(tmp_path, schema_version="1.5", **{key: value})
    message_id, said = _refusal(root)
    assert message_id == "PACKAGE_SCHEMA_VERSION"
    assert "needs schema_version 2.0 or later" in said
    assert ("An older tool would skip it" in said) == (key != "external")


def test_1_x_has_no_landing_to_read(tmp_path):
    root = _copy(tmp_path, schema_version="1.5")
    assert tp.read_landing(tp.load_manifest(root), METHOD) is None


def test_a_method_the_package_does_not_list(kit):
    message_id, said = _refused(tp.read_landing, _load(kit), "b_pillar")
    assert message_id == "PACKAGE_LANDINGS"
    assert "does not list the attachment method b_pillar" in said and f"It lists {METHOD}." in said


def test_a_package_of_2_without_attach_is_not_read_as_1_x(kit):
    _edit(kit, attach=None)
    manifest = _load(kit)
    assert _refused(tp.read_landing, manifest, "b_pillar") == (
        "PACKAGE_LANDINGS",
        f"The interposer package {manifest['id']} lists no attachment method, so it does not say "
        "which shape the landing of b_pillar has. Add the method to the package, under attach.")


def test_the_shapes_are_those_of_the_schema():
    landing = tp._schema()["properties"]["attach"]["properties"]["landings"]["additionalProperties"]
    assert tuple(landing["required"]) == tuple(landing["properties"]) == tp.Landing._fields
    assert {tuple(key["enum"]) for key in landing["properties"].values()} == {SHAPES}


# --- the outline -------------------------------------------------------------

def test_two_names_for_the_outline(kit):
    _edit(kit, outline_layer="R1")
    report, (found,) = _reported(kit, "PACKAGE_OUTLINE_LAYER")
    assert found.text == (
        "The package names two layers for its outline: R1 in technology.json and Outline in the "
        "wire-bond profile synthetic_wire_bond_v0. Name the same layer in both.")
    assert not report.passes("A")


def test_an_outline_layer_the_layer_file_does_not_have(kit):
    _edit(kit, outline_layer="Edge", external=None)
    report, (found,) = _reported(kit, "PACKAGE_LAYER_UNKNOWN")
    lyp = _load(kit)["layer_properties"]["lyp"]
    assert found.text == (f"The package names Edge as the layer of its outline, but its layer "
                          f"file {lyp} has no such layer.")
    assert not report.passes("A")


# --- a way out this format does not describe ---------------------------------

SENTENCE = "Solder balls on the lowest metal, 500 um apart."


@pytest.mark.parametrize("beside", [False, True])
def test_a_way_out_not_described_never_reads_as_passed(kit, beside):
    control = tp.check_package(kit)
    assert "PACKAGE_EXTERNAL_NOT_DESCRIBED" not in {note.message_id for note in control.notes}
    external = json.loads(tp.manifest_path(kit).read_text())["external"] if beside else {}
    _edit(kit, external={**external, "not_described": SENTENCE})
    report, (note,) = _reported(kit, "PACKAGE_EXTERNAL_NOT_DESCRIBED")
    assert note.text == ("This interposer has a way out that the package format cannot describe "
                         f"yet, so it was not checked: {SENTENCE}")
    assert report.verdict("A") == "set A: pass, 1 not checked"


@pytest.mark.parametrize("external", [{}, {"not_described": ""}, {"not_described": 3}])
def test_nothing_said_about_the_way_out_is_refused(kit, external):
    _edit(kit, external=external)
    assert _refused(_load, kit)[0] == "PACKAGE_SCHEMA_INVALID"
