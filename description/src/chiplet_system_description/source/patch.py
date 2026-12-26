# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The one writer of an existing source: edits applied to the file's own bytes.

:func:`patch_system` takes the bytes of a ``system.chiplet`` and a list of
edits, and returns the new bytes with a diff. It is pure: it reads no file and
consults no clock or environment, so a caller can show the diff, check the
file's digest and write the result itself. The edits, each naming its item as
the input file names it:

- :class:`Replace` rewrites one field of an item, or adds it when absent, or one
  number in a carrier device entry's ``params``;
- :class:`Insert` adds an item line at the end of its block, writing the block
  key too when the block is absent;
- :class:`Delete` removes an item line, and the block key with its last item;
- :class:`SetEntries` writes one external row whole, an edge row or
  ``unplaced.pins``, adding or removing the row (format 1.3);
- :class:`Place` writes ``at`` and, when a rotation is given, ``rotation`` on a
  die line that has no ``at``;
- :class:`SetSize` sets the carrier's size, or adds it when the line has none.

Items are named by identity, never by line: a die by ``id``, a bus by its first
lane on its first end (``U1.d2d_f0``), a link by its ``a`` as written, a rail by
``name``, an ``alone`` or ``open`` item by its ref as written, the carrier by
``carrier``.

Placing an unplaced source (format 1.3) is :class:`Place` and :class:`SetSize`,
then :class:`SetEntries` for each pin's edge and ``SetEntries("unplaced", ())``
to take the ``unplaced`` block away. When the patched file no longer needs 1.3
(:func:`.unplaced.content_minor`) its stamp is lowered to what it needs, and
only because the edits removed what needed more. When the edits add content of
a higher minor than the stamp (a rail's ``volts`` or routing requirement, a die
with no ``at``), the stamp rises to the lowest minor that carries it.

Every byte the edits do not touch stays as it was: comments, blank lines, the
``flow`` block, the line endings (CRLF is kept; a file that mixes endings is
refused) and a missing final newline. A replaced token is located by the
composed node's marks, so the rest of its line keeps its bytes, a trailing
comment included. New values follow the source writer's rules: the bare-string
rule, the shortest decimal, ranges collapsed. A placement is compared on the
1 nm grid, so a value that moved less than that writes nothing.

The result is read back through tier 0 before it is returned; a patch that
fails there is this module's defect and raises, never returns.
"""
from __future__ import annotations

import difflib
import hashlib
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

import yaml

from .._cfio import cfio
from ..errors import SystemSpecError
from ..model import PortRef
from .document import (
    Source,
    ITEM_KEYS,
    REQUIRED_KEYS,
    ROTATIONS,
    SYSTEM_KEYS,
    Finding,
    SourceError,
    check_text,
    expand,
    parse_ref,
)
from .macros import entries_not_handled
from .plan import collapse
from .plan_entries import PACKAGE_CODES
from .die_power import power_text
from .rail_requirement import RAIL_REQUIREMENT_KEYS
from .rows import _ExternalRows, flow_list, inserted_at_end, last_row
from .scalars import (KEPT_AS_WRITTEN, exact, is_number, number, quantized, quote, same_exact,
                      scalar)
from .unplaced import content_minor
from .versions import choose_stamp

#: The blocks that hold one item per line, which edits may touch.
BLOCKS = ("dies", "buses", "links", "rails", "alone", "open")
#: The fields a Replace may set, per block.
FIELDS = {
    "dies": ("die", "at", "rotation", "method", "thickness", "admission"),
    "buses": ("ports", "net_prefix", "net_suffix"),
    "links": ("net",),
    "rails": ("name", "class", "volts", "ports"),
}
#: What the one field of a carrier device entry (``macros``, format 1.6) a
#: Replace may set begins with: ``params.<name>``, a parameter by the name its
#: device states. No other edit touches an entry.
ENTRY_PARAM = "params."


@dataclass(frozen=True)
class Replace:
    """Set ``field`` of ``item`` in ``block``. ``value`` is, by field: ``at`` an
    (x, y) pair of numbers, ``rotation`` one of 0, 90, 180, 270, ``thickness``
    and ``volts`` a number (compared as the system holds them:
    :mod:`.scalars`), ``ports`` the refs (rails) or port names (buses) in
    order, any other field a string, or None to drop an optional one (``at``
    included: the die is unplaced again). On ``macros`` (carrier device
    entries), ``field`` is ``params.<name>`` and ``value`` a number: an entry's
    id, device, at and rotation are not this edit's to write."""

    block: str
    item: str
    field: str
    value: Any


