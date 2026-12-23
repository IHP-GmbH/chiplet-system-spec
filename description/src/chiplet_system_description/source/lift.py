# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The items a drawing asks for, written into the items a source has.

Every front end that reads connectivity into a ``system.chiplet`` (a generated
or blank sheet and a pin table in :mod:`.edit`, a classic sheet in
:mod:`chiplet_system_description.classic_import`) first decides what each block
should hold, as a :class:`Wanted`, and hands it to :func:`item_edits` with its
:class:`Policy`. The edits touch only the items that differ: an item that stays
is edited in place, field by field, so every other line keeps its bytes and its
comment. A new item goes after the block's last item, in the order the front
end gives; the import never sorts what the file already holds, because the
order of items inside a block carries no meaning.

Items are matched by what they connect, never by planning the file: a link by
its two ends, a bus or a range of links by its lanes, a die by its id, a rail
by its name, an ``alone`` or ``open`` port by its ref. So a file whose die
folders are gone still reads here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Dict, FrozenSet, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from .document import BusItem, LinkItem, Source, ref_text
from .patch import (Delete, Edit, EditFinding, EditRefused, Insert, Replace, item_names,
                    ref_list, refuse_unhandled_entries)
from .scalars import KEPT_AS_WRITTEN, same_exact, same_number
from .writer import _bus_affixes

Item = Tuple[Tuple[str, Any], ...]


@dataclass(frozen=True)
class Policy:
    """How a front end edits the file, one field for each place the front ends
    differ. Each front end builds its one policy where it calls
    :func:`item_edits`."""

    #: ``file``: the file's dies stand as written. ``sheet``: the dies block
    #: follows :attr:`Wanted.dies`.
    dies: str
    #: ``ports``: a rail's ports follow the drawing, the file's order first.
    #: ``whole``: its class and volts follow too, and a changed port list is
    #: written in the drawing's order.
    rails: str
    #: ``refuse``: a bus whose lanes the drawing renames apart, or a range of
    #: links it changes, is refused. ``rewrite``: such a line goes, and its lanes
    #: the drawing still wants are added as links.
    lines: str
    #: ``ranges``: new ``alone`` and ``open`` ports collapse into ranges.
    #: ``each``: one line per port.
    refs: str
    #: How the findings name the edit (``edit``), as in :data:`.edit._SHEET_PHRASES`.
    phrases: Mapping[str, str]

    def __post_init__(self):
        for name, allowed in (("dies", ("file", "sheet")), ("rails", ("ports", "whole")),
                              ("lines", ("refuse", "rewrite")), ("refs", ("ranges", "each"))):
            if getattr(self, name) not in allowed:
                raise ValueError(f"Policy.{name} is {getattr(self, name)!r}, "
                                 f"not one of {', '.join(allowed)}")


class Rail(NamedTuple):
    """A rail the drawing wants: its class, volts and port refs, and the other
    fields a new rail of that name is written with (a routing requirement the
    file states for it)."""

    net_class: str
    volts: Optional[Decimal]
    ports: List[str]
    extra: Item = ()

    def item(self, name: str) -> Item:
        """The rail as :class:`~.patch.Insert` writes it; volts only when stated."""
        volts = () if self.volts is None else (("volts", self.volts),)
        return (("name", name), ("class", self.net_class), *volts, *self.extra,
                ("ports", list(self.ports)))


@dataclass
class Wanted:
    """What each block should hold, in the order new items are written."""

    #: By name.
    rails: Dict[str, Rail]
    #: By the two ends' refs: (a, b, net) as a new link writes them.
    pairs: Dict[FrozenSet[str], Tuple[str, str, str]]
    alone: List[str]
    open: List[str]
    #: The dies, as :class:`~.patch.Insert` takes them; read only when the
    #: policy's ``dies`` is ``sheet``, and required then.
    dies: Optional[List[Item]] = None
    #: Rails the edit does not touch (bound outside the dies).
    held: FrozenSet[str] = frozenset()
    #: Rails the drawing renamed, old name to new; a renamed rail keeps its line.
    renamed: Mapping[str, str] = field(default_factory=dict)


