# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""``chiplet-system-description show --json --json-out FILE``: the show document
written to a file as well, as a task reads it.

Outcome space, written before the code. The record holds stdout's bytes on
every exit that prints a document (0, a clean source; 1, a refused one or one
that cannot be read), and the exit does not change. A path that cannot hold
the record is a usage error (exit 2) before the source is read, and nothing is
written. A record that cannot be written is exit 3: stdout still has the
document, stderr says why, and a file already at the path keeps its bytes.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import stat

import pytest

from chiplet_system_description.source import check, record_path
from chiplet_system_description.source.check import main

from tests.source_dies import SOURCE, write_source

#: The approved texts, byte for byte.
JSON_OUT_HELP = ("write the same chiplet_system.show document to FILE as well, whether the source "
                 "reads clean or is refused; FILE is replaced whole, never left half-written. A "
                 "usage error (exit 2), or a record that cannot be written (exit 3), writes no "
                 "record, so read the exit code before the file")
IS_SOURCE = "--json-out {} is the .chiplet show reads; name a separate file for the record"
EMPTY = "--json-out is empty; name the file the record is written to"
FOLDER = "--json-out {} is a folder; name a file in it for the record"
NO_FOLDER = ("--json-out {}: the folder {} does not exist; create it, or name a file in a folder "
             "that exists")
UNWRITABLE = ("--json-out {}: the folder {} cannot be written to; name a file in a folder you "
              "can write to")
NAME_TOO_LONG = ("--json-out {}: the name is {} bytes long, and the folder {} allows at most {} "
                 "bytes; name a shorter file")
NOT_A_FILE = ("--json-out {}: this is not a regular file (a device, a pipe or a socket); name a "
              "regular file for the record, or leave --json-out out")
NOT_WRITTEN = ("chiplet-system-description show: the record {} was not written ({}); the "
               "document is on stdout only")
EXIT_3 = ("Exit 3 (show --json-out only): the document was made and printed, but the record "
          "could not be written; a file already at that path keeps its bytes.")
USAGE = "chiplet-system-description show: error: "


def _show(*args):
    out = io.StringIO()
    code = main(["show", "--json", *args], out=out)
    return code, out.getvalue()


def _usage(capsys, *args):
    out = io.StringIO()
    with pytest.raises(SystemExit) as info:
        main(["show", "--json", *args], out=out)
    said = capsys.readouterr()
    assert info.value.code == 2 and out.getvalue() == "" and said.out == ""
    return said.err.splitlines()[-1]


def _parts(folder):
    return sorted(p.name for p in folder.iterdir() if p.name.startswith("."))


# J1. Same document, same exit.