@dataclass(frozen=True)
class Insert:
    """Add an item to ``block``: a ref for ``alone`` and ``open``, else the
    item's ``(key, value)`` pairs, values as :class:`Replace` takes them."""

    block: str
    item: Union[str, Tuple[Tuple[str, Any], ...]]


@dataclass(frozen=True)
class Delete:
    """Remove ``item`` from ``block``."""

    block: str
    item: str


@dataclass(frozen=True)
class SetEntries:
    """Write the external row ``row`` (north, south, west, east, or
    ``unplaced`` for ``unplaced.pins``) as ``entries``, rail names and port
    refs in order, each written as given. An absent row is added (an edge row
    after the last one, with the ``edges`` key when absent; ``unplaced`` as a
    root block after ``system``); an empty ``entries`` removes the row, and the
    ``edges`` key or the ``unplaced`` block with its last row. An edge row whose
    entries, by what they stand for, begin ``entries`` keeps its bytes and has
    the rest added before its ``]``, so a range or a comment in it stays."""

    row: str
    entries: Tuple[str, ...]


@dataclass(frozen=True)
class Place:
    """Write ``at`` and, when ``rotation`` is not None, ``rotation`` after
    ``die`` on a die line that has no ``at``. A rotation of 0 is written when
    it is given. ``at`` is an (x, y) pair; ``rotation`` is 0, 90, 180 or 270."""

    die: str
    at: Tuple[Any, Any]
    rotation: Optional[int] = None


@dataclass(frozen=True)
class SetSize:
    """Set the carrier's size, in um, or add it after ``top_cell`` when the
    carrier line has none. None is refused: a size is not dropped by this edit."""

    size: Any


Edit = Union[Replace, Insert, Delete, SetEntries, Place, SetSize]


@dataclass(frozen=True)
class Change:
    """One change as the file shows it: the text before and after, None for a
    line or field that is not there on that side. ``line`` is the input's,
    1-based; an inserted line gives the line it follows."""

    block: str
    item: str
    field: Optional[str]
    old: Optional[str]
    new: Optional[str]
    line: int


@dataclass(frozen=True)
class Patch:
    text: bytes
    #: A unified diff, ``a/<name>`` to ``b/<name>``; empty when nothing moved.
    diff: str
    #: The sha256 of the bytes patched, for the caller's check before it writes.
    sha256_before: str
    changes: Tuple[Change, ...]


@dataclass(frozen=True)
class EditFinding:
    """Why an edit cannot be written. ``code`` is the contract; the message is
    for a person and may change."""

    code: str
    line: int
    port: Optional[str]
    message: str


class EditRefused(SystemSpecError):
    """An edit the source cannot hold, with every finding that refuses it."""

    def __init__(self, findings: Sequence[EditFinding]):
        self.findings = tuple(findings)
        super().__init__("\n".join(f.message for f in self.findings))


