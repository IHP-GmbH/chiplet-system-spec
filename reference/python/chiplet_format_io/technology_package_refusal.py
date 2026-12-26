# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The functions a carrier device row names, run as the code the package ships:
its check (``carrier_devices.<d>.refusal``, package format 1.2) and its derived
values (``carrier_devices.<d>.derived.<value>``, package format 1.4).

For the check, the row names a file inside the package root, a function in it and the
parameters it takes, in order and in the units the row states. The function
returns None for values the device takes, or the PDK's message for values it
does not. It is the PDK's own check (the one its cell calls), so no reader
copies a limit or a message. A derived value is named the same way, with its
unit: its function returns one finite number, such as a capacitance in F. It
is asked for only with values the check took.

The package is trusted as a PDK is trusted, since its cells already run in
the layout tool, but its function is still run apart from the caller: in a
``python -I`` child, loaded by its path, with a timeout and no stdin. ``-I``
ignores the ``PYTHON*`` variables and the user site, and puts neither the
current folder nor the function's own on the path, so its file stands
alone: a module beside it cannot be imported. The rest of the environment is
the caller's. The child writes one JSON value to stdout, its answer, and no
compiled file into the package (``-B``). On Linux it also ends when its caller
does, however the caller was stopped: the timeout is the caller's, so without
that a check that hangs would run on with no limit.

Nothing a function does takes the caller down. One that hangs, fails or answers
with the wrong thing is the package's fault, :class:`CarrierCheckFault`, and the
edit or the validation that asked is refused: a check answers with a non-empty
message or None, a derived value is a finite number. The package validator never
runs either; only a caller that has values to judge does.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping, Optional, Union

#: How long a function may take before it is the package's fault, in seconds.
DEFAULT_TIMEOUT_S = 10.0
#: How much of a wrong answer, or of a failure, a fault keeps.
SHOWN_CHARS = 80

#: The child: ask the kernel to kill it when its caller dies (prctl 1 is
#: PR_SET_PDEATHSIG; a caller that died before the request is no longer its
#: parent), load the function's file by its path, call it with the values, and
#: write its answer wrapped, so a stray print or a value of another kind never
#: reads as one.
_CHILD = """
import importlib.util, json, math, os, signal, sys
path, function, values, wanted, caller = sys.argv[1:]
if sys.platform.startswith("linux"):
    import ctypes
    ctypes.CDLL(None).prctl(1, signal.SIGKILL)
    if os.getppid() != int(caller):
        sys.exit(1)
values = json.loads(values)
spec = importlib.util.spec_from_file_location("carrier_device_check", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
answer = getattr(module, function)(*values)
if wanted == "message":
    good = answer is None or isinstance(answer, str) and answer
else:
    # A whole number too large for a double is no finite number either, and isfinite raises on it.
    try:
        good = (type(answer) is not bool and isinstance(answer, (int, float))
                and math.isfinite(answer))
    except OverflowError:
        good = False
if good:
    sys.stdout.write(json.dumps({"answer": answer}))
else:
    sys.stdout.write(json.dumps({"wrong_answer": repr(answer)}))
"""


class CarrierCheckFault(Exception):
    """The package's function gave no usable answer. ``kind`` is ``timeout``
    (no answer in time), ``failed`` (it raised, cannot be loaded or called,
    or its row is not one the package may give) or ``answer`` (it answered
    with something other than a message or None, or than a finite number for
    a derived value). ``detail`` is the timeout in seconds, the failure's last
    line, or the start of what it answered."""

    def __init__(self, kind: str, file: Path, function: str, detail: str):
        self.kind, self.file, self.function, self.detail = kind, file, function, detail
        super().__init__(f"{kind}: {file}:{function}: {detail}")


def carrier_refusal(package_root: Union[str, Path], row: Mapping[str, Any],
                    params: Mapping[str, Any],
                    timeout: float = DEFAULT_TIMEOUT_S) -> Optional[str]:
    """None when the device of ``row`` takes ``params``, or the package's
    message when it does not; None too for a row with no check, which runs
    nothing. ``params`` may leave a parameter out: the row's default is used.
    :class:`CarrierCheckFault` when the check cannot judge."""
    spec = row.get("refusal")
    if not spec:
        return None
    return _answer(package_root, row, spec, params, timeout, "message")


def carrier_derived(package_root: Union[str, Path], row: Mapping[str, Any], name: str,
                    params: Mapping[str, Any],
                    timeout: float = DEFAULT_TIMEOUT_S) -> Union[int, float]:
    """The value ``name`` of the row's ``derived`` for ``params``, a finite
    number in the unit the row states for it. ``params`` are values that
    :func:`carrier_refusal` took, which this does not ask again; one left out
    is the row's default. :class:`CarrierCheckFault` when the function gives
    no such number, KeyError when the row states no ``name``."""
    return _answer(package_root, row, row["derived"][name], params, timeout, "number")


def _answer(package_root: Union[str, Path], row: Mapping[str, Any], spec: Mapping[str, Any],
            params: Mapping[str, Any], timeout: float, wanted: str) -> Any:
    """What the function ``spec`` names answers for ``params``: a ``message``
    or None, or a ``number``, as ``wanted`` says."""
    root = Path(os.path.realpath(package_root))
    file, function = root / str(spec.get("file")), str(spec.get("function"))

    def fault(kind: str, detail: str) -> CarrierCheckFault:
        return CarrierCheckFault(kind, file, function, detail[:SHOWN_CHARS])

    if root not in Path(os.path.realpath(file)).parents:
        raise fault("failed", "the file is not inside the package")
    try:
        values = json.dumps([params[name] if name in params else row["params"][name]["default"]
                             for name in spec.get("args", ())], default=float)
    except (KeyError, TypeError, ValueError) as exc:
        raise fault("failed", f"the values cannot be given to the check ({exc!r})") from None
    try:
        ran = subprocess.run([sys.executable, "-I", "-B", "-c", _CHILD, os.path.realpath(file),
                              function, values, wanted, str(os.getpid())],
                             stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout,
                             cwd=root)
    except subprocess.TimeoutExpired:
        raise fault("timeout", f"{timeout:g}") from None
    except OSError as exc:
        raise fault("failed", f"the check cannot be run ({exc})") from None
    stdout = ran.stdout.decode("utf-8", "replace")
    if ran.returncode != 0:
        lines = [line for line in ran.stderr.decode("utf-8", "replace").splitlines()
                 if line.strip()]
        raise fault("failed", lines[-1] if lines else f"exit {ran.returncode} with no message")
    try:
        said = json.loads(stdout)
    except ValueError:
        raise fault("answer", stdout.strip()) from None
    if isinstance(said, dict) and "answer" in said:
        return said["answer"]
    raise fault("answer", said["wrong_answer"] if isinstance(said, dict)
                and "wrong_answer" in said else stdout.strip())
