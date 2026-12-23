# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""An Xschem symbol file's pins. Each expected list was read out of Xschem
3.4.8RC with the same file loaded, a repeated pin name counted once."""
import pytest

from chiplet_format_io.xschem_symbol import symbol_pins

PIN = "B 5 -2.5 -32.5 2.5 -27.5 "
TWO = PIN + "{name=c0}\n" + PIN + "{name=c1}\n"


def _file(body, k="K {type=capacitor}"):
    return ("v {xschem version=3.4.8RC file_version=1.3\n}\nG {}\n" + k
            + "\nV {}\nS {}\nE {}\n" + body)


CASES = {
    "two-pins": (_file(TWO), ["c0", "c1"]),
    "an-escaped-brace-in-a-text": (
        _file(PIN + "{name=c0}\n", 'K {type=x\ntclcommand="puts a\\}{b"}'), ["c0"]),
    "an-open-brace-in-a-text": (_file(TWO, 'K {type=x\nlab="a{b"}'), ["c0", "c1"]),
    "a-name-given-twice": (_file(PIN + "{name=a name=b}\n"), ["a"]),
    "two-texts": (_file(PIN + "{name=a} {name=b}\n"), ["a"]),
    "the-text-on-the-next-line": (
        _file("B 5 -2.5 -32.5 2.5 -27.5\n{name=c0}\n"), ["c0"]),
    "one-name-on-two-boxes": (_file(PIN + "{name=c0}\n" + PIN + "{name=c0}\n"), ["c0"]),
    "no-name": (_file(PIN + "{dir=in}\n" + PIN + "{name=c1}\n"), ["", "c1"]),
    "an-empty-name": (_file(PIN + '{name=""}\n' + PIN + "{name=c1}\n"), ["", "c1"]),
    "spaces-about-the-sign": (_file(PIN + "{name = c0}\n"), ["c0"]),
    "a-space-after-the-sign": (_file(PIN + "{name= c0}\n"), ["c0"]),
    "two-spaces": (_file("B  5 -2.5 -32.5 2.5 -27.5 {name=c0}\n"), ["c0"]),
    "crlf": (_file(TWO).replace("\n", "\r\n"), ["c0", "c1"]),
    "two-objects-on-a-line": (_file(PIN + "{name=c0} " + PIN + "{name=c1}\n"), ["c0"]),
    "indented": (_file("   " + PIN + "{name=c0}\n"), ["c0"]),
    "quoted": (_file(PIN + '{name="c 0"}\n'), ["c 0"]),
    "an-escaped-quote": (_file(PIN + '{name=\\\\"c0\\\\"}\n'), ['"c0"']),
    "single-quotes": (_file(PIN + "{name='c0'}\n"), ["'c0'"]),
    "two-backslashes": (_file(PIN + "{name=D\\\\x}\n"), ["Dx"]),
    "four-backslashes": (_file(PIN + "{name=D\\\\\\\\x}\n"), ["D\\x"]),
    "braces-in-a-name": (_file(PIN + "{name=a\\{1\\}}\n"), ["a{1}"]),
    "a-bus": (_file(PIN + "{name=D[3:0]}\n"), ["D[3:0]"]),
    "lines-in-the-text": (_file(PIN + "{\nname=c0\n}\n"), ["c0"]),
    "a-semicolon": (_file(PIN + "{name=c0;dir=in}\n"), ["c0"]),
    "a-comment-with-a-brace": (_file("# hello {\n" + PIN + "{name=c0}\n"), ["c0"]),
    "layer-05": (_file("B 05 -2.5 -32.5 2.5 -27.5 {name=c0}\n"), ["c0"]),
    "a-box-with-no-text": (_file(PIN + "\n" + PIN + "{name=c1}\n"), ["c1"]),
    "a-pin-inside-a-text": (_file("T {a\n" + PIN + "{name=ghost\\}\n} 0 0 0 0 0.2 0.2 {}\n"
                                  + PIN + "{name=c0}\n"), ["c0"]),
    "a-name-inside-quotes": (_file(PIN + '{dir="name=zz" name=c0}\n'), ["c0"]),
    "a-sign-in-a-value": (_file(PIN + "{foo=a=name=q name=c0}\n"), ["c0"]),
    "a-byte-order-mark": ("\ufeff" + _file(PIN + "{name=c0}\n"), ["c0"]),
}


@pytest.mark.parametrize("text, pins", CASES.values(), ids=CASES)
def test_the_pins_are_those_xschem_reads(text, pins):
    assert symbol_pins(text) == pins


@pytest.mark.parametrize("text", ["", "B", "B 5 0 0 1 1 {name=c0", "[\nB 5 0 0 1 1 {name=c0}\n"])
def test_a_file_cut_short_has_no_pin(text):
    """Not compared with Xschem: only that reading ends."""
    assert symbol_pins(text) == []


def test_a_symbol_carried_inside_the_file_gives_it_no_pin():
    """Not compared with Xschem: a sub-symbol's boxes are its own pins."""
    assert symbol_pins(_file("C {sub.sym} 0 0 0 0 {name=x1}\n[\n" + PIN
                             + "{name=inner}\n]\n" + TWO)) == ["c0", "c1"]
