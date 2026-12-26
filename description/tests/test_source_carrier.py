# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The carrier a source names, read through the host's resolver.

A resolver with ``carrier()`` answers for every carrier id, IntM4TM2
included: the technology record and the attach plane come from its answer,
and ``None`` refuses the carrier. A resolver without it keeps the one carrier
the description models itself, IntM4TM2, with the plane from ``plane()``.
Tests assert codes and values, never messages, except where a message must
stay as it was.
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from chiplet_system_description import INTM4TM2, Technology, elaborate
from chiplet_system_description._cfio import cfio
from chiplet_system_description.source import SourceError
from chiplet_system_description.source.elaborate import CarrierRecord, elaborate_source

from tests.source_dies import SOURCE, write_source
from tests.test_source_plan import Resolver

SYNTHETIC = Technology("synthetic_carrier", "a carrier that describes no process", 0.001)
#: A plane unlike IntM4TM2's, so a plane taken from the constant or from
#: ``plane()`` shows.
SYNTHETIC_PLANE = Decimal("7.25")
ON_SYNTHETIC = SOURCE.replace("technology: intm4tm2, top_cell", "technology: synthetic_carrier, "
                                                               "top_cell")


class CarrierResolver(Resolver):
    """A host that reads its carriers itself: IntM4TM2 at the test plane, the
    synthetic carrier at its own, and no other."""

    def carrier(self, id):
        self.calls.append(("carrier", id))
        return {"intm4tm2": CarrierRecord(INTM4TM2, Decimal("10.8103")),
                "synthetic_carrier": CarrierRecord(SYNTHETIC, SYNTHETIC_PLANE)}.get(id)

    def plane(self):
        self.calls.append(("plane",))
        return super().plane()


class NoCarrierResolver(CarrierResolver):
    def carrier(self, id):
        self.calls.append(("carrier", id))
        return None


def _carrier_line(path):
    return next(n for n, line in enumerate(path.read_text().splitlines(), 1)
                if "carrier: {" in line)


def _document(tmp_path, text, resolver):
    system, _ = elaborate_source(write_source(tmp_path, text), resolver)
    return elaborate(system)


def _refusal(tmp_path, text, resolver):
    """The findings, with the carrier's line read as 0."""
    path = write_source(tmp_path, text)
    with pytest.raises(SourceError) as info:
        elaborate_source(path, resolver)
    line = _carrier_line(path)
    return [(f.code, 0 if f.line == line else f.line, f.message) for f in info.value.findings]


def test_intm4tm2_is_read_through_carrier_when_the_resolver_has_it(tmp_path):
    host = CarrierResolver()
    through = _document(tmp_path / "a", SOURCE, host)
    assert ("carrier", "intm4tm2") in host.calls
    assert ("plane",) not in host.calls
    assert cfio.dumps(through) == cfio.dumps(_document(tmp_path / "b", SOURCE, Resolver()))


def test_a_carrier_the_resolver_answers_for_elaborates_on_its_plane(tmp_path):
    host = CarrierResolver()
    document = _document(tmp_path, ON_SYNTHETIC, host)
    assert ("plane",) not in host.calls
    cfio.validate(document)
    system, _ = elaborate_source(write_source(tmp_path / "again", ON_SYNTHETIC), CarrierResolver())
    assert system.interposer.technology == "synthetic_carrier"
    assert system.interposer.attachment_surface_z == float(SYNTHETIC_PLANE)
    assert system.interposer.dimensions.thickness == float(SYNTHETIC_PLANE)
    assert SYNTHETIC in system.technologies
    for instance in system.instances:
        assert instance.position.z == float(SYNTHETIC_PLANE + Decimal("44"))


def test_a_resolver_without_carrier_refuses_any_carrier_but_intm4tm2_as_before(tmp_path):
    found = _refusal(tmp_path, ON_SYNTHETIC, Resolver())
    assert [(code, line) for code, line, _ in found] == [("carrier_unsupported_technology", 0)]
    assert found[0][2] == (
        "CARRIER_UNSUPPORTED_TECHNOLOGY: carrier: technology is 'synthetic_carrier'; IntM4TM2 "
        "('intm4tm2') is the only carrier modelled until carriers are read from their "
        "technology package")


@pytest.mark.parametrize("text", [SOURCE, ON_SYNTHETIC], ids=["intm4tm2", "synthetic"])
def test_a_carrier_the_resolver_does_not_answer_for_is_refused(tmp_path, text):
    found = _refusal(tmp_path, text, NoCarrierResolver())
    assert [(code, line) for code, line, _ in found] == [("carrier_unsupported_technology", 0)]
