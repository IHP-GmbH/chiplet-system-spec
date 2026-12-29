# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""``system.macros`` (source format 1.6): carrier device entries, read with the
package's ``carrier_devices`` given by ``--package``.

The package here is plain JSON holding ``carrier_devices`` and :data:`PACKAGE`
only, as the checker reads it: ``cap_cmim`` (PLUS, MINUS), ``tst_shunt`` (another name,
terminals A and B) and ``tst_tap`` (three terminals, A and B DC-connected).
The source is the two-die SOURCE with two cmim entries, one shunt and one tap,
their terminals on rails and links. Every command that does not handle
entries yet refuses such a file: nothing drops an entry silently.
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from chiplet_system_description._cfio import cfio
from chiplet_system_description.source import SourceError, checked, read_source
from chiplet_system_description.source.check import main
from chiplet_system_description.source.patch import EditRefused
from chiplet_system_description.source.plan_entries import CarrierDevice
from chiplet_system_description.source.plan import plan

from tests.conftest import PACKAGE_ROOT, READER_1_3, run_frozen
from tests.source_dies import SOURCE, write_source
from tests.test_source_plan import Resolver

#: The approved texts, copied byte for byte.
NO_TERMINAL = ("{where}: {ref}: macros entry {id} (device {device}) serves no terminal "
               "{terminal!r}")
NO_DEVICE = "macros: {id}: the package has no carrier device {device!r} (its carrier devices: {names})"
ID_USED = "macros: id {id!r} is already used on line {line}"
NO_PACKAGE = ("macros: this file has carrier entries, which are checked against the technology "
              "package's carrier devices; give the package with --package <package root>")
NEWER_READER = ("requires_reader: this file needs a reader of format {needed} or later, and this "
                "reader implements {implements}; read it with a newer chiplet-system-description")
MALFORMED = 'malformed requires_reader {value!r}; expected a quoted "MAJOR.MINOR" string'
MACRO_KIND = ("macros: {id}: an entry with 'macro' is not read yet; this reader reads entries "
              "with 'device' only")
NOT_HANDLED = ("{command}: this file has carrier entries ({ids}), which {command} does not handle "
               "yet; it refuses the file rather than leave them out")
UNREADABLE_PACKAGE = ("--package {root}: {manifest} {reason}; this checker reads the package as it "
                      "stands and does not validate it. Check the package with python -m "
                      "chiplet_format_io.technology_package {root}, then give it again")
PACKAGE_IS_FILE = ("--package {root}: is a file; give the package root, the folder that holds "
                   "libs.tech/adk/technology.json")
BELOW_ENTRIES = ("requires_reader: this file has carrier entries, which need a reader of format "
                 '{need} or later, and it states "{value}"; write requires_reader: "{need}", so a '
                 "reader before {need} refuses the file rather than reading it without them")
ABOVE_FORMAT = ('requires_reader: "{value}" is above this file\'s format_version "{format_version}"; '
                "a file never needs a newer reader than its own format, so write the format its "
                'content needs, at most "{format_version}"')
#: Where a package keeps its manifest, under the root --package names.
MANIFEST = "libs.tech/adk/technology.json"

DEVICES = {
    "cap_cmim": {"pcell": {"library": "Synthetic", "cell": "cmim"},
                 "terminals": {"PLUS": {"layer": "R2"}, "MINUS": {"layer": "R1"}},
                 "params": {"w": {"unit": "um", "default": 6.99, "min": 1.14},
                            "l": {"unit": "um", "default": 6.99, "min": 1.14},
                            "m": {"unit": "count", "default": 1, "min": 1}},
                 "dc_groups": []},
    "tst_shunt": {"pcell": {"library": "Synthetic", "cell": "shunt"},
                  "terminals": {"A": {"layer": "R1"}, "B": {"layer": "R2"}},
                  "params": {"l": {"unit": "um", "default": 2.0}},
                  "dc_groups": []},
    "tst_tap": {"pcell": {"library": "Synthetic", "cell": "tap"},
                "terminals": {"A": {"layer": "R1"}, "B": {"layer": "R1"}, "T": {"layer": "R2"}},
                "params": {"w": {"unit": "um", "default": 3.0}},
                "dc_groups": [["A", "B"]]},
}

