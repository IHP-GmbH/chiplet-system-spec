# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The pins of an Xschem symbol file, read as Xschem reads them.

An object is a letter, its numbers and its property text in braces, and what
follows on its last line is dropped. A text ends at the first ``}`` with no
backslash before it: braces do not nest. The rest of a line that starts with no
object's letter, such as a comment, is dropped too.
"""

from __future__ import annotations

import re
from typing import Iterator, List, Tuple

#: How many texts in braces each object of a file has.
_TEXTS = {**dict.fromkeys("vGKVSELBPAN", 1), "T": 2, "C": 2}
_LETTER = re.compile(r"\s*(\S)")
#: What stands before a text, and the text, in which a backslash keeps the next character.
_TEXT = re.compile(r"([^{]*)\{((?:\\.|[^\\}])*)\}", re.DOTALL)
#: A symbol a file carries inside itself, whose pins are not the file's own.
_EMBEDDED_END = re.compile(r"\n\s*\]")
#: ``key=value``, spaces allowed about the sign. A value without quotes ends at
#: a space or a semicolon.
_ATTRIBUTE = re.compile(r'([^\s=;]+)\s*=\s*(?:"((?:\\.|[^"\\])*)"|((?:\\.|[^\s;\\])*))', re.DOTALL)
#: The layer whose boxes are pins.
_PIN_LAYER = 5


def symbol_pins(text: str) -> List[str]:
    """The names of a symbol file's pins, each once and in the file's order. A
    pin that states no name is the empty name."""
    names = []
    for letter, numbers, properties in _objects(text):
        if letter == "B" and _layer(numbers) == _PIN_LAYER:
            names.append(_attribute(properties, "name"))
    return list(dict.fromkeys(names))


def _objects(text: str) -> Iterator[Tuple[str, str, str]]:
    """Each object as its letter, what stands before its first text, and its last text."""
    at = 0
    while True:
        start = _LETTER.match(text, at)
        if start is None:
            return
        letter, at = start.group(1), start.end()
        if letter == "[":
            end = _EMBEDDED_END.search(text, at)
            if end is None:
                return
            at = end.end()
        elif letter in _TEXTS:
            found = []
            for _ in range(_TEXTS[letter]):
                one = _TEXT.match(text, at)
                if one is None:
                    return
                found.append(one)
                at = one.end()
            yield letter, found[0].group(1), _unescaped(found[-1].group(2))
        line_end = text.find("\n", at)
        if line_end < 0:
            return
        at = line_end


def _layer(numbers: str) -> int:
    first = re.match(r"\s*(\d+)", numbers)
    return int(first.group(1)) if first else -1


def _attribute(properties: str, name: str) -> str:
    """The first value ``properties`` gives ``name``, or the empty text."""
    for key, quoted, plain in _ATTRIBUTE.findall(properties):
        if key == name:
            return _unescaped(quoted or plain)
    return ""


def _unescaped(text: str) -> str:
    return re.sub(r"\\(.)", r"\1", text, flags=re.DOTALL)
