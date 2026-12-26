# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The edits that write a classic sheet into its project file.

:mod:`.classic_import` reads the sheet's connectivity form and refuses what a
system cannot be; :func:`classic_edits` turns the system it returns into edits
of the file.

What it writes. The ``dies``, ``links``, ``rails`` and ``open`` blocks, the
external edge rows and ``unplaced.pins`` follow the sheet; ``alone``, which a
classic sheet does not draw, goes. The file is edited item by item, as a blank
sheet edits it (:mod:`.source.lift`): an item the sheet draws as the file has
it keeps its bytes and its comment, a changed item is edited in place (a die's
folder, method or thickness, a rail's class, volts or ports, a link's net), an
item the sheet no longer draws is deleted, and a new item goes after the last
item of its block. A rail that only changed its name keeps its line and its
entry; one that changed more is another rail. A die-to-die link is a links
line, or a buses line or a range of links where the file already writes one:
such a line stays while the sheet draws every lane of it under its net names;
otherwise it goes and the lanes the sheet still draws are written
as links. New items come in the sheet's order: dies by id, links by net name,
rails by name (their ports by die, then as the die's inventory names them),
open lines likewise, external entries by ``EXT_PAD`` designator, every name in
natural order (``U2`` before ``U10``). The import never sorts what the file
already holds. The same id is the same die: a die the sheet still draws
under its id keeps the ``at``, ``rotation`` and ``admission`` the file gives
it whatever its folder, and a changed folder is a note to the caller. An entry
keeps the edge row the file puts it on (where ``place`` or a hand edit put
it) while the sheet still draws its die, placed or not, a rail's always, and
holds its position there; entries new to a row follow. A
sheet does not move a pad that already has an edge: an ``Edge`` that names
another one is a note to the caller, not an edit. A pad that waits in
``unplaced`` goes to the edge the sheet names, with a note.
A device's value that differs as a number is written where the file states it,
else after the values the file states for that device.
Every other byte of the file is its own, and the stamp is the lowest minor the
result needs. The same sheet read again writes nothing.

The result must pass tier 1 read as unplaced (``plan(source, unplaced=True)``,
notes allowed): a planner refusal refuses the sheet as ``not_expressible`` on
the patched file's line, and the patched file's nets must be the sheet's, or
the writer is at fault and nothing is returned.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple, Union

from .classic_devices import wired_terminals
from .classic_import import ClassicSheet, MethodCatalog, read_classic_sheet
from .connectivity import EXT_PAD, SchematicImportRefused
from .errors import SystemSpecError
from .source.document import EDGES, Source, check_text, entry_text, ref_text
from .source.elaborate import Resolver
from .source.lift import Policy, Rail, Wanted, item_edits, lost_limits, rotated
from .source.patch import (
    ENTRY_PARAM,
    Edit,
    EditFinding,
    EditRefused,
    Replace,
    SetEntries,
    decode,
    not_a_source,
    patch_system,
)
from .source.plan import PlanRefused, planned_nets
from .source.plan_entries import PackageDevices
from .source.unplaced import PLACE

#: How a classic sheet edits its project file (:func:`.source.lift.item_edits`):
#: the dies and every field of a rail follow the sheet; a bus or a range of
#: links the sheet no longer draws lane for lane under its net names goes, and
#: the lanes it still draws become links; an open port is a line of its own.
#: A classic sheet has no ``alone`` ports, so the block empties.
_POLICY = Policy(dies="sheet", rails="whole", lines="rewrite", refs="each",
                 phrases={"edit": "the sheet"})


def _wanted(source: Source, sheet: ClassicSheet) -> Wanted:
    """What each block should hold, as the sheet draws it. The same id is the
    same die: a die the sheet still draws under its id keeps its place,
    rotation and admission whatever its folder, method or thickness. A rail
    the sheet still names, or only renamed (:func:`.source.lift.renamed_rails`),
    keeps its line, and with it every key the sheet does not show."""
    have = {d.id: d for d in source.dies}
    turned = rotated(source)
    dies = []
    for die in sheet.dies:
        was = have.get(die.id)
        placed = was is not None and was.at is not None
        dies.append((("id", die.id), ("die", die.die),
                     ("at", was.at if placed else None),
                     ("rotation", was.rotation if placed and die.id in turned else None),
                     ("method", die.method), ("thickness", die.thickness),
                     ("admission", was.admission if was is not None else None)))
    rails = {rail.name: Rail(rail.net_class, rail.volts, [ref_text(r) for r in rail.ports])
             for rail in sheet.rails}
    pairs = {frozenset({ref_text(link.a), ref_text(link.b)}):
             (ref_text(link.a), ref_text(link.b), link.net) for link in sheet.links}
    return Wanted(rails=rails, pairs=pairs, alone=[], open=[ref_text(r) for r in sheet.open],
                  dies=dies)


def _folder_notes(source: Source, sheet: ClassicSheet) -> List[str]:
    """One note for each placed die the sheet draws under its id from a
    folder the file writes otherwise (the ``die:`` text, as the edit writes
    it). A die with no ``at`` has no place to keep, so it gets none."""
    have = {d.id: d for d in source.dies}
    return [_folder_changed(die.id, have[die.id].die, die.die) for die in sheet.dies
            if die.id in have and have[die.id].at is not None and have[die.id].die != die.die]


def _rows(source: Source, sheet: ClassicSheet,
          renamed: Mapping[str, str]) -> Tuple[List[Edit], List[str]]:
    """The external rows the sheet's pads ask for, against the file's, and a
    note for each pad whose ``Edge`` the file overrides and for each that leaves
    ``unplaced`` for an edge under the name it has there, which no row of the
    import's list shows (a renamed rail has its rows). An entry the file has on an
    edge keeps that edge, its die placed or not, whatever the sheet's
    ``Edge`` says; a sheet that draws the pad draws its die. The file's entries
    are read under the names the sheet gives its rails (``renamed``), so a rail
    that only changed its name keeps its entry, which the rename rewrites."""
    external = source.external

    def entries(refs) -> List[str]:
        return [renamed.get(text, text) for text in map(entry_text, refs)]

    have = {edge.edge: entries(edge.entries) for edge in (external.edges if external else ())}
    pins = source.unplaced.pins if source.unplaced else ()
    waiting, waiting_as_written = entries(pins), set(map(entry_text, pins))
    held_on = {entry: edge for edge, row in have.items() for entry in row}
    rows: Dict[str, List[str]] = {edge: [] for edge in EDGES}
    unplaced: List[str] = []
    notes: List[str] = []
    for pad in sheet.pads:
        edge = pad.edge
        if pad.entry in held_on:
            edge = held_on[pad.entry]
            if pad.edge is not None and pad.edge != edge:
                notes.append(_edge_differs(pad.entry, pad.edge, edge))
        elif edge and pad.entry in waiting_as_written:
            notes.append(_edge_given(pad.entry, edge))
        (rows[edge] if edge else unplaced).append(pad.entry)
    edits: List[Edit] = []
    for edge in EDGES:
        was = have.get(edge, [])
        now = [e for e in was if e in rows[edge]] + [e for e in rows[edge] if e not in was]
        if now != was:
            edits.append(SetEntries(edge, tuple(now)))
    if unplaced != waiting:
        edits.append(SetEntries("unplaced", tuple(unplaced)))
    return edits, notes


def _folder_changed(die: str, old: str, new: str) -> str:
    return (f"{die} is now drawn from {new}; the file had {old}. Its at, rotation and pad "
            "edges are kept. If the new die does not fit there, chiplet-system-description "
            f"check says so. To place only {die} again, remove its at and rotation from the "
            f"file, raise format_version if check asks, and run {PLACE}; {PLACE} --again "
            "places every die again.")


def _edge_differs(entry: str, sheet_edge: str, file_edge: str) -> str:
    return (f"the sheet gives {entry} edge {sheet_edge!r} and the file {file_edge!r}. The "
            "file's edge is kept: a sheet does not move a pad that already has an edge. "
            f"To move {entry}, move its entry from {file_edge} to {sheet_edge} under "
            "system.external.edges in the file.")


def _edge_given(entry: str, edge: str) -> str:
    return (f"{entry} goes to the {edge} edge, as the sheet says. In the file it was in "
            "unplaced, on no edge yet.")


def _edits(source: Source, sheet: ClassicSheet) -> Tuple[Tuple[Edit, ...], List[str]]:
    """The edits, and the notes for what the sheet asks and the file keeps, and
    for a waiting pad that goes to an edge."""
    if sheet.pads and source.external is None:
        raise EditRefused([EditFinding(
            "not_expressible", 0, None,
            f"The sheet draws {len(sheet.pads)} {EXT_PAD}(s) and the project file has no external "
            "block to hold them; add one with its profile (external: {profile: ...}).")])
    items = item_edits(source, _wanted(source, sheet), _POLICY)
    renamed = {edit.item: edit.value for edit in items if isinstance(edit, Replace)
               and (edit.block, edit.field) == ("rails", "name")}
    rows, edge_notes = _rows(source, sheet, renamed)
    values = tuple(Replace("macros", v.id, ENTRY_PARAM + v.name, v.value) for v in sheet.values)
    return (items + tuple(rows) + values,
            _folder_notes(source, sheet) + lost_limits(source, items) + edge_notes)


def _prove(text: str, path, sheet: ClassicSheet,
           devices: Optional[PackageDevices]) -> None:
    """The written file passes tier 1 read as unplaced, but for the ports it
    leaves unwired as the sheet does, and its nets are the sheet's."""
    source, findings = check_text(text, path)
    if source is None or findings:
        raise EditRefused([EditFinding("not_expressible", f.line, None,
                                       "The file cannot hold the sheet: " + f.message)
                           for f in findings])
    try:
        _topology, planned = planned_nets(source, unplaced=True, unwired=sheet.unwired,
                                          devices=devices)
    except PlanRefused as exc:
        raise EditRefused([EditFinding("not_expressible", f.line, None,
                                       "The file cannot hold the sheet: " + f.message)
                           for f in exc.findings]) from exc
    nets = {net.name: net.endpoints for net in planned}
    if nets != dict(sheet.nets):
        raise SystemSpecError(f"{path}: the written file does not give the sheet's nets; this "
                              "is a defect of the writer, nothing was written")


def _finding(r: Mapping[str, Any], source: Source) -> EditFinding:
    named = r.get("was") or r.get("component")
    line = next((item.line for item in (*source.dies, *source.macros) if item.id == named), 0)
    return EditFinding(r["code"], r.get("line", line), r.get("port"), r["message"])


def classic_edits(data: bytes, *, path: Union[str, Path], form: Union[str, Path],
                  resolver: Optional[Resolver] = None,
                  previous: Optional[Union[str, Path]] = None,
                  note: Optional[Callable[[str], None]] = None,
                  devices: Optional[PackageDevices] = None) -> Tuple[Edit, ...]:
    """The edits that write the classic sheet whose connectivity form is
    ``form`` into the project file ``data``, read from ``path`` (its die
    folders resolve from there), or :class:`EditRefused` with one finding per
    reason, each on the die's line where the file has the die, else 0. A
    ``resolver`` that is a :class:`MethodCatalog` lists the methods a die can
    take where its Method is missing; nothing else is read from it.
    ``previous`` is the form that produced the current source, as
    :func:`read_classic_sheet` takes it. ``note``, when given, is called with
    each line the reader should see about what the file keeps against the
    sheet, once the edits are proved: a placed die drawn from another folder
    (its place is kept), a removed rail that stated a voltage drop limit, and a
    sheet ``Edge`` that differs from the file's. An entry that goes from
    ``unplaced`` to an edge gives a line too, since no listed row shows it.
    ``devices`` is the carrier devices of the file's technology package, which a
    file that has a device is read with."""
    text, _ = decode(data)
    source, findings = check_text(text, path)
    wired = wired_terminals(source, Path(path).name) if source is not None else []
    if wired:
        raise EditRefused([_finding(r, source) for r in wired])
    if findings or source is None:
        raise not_a_source(findings)
    methods = None
    if isinstance(resolver, MethodCatalog):
        registry = source.folder / source.registry if source.registry else None
        methods = lambda technology: resolver.methods(technology, registry)  # noqa: E731
    try:
        sheet = read_classic_sheet(form, source.folder, Path(path).name,
                                   registry=source.registry, methods=methods,
                                   previous=previous, source=source, devices=devices)
    except SchematicImportRefused as exc:
        raise EditRefused([_finding(r, source) for r in exc.refusals]) from exc
    edits, notes = _edits(source, sheet)
    written = text
    if edits:
        written, _ = decode(patch_system(data, edits, name=Path(path).name).text)
    _prove(written, path, sheet, devices)
    if note is not None:
        for line in notes:
            note(line)
    return edits


__all__ = ["classic_edits"]