#: What the package states beside its devices: the carrier it describes, its
#: revision and its manufacturing grid.
PACKAGE = {"schema_version": "1.5", "id": "intm4tm2", "revision": "2.1",
           "manufacturing_grid_um": 0.005}

ENTRIES = ('  macros:\n'
           '    - {id: C1, device: cap_cmim, params: {w: 10.0}, at: [500, 1600]}\n'
           '    - {id: C2, device: cap_cmim}\n'
           '    - {id: X1, device: tst_shunt, at: [1500, 1600], rotation: 90}\n'
           '    - {id: T1, device: tst_tap}\n')
#: :data:`SOURCE` with the entries: C1's plates on the rails, X1.A linked to U1.CLK
#: (no longer alone), T1's group on VDD; C2 and the other terminals on no net.
MACROS = (SOURCE.replace('format_version: "1.1"', 'format_version: "1.6"\nrequires_reader: "1.6"')
          .replace("  buses:\n", ENTRIES + "  buses:\n", 1)
          .replace("ports: [U1.VDD, U2.VDD]", "ports: [U1.VDD, U2.VDD, C1.PLUS, T1.A]")
          .replace("ports: [U1.VSS, U2.VSS]", "ports: [U1.VSS, U2.VSS, C1.MINUS]")
          .replace("  rails:\n", "  links:\n    - {a: U1.CLK, b: X1.A}\n  rails:\n", 1)
          .replace("    - U1.CLK\n", ""))
#: The minor this reader implements, as its messages print it.
IMPLEMENTED = cfio.ACCEPTED_FORMAT_VERSIONS[0]
#: The commands that do not handle entries yet. elaborate writes each as a
#: component (tests/test_source_entries_elaborated.py), place judges each on its anchor
#: (tests/test_source_entries_placed.py), and show gives each as an instance
#: (tests/test_source_show_entries.py).
COMMANDS = ("lift", "edit", "supply pins")
UNKNOWN_PARAM = "macros: {id}: device {device} has no parameter {name!r} (its parameters: {names})"
NO_REQUIRES_READER = ('macros: this file has carrier entries and no requires_reader; write '
                      'requires_reader: "{minor}" after format_version, so a reader before {minor} '
                      'refuses the file rather than reading it without them')
PACKAGE_HELP = ("the technology package root, the folder that holds libs.tech/adk/technology.json, "
                "whose carrier devices the file's entries are checked against")


def _manifest(tmp_path) -> Path:
    """Where the package root ``tmp_path / "package"`` keeps its manifest."""
    path = tmp_path / "package" / MANIFEST
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _package(tmp_path, member=DEVICES) -> Path:
    """A package root whose manifest holds ``member`` as ``carrier_devices``,
    beside :data:`PACKAGE`."""
    _manifest(tmp_path).write_text(
        json.dumps({**PACKAGE, "carrier_devices": member} if member is not None else PACKAGE),
        encoding="utf-8")
    return tmp_path / "package"


def _check(path, *more):
    out = io.StringIO()
    code = main(["check", *more, str(path)], out=out)
    return code, out.getvalue()


def _line_of(text: str, needle: str) -> int:
    return next(n for n, line in enumerate(text.splitlines(), 1) if needle in line)


# J1. The entries check clean, and the plan holds them with their defaults filled.

def test_entries_check_clean_with_the_package(tmp_path):
    path = write_source(tmp_path, MACROS)
    code, out = _check(path, "--package", str(_package(tmp_path)))
    assert code == 0, out
    assert all(": note: " in line for line in out.splitlines()), out


def test_the_plan_holds_each_entry_with_its_defaults_filled(tmp_path):
    from chiplet_system_description.source.checked import read_package_devices

    path = write_source(tmp_path, MACROS)
    devices, refused = read_package_devices(_package(tmp_path))
    assert refused is None
    topology = plan(read_source(path), unplaced=True, devices=devices)
    assert topology.refusals == ()
    assert {m.id: (m.device, m.params, m.at, m.rotation) for m in topology.macros} == {
        "C1": ("cap_cmim", {"w": 10.0, "l": 6.99, "m": 1}, (500.0, 1600.0), 0),
        "C2": ("cap_cmim", {"w": 6.99, "l": 6.99, "m": 1}, None, 0),
        "X1": ("tst_shunt", {"l": 2.0}, (1500.0, 1600.0), 90),
        "T1": ("tst_tap", {"w": 3.0}, None, 0),
    }
    source = read_source(path)
    assert [(m.id, m.device, m.params) for m in source.macros] == [
        ("C1", "cap_cmim", {"w": 10.0}), ("C2", "cap_cmim", {}),
        ("X1", "tst_shunt", {}), ("T1", "tst_tap", {})]


