# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""``__version__`` is the one place this package's release is written.

The distribution reads it from the module, as text: a value that has to be
computed would make a build import the package, and with it PyYAML, which a
build environment does not have. An installed copy must state the module's
release, so a stale install is a failure here and not a wrong number in a record.
"""
from __future__ import annotations

import ast
import importlib.metadata
import json
import re
import urllib.parse
from pathlib import Path

import pytest

import chiplet_system_description
from tests.conftest import PACKAGE_ROOT

NAME = "chiplet-system-description"


def _written(source: str):
    """The value ``source`` gives ``__version__`` as a plain string, else None."""
    values = [node.value for node in ast.parse(source).body
              if isinstance(node, ast.Assign)
              and [getattr(t, "id", "") for t in node.targets] == ["__version__"]]
    if len(values) == 1 and isinstance(values[0], ast.Constant):
        return values[0].value
    return None


def test_the_release_is_one_plain_string_of_three_numbers():
    source = (PACKAGE_ROOT / "src/chiplet_system_description/__init__.py").read_text("utf-8")
    assert _written(source) == chiplet_system_description.__version__
    assert re.fullmatch(r"\d+\.\d+\.\d+", chiplet_system_description.__version__)
    assert "__version__" in chiplet_system_description.__all__


def test_a_computed_release_is_not_a_plain_string():
    assert _written('__version__ = "1.0.0"\n') == "1.0.0"
    assert _written('__version__ = ".".join(("1", "0", "0"))\n') is None


def test_the_distribution_takes_its_release_from_the_module():
    tomllib = pytest.importorskip("tomllib", reason="reading pyproject.toml needs Python 3.11")
    document = tomllib.loads((PACKAGE_ROOT / "pyproject.toml").read_text("utf-8"))
    assert "version" not in document["project"]
    assert document["project"]["dynamic"] == ["version"]
    assert document["tool"]["setuptools"]["dynamic"] == {
        "version": {"attr": "chiplet_system_description.__version__"}}


def _is_of_this_checkout(dist) -> bool:
    """Whether ``dist`` was installed from this folder: pip records the folder,
    and the metadata a build leaves in ``src`` records none but lies in it."""
    if PACKAGE_ROOT.resolve() in Path(dist.locate_file("")).resolve().parents:
        return True
    url = json.loads(dist.read_text("direct_url.json") or "{}").get("url", "")
    path = urllib.parse.unquote(urllib.parse.urlparse(url).path)
    return bool(path) and Path(path).resolve() == PACKAGE_ROOT.resolve()


def _stale(**where):
    """Each install of this checkout that states another release, by its
    folder. An old build's metadata in ``src`` counts: it is found first, and a
    new install may leave it as it is."""
    return {str(dist.locate_file("")): dist.version
            for dist in importlib.metadata.distributions(name=NAME, **where)
            if _is_of_this_checkout(dist)
            and dist.version != chiplet_system_description.__version__}


def test_no_install_of_this_checkout_states_another_release():
    """Nothing to hold where the package runs from its source, uninstalled."""
    stale = _stale()
    assert not stale, (f"{stale}: delete the {NAME.replace('-', '_')} metadata in that folder and "
                       "install this checkout again")


@pytest.mark.parametrize("folder, seen", [(PACKAGE_ROOT, True), (PACKAGE_ROOT.parent, False)],
                         ids=["this-checkout", "another"])
def test_a_stale_install_is_seen_only_when_it_is_of_this_checkout(tmp_path, folder, seen):
    info = tmp_path / f"{NAME.replace('-', '_')}-0.1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {NAME}\nVersion: 0.1.0\n")
    (info / "direct_url.json").write_text(json.dumps({"url": folder.resolve().as_uri()}))
    assert _stale(path=[str(tmp_path)]) == ({str(tmp_path): "0.1.0"} if seen else {})
