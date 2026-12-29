# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The interposer LVS reference netlist, written from a ``.chiplet``.

The interposer PDK's LVS deck (``libs.tech/klayout/tech/lvs``) compares a
carrier's labeled connectivity with a reference SPICE netlist. This module
writes that reference from the design, independently of whoever labels the
layout, so the deck can check the two against each other. The file is
LF-terminated ASCII lines, one more for each carrier device of the design::

    * intended interposer connectivity, from design.chiplet sha256 <hex>
    .SUBCKT <carrier top cell> <port> <port> ...
    C1 VDD VSS <device> w=10u l=5u
    .ENDS <carrier top cell>

The header names the SHA-256 of the design file's bytes; the deck's runner
refuses a reference whose design is not the one the labels were written from.
The subckt name is the carrier GDS top cell, taken as given, never derived: a
wrong one stops the deck rather than passing. A carrier with no devices has a
subckt that holds ports only.

The ports are the net set: every net that lands on the carrier, which is a
net with a netlist connection to a ``die`` mounted ``flip_chip``, or a net that
an io_pad of the interposer names. The label writer labels exactly this set.
Anything the rule does not cover is refused rather than guessed: a connection to
any other component, an external netlist, more than one interposer. Ports are
sorted by byte order, on one line, with no ``+`` continuation.

Every carrier device has its line, wired or not, since the deck finds each one
in the layout. The line gives the device's terminals in the order of the
technology package and its parameters with the package's units; the design file
states neither, so a design with devices is written with the package its
revision names. The first letter is C, L or R by what the package derives for
the device: a capacitance, an inductance, or a resistance alone. A net between
devices only is no port, because no pad names it. A terminal on no net gets a
net of its own, ``C1.MINUS``, with a ``_`` for each net already named so.

Names are written raw and never escaped. KLayout's SPICE reader folds case and
keeps every printable ASCII character inside a name except whitespace, ``=``,
quotes and ``\\``; a leading ``*`` ends the line, and a ``PARAMS:`` prefix is a
reader error. A name the reader would not keep as written is refused, and so
are two names equal but for case, which the reader would merge into one port.
The top cell is held to the stricter set a subckt name keeps.

Usage::

    python -m chiplet_system_description.interposer_reference --design design.chiplet \\
        --top INTERPOSER --out intended_interposer.cir [--package <package root>]

The output is created, never overwritten. Exit status: 0 written, 1 internal
error, 2 usage, 3 refused.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Set, Tuple

import yaml

from ._cfio import cfio
from .connectivity import refusal
from .errors import SystemSpecError
from .source.checked import read_package_devices
from .source.plan_entries import CarrierDevice, PackageDevices
from .source.scalars import exact

HEADER = "* intended interposer connectivity, from design.chiplet sha256 "

EXIT_OK = 0
EXIT_INTERNAL = 1
EXIT_USAGE = 2
EXIT_REFUSED = 3

#: Printable ASCII but space, ``=``, the quotes and the backslash.
_PORT_RE = re.compile(r"[!#-&(-<>-\[\]-~]+\Z")
_TOP_RE = re.compile(r"[A-Za-z0-9_./:\[\]]+\Z")
_CARD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*\Z")

PACKAGE_NOT_GIVEN = ("the design has carrier devices ({ids}), and the reference needs the technology "
                     "package they were read from; give it with --package <package root>")
PACKAGE_OTHER = ("--package {root} is {given}, and the design's carrier devices were read from "
                 "{wanted}; give that package")
DEVICE_UNKNOWN = ("{id}: the package at {root} has no carrier device {device!r} with a capacitance, "
                  "an inductance or a resistance among its derived values, so it has no line in "
                  "the reference")
DEVICE_DIFFERS = ("{id}: the design and the package at {root} do not agree on the parameters or "
                  "terminals of device {device}: {names}")
DEVICE_NAME = ("{id}: its line in the reference would be named {name}, which is not a name of its "
               "own there; use another id for this device")


