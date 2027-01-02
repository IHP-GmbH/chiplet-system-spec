# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Which nets a carrier device joins, from its ``dc_groups``."""
from __future__ import annotations

import pytest

from chiplet_format_io.carrier_device_groups import JoinedTerminal, joined_terminals

COIL = [["LA", "LB"]]
TAPPED = [["LA", "LB", "LC"]]


def test_a_coil_joins_its_two_nets_and_a_capacitor_none():
    nets = {"VDD": [("L1", "LA"), ("C1", "PLUS")], "N": [("L1", "LB")],
            "VSS": [("C1", "MINUS")]}
    assert joined_terminals(nets, {"L1": COIL, "C1": []}) == {
        "VDD": [JoinedTerminal("L1", "LA", (("LB", "N"),))],
        "N": [JoinedTerminal("L1", "LB", (("LA", "VDD"),))]}


def test_a_terminal_on_no_net_is_said_with_none():
    nets = {"VDD": [("L1", "LA")], "VSS": [("L1", "LC")]}
    assert joined_terminals(nets, {"L1": TAPPED}) == {
        "VDD": [JoinedTerminal("L1", "LA", (("LB", None), ("LC", "VSS")))],
        "VSS": [JoinedTerminal("L1", "LC", (("LA", "VDD"), ("LB", None)))]}


def test_only_the_terminals_of_one_group_are_joined():
    nets = {"A": [("T1", "P")], "B": [("T1", "N")], "C": [("T1", "SP")], "D": [("T1", "SN")]}
    found = joined_terminals(nets, {"T1": [["P", "N"], ["SP", "SN"]]})
    assert {net: ends[0].others for net, ends in found.items()} == {
        "A": (("N", "B"),), "B": (("P", "A"),), "C": (("SN", "D"),), "D": (("SP", "C"),)}


def test_a_group_of_one_terminal_joins_nothing():
    assert joined_terminals({"A": [("X1", "P")]}, {"X1": [["P"]]}) == {}


def test_both_ends_on_one_net_are_said():
    nets = {"VDD": [("L1", "LA"), ("L1", "LB")]}
    assert joined_terminals(nets, {"L1": COIL}) == {
        "VDD": [JoinedTerminal("L1", "LA", (("LB", "VDD"),)),
                JoinedTerminal("L1", "LB", (("LA", "VDD"),))]}


@pytest.mark.parametrize("groups", [{}, {"L1": None}], ids=["no-entry", "not-stated"])
def test_groups_that_are_not_stated_are_not_read_as_none(groups):
    with pytest.raises(ValueError, match="L1 is on net VDD and its dc_groups are not stated"):
        joined_terminals({"VDD": [("L1", "LA")]}, groups)


def test_a_device_on_no_net_needs_no_groups():
    assert joined_terminals({"VDD": []}, {"L1": None}) == {}


def test_a_terminal_on_two_nets_is_refused():
    with pytest.raises(ValueError, match="L1.LA is on two nets, A and B"):
        joined_terminals({"A": [("L1", "LA")], "B": [("L1", "LA")]}, {"L1": COIL})
