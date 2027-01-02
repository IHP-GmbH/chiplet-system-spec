# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 IHP GmbH
"""The names moved here from the die flow keep the values they had there.

Each value is a wire string or a closed vocabulary that some producer writes and
some reader matches, so a change here is a change in all of them. The table was
generated from the die flow's own modules at the commit the names moved from; release 1.10.0 added the gf180mcuD rows and keyed
the check options by PDK, and release 1.11.0 added checks version 1.1 with its
not-checked value and table. Release 1.12.0 added the transistor-level kinds,
the read tuple, the ihp-sg13cmos5l row and the transistor_view module, whose
scanner patterns are pinned with the rest because they move every deck text
sha256. ready_die_names now also exports the run-check rule its two readers
share, ``run_check_not_counted``. Release 1.13.0 added the agreement module: its
device table, refusal words and amendment receipt words are pinned, and so are
the patterns its CDL reader and value compare read with. Release 1.19.0 added
the ihp-sg13cmos5l rows of the KLayout check tables, read off its decks at
IHP-Open-PDK 22f43352. Release 1.21.0 added the sheet_names module, the rule a
KiCad sheet's net, pin and pad names are written and read back with. Release
1.24.0 added the pin list's KiCad type table to pins, in both keyings, with the
vocabulary it is keyed by and the version readers support. Release 1.26.0
added the die_content module, the content form of a die's build record and
contract: its form name, its out lists and its table of bound rows are
pinned, so the form cannot move without a new name. Release 1.27.0 made it
die-content/v2: the digest map's row field, its two value prefixes, the
stamped kinds and the header entries their canons drop, and the keys that
make an object a candidate. Release 1.28.0 added the die abstract's two
file names, its schema name and its version. A value
that moves fails here, at any depth and by type as well as by value, and so
does a public name added or removed.
"""
import importlib
import inspect
import re
from types import MappingProxyType

import pytest

from chiplet_format_io import die_contract, pins