# ----------------------------------------------------------------------
# Text and endings
# ----------------------------------------------------------------------
def decode(data: bytes) -> Tuple[str, bool]:
    """The text with LF endings, and whether the bytes used CRLF throughout."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise EditRefused([EditFinding("not_a_source", 0, None,
                                       f"The file is not UTF-8 text ({exc.reason}).")]) from None
    crlf = text.count("\r\n")
    if crlf and text.count("\n") == crlf and text.count("\r") == crlf:
        return text.replace("\r\n", "\n"), True
    if "\r" in text:
        raise EditRefused([EditFinding(
            "line_endings_mixed", 0, None,
            "The file mixes line endings; save it with one kind (LF or CRLF) and edit again.")])
    return text, False


def _encode(text: str, crlf: bool) -> bytes:
    return (text.replace("\n", "\r\n") if crlf else text).encode("utf-8")


def refuse_unhandled_entries(source: Source, command: str) -> None:
    """:class:`EditRefused` when ``command`` does not handle ``source``'s
    carrier device entries yet, in the one sentence the guard gives
    (:func:`.macros.entries_not_handled`): the file reads as a source, so no
    "fix it with check" goes before it."""
    found = entries_not_handled(source, command)
    if found is not None:
        raise EditRefused([EditFinding(found.code, found.line, None, found.message)])


def not_a_source(findings: Sequence[Finding]) -> EditRefused:
    lines = [EditFinding("not_a_source", 0, None,
                         "The file does not read as a source; fix it with "
                         "`chiplet-system-description check` first.")]
    lines += [EditFinding("not_a_source", f.line, None, f.render("system.chiplet"))
              for f in findings]
    return EditRefused(lines)


def refused_plan(refusals: Sequence[Finding]) -> EditRefused:
    """A file whose plan an edit cannot use. What is wrong with the package is
    said alone, as itself: the file is not at fault, and the rest follows from it."""
    package = [f for f in refusals if f.code in PACKAGE_CODES]
    if package:
        return EditRefused([EditFinding(f.code, f.line, None, f.message) for f in package])
    return not_a_source(refusals)


# ----------------------------------------------------------------------
# The composed file
# ----------------------------------------------------------------------
def _get(item: yaml.Node, key: str) -> Optional[yaml.Node]:
    for k, v in item.value:
        if k.value == key:
            return v
    return None


def identity(block: str, item: yaml.Node) -> str:
    """The name an edit gives ``item`` of ``block``."""
    if block in ("alone", "open"):
        return item.value
    if block == "dies":
        return _get(item, "id").value
    if block == "links":
        return _get(item, "a").value
    if block == "rails":
        return _get(item, "name").value
    ends, ports = _get(item, "ends"), _get(item, "ports")
    return f"{ends.value[0].value}.{expand(ports.value[0].value)[0]}"


def new_identity(block: str, item: Union[str, Sequence[Tuple[str, Any]]]) -> str:
    """The name :func:`identity` gives an item an :class:`Insert` adds."""
    if block in ("alone", "open"):
        return item
    fields = dict(item)
    if block == "dies":
        return fields["id"]
    if block == "links":
        return fields["a"]
    if block == "rails":
        return fields["name"]
    return f"{fields['ends'][0]}.{expand(collapse(list(fields['ports']))[0])[0]}"


class Composed:
    """A source's composed system block: its block nodes and items by identity."""

    def __init__(self, text: str):
        self.text = text
        self.starts = [0]
        for n, ch in enumerate(text):
            if ch == "\n":
                self.starts.append(n + 1)
        root = yaml.compose(text, Loader=yaml.SafeLoader)
        self.roots = {k.value: (k, v) for k, v in root.value}
        self.system = self.roots["system"][1]
        self.keys: Dict[str, Tuple[yaml.Node, yaml.Node]] = {}
        self.items: Dict[Tuple[str, str], yaml.Node] = {}
        #: Carrier device entries by id, under ``macros``: apart from
        #: :attr:`items`, since no edit inserts, deletes or names one.
        self.entries: Dict[Tuple[str, str], yaml.Node] = {}
        self.edges: List[yaml.Node] = []
        #: Each edge row by its edge, and the ``edges`` mapping (None: absent).
        self.rows: Dict[str, yaml.Node] = {}
        self.edges_node: Optional[yaml.Node] = None
        for key, value in self.system.value:
            self.keys[key.value] = (key, value)
            if key.value in BLOCKS:
                for item in value.value:
                    self.items[(key.value, identity(key.value, item))] = item
            elif key.value == "macros":
                for item in value.value:
                    self.entries[("macros", _get(item, "id").value)] = item
            elif key.value == "external":
                edges = _get(value, "edges")
                if edges is not None:
                    self.edges_node = edges
                    self.edges = [edge for _, edge in edges.value]
                    self.rows = {k.value: edge for k, edge in edges.value}
        #: The ``unplaced.pins`` flow list, when the file has one.
        unplaced = self.roots.get("unplaced")
        self.pins: Optional[yaml.Node] = _get(unplaced[1], "pins") if unplaced else None

    def item(self, block: str, name: str) -> yaml.Node:
        try:
            return self.entries[(block, name)] if block == "macros" else self.items[(block, name)]
        except KeyError:
            raise ValueError(f"{block} has no item {name!r}") from None

    def line_span(self, row: int) -> Tuple[int, int]:
        """The 0-based line ``row``, from its first byte to past its newline."""
        end = self.starts[row + 1] if row + 1 < len(self.starts) else len(self.text)
        return self.starts[row], end

    def names(self) -> Dict[Tuple[str, int], str]:
        """Each item's identity by (block, 1-based line)."""
        return {(block, node.start_mark.line + 1): name
                for (block, name), node in self.items.items()}