class InterposerReferenceRefused(SystemSpecError):
    """No reference can be written. ``refusals`` lists every reason."""

    def __init__(self, refusals: List[Dict[str, Any]]):
        self.refusals = list(refusals)
        super().__init__("; ".join(r["message"] for r in self.refusals))

    @property
    def codes(self) -> List[str]:
        return sorted({r["code"] for r in self.refusals})


def _params_prefix(name: str) -> bool:
    return name.upper().startswith("PARAMS:")


class _Netlist(NamedTuple):
    ports: List[str]                    # the nets that land on the carrier, by byte order
    net_of: Dict[Tuple[str, str], str]  # (component, pin): its net
    names: Set[str]                     # every net, one with no connection too


def net_set(doc: Dict[str, Any], out: List[dict]) -> List[str]:
    """The nets that land on the carrier, sorted by byte order. Refusals go to ``out``."""
    return _read_netlist(doc, out).ports


def _read_netlist(doc: Dict[str, Any], out: List[dict]) -> _Netlist:
    """The design's nets, read once. Refusals go to ``out``."""
    comps = doc.get("components") or []
    by_id: Dict[str, Dict[str, Any]] = {}
    for comp in comps:
        if comp["id"] in by_id:
            out.append(refusal("component_repeated", f"two components are named {comp['id']!r}"))
        by_id.setdefault(comp["id"], comp)
    carriers = [comp for comp in comps if comp["type"] == "interposer"]
    if len(carriers) != 1:
        out.append(refusal("interposer_count", f"the design has {len(carriers)} interposers; "
                           f"the net set is read from exactly one"))
    netlist = doc.get("netlist") or {}
    if not isinstance(netlist, dict):
        out.append(refusal("design_unreadable", "netlist is not a mapping"))
        netlist = {}
    rows = netlist.get("nets") or []
    if not isinstance(rows, list):
        out.append(refusal("design_unreadable", "netlist.nets is not a list"))
        rows = []
    if netlist.get("external_netlist"):
        out.append(refusal("external_netlist", f"the nets are kept in "
                           f"{netlist['external_netlist']!r}, which this writer does not read"))
    names, ports, owner = set(), set(), {}
    for net in rows:
        name = net.get("name") if isinstance(net, dict) else None
        conns = net.get("connections") if isinstance(net, dict) else None
        if not isinstance(name, str) or not name:
            out.append(refusal("net_unnamed", f"a netlist net has no name: {net!r}"))
            continue
        if name in names:
            out.append(refusal("net_repeated", f"two netlist nets are named {name!r}"))
        names.add(name)
        if not isinstance(conns, (list, type(None))):
            out.append(refusal("design_unreadable", f"net {name!r}: connections is not a list"))
            continue
        for conn in conns or []:
            comp = by_id.get(conn.get("component")) if isinstance(conn, dict) else None
            if comp is None or not isinstance(conn.get("pin"), str) or not conn["pin"]:
                out.append(refusal("connection_unknown", f"net {name!r} connects {conn!r}, "
                                   f"which names no component and pin"))
                continue
            terminal = (comp["id"], conn["pin"])
            if terminal in owner and owner[terminal] != name:
                out.append(refusal("terminal_on_two_nets", f"{terminal[0]}.{terminal[1]} is on "
                                   f"net {owner[terminal]!r} and on net {name!r}"))
            owner.setdefault(terminal, name)
            if comp["type"] == "die" and comp.get("orientation") == "flip_chip":
                ports.add(name)
            elif comp["type"] != cfio.CARRIER_DEVICE_TYPE:
                out.append(refusal(
                    "connection_off_carrier",
                    f"net {name!r} connects {comp['id']} (type {comp['type']!r}, orientation "
                    f"{comp.get('orientation')!r}); only a flip_chip die lands on the carrier"))
    for carrier in carriers:
        pads = carrier.get("io_pads") or []
        if not isinstance(pads, list) or not all(isinstance(pad, dict) for pad in pads):
            out.append(refusal("design_unreadable", f"{carrier['id']}: io_pads is not a list "
                               f"of mappings"))
            continue
        for pad in pads:
            net = pad.get("net")
            if net is None or net == "":
                continue  # a pad with no net is no landing of any net
            if not isinstance(net, str):
                out.append(refusal("design_unreadable", f"io_pad {pad.get('id')!r} has the net {net!r}"))
                continue
            if net not in names:
                out.append(refusal("io_pad_net_unknown", f"io_pad {pad.get('id')!r} names the "
                                   f"net {net!r}, which no netlist net carries"))
            ports.add(net)
    return _Netlist(sorted(ports, key=lambda name: name.encode("utf-8")), owner, names)


