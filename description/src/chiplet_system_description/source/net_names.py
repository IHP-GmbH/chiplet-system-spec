# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Tier 1 over the net names of a source with a device on a net.

The interposer of such a design is compared with a reference by the PDK's LVS,
which reads each net's name from its label in the layout. A right design would
fail there when a name does not come back as it was written:

- a comma separates the names of one net, so ``BUS,0`` is read as a short;
- a ``$`` and a number at the end is left out, so ``N$1`` and ``N$2`` are read
  as one net in two pieces;
- the reference is read without regard to case, so ``Vdd`` and ``VDD`` are one.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, Iterable, Tuple

COMMA = ("net {net!r} has a comma in its name, which the interposer's LVS reads as two names on "
         "one net. A design with a device on a net has to pass that check, so take the comma out")
TAIL = ("net {net!r} ends in {tail}, which the interposer's LVS leaves out of a name. A design "
        "with a device on a net has to pass that check, so give the net a name with another end")
CASE = ("net {net!r} and net {other!r} on line {line} differ only in upper and lower case, and the "
        "interposer's LVS reads them as one net. A design with a device on a net has to pass that "
        "check, so give one of them another name")

_TAIL = re.compile(r"\$[0-9]+\Z")


def check_net_names(nets: Iterable[Tuple[str, Any]], finding: Callable[..., object]) -> None:
    """Record each name of ``nets`` (the name, and the link, tie or supply that
    makes it) the LVS cannot hold, once per fault for each entry of the file: a bus
    makes many nets on its one line."""
    seen: Dict[str, Tuple[str, int]] = {}
    said = set()

    def first(made: Any, fault: str) -> bool:
        """Whether ``fault`` is not yet said of the entry that makes the net."""
        new = (made.item, fault) not in said
        said.add((made.item, fault))
        return new

    for net, made in nets:
        if "," in net and first(made, COMMA):
            finding(made.line, COMMA.format(net=net), code="net_name_comma")
        tail = _TAIL.search(net)
        if tail and first(made, TAIL):
            finding(made.line, TAIL.format(net=net, tail=tail.group()),
                    code="net_name_dollar_number")
        other, line = seen.setdefault(net.upper(), (net, made.line))
        if other != net and first(made, CASE):
            finding(made.line, CASE.format(net=net, other=other, line=line),
                    code="net_names_differ_in_case")
