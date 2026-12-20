# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""fill_blanks: what an empty sheet field takes from the file, without a sheet."""
from __future__ import annotations

from decimal import Decimal

import pytest

from chiplet_system_description.classic_held import Held, Written, fill_blanks

STATED = Held(frozenset(), Written("dies/ECHO", "cupillar", Decimal("725.5")))
OPEN = Held(frozenset(), Written("dies/ECHO", "cupillar", None))
ZERO = Held(frozenset(), Written("dies/ECHO", "cupillar", Decimal("0")))


@pytest.mark.parametrize("held,die,method,thickness,expected", [
    # the sheet states both: nothing is taken
    (STATED, "dies/ECHO", "flip", "700", ("flip", "700", False)),
    # same folder: each blank takes the file's value
    (STATED, "dies/ECHO", None, "700", ("cupillar", "700", False)),
    (STATED, "dies/ECHO", "flip", None, ("flip", Decimal("725.5"), False)),
    (STATED, "dies/ECHO", None, None, ("cupillar", Decimal("725.5"), False)),
    (OPEN, "dies/ECHO", None, None, ("cupillar", None, True)),
    # a thickness the sheet writes wins over one the file leaves open
    (OPEN, "dies/ECHO", None, "700", ("cupillar", "700", False)),
    # the file states 0 (the format allows it): a blank keeps it, as written
    (ZERO, "dies/ECHO", None, None, ("cupillar", Decimal("0"), False)),
    # another folder: a new die, but what the file leaves open stays open
    (STATED, "dies/ECHO_B", None, None, (None, None, False)),
    (OPEN, "dies/ECHO_B", None, None, (None, None, True)),
    # a die the file does not draw
    (None, "dies/ECHO", None, None, (None, None, False)),
], ids=["both_stated", "method_kept", "thickness_kept", "both_kept", "open_kept",
        "open_written", "zero_kept", "moved_stated", "moved_open", "new"])
def test_fill_blanks(held, die, method, thickness, expected):
    assert fill_blanks(held, die, method, thickness) == expected
