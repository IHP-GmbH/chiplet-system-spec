# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The carrier devices of a classic sheet, against the ones its project file holds.

A classic sheet shows each device of the file as a symbol that carries its
``device`` and every one of its ``params``, and changes nothing about it but
those values: :class:`SheetDevices` compares each symbol with the file's entry
and gives one value to write for each that differs as a number. A sheet neither
adds, removes, renames nor wires a device, and says so by name rather than
leaving it out. A symbol stands for the entry whose id is its ``instance_id``;
a tool whose ids are its own is matched by the reference the symbol had on the
previous form, then by the one it has.

A file that already wires a device is read by neither side
(:func:`wired_terminals`): a sheet cannot show the connection, so reading it
back would delete it.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from decimal import Decimal
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Sequence, Set, Tuple

from .connectivity import EXT_PAD, Symbol, refusal
from .source.items import MacroItem, Source
from .source.scalars import same_exact

#: The code of a file that names a device's terminal, in the view and the import.
DEVICE_WIRED = "device_wired"

_WIRED = ("{file}: line {line} names terminal {terminal} of device {id}. A sheet cannot show that "
          "yet, and reading the sheet back would lose it. Make your change in {file} itself. To "
          "use a sheet, first take {id}.{terminal} out of {file}, then draw the sheet again.")
_REMOVED = ("The sheet has no symbol for device {id} ({device}), and {file} has that device. A "
            "sheet cannot remove a device. If you deleted it on the sheet, undo that. If it is "
            "new in {file}, draw the sheet again. To remove it, delete {id} under macros in "
            "{file} and draw the sheet again.")
_ADDED = ("The sheet has a device {id} ({device}), and {file} has no such device. A sheet cannot "
          "add a device, and a copy counts as a new one. Delete {id} from the sheet. To add it, "
          "write it under macros in {file} and draw the sheet again.")
_OTHER_KIND = ("{id} is a {drawn} on the sheet and a {device} in {file}. A sheet cannot replace a "
               "device by another kind. Put the {device} symbol back, or change {id} under macros "
               "in {file} and draw the sheet again.")
_RENAMED = ("Device {id} is named {ref} on the sheet. A sheet cannot rename a device. Set the "
            "name back to {id}.")
_NO_VALUE = "{id} has no value for {name} on the sheet. Give {name} a value on the symbol."
_NO_NUMBER = ("{id}'s {name} is {shown!r} on the sheet, and that is not a number. Correct it on "
              "the symbol.")
_NO_SUCH_VALUE = ("{id} has a value named {name} on the sheet, and a {device} has no such value "
                  "(it has {names}). Remove {name} from the symbol.")
_NOT_READ = ("{id} is a device ({device}) in {file}, but the program that read the sheet did not "
             "pass on its values. Update that program, then import the sheet again.")
_ON_NET = ("Terminal {terminal} of device {id} is on net {net} on the sheet. A sheet cannot wire "
           "a device yet. Remove the wire from that terminal.")

#: A value as ``edit --param`` takes it, so both write the same number.
_NUMBER = re.compile(r"[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][-+]?[0-9]+)?")


class DeviceValue(NamedTuple):
    """One value the sheet states otherwise than the file."""

    id: str
    name: str
    value: Decimal


def wired_terminals(source: Source, file: str) -> List[Dict[str, Any]]:
    """A ``device_wired`` refusal for each device terminal ``source`` names,
    on a net or as open, each once, on the first line that names it. It reads
    no package, and judges a source the reader found other faults in too."""
    first: Dict[Tuple[str, str], int] = {}
    for ref, line in source.entry_refs:
        first.setdefault((ref.instance, ref.port), line)
    return [refusal(DEVICE_WIRED, _WIRED.format(file=file, line=line, id=ident, terminal=terminal),
                    component=ident, terminal=terminal, port=f"{ident}.{terminal}", line=line)
            for (ident, terminal), line in sorted(first.items(), key=lambda item: item[1])]