def _package_of(doc: Dict[str, Any], ids: List[str], package: Optional[PackageDevices],
                out: List[dict]) -> Optional[PackageDevices]:
    """``package`` when it is the one the design's devices were read from."""
    if package is None:
        out.append(refusal("package_not_given", PACKAGE_NOT_GIVEN.format(ids=", ".join(ids))))
        return None
    carrier = next((comp for comp in doc["components"] if comp["type"] == "interposer"), {})
    technology = carrier.get("technology")
    revision = ((doc.get("technologies") or {}).get(technology) or {}).get("package_revision")
    if (package.technology, package.revision) != (technology, revision):
        out.append(refusal("package_other", PACKAGE_OTHER.format(
            root=package.root, given=f"{package.technology} {package.revision}",
            wanted=f"{technology} {revision}")))
        return None
    return package


def device_lines(doc: Dict[str, Any], netlist: _Netlist, package: Optional[PackageDevices],
                 out: List[dict]) -> Tuple[List[str], List[str]]:
    """The line of each carrier device, in the design's order, and the nets they
    name. Refusals go to ``out``; a design with no device has no line and needs
    no ``package``."""
    comps = [comp for comp in doc.get("components") or []
             if comp["type"] == cfio.CARRIER_DEVICE_TYPE]
    if not comps:
        return [], []
    package = _package_of(doc, [comp["id"] for comp in comps], package, out)
    if package is None:
        return [], []
    net_of = netlist.net_of
    taken = {name.upper() for name in netlist.names}
    lines, nets, names = [], [], {}
    for comp in comps:
        ident, device = comp["id"], package.get(comp.get("device"))
        letter = device and device.letter
        if not letter:
            out.append(refusal("device_unknown", DEVICE_UNKNOWN.format(
                id=ident, device=comp.get("device"), root=package.root)))
            continue
        params = comp.get("params") or {}
        strange = sorted(set(params) ^ set(device.defaults)) + sorted(
            pin for end, pin in net_of if end == ident and pin not in device.terminals)
        if strange:
            out.append(refusal("device_not_of_package", DEVICE_DIFFERS.format(
                id=ident, device=device.name, names=", ".join(strange), root=package.root)))
            continue
        # The letter alone names no element, so an id that is only the letter gets it in front.
        name = ident if ident[:1].upper() == letter and ident[1:] else f"{letter}_{ident}"
        if not _CARD_RE.match(name) or names.setdefault(name.upper(), ident) != ident:
            out.append(refusal("device_name", DEVICE_NAME.format(id=ident, name=name)))
        ends = []
        for terminal in device.terminals:
            net = net_of.get((ident, terminal))
            if net is None:
                net = f"{ident}.{terminal}"
                while net.upper() in taken:
                    net += "_"
                taken.add(net.upper())
            ends.append(net)
        nets += ends
        sizes = [f"{key}={exact(params[key])}{'u' if device.units.get(key) == 'um' else ''}"
                 for key in device.defaults]
        lines.append(" ".join([name, *ends, device.name, *sizes]))
    return lines, nets


