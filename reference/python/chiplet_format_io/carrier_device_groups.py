# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Which nets a carrier device joins for direct current.

A technology package states ``dc_groups`` for a carrier device: the sets of its
terminals that direct current passes between. :func:`joined_terminals` reads
those sets against the nets of one design. It takes plain names and imports
nothing, so a tool that reads no package can use it too.

It says only what is joined. Whether a join matters is the caller's question:
a check for shorts between supplies leaves a resistor out, and a check of the
current in a supply does not.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Mapping, NamedTuple, Optional, Sequence, Tuple

__all__ = ["JoinedTerminal", "joined_terminals"]


class JoinedTerminal(NamedTuple):
    """One terminal on a net that its device joins to other terminals."""

    device: str
    terminal: str
    #: Each other terminal of its group, in the group's order, with the net it
    #: is on, or None for a terminal on no net.
    others: Tuple[Tuple[str, Optional[str]], ...]


def joined_terminals(nets: Mapping[str, Iterable[Tuple[str, str]]],
                     groups: Mapping[str, Optional[Sequence[Sequence[str]]]]
                     ) -> Dict[str, List[JoinedTerminal]]:
    """For each net of ``nets``, its terminals that a device joins to others.

    ``nets`` holds the device ends of each net, ``(device id, terminal)``, and
    ``groups`` the ``dc_groups`` of each device id. A net with no such terminal
    is left out, and the nets and their ends keep their order. A device whose
    package row states no ``dc_groups`` (None, or no entry) raises
    ``ValueError``: that is not the same as a row that states none are joined,
    ``[]``, and a caller refuses such a design before it asks. So does a
    terminal on two nets, which joins them itself.
    """
    ends = {net: list(found) for net, found in nets.items()}
    net_of: Dict[Tuple[str, str], str] = {}
    for net, found in ends.items():
        for end in found:
            if net_of.setdefault(end, net) != net:
                raise ValueError(f"{end[0]}.{end[1]} is on two nets, {net_of[end]} and {net}")
    out: Dict[str, List[JoinedTerminal]] = {}
    for net, found in ends.items():
        for device, terminal in found:
            stated = groups.get(device)
            if stated is None:
                raise ValueError(f"{device} is on net {net} and its dc_groups are not stated")
            others = tuple((other, net_of.get((device, other)))
                           for group in stated if terminal in group
                           for other in group if other != terminal)
            if others:
                out.setdefault(net, []).append(JoinedTerminal(device, terminal, others))
    return out
