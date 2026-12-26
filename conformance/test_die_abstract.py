# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The die abstract's schema (``schemas/die_abstract.schema.json``).

Every document here is written by hand. The accepted ones cover each optional
key a writer may leave out or add; each planted one breaks one rule of the
schema, and the same document validates once that one rule is taken out of the
schema, so every refusal is owed to the rule it names and to nothing else.
"""
import copy
import json
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "reference" / "python"))
from chiplet_format_io import ready_die_names  # noqa: E402

SCHEMAS = ROOT / "schemas"
SCHEMA = json.loads((SCHEMAS / "die_abstract.schema.json").read_text(encoding="utf-8"))
CONTRACT_SCHEMA = json.loads((SCHEMAS / "die_contract.schema.json").read_text(encoding="utf-8"))

PIN = ("properties", "pins", "items")
SHAPE = PIN + ("properties", "shapes", "items")
DEFS = ("$defs",)


def _valid(schema, document) -> bool:
    return Draft202012Validator(schema).is_valid(document)


def _walk(node, path):
    for key in path:
        node = node[key]
    return node


def test_the_schema_is_a_schema():
    Draft202012Validator.check_schema(SCHEMA)


def _document():
    """A die of two pins, one signal pin of a port and one power pin of a
    domain, over a folder that holds its layout."""
    return {
        "schema": "chiplet_die.abstract", "version": "1.0",
        "chiplet_name": "die_a", "top_cell": "DIE_A", "dbu_um": 0.001,
        "frame": "die_local_gds_origin",
        "outline": {"polygon_dbu": [[0, 0], [400000, 0], [400000, 300000], [0, 300000]]},
        "layers": [{"gds_layer": 9, "gds_datatype": 0, "purpose": "pin"},
                   {"gds_layer": 206, "gds_datatype": 0, "purpose": "boundary"}],
        "pins": [
            {"name": "D", "pad_index": 0, "port": "D", "ordinal": 0, "net": "data",
             "role": "signal", "direction": "input",
             "shapes": [{"layer": [9, 0], "kind": "rect",
                         "points_dbu": [[10000, 10000], [50000, 50000]]}]},
            {"name": "VDD", "pad_index": 1, "role": "power", "direction": "none",
             "supply_domain": "core", "volts": 1.2,
             "shapes": [{"layer": [9, 0], "kind": "rect",
                         "points_dbu": [[60000, 10000], [100000, 50000]]}]}],
        "obstructions": [], "bumps": [],
        "sources": {"pins_sha256": "a" * 64, "contract_sha256": "b" * 64,
                    "layout_sha256": "c" * 64}}


def _minimal(doc):
    """No optional key anywhere: pins without port, net or domain, and a folder
    with no layout."""
    for pin in doc["pins"]:
        for key in ("port", "ordinal", "net", "supply_domain", "volts"):
            pin.pop(key, None)
    del doc["sources"]["layout_sha256"]


def _partner(doc):
    doc["sources"]["declaration_sha256"] = "d" * 64


def _additions(doc):
    """Keys a later minor may add, in every object, read through."""
    doc["producer"] = {"tool": "die-abstract"}
    doc["outline"]["note"] = "added"
    doc["layers"][0]["note"] = "added"
    doc["pins"][0]["note"] = "added"
    doc["pins"][0]["shapes"][0]["note"] = "added"
    doc["sources"]["extra_sha256"] = "e" * 64


def _blockage_and_polygon(doc):
    doc["layers"].append({"gds_layer": 5, "gds_datatype": 0, "purpose": "blockage"})
    doc["outline"]["polygon_dbu"] = [[0, 0], [400000, 0], [400000, 300000],
                                     [200000, 350000], [0, 300000]]


def _newer_minor(doc):
    doc["version"] = "1.3"


def _patch_version(doc):
    doc["version"] = "1.0.1"


def _ground_at_zero(doc):
    doc["pins"][1].update(role="ground", supply_domain="gnd", volts=0)


def _no_connect(doc):
    doc["pins"][0].update(role="no_connect", direction="analog")


def _empty_net(doc):
    """A pin-list row may write its net as an empty string; the writer keeps it."""
    doc["pins"][0]["net"] = ""


def _negative_coordinates(doc):
    """A die whose frame origin is not its lower-left corner."""
    doc["outline"]["polygon_dbu"] = [[-200000, -150000], [200000, -150000],
                                     [200000, 150000], [-200000, 150000]]
    doc["pins"][0]["shapes"][0]["points_dbu"] = [[-50000, -50000], [-10000, -10000]]


@pytest.mark.parametrize("edit", [None, _minimal, _partner, _additions, _blockage_and_polygon,
                                  _newer_minor, _patch_version, _ground_at_zero, _no_connect,
                                  _empty_net, _negative_coordinates],
                         ids=lambda e: "as written" if e is None else e.__name__.strip("_"))
def test_an_abstract_is_accepted(edit):
    doc = _document()
    if edit is not None:
        edit(doc)
    assert _valid(SCHEMA, doc)


def _set(path, value):
    def edit(doc):
        _walk(doc, path[:-1])[path[-1]] = value
    return edit


def _delete(path):
    def edit(doc):
        del _walk(doc, path[:-1])[path[-1]]
    return edit


def _signal_with_volts(doc):
    doc["pins"][0].update(supply_domain="core", volts=1.2)


#: (what is broken, the edit that breaks it, the schema rule that refuses it).
PLANTED = [
    ("another schema name", _set(("schema",), "chiplet_die.abstrakt"),
     ("properties", "schema", "const")),
    ("a version that is not MAJOR.MINOR", _set(("version",), "1"),
     ("properties", "version", "pattern")),
    ("another frame", _set(("frame",), "assembly"), ("properties", "frame", "const")),
    ("a database unit of zero", _set(("dbu_um",), 0),
     ("properties", "dbu_um", "exclusiveMinimum")),
    ("no pins", _delete(("pins",)), ("required", "pins")),
    ("no bumps", _delete(("bumps",)), ("required", "bumps")),
    ("an outline of two points", _set(("outline", "polygon_dbu"), [[0, 0], [1, 1]]),
     ("properties", "outline", "properties", "polygon_dbu", "minItems")),
    ("an outline with no polygon", _delete(("outline", "polygon_dbu")),
     ("properties", "outline", "required", "polygon_dbu")),
    ("a coordinate that is not whole", _set(("outline", "polygon_dbu", 0, 0), 0.5),
     DEFS + ("point", "prefixItems")),
    ("no layers", _set(("layers",), []), ("properties", "layers", "minItems")),
    ("a layer purpose outside the three", _set(("layers", 0, "purpose"), "via"),
     ("properties", "layers", "items", "properties", "purpose", "enum")),
    ("a GDS layer past 32767", _set(("layers", 0, "gds_layer"), 40000),
     DEFS + ("gds_number", "maximum")),
    ("a negative GDS datatype", _set(("layers", 0, "gds_datatype"), -1),
     DEFS + ("gds_number", "minimum")),
    ("a pin with no name", _set(("pins", 0, "name"), ""),
     PIN + ("properties", "name", "minLength")),
    ("a negative pad index", _set(("pins", 0, "pad_index"), -1),
     PIN + ("properties", "pad_index", "minimum")),
    ("a role outside the contract's", _set(("pins", 0, "role"), "clock"),
     PIN + ("properties", "role", "enum")),
    ("a direction outside the contract's", _set(("pins", 0, "direction"), "in"),
     PIN + ("properties", "direction", "enum")),
    ("a signal pin with volts", _signal_with_volts, PIN + ("allOf",)),
    ("volts with no supply domain", _delete(("pins", 1, "supply_domain")),
     PIN + ("dependentRequired",)),
    ("negative volts", _set(("pins", 1, "volts"), -1.2), PIN + ("properties", "volts", "minimum")),
    ("a pin with no shape", _set(("pins", 0, "shapes"), []),
     PIN + ("properties", "shapes", "minItems")),
    ("a shape kind outside 1.0", _set(("pins", 0, "shapes", 0, "kind"), "polygon"),
     SHAPE + ("properties", "kind", "enum")),
    ("a rect of four points",
     _set(("pins", 0, "shapes", 0, "points_dbu"), [[0, 0], [1, 0], [1, 1], [0, 1]]),
     SHAPE + ("properties", "points_dbu", "maxItems")),
    ("a shape layer of three numbers", _set(("pins", 0, "shapes", 0, "layer"), [9, 0, 0]),
     SHAPE + ("properties", "layer", "maxItems")),
    ("a digest that is not lowercase hex", _set(("sources", "pins_sha256"), "A" * 64),
     DEFS + ("sha256", "pattern")),
    ("no contract digest", _delete(("sources", "contract_sha256")),
     ("properties", "sources", "required", "contract_sha256")),
]


def _without(schema, rule):
    """``schema`` with one rule taken out: a keyword deleted, or one name
    dropped from a ``required`` list."""
    schema = copy.deepcopy(schema)
    node = _walk(schema, rule[:-1])
    if isinstance(node, list):
        node.remove(rule[-1])
    else:
        del node[rule[-1]]
    return schema


@pytest.mark.parametrize("what, edit, rule", PLANTED, ids=[p[0] for p in PLANTED])
def test_a_planted_abstract_is_refused_by_its_rule(what, edit, rule):
    doc = _document()
    edit(doc)
    assert not _valid(SCHEMA, doc), what
    assert _valid(_without(SCHEMA, rule), doc), f"{what}: refused by more than {rule}"


def test_the_pin_words_are_the_contracts():
    """A pin's role, direction, name and identity are its contract terminal's,
    so the abstract's words are held to the contract's own, not copied once."""
    terminal = CONTRACT_SCHEMA["properties"]["terminals"]["items"]["properties"]
    pin = SCHEMA["properties"]["pins"]["items"]["properties"]
    for key in ("role", "direction"):
        assert pin[key]["enum"] == terminal[key]["enum"], key
    for key in ("pad_index", "port", "ordinal", "supply_domain"):
        assert {k: v for k, v in pin[key].items() if k != "description"} == \
            {k: v for k, v in terminal[key].items() if k != "description"}, key
    die = CONTRACT_SCHEMA["properties"]["die"]["properties"]
    assert SCHEMA["properties"]["frame"]["const"] == die["frame"]["const"]


def test_the_names_are_the_schemas():
    """The schema states its supported version only in the shared description
    phrase, as the other versioned schemas do, so the name is held to that."""
    assert SCHEMA["properties"]["schema"]["const"] == ready_die_names.ABSTRACT_SCHEMA
    assert SCHEMA["properties"]["version"]["description"].endswith(
        f"Supported: {ready_die_names.ABSTRACT_VERSION}.")


def test_the_schema_ships_in_the_package():
    setup = (ROOT / "reference" / "python" / "setup.py").read_text(encoding="utf-8")
    assert '"die_abstract.schema.json"' in setup