def _check_names(top: str, ports: List[str], out: List[dict], inner: List[str] = ()) -> None:
    if not _TOP_RE.match(top) or _params_prefix(top):
        out.append(refusal("top_cell_name", f"top cell {top!r}: a subckt name keeps only "
                           f"letters, digits and _ . / : [ ], with no PARAMS: prefix"))
    folded: Dict[str, List[str]] = {}
    for name in [*ports, *sorted(set(inner) - set(ports))]:
        if not _PORT_RE.match(name) or name.startswith("*") or _params_prefix(name):
            out.append(refusal("port_name", f"net {name!r} cannot be a port as written: "
                               f"KLayout's SPICE reader would not keep it"))
        folded.setdefault(name.upper(), []).append(name)
    for names in folded.values():
        if len(names) > 1:
            out.append(refusal("port_case_collision", f"nets {names!r} differ only in case; "
                               f"the reader would read them as one port"))
    if not ports:
        out.append(refusal("no_ports", "no net lands on the carrier, so there is nothing to compare"))


def reference_text(raw: bytes, top: str, package: Optional[PackageDevices] = None) -> str:
    """The reference netlist for the design whose file bytes are ``raw``.
    ``package`` is the technology package its carrier devices were read from, as
    :func:`~.source.checked.read_package_devices` returned it."""
    out: List[dict] = []
    try:
        doc = cfio.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError, cfio.ChipletFormatError) as exc:
        raise InterposerReferenceRefused([refusal("design_unreadable", str(exc))]) from None
    netlist = _read_netlist(doc, out)
    ports = netlist.ports
    lines, inner = device_lines(doc, netlist, package, out)
    _check_names(top, ports, out, inner)
    if out:
        raise InterposerReferenceRefused(out)
    sha = hashlib.sha256(raw).hexdigest()
    return "\n".join([f"{HEADER}{sha}", f".SUBCKT {' '.join([top, *ports])}", *lines,
                      f".ENDS {top}", ""])


def write_reference(design, top: str, out, package: Optional[PackageDevices] = None) -> Path:
    """Write the reference for ``design`` to ``out``, which must not exist yet."""
    out = Path(out)
    text = reference_text(Path(design).read_bytes(), top, package)
    with open(out, "x", encoding="ascii", newline="\n") as fh:
        fh.write(text)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m chiplet_system_description.interposer_reference",
        description="Write the interposer LVS reference netlist from a .chiplet.")
    ap.add_argument("--design", required=True, help="the design.chiplet")
    ap.add_argument("--top", required=True, help="the carrier GDS top cell, as the LVS run names it")
    ap.add_argument("--out", required=True, help="the reference .cir to create")
    ap.add_argument("--package", metavar="ROOT", help="the technology package root, the folder "
                    "that holds libs.tech/adk/technology.json; only a design with carrier devices "
                    "needs it")
    args = ap.parse_args(argv)
    try:
        package = None
        if args.package is not None:
            package, refused = read_package_devices(Path(args.package))
            if refused is not None:
                raise InterposerReferenceRefused([refusal("package_unreadable", refused.message)])
            for note in package.notes:
                print(f"note: {note.message}", file=sys.stderr)
        out = write_reference(args.design, args.top, args.out, package)
    except InterposerReferenceRefused as exc:
        for r in exc.refusals:
            print(f"refused ({r['code']}): {r['message']}", file=sys.stderr)
        return EXIT_REFUSED
    except FileExistsError:
        print(f"refused (output_exists): {args.out} exists; the reference is never overwritten",
              file=sys.stderr)
        return EXIT_REFUSED
    except Exception as exc:
        print(f"internal error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_INTERNAL
    print(f"written: {out}")
    return EXIT_OK


__all__ = [
    "HEADER",
    "EXIT_OK",
    "EXIT_INTERNAL",
    "EXIT_USAGE",
    "EXIT_REFUSED",
    "InterposerReferenceRefused",
    "device_lines",
    "net_set",
    "reference_text",
    "write_reference",
    "main",
]


if __name__ == "__main__":
    sys.exit(main())