GOLDEN = {
    "ready_die_names": {
        "BUILD_RECORD_STATUS": "status",
        "BUILD_RECORD_QUALIFIED": "qualified",
        "BUILD_RECORD_FACTS": ("status", "qualified"),
        "BUILT_NOT_QUALIFIED": "built-not-qualified",
        "EMITTED_RECORD_SCHEMA": "chiplet-flow-librelane-build-record/v1",
        "CHIPLET_FULL_RECORD_SCHEMA": "chiplet-full-build-record/v1",
        "PRODUCER_RECORD_SCHEMAS": ("chiplet-flow-librelane-build-record/v1",
                                    "chiplet-full-build-record/v1"),
        "LAYOUT": "layout.gds",
        "INVENTORY": "pins.json",
        "PADMAP": "padmap.json",
        "BUILD_RECORD": "build-record.json",
        "CONTRACT": "die-contract.json",
        "ABSTRACT_JSON": "abstract.json",
        "ABSTRACT_GDS": "abstract.gds",
        "ABSTRACT_SCHEMA": "chiplet_die.abstract",
        "ABSTRACT_VERSION": "1.0",
        "CHECKS_VERSION": "1.0",
        "LVS_RUN_CHECKS": ("deck_log", "options", "deck_input", "ports", "view_receipt", "view_rehash",
                           "view_xor", "design_cdl", "deck_tree_at_build"),
        "CHECKS_VERSION_NOT_CHECKED": "1.1",
        "CHECKS_VERSIONS": ("1.0", "1.1"),
        "CHECKS_VERSION_DRC_EXTRA": "1.2",
        "CHECKS_VERSIONS_WITH_DRC_EXTRA": ("1.0", "1.1", "1.2"),
        "PASS": "pass",
        "NOT_NEEDED": "not_needed",
        "FAIL": "fail",
        "NOT_CHECKED": "not_checked",
        "XOR_DIFFERS": "differs",
        "XOR_TIMEOUT": "timeout",
        "XOR_KLAYOUT_ABSENT": "klayout_absent",
        "XOR_ERROR": "error",
        "LVS_DECK_TREES": MappingProxyType({
            "ihp-sg13g2": (("873c60eb53ffd5f5a7ab3e9fd755b31af21c9e38269588ed5454bf81f6c3f28b",
                            "sg13g2.lvs"),),
            "gf180mcuD": (("e49f13a03fc3a0b53a3eb554b28c4206ec31a48de10d67b149c86b851f8e21b0",
                           "gf180mcu.lvs"),
                          ("56f55fda31bc915102d5d463ae8d6ceb79110d5abee0b3afd379e81835ee838d",
                           "gf180mcu.lvs")),
            "ihp-sg13cmos5l": (("c113951b56e312f532ec6ff9ca094b65a8601bb8a476cfacb51a229b65a039e9",
                                "sg13cmos5l.lvs"),),
        }),
        "NO_PORT_LABEL_CHECK": "no_port_label_check",
        "PORTS_NOT_CHECKED": MappingProxyType({
            "e49f13a03fc3a0b53a3eb554b28c4206ec31a48de10d67b149c86b851f8e21b0": "no_port_label_check",
            "56f55fda31bc915102d5d463ae8d6ceb79110d5abee0b3afd379e81835ee838d": "no_port_label_check",
        }),
        "DRC_PARTS": ("drc", "density", "antenna"),
        "DRC_PARTS_IF_RECORDED": ("drc_extra",),
        "NO_SECOND_FILE": MappingProxyType({
            "gf180mcuD": "gf180mcu.drc includes every rule file of its rule_decks folder but density.drc "
                         "and antenna.drc, which are checks of their own",
        }),
        "DRC_RUNSETS": MappingProxyType({
            "ihp-sg13g2": MappingProxyType({
                "drc": "ihp-sg13g2/libs.tech/klayout/tech/drc/ihp-sg13g2.drc",
                "density": "ihp-sg13g2/libs.tech/klayout/tech/drc/rule_decks/density.drc",
                "antenna": "ihp-sg13g2/libs.tech/klayout/tech/drc/rule_decks/antenna.drc",
                "drc_extra": "ihp-sg13g2/libs.tech/klayout/tech/drc/rule_decks/sg13g2_maximal.drc",
            }),
            "gf180mcuD": MappingProxyType({
                "drc": "gf180mcuD/libs.tech/klayout/tech/drc/gf180mcu.drc",
                "density": "gf180mcuD/libs.tech/klayout/tech/drc/rule_decks/density.drc",
                "antenna": "gf180mcuD/libs.tech/klayout/tech/drc/rule_decks/antenna.drc",
            }),
            "ihp-sg13cmos5l": MappingProxyType({
                "drc": "ihp-sg13cmos5l/libs.tech/klayout/tech/drc/ihp-sg13cmos5l.drc",
                "density": "ihp-sg13cmos5l/libs.tech/klayout/tech/drc/rule_decks/density.drc",
                "antenna": "ihp-sg13cmos5l/libs.tech/klayout/tech/drc/rule_decks/antenna.drc",
                "drc_extra": "ihp-sg13cmos5l/libs.tech/klayout/tech/drc/rule_decks/"
                             "sg13cmos5l_maximal.drc",
            }),
        }),
        "DRC_THREADS": MappingProxyType({"ihp-sg13g2": "threads", "gf180mcuD": "thr",
                                         "ihp-sg13cmos5l": "threads"}),
        "DRC_OPTIONS": MappingProxyType({
            "ihp-sg13g2": MappingProxyType({
                "drc": MappingProxyType({"no_recommended": (True,), "run_mode": ("deep", "flat")}),
                "density": MappingProxyType({}),
                "antenna": MappingProxyType({}),
                "drc_extra": MappingProxyType({"no_recommended": (True,),
                                               "run_mode": ("deep", "flat")}),
            }),
            "gf180mcuD": MappingProxyType({
                "drc": MappingProxyType({"feol": (True,), "beol": (True,), "dummy": (True,),
                                         "dummy_no_sub_prev": (True,), "offgrid": (True,),
                                         "conn_drc": (True,), "wedge": (True,), "run_mode": ("deep",)}),
                "density": MappingProxyType({"run_mode": ("tiling",)}),
                "antenna": MappingProxyType({"run_mode": ("deep",)}),
            }),
            "ihp-sg13cmos5l": MappingProxyType({
                "drc": MappingProxyType({"no_recommended": (True,), "run_mode": ("deep", "flat")}),
                "density": MappingProxyType({}),
                "antenna": MappingProxyType({}),
                "drc_extra": MappingProxyType({"no_recommended": (True,),
                                               "run_mode": ("deep", "flat")}),
            }),
        }),
        "DRC_REQUIRED": MappingProxyType({
            "ihp-sg13g2": MappingProxyType({"drc": (), "density": (), "antenna": (),
                                            "drc_extra": ()}),
            "gf180mcuD": MappingProxyType({
                "drc": ("feol", "beol", "dummy", "dummy_no_sub_prev", "offgrid", "conn_drc", "wedge",
                        "run_mode"),
                "density": ("run_mode",),
                "antenna": ("run_mode",),
            }),
            "ihp-sg13cmos5l": MappingProxyType({"drc": ("run_mode",), "density": (), "antenna": (),
                                                "drc_extra": ()}),
        }),
        "DRC_FLOW_RUNSETS": MappingProxyType({
            "ihp-sg13g2": MappingProxyType({
                "maximal": "ihp-sg13g2/libs.tech/klayout/tech/drc/rule_decks/sg13g2_maximal.drc",
            }),
            "ihp-sg13cmos5l": MappingProxyType({
                "maximal": "ihp-sg13cmos5l/libs.tech/klayout/tech/drc/rule_decks/"
                           "sg13cmos5l_maximal.drc",
            }),
        }),
        "DRC_FLOW_OPTIONS": MappingProxyType({
            "ihp-sg13g2": MappingProxyType({
                "maximal": MappingProxyType({"no_recommended": (True,), "run_mode": ("deep",)}),
            }),
            "ihp-sg13cmos5l": MappingProxyType({
                "maximal": MappingProxyType({"no_recommended": (True,), "run_mode": ("deep",)}),
            }),
        }),
        "LEVEL1_FACT": "level1",
        "LEVEL1_DETAIL_FACT": "level1_detail",
        "LEVEL1_MET": "met",
        "LEVEL1_NOT_VERIFIED": "not_verified",
        "LEVEL1_NOT_CLAIMED": "not_claimed",
        "LEVEL1_THIRD_PARTY": "third_party",
        "NO_CHECKS_RECORDED": "no_checks_recorded",
        "LEVEL1_ABSENT": "level1_absent",
        "FIELD_ABSENT": "field_absent",
        "CHECK_NOT_ON_LAYOUT": "check_not_on_layout",
        "CHECK_NOT_OFFICIAL": "check_not_official",
        "CHECK_NOT_ZERO": "check_not_zero",
        "LVS_NOT_RUN_TOKEN": "lvs_not_run",
        "LVS_UNREADABLE_TOKEN": "lvs_unreadable",
        "LVS_VIEW_NOT_COUNTED": "lvs_view_not_counted",
        "LVS_DECK_NOT_OFFICIAL": "lvs_deck_not_official",
        "LVS_RUN_CHECK": "lvs_run_check",
        "LVS_DIFFERS": "lvs_differs",
        "LEVEL1_TOKENS": ("no_checks_recorded", "level1_absent", "field_absent", "check_not_on_layout",
                          "check_not_official", "check_not_zero", "lvs_not_run", "lvs_unreadable",
                          "lvs_view_not_counted", "lvs_deck_not_official", "lvs_run_check",
                          "lvs_differs"),
        "NOT_CHECKED_TOKEN": "not_checked",
        "NOT_RUN_TOKEN": "not_run",
        "LVS_FACT": "lvs",
        "LVS_SOURCE_FACT": "lvs_source",
        "LVS_VIEW_FACT": "lvs_view",
        "LVS_MATCHED": "0",
        "LVS_DIFFERED": "1",
        "LVS_UNREADABLE": "unreadable",
        "LVS_NOT_RUN": "not_run",
        "LVS_VIEWS": ("fill_flattened", "fill_flattened+masters_renamed",
                      "fill_flattened+masters_unified", "masters_renamed", "masters_unified",
                      "state_gds"),
        "LVS_VIEW_UNRECORDED": "unrecorded",
    },
    "technology": {
        "TECHNOLOGY_OF_PDK": {"ihp-sg13g2": "sg13g2", "ihp-sg13cmos5l": "sg13cmos5l",
                              "gf180mcuD": "gf180mcu"},
    },
    "pins": {
        "PINS_VERSION": "1.0",
        "USE_BY_ROLE": {"POWER": "POWER", "GROUND": "GROUND", "SIGNAL": "SIGNAL"},
        "ROLE": {"SIGNAL": "signal", "POWER": "power", "GROUND": "ground"},
        "DIRECTION": {"INPUT": "input", "OUTPUT": "output", "INOUT": "bidir"},
        "SUPPORTED_PINS_VERSION": "1.1",
        "PIN_ROLES": ("SIGNAL", "POWER", "GROUND", "NO_CONNECT"),
        "PIN_DIRECTIONS": ("INPUT", "OUTPUT", "INOUT", "ANALOG", "NONE"),
        "KICAD_PIN_TYPES": ("input", "output", "bidirectional", "tri_state", "passive", "free",
                            "unspecified", "power_in", "power_out", "open_collector",
                            "open_emitter", "no_connect"),
        "KICAD_TYPE": {
            ("POWER", None): "power_in", ("POWER", "INPUT"): "power_in",
            ("POWER", "OUTPUT"): "power_in", ("POWER", "INOUT"): "power_in",
            ("POWER", "ANALOG"): "power_in", ("POWER", "NONE"): "power_in",
            ("GROUND", None): "power_in", ("GROUND", "INPUT"): "power_in",
            ("GROUND", "OUTPUT"): "power_in", ("GROUND", "INOUT"): "power_in",
            ("GROUND", "ANALOG"): "power_in", ("GROUND", "NONE"): "power_in",
            ("NO_CONNECT", None): "no_connect", ("NO_CONNECT", "INPUT"): "no_connect",
            ("NO_CONNECT", "OUTPUT"): "no_connect", ("NO_CONNECT", "INOUT"): "no_connect",
            ("NO_CONNECT", "ANALOG"): "no_connect", ("NO_CONNECT", "NONE"): "no_connect",
            ("SIGNAL", "INPUT"): "input", ("SIGNAL", "OUTPUT"): "output",
            ("SIGNAL", "INOUT"): "bidirectional", ("SIGNAL", "ANALOG"): "passive",
            ("SIGNAL", "NONE"): "passive"},
        "KICAD_TYPE_OF_TERMINAL": {
            ("power", None): "power_in", ("power", "input"): "power_in",
            ("power", "output"): "power_in", ("power", "bidir"): "power_in",
            ("power", "analog"): "power_in", ("power", "none"): "power_in",
            ("ground", None): "power_in", ("ground", "input"): "power_in",
            ("ground", "output"): "power_in", ("ground", "bidir"): "power_in",
            ("ground", "analog"): "power_in", ("ground", "none"): "power_in",
            ("no_connect", None): "no_connect", ("no_connect", "input"): "no_connect",
            ("no_connect", "output"): "no_connect", ("no_connect", "bidir"): "no_connect",
            ("no_connect", "analog"): "no_connect", ("no_connect", "none"): "no_connect",
            ("signal", "input"): "input", ("signal", "output"): "output",
            ("signal", "bidir"): "bidirectional", ("signal", "analog"): "passive",
            ("signal", "none"): "passive"},
    },
    "eda_views": {
        "SCHEMA": "chiplet-flow-eda-views/v1",
        "RECORD": "eda-views.json",
        "KINDS": ("def", "tech_lef", "lef", "liberty", "sdc", "pins", "spef", "sim_model", "netlist",
                  "cdl", "spice", "transistor_view"),
        "READ_KINDS": ("def", "tech_lef", "lef", "liberty", "sdc", "pins", "spef", "sim_model", "netlist"),
        "REQUIRED": ("def", "tech_lef", "lef", "liberty", "sdc", "pins"),
        "SINGLE": ("def", "tech_lef", "sdc", "pins"),
        "RECORDED": "recorded",
        "UNQUALIFIED": "unqualified",
        "GATE_VIEW_NOT_RECORDED": "gate_view_not_recorded",
        "PAD_MODEL": "module {macro} (\n    inout {pin}\n);\nendmodule\n",
    },
    "transistor_view": {
        "VIEW_FORMAT": "chiplet-eda-views-transistor/v1",
        "BLOCK_CARDS": (".subckt", ".ends", ".end"),
        "ALWAYS_GLOBAL": (".include", ".lib", ".option", ".options", ".temp", ".global", ".control",
                          ".endc", ".tran", ".ac", ".dc", ".op", ".noise", ".save", ".csparam", ".func"),
        "REASONS": ("view_shape", "selector", "dialect", "digest", "encoding", "top_form", "subckt_absent",
                    "continuation", "comment_in_card", "include_card", "device_card", "block_global",
                    "nesting", "card_syntax", "name_clash", "view_differs"),
    },
    "agreement": {
        "DEVICES": {
            "sg13g2": {
                "sg13_lv_nmos": ("M", 4, "sized"), "sg13_lv_pmos": ("M", 4, "sized"),
                "sg13_hv_nmos": ("M", 4, "sized"), "sg13_hv_pmos": ("M", 4, "sized"),
                "rsil": ("R", 3, "resistor"), "rppd": ("R", 3, "resistor"), "rhigh": ("R", 3, "resistor"),
                "cap_cmim": ("C", 2, "sized"),
                "dantenna": ("D", 2, "diode"), "dpantenna": ("D", 2, "diode"),
                "ntap1": ("R", 2, "tap"), "ptap1": ("R", 2, "tap"),
            },
        },
        "SIM_ONLY": ("mm_ok",),
        "NOT_CLAIMED": ("tap and antenna-diode geometry: not compared",
                        "resistor CDL value: derived value, not compared",
                        "the layout and its LVS: no claim"),
        "AMENDMENT_FORMAT": "cdl-reference-amendment/1",
        "AMENDMENT_KINDS": ("bulk", "instance_pin", "subckt_pin"),
        "REASONS": ("dialect", "technology", "cdl_files", "digest", "encoding", "cdl_syntax", "cdl_top",
                    "amendment"),
    },
    "verilog_closure": {
        "GATES": frozenset(("and buf bufif0 bufif1 cmos nand nmos nor not notif0 notif1 or "
                            "pmos pulldown pullup rcmos rnmos rpmos rtran rtranif0 rtranif1 "
                            "tran tranif0 tranif1 xnor xor").split()),
        "DECLARATIONS": frozenset(("assign event genvar inout input integer localparam "
                                   "output parameter real realtime reg specparam supply0 "
                                   "supply1 time tri tri0 tri1 triand trior trireg wand wire "
                                   "wor").split()),
        "REFUSED": frozenset(("always always_comb always_ff always_latch begin case defparam "
                              "final for fork function generate if initial task").split()),
        "HARMLESS": frozenset("celldefine endcelldefine resetall timescale".split()),
        "ENDS": {"module": "endmodule", "macromodule": "endmodule", "primitive": "endprimitive"},
        "TOKEN": re.compile(r"\\\S+|\$?[A-Za-z_][A-Za-z0-9_$]*|\d[\w.']*|\S"),
        "UNIT": re.compile(r"\b(module|macromodule|primitive)\b(.*?)\b(endmodule|endprimitive)\b", re.S),
    },
    "sheet_names": {
        "SHEET_NAME_RULE": re.compile(r"[A-Za-z0-9_.+-](?:[A-Za-z0-9_.+-]|\[[0-9]+\])*"),
        "SHEET_NAME_WORDS": "plain [A-Za-z0-9_.+-] name, with [N] subscripts allowed after its first character",
    },
    "die_content": {
        "DIE_CONTENT_FORM": "die-content/v2",
        "BUILD_RECORD_OUT": (("emitted_under",), ("build_revision",), ("process", "pdk_version_source"),
                             ("process", "pdk_version_from"), ("pdk_version_from",), ("run",),
                             ("librelane_version",)),
        "CONTRACT_OUT": (("generator",),),
        "CONTRACT_REPLACED": ("build_record", "sha256"),
        "BUILD_DIE": "build-die",
        "PADRING": "padring",
        "WRITERS": ("build-die", "padring"),
        "PADRING_RECORD_SCHEMA": "chiplet-flow-external-build-record/v1",
        "BOUND_TABLE": (
            ("build-die", "resolved.json", "project"),
            ("build-die", "chiplet.inputs-before.json", "project"),
            ("build-die", "chiplet.build-observations.json", "project"),
            ("build-die", "final/def/*.def", "keep"),
            ("build-die", "chipletflow-bondpadfiller/rewritten/*.gds", "keep"),
            ("build-die", "openroad-writecdl/*.cdl", "keep"),
            ("build-die", "chipletflow-bondpadlvs/cell-cdls/*/*.cdl", "keep"),
            ("build-die", "klayout-drc/state_in.json", "leave"),
            ("build-die", "klayout-drc/state_out.json", "leave"),
            ("build-die", "klayout-drc/config.json", "leave"),
            ("build-die", "chipletflow-seconddrc/state_in.json", "leave"),
            ("build-die", "chipletflow-seconddrc/state_out.json", "leave"),
            ("build-die", "chipletflow-seconddrc/config.json", "leave"),
            ("build-die", "klayout-density/state_in.json", "leave"),
            ("build-die", "klayout-density/state_out.json", "leave"),
            ("build-die", "klayout-density/config.json", "leave"),
            ("build-die", "klayout-antenna/state_in.json", "leave"),
            ("build-die", "klayout-antenna/state_out.json", "leave"),
            ("build-die", "klayout-antenna/config.json", "leave"),
            ("build-die", "final/metrics.json", "leave"),
            ("build-die", "chipletflow-bondpadlvs/fill-normalization.json", "leave"),
            ("build-die", "chipletflow-bondpadlvs/config.json", "leave"),
            ("build-die", "chipletflow-bondpadlvs/state_in.json", "leave"),
            ("build-die", "openroad-writecdl/state_out.json", "leave"),
            ("build-die", "chipletflow-bondpadlvs/lvs-deck.log", "leave"),
            ("build-die", "chipletflow-bondpadlvs/chipletflow-bondpadlvs.log", "leave"),
            ("build-die", "chipletflow-bondpadlvs/reports/lvs.klayout.lvsdb", "leave"),
            ("build-die", "chipletflow-bondpadlvs/*.spice", "leave"),
            ("build-die", "chipletflow-bondpadlvs/deck-tree.json", "leave"),
            ("build-die", "chipletflow-bondpadlvs/*.lvs-view.gds", "leave"),
            ("padring", "resolved.json", "project"),
            ("padring", "final/metrics.json", "leave"),
            ("padring", "final/def/*.def", "keep"),
            ("padring", "final/pnl/*.pnl.v", "keep"),
        ),
        "DIGEST_MAP": "digest_map",
        "CANON": "canon:",
        "CONTENT": "content:",
        "GDS": "GDS",
        "SPEF": "SPEF",
        "SDF": "SDF",
        "SPEF_DROPPED": ("*DATE", "*VENDOR", "*PROGRAM", "*VERSION"),
        "SDF_DROPPED": ("DATE", "VENDOR", "PROGRAM", "VERSION"),
        "CANDIDATE_PATHS": ("resolved_path", "path", "source"),
    },
}

