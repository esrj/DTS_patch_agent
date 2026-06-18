#!/usr/bin/env python3
"""Deterministically extract board-level data from the baseline DTS into:
  - gpio_pins.json            protected GPIO pins (every pin reservation)
  - board_config.json         board-specific knobs per peripheral
  - dts_property_bindings.json per-family non-pinctrl property template

Everything is sourced from data/<board>/baseline/dts/ ; nothing is invented.
Hardened (v2) after adversarial verification:
  * real recursive DTS parser with offset-preserving comment stripping
    (fixes the `PU`-from-block-comment corruption);
  * GPIO-as-interrupt reservations (interrupt-parent=<&gpioX> + interrupts=<line>)
    are now captured (fixes missing PD10 / PI13);
  * consumer attribution falls back &ref -> node-name -> compatible (no more null);
  * status awareness everywhere (active vs disabled consumer / instance);
  * board_config captures ALL depth-1 override props (no narrow whitelist) +
    immediate child slave devices + /delete-property directives;
  * bindings include every pinmux family that has an override (even empty) and
    surface SoC-definition structural props.

Run:  python3 tools/extract_board_data.py
"""
import os, re, json

BOARD = "stm32mp257f-ev1"
ROOT = os.path.join(os.path.dirname(__file__), "..", "data", BOARD)
DTS = os.path.join(ROOT, "baseline", "dts")
BOARD_FILE = "stm32mp257f-ev1.dts"
SOC_FILE = "stm32mp251.dtsi"          # where peripheral nodes are defined

FAMILY_RULES = [
    (r'^usart\d+$', 'usart'), (r'^uart\d+$', 'uart'), (r'^lpuart\d+$', 'lpuart'),
    (r'^i2c\d+$', 'i2c'), (r'^i3c\d+$', 'i3c'),
    (r'^spi\d+$', 'spi'), (r'^i2s\d+$', 'i2s'),
    (r'^sdmmc\d+$', 'sdmmc'),
    (r'^m_can\d+$', 'fdcan'), (r'^fdcan\d+$', 'fdcan'),
    (r'^eth\d+$', 'eth'),
    (r'^ommanager$', 'octospi'), (r'^ospi\d+$', 'octospi'), (r'^omi\d+$', 'octospi'),
]
def family_of(label):
    if not label:
        return None
    l = label.lower()
    for pat, fam in FAMILY_RULES:
        if re.match(pat, l):
            return fam
    return None

GPIO_REF = re.compile(r'&gpio([a-z]+)\s+(\d+)')
def gpio_pin(bank, line):
    return f"P{bank.upper()}{int(line)}"

def compat_strings(raw):
    """Parse a (possibly multi-string) `compatible` value into its strings."""
    return re.findall(r'"([^"]+)"', raw or '')
def compat_primary(raw):
    s = compat_strings(raw)
    return s[0] if s else None

# --------------------------------------------------------------------------
# DTS parser (offset-preserving so file:line provenance stays accurate)
# --------------------------------------------------------------------------
def strip_comments_preserve(s):
    """Blank out /* */ and // comments and cpp directive lines, keeping every
    newline so character offsets still map to the original line numbers."""
    def blank(m):
        return re.sub(r'[^\n]', ' ', m.group(0))
    s = re.sub(r'/\*.*?\*/', blank, s, flags=re.S)
    s = re.sub(r'//[^\n]*', blank, s)
    s = re.sub(r'(?m)^\s*#\s*(include|define|if|ifdef|ifndef|else|elif|endif|undef|pragma|error|warning)\b.*$',
               blank, s)
    return s