# J2. Terminals resolve; one the device lacks is refused in the die form.

def test_a_terminal_the_device_lacks_is_refused_in_the_die_form(tmp_path):
    text = MACROS.replace("C1.MINUS]", "C1.GATE]")
    path = write_source(tmp_path, text)
    code, out = _check(path, "--package", str(_package(tmp_path)))
    assert code == 1
    line = _line_of(text, "C1.GATE")
    assert f"{path}:{line}: " + NO_TERMINAL.format(
        where="rails", ref="C1.GATE", id="C1", device="cap_cmim", terminal="GATE") in out


@pytest.mark.parametrize("change, devices, code", [
    (("C1.MINUS]", "C1.GATE]"), True, "terminal_unknown"),
    (("{id: C2, device: cap_cmim}", "{id: C2, device: nope}"), True, "device_unknown"),
    (("params: {w: 10.0}", "params: {ww: 10.0}"), True, "parameter_unknown"),
    (("", ""), False, "package_not_given"),
], ids=["terminal", "device", "parameter", "no-package"])
def test_each_entry_refusal_has_its_code(tmp_path, change, devices, code):
    from chiplet_system_description.source.checked import read_package_devices

    path = write_source(tmp_path, MACROS.replace(*change))
    given = read_package_devices(_package(tmp_path))[0] if devices else None
    topology = plan(read_source(path), unplaced=True, devices=given)
    assert [f.code for f in topology.refusals] == [code], topology.refusals


# J3. An unknown device; an id a die also uses.

def test_an_entry_whose_device_the_package_lacks_is_refused(tmp_path):
    text = MACROS.replace("{id: C2, device: cap_cmim}", "{id: C2, device: nope}")
    path = write_source(tmp_path, text)
    code, out = _check(path, "--package", str(_package(tmp_path)))
    assert code == 1
    assert NO_DEVICE.format(id="C2", device="nope",
                            names="cap_cmim, tst_shunt, tst_tap") in out


def test_an_absent_member_is_a_package_with_no_devices(tmp_path):
    path = write_source(tmp_path, MACROS)
    code, out = _check(path, "--package", str(_package(tmp_path, member=None)))
    assert code == 1
    assert NO_DEVICE.format(id="C1", device="cap_cmim", names="none") in out


def test_an_entry_id_a_die_uses_is_refused(tmp_path):
    text = MACROS.replace("{id: C2, device: cap_cmim}", "{id: U1, device: cap_cmim}")
    path = write_source(tmp_path, text)
    code, out = _check(path, "--package", str(_package(tmp_path)))
    assert code == 1
    assert ID_USED.format(id="U1", line=_line_of(text, "{id: U1, die:")) in out


# J4. Entries and no package.

def test_entries_and_no_package_are_refused_naming_the_option(tmp_path):
    path = write_source(tmp_path, MACROS)
    code, out = _check(path)
    assert code == 1 and NO_PACKAGE in out


@pytest.mark.parametrize("content, reason", [
    (b'{"schema_version": "1.5", "carrier_devices": [1]}', "has carrier_devices that is not an object of devices"),
    (b'{"schema_version": "1.5", "carrier_devices": {"cap_cmim": {"terminals": ["PLUS"], "params": {}}}}',
     "has carrier_devices.cap_cmim.terminals that is not an object of terminal names"),
    (b'{"schema_version": "1.5", "carrier_devices": {"cap_cmim": {"terminals": {"PLUS": {}}, "params": {"w": 1}}}}',
     "has carrier_devices.cap_cmim.params that is not an object of parameters with defaults"),
], ids=["member-not-an-object", "terminals", "params"])
def test_a_package_the_checker_cannot_read_is_one_refusal(tmp_path, content, reason):
    path = write_source(tmp_path, MACROS)
    _manifest(tmp_path).write_bytes(content)
    root = tmp_path / "package"
    code, out = _check(path, "--package", str(root))
    assert code == 1
    head, _, tail = UNREADABLE_PACKAGE.partition("{reason}")
    assert (head.format(root=root, manifest=MANIFEST) + reason in out
            and tail.format(root=root) in out)


