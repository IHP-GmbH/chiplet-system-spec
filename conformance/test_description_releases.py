# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The description's release moves when the reader it ships moves.

``fixtures/description_releases.json`` holds one row per description release: the
release and the release of the reader vendored in it. The last row must be the
tree's, and each row's release is above the one before it, so a reader release
that is vendored under an unmoved description release has no row to stand on. A
row edited in place is not seen here; a review sees it. A description release may
move over an unchanged reader (docs/VERSION_POLICY.md, "Description releases").
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROWS = ROOT / "conformance" / "fixtures" / "description_releases.json"
PACKAGE = ROOT / "description" / "src" / "chiplet_system_description"
POLICY = ROOT / "docs" / "VERSION_POLICY.md"
RELEASE = re.compile(r'(?m)^__version__ = "([0-9.]+)"$')


def _release(package: Path) -> str:
    found = RELEASE.findall((package / "__init__.py").read_text(encoding="utf-8"))
    assert len(found) == 1, f"{package} states its release on {len(found)} lines, not on one"
    return found[0]


def _tree():
    return {"release": _release(PACKAGE),
            "reader": _release(PACKAGE / "_vendor" / "chiplet_format_io")}


def _rows():
    return json.loads(ROWS.read_text(encoding="utf-8"))["releases"]


def _order(release):
    return tuple(int(part) for part in release.split("."))


def _wrong(rows, now):
    """What is wrong with ``rows`` for a tree that states ``now``, or None."""
    for before, after in zip(rows, rows[1:]):
        if _order(after["release"]) <= _order(before["release"]):
            return (f"the row of release {after['release']} follows that of {before['release']}: "
                    "each description release has one row, above the one before it")
    last = rows[-1]
    if last == now:
        return None
    if _order(now["release"]) <= _order(last["release"]):
        return (f"description {last['release']} shipped reader {last['reader']}, and this tree "
                f"ships reader {now['reader']} as {now['release']}: move the description's "
                "release above that one, and run this again for the row to add")
    return f"add the row of the new release to {ROWS.name}: {json.dumps(now)}"


def test_the_last_row_is_the_tree():
    wrong = _wrong(_rows(), _tree())
    assert wrong is None, wrong


def test_a_reader_release_moves_the_description_release():
    now = {**_tree(), "reader": "99.0.0"}
    assert "move the description's release" in _wrong(_rows(), now)
    # A row of its own does not stand in for the move.
    assert "has one row" in _wrong([*_rows(), now], now)
    moved = {**now, "release": "99.0.0"}
    assert "add the row of the new release" in _wrong(_rows(), moved)
    assert _wrong([*_rows(), moved], moved) is None


def test_the_description_release_may_move_alone():
    moved = {**_tree(), "release": "99.0.0"}
    assert _wrong([*_rows(), moved], moved) is None


def test_each_release_has_its_row_in_the_policy():
    section = POLICY.read_text(encoding="utf-8").split("\n## Description releases\n")[1]
    listed = re.findall(r"(?m)^\| ([0-9.]+) \|", section.split("\n## ")[0])
    assert listed == [row["release"] for row in reversed(_rows())]