class Node:
    __slots__ = ('header', 'label', 'ref', 'name', 'status', 'props', 'deletions',
                 'children', 'line')
    def __init__(self, header, line):
        self.header = header
        self.line = line
        self.label = None
        self.ref = None
        self.name = header
        self.status = None
        self.props = {}        # key -> raw value (None for boolean flag)
        self.deletions = []
        self.children = []
        m = re.match(r'(?:(\w+)\s*:\s*)?(.*)', header.strip())
        if m:
            self.label = m.group(1)
            rest = m.group(2).strip()
            if rest.startswith('&'):
                self.ref = rest[1:].strip()
                self.name = self.ref
            else:
                self.name = rest
    @property
    def ident(self):
        if self.label: return self.label
        if self.ref: return self.ref
        if self.name and self.name not in ('/', ''): return self.name
        c = compat_primary(self.props.get('compatible'))
        return c.split(',')[-1] if c else None

def parse_dts(text):
    """Return list of top-level Node (root '/' and every &override)."""
    text = strip_comments_preserve(text)
    n = len(text)
    line_of = lambda off: text.count('\n', 0, off) + 1

    def parse_body(i):
        nodes, props, dels = [], {}, []
        buf_start = i
        buf = ''
        while i < n:
            c = text[i]
            if c == '}':
                return nodes, props, dels, i + 1
            if c == '{':
                header = buf.strip()
                # header text starts after buf's leading whitespace -> correct line
                hdr_off = buf_start + (len(buf) - len(buf.lstrip()))
                hdr_line = line_of(hdr_off)
                child, ci = parse_node(header, hdr_line, i + 1)
                nodes.append(child)
                i = ci; buf = ''; buf_start = i
                continue
            if c == ';':
                stmt = buf.strip()
                if stmt:
                    handle_stmt(stmt, props, dels)
                i += 1; buf = ''; buf_start = i
                continue
            buf += c; i += 1
        return nodes, props, dels, i

    def parse_node(header, line, i):
        children, props, dels, ci = parse_body(i)
        node = Node(header, line)
        node.props = props
        node.deletions = dels
        node.children = children
        st = props.get('status')
        if st is not None:
            node.status = st.strip().strip('"')
        return node, ci

    def handle_stmt(stmt, props, dels):
        if stmt.startswith('/delete-property/'):
            dels.append(stmt[len('/delete-property/'):].strip())
            return
        if stmt.startswith('/delete-node/') or stmt.startswith('/'):
            return  # other directives (/dts-v1/, /delete-node/, /memreserve/) ignored
        if '=' in stmt:
            k, v = stmt.split('=', 1)
            props[k.strip()] = v.strip()
        else:
            props[stmt.strip()] = None

    nodes, _, _, _ = parse_body(0)
    return nodes

def walk(nodes, parent_active=True):
    """Yield (node, effective_active) depth-first."""
    for nd in nodes:
        active = parent_active and (nd.status != 'disabled')
        yield nd, active
        yield from walk(nd.children, active)

