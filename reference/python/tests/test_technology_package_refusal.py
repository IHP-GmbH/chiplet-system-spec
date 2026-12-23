# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The package's check of a carrier device row (``carrier_devices.<d>.refusal``)
run as code the package ships: in an isolated child, with a timeout, its
answer read as JSON. A check that hangs, fails or answers with anything but a
message or None is the package's fault, raised with which of the three; the
caller is never taken down."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import textwrap
import time
from decimal import Decimal
from pathlib import Path

import pytest

from chiplet_format_io import technology_package_refusal as refusal_module
from chiplet_format_io.technology_package_refusal import (_CHILD, SHOWN_CHARS, CarrierCheckFault,
                                                            carrier_derived, carrier_refusal)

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


def test_the_check_leaves_no_file_in_the_package(tmp_path):
    root = _package(tmp_path, SAYS_BELOW)
    before = sorted(root.rglob("*"))
    assert carrier_refusal(root, ROW, {}) is None
    assert sorted(root.rglob("*")) == before


#: The row with one derived value, computed beside the check.
DERIVED = dict(ROW, derived={"capacitance": {"file": "checks/device.py", "function": "capacitance",
                                      "args": ["w", "l"], "unit": "F"}})


def test_a_derived_value_is_the_function_s_own_number(tmp_path):
    """The arguments go in the row's order and in its units, the defaults filled."""
    root = _package(tmp_path, """
        def capacitance(w, l):
            return 1.5e-15 * w * l + 1e-16 * w
    """)
    assert carrier_derived(root, DERIVED, "capacitance", {"w": Decimal("10")}) == \
        1.5e-15 * 10 * 3 + 1e-16 * 10


@pytest.mark.parametrize("answer", ["0", "-2", "7"])
def test_a_derived_whole_number_is_a_number(tmp_path, answer):
    root = _package(tmp_path, f"def capacitance(w, l):\n    return {answer}\n")
    assert carrier_derived(root, DERIVED, "capacitance", {}) == int(answer)


@pytest.mark.parametrize("body, kind, detail", [
    ("return '7 fF'", "answer", "'7 fF'"),
    ("return None", "answer", "None"),
    ("return True", "answer", "True"),
    ("return float('nan')", "answer", "nan"),
    ("return float('inf')", "answer", "inf"),
    ("return 10 ** 400", "answer", repr(10 ** 400)[:SHOWN_CHARS]),
], ids=["text", "nothing", "a-boolean", "nan", "infinity", "too-large"])
def test_a_derived_value_that_is_no_finite_number_is_the_package_s_fault(
        tmp_path, body, kind, detail):
    root = _package(tmp_path, f"def capacitance(w, l):\n    {body}\n")
    with pytest.raises(CarrierCheckFault) as fault:
        carrier_derived(root, DERIVED, "capacitance", {})
    assert (fault.value.kind, fault.value.detail) == (kind, detail)
    assert fault.value.file == Path(os.path.realpath(root)) / "checks" / "device.py"
    assert fault.value.function == "capacitance"


def test_a_derived_value_the_row_does_not_state_is_a_key_error(tmp_path):
    with pytest.raises(KeyError):
        carrier_derived(_package(tmp_path, SAYS_BELOW), DERIVED, "resistance", {})


#: A check that writes its process id, then the time over and over, and never answers.
BEATS = """
    import os
    import pathlib
    import signal
    import time

    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    here = pathlib.Path(__file__).parent

    def check(w, l):
        (here / "pid.part").write_text(str(os.getpid()))
        (here / "pid.part").rename(here / "pid")
        while True:
            (here / "beat").write_text(str(time.monotonic_ns()))
            time.sleep(0.02)

    capacitance = check
"""

#: A program that asks the package, as a command does.
ASKS = """
import sys
from chiplet_format_io.technology_package_refusal import carrier_derived, carrier_refusal
row = {row!r}
if sys.argv[1] == "refusal":
    carrier_refusal({root!r}, row, {{}}, timeout=60)
else:
    carrier_derived({root!r}, row, "capacitance", {{}}, timeout=60)
"""


def _wait(done, seconds=20.0):
    end = time.monotonic() + seconds
    while not done():
        if time.monotonic() > end:
            return False
        time.sleep(0.02)
    return True


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the kernel's signal is Linux's")
@pytest.mark.parametrize("stop", [signal.SIGTERM, signal.SIGKILL], ids=["term", "kill"])
@pytest.mark.parametrize("asked", ["refusal", "derived"])
def test_a_stopped_caller_leaves_no_check_running(tmp_path, asked, stop):
    """The check is judged by what it still writes, not by its process id: in a
    container an ended orphan may keep its id until something collects it."""
    root = _package(tmp_path, BEATS)
    pid, beat = root / "checks" / "pid", root / "checks" / "beat"
    caller = subprocess.Popen([sys.executable, "-c", ASKS.format(row=DERIVED, root=str(root)),
                               asked], stdin=subprocess.DEVNULL)
    try:
        assert _wait(lambda: pid.exists() and beat.exists()), "the check never started"
        caller.send_signal(stop)
        caller.wait(timeout=20)

        def still():
            before = beat.read_text()
            time.sleep(0.5)
            return beat.read_text() == before

        assert _wait(still, 5.0), "the check still runs after its caller was stopped"
    finally:
        caller.kill()
        caller.wait()
        if pid.exists():
            try:
                os.kill(int(pid.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the kernel's signal is Linux's")
def test_a_check_whose_caller_ended_before_it_could_ask_is_not_run(tmp_path):
    """The caller may end before the child asks the kernel to end with it. The
    child then has another parent than the one it was told, and runs nothing."""
    root = _package(tmp_path, """
        import pathlib
        pathlib.Path(__file__).with_name("RAN").touch()

        def check(w, l):
            return None
    """)
    ran = root / "checks" / "RAN"
    for caller, code in ((os.getpid(), 0), (os.getppid(), 1)):
        done = subprocess.run([sys.executable, "-I", "-B", "-c", _CHILD,
                               str(root / "checks" / "device.py"), "check", "[1, 2]", "message",
                               str(caller)], stdin=subprocess.DEVNULL, capture_output=True)
        assert (done.returncode, ran.exists()) == (code, code == 0)
        ran.unlink(missing_ok=True)
