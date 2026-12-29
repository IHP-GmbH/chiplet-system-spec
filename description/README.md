<!--
SPDX-License-Identifier: Apache-2.0
SPDX-FileCopyrightText: 2026 IHP GmbH
-->
# chiplet-system-description

A typed Python eDSL for chiplet-on-interposer system descriptions. You author a
`System` (dies, a silicon interposer, typed D2D links, power/ground ties) and it
elaborates to the `.chiplet` document the interposer place-and-route flow already
consumes. It is an authoring surface that compiles down to `.chiplet`, not a new
format and not a new engine.

Its checks run at authoring time, before any physical step: interface identity,
version, lane count and direction at `connect()`, and pin binding, bump geometry
and the interconnect method's pitch at `build()`. None of them is visible in the
flattened `.chiplet`, which is why they live here. A source `system.chiplet` is
read, checked (`chiplet-system-description check`) and written by
`chiplet_system_description.source`, and an edited system schematic comes back
through the schematic import. From format 1.3 a source may be unplaced (dies
with no `at`, a carrier with no `size`, external entries waiting in the root
`unplaced.pins`): it reads, `check` reports each unplaced thing as a note, the
elaborator refuses it until `packaging-flow place` fills it in, and
`source.patch` writes the placement back byte for byte.

## Layout

- `src/chiplet_system_description/` -- the frozen `System` model, the `SystemBuilder` facade,
  the typed error hierarchy, and elaboration to `.chiplet`.
- `src/chiplet_system_description/connectivity.py`, `schematic_import.py` -- the schematic
  import: an edited system schematic's connectivity form, written by a
  tool's front end, read against the design it was drawn from, or refused by
  name. `packaging-flow edit <run> --sheet <form>` writes the result into the
  run's `system.chiplet`. When the design has carrier devices, the generator
  report lists them (`carrier_devices`, each with its `id` and `terminals`), and
  the sheet connects and disconnects their terminals; it does not add, remove or
  change a device. Form 1.1 adds the blank sheet: one a person drew
  from the die symbol library against a given source with no die-to-die
  wiring, which the import reads by reference designator and part. Form 1.2
  adds the classic sheet, drawn with no given source. Each symbol may carry
  `key` (`/` plus its uuid, the root sheet left out), `value` and `footprint`
  verbatim (`~` stays `~`) and `fields`, every symbol field as a raw string.
  The four are read only at 1.2. A classic sheet requires them. At 1.0 and
  1.1, `key`, `value` and `footprint` are ignored and `fields` is malformed.
  At 1.2 a blank or generated symbol carries all four or none. Form 1.4 adds
  `instance_id`, and lets a classic symbol carry it in place of `key` and
  `footprint`. The import takes `Die`,
  `Method`, `Thickness_um` and `Edge` out of `fields`. An `EXT_PAD` is
  `J1`, `J2`, ... The `chiplet_system` power symbols give the rails with
  their class and volts, and no-connect flags give the pins left open. A
  net name is the netlist's own text, escaped forms and a one-pin
  `unconnected-(...)` net included; nothing here unescapes one. The form
  checks only their shape; the import judges them. Read again against the
  form that produced the current source, a symbol whose `instance_id` (its
  `key` on a KiCad form) changed reference is `reference_changed`; a tool that
  names instances only by their reference reports a rename as a removal and an
  addition. A port whose pads share one name, left
  open, is `open_shared_pads`. The contract's pads and ports are checked
  against the inventory (`pad_numbers`, the pad sets compared directly, then
  the port a pad serves). A difference is `contract_pads_differ`, and it names
  the first differing pairs. Symbol pins are the inventory's pad names. A die
  whose inventory has a pad on no port, or states no port, is `unported_pads`.
  `sheet_net_names` maps each net the planner names
  onto one sheet net. A net that leaves the carrier needs exactly one `EXT_PAD`
  on its sheet net, and a link or an alone pad needs none. A split, a merge, a
  missing rail, a J on a link, an alone pad drawn to a J, or two J's on a tie
  is `not_one_to_one`. A sheet net whose die pins are not all claimed is
  `unclaimed_pins`. A ref that is neither a die nor an `EXT_PAD` is
  `foreign_ref`. A planner refusal is `not_expressible` and returns no partial
  map. Refusals are collected together; `unwritable_net_name` does not hide one.
  The form has no schema file of its own; its
  shape is this paragraph and `connectivity.py`. `classic_import.py`
  reads a classic sheet
  into its project file (the source holding the carrier, registry, external
  profile, fill keep-out and flow): `read_classic_sheet` checks the form
  against the die folders its `Die` fields name and returns the system, and
  `classic_edits` in `classic_writeback.py` (which `schematic_edits` calls for a
  classic form) gives the
  patch edits that write its dies, links, rails, open lines and external
  entries, an `EXT_PAD` with no `Edge` waiting in `unplaced.pins`. An entry
  the file already puts on an edge keeps it: an `Edge` that names another
  edge is a note (the `note` argument), not an edit. A re-import
  edits only the items that changed, as a blank sheet does
  (`source/lift.py`), so every other line keeps its bytes and its comment; it
  keeps each die's placement under its id (a new folder is a note), and a bus or a
  range of links the file writes while the sheet still draws it; the same
  sheet read again writes nothing.
  `classic_held.py` holds what the file says of the dies it already draws.
  It also keeps what the file itself leaves open, for a die the file already
  draws under the same id, whatever its folder: a port the file states in no
  block stays unwired while the sheet leaves its pins bare, and an empty
  `Thickness_um` stays open where the file gives no thickness. A port only a
  new folder's die has, left bare, is read the same way, and `check` names it
  as not accounted for. An empty field states nothing, so an empty `Method` or
  `Thickness_um` on a die the file draws from the same folder keeps the file's
  value. A stated port left bare is refused as before, and so is an empty field
  the file states a value for on a die moved to another folder (a moved die is
  a new die), or any empty field on a die new on the sheet.