def rotated(source: Source) -> FrozenSet[str]:
    """The dies whose rotation the file writes. The reader gives every die a
    rotation, 0 when none is written, and a rotation the file leaves out
    stays out."""
    return frozenset(d.get("id") for d in (source.data.get("system") or {}).get("dies") or ()
                     if isinstance(d, Mapping) and "rotation" in d)


def _same(have: Any, want: Any, key: str) -> bool:
    """Whether field ``key``'s value is unchanged: a number the system keeps as
    read by :func:`~.scalars.exact`, any other number on the grid."""
    if have is None or want is None:
        return have is None and want is None
    if isinstance(have, (tuple, list)):
        return len(have) == len(want) and all(_same(h, w, key) for h, w in zip(have, want))
    if isinstance(have, (int, float, Decimal)) and not isinstance(have, bool):
        same = same_exact if key in KEPT_AS_WRITTEN else same_number
        return same(str(have), str(want))
    return have == want


class _Edits:
    def __init__(self, source: Source, wanted: Wanted, policy: Policy):
        self.source, self.wanted, self.policy = source, wanted, policy
        self.names = item_names(source.text)
        self.edits: List[Edit] = []
        self.findings: List[EditFinding] = []

    def refuse(self, code: str, port: Optional[str], message: str, line: int = 0) -> None:
        self.findings.append(EditFinding(code, line, port, message))

    # --- dies ---------------------------------------------------------------
    def dies(self) -> None:
        if self.policy.dies == "file":
            return
        want = {dict(item)["id"]: dict(item) for item in self.wanted.dies}
        turned = rotated(self.source)
        for die in self.source.dies:
            fields = want.pop(die.id, None)
            if fields is None:
                self.edits.append(Delete("dies", die.id))
                continue
            have = {"die": die.die, "at": die.at,
                    "rotation": die.rotation if die.id in turned else None,
                    "method": die.method, "thickness": die.thickness,
                    "admission": die.admission}
            for key, value in have.items():
                if not _same(value, fields.get(key), key):
                    self.edits.append(Replace("dies", die.id, key, fields.get(key)))
        self.edits.extend(Insert("dies", item) for item in self.wanted.dies
                          if dict(item)["id"] in want)

    # --- rails --------------------------------------------------------------
    def rails(self) -> None:
        wanted = dict(self.wanted.rails)
        whole = self.policy.rails == "whole"
        for rail in self.source.rails:
            if rail.name in self.wanted.held:
                continue
            name = self.wanted.renamed.get(rail.name, rail.name)
            want = wanted.pop(name, None)
            if want is None:
                self.edits.append(Delete("rails", rail.name))
                continue
            if name != rail.name:
                self.edits.append(Replace("rails", rail.name, "name", name))
            if whole and want.net_class != rail.net_class:
                self.edits.append(Replace("rails", rail.name, "class", want.net_class))
            if whole and not _same(rail.volts, want.volts, "volts"):
                self.edits.append(Replace("rails", rail.name, "volts", want.volts))
            have = [ref_text(r) for r in rail.ports]
            if set(have) != set(want.ports):
                keep = want.ports if whole else (
                    [p for p in have if p in want.ports] + [p for p in want.ports if p not in have])
                self.edits.append(Replace("rails", rail.name, "ports", list(keep)))
        self.edits.extend(Insert("rails", want.item(name)) for name, want in wanted.items())

    # --- links and buses ----------------------------------------------------
    def pairs(self) -> None:
        wanted = dict(self.wanted.pairs)
        lines: Dict[int, Any] = {bus.line: bus for bus in self.source.buses}
        for link in self.source.links:
            lines.setdefault(link.line, []).append(link)
        for line in sorted(lines):
            item = lines[line]
            if isinstance(item, BusItem):
                lanes = [(frozenset({f"{item.ends[0]}.{p}", f"{item.ends[1]}.{p}"}),
                          f"{item.net_prefix}{p}{item.net_suffix}") for p in item.ports]
                if self.policy.lines == "refuse":
                    self._bus(item, [(p, wanted.pop(k)[2]) for p, (k, _) in
                                     zip(item.ports, lanes) if k in wanted])
                    continue
            else:
                lanes = [(frozenset({ref_text(l.a), ref_text(l.b)}),
                          l.net if l.net is not None else f"{l.a.instance}_{l.a.port}")
                         for l in item]
            block = "buses" if isinstance(item, BusItem) else "links"
            if len(lanes) > 1 or block == "buses":
                self._lanes(block, line, lanes, wanted)
                continue
            (key, base), = lanes
            if key not in wanted:
                self.edits.append(Delete("links", self.names[("links", line)]))
                continue
            net = wanted.pop(key)[2]
            if net != base:
                link: LinkItem = item[0]
                default = f"{link.a.instance}_{link.a.port}"
                self.edits.append(Replace("links", self.names[("links", line)], "net",
                                          None if net == default else net))
        for a, b, net in wanted.values():
            self.edits.append(Insert("links", (("a", a), ("b", b), ("net", net))))

    def _lanes(self, block: str, line: int, lanes, wanted) -> None:
        """A line of several lanes: kept while the drawing wants every lane under
        its net, else refused or rewritten as the policy says."""
        if all(k in wanted and wanted[k][2] == base for k, base in lanes):
            for k, _ in lanes:
                del wanted[k]
        elif self.policy.lines == "rewrite":
            self.edits.append(Delete(block, self.names[(block, line)]))
        else:
            self.refuse("not_expressible", None,
                        f"Line {line} writes a range of links, and "
                        f"{self.policy.phrases['edit']} changes one of them; write its links one "
                        "per line first.", line)
            for k, _ in lanes:
                wanted.pop(k, None)

    def _bus(self, bus: BusItem, kept: List[Tuple[str, str]]) -> None:
        name = self.names[("buses", bus.line)]
        if not kept:
            self.edits.append(Delete("buses", name))
            return
        ports = [p for p, _ in kept]
        if ports != list(bus.ports):
            # the bus's port names are the a end's and the b end's alike
            self.edits.append(Replace("buses", name, "ports", ports))
        affixes = _bus_affixes(ports, [net for _, net in kept])
        if affixes is None:
            moved = next(p for p, net in kept
                         if net != f"{bus.net_prefix}{p}{bus.net_suffix}")
            lane = f"{bus.ends[0]}.{moved}"
            self.refuse("rename_no_field", lane,
                        f"Lane {lane} was renamed alone; the bus {bus.ends[0]}-{bus.ends[1]} "
                        "names all its lanes with one prefix and suffix. Rename every lane, or "
                        "none.", bus.line)
            return
        for key, value, was in zip(("net_prefix", "net_suffix"), affixes,
                                   (bus.net_prefix, bus.net_suffix)):
            if (value or "") != was:
                self.edits.append(Replace("buses", name, key, value or None))

    # --- alone and open -----------------------------------------------------
    def refs(self, block: str, items, wanted: Sequence[str]) -> None:
        order = {p: n for n, p in enumerate(wanted)}
        left = set(wanted)
        put: List[str] = []
        for item in items:
            ports = [ref_text(r) for r in item.refs]
            if all(p in left for p in ports):
                left -= set(ports)
                continue
            self.edits.append(Delete(block, self.names[(block, item.line)]))
            put.extend(p for p in ports if p in left)
            left -= set(ports)
        put = sorted(set(put) | left, key=order.get)
        for ref in (ref_list(put) if self.policy.refs == "ranges" else put):
            self.edits.append(Insert(block, ref))

    def run(self) -> Tuple[Edit, ...]:
        self.dies()
        self.rails()
        self.pairs()
        self.refs("alone", self.source.alone, self.wanted.alone)
        self.refs("open", self.source.open, self.wanted.open)
        if self.findings:
            raise EditRefused(self.findings)
        return tuple(self.edits)


def item_edits(source: Source, wanted: Wanted, policy: Policy) -> Tuple[Edit, ...]:
    """The edits that make ``source``'s items what ``wanted`` asks, as
    ``policy`` edits them, or :class:`EditRefused` with every reason a line
    cannot be edited so. The carrier devices are the caller's: these edits leave
    them as they are. A source that names a device's terminal is refused, since
    ``wanted`` cannot hold it and its line would go."""
    if source.entry_refs:
        refuse_unhandled_entries(source, "lift")
    if policy.dies == "sheet" and wanted.dies is None:
        raise ValueError("Policy.dies is 'sheet', so Wanted.dies must be given")
    return _Edits(source, wanted, policy).run()