def item_names(text: str) -> Dict[Tuple[str, int], str]:
    """The identity of each item in ``text`` by (block, 1-based line)."""
    return Composed(text).names()


# ----------------------------------------------------------------------
# Writing values
# ----------------------------------------------------------------------
def ref_list(refs: Sequence[str]) -> List[str]:
    """Refs as written: consecutive runs on one instance collapse into a range."""
    out: List[str] = []
    run: List[PortRef] = []

    def flush():
        if run:
            out.extend(f"{run[0].instance}.{name}" for name in collapse([r.port for r in run]))
            run.clear()

    for text in refs:
        ref = parse_ref(text)
        if run and ref.instance != run[0].instance:
            flush()
        run.append(ref)
    flush()
    return out


def _value_text(block: str, key: str, value: Any) -> str:
    if key in ("at", "size"):
        return f"[{number(quantized(value[0]))}, {number(quantized(value[1]))}]"
    if key == "rotation":
        return str(int(value))
    if key in KEPT_AS_WRITTEN:
        return exact(value)
    if key in RAIL_REQUIREMENT_KEYS or key == "ir_drop_limit_percent":
        return number(value)
    if key == "power":
        return power_text(value)
    if key == "ports":
        return flow_list(ref_list(value) if block == "rails" else collapse(list(value)))
    if key == "ends":
        return flow_list(value)
    return scalar(value)


def item_line(block: str, item: Union[str, Sequence[Tuple[str, Any]]]) -> str:
    """The text after ``- `` for a new item."""
    if block in ("alone", "open"):
        return scalar(item)
    fields = dict(item)
    if block == "links" and fields.get("net") == "_".join(fields["a"].split(".", 1)):
        fields.pop("net")  # the default needs no field
    order = ITEM_KEYS[block]
    unknown = set(fields) - set(order)
    if unknown:
        raise ValueError(f"{block}: no field {sorted(unknown)[0]!r}")
    return "{" + ", ".join(f"{k}: {_value_text(block, k, fields[k])}" for k in order
                           if fields.get(k) is not None) + "}"


def _decimal(node: yaml.Node) -> Optional[Decimal]:
    try:
        return quantized(Decimal(node.value))
    except (InvalidOperation, TypeError, ValueError):
        return None


# ----------------------------------------------------------------------
# The patch
# ----------------------------------------------------------------------
class _Spans:
    def __init__(self):
        self.edits: List[Tuple[int, int, int, str]] = []

    def put(self, start: int, end: int, new: str) -> None:
        self.edits.append((start, end, len(self.edits), new))

    def apply(self, text: str) -> str:
        """Every span, last first; inserts at one index land in the order made."""
        spans = sorted(self.edits, key=lambda e: (e[0], e[2]))
        out, at = [], 0
        for start, end, _, new in spans:
            if start < at:
                raise ValueError("two edits touch the same bytes")
            out.append(text[at:start])
            out.append(new)
            at = end
        out.append(text[at:])
        return "".join(out)

    def copy(self) -> "_Spans":
        """A span list the caller can extend without touching this one."""
        other = _Spans()
        other.edits = list(self.edits)
        return other


