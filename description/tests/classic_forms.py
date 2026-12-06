# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The connectivity form a KiCad classic sheet drawn from a classic view gives.

:func:`drawn` stands in for drawing a view on a classic sheet, untouched, and
reading it with the KiCad front end (``gds_to_kicad``'s reader of a classic
sheet): the view's body under the form's own keys, each symbol's ``value``
(its top cell, ``~`` for an ``EXT_PAD``), and every pin no net reaches, bare or
open, on an auto-named one-pin net named as KiCad names it,
``unconnected-(<ref>-Pad<pin>)``. The library digests are placeholders: the
classic import does not read the libraries.
"""
from __future__ import annotations

from typing import Any, Dict

from chiplet_system_description.connectivity import EXT_PAD

SHA = "0" * 64


def drawn(view: Dict[str, Any]) -> Dict[str, Any]:
    """The form of the untouched sheet drawn from ``view``."""
    body = view["body"]
    symbols = [dict(s, value="~" if s["part"]["name"] == EXT_PAD else s["part"]["name"])
               for s in body["symbols"]]
    used = {tuple(e) for net in body["nets"] for e in net["endpoints"]}
    loose = [{"name": f"unconnected-({s['ref']}-Pad{pin})", "auto_named": True,
              "endpoints": [[s["ref"], pin]]}
             for s in symbols for pin in s["pins"] if (s["ref"], pin) not in used]
    return {
        "format": "chiplet_system.connectivity", "version": view["body_form"],
        "sheet": "classic", "base_sha256": None, "generator_report": None,
        "library": {"path": "classic/chiplet_dies.kicad_sym", "sha256": SHA},
        "system_library": {"path": "classic/chiplet_system.kicad_sym", "sha256": SHA},
        "front_end": {"tool": "kicad", "tool_version": "9.99", "reader": "test 1",
                      "inputs": []},
        "symbols": symbols, "nets": body["nets"] + loose,
        "rails": body["rails"], "open": body["open"], "refusals": [],
    }
