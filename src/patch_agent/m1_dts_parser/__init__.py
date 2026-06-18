"""M1 — Shared Baseline DTS Parser (ROADMAP M1 / plan.md §6.2).

Parses the baseline DTS source set into a structured index reused by M3/M4/M5.
Planned entry points:
    parse_dts(text) -> list[Node]
    build_index(dts_dir) -> DtsIndex   # pinctrl groups (label -> [{pin, af, signal, electrical}]),
                                        # node overrides (&label -> {status, pinctrl-0/1/2, props}),
                                        # node defs, all-labels set, family map
Status: TODO. Working seed exists in tools/extract_board_data.py (parser part).
"""