class SheetDevices:
    """The device symbols among ``symbols`` against ``entries``, the devices of
    the project file ``file`` with every parameter filled. ``was`` gives the
    reference an instance id had on the previous form."""

    def __init__(self, symbols: Sequence[Symbol], entries: Sequence[MacroItem], file: str,
                 was: Mapping[str, str]) -> None:
        self.file = file
        self.refusals: List[Dict[str, Any]] = []
        self.values: List[DeviceValue] = []
        #: The references of the symbols that stand for a device of the file.
        self.refs: Set[str] = set()
        #: Those of the ones a program that knows no device read, as a symbol
        #: with neither ``device`` nor a die's ``Die`` field. A program that
        #: gives one symbol its ``device`` knows them all.
        self.unread: Set[str] = set()
        held = {entry.id: entry for entry in entries}
        count = Counter(sym.ref for sym in symbols)
        drawn = [sym for sym in symbols if sym.device is not None]
        # By identity first, so a copy that took the reference of the device it
        # was made from does not stand in for it.
        idents = [_known(sym, held, was) for sym in drawn]
        found = {ident for ident in idents if ident is not None}
        for at, sym in enumerate(drawn):
            if idents[at] is None and sym.ref in held and sym.ref not in found:
                idents[at] = sym.ref
                found.add(sym.ref)
        for sym, ident in zip(drawn, idents):
            if count[sym.ref] > 1:
                continue        # refused by name: the symbols share a designator
            if ident is None:
                # A copy that took the name of a device drawn under another one
                # is not told the file has no such device: the rename is refused.
                if sym.ref not in held:
                    self._refuse("device_added", _ADDED, sym.ref, device=sym.device)
                continue
            self.refs.add(sym.ref)
            self._judge(sym, held[ident])
        for sym in symbols if not drawn else ():
            if (sym.ref in held and sym.part.name != EXT_PAD
                    and not dict(sym.fields).get("Die")):
                self.unread.add(sym.ref)
        for entry in entries:
            if entry.id in self.unread:
                if count[entry.id] == 1:
                    self._refuse("device_values_missing", _NOT_READ, entry.id,
                                 device=entry.device)
            elif entry.id not in found:
                self._refuse("device_removed", _REMOVED, entry.id, device=entry.device)

    def _refuse(self, code: str, text: str, ident: str, **words: object) -> None:
        self.refusals.append(refusal(code, text.format(id=ident, file=self.file, **words),
                                     component=ident))

    def _judge(self, sym: Symbol, entry: MacroItem) -> None:
        """The symbol that stands for ``entry``: its name, its kind, its values."""
        if sym.ref != entry.id:
            self._refuse("device_changed", _RENAMED, entry.id, ref=sym.ref)
        if sym.device != entry.device:
            self._refuse("device_changed", _OTHER_KIND, entry.id, drawn=sym.device,
                         device=entry.device)
            return
        shown = dict(sym.params or ())
        for name, have in entry.params.items():
            text = shown.pop(name, "").strip()
            if not text:
                self._refuse("device_value", _NO_VALUE, entry.id, name=name)
            elif not _NUMBER.fullmatch(text) or not math.isfinite(float(text)):
                self._refuse("device_value", _NO_NUMBER, entry.id, name=name, shown=text)
            elif not same_exact(text, have):
                self.values.append(DeviceValue(entry.id, name, Decimal(text)))
        for name in shown:
            self._refuse("device_value", _NO_SUCH_VALUE, entry.id, name=name,
                         device=entry.device, names=", ".join(entry.params) or "none")

    def on_net(self, ref: str, terminal: str, net: str) -> Dict[str, Any]:
        """The refusal of a device's ``terminal`` that a net of the sheet joins."""
        return refusal("device_on_net", _ON_NET.format(id=ref, terminal=terminal, net=net),
                       net=net, component=ref, terminal=terminal, port=f"{ref}.{terminal}")


def _known(sym: Symbol, held: Mapping[str, MacroItem], was: Mapping[str, str]) -> Optional[str]:
    """The entry ``sym`` is by its identity, or None: a tool's own id names none."""
    if sym.instance_id is None:
        return None
    ident = sym.instance_id if sym.instance_id in held else was.get(sym.instance_id)
    return ident if ident in held else None


__all__ = ["DEVICE_WIRED", "DeviceValue", "SheetDevices", "wired_terminals"]