def _rotation(value) -> int:
    """``value`` as one of 0, 90, 180 or 270."""
    turned = int(value)
    if turned not in ROTATIONS:
        raise ValueError(f"rotation {value!r} is not 0, 90, 180 or 270")
    return turned


class _Patcher(_ExternalRows):
    def __init__(self, text: str):
        self.text = text
        self.doc = Composed(text)
        self.spans = _Spans()
        self.changes: List[Change] = []
        self.deleted: Dict[str, set] = {}
        self.touched: set = set()
        #: Inserts per block, in the order made: (identity, line text).
        self.inserts: Dict[str, List[Tuple[str, str]]] = {}
        #: External rows written whole, by row (:class:`SetEntries`).
        self.whole_rows: Dict[str, Tuple[str, ...]] = {}
        #: Rails an edit renames, old name to new; their entries follow in
        #: :meth:`place_entries`.
        self.renamed: Dict[str, str] = {}
        #: Parameters added to an entry that did not state them, by entry id.
        self.added_params: Dict[str, Dict[str, str]] = {}
        #: Each parameter an edit set, by (entry id, name).
        self.set_params: Set[Tuple[str, str]] = set()

    def change(self, block, item, field, old, new, line):
        self.changes.append(Change(block, item, field, old, new, line))

    def no_aliases(self, what: str) -> None:
        """Refuse ``what`` in a file that uses YAML aliases. A value held by
        reference is another place's too, so writing it here would change both,
        or land on the place that holds it."""
        if any(isinstance(token, yaml.AliasToken) for token in yaml.scan(self.text)):
            raise EditRefused([EditFinding(
                "not_expressible", 0, None,
                f"{what} cannot be written in a file that uses YAML "
                "aliases (*name); write each value out where it is used")])

    # --- replace ------------------------------------------------------------
    def entry_param(self, edit: Replace) -> None:
        """Set one number in an entry's ``params``, written as :func:`exact`
        writes it: in place when the entry states it, else added after the ones
        it states."""
        name = edit.field.removeprefix(ENTRY_PARAM)
        if not edit.field.startswith(ENTRY_PARAM) or not name:
            raise ValueError(f"macros: field {edit.field!r} cannot be replaced")
        value = edit.value
        if not is_number(float(value) if isinstance(value, Decimal) else value):
            raise ValueError(f"macros: {edit.field} takes a number, not {value!r}")
        entry = self.doc.item("macros", edit.item)
        self.no_aliases(f"macros: {edit.item} {edit.field}")
        if (edit.item, name) in self.set_params:
            raise ValueError(f"macros: {edit.item} {edit.field} is set twice")
        self.set_params.add((edit.item, name))
        new, params = exact(value), _get(entry, "params")
        held = None if params is None else _get(params, name)
        if held is not None:
            # Compared as the reader reads it: YAML 1.1 takes 010 for 8.
            if exact(yaml.safe_load(held.value)) == new:
                return
            self.token(held, new)
        else:
            self.added_params.setdefault(edit.item, {})[name] = new
        self.change("macros", edit.item, edit.field, None if held is None else held.value, new,
                    entry.start_mark.line + 1)

    def place_params(self) -> None:
        """Write the parameters :meth:`entry_param` adds, together per entry."""
        for item, added in self.added_params.items():
            entry = self.doc.item("macros", item)
            text = ", ".join(f"{scalar(name)}: {value}" for name, value in added.items())
            params = _get(entry, "params")
            if params is None:
                at = _get(entry, "device").end_mark.index
                text = f", params: {{{text}}}"
            elif params.value:
                at = params.value[-1][1].end_mark.index
                text = f", {text}"
            else:
                # Before its brace: an anchor or a tag may stand before the opening one.
                at = params.end_mark.index - 1
            self.spans.put(at, at, text)

    def replace(self, edit: Replace) -> None:
        if edit.block == "macros":
            self.entry_param(edit)
            return
        if edit.field not in FIELDS.get(edit.block, ()):
            raise ValueError(f"{edit.block}: field {edit.field!r} cannot be replaced")
        item = self.doc.item(edit.block, edit.item)
        self.touched.add((edit.block, edit.item))
        line = item.start_mark.line + 1
        node = _get(item, edit.field)
        placing = edit.field in ("at", "rotation") and edit.value is not None
        if edit.block == "dies" and placing and _get(item, "at") is None:
            raise ValueError(f"dies: {edit.item} has no at; place it")
        if edit.field == "at" and edit.value is not None:
            moved = False
            for i, value in enumerate(edit.value):
                if _decimal(node.value[i]) != quantized(value):
                    self.token(node.value[i], number(quantized(value)))
                    moved = True
            if moved:
                self.change(edit.block, edit.item, "at", self.written(node),
                            _value_text("dies", "at", edit.value), line)
            return
        if edit.field == "rotation" and edit.value is not None:
            turned = _rotation(edit.value)
            if node is not None and int(node.value) != turned:
                self.token(node, str(turned))
                self.change("dies", edit.item, "rotation", node.value, str(turned), line)
            elif node is None and turned != 0:
                at = _get(item, "at")
                self.spans.put(at.end_mark.index, at.end_mark.index, f", rotation: {turned}")
                self.change("dies", edit.item, "rotation", None, str(turned), line)
            return
        if edit.value is None and edit.field in REQUIRED_KEYS[edit.block]:
            raise ValueError(f"{edit.block}: field {edit.field!r} is required")
        new = None if edit.value is None else _value_text(edit.block, edit.field, edit.value)
        old = None if node is None else self.written(node)
        if edit.field == "ports" and node is not None:
            current = [n.value for n in node.value]
            wanted = (ref_list(edit.value) if edit.block == "rails"
                      else collapse(list(edit.value)))
            if self._expanded(current, edit.block) == self._expanded(wanted, edit.block):
                return
        elif node is not None and edit.value is not None and (
                same_exact(node.value, str(edit.value))
                if edit.field in KEPT_AS_WRITTEN else node.value == edit.value):
            return
        if node is None and edit.value is None:
            return
        if edit.value is None:
            pairs = item.value
            k = next(i for i, (key, _) in enumerate(pairs) if key.value == edit.field)
            self.spans.put(pairs[k - 1][1].end_mark.index, pairs[k][1].end_mark.index, "")
        elif node is not None:
            self.token(node, new)
        else:
            order = ITEM_KEYS[edit.block]
            ahead = set(order[:order.index(edit.field)])
            after = [v for k, v in item.value if k.value in ahead][-1]
            self.spans.put(after.end_mark.index, after.end_mark.index, f", {edit.field}: {new}")
        self.change(edit.block, edit.item, edit.field, old, new, line)
        if edit.block == "rails" and edit.field == "name":
            self.no_aliases(f"rails: the new name of {edit.item}")
            self.renamed[edit.item] = edit.value

    def rename_power_rails(self) -> None:
        """Each ``power_rail`` that names a renamed rail, under its new name."""
        gone = self.deleted.get("rails", set())
        for (block, name), item in self.doc.items.items():
            node = _get(item, "power_rail") if block == "rails" and name not in gone else None
            if node is not None and node.value in self.renamed:
                new = scalar(self.renamed[node.value])
                self.change("rails", name, "power_rail", self.written(node), new,
                            item.start_mark.line + 1)
                self.token(node, new)

    def set_size(self, edit: SetSize) -> None:
        """Set the carrier's size, or add it after ``top_cell`` when absent."""
        if edit.size is None:
            raise ValueError("carrier: field 'size' cannot be dropped")
        carrier = self.doc.keys["carrier"][1]
        node, line = _get(carrier, "size"), carrier.start_mark.line + 1
        new = _value_text("carrier", "size", edit.size)
        if node is not None:
            if [_decimal(n) for n in node.value] != [quantized(v) for v in edit.size]:
                self.token(node, new)
                self.change("carrier", "carrier", "size", self.written(node), new, line)
            return
        top = _get(carrier, "top_cell")
        if carrier.flow_style:
            self.spans.put(top.end_mark.index, top.end_mark.index, f", size: {new}")
        else:
            key = next(k for k, v in carrier.value if v is top)
            indent = " " * key.start_mark.column
            _, at = self.doc.line_span(top.end_mark.line)
            self.spans.put(at, at, f"{indent}size: {new}\n")
        self.change("carrier", "carrier", "size", None, new, line)

    def place(self, edit: Place) -> None:
        """Write ``at`` and ``rotation`` after ``die`` on a die line that has
        neither. ``rotation`` is written only when the edit gives one, 0 included."""
        item = self.doc.item("dies", edit.die)
        if _get(item, "at") is not None:
            raise ValueError(f"dies: {edit.die} already has an at")
        if ("dies", edit.die) in self.touched:
            raise ValueError(f"dies: {edit.die} is placed twice")
        self.touched.add(("dies", edit.die))
        turned = None if edit.rotation is None else _rotation(edit.rotation)
        line = item.start_mark.line + 1
        die = _get(item, "die")
        at_text = _value_text("dies", "at", edit.at)
        text = f", at: {at_text}"
        self.change("dies", edit.die, "at", None, at_text, line)
        if turned is not None:
            text += f", rotation: {turned}"
            self.change("dies", edit.die, "rotation", None, str(turned), line)
        self.spans.put(die.end_mark.index, die.end_mark.index, text)

    @staticmethod
    def _expanded(written: Sequence[str], block: str) -> List[str]:
        out: List[str] = []
        for text in written:
            if block == "rails":
                ref = parse_ref(text)
                out.extend(f"{ref.instance}.{p}" for p in expand(ref.port))
            else:
                out.extend(expand(text))
        return out

    def token(self, node: yaml.Node, new: str) -> None:
        self.spans.put(node.start_mark.index, node.end_mark.index, new)

    def written(self, node: yaml.Node) -> str:
        return self.text[node.start_mark.index:node.end_mark.index]

    # --- delete and insert ----------------------------------------------------
    def delete(self, edit: Delete) -> None:
        item = self.doc.item(edit.block, edit.item)
        row = item.start_mark.line
        self.spans.put(*self.doc.line_span(row), "")
        self.deleted.setdefault(edit.block, set()).add(edit.item)
        written = self.text[slice(*self.doc.line_span(row))].rstrip("\n")
        self.change(edit.block, edit.item, None, written, None, row + 1)

    def insert(self, edit: Insert) -> None:
        if edit.block not in BLOCKS:
            raise ValueError(f"an item cannot be inserted into {edit.block!r}")
        if edit.block not in ("alone", "open"):
            missing = [k for k in REQUIRED_KEYS[edit.block] if dict(edit.item).get(k) is None]
            if missing:
                raise ValueError(f"an item without {missing[0]!r} cannot be inserted into "
                                 f"{edit.block!r}")
        name = new_identity(edit.block, edit.item)
        self.inserts.setdefault(edit.block, []).append((name, item_line(edit.block, edit.item)))

    def place_inserts(self) -> None:
        # two new blocks may land after one line: they go in the order the
        # format writes blocks, whatever the order the edits came in
        for block in sorted(self.inserts, key=SYSTEM_KEYS.index):
            lines = self.inserts[block]
            seq = self.doc.keys[block][1] if block in self.doc.keys else None
            if seq is not None and seq.value:
                last = seq.value[-1]
                indent = self.text[self.doc.starts[last.start_mark.line]:
                                   last.start_mark.index - 2]
                row = last.start_mark.line
                head = ""
            elif seq is not None:
                # an empty flow list (``dies: []``, format 1.3): its line
                # becomes the block key
                indent, row, head = "    ", seq.start_mark.line, f"  {block}:\n"
                self.spans.put(*self.doc.line_span(row), "")
            else:
                indent = "    "
                previous = [k for k in SYSTEM_KEYS[:SYSTEM_KEYS.index(block)] if k in self.doc.keys]
                # The new block goes after the last line of the block before it,
                # so a comment above the next key stays with that key.
                row = last_row(self.doc.keys[previous[-1]][1])
                head = f"  {block}:\n"
            _, at = self.doc.line_span(row)
            body = inserted_at_end(
                self.text, at, head + "".join(f"{indent}- {line}\n" for _, line in lines))
            self.spans.put(at, at, body)
            for name, line in lines:
                self.change(block, name, None, None, f"{indent}- {line}", row + 1)

    def drop_empty_blocks(self) -> None:
        for block, gone in self.deleted.items():
            seq = self.doc.keys[block][1]
            if len(gone) == len(seq.value) and not self.inserts.get(block):
                key = self.doc.keys[block][0]
                self.spans.put(*self.doc.line_span(key.start_mark.line), "")

    def check(self) -> None:
        for block, gone in self.deleted.items():
            both = {(block, name) for name in gone} & self.touched
            if both:
                raise ValueError(f"{sorted(both)[0]} is both replaced and deleted")
        for block, lines in self.inserts.items():
            names = [name for name, _ in lines]
            kept = {n for b, n in self.doc.items if b == block} - self.deleted.get(block, set())
            twice = sorted({n for n in names if names.count(n) > 1} | (set(names) & kept))
            if twice:
                raise ValueError(f"{block} would hold two items {twice[0]!r}")


