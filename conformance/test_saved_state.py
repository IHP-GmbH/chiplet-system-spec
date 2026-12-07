# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The saved state's index: its schema, its reader and their lists.

The fixtures hold placeholder paths and digests of placeholder strings only;
they describe no real run. Each refusal below is planted alone on a copy of a
fixture that is otherwise valid, so a rule that goes missing turns one test red.
"""
import copy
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


@pytest.mark.parametrize("name", ["minimal", "every_member"])
def test_each_fixture_is_canonical_and_reads(name):
    path = FIXTURES / f"{name}.json"
    assert canonical_json(json.loads(path.read_bytes())) == path.read_bytes()
    assert saved_state.load_saved_state(path) == _fixture(name)


def test_a_reason_outside_the_list_reads_as_written():
    doc = _fixture("every_member")
    reasons = {entry["reason"] for entry in doc["objects"].values() if not entry["carried"]}
    assert set(saved_state.REASONS) < reasons
    assert "a_reason_of_a_later_minor" in reasons


def test_the_dropped_members_are_the_schemas_list():
    refused = [branch["required"][0] for branch in SCHEMA["properties"]["run"]["not"]["anyOf"]]
    assert tuple(refused) == saved_state.DROPPED_RUN_MEMBERS


def test_the_function_list_is_named_in_the_schema():
    text = SCHEMA["$defs"]["reference"]["properties"]["function"]["description"]
    assert all(name in text for name in saved_state.TREE_FUNCTIONS)


@pytest.mark.parametrize("member", saved_state.DROPPED_RUN_MEMBERS)
def test_a_dropped_run_member_is_refused(member):
    doc = _fixture("minimal")
    assert VALIDATOR.is_valid(doc)
    doc["run"][member] = None
    assert not VALIDATOR.is_valid(doc)


def _plant(doc, where):
    if where == "digest":
        doc["origin"]["manifest_sha256"] = "A" * 64
    elif where == "object key":
        doc["objects"]["not-a-digest"] = {"carried": True, "size": 1}
    elif where == "carried without size":
        next(iter(doc["objects"].values())).pop("size")
    elif where == "not carried without reason":
        doc["objects"][HEX] = {"carried": False, "subject": "run"}
    elif where == "not carried without subject":
        doc["objects"][HEX] = {"carried": False, "reason": "source_changed"}
    elif where == "row without record":
        doc["rows"][0].pop("record_sha256")
    elif where == "row without first":
        doc["rows"][0].pop("first")
    elif where == "reference without named_by":
        doc["references"].append({"path": "/placeholder/x"})
    elif where == "size not whole":
        next(iter(doc["objects"].values()))["size"] = 1.5
    elif where == "time not UTC":
        doc["written_at"] = "2026-01-01T00:00:00+01:00"
    else:
        raise AssertionError(where)
    return doc


PLANTS = ["digest", "object key", "carried without size", "not carried without reason",
          "not carried without subject", "row without record", "row without first",
          "reference without named_by", "size not whole", "time not UTC"]


@pytest.mark.parametrize("where", PLANTS)
def test_each_plant_is_refused_by_the_schema(where):
    assert not VALIDATOR.is_valid(_plant(_fixture("minimal"), where))


@pytest.mark.parametrize("where", PLANTS)
def test_each_plant_is_refused_by_the_reader(tmp_path, where):
    with pytest.raises(saved_state.SavedStateError):
        saved_state.load_saved_state(_write(tmp_path, _plant(_fixture("minimal"), where)))


def test_a_whole_float_is_refused_by_the_reader(tmp_path):
    # JSON Schema counts 1.0 as an integer, so only the reader can refuse it.
    doc = _fixture("minimal")
    next(iter(doc["objects"].values()))["size"] = 1.0
    assert VALIDATOR.is_valid(doc)
    with pytest.raises(saved_state.SavedStateError, match="floating-point"):
        saved_state.load_saved_state(_write(tmp_path, doc))


def test_bytes_not_in_canonical_form_are_refused(tmp_path):
    doc = _fixture("minimal")
    raw = json.dumps(doc, indent=1).encode("ascii")
    with pytest.raises(saved_state.SavedStateError, match="canonical"):
        saved_state.load_saved_state(_write(tmp_path, doc, raw=raw))


def test_a_newer_minor_warns_and_reads(tmp_path):
    doc = _fixture("minimal")
    doc["version"] = "1.1"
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


def test_the_reader_uses_the_shared_canonical_form():
    assert saved_state.canonical_json is canonical_json
