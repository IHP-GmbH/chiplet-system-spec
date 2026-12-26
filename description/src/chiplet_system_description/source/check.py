# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""``chiplet-system-description check``: tiers 0 and 1 over a source, as ``file:line: words``.

Tier 0 reads the file alone; tier 1 also reads each die folder and starts no EDA
tool. Tier 1 runs only on a file tier 0 passes, since its findings would
otherwise be about items tier 0 could not read. A source that leaves its
placement to ``packaging-flow place`` (format 1.3) is checked as it stands, so
it can be validated before it is placed: each unplaced die, a carrier with no
size and the pins no edge carries yet are notes, and every other rule runs on
what is placed. Ports the file leaves
unaccounted are printed as lines ready to paste, grouped under the block each
most likely goes in; ``check`` itself never writes the file.

Exit 0: no refusing finding (notes may be printed). Exit 1: findings. Exit 2:
the command line is wrong. Exit 3 (show --json-out only): the document was made
and printed, but the record could not be written; a file already at that path
keeps its bytes. With ``--json`` the same is one document on stdout:
``{"format": "chiplet_system.check", "version": 1, "file", "findings",
"suggestions"}``, each finding ``{"line", "tier", "note", "message", "code"}``
(``code`` names its kind, null for one that has none), and each suggestion one
record per port
``{"port", "block", "line", "replace_line", "choice"}``; records that share a
``choice`` sentence are alternatives, of which one is pasted.

``show --json`` runs the same tiers on the same one read and prints the source as
the document :mod:`.show` describes, with the same meaning of each exit. It opens
``--package`` only for a file with carrier device entries that tier 0 takes,
where ``check`` opens it first and refuses any file over a package it cannot
read. ``--json-out FILE``
writes the same bytes to FILE as well; :mod:`.record_path` checks the path
before the source is read, and writes the file whole or not at all.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, TextIO, Tuple

from .checked import finding_row, read_checked, read_package_devices, refuses
from .document import SYSTEM_KEYS, Finding
from .plan import Suggestion, unaccounted_ports
from . import record_path
from .show import show_document

#: The report's format id and version. The id keeps the package's old name on
#: purpose: it is a format identifier, and renaming it is a format change. A
#: reader that compares them imports these names rather than the literals.
REPORT_FORMAT = "chiplet_system.check"
REPORT_VERSION = 1

#: The help line of ``show``.
SHOW_HELP = ("check the source file, then print its instances, nets and ports as one JSON "
             "document (chiplet_system.show)")

__all__ = ["REPORT_FORMAT", "REPORT_VERSION", "main", "paste_block", "report", "run"]


def run(path: Path, *, tier: int = 1, package: Optional[Path] = None
        ) -> Tuple[List[Finding], Tuple[Suggestion, ...]]:
    """Every finding of ``path`` up to ``tier``, and the suggested lines;
    ``package`` is the technology package root whose manifest's
    ``carrier_devices`` a source's carrier device entries are checked
    against."""
    devices = None
    if package is not None:
        devices, refused = read_package_devices(package)
        if refused is not None:
            return [refused], ()
    result = read_checked(path, tier=tier, devices=devices)
    return result.findings, result.suggestions


def paste_block(path: Path, suggestions: Sequence[Suggestion]) -> List[str]:
    """The lines ready to paste, grouped by block, in the system block's order."""
    if not suggestions:
        return []
    count = len(unaccounted_ports(suggestions))
    out = [f"{path}: {count} die port(s) are not accounted for (tier 1). "
           "Paste each line into its block:"]
    groups: Dict[Tuple[str, Optional[int]], List[str]] = {}
    choices: Dict[str, List[Suggestion]] = {}
    for s in suggestions:
        if s.choice:
            choices.setdefault(s.choice, []).append(s)
        else:
            groups.setdefault((s.block, s.replace_line), []).append(s.line)
    order = SYSTEM_KEYS + ("unplaced",)  # a root key, written after system
    for (block, replace), lines in sorted(
            groups.items(), key=lambda kv: (order.index(kv[0][0]), kv[0][1] or 0)):
        if replace:
            out.append(f"  {block}, replace line {replace}:")
        elif block == "unplaced":
            out.append("  unplaced, a top-level key after system:")
        else:
            out.append(f"  {block}:")
        out.extend(lines)
    for sentence, alternatives in choices.items():
        out.append(f"  {sentence} Paste one of:")
        for s in alternatives:
            out.append(f"  {s.block}, replace line {s.replace_line}:")
            out.append(s.line)
    return out


