# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Format 1.8, a die's ``power``: the current it draws in each supply domain
named, in place of what its die contract states for that domain. The rules of
one entry are the vendored reader's (``cfio.supply_current_refusal``), the same
a die contract's entry holds; whether the die has the domain is asked once its
contract is read (:func:`unknown_domains`)."""
from __future__ import annotations

from typing import (TYPE_CHECKING, Container, Dict, Iterable, Iterator, Mapping, Optional,
                    Tuple)

import yaml

from .._cfio import cfio
from .._vendor.chiplet_format_io.supply_domains import SupplyCurrent
from .scalars import exact, scalar

if TYPE_CHECKING:
    from .inventory import DieFolder
    from .items import DieItem


def read_power(reader, node: yaml.Node, ident: Optional[str], line: int
               ) -> Optional[Dict[str, SupplyCurrent]]:
    """The current of each domain ``power`` names, read by ``reader`` (the tier
    0 walk), or None with a finding per entry that is refused."""
    pairs = reader.mapping(node, "dies.power")
    if pairs is None:
        return None
    who = f"dies: {ident or 'a die'}: power"
    if not pairs:
        reader.finding(line, f"{who} is stated but names no supply domain; name one "
                             "with its current, or take power out")
        return None
    out: Dict[str, SupplyCurrent] = {}
    for domain, value in pairs:
        if not domain:
            reader.finding(line, f"{who} names a supply domain with an empty name")
            continue
        entry = reader.mapping(value, f"dies.power.{domain}")
        if entry is None:
            continue
        for key, _ in entry:
            if key not in cfio.SUPPLY_CURRENT_KEYS:
                reader.unknown_key(line, f"dies.power.{domain}", key, cfio.SUPPLY_CURRENT_KEYS)
        stated = {key: reader.value(node) for key, node in entry
                  if key in cfio.SUPPLY_CURRENT_KEYS}
        refusal = cfio.supply_current_refusal(stated)
        if refusal is not None:
            reader.finding(line, f"{who} {domain!r}: {refusal}")
            continue
        out[domain] = SupplyCurrent(stated["avg_amps"], stated.get("peak_amps"), stated["basis"])
    return out if len(out) == len(pairs) else None


def unknown_domains(dies: Iterable["DieItem"], folders: Mapping[str, "DieFolder"],
                    broken: Container[str]) -> Iterator[Tuple["DieItem", str]]:
    """Each die, with the refusal, that states a current for a domain its
    contract does not name; a die in ``broken`` has no contract that reads."""
    for die in dies:
        if die.id in broken:
            continue
        known = sorted(folders[die.id].domains)
        has = f"which has {', '.join(known)}" if known else "which names no supply domain"
        for domain in die.power:
            if domain not in known:
                yield die, (f"dies: {die.id}: power names the supply domain {domain!r}, not in "
                            f"the contract of {die.die}, {has}")


def power_text(power: Mapping[str, SupplyCurrent]) -> str:
    """``power`` as a die line writes it."""
    def entry(current: SupplyCurrent) -> str:
        peak = "" if current.peak_amps is None else f"peak_amps: {exact(current.peak_amps)}, "
        return f"{{avg_amps: {exact(current.avg_amps)}, {peak}basis: {scalar(current.basis)}}}"

    return "{" + ", ".join(f"{scalar(d)}: {entry(c)}" for d, c in power.items()) + "}"
