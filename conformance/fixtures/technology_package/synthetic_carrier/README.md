# Synthetic carrier package

A minimal carrier technology package used as a test fixture. Its layer names,
GDS pairs, rules and values are invented: it describes no process, it is not
fabricable, and none of its numbers come from a real technology.

The files are validated by `conformance/test_technology_package.py` and
`conformance/test_technology_package_create_members.py`, not run:
the DRC deck, the runner and the KiCad template are placeholders that give the
package the shape a real one has. The package exists so that a second carrier
goes through the same validator as any other, and so that nothing it exercises
needs a name of the reference interposer.

Since package schema 1.1 it also states the values a new system file takes
from its carrier, under names of its own: `vendorx_microbump` as the default
attach method, `synthetic_carrier` and `vendorx_microbump` as the interposer
and interconnect adapters, and the wire-bond profile `synthetic_wire_bond_v0`
as the default. The interposer adapter is not derived from the method's fab
anchor.

The profile is in the terminal profile format of packaging-flow, which reads
it; this spec checks only how it is wired to the package. It draws its pads
on `R2`, marks them on `R2.pin` and opens them on `Opening`, and reads its pad
floors from the invented `libs.tech/adk/pad_rules.json`.