# --------------------------------------------------------------------------
# Extractor 1: gpio_pins
# --------------------------------------------------------------------------
def extract_gpio_pins(trees_by_file):
    reservations = []
    for fn, nodes in trees_by_file.items():
        for nd, active in walk(nodes):
            owner = nd.ident
            # (a) value-form refs in any property: &gpioX N  (gpios/cs-gpios/
            #     reset-gpios/interrupts-extended/...)
            for key, val in nd.props.items():
                if val is None:
                    continue
                for m in GPIO_REF.finditer(val):
                    reservations.append(_resv(fn, nd, owner, active, key,
                                              gpio_pin(*m.groups()), m.group(1), m.group(2)))
            # (b) split interrupt form: interrupt-parent=<&gpioX> + interrupts=<line ...>
            ip = nd.props.get('interrupt-parent')
            ints = nd.props.get('interrupts')
            if ip and ints:
                pm = re.search(r'&gpio([a-z]+)', ip)
                lm = re.search(r'<\s*(\d+)', ints)
                if pm and lm and not GPIO_REF.search(ip):  # bank phandle w/o inline line
                    reservations.append(_resv(fn, nd, owner, active, 'interrupts',
                                              gpio_pin(pm.group(1), lm.group(1)),
                                              pm.group(1), lm.group(1)))
    by_pin = {}
    for r in reservations:
        by_pin.setdefault(r["pin"], []).append(r)
    active_pins = sorted([p for p, rs in by_pin.items() if any(r["consumer_active"] for r in rs)],
                         key=lambda p: (p[1], int(p[2:])))
    disabled_only = sorted([p for p, rs in by_pin.items() if not any(r["consumer_active"] for r in rs)],
                           key=lambda p: (p[1], int(p[2:])))
    return {
        "board": BOARD,
        "description": "Protected GPIO pins reserved in the baseline DTS via "
                       "*-gpios/gpios/cs-gpios refs and GPIO-as-interrupt lines. "
                       "These must NOT be re-muxed to a peripheral AF. "
                       "`protected_pins` = reserved by an active consumer; "
                       "`reserved_by_disabled_only` = reserved only by a disabled "
                       "node (re-muxable only with care).",
        "source": "data/%s/baseline/dts/ (auto-extracted, status-aware)" % BOARD,
        "protected_pins": active_pins,
        "reserved_by_disabled_only": disabled_only,
        "count": len(active_pins),
        "reservations": sorted(reservations, key=lambda r: (r["pin"], r["source"])),
    }

def _resv(fn, nd, owner, active, prop, pin, bank, line):
    return {
        "pin": pin, "bank": f"gpio{bank}", "line": int(line),
        "property": prop, "consumer_node": owner,
        "consumer_active": active,
        "consumer_compatible": compat_primary(nd.props.get('compatible')),
        "source": f"{fn}:{nd.line}",
    }

# --------------------------------------------------------------------------
# Extractors 2 & 3: board_config + dts_property_bindings
# --------------------------------------------------------------------------
SKIP_PROPS = {'status'}
def is_pinctrl(k):
    return k.startswith('pinctrl')

def child_summary(nd, depth=3):
    out = []
    for c in nd.children:
        knobs = {k: v for k, v in c.props.items()
                 if not is_pinctrl(k) and k not in SKIP_PROPS and not k.startswith('#')}
        entry = {
            "name": c.name, "label": c.label,
            "compatible": compat_primary(c.props.get('compatible')),
            "status": c.status,
            "props": knobs,
        }
        nested = child_summary(c, depth - 1) if depth > 1 and c.children else []
        if nested:
            entry["children"] = nested
        out.append(entry)
    return out

