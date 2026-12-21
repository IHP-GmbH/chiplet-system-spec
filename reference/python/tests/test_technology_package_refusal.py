# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The package's check of a carrier device row (``carrier_devices.<d>.refusal``)
run as code the package ships: in an isolated child, with a timeout, its
answer read as JSON. A check that hangs, fails or answers with anything but a
message or None is the package's fault, raised with which of the three; the
caller is never taken down."""
from __future__ import annotations

import os
import textwrap
from decimal import Decimal
from pathlib import Path

import pytest

from chiplet_format_io import technology_package_refusal as refusal_module
from chiplet_format_io.technology_package_refusal import CarrierCheckFault, carrier_refusal

#: A row as the package states it, its check in ``checks/device.py``.
ROW = {
    "pcell": {"library": "L", "cell": "c"},
    "terminals": {"A": {"layer": "M1"}, "B": {"layer": "M2"}},
    "params": {"w": {"unit": "um", "default": 2.0, "min": 1.0},
               "l": {"unit": "um", "default": 3.0, "min": 1.0},
               "m": {"unit": "count", "default": 1, "min": 1}},
    "refusal": {"file": "checks/device.py", "function": "check", "args": ["w", "l"]},
}


def _package(tmp_path, body: str) -> Path:
    """A package root whose check is ``body``, a module with ``check``."""
    root = tmp_path / "package"
    (root / "checks").mkdir(parents=True)
    (root / "checks" / "device.py").write_text(textwrap.dedent(body), encoding="utf-8")
    return root


SAYS_BELOW = """
    def check(w, l):
        if w < 1.5:
            return f"w {w} um is below 1.5 um (l {l} um)"
        return None
"""


def test_a_value_the_check_takes_answers_none(tmp_path):
    assert carrier_refusal(_package(tmp_path, SAYS_BELOW), ROW, {"w": 2.0, "l": 3.0}) is None


def test_a_value_the_check_refuses_answers_its_message_whole(tmp_path):
    assert carrier_refusal(_package(tmp_path, SAYS_BELOW), ROW, {"w": 1.2, "l": 4.0}) == \
        "w 1.2 um is below 1.5 um (l 4.0 um)"


def test_the_args_go_in_the_row_s_order_with_its_defaults_filled(tmp_path):
    root = _package(tmp_path, """
        def check(w, l):
            return f"{w} {l}"
    """)
    assert carrier_refusal(root, ROW, {"l": 7.5}) == "2.0 7.5"


def test_a_row_with_no_check_runs_no_child(tmp_path, monkeypatch):
    def no_child(*args, **kwargs):
        pytest.fail("a row with no refusal started a child")

    monkeypatch.setattr(refusal_module.subprocess, "run", no_child)
    row = {key: value for key, value in ROW.items() if key != "refusal"}
    assert carrier_refusal(tmp_path, row, {"w": 0.1}) is None


def test_the_child_is_isolated_from_the_package_s_folders(tmp_path):
    """A module named as the standard library, planted in the package root and
    beside the check, is never imported: the child runs with -I and loads
    the check by its path."""
    root = _package(tmp_path, """
        import json
        import sys

        def check(w, l):
            return f"{sys.flags.isolated} {getattr(json, 'PLANTED', False)}"
    """)
    for folder in (root, root / "checks"):
        (folder / "json.py").write_text("PLANTED = True\n", encoding="utf-8")
    assert carrier_refusal(root, ROW, {}) == "1 False"


@pytest.mark.parametrize("body, kind, detail", [
    ("import time\ndef check(w, l):\n    time.sleep(30)\n", "timeout", "0.5"),
    ("def check(w, l):\n    return 1 / 0\n", "failed", "ZeroDivisionError: division by zero"),
    ("def check(w, l):\n    print('debug')\n    return None\n", "answer",
     'debug\n{"answer": null}'),
    ("def check(w, l):\n    print('\"x\"')\n    return None\n", "answer",
     '"x"\n{"answer": null}'),
    ("def check(w, l):\n    return 3\n", "answer", "3"),
    ("def check(w, l):\n    return {1}\n", "answer", "{1}"),
    ("def check(w, l):\n    return ''\n", "answer", "''"),
    ("check = 4\n", "failed", "TypeError: 'int' object is not callable"),
    ("from . import limits\n", "failed",
     "ImportError: attempted relative import with no known parent package"),
    ("import helper\n", "failed", "ModuleNotFoundError: No module named 'helper'"),
    ("import sys\nsys.stderr.buffer.write(b'\\xff\\n')\nraise SystemExit(3)\n", "failed", "\ufffd"),
], ids=["a-hang", "a-raise", "a-print-before", "a-quoted-print-before", "a-number", "a-set",
        "an-empty-message", "not-a-function", "a-relative-import", "a-module-beside-it",
        "undecodable-stderr"])
def test_a_check_that_misbehaves_is_the_package_s_fault(tmp_path, body, kind, detail):
    """The check's file stands alone: nothing beside it is on the path, so a
    helper module there cannot be imported."""
    root = _package(tmp_path, body)
    (root / "checks" / "helper.py").write_text("", encoding="utf-8")
    with pytest.raises(CarrierCheckFault) as fault:
        carrier_refusal(root, ROW, {}, timeout=0.5)
    assert (fault.value.kind, fault.value.detail) == (kind, detail)
    assert fault.value.file == Path(os.path.realpath(root)) / "checks" / "device.py"
    assert fault.value.function == "check"


@pytest.mark.parametrize("row, params", [
    (dict(ROW, params={"l": ROW["params"]["l"]}), {}),
    (dict(ROW, refusal={"function": "check", "args": []}), {}),
], ids=["an-arg-with-no-default", "no-file"])
def test_a_row_the_check_cannot_be_called_from_is_the_package_s_fault(tmp_path, row, params):
    with pytest.raises(CarrierCheckFault) as fault:
        carrier_refusal(_package(tmp_path, SAYS_BELOW), row, params)
    assert fault.value.kind == "failed"


def test_a_missing_package_root_is_the_package_s_fault(tmp_path):
    with pytest.raises(CarrierCheckFault) as fault:
        carrier_refusal(tmp_path / "gone", ROW, {})
    assert fault.value.kind == "failed"


def test_a_relative_root_and_decimal_values_are_taken(tmp_path, monkeypatch):
    root = _package(tmp_path, SAYS_BELOW)
    monkeypatch.chdir(tmp_path)
    assert carrier_refusal(Path(root.name), ROW, {"w": Decimal("1.25")}) == \
        "w 1.25 um is below 1.5 um (l 3.0 um)"


def test_a_check_file_outside_the_package_is_the_package_s_fault(tmp_path, monkeypatch):
    def no_child(*args, **kwargs):
        pytest.fail("a check outside the package was run")

    monkeypatch.setattr(refusal_module.subprocess, "run", no_child)
    row = dict(ROW, refusal=dict(ROW["refusal"], file="../outside.py"))
    with pytest.raises(CarrierCheckFault) as fault:
        carrier_refusal(_package(tmp_path, SAYS_BELOW), row, {})
    assert fault.value.kind == "failed" and "not inside the package" in fault.value.detail


def test_a_check_that_reads_stdin_meets_its_end(tmp_path):
    root = _package(tmp_path, """
        import sys

        def check(w, l):
            return f"read {sys.stdin.read()!r}"
    """)
    assert carrier_refusal(root, ROW, {}) == "read ''"