#: The patterns the public tokenizer reads with. They are private, and pinned
#: all the same: the public names could keep their values while the tokens they
#: produce move.
PRIVATE = {
    "transistor_view": {
        "_FOLD": str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"),
        "_WHITE": " \t\r\x0b\x0c",
        "_SPLIT": re.compile(r"[ \t\r\x0b\x0c]+"),
        "_INLINE": re.compile(r"[ \t][$;][ \t]"),
        "_TERMINATOR": re.compile(r";|//|(?:^|[ \t,])\$"),
        "_ELEMENTS": "xkviefghb",
        "_VALUED": "rcl",
        "_VALUE": re.compile(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:e[+-]?[0-9]+)?(?:t|g|meg|k|mil|m|u|n|p|f)?"
                             r"|\{[^ ]*\}", re.IGNORECASE | re.ASCII),
        "_SUBCKT_DOT_CARDS": (".param",),
        "_UNMAPPED": re.compile(r"[^A-Za-z0-9_]"),
        "_BY_PREFIX": ((".inc", ".include"), (".lib", ".lib"), (".endl", ".endl"),
                       (".control", ".control"), (".endc", ".endc")),
    },
    "agreement": {
        "_GEOMETRY": {"tap": ("a", "p", "w", "l", "r"), "diode": ("a", "p", "w", "l")},
        "_SUFFIX": {"t": 12, "g": 9, "meg": 6, "k": 3, "m": -3, "u": -6, "n": -9, "p": -12, "f": -15},
        "_NUMBER": re.compile(r"([-+]?(?:[0-9]+\.?[0-9]*|\.[0-9]+))(?:e([-+]?[0-9]+))?(meg|[tgkmunpf])?", re.ASCII),
        "_DOLLAR_MODEL": re.compile(r"\$\[([^\]]+)\]"),
    },
    "die_content": {
        "_KEEP": "keep",
        "_PROJECT": "project",
        "_LEAVE": "leave",
        "_PROJECT_OUT": {
            "resolved.json": (("meta", "librelane_version"),),
            "chiplet.inputs-before.json": (("run_dir",), ("shared_implementation",)),
            "chiplet.build-observations.json": (("final_artifacts",), ("maintained_step_sources",)),
        },
        "_ROOT_NAMES": ("run", "design", "pdk"),
        "_LAYOUT": "layout",
        "_STEP": re.compile(r"^[0-9]+-(?=[A-Za-z])"),
        "_HEX": re.compile(r"[0-9a-f]{64}"),
        "_GDS_HEADER": b"\x00\x06\x00\x02",
        "_GDS_TIMED": (0x01, 0x05),
        "_GDS_ENDLIB": 0x04,
        "_SPEF_SECTIONS": (b"*NAME_MAP", b"*POWER_NETS", b"*GROUND_NETS", b"*PORTS", b"*PHYSICAL_PORTS",
                           b"*DEFINE", b"*PDEFINE", b"*VARIATION_PARAMETERS", b"*D_NET", b"*R_NET",
                           b"*D_PNET", b"*R_PNET"),
    },
    "verilog_closure": {
        "_LEX": re.compile(r'\\\S+|/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\\n])*"', re.S),
        "_DIRECTIVE": re.compile(r"`(\w+)"),
        "_NAME": re.compile(r"\\\S+|[A-Za-z_][A-Za-z0-9_$]*"),
        "_TIMESCALE": re.compile(r"[^`\n]*"),
    },
}