def _restamp(patcher: "_Patcher", before, name: str) -> None:
    """Set the stamp to the lowest minor the patched content needs, when the
    edits added content of a higher minor than the stamp (a rail's ``volts``, say)
    or took away what needed more (placing an unplaced source); else it stays
    as the author wrote it. The content is read once, under the highest minor
    this reader implements, to learn what it needs; content that does not read
    there leaves the stamp, and the check after it reports why."""
    stamp = patcher.doc.roots["format_version"][1]
    have = cfio.parse_format_version(stamp.value)
    if have is None:
        return

    def read(version: str):
        trial = patcher.spans.copy()
        trial.put(stamp.start_mark.index, stamp.end_mark.index, quote(version))
        return check_text(trial.apply(patcher.text), name)

    chosen = choose_stamp(read, have[0], keep_unless=(have, content_minor(before)))
    if chosen.version is None:
        return
    patcher.token(stamp, quote(chosen.version))
    patcher.change("format_version", "format_version", None, patcher.written(stamp),
                   quote(chosen.version), stamp.start_mark.line + 1)


def patch_system(data: bytes, edits: Sequence[Edit], *, name: str = "system.chiplet") -> Patch:
    """``data`` with ``edits`` applied, and nothing else changed but the stamp
    when the edits leave content that needs another minor (:func:`_restamp`)."""
    sha = hashlib.sha256(data).hexdigest()
    text, crlf = decode(data)
    source, findings = check_text(text, name)
    if findings or source is None:
        raise not_a_source(findings)
    patcher = _Patcher(text)
    for edit in edits:
        if isinstance(edit, Replace):
            patcher.replace(edit)
        elif isinstance(edit, Delete):
            patcher.delete(edit)
        elif isinstance(edit, Insert):
            patcher.insert(edit)
        elif isinstance(edit, SetEntries):
            patcher.set_entries(edit)
        elif isinstance(edit, Place):
            patcher.place(edit)
        elif isinstance(edit, SetSize):
            patcher.set_size(edit)
        else:
            raise TypeError(f"not an edit: {edit!r}")
    patcher.check()
    patcher.place_params()
    patcher.place_inserts()
    patcher.place_entries()
    patcher.rename_power_rails()
    patcher.drop_empty_blocks()
    if patcher.spans.apply(text) == text:
        return Patch(data, "", sha, ())
    _restamp(patcher, source, name)
    new = patcher.spans.apply(text)
    again, findings = check_text(new, name)
    if findings or again is None:
        raise SourceError(name, findings or [Finding(0, "the patched file is not a source")])
    diff = "".join(difflib.unified_diff(text.splitlines(True), new.splitlines(True),
                                        f"a/{name}", f"b/{name}"))
    changes = tuple(sorted(patcher.changes, key=lambda c: c.line))
    return Patch(_encode(new, crlf), diff, sha, changes)
