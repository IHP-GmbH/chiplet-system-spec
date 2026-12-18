# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The saved state's index: its schema, its reader and their lists.

The fixtures hold placeholder paths and digests of placeholder strings only;
they describe no real run. Each refusal below is planted alone on a copy of a
fixture that is otherwise valid, so a rule that goes missing turns one test red.
"""
import json
import sys
import warnings
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "reference" / "python"))

import chiplet_format_io as cfio  # noqa: E402
from chiplet_format_io import saved_state  # noqa: E402
from chiplet_format_io.die_content import canonical_json  # noqa: E402

FIXTURES = ROOT / "conformance" / "fixtures" / "saved_state"
SCHEMA = json.loads((ROOT / "schemas" / "saved_state.schema.json").read_text(encoding="utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA)
HEX = "0" * 64


def _fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="ascii"))


def _write(tmp_path, doc, raw=None):
    path = tmp_path / "state.json"
    path.write_bytes(canonical_json(doc) if raw is None else raw)
    return path


def _first_object(doc):
    return next(iter(doc["objects"].values()))


@pytest.mark.parametrize("name", ["minimal", "every_member"])
def test_each_fixture_is_canonical_and_reads(name):
    path = FIXTURES / f"{name}.json"
    assert canonical_json(json.loads(path.read_bytes())) == path.read_bytes()
    assert saved_state.load_saved_state(path) == _fixture(name)


def test_names_outside_the_lists_read_as_written(tmp_path):
    doc = _fixture("every_member")
    doc["objects"][HEX] = {"carried": False, "reason": "a_reason_of_a_later_minor", "subject": "run"}
    doc["references"].append({"named_by": "a later binding", "path": "/placeholder/later",
                              "tree_sha256": HEX, "function": "a-function-of-a-later-minor"})
    read = saved_state.load_saved_state(_write(tmp_path, doc))
    assert read["objects"][HEX]["reason"] not in saved_state.REASONS
    assert read["references"][-1]["function"] not in saved_state.TREE_FUNCTIONS
    used = {ref.get("function") for ref in read["references"]}
    assert set(saved_state.TREE_FUNCTIONS) <= used
    assert set(saved_state.REASONS) <= {entry.get("reason") for entry in read["objects"].values()}


def test_the_dropped_members_are_the_schemas_list():
    assert tuple(SCHEMA["properties"]["run"]["propertyNames"]["not"]["enum"]) == \
        saved_state.DROPPED_RUN_MEMBERS


@pytest.mark.parametrize("member", saved_state.DROPPED_RUN_MEMBERS)
def test_a_dropped_run_member_is_refused_by_name(tmp_path, member):
    doc = _fixture("minimal")
    doc["run"][member] = None
    with pytest.raises(saved_state.SavedStateError, match=f"/run: '{member}'"):
        saved_state.load_saved_state(_write(tmp_path, doc))


def _set(path, value):
    def plant(doc):
        *parents, last = path
        node = doc
        for part in parents:
            node = node[part] if part != "first object" else next(iter(node.values()))
        node[last] = value
    return plant


def _drop(path):
    def plant(doc):
        *parents, last = path
        node = doc
        for part in parents:
            node = node[part] if part != "first object" else next(iter(node.values()))
        node.pop(last)
    return plant


#: name -> (what is planted, a word of the reader's message)
PLANTS = {
    "digest": (_set(["origin", "manifest_sha256"], "A" * 64), "manifest_sha256"),
    "object key": (_set(["objects", "not-a-digest"], {"carried": True, "size": 1}), "not-a-digest"),
    "carried without size": (_drop(["objects", "first object", "size"]), "/objects/"),
    "not carried without reason": (_set(["objects", HEX], {"carried": False, "subject": "run"}), HEX),
    "not carried without subject": (_set(["objects", HEX], {"carried": False, "reason": "source_changed"}),
                                    HEX),
    "row without record": (_drop(["rows", 0, "record_sha256"]), "record_sha256"),
    "row without first": (_drop(["rows", 0, "first"]), "'first'"),
    "reference without named_by": (_set(["references", 0], {"path": "/placeholder/x"}), "named_by"),
    "reference with a size": (_set(["references", 0], {"named_by": "x", "size": 1}), "/references/0"),
    "size not whole": (_set(["objects", "first object", "size"], 3), None),
    "time not UTC": (_set(["written_at"], "2026-01-01T00:00:00+00:00"), "written_at"),
}


def _planted(name):
    doc = _fixture("minimal")
    doc["references"] = [{"named_by": "placeholder"}]
    assert VALIDATOR.is_valid(doc)
    PLANTS[name][0](doc)
    return doc


@pytest.mark.parametrize("name", sorted(set(PLANTS) - {"size not whole"}))
def test_each_plant_is_refused(tmp_path, name):
    doc = _planted(name)
    assert not VALIDATOR.is_valid(doc)
    with pytest.raises(saved_state.SavedStateError, match=PLANTS[name][1]):
        saved_state.load_saved_state(_write(tmp_path, doc))


def test_a_size_that_is_not_whole_is_refused_by_the_schema():
    doc = _planted("size not whole")
    assert VALIDATOR.is_valid(doc)
    _first_object(doc)["size"] = 1.5
    assert not VALIDATOR.is_valid(doc)


@pytest.mark.parametrize("where,plant", [
    ("/objects/", lambda doc: _first_object(doc).update(size=1.0)),
    ("/run/plan/0", lambda doc: doc["run"].update(plan=[1.0])),
    ("/run/digests/rows/0/w", lambda doc: doc["run"]["digests"]["rows"].append({"w": 0.5})),
])
def test_a_float_anywhere_is_refused_by_the_reader(tmp_path, where, plant):
    # JSON Schema counts 1.0 as an integer and leaves run's members open, so
    # only the reader can refuse these.
    doc = _fixture("minimal")
    plant(doc)
    assert VALIDATOR.is_valid(doc)
    with pytest.raises(saved_state.SavedStateError, match=f"{where}.*floating-point"):
        saved_state.load_saved_state(_write(tmp_path, doc))


@pytest.mark.parametrize("plant,said", [
    (lambda doc: doc["objects"].pop(doc["rows"][0]["record_sha256"]), "step spec names"),
    (lambda doc: doc["objects"].pop(doc["rows"][0]["outputs"][0]["sha256"]), "step spec names"),
    (lambda doc: doc["rows"][0].update(key=HEX), "step spec names"),
    (lambda doc: doc["references"].append({"named_by": "views", "listing": HEX}), "the listing"),
])
def test_a_digest_named_and_not_listed_is_refused(tmp_path, plant, said):
    doc = _fixture("minimal")
    plant(doc)
    assert VALIDATOR.is_valid(doc)
    with pytest.raises(saved_state.SavedStateError, match=f"{said}.*objects does not list"):
        saved_state.load_saved_state(_write(tmp_path, doc))


def test_bytes_not_in_canonical_form_are_refused(tmp_path):
    doc = _fixture("minimal")
    raw = json.dumps(doc, indent=1).encode("ascii")
    with pytest.raises(saved_state.SavedStateError, match="canonical"):
        saved_state.load_saved_state(_write(tmp_path, doc, raw=raw))


def test_the_version_is_judged_before_the_bytes(tmp_path):
    doc = _fixture("minimal")
    doc["version"] = "2.0"
    raw = json.dumps(doc, indent=1).encode("ascii")
    with pytest.raises(cfio.ContractVersionError):
        saved_state.load_saved_state(_write(tmp_path, doc, raw=raw))


def test_a_newer_minor_warns_and_reads(tmp_path):
    doc = _fixture("minimal")
    doc["version"] = "1.2"
    seen = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert saved_state.load_saved_state(_write(tmp_path, doc), on_warn=seen.append) == doc
    assert len(seen) == 1


def test_another_major_is_refused(tmp_path):
    doc = _fixture("minimal")
    doc["version"] = "2.0"
    with pytest.raises(cfio.ContractVersionError):
        saved_state.load_saved_state(_write(tmp_path, doc))


def test_another_document_is_refused():
    with pytest.raises(saved_state.SavedStateError, match="expected a saved-state"):
        saved_state.validate({"schema": "routed-geometry", "version": "1.0"})


def test_the_schema_ships_in_the_package():
    setup = (ROOT / "reference" / "python" / "setup.py").read_text(encoding="utf-8")
    assert '"saved_state.schema.json"' in setup


def test_of_several_faults_the_first_by_place_is_named(tmp_path):
    # The schema lists written_at before origin, so an unsorted reader names
    # written_at; the reader names the fault at the first place in path order.
    doc = _fixture("minimal")
    doc["written_at"] = "not a time"
    doc["origin"]["manifest_sha256"] = "A" * 64
    with pytest.raises(saved_state.SavedStateError, match="/origin/manifest_sha256"):
        saved_state.load_saved_state(_write(tmp_path, doc))


# -- format 1.1: a git checkout's digest and what it leaves out ---------------------
def test_format_1_1_names_the_checkout_function():
    assert saved_state.SUPPORTED_VERSION == "1.1"
    assert saved_state.TREE_FUNCTIONS == ("tree-with-links", "folder-digest", "tracked-with-links")
    reference = next(ref for ref in _fixture("every_member")["references"]
                     if ref.get("function") == "tracked-with-links")
    assert reference["without"] == ["original_kit"]


@pytest.mark.parametrize("without, valid", [
    (["kit"], True), (["a/b", "kit"], True), ([], False), ("kit", False), (["/kit"], False),
    (["kit/"], False), (["a//b"], False), (["./kit"], False), (["a/../b"], False), ([""], False),
    (["kit", "kit"], False)])
def test_a_reference_names_what_its_digest_leaves_out_in_plain_form(without, valid):
    doc = _fixture("every_member")
    doc["references"].append({"named_by": "start_trees.0.trees.x.sha256", "path": "/placeholder/x",
                              "tree_sha256": HEX, "function": "tracked-with-links",
                              "without": without})
    assert VALIDATOR.is_valid(doc) == valid, without