#: Constants a module imports rather than defines, pinned too: the record reader
#: checks a die contract against them. They are not in the module's __all__.
IMPORTED = {
    "die_content": {
        "EMITTED_RECORD_SCHEMA": "chiplet-flow-librelane-build-record/v1",
    },
    "eda_views": {
        "CONTRACT": "die-contract.json",
        "CONTRACT_SCHEMA": "die-output-contract",
        "CONTRACT_VERSION": "1.3",
    },
}

#: The functions and classes each module exports, beside the constants of GOLDEN.
CALLABLES = {
    "ready_die_names": ("run_check_not_counted",),
    "technology": (),
    "pins": ("kicad_type",),
    "eda_views": ("EdaViewsRefused", "check_bound", "read", "gate_view"),
    "transistor_view": ("TransistorViewRefused", "DeckText", "TransistorView", "cards", "card_word",
                        "subckt_ports", "instance_subckt", "deck_text", "derive", "transistor_view"),
    "agreement": ("AgreementRefused", "Agreement", "agree", "agree_record"),
    "verilog_closure": ("VerilogClosureError", "strip", "active_text", "split_statements", "is_name",
                        "units", "closure"),
    "sheet_names": ("is_sheet_name",),
    "die_content": ("canonical_json", "canonical_sha256", "writer_of", "strip_step", "decision", "project",
                    "build_record_content", "build_record_content_sha256", "contract_content",
                    "contract_content_sha256", "CanonError", "file_kind", "canon", "canon_sha256",
                    "DigestMapRefused", "CandidateUnreadable", "CandidateChanged", "CandidateNamedTwice", "CandidateMalformed",
                    "DigestCycle", "candidates", "digest_map", "check_digest_map"),
}