def report(path: Path, findings: Sequence[Finding],
           suggestions: Sequence[Suggestion]) -> Dict[str, object]:
    return {
        "format": REPORT_FORMAT, "version": REPORT_VERSION, "file": str(path),
        "findings": [finding_row(f) for f in findings],
        "suggestions": [record for s in suggestions for record in s.records()],
    }


#: The help of ``--package``, which check and show both take.
PACKAGE_HELP = ("the technology package root, the folder that holds libs.tech/adk/technology.json, "
                "whose carrier devices the file's entries are checked against")
#: The help of show's ``--json-out``, and the line of exit 3 on stderr.
JSON_OUT_HELP = ("write the same chiplet_system.show document to FILE as well, whether the source "
                 "reads clean or is refused; FILE is replaced whole, never left half-written. A "
                 "usage error (exit 2), or a record that cannot be written (exit 3), writes no "
                 "record, so read the exit code before the file")
NOT_WRITTEN = ("chiplet-system-description show: the record {} was not written ({}); the "
               "document is on stdout only")
#: show's exit when its document was made and printed but its record was not written.
EXIT_NOT_RECORDED = 3


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chiplet-system-description", description="Read and check a source system.chiplet.")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="tiers 0 and 1: the file, then its die folders")
    check.add_argument("file", type=Path)
    check.add_argument("--json", action="store_true", help="one JSON report on stdout")
    check.add_argument("--tier", type=int, choices=(0, 1), default=1,
                       help="stop after this tier (default 1)")
    check.add_argument("--package", type=Path, metavar="PACKAGE_ROOT", help=PACKAGE_HELP)
    shown = sub.add_parser("show", help=SHOW_HELP, description=SHOW_HELP)
    shown.add_argument("file", type=Path)
    shown.add_argument("--json", action="store_true", required=True)
    shown.add_argument("--json-out", metavar="FILE", help=JSON_OUT_HELP)
    shown.add_argument("--package", type=Path, metavar="PACKAGE_ROOT", help=PACKAGE_HELP)
    # A refusal of the record path is show's usage error, in show's own prefix.
    shown.set_defaults(usage_error=shown.error)
    return parser


def main(argv: Optional[Sequence[str]] = None, out: TextIO = sys.stdout) -> int:
    args = _parser().parse_args(argv)
    if args.command == "show":
        return _show(args, out)

    findings, suggestions = run(args.file, tier=args.tier, package=args.package)
    refused = refuses(findings)
    if args.json:
        json.dump(report(args.file, findings, suggestions), out, indent=2)
        out.write("\n")
    else:
        for f in findings:
            out.write(f.render(args.file) + "\n")
        for line in paste_block(args.file, suggestions):
            out.write(line + "\n")
    return 1 if refused else 0


def _show(args: argparse.Namespace, out: TextIO) -> int:
    """show: the document on ``out`` and, with --json-out, the same bytes in
    the record, written first. A path that cannot hold the record is refused
    before the source is read."""
    if args.json_out is not None:
        refused = record_path.refusal(args.json_out, args.file)
        if refused is not None:
            args.usage_error(refused)
    find = None if args.package is None else lambda _: read_package_devices(args.package)
    result = read_checked(args.file, find_devices=find)
    text = json.dumps(show_document(args.file, result), indent=2) + "\n"
    code = 1 if result.refused else 0
    if args.json_out is not None:
        try:
            record_path.write_text(args.json_out, text)
        except OSError as exc:
            print(NOT_WRITTEN.format(args.json_out, exc), file=sys.stderr)
            code = EXIT_NOT_RECORDED
    out.write(text)
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
