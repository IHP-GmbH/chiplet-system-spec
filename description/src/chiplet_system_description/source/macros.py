# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The source's carrier device entries (format 1.6), read by the tier 0 walk:
``system.macros`` and the root ``requires_reader`` that a writer stamps with
them, so a reader before 1.6, whose root keys are closed, refuses the file;
and the guard every command that does not handle entries yet calls
(:func:`entries_not_handled`, :func:`refuse_entries`), so none reads a file
with entries and leaves them out."""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import yaml

from .._cfio import cfio
from ..errors import CARRIER_ENTRIES_NOT_HANDLED
from .items import Finding, MacroItem, Source, SourceError
from .items import node_line as _line
from .versions import implemented


def read_requires_reader(reader, node: yaml.Node, format_version: str
                         ) -> Optional[Tuple[int, int]]:
    """The root ``requires_reader`` (format 1.6): the lowest reader minor
    that reads the file, returned parsed, or None when it is malformed. One
    above the file's own ``format_version`` is refused first, since no writer
    stamps it; one above this reader's is refused, so a carrier is never read
    with what this reader does not know left out."""

    value = reader.value(node)
    parsed = cfio.parse_format_version(value) if isinstance(value, str) else None
    if parsed is None:
        reader.finding(_line(node), f"malformed requires_reader {value!r}; expected a quoted "
                                  '"MAJOR.MINOR" string')
        return None
    if parsed > cfio.parse_format_version(format_version):
        reader.finding(_line(node), f'requires_reader: "{value}" is above this file\'s '
                                  f'format_version "{format_version}"; a file never needs a newer '
                                  "reader than its own format, so write the format its content "
                                  f'needs, at most "{format_version}"')
        return parsed
    floor = implemented().get(parsed[0])
    if floor is None or parsed[1] > floor[0]:
        have = floor[1] if floor is not None else ", ".join(
            text for _, text in sorted(implemented().values()))
        reader.finding(_line(node), f"requires_reader: this file needs a reader of format "
                                  f"{value} or later, and this reader implements {have}; "
                                  "read it with a newer chiplet-system-description")
    return parsed


def entries_need_reader(reader, stated: Optional[yaml.Node],
                        parsed: Optional[Tuple[int, int]], line: int) -> None:
    """A source with entries states ``requires_reader`` at the entries' minor
    or above: a finding at the macros key's ``line`` when it states none
    (``stated`` is None), or at the ``stated`` node's when its value,
    ``parsed`` by :func:`read_requires_reader`, is below that minor, since a
    reader before the entries' minor would otherwise read the file without
    them. A malformed value (``parsed`` None) has its own finding."""
    need = cfio.SOURCE_KEY_SINCE["system.macros"]
    if stated is None:
        reader.finding(line, "macros: this file has carrier entries and no requires_reader; write "
                             f'requires_reader: "{need}" after format_version, so a reader before '
                             f"{need} refuses the file rather than reading it without them")
        return
    if parsed is not None and parsed < cfio.parse_format_version(need):
        value = reader.value(stated)
        reader.finding(_line(stated), "requires_reader: this file has carrier entries, which need "
                                      f'a reader of format {need} or later, and it states "{value}"; '
                                      f'write requires_reader: "{need}", so a reader before {need} '
                                      "refuses the file rather than reading it without them")


def read_macros(reader, node: yaml.Node) -> List[MacroItem]:
    """The carrier device entries: id, then device (the reserved ``macro``
    kind is refused), params, at and rotation. The device and its terminals
    are checked at tier 1, against the package."""

    out = []
    for item in reader.block_sequence(node, "macros"):
        if not reader.one_line_item(item, "macros", flow_mapping=True):
            continue
        pairs = reader.mapping(item, "macros")
        if pairs is None:
            continue
        line = _line(item)
        got = reader.keys_in_order(pairs, "macros", line)
        ident = reader.instance_id(got, "macros", line, reader.entries)
        if "macro" in got:
            reader.finding(line, f"macros: {ident or 'an entry'}: an entry with 'macro' is not "
                               "read yet; this reader reads entries with 'device' only")
            continue
        if "rotation" in got and "at" not in got:
            reader.finding(line, cfio.placed_by_both(f"macros: {ident or 'an entry'}"),
                           code="rotation_without_at")
            continue
        device = reader.string(got["device"], "macros.device") if "device" in got else None
        if "device" not in got:
            reader.finding(line, f"macros: {ident or 'an entry'}: missing required key 'device'")
        params = _params(reader, got["params"], line) if "params" in got else {}
        at = reader.pair(got["at"], "macros.at") if "at" in got else None
        rotation = reader.rotation(got, "macros", line)
        if None in (ident, device, params, rotation) or ("at" in got and at is None):
            continue
        out.append(MacroItem(ident, device, params, at, rotation, line))
    return out


def _params(reader, node: yaml.Node, line: int) -> Optional[Dict[str, float]]:
    """An entry's ``params``: parameter name to number."""
    pairs = reader.mapping(node, "macros.params")
    if pairs is None:
        return None
    out: Dict[str, float] = {}
    for name, value in pairs:
        number = reader.number(value, f"macros.params.{name}")
        if number is None:
            return None
        out[name] = number
    return out


def entries_not_handled(source: Source, command: str) -> Optional[Finding]:
    """The finding of a source with carrier device entries (format 1.6) read
    by a ``command`` that does not handle them yet, or None: such a command
    refuses the file rather than reading on with the entries left out."""

    if not source.macros:
        return None
    ids = ", ".join(entry.id for entry in source.macros)
    return Finding(source.key_lines.get("macros", source.macros[0].line),
                   CARRIER_ENTRIES_NOT_HANDLED.format(command=command, ids=ids),
                   code="carrier_entries_not_handled")


def refuse_entries(source: Source, command: str) -> None:
    """:class:`SourceError` when ``command`` would leave ``source``'s carrier
    device entries out (:func:`entries_not_handled`)."""

    found = entries_not_handled(source, command)
    if found is not None:
        raise SourceError(source.path, [found])