def _constants(module):
    return {name for name in vars(module) if name.isupper() and not name.startswith("_")}


def _defined(module):
    """The public names a module defines itself: its constants, less those it
    imports, and its own functions and classes."""
    own = {name for name, value in vars(module).items()
           if not name.startswith("_") and (inspect.isfunction(value) or inspect.isclass(value))
           and value.__module__ == module.__name__}
    return own | (_constants(module) - set(IMPORTED.get(module.__name__.rpartition(".")[2], ())))


def _same(a, b):
    """Equal and of the same type at every depth: a mapping proxy is not a dict,
    a tuple is not a list, ``True`` is not ``1``, and a pattern is its text and
    its flags. Mappings are compared in order."""
    if type(a) is not type(b):
        return False
    if isinstance(a, re.Pattern):
        return (a.pattern, a.flags) == (b.pattern, b.flags)
    if isinstance(a, (dict, MappingProxyType)):
        return len(a) == len(b) and all(_same(ka, kb) and _same(va, vb)
                                        for (ka, va), (kb, vb) in zip(a.items(), b.items()))
    if isinstance(a, (tuple, list)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, frozenset):
        return _same(sorted(a, key=repr), sorted(b, key=repr))
    return a == b


@pytest.mark.parametrize("name", sorted(GOLDEN))
def test_a_module_ships_exactly_the_names_and_values_it_moved_with(name):
    module = importlib.import_module(f"chiplet_format_io.{name}")
    assert _constants(module) - set(IMPORTED.get(name, ())) == set(GOLDEN[name])
    pinned = {**GOLDEN[name], **PRIVATE.get(name, {}), **IMPORTED.get(name, {})}
    moved = [key for key, value in pinned.items() if not _same(getattr(module, key), value)]
    assert not moved, f"{name} changed {moved}"