- `src/chiplet_system_description/classic_view.py` -- `classic_view(path, devices)`:
  the view of a project file that a classic sheet is drawn from, so the
  untouched sheet reads back as no edit. It holds `view` (`classic/1`),
  `body_form` (1.5 when the file has a carrier device, else 1.4), `body` (one
  symbol per die, per carrier device and per external entry, the nets
  lane by lane with the planner's names, the rails and the open pins),
  `bare` (the pins of ports the file leaves unaccounted) and `stamp` (the
  file's sheet digest). A view is not a form: `body` sits under its own key
  and the view has no `format`, so every form reader refuses it. A file
  whose sheet would not read back is refused in its own words, among them
  an `alone` port, a thickness of 0 and a name no sheet label can carry. A file
  with carrier devices needs `devices`, what `read_package_devices` gives for its
  technology package; one that wires a device is refused with the code
  `device_wired`.
- `src/chiplet_system_description/classic_devices.py` -- the carrier devices of a
  classic sheet against the file's: the values to write, and the refusal of a
  device the sheet removes, adds, changes or wires. The view and the import both
  ask it which terminals a file already wires.
- `src/chiplet_system_description/source/compare.py` -- `compare_nets`: two sources
  compared as the systems they elaborate to, one coded difference per connection that
  differs, ports named as the dies serve them. Files with carrier devices are read with
  their package (`devices`), and a device that differs is named as one. `scope="connections"` compares only
  what connects (nets, rails with their volts and routing requirement, external pad
  counts, die identity), so an unplaced classic file compares with a placed reference.
  `scope="links"` compares only the die set and which die pads signal nets join, against a
  reference that may leave out rails, external pads and ports on no link; two die ports
  that only carrier devices join are refused. A supply (a rail with a die port or an external
  pad) is not followed: `links_not_compared` names the ports that reach one through a device,
  where there are two or more.
- `src/chiplet_system_description/interposer_reference.py` -- the interposer LVS reference
  netlist written from a `.chiplet`: one subckt named after the carrier's top
  cell, one port per net that lands on the carrier, one line per carrier device with
  its values, and the design's SHA-256 in its header. A design with devices needs
  `--package`, the technology package they were read from. `python -m chiplet_system_description.interposer_reference --help`.
- `src/chiplet_system_description/_vendor/chiplet_format_io/` -- a byte-identical copy of the
  shared reference reader/writer module; the single `.chiplet` read/write path.
  It is imported relatively through `src/chiplet_system_description/_cfio.py` under this
  package's own name, never placed on `sys.path` and never registered as
  `chiplet_format_io`, which stays the installed reference's name. The
  reference's `die_contract.py` and `pad_numbers.py` are vendored with it:
  symbol pin numbers have one placement, and the classic import calls it.
  Schema admission is not called, because this tree has no schema. The
  reference's modules for what a die flow and its readers share
  (`agreement`, `eda_views`, `pins`, `ready_die_names`, `transistor_view`,
  `verilog_closure`) are not vendored; nothing here reads them.
  `technology_package`, the technology package validator, is not vendored
  either. `technology` is vendored: the system joins a die's PDK to its technology
  through it. `sheet_names` is vendored: both sheet imports read a net name
  with the rule the generator writes it with. `technology_package_manifest`
  and the three modules it imports are vendored: the reader of a package's devices
  opens a package as every other tool does. The identity test pins those
  exclusions, so a module the reference adds is a decision here, never a
  silent gap.
- `examples/two_die_ihp.py` -- the canonical system. Its dies mount on the
  interposer PDK's `beol.attachment_surface_z_um`, read under
  `INTERPOSER_PDK_ROOT`; the tests use a byte copy of that descriptor
  (`tests/fixtures/interposer_pdk`).
- `tests/` -- golden-equivalence, the non-redundancy control, route parity
  (strict-live), and the vendored/fixture identity checks.

## Running

From `description/` in the chiplet-system-spec repository:

```
python -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"                # the line a runner uses
pip install -e ../../interposer-pnr     # optional sibling: without it its cases skip
chiplet-system-description check path/to/system.chiplet   # tiers 0 and 1 over a source
chiplet-system-description show --json path/to/system.chiplet   # then the source as one JSON document
chiplet-system-description show --json --json-out show.json path/to/system.chiplet   # the same document in a file too
chiplet-system-description show --json --package path/to/package path/to/system.chiplet   # a source with carrier device entries, read with its technology package
INTERPOSER_PDK_ROOT=../../interposer python examples/two_die_ihp.py --out build/two_die_ihp.chiplet
python -m pytest -q                     # Tier 1: hermetic, starts no tool
HCDP_STRICT_LIVE=1 python -m pytest -m live_openroad   # the live cases alone
HCDP_STRICT_LIVE=1 scripts/checkpoint.sh   # Tier 2: strict-live route parity
```

The spec is the repository this package lives in: the tests read the reference
reader and the conformance cases from `..`, through no variable, and never skip
them. The siblings (`interconnect_pdk`, `interposer-pnr`) are read where their
own route points first: `INTERCONNECT_PDK_ROOT` and the checkout an importable
`interposer_pnr` comes from. A set variable is the sibling and never falls back.
Without one, a sibling is read under `HCDP_ROOT` when it is set, and beside this
repository otherwise. They are optional at run
time: the cases that read one carry `needs_sibling_sources` and skip when it is
absent. Under `HCDP_CI=1` nothing is looked for beside this repository, and a case
whose sibling neither route finds fails. A run with no sibling selects
`-m "not live_openroad and not needs_sibling_sources"`.

## License

Apache-2.0. SPDX headers are present in every file.
