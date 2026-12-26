# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The reader's release moves when what the reader ships changes, and only then.

``fixtures/reader_release_bytes.json`` holds one row per reader release: the
release and one digest over the files the reader ships, without the line in
each reference that states the release. So the last row must be the tree's, each
row's release is above the one before it, and a release that moved over
unchanged files is two neighbouring rows with one digest. A row edited in place
is not seen here; a review sees it. Which files those are is docs/VERSION_POLICY.md, "Reader releases".
"""
import ast
import hashlib
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ROWS = ROOT / "conformance" / "fixtures" / "reader_release_bytes.json"
MODULE = "reference/python/chiplet_format_io"
SETUP = "reference/python/setup.py"
#: The one line of each reference that states the release, the release its group.
RELEASE_LINES = {
    f"{MODULE}/__init__.py": rb'(?m)^__version__ = "([0-9.]*)"\n',
    "reference/cpp/include/chiplet_format_io/chiplet_format_io.hpp":
        rb'(?m)^inline constexpr const char\* READER_RELEASE = "([0-9.]*)";\n',
}


def _shipped_schemas(setup: bytes):
    """The schemas the reader's build copies into the package, as it lists them."""
    for node in ast.parse(setup).body:
        if isinstance(node, ast.Assign) and [getattr(t, "id", "") for t in node.targets] == [
                "SCHEMAS"]:
            return [f"schemas/{name}" for name in ast.literal_eval(node.value)]
    raise AssertionError(f"{SETUP} has no SCHEMAS list")


def _shipped():
    """Every file the reader ships, by its path in this repository."""
    paths = [p.relative_to(ROOT).as_posix() for folder, pattern in (
        (MODULE, "*.py"), ("reference/cpp/include", "**/*.hpp"), ("reference/cpp/src", "**/*.cpp"))
             for p in (ROOT / folder).glob(pattern)]
    paths += _shipped_schemas((ROOT / SETUP).read_bytes())
    return {path: (ROOT / path).read_bytes() for path in paths}


def _digest(files) -> str:
    """One digest over ``files`` with their release lines taken out."""
    total = hashlib.sha256()
    for path in sorted(files):
        data = files[path]
        if path in RELEASE_LINES:
            data, found = re.subn(RELEASE_LINES[path], b"", data)
            assert found == 1, f"{path} states its release on {found} lines, not on one"
        total.update(f"{path}\0{hashlib.sha256(data).hexdigest()}\n".encode())
    return total.hexdigest()


def _row(files):
    digest = _digest(files)
    path = f"{MODULE}/__init__.py"
    return {"release": re.search(RELEASE_LINES[path], files[path])[1].decode(), "digest": digest}


def _order(row):
    return tuple(int(part) for part in row["release"].split("."))


def _wrong(rows, files):
    """What is wrong with ``rows`` for a tree that holds ``files``, or None."""
    for before, after in zip(rows, rows[1:]):
        if _order(after) <= _order(before):
            return (f"the row of release {after['release']} follows that of {before['release']}: "
                    "each reader release has one row, above the one before it")
        if before["digest"] == after["digest"]:
            return (f"release {after['release']} ships what {before['release']} shipped: the "
                    "reader did not change, so its release does not move")
    now = _row(files)
    if rows[-1] == now:
        return None
    if _order(now) <= _order(rows[-1]):
        return (f"the reader is not what release {rows[-1]['release']} shipped: move its release "
                "above that one, in both references, and run this again for the row to add")
    return f"add the row of the new release to {ROWS.name}: {json.dumps(now)}"


def _rows():
    return json.loads(ROWS.read_text(encoding="utf-8"))["releases"]


def _moved(files, release):
    """``files`` with the release line of each reference at ``release``."""
    out = dict(files)
    for path, line in RELEASE_LINES.items():
        out[path] = re.sub(line, lambda m: m[0].replace(m[1], release.encode()), out[path])
    return out


def test_the_last_row_is_the_tree_and_no_release_moved_alone():
    wrong = _wrong(_rows(), _shipped())
    assert wrong is None, wrong


def test_the_files_are_the_ones_the_reader_ships():
    files = _shipped()
    assert set(RELEASE_LINES) < set(files)
    assert "reference/cpp/src/chiplet_format_io.cpp" in files
    assert "schemas/chiplet.schema.json" in files
    assert not [path for path in files if "/tests/" in path or path.endswith(".md")]


def test_a_release_that_moves_alone_is_refused():
    files = _moved(_shipped(), "99.0.0")
    assert "does not move" in _wrong([*_rows(), _row(files)], files)


@pytest.mark.parametrize("path", [f"{MODULE}/pins.py", "schemas/pins.schema.json",
                                  "reference/cpp/src/chiplet_format_io.cpp"])
def test_a_changed_file_moves_the_release(path):
    files = _shipped()
    files[path] += b"\n"
    assert "move its release" in _wrong(_rows(), files)
    # A row of its own does not stand in for the move.
    assert "has one row" in _wrong([*_rows(), _row(files)], files)
    moved = _moved(files, "99.0.0")
    assert "add the row of the new release" in _wrong(_rows(), moved)
    assert _wrong([*_rows(), _row(moved)], moved) is None


def test_a_release_that_goes_back_is_refused():
    files = _shipped()
    files[f"{MODULE}/pins.py"] += b"\n"
    files = _moved(files, "1.0.0")
    assert "move its release" in _wrong(_rows(), files)
    assert "has one row" in _wrong([*_rows(), _row(files)], files)