@pytest.mark.parametrize("name", sorted(GOLDEN))
def test_a_module_exports_exactly_what_it_defines(name):
    module = importlib.import_module(f"chiplet_format_io.{name}")
    exported = list(module.__all__)
    assert len(exported) == len(set(exported)), f"{name}.__all__ names something twice"
    assert set(exported) == set(GOLDEN[name]) | set(CALLABLES[name])
    assert set(exported) == _defined(module), "a public name is defined and not exported, or the reverse"


def test_the_drift_guard_tells_types_apart_at_every_depth():
    assert not _same(MappingProxyType({"a": MappingProxyType({})}), MappingProxyType({"a": {}}))
    assert not _same({"a": (True,)}, {"a": (1,)})
    assert not _same(("a",), ["a"])
    assert not _same(frozenset({1}), frozenset({True}))
    assert not _same(re.compile("a", re.S), re.compile("a"))
    assert not _same({"a": 1, "b": 2}, {"b": 2, "a": 1})
    assert _same(GOLDEN, GOLDEN)


def test_the_pin_tables_map_into_the_contracts_closed_vocabulary():
    assert set(pins.ROLE.values()) <= set(die_contract.TERMINAL_ROLES)
    assert set(pins.DIRECTION.values()) <= set(die_contract.TERMINAL_DIRECTIONS)


