# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""One opening of ``technology.json`` for every tool, and one reader of the rules file.

The tools that draw and route have no schema package, so what every package of 2.x states
is held without one. Each case of the shared file changes one thing in a manifest that is
taken, and the refusal is the whole text.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "reference" / "python" / "chiplet_format_io"
sys.path.insert(0, str(ROOT / "reference" / "python"))

from chiplet_format_io import technology_package as tp  # noqa: E402
from chiplet_format_io import technology_package_manifest as tpm  # noqa: E402
from chiplet_format_io import technology_package_rules_file as tprf  # noqa: E402
from chiplet_format_io.technology_package_version import OBEYED_KEYS  # noqa: E402

DOCUMENT = json.loads((ROOT / "conformance" / "fixtures"
                       / "technology_manifest_cases.json").read_text())
CASES = DOCUMENT["cases"]
PATH = Path("kit/libs.tech/adk/technology.json")


def _changed(case):
    old, new = case["replace"]
    assert DOCUMENT["base"].count(old) == 1
    return DOCUMENT["base"].replace(old, new).encode()


def _open(raw):
    return tpm.open_manifest(PATH, raw, obeys=OBEYED_KEYS)


def test_the_manifest_the_cases_change_is_taken():
    manifest, version = _open(DOCUMENT["base"].encode())
    assert (manifest["id"], version.major, version.newer) == ("synthetic_carrier", 2, False)


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_a_manifest_is_refused_in_the_same_words_by_every_tool(tmp_path, case, monkeypatch):
    monkeypatch.setitem(sys.modules, "jsonschema", None)  # an import of it fails
    with pytest.raises(tp.TechnologyPackageError) as caught:
        _open(_changed(case))
    assert (caught.value.message_id, caught.value.text) == (case["id"], f"{PATH}{case['refused']}")
    path = tp.manifest_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(_changed(case))
    with pytest.raises(tp.TechnologyPackageError) as caught:
        tp.load_manifest(tmp_path, obeys=OBEYED_KEYS)
    assert caught.value.text == f"{path}{case['refused']}"


def test_a_program_that_asks_for_the_keys_gets_the_same_refusal(tmp_path):
    path = tp.manifest_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(_changed(CASES[0]))
    with pytest.raises(tp.TechnologyPackageError) as caught:
        tp.stated_keys(tmp_path)
    assert caught.value.text == f"{path}{CASES[0]['refused']}"


def test_a_name_stated_twice_in_1_x_is_read_as_before():
    raw = b'{"schema_version": "1.5", "id": "a", "id": "b"}'
    assert _open(raw)[0]["id"] == "b"


def test_the_version_is_named_first_of_two_names_stated_twice():
    """In 1.x only the version stated twice is refused, so the text has to name that one."""
    raw = b'{"id": "a", "id": "b", "schema_version": "1.5", "schema_version": "1.5"}'
    with pytest.raises(tp.TechnologyPackageError) as caught:
        _open(raw)
    assert "states schema_version twice" in caught.value.text


@pytest.mark.parametrize("raw", [b"\xff\xfe", b"{not json", b"[1, 2]", b"[" * 100000])
def test_what_is_no_json_object_is_refused(raw):
    with pytest.raises(tp.TechnologyPackageError) as caught:
        _open(raw)
    assert caught.value.message_id == "PACKAGE_MANIFEST_UNREADABLE"
    assert caught.value.text.startswith(f"{PATH}: ")


def test_a_long_value_does_not_hide_the_sentence():
    raw = DOCUMENT["base"].replace('"outline_layer": "Outline"',
                                   f'"outline_layer": {json.dumps(["Outline"] * 50)}')
    with pytest.raises(tp.TechnologyPackageError) as caught:
        _open(raw.encode())
    shown = json.dumps(["Outline"] * 50)[:60]
    assert caught.value.text == (f"{PATH}: outline_layer is {shown}.... Write the name of a layer "
                                 "of the package's layer file.")


def test_a_rule_the_schema_does_not_require_may_be_left_out(tmp_path):
    """So a rule added later does not refuse the files written before it, and the reader says
    that nobody checks it. It says nothing of the pads' rule, which its caller asks for."""
    schema = json.loads((ROOT / "schemas" / "rule_params.schema.json").read_text())
    schema["properties"]["rules"]["properties"]["ASM_x"] = {"type": "number"}
    rules = tmp_path / "rules.json"
    rules.write_text('{"version": "0.3", "rules": {"ASM_b": 120, "ASM_e": 1}}')
    said = []
    assert "ASM_x" not in tprf.read_rules(rules, schema, pads=None, on_warn=said.append).values
    assert said == [f"{rules} does not state ASM_x, so ASM_x is not checked."]


def test_the_reader_of_the_rules_file_loads_alone(tmp_path):
    """A tool without PyYAML or jsonschema carries this one file and loads it by its path."""
    rules, schema = tmp_path / "rules.json", ROOT / "schemas" / "rule_params.schema.json"
    rules.write_text('{"version": "0.3", "rules": {"ASM_b": 120, "ASM_e": 1}}')
    code = """if True:
        import importlib.util, json, sys
        for name in ("yaml", "jsonschema", "chiplet_format_io"):
            sys.modules[name] = None
        spec = importlib.util.spec_from_file_location("rules_file", sys.argv[1])
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        schema = json.load(open(sys.argv[3]))
        print(module.read_rules(sys.argv[2], schema, pads=None).values)
        try:
            module.read_rules(sys.argv[2], schema, pads=True)
        except module.RulesFileError as exc:
            print(exc)
    """
    done = subprocess.run(
        [sys.executable, "-I", "-c", code, str(PACKAGE / "technology_package_rules_file.py"),
         str(rules), str(schema)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    values, refusal = done.stdout.splitlines()
    assert values == "{'ASM_b': 120.0, 'ASM_e': 1.0}"
    assert refusal.startswith(f"{rules} does not state ASM_g.")
