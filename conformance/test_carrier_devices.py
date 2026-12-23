# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Carrier devices in a design (format 1.7): a component of type
``carrier_macro`` with its ``device`` and ``params``, and the
``package_revision`` of the carrier's technology.

``fixtures/carrier_device_cases.json`` is the shared oracle: the Python reader
and the schema run it here, the C++ reader in its own test binary
(``test_carrier_devices_match_the_oracle``).
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "reference" / "python"))

import chiplet_format_io as cfio  # noqa: E402

CASES = json.loads((ROOT / "conformance" / "fixtures" / "carrier_device_cases.json")
                   .read_text(encoding="utf-8"))["cases"]
SCHEMA = json.loads((ROOT / "schemas" / "chiplet.schema.json").read_text(encoding="utf-8"))
BY_NAME = {case["name"]: case for case in CASES}


def _quiet(_message):
    pass


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_the_reader_matches_the_oracle(case):
    if case["verdict"] == "ok":
        cfio.loads(case["text"], on_warn=_quiet)
        return
    with pytest.raises(cfio.ChipletFormatError) as refused:
        cfio.loads(case["text"], on_warn=_quiet)
    assert str(refused.value) == case["says"]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_the_schema_takes_what_the_oracle_says(case):
    validator_for = pytest.importorskip("jsonschema.validators").validator_for
    document = cfio.yaml.safe_load(case["text"])
    assert validator_for(SCHEMA)(SCHEMA).is_valid(document) is case["schema"]


def test_the_oracle_has_both_verdicts():
    assert {case["verdict"] for case in CASES} == {"ok", "refuse"}


@pytest.mark.parametrize("name", ["two_devices", "a_small_and_a_large_value"])
def test_a_device_is_written_back_whole_and_the_stamp_is_the_content_s(name):
    """An unstamped design with a device is written at 1.7, never below."""
    document = cfio.loads(BY_NAME[name]["text"])
    del document["format_version"]
    again = cfio.loads(cfio.dumps(document, validate=False))
    assert again["format_version"] == "1.7"
    assert again["components"] == document["components"]
    assert again["technologies"] == document["technologies"]


def test_a_design_with_no_device_keeps_the_stamp_it_had():
    document = {"assembly": {"name": "a"}, "technologies": {"t": {"dbu": 0.001}},
                "components": [{"id": "U1", "type": "die"}]}
    assert cfio.content_format_floor(document) is None
    assert cfio.loads(cfio.dumps(document, validate=False))["format_version"] == "1.0"