@pytest.mark.parametrize("stated, said", [
    ({"schema_version": None}, "missing required key: schema_version"),
    ({"schema_version": "3.0"}, "3.0"),
    ({"schema_version": "2.1", "requires_reader": "2.1"},
     "this package needs a reader of schema 2.1 or later, and this tool reads up to 2.0")],
    ids=["no version", "a later major", "for a newer reader"])
def test_a_package_of_a_version_not_read_here_is_refused(tmp_path, stated, said):
    root = _package(tmp_path)
    manifest = _manifest(tmp_path)
    document = {**json.loads(manifest.read_text(encoding="utf-8")), **stated}
    manifest.write_text(json.dumps({key: value for key, value in document.items()
                                    if value is not None}), encoding="utf-8")
    code, out = _check(write_source(tmp_path, MACROS), "--package", str(root))
    assert code == 1 and str(manifest) in out and said in out


REFUSED = json.loads((Path(__file__).resolve().parents[2] / "conformance" / "fixtures"
                      / "technology_manifest_cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", REFUSED["cases"], ids=[c["name"] for c in REFUSED["cases"]])
def test_a_package_is_refused_in_the_words_of_every_tool(tmp_path, case):
    """The cases every tool that opens a package runs."""
    manifest = _manifest(tmp_path)
    old, new = case["replace"]
    manifest.write_text(REFUSED["base"], encoding="utf-8")
    assert checked.read_package_devices(tmp_path / "package")[1] is None
    manifest.write_text(REFUSED["base"].replace(old, new), encoding="utf-8")
    devices, refused = checked.read_package_devices(tmp_path / "package")
    assert devices is None and refused.message == f"{manifest}{case['refused']}"


@pytest.mark.parametrize("content", [b"\xff\xfe", b"{not json", b"[1, 2]"])
def test_a_manifest_that_is_no_json_object_is_one_refusal(tmp_path, content):
    manifest = _manifest(tmp_path)
    manifest.write_bytes(content)
    code, out = _check(write_source(tmp_path, MACROS), "--package", str(tmp_path / "package"))
    assert code == 1 and f"{manifest}: " in out


@pytest.mark.parametrize("version", ["1.6", "2.1"])
def test_a_package_of_a_newer_minor_is_read_with_a_note(tmp_path, version, recwarn):
    root = _package(tmp_path)
    manifest = _manifest(tmp_path)
    stated = ({"assembly_rules": "adk", "outline_layer": "Outline"} if version[0] == "2" else {})
    manifest.write_text(json.dumps({**json.loads(manifest.read_text(encoding="utf-8")),
                                    "schema_version": version, **stated}), encoding="utf-8")
    devices, refused = checked.read_package_devices(root)
    assert refused is None and [n.code for n in devices.notes] == ["package_newer_than_reader"]
    assert devices.notes[0].note and str(manifest) in devices.notes[0].message
    code, out = _check(write_source(tmp_path, MACROS), "--package", str(root))
    assert code == 0 and "note: " + devices.notes[0].message in out
    assert not recwarn.list


def test_a_manifest_outside_the_package_is_not_the_packages(tmp_path):
    root, manifest = _package(tmp_path), _manifest(tmp_path)
    manifest.rename(tmp_path / "elsewhere.json")
    manifest.symlink_to(tmp_path / "elsewhere.json")
    devices, refused = checked.read_package_devices(root)
    assert devices is None and refused.message == (
        f"{manifest} leads out of the package root through a link; the manifest is part of the "
        "package it describes")


def test_a_manifest_that_is_a_link_to_itself_is_refused(tmp_path):
    root, manifest = _package(tmp_path), _manifest(tmp_path)
    manifest.unlink()
    manifest.symlink_to(manifest)
    devices, refused = checked.read_package_devices(root)
    assert devices is None and "cannot be read" in refused.message
    assert str(root) in refused.message


def test_a_package_that_states_every_key_to_obey_is_read(tmp_path):
    """Red when the format gains a key a tool must obey: look at what it means for this
    reader, then name it there."""
    from chiplet_system_description._vendor.chiplet_format_io import (
        technology_package_version as library)
    assert set(checked.OBEYED_KEYS) == set(library.OBEYED_KEYS)
    manifest = _manifest(tmp_path)
    _package(tmp_path)
    manifest.write_text(json.dumps({
        **json.loads(manifest.read_text(encoding="utf-8")), "schema_version": "2.0",
        "assembly_rules": {"path": "rules.json"}, "outline_layer": "Outline",
        "adapters": {"interposer": "a", "interconnect": "b"},
        "attach": {"methods": ["bump"], "landings": {"bump": {
            "pad_metal_shape": "circle", "passivation_opening_shape": "square"}}}}),
        encoding="utf-8")
    assert _check(write_source(tmp_path, MACROS), "--package", str(tmp_path / "package"))[0] == 0


def test_the_package_root_is_read_through_its_manifest(tmp_path):
    path = write_source(tmp_path, MACROS)
    code, out = _check(path, "--package", str(_package(tmp_path)))
    assert code == 0, out


def test_a_package_root_with_no_manifest_is_one_refusal(tmp_path):
    path = write_source(tmp_path, MACROS)
    root = tmp_path / "package"
    root.mkdir()
    code, out = _check(path, "--package", str(root))
    assert code == 1
    head, _, _ = UNREADABLE_PACKAGE.partition("{reason}")
    assert head.format(root=root, manifest=MANIFEST) + "cannot be read" in out


def test_the_manifest_path_is_the_validators():
    """The checker finds the manifest where the reference validator does; the
    vendored reader does not carry the validator, so the path is held here."""
    from chiplet_system_description.source.checked import MANIFEST_PATH

    validator = PACKAGE_ROOT.parent / "reference/python/chiplet_format_io/technology_package.py"
    assert MANIFEST_PATH == MANIFEST
    assert f'MANIFEST_PATH = PurePosixPath("{MANIFEST}")' in validator.read_text(encoding="utf-8")


def test_the_manifest_given_as_the_package_is_refused_naming_the_root(tmp_path):
    path = write_source(tmp_path, MACROS)
    manifest = _package(tmp_path) / MANIFEST
    code, out = _check(path, "--package", str(manifest))
    assert code == 1 and PACKAGE_IS_FILE.format(root=manifest) in out


# J5. A file with no entry reads as it did.

#: Where the spec's .chiplet files live, read with a fixed glob: the frozen
#: readers' own copies are left out.
SOURCE_GLOBS = ("examples/**/*.chiplet", "conformance/**/*.chiplet", "description/**/*.chiplet",
                "docs/**/*.chiplet")


def _no_entry_sources():
    spec = PACKAGE_ROOT.parent
    found = {p.relative_to(spec).as_posix() for pattern in SOURCE_GLOBS for p in spec.glob(pattern)}
    return sorted(p for p in found if "/fixtures/reader_1_" not in p)


def _is_source(path: Path) -> bool:
    """A document with a top-level system block: what entries are written in.
    An assembly's reading moves with the reader's minor, not with entries."""
    import yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - a file that does not parse is no source
        return False
    return isinstance(data, dict) and "system" in data


def test_a_file_with_no_entry_checks_as_it_did_and_keeps_its_floor():
    import yaml

    golden = json.loads((PACKAGE_ROOT / "tests" / "fixtures" / "macros" /
                         "no_entry_reads.json").read_text())
    now = {}
    sources = [rel for rel in _no_entry_sources() if _is_source(PACKAGE_ROOT.parent / rel)]
    unknown = [rel for rel in sources if rel not in golden]
    assert unknown == [], (f"source files not in the frozen reads, {unknown}: a new source "
                           "is read here only once its read at the base is recorded")
    golden = {rel: golden[rel] for rel in sources}
    for rel in sources:
        path = PACKAGE_ROOT.parent / rel
        out = io.StringIO()
        code = main(["check", "--json", str(path)], out=out)
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            floor = cfio.content_format_floor(data) if isinstance(data, dict) else None
        except Exception as exc:  # noqa: BLE001 - recorded, as at the base
            floor = f"unreadable: {type(exc).__name__}"
        # The minor this reader implements moves with the release; a message
        # that names it reads it as <implemented>.
        findings = (out.getvalue().replace(str(PACKAGE_ROOT.parent), "<spec>")
                    .replace(f"(e.g. '{IMPLEMENTED}')", "(e.g. '<implemented>')"))
        # The reads were recorded before a finding's row gave its code.
        rows = [{key: value for key, value in row.items() if key != "code"}
                for row in json.loads(findings)["findings"]]
        now[rel] = [code, rows, floor]
    assert now == golden


# J6. The writer stamps 1.6 and requires_reader only on a file with an entry.

def test_the_writer_stamps_1_6_and_requires_reader_only_with_an_entry(tmp_path):
    from chiplet_system_description.source.document import MacroItem
    from chiplet_system_description.source.writer import dumps_source

    source = read_source(write_source(tmp_path, SOURCE))
    plain = dumps_source(name="two_die", carrier=source.carrier, dies=source.dies,
                         interposer_adapter="intm4tm2")
    assert "requires_reader" not in plain and 'format_version: "1.6"' not in plain
    with_entry = dumps_source(name="two_die", carrier=source.carrier, dies=source.dies,
                              interposer_adapter="intm4tm2",
                              macros=[MacroItem("C1", "cap_cmim", {"w": 10.0}, None, 0, 0)])
    assert 'format_version: "1.6"' in with_entry
    assert 'requires_reader: "1.6"' in with_entry


# J7. Readers before 1.6 refuse the file; a 1.6 reader refuses a newer one.

def test_the_1_3_reader_refuses_a_file_with_entries_at_its_root_key(tmp_path):
    path = write_source(tmp_path, MACROS)
    code = ("import json, sys, warnings\nwarnings.simplefilter('ignore')\n"
            "from chiplet_system_description.source import check_text\n"
            "import chiplet_system_description as package\n"
            "_, found = check_text(open(sys.argv[1]).read())\n"
            "print(json.dumps([package.__file__, [f.message for f in found if not f.note]]))\n")
    _, refused = json.loads(run_frozen(READER_1_3, code, str(path), cwd=tmp_path))
    assert any("'requires_reader' is not one" in message for message in refused), refused


def test_a_requires_reader_above_this_reader_is_refused(tmp_path):
    # A file stamped 1.9 that states 1.9: the case this refusal is for.
    text = MACROS.replace('format_version: "1.6"\nrequires_reader: "1.6"',
                          'format_version: "1.9"\nrequires_reader: "1.9"')
    path = write_source(tmp_path, text)
    code, out = _check(path, "--package", str(_package(tmp_path)))
    assert code == 1
    assert NEWER_READER.format(needed="1.9", implements="1.8") in out


def test_a_requires_reader_above_the_files_format_version_is_refused(tmp_path):
    text = MACROS.replace('requires_reader: "1.6"', 'requires_reader: "1.7"')
    path = write_source(tmp_path, text)
    code, out = _check(path, "--tier", "0")
    assert code == 1
    line = _line_of(text, "requires_reader")
    assert f"{line}: " + ABOVE_FORMAT.format(value="1.7", format_version="1.6") in out
    # Not the advice to read it with a newer reader, which would refuse it too.
    assert "read it with a newer" not in out


def test_entries_with_a_requires_reader_below_their_minor_are_refused(tmp_path):
    text = MACROS.replace('requires_reader: "1.6"', 'requires_reader: "1.5"')
    path = write_source(tmp_path, text)
    code, out = _check(path, "--tier", "0")
    assert code == 1
    line = _line_of(text, "requires_reader")
    assert f"{line}: " + BELOW_ENTRIES.format(need="1.6", value="1.5") in out


def test_a_requires_reader_below_the_entries_minor_is_accepted_with_no_entry(tmp_path):
    text = SOURCE.replace('format_version: "1.1"', 'format_version: "1.6"\nrequires_reader: "1.5"')
    path = write_source(tmp_path, text)
    code, out = _check(path, "--tier", "0")
    assert code == 0, out


def test_a_malformed_requires_reader_is_refused(tmp_path):
    text = MACROS.replace('requires_reader: "1.6"', "requires_reader: soon")
    path = write_source(tmp_path, text)
    code, out = _check(path, "--package", str(_package(tmp_path)))
    assert code == 1 and MALFORMED.format(value="soon") in out


def test_a_requires_reader_with_no_entry_is_accepted(tmp_path):
    text = SOURCE.replace('format_version: "1.1"', 'format_version: "1.6"\nrequires_reader: "1.6"')
    code, out = _check(write_source(tmp_path, text))
    assert code == 0, out


# J9. The reserved macro kind.

def test_the_macro_kind_is_refused(tmp_path):
    text = MACROS.replace("{id: C2, device: cap_cmim}", "{id: C2, macro: some_block}")
    path = write_source(tmp_path, text)
    code, out = _check(path, "--package", str(_package(tmp_path)))
    assert code == 1 and MACRO_KIND.format(id="C2") in out


# J10. No silent drop: every command that does not handle entries refuses the file.

def _refusal_of(command: str, path: Path, tmp_path: Path) -> str:
    from chiplet_system_description.source.edit import table_edits
    from chiplet_system_description.source.lift import Wanted, item_edits
    from chiplet_system_description.source.supply import supply_pins

    calls = {
        "supply pins": lambda: supply_pins(path),
        "lift": lambda: item_edits(read_source(path), Wanted({}, {}, [], []), None),
        "edit": lambda: table_edits(path.read_bytes(), path=path, resolver=Resolver(),
                                    table=b"die,pin,net\n", table_name="pins.csv"),
    }
    with pytest.raises(Exception) as refused:
        calls[command]()
    return str(refused.value)


def test_what_a_sheet_changes_asks_for_the_package_of_a_file_with_entries(tmp_path):
    from chiplet_system_description.source.compare import composition_changes, net_changes

    path = write_source(tmp_path / "with", MACROS)
    plain = write_source(tmp_path / "without", SOURCE)
    for changes in (net_changes, composition_changes):
        for sides in ((path, plain), (plain, path)):
            with pytest.raises(SourceError) as refused:
                changes(*sides)
            assert [(f.message, f.code) for f in refused.value.findings] == [
                (NO_PACKAGE, "package_not_given")]


def test_a_classic_sheet_is_not_written_into_a_file_that_wires_entries(tmp_path):
    from chiplet_system_description.source.edit import classic_edits

    path = write_source(tmp_path, MACROS)
    with pytest.raises(EditRefused) as refused:
        classic_edits(path.read_bytes(), path=path, form=tmp_path / "no_form.json")
    assert {f.code for f in refused.value.findings} == {"device_wired"}


@pytest.mark.parametrize("command", COMMANDS)
def test_a_command_that_does_not_handle_entries_refuses_the_file(tmp_path, command):
    path = write_source(tmp_path, MACROS)
    said = _refusal_of(command, path, tmp_path)
    assert NOT_HANDLED.format(command=command, ids="C1, C2, X1, T1") in said
    # The command's own sentence, alone: not "does not read as a source", which is false here,
    # and not the --package advice, which the command cannot take.
    assert "does not read as a source" not in said and "--package" not in said


def test_an_entry_parameter_the_device_lacks_is_refused(tmp_path):
    text = MACROS.replace("params: {w: 10.0}", "params: {ww: 10.0}")
    path = write_source(tmp_path, text)
    code, out = _check(path, "--package", str(_package(tmp_path)))
    assert code == 1
    assert UNKNOWN_PARAM.format(id="C1", device="cap_cmim", name="ww", names="w, l, m") in out


def test_entries_without_requires_reader_are_refused_at_tier_0(tmp_path):
    text = MACROS.replace('requires_reader: "1.6"\n', "")
    path = write_source(tmp_path, text)
    code, out = _check(path, "--tier", "0")
    assert code == 1 and NO_REQUIRES_READER.format(minor="1.6") in out


def test_an_entry_turned_and_not_placed_is_refused_as_a_die_is(tmp_path):
    text = MACROS.replace("{id: C2, device: cap_cmim}", "{id: C2, device: cap_cmim, rotation: 90}")
    path = write_source(tmp_path, text)
    code, out = _check(path, "--package", str(_package(tmp_path)))
    assert code == 1 and "macros: C2" in out and "rotation" in out


def test_a_package_row_with_no_params_is_the_one_refusal(tmp_path):
    path = write_source(tmp_path, MACROS)
    _manifest(tmp_path).write_text(
        json.dumps({"schema_version": "1.5",
                    "carrier_devices": {"cap_cmim": {"terminals": {"PLUS": {}}}}}))
    root = tmp_path / "package"
    code, out = _check(path, "--package", str(root))
    assert code == 1
    head, _, _ = UNREADABLE_PACKAGE.partition("{reason}")
    assert head.format(root=root, manifest=MANIFEST) + (
        "has carrier_devices.cap_cmim.params that is not an object of parameters with defaults"
    ) in out


def test_the_package_option_says_what_it_takes(capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "300")
    with pytest.raises(SystemExit):
        main(["check", "--help"])
    shown = capsys.readouterr().out
    assert PACKAGE_HELP in shown and "--package PACKAGE_ROOT" in shown


# J11 (M4). The engine names no device.

#: The device names the fixtures use, which no engine code may name.
DEVICE_NAMES = ("cmim", "tst_shunt", "tst_tap")


def _naming(src: Path):
    """Each (file, name) where a Python file under ``src`` names a device."""
    files = sorted(src.rglob("*.py"))
    assert files, f"no Python file under {src}: the scan would read nothing"
    return [(f.relative_to(src).as_posix(), name) for f in files
            for name in DEVICE_NAMES if name in f.read_text(encoding="utf-8").lower()]


def test_the_reader_names_no_device():
    assert _naming(PACKAGE_ROOT / "src") == []


def test_the_device_name_scan_finds_a_planted_name(tmp_path):
    """The scan can go red: a copy of src with one device name planted is caught."""
    import shutil

    copy = tmp_path / "src"
    shutil.copytree(PACKAGE_ROOT / "src", copy, ignore=shutil.ignore_patterns("__pycache__"))
    planted = copy / "chiplet_system_description" / "source" / "plan_entries.py"
    planted.write_text(planted.read_text(encoding="utf-8") + "\n# tst_shunt\n", encoding="utf-8")
    assert _naming(copy) == [("chiplet_system_description/source/plan_entries.py", "tst_shunt")]


def test_a_device_with_no_parameters_says_none(tmp_path):
    devices = {**DEVICES, "tst_bare": {"pcell": {"library": "Synthetic", "cell": "bare"},
                                       "terminals": {"A": {"layer": "R1"}}, "params": {}}}
    text = MACROS.replace("{id: C2, device: cap_cmim}",
                          "{id: C2, device: tst_bare, params: {w: 1}}")
    path = write_source(tmp_path, text)
    code, out = _check(path, "--package", str(_package(tmp_path, member=devices)))
    assert code == 1
    assert UNKNOWN_PARAM.format(id="C2", device="tst_bare", name="w", names="none") in out


def test_the_writer_refuses_an_entry_turned_and_not_placed(tmp_path):
    from chiplet_system_description.source.document import MacroItem
    from chiplet_system_description.source.writer import dumps_source

    source = read_source(write_source(tmp_path, SOURCE))
    with pytest.raises(ValueError, match="rotation"):
        dumps_source(name="two_die", carrier=source.carrier, dies=source.dies,
                     interposer_adapter="intm4tm2",
                     macros=[MacroItem("C1", "cap_cmim", {}, None, 90, 0)])


@pytest.mark.parametrize("derived, units, letter, metal", [
    ({"F"}, {}, "C", True), ({"H", "ohm"}, {}, "L", True), ({"ohm"}, {}, "R", False),
    ({"ohm"}, {"l": "H"}, "L", True), (set(), {"w": "um"}, None, True)])
def test_the_short_check_and_the_reference_know_a_device_by_one_rule(derived, units, letter, metal):
    device = CarrierDevice("d", {}, {}, units, None, frozenset(derived))
    assert (device.letter, device.is_metal) == (letter, metal)
