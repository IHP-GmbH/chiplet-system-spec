# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The package's check of a carrier device row (``carrier_devices.<d>.refusal``,
package format 1.2), run as the code the package ships.

The row names a file inside the package root, a function in it and the
parameters it takes, in order and in the units the row states. The function
returns None for values the device takes, or the PDK's message for values it
does not. It is the PDK's own check (the one its cell calls), so no reader
copies a limit or a message.

The package is trusted as a PDK is trusted, since its cells already run in
the layout tool, but its check is still run apart from the caller: in a
``python -I`` child, loaded by its path, with a timeout and no stdin. ``-I``
ignores the ``PYTHON*`` variables and the user site, and puts neither the
current folder nor the check's own on the path, so the check file stands
alone: a module beside it cannot be imported. The rest of the environment is
the caller's. The child writes one JSON value to stdout, its answer.

Nothing a check does takes the caller down: a check that hangs, fails or
answers with anything but a non-empty message or None is the package's
fault, :class:`CarrierCheckFault`, and the edit or the validation that asked
is refused. The package validator never runs the check; only a caller that
has values to judge does.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping, Optional, Union

#: How long a check may take before it is the package's fault, in seconds.
DEFAULT_TIMEOUT_S = 10.0
#: How much of a wrong answer, or of a failure, a fault keeps.
SHOWN_CHARS = 80

#: The child: load the check by its path, call it with the values, and write
#: its answer wrapped, so a stray print or a value that is not a message
#: never reads as one.
_CHILD = """
import importlib.util, json, sys
path, function, values = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
spec = importlib.util.spec_from_file_location("carrier_device_check", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
answer = getattr(module, function)(*values)
if answer is None or isinstance(answer, str) and answer:
    sys.stdout.write(json.dumps({"answer": answer}))
else:
    sys.stdout.write(json.dumps({"not_a_message": repr(answer)}))
"""


class CarrierCheckFault(Exception):
    """The package's check did not judge the values. ``kind`` is ``timeout``
    (no answer in time), ``failed`` (it raised, cannot be loaded or called,
    or its row is not one the package may give) or ``answer`` (it answered
    with something other than a message or None). ``detail`` is the timeout in
    seconds, the failure's last line, or the start of what it answered."""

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
        ran = subprocess.run([sys.executable, "-I", "-c", _CHILD, os.path.realpath(file), function,
                              values], stdin=subprocess.DEVNULL, capture_output=True,
                             timeout=timeout, cwd=root)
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
    raise fault("answer", said["not_a_message"] if isinstance(said, dict)
                and "not_a_message" in said else stdout.strip())
