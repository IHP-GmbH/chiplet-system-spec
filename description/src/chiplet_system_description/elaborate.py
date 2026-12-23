# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""Elaboration of a :class:`System` to a ``.chiplet`` document.

This module is the ONLY path that serializes a :class:`System`. :func:`emit`
goes through the vendored ``chiplet_format_io.dump`` (which validates). A
repo-local grep lint in the test suite fails on any raw YAML write outside
``_vendor/`` (the write side of the raw-load lint).

``format_version`` is never a literal here: it is the vendored reader's
``SUPPORTED_FORMAT_VERSION``, or the minor its ``content_format_floor`` gives a
system with a carrier device, so the reader owns every constant. Key
order follows the golden fixture; equivalence to the golden is semantic, not byte-exact
(the shared loader's own doctrine).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from ._cfio import cfio
from .model import PlacedDevice, Interposer, System, link_net_name, resolve_port


def _interposer_component(interp: Interposer) -> Dict[str, Any]:
    comp: Dict[str, Any] = {
        "id": interp.id,
        "type": "interposer",
        "technology": interp.technology,
        "anchor": interp.anchor,
        "top_cell": interp.top_cell,
        "position": {
            "x": interp.position.x,
            "y": interp.position.y,
            "z": interp.position.z,
        },
        "dimensions": {
            "width": interp.dimensions.width,
            "height": interp.dimensions.height,
            "thickness": interp.dimensions.thickness,
        },
    }
    if interp.attachment_surface_z is not None:
        comp["attachment_surface_z"] = interp.attachment_surface_z
    if interp.io_pads:
        comp["io_pads"] = [
            {
                "id": pad.id,
                "io_class": pad.io_class,
                "net": pad.net,
                "position": {"x": pad.position.x, "y": pad.position.y},
                "size": {"x": pad.width_um, "y": pad.height_um},
                "layer": pad.layer,
            }
            for pad in interp.io_pads
        ]
    return comp


def _die_component(inst) -> Dict[str, Any]:
    die = inst.die
    return {
        "id": inst.id,
        "type": "die",
        "technology": die.technology,
        "anchor": die.anchor,
        "orientation": die.orientation,
        "connection": die.connection,
        "top_cell": die.top_cell,
        "position": {
            "x": inst.position.x,
            "y": inst.position.y,
            "z": inst.position.z,
        },
        "dimensions": {
            "width": die.dimensions.width,
            "height": die.dimensions.height,
            "thickness": die.dimensions.thickness,
        },
        "rotation": {"z": inst.rotation_z},
    }


def _device_component(device: PlacedDevice) -> Dict[str, Any]:
    return {
        "id": device.id,
        "type": cfio.CARRIER_DEVICE_TYPE,
        "device": device.device,
        "params": dict(device.params),
        "anchor": "bbox_center",
        "position": {
            "x": device.position.x,
            "y": device.position.y,
            "z": device.position.z,
        },
        "rotation": {"z": device.rotation_z},
    }


def _nets(system: System) -> List[Dict[str, Any]]:
    by_id = system.net_ends()

    def end(instance: str, pin: str, layer: str = "") -> Dict[str, Any]:
        # A device's terminal is where its cell draws it, whatever the net says.
        return {"component": instance, "pin": pin,
                "layer": by_id[instance].metal(pin) or layer or system.routing_layer}

    nets: List[Dict[str, Any]] = []
    # links first: link order, lane order within each link, manager endpoint first
    for link in system.links:
        _, a_port = resolve_port(by_id, link.a)
        _, b_port = resolve_port(by_id, link.b)
        lane_count = a_port.definition.lane_count
        for i in range(lane_count):
            nets.append(
                {
                    "name": link_net_name(link, lane_count, i),
                    "connections": [end(link.a.instance, a_port.lanes[i]),
                                    end(link.b.instance, b_port.lanes[i])],
                }
            )
    # ties, in declaration order
    for tie in system.ties:
        net: Dict[str, Any] = {"name": tie.net}
        if tie.net_class != "signal":
            net["class"] = tie.net_class
        net["connections"] = [end(tie.instance, tie.pin, tie.layer)]
        nets.append(net)
    # supply nets, in declaration order; class always written, endpoints in order
    for supply in system.supplies:
        nets.append(
            {
                "name": supply.net,
                "class": supply.net_class,
                "connections": [end(ep.instance, ep.pin, supply.layer)
                                for ep in supply.endpoints],
            }
        )
    return nets


def elaborate(system: System) -> Dict[str, Any]:
    """Return the ``.chiplet`` mapping for ``system``, key-ordered as the golden fixture is."""
    assembly: Dict[str, Any] = {"name": system.name}
    if system.description:
        assembly["description"] = system.description
    assembly["units"] = system.units

    technologies: Dict[str, Any] = {}
    for tech in system.technologies:
        entry: Dict[str, Any] = {}
        if tech.description:
            entry["description"] = tech.description
        if tech.layer_properties is not None:
            entry["layer_properties"] = tech.layer_properties
        if tech.stackup is not None:
            entry["stackup"] = tech.stackup
        entry["dbu"] = tech.dbu
        if tech.package_revision is not None:
            entry["package_revision"] = tech.package_revision
        technologies[tech.id] = entry

    components: List[Dict[str, Any]] = [_interposer_component(system.interposer)]
    components.extend(_die_component(inst) for inst in system.instances)
    components.extend(_device_component(device) for device in system.devices)

    document = {
        "format_version": cfio.SUPPORTED_FORMAT_VERSION,
        "assembly": assembly,
        "technologies": technologies,
        "components": components,
        "netlist": {"nets": _nets(system)},
    }
    document["format_version"] = (cfio.content_format_floor(document)
                                  or cfio.SUPPORTED_FORMAT_VERSION)
    return document


def emit(system: System, path) -> Path:
    """Write ``system`` as a ``.chiplet`` through the vendored writer; return the path."""
    path = Path(path)
    if path.parent and not path.parent.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
    cfio.dump(elaborate(system), str(path))
    return path