def extract_board_config_and_bindings(board_nodes, soc_nodes):
    # gather top-level &overrides of pinmux families from the board file
    overrides = [(nd, fam) for nd in board_nodes
                 if nd.ref and (fam := family_of(nd.ref))]

    # ---- board_config ----
    peripherals = {}
    for nd, fam in sorted(overrides, key=lambda x: x[0].ref):
        knobs = {k: v for k, v in nd.props.items()
                 if not is_pinctrl(k) and k not in SKIP_PROPS}
        children = [c for c in child_summary(nd) if c["props"] or c["compatible"]]
        if not knobs and not nd.deletions and not children:
            continue
        peripherals[nd.ref] = {
            "family": fam,
            "status": nd.status,
            "source_line": nd.line,
            "board_knobs": knobs,
            "deleted_properties": nd.deletions,
            "child_devices": children,
        }
    board_config = {
        "board": BOARD,
        "description": "Board-specific peripheral configuration from the baseline "
                       "board DTS overrides (all depth-1 non-pinctrl props + child "
                       "slave devices + /delete-property directives). DTS-derived; "
                       "nothing guessed. `status` reflects the override.",
        "source": "data/%s/baseline/dts/%s" % (BOARD, BOARD_FILE),
        "_needs_board_doc": [
            "connector_routing (which CN/header a peripheral routes to) — not in DTS.",
            "alternate pin choices for peripherals not already wired on the board.",
        ],
        "peripherals": peripherals,
    }

    # ---- bindings (status-aware, every family represented) ----
    fam_nodes = {}
    for nd, fam in overrides:
        fam_nodes.setdefault(fam, []).append(nd)

    # SoC structural props per family (read node definitions)
    soc_struct = {}
    for nd, _ in walk(soc_nodes):
        fam = family_of(nd.label)
        if fam and fam not in soc_struct:
            struct = {k: nd.props.get(k) for k in
                      ('#address-cells', '#size-cells', '#interrupt-cells')
                      if k in nd.props}
            if struct:
                soc_struct[fam] = {
                    "defined_in": f"{SOC_FILE}:{nd.line}",
                    "example_label": nd.label,
                    "structural_cells": struct,
                    "has_reg": 'reg' in nd.props,
                    "has_compatible": 'compatible' in nd.props,
                }

    families = {}
    for fam, nds in sorted(fam_nodes.items()):
        enabled = [n for n in nds if n.status != 'disabled']
        keys = {}
        for n in enabled:
            for k, v in n.props.items():
                if is_pinctrl(k) or k in SKIP_PROPS:
                    continue
                info = keys.setdefault(k, {"count": 0, "examples": set(), "boolean": v is None})
                info["count"] += 1
                if v is not None:
                    info["examples"].add(v[:80])
        families[fam] = {
            "total_overrides": len(nds),
            "enabled_instances": len(enabled),
            "enabled_labels": sorted(n.ref for n in enabled),
            "extra_properties": {
                k: {
                    "occurrences": info["count"],
                    "in_all_enabled_instances": len(enabled) > 0 and info["count"] >= len(enabled),
                    "boolean_flag": info["boolean"],
                    "example_values": sorted(info["examples"])[:5],
                }
                for k, info in sorted(keys.items())
            },
            "soc_definition_props": soc_struct.get(fam),
        }
    bindings = {
        "board": BOARD,
        "description": "Per-family non-pinctrl property template, aggregated from "
                       "ENABLED board overrides (status-aware). Empty "
                       "extra_properties means the family's nodes carry only "
                       "pinctrl+status on this board. `soc_definition_props` lists "
                       "structural cells from the SoC node definition that a "
                       "generated child-bearing node must (re)declare.",
        "source": "data/%s/baseline/dts/{%s,%s}" % (BOARD, BOARD_FILE, SOC_FILE),
        "families": families,
    }
    return board_config, bindings

# --------------------------------------------------------------------------
def main():
    trees = {}
    for fn in sorted(f for f in os.listdir(DTS) if f.endswith(('.dts', '.dtsi'))):
        trees[fn] = parse_dts(open(os.path.join(DTS, fn)).read())

    gpio = extract_gpio_pins(trees)
    board_config, bindings = extract_board_config_and_bindings(
        trees[BOARD_FILE], trees[SOC_FILE])

    # gpio_pins is a solver/base constraint -> top level;
    # board_config + bindings are render data -> dts_generation/
    GEN = os.path.join(ROOT, "dts_generation")
    os.makedirs(GEN, exist_ok=True)
    for path, doc in [(os.path.join(ROOT, "gpio_pins.json"), gpio),
                      (os.path.join(GEN, "board_config.json"), board_config),
                      (os.path.join(GEN, "dts_property_bindings.json"), bindings)]:
        json.dump(doc, open(path, "w"), indent=2, ensure_ascii=False)
        print("wrote", os.path.relpath(path, ROOT))

    print(f"\ngpio_pins: {gpio['count']} protected -> {gpio['protected_pins']}")
    print(f"           disabled-only -> {gpio['reserved_by_disabled_only']}")
    print(f"board_config: {len(board_config['peripherals'])} peripherals")
    print(f"bindings: families -> {list(bindings['families'])}")

if __name__ == "__main__":
    main()