def test_every_pdk_with_runsets_has_its_thread_key_options_and_required_keys():
    from chiplet_format_io import ready_die_names as names
    pdks = set(names.DRC_RUNSETS)
    assert set(names.DRC_THREADS) == set(names.DRC_OPTIONS) == set(names.DRC_REQUIRED) == pdks
    for pdk in pdks:
        parts = names.DRC_PARTS + (() if pdk in names.NO_SECOND_FILE else names.DRC_PARTS_IF_RECORDED)
        assert tuple(names.DRC_RUNSETS[pdk]) == parts
        assert tuple(names.DRC_OPTIONS[pdk]) == tuple(names.DRC_REQUIRED[pdk]) == parts
        for part in parts:
            options = names.DRC_OPTIONS[pdk][part]
            assert set(names.DRC_REQUIRED[pdk][part]) <= set(options)
            assert names.DRC_THREADS[pdk] not in options
            assert all(options[key] for key in options), "a key no value is allowed for"


def test_every_runset_sits_under_its_own_pdk_and_the_pdk_has_a_technology():
    from chiplet_format_io import ready_die_names as names
    from chiplet_format_io.technology import TECHNOLOGY_OF_PDK
    for pdk, runsets in names.DRC_RUNSETS.items():
        assert pdk in TECHNOLOGY_OF_PDK
        assert {path.split("/")[0] for path in runsets.values()} == {pdk}