@pytest.mark.parametrize("case", ["clean", "refused", "unreadable"])
def test_the_record_holds_stdouts_bytes_and_the_exit_is_unchanged(tmp_path, case):
    path = tmp_path / "system.chiplet"
    if case == "unreadable":
        path.write_bytes(SOURCE.encode("utf-8").replace(b"two_die", b"two_\xffdie"))
    else:
        write_source(tmp_path, SOURCE if case == "clean" else SOURCE.replace("die: dies/ECHO",
                                                                             "die: dies/NOPE"))
    code, printed = _show(str(path))
    record = tmp_path / "out" / "show.json"
    record.parent.mkdir()
    assert _show("--json-out", str(record), str(path)) == (code, printed)
    assert record.read_text(encoding="utf-8") == printed
    document = json.loads(printed)
    assert code == {"clean": 0, "refused": 1, "unreadable": 1}[case]
    if case == "unreadable":
        assert document["source_sha256"] is None
    else:
        assert document["source_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()


# J2. Refusals, before the source is read.

def test_a_record_path_that_cannot_hold_the_record_is_a_usage_error(tmp_path, capsys,
                                                                    monkeypatch):
    path = write_source(tmp_path)
    source = path.read_bytes()
    monkeypatch.chdir(tmp_path)
    (tmp_path / "out").mkdir()
    cases = [
        ("", EMPTY),
        (str(tmp_path / "out"), FOLDER.format(tmp_path / "out")),
        (str(tmp_path / "nowhere" / "r.json"),
         NO_FOLDER.format(tmp_path / "nowhere" / "r.json", tmp_path / "nowhere")),
        (str(path), IS_SOURCE.format(path)),
        ("./" + path.name, IS_SOURCE.format("./" + path.name)),
    ]
    for record, text in cases:
        assert _usage(capsys, "--json-out", record, str(path)) == USAGE + text, record
    assert path.read_bytes() == source
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == []


def check_record_extra():
    """What the record's temporary name adds to its own, from the module."""
    return record_path.PART_NAME_EXTRA


def test_a_record_that_is_the_source_through_a_link_is_refused(tmp_path, capsys):
    path = write_source(tmp_path)
    link = tmp_path / "link.chiplet"
    link.symlink_to(path)
    mode = stat.S_IMODE(path.stat().st_mode)
    assert _usage(capsys, "--json-out", str(link), str(path)) == USAGE + IS_SOURCE.format(link)
    assert _usage(capsys, "--json-out", str(path), str(link)) == USAGE + IS_SOURCE.format(path)
    assert stat.S_IMODE(path.stat().st_mode) == mode and path.read_text() == SOURCE


def test_a_name_longer_than_the_folder_allows_is_refused(tmp_path, capsys):
    path = write_source(tmp_path)
    limit = os.pathconf(tmp_path, "PC_NAME_MAX")
    if limit <= 0:
        pytest.fail("the test folder's file system states no name limit")
    allowed = limit - check_record_extra()
    record = tmp_path / ("r" * (allowed + 1))
    said = _usage(capsys, "--json-out", str(record), str(path))
    assert said == USAGE + NAME_TOO_LONG.format(record, allowed + 1, tmp_path, allowed)
    longest = tmp_path / ("r" * allowed)
    code, printed = _show("--json-out", str(longest), str(path))
    assert code == 0 and longest.read_text(encoding="utf-8") == printed
    assert _parts(tmp_path) == []


def test_the_record_path_is_refused_before_the_source_is_read(tmp_path, capsys):
    missing = tmp_path / "missing.chiplet"
    (tmp_path / "out").mkdir()
    said = _usage(capsys, "--json-out", str(tmp_path / "out"), str(missing))
    assert said == USAGE + FOLDER.format(tmp_path / "out")


@pytest.mark.parametrize("kind", ["device", "pipe", "link to a device"])
def test_a_record_path_that_is_not_a_regular_file_is_refused(tmp_path, capsys, monkeypatch,
                                                               kind):
    # Should the check ever let such a path through, the write fails this test
    # before it makes its temporary file beside the record or renames it over
    # the record: as root (a container) that would be /dev itself.
    def no_write(record, text):
        pytest.fail(f"--json-out {record} reached the write; the path check let it through")

    monkeypatch.setattr(record_path, "write_text", no_write)
    path = write_source(tmp_path)
    if kind == "pipe":
        record = tmp_path / "pipe"
        os.mkfifo(record)
    elif kind == "link to a device":
        record = tmp_path / "null.json"
        record.symlink_to(os.devnull)
    else:
        record = os.devnull
    said = _usage(capsys, "--json-out", str(record), str(path))
    assert said == USAGE + NOT_A_FILE.format(record)
    assert not stat.S_ISREG(os.stat(record).st_mode)
    assert _parts(tmp_path) == []


@pytest.mark.parametrize("how", ["read-only", "hidden"])
def test_a_folder_that_cannot_be_written_is_refused(tmp_path, capsys, how):
    if os.geteuid() == 0:
        pytest.skip("root ignores file modes, so a read-only folder cannot be refused")
    path = write_source(tmp_path)
    shut = tmp_path / "shut"
    folder = shut / "in" if how == "hidden" else shut
    folder.mkdir(parents=True)
    existing = folder / "r.json"
    existing.write_text("old\n")
    shut.chmod(0o000 if how == "hidden" else 0o555)
    try:
        said = _usage(capsys, "--json-out", str(existing), str(path))
    finally:
        shut.chmod(0o755)
    assert said == USAGE + UNWRITABLE.format(existing, folder)
    assert existing.read_text() == "old\n"


# J3. Whole or untouched.

def test_a_record_already_there_is_replaced_whole(tmp_path):
    path = write_source(tmp_path)
    record = tmp_path / "out.json"
    record.write_text("x" * 100000)
    code, printed = _show("--json-out", str(record), str(path))
    assert code == 0 and record.read_text(encoding="utf-8") == printed
    assert _parts(tmp_path) == []


def test_a_record_that_cannot_be_written_is_exit_3_and_the_old_file_stays(tmp_path, capsys,
                                                                         monkeypatch):
    path = write_source(tmp_path)
    folder = tmp_path / "out"
    folder.mkdir()
    record = folder / "show.json"
    record.write_text("old\n")
    replace = os.replace

    def no_rename(src, dst, *args, **kwargs):
        if os.fspath(dst) == str(record):
            raise OSError(28, "No space left on device")
        return replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "replace", no_rename)
    code, printed = _show(str(path))
    capsys.readouterr()
    assert _show("--json-out", str(record), str(path)) == (3, printed)
    said = capsys.readouterr().err.splitlines()
    assert said == [NOT_WRITTEN.format(record, "[Errno 28] No space left on device")]
    assert record.read_text() == "old\n"
    assert sorted(p.name for p in folder.iterdir()) == ["show.json"]


def test_a_folder_that_cannot_be_synced_after_the_rename_still_records(tmp_path, capsys,
                                                                     monkeypatch):
    path = write_source(tmp_path)
    record = tmp_path / "show.json"
    record.write_text("old\n")
    fsync = os.fsync

    def no_folder_sync(handle):
        if stat.S_ISDIR(os.fstat(handle).st_mode):
            raise OSError(5, "Input/output error")
        return fsync(handle)

    code, printed = _show(str(path))
    capsys.readouterr()
    monkeypatch.setattr(os, "fsync", no_folder_sync)
    assert _show("--json-out", str(record), str(path)) == (code, printed)
    assert capsys.readouterr().err == ""
    assert record.read_text(encoding="utf-8") == printed
    assert _parts(tmp_path) == []


# The texts.

def test_the_help_and_the_exits_are_the_approved_ones():
    import argparse
    parser = check._parser()
    (sub,) = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    assert sub.choices["show"]._option_string_actions["--json-out"].help == JSON_OUT_HELP
    assert EXIT_3 in " ".join(check.__doc__.split())
