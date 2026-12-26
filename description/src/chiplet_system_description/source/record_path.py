# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The file a command's ``--json-out`` writes: the usage check of its path,
and the write itself, whole or not at all.

:func:`refusal` says why a path cannot hold the record, or None. It is checked
as a usage error before the command reads its source, so a record never
replaces the source, and a path refused here writes nothing. What is left to
fail after the document is made is the write itself (a full disk, a folder
changed meanwhile), which :func:`write_text` raises as :class:`OSError`.

:func:`write_text` writes to a temporary name in the record's own folder,
syncs it and renames it over the record, so a reader sees the old file or the
new one; on a failure before the rename the temporary file is removed and a
file already at the path keeps its bytes. Once renamed, the record is written:
the folder is then synced where it can be, and a folder that cannot be synced
is not a failure. A file already at the path is replaced, not written through
(a link there becomes the new file), and the new file takes the mode a plain
``open`` gives a new one.
"""
from __future__ import annotations

import errno
import os
import secrets
import stat
from pathlib import Path
from typing import Optional, Union

#: The usage refusals of a path that cannot hold the record.
IS_SOURCE = "--json-out {} is the .chiplet show reads; name a separate file for the record"
EMPTY = "--json-out is empty; name the file the record is written to"
FOLDER = "--json-out {} is a folder; name a file in it for the record"
NO_FOLDER = ("--json-out {}: the folder {} does not exist; create it, or name a file in a folder "
             "that exists")
UNWRITABLE = ("--json-out {}: the folder {} cannot be written to; name a file in a folder you "
              "can write to")
NAME_TOO_LONG = ("--json-out {}: the name is {} bytes long, and the folder {} allows at most {} "
                 "bytes; name a shorter file")
NOT_A_FILE = ("--json-out {}: this is not a regular file (a device, a pipe or a socket); name a "
              "regular file for the record, or leave --json-out out")

_PART = ".part"
#: Hex digits of the random tag in a temporary name.
_TAG_HEX = 4


def _part_name(name: str, tag: str) -> str:
    """The temporary name a write of ``name`` goes through: ``.{name}.{tag}.part``."""
    return f".{name}.{tag}{_PART}"


#: How many bytes the temporary name adds to the record's own name: a name of
#: more than the folder's limit less this cannot be written there.
PART_NAME_EXTRA = len(os.fsencode(_part_name("", "0" * 2 * _TAG_HEX)))

def refusal(record: str, source: Union[str, Path]) -> Optional[str]:
    """Why ``record`` cannot be the ``--json-out`` file of a command that
    reads ``source``, or None. It is refused when it is empty, is the source
    (through any spelling or link), is a folder, is there and is not a regular
    file (a device, a pipe or a socket, also through a link, which the rename
    would replace with a file), or is in a folder that does not exist, that
    this account cannot write to, or whose file system takes no name that
    long. A path the check cannot look at is not compared, and
    the write refuses it in its own words."""
    if record == "":
        return EMPTY
    path = Path(record)
    if _same_file(path, Path(source)):
        return IS_SOURCE.format(record)
    if _is_dir(path):
        return FOLDER.format(record)
    if _is_special(path):
        return NOT_A_FILE.format(record)
    # A path that ends in a separator or "." names a folder as typed.
    folder = path if os.path.basename(record) in ("", ".") else path.parent
    state = _folder_state(folder)
    if state == "missing":
        return NO_FOLDER.format(record, folder)
    if state == "hidden" or not _writable(folder):
        return UNWRITABLE.format(record, folder)
    length, limit = len(os.fsencode(path.name)), _name_max(folder)
    if limit is not None and length > limit:
        return NAME_TOO_LONG.format(record, length, folder, limit)
    return None


def write_text(record: Union[str, Path], text: str) -> None:
    """Write ``text`` as UTF-8 to ``record``, whole or not at all."""
    path = Path(record)
    for _ in range(100):
        part = path.with_name(_part_name(path.name, secrets.token_hex(_TAG_HEX)))
        try:
            handle = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o666)
            break
        except FileExistsError:
            continue
    else:
        raise FileExistsError(errno.EEXIST, "no free temporary name beside", str(path))
    try:
        try:
            stream = os.fdopen(handle, "wb")
        except BaseException:
            os.close(handle)
            raise
        with stream:
            stream.write(text.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)
    _sync_folder(path.parent)


def _sync_folder(folder: Path) -> None:
    """Sync ``folder`` so the record's new name outlives a power loss, where
    the file system and the folder's mode allow it. The record is already in
    place, so a sync that cannot be made is not an error."""
    try:
        handle = os.open(folder, os.O_RDONLY | os.O_CLOEXEC)
    except OSError:
        return
    try:
        os.fsync(handle)
    except OSError:
        pass
    finally:
        os.close(handle)


def _name_max(folder: Path) -> Optional[int]:
    """The longest record name, in bytes, that can be written in ``folder``:
    its file system's limit less what the temporary name adds; None when the
    file system does not say."""
    try:
        limit = os.pathconf(folder, "PC_NAME_MAX")
    except (OSError, ValueError):
        return None
    if not isinstance(limit, int) or limit <= 0:
        return None
    return limit - PART_NAME_EXTRA


def _folder_state(folder: Path) -> str:
    """``dir``, ``missing`` (nothing there, or not a folder), or ``hidden``,
    when a folder on the way cannot be searched."""
    try:
        return "dir" if stat.S_ISDIR(os.stat(folder).st_mode) else "missing"
    except PermissionError:
        return "hidden"
    except (OSError, ValueError):
        return "missing"


def _writable(folder: Path) -> bool:
    """Whether this account can make a file in ``folder``, judged with the
    effective ids the write uses, where the platform can."""
    if os.access in os.supports_effective_ids:
        return os.access(folder, os.W_OK | os.X_OK, effective_ids=True)
    return os.access(folder, os.W_OK | os.X_OK)


def _same_file(a: Path, b: Path) -> bool:
    """Whether ``a`` and ``b`` are one file; a path that cannot be looked at
    is not compared."""
    try:
        if os.path.realpath(a) == os.path.realpath(b):
            return True
        return a.exists() and b.exists() and os.path.samefile(a, b)
    except (OSError, ValueError):
        return False


def _is_special(path: Path) -> bool:
    """Whether ``path`` is there, through any link, and is not a regular file."""
    try:
        return not stat.S_ISREG(os.stat(path).st_mode)
    except (OSError, ValueError):
        return False


def _is_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except (OSError, ValueError):
        return False