def test_every_pdk_has_a_second_rule_file_or_says_why_not():
    """Never both and never neither: a reader calls an absent count a gap for the one and not for the other."""
    from chiplet_format_io import ready_die_names as names
    assert not set(names.DRC_PARTS_IF_RECORDED) & set(names.DRC_PARTS)
    for pdk, runsets in names.DRC_RUNSETS.items():
        assert set(names.DRC_PARTS_IF_RECORDED) & set(runsets) == (
            set() if pdk in names.NO_SECOND_FILE else set(names.DRC_PARTS_IF_RECORDED)), pdk
    assert set(names.NO_SECOND_FILE) <= set(names.DRC_RUNSETS)
    assert all(names.NO_SECOND_FILE.values())


def test_a_reader_that_judges_the_first_parts_alone_refuses_a_block_of_version_1_2():
    """A count that is not 0 is written under 1.2, which ``CHECKS_VERSIONS`` does not hold."""
    from chiplet_format_io import ready_die_names as names
    assert names.CHECKS_VERSION_DRC_EXTRA not in names.CHECKS_VERSIONS
    assert names.CHECKS_VERSIONS_WITH_DRC_EXTRA == names.CHECKS_VERSIONS + (names.CHECKS_VERSION_DRC_EXTRA,)


def test_a_check_that_was_not_run_is_a_gap_and_no_reason_to_refuse():
    from chiplet_format_io import ready_die_names as names
    assert names.NOT_RUN_TOKEN not in names.LEVEL1_TOKENS + (names.NOT_CHECKED_TOKEN,)


def test_a_rule_file_a_flow_runs_is_no_check_a_build_record_must_state():
    from chiplet_format_io import ready_die_names as names
    assert set(names.DRC_FLOW_RUNSETS) == set(names.DRC_FLOW_OPTIONS) <= set(names.DRC_RUNSETS)
    for pdk, runsets in names.DRC_FLOW_RUNSETS.items():
        assert runsets and tuple(runsets) == tuple(names.DRC_FLOW_OPTIONS[pdk])
        assert not set(runsets) & set(names.DRC_PARTS)
        rows = names.DRC_RUNSETS[pdk]
        assert not set(runsets.values()) & {rows[part] for part in names.DRC_PARTS}
        # One file under two names: what a flow runs as maximal is what a record counts as drc_extra.
        assert runsets["maximal"] == rows["drc_extra"]
        assert all(set(values) <= set(names.DRC_OPTIONS[pdk]["drc_extra"][key])
                   for key, values in names.DRC_FLOW_OPTIONS[pdk]["maximal"].items())
        assert {path.split("/")[0] for path in runsets.values()} == {pdk}
        for options in names.DRC_FLOW_OPTIONS[pdk].values():
            assert names.DRC_THREADS[pdk] not in options
            assert all(len(values) == 1 for values in options.values())


def test_the_first_allowed_value_is_the_one_a_flow_runs_with():
    """Only ``run_mode`` has a choice, on the IHP main files and their second ones, and ``deep`` comes first."""
    from chiplet_format_io import ready_die_names as names
    rows = [(pdk, part, key, values)
            for table in (names.DRC_OPTIONS, names.DRC_FLOW_OPTIONS)
            for pdk, parts in table.items()
            for part, options in parts.items() for key, values in options.items()]
    assert {values[0] for _, _, key, values in rows if key != "run_mode"} == {True}
    assert {(pdk, part): values[0] for pdk, part, key, values in rows
            if key == "run_mode" and len(values) > 1} == {
        (pdk, part): "deep" for pdk in ("ihp-sg13g2", "ihp-sg13cmos5l") for part in ("drc", "drc_extra")}


def test_both_gf180mcud_deck_trees_name_the_same_script_and_ports_entry():
    """The PDK's own folder, and the one without its test data."""
    from chiplet_format_io import ready_die_names as names
    rows = names.LVS_DECK_TREES["gf180mcuD"]
    assert len({digest for digest, _ in rows}) == 2
    assert {script for _, script in rows} == {"gf180mcu.lvs"}
    assert {names.PORTS_NOT_CHECKED.get(digest) for digest, _ in rows} == {names.NO_PORT_LABEL_CHECK}


def test_a_not_checked_ports_row_names_an_official_deck_tree_and_is_no_level1_reason():
    from chiplet_format_io import ready_die_names as names
    official = {digest for rows in names.LVS_DECK_TREES.values() for digest, _ in rows}
    assert set(names.PORTS_NOT_CHECKED) <= official
    assert set(names.PORTS_NOT_CHECKED.values()) == {names.NO_PORT_LABEL_CHECK}
    assert names.CHECKS_VERSIONS[0] == names.CHECKS_VERSION
    assert names.CHECKS_VERSION_NOT_CHECKED in names.CHECKS_VERSIONS
    assert names.NOT_CHECKED not in (names.PASS, names.NOT_NEEDED, names.FAIL)
    assert names.NOT_CHECKED_TOKEN not in names.LEVEL1_TOKENS
