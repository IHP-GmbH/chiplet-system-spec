# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The supply domains of a die contract (1.2): which domain each power and
ground terminal names, the volts the contract declares per domain, and the
current it states for a domain (1.3).

Admission and a raw reader of the contract (the system description's
inventory) read the same rules here, so the two cannot drift apart. The rules
span keys, so the schema cannot hold them: when ``supply_domains`` is present
its keys are exactly the domains the power and ground terminals name, no
domain is named by terminals of both roles, a ground domain is 0 and a power
domain is above 0. Absent, nothing is declared and nothing is checked. Which
contract version may carry the key is the reader's to say, not this module's.

A contract above the reader's minor may carry a terminal role the reader does
not know, naming its own domain, and that domain then appears among the keys:
read element by element, a key no known terminal names is not used and not
refused, since refusing it would refuse the whole document for what refuses
one terminal at most.

A domain's current is an average, an optional peak not below it, and the basis
both rest on. The rules of the three keys are :func:`supply_current_refusal`, in
the package itself, since a source states the same three for a die it uses.
Above the reader's minor a basis it does not know, or keys that minor may state
apart, leave the domain without a current that can be read
(:func:`unread_current_keys`): never a current on another basis than the one
written.
"""
from __future__ import annotations

from typing import Any, Dict, Iterator, List, Mapping, NamedTuple, Optional, Set, Tuple

from . import SUPPLY_CURRENT_BASES, SUPPLY_CURRENT_KEYS, supply_amps_refusal, supply_current_refusal

__all__ = [
    "SupplyCurrent",
    "SupplyDomainError",
    "read_supply_currents",
    "read_supply_domains",
    "states_current",
    "unread_current_keys",
]

#: The terminal roles a supply domain belongs to.
SUPPLY_ROLES = ("power", "ground")


class SupplyDomainError(ValueError):
    """A ``supply_domains`` its terminals contradict, or not of its shape."""


class SupplyCurrent(NamedTuple):
    """The current one domain of a die draws, or returns on a ground domain."""

    avg_amps: float
    #: None when only the average is stated.
    peak_amps: Optional[float]
    basis: str


def states_current(entry: Mapping[str, Any]) -> bool:
    """Whether ``entry`` holds any key of a current."""
    return any(key in entry for key in SUPPLY_CURRENT_KEYS)


def unread_current_keys(entry: Mapping[str, Any]) -> List[str]:
    """The keys that keep the current of an entry of a newer minor from being
    read: one this minor needs and the entry leaves out, or a ``basis`` this
    minor does not know. Empty when it can be read, or states none. A ``basis``
    that is no name at all is not a newer one, and is refused as at any minor."""
    if not states_current(entry):
        return []
    basis = entry.get("basis")
    newer = isinstance(basis, str) and basis and basis not in SUPPLY_CURRENT_BASES
    return [key for key in ("avg_amps", "basis")
            if key not in entry or key == "basis" and newer]


def _read_current(entry: Mapping[str, Any], what: str, above_floor: bool
                  ) -> Optional[SupplyCurrent]:
    """The current ``entry`` states, or None when it states none that can be read."""
    if not states_current(entry):
        return None
    unread = above_floor and unread_current_keys(entry)
    refusal = supply_amps_refusal(entry) if unread else supply_current_refusal(entry)
    if refusal is not None:
        raise SupplyDomainError(f"{what}: {refusal}")
    if unread:
        return None
    return SupplyCurrent(entry["avg_amps"], entry.get("peak_amps"), entry["basis"])


def read_supply_currents(data: Dict[str, Any], where: str, *, above_floor: bool = False
                         ) -> Dict[str, SupplyCurrent]:
    """The current of each domain a contract states one for, by domain, or
    :class:`SupplyDomainError`. Reads the domains :func:`read_supply_domains`
    accepts: above the floor, one no known terminal names is not read."""
    _, volts = read_supply_domains(data, where, above_floor=above_floor)
    out = {}
    named = {term["supply_domain"] for term in _supply_terminals(data)}
    for domain in sorted(set(volts or ()) & named):
        current = _read_current(data["supply_domains"][domain],
                                f"{where}: supply domain {domain!r}", above_floor)
        if current is not None:
            out[domain] = current
    return out


def _supply_terminals(data: Mapping[str, Any]) -> Iterator[Mapping[str, Any]]:
    """The power and ground terminals that name a domain."""
    terminals = data.get("terminals")
    for term in terminals if isinstance(terminals, list) else ():
        if (isinstance(term, dict) and term.get("role") in SUPPLY_ROLES
                and isinstance(term.get("supply_domain"), str)):
            yield term


def read_supply_domains(data: Dict[str, Any], where: str, *, above_floor: bool = False
                        ) -> Tuple[Dict[str, str], Optional[Dict[str, float]]]:
    """The domain each named power and ground terminal names, by terminal
    name, and the volts per domain ``supply_domains`` declares (None when the
    contract declares none), or :class:`SupplyDomainError`. Only a terminal
    whose role is power or ground names a domain here; ``terminals`` that is
    not a list names none. ``above_floor`` is a contract read element by
    element, whose keys may include domains no known terminal names."""
    roles: Dict[str, Set[str]] = {}
    by_terminal: Dict[str, str] = {}
    for term in _supply_terminals(data):
        roles.setdefault(term["supply_domain"], set()).add(term["role"])
        if isinstance(term.get("name"), str):
            by_terminal[term["name"]] = term["supply_domain"]
    declared = data.get("supply_domains")
    if declared is None:
        return by_terminal, None
    if not (isinstance(declared, dict) and all(
            isinstance(entry, dict) and isinstance(entry.get("volts"), (int, float))
            and not isinstance(entry.get("volts"), bool) for entry in declared.values())):
        raise SupplyDomainError(f"{where}: supply_domains is not {{domain: {{volts: number}}}}")
    named, keys = set(roles), set(declared)
    if named != keys and not (above_floor and named < keys):
        parts = []
        if named - keys:
            parts.append(f"no volts for {', '.join(sorted(named - keys))}")
        if keys - named:
            parts.append(f"{', '.join(sorted(keys - named))} named by no power or ground "
                         "terminal")
        raise SupplyDomainError(f"{where}: supply_domains does not match the terminals' "
                                f"domains: {'; '.join(parts)}")
    for domain in sorted(roles):
        volts = declared[domain]["volts"]
        if roles[domain] == set(SUPPLY_ROLES):
            raise SupplyDomainError(f"{where}: supply domain {domain!r} is named by both a "
                                    "power and a ground terminal")
        if roles[domain] == {"ground"} and volts != 0:
            raise SupplyDomainError(f"{where}: supply domain {domain!r} is a ground domain "
                                    f"at {volts!r} volts; a ground domain is 0")
        if roles[domain] == {"power"} and not volts > 0:
            raise SupplyDomainError(f"{where}: supply domain {domain!r} is a power domain "
                                    f"at {volts!r} volts; a power domain is above 0")
    return by_terminal, {domain: entry["volts"] for domain, entry in declared.items()}
