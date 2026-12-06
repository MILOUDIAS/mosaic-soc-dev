#!/usr/bin/env python3
# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
"""tb/efpga/check_wiring.py: the stitched fabric's top netlist joins its tiles
as the generated RTL does (docs/efpga.md, Hardening for GF180MCU).

The top of the fabric is wiring alone, tile instances and the nets between
them. Yosys reads FABulous's eFPGA.v and the macro's eFPGA.nl.v with each tile
a black box, its ports from the tile's netlist, and every net must join the
same tile pins, top ports and constants in both. A tile's own netlist is
checked by the benches that simulate it. The control swaps two pins of the
netlist, which the comparison must find.

Pass criterion: "WIRING PASS" on stdout. Usage, with the pinned Yosys (0.62,
`nix develop .#efpga`) on PATH:
  tb/efpga/check_wiring.py <the --out of efpga_gen.py --stitch> <the fabric's --out>
"""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def fail(reason):
    print(f"WIRING FAIL reason={reason}")
    sys.exit(1)


def read(top, tiles, out):
    """The top of `top` as Yosys's JSON, with the tiles of `tiles` black boxes."""
    script = "".join(f"read_verilog -lib {path}\n" for path in tiles.values())
    script += f"read_verilog -sv {top}\nhierarchy -top eFPGA\nproc\nwrite_json {out}\n"
    run = subprocess.run(["yosys", "-q", "-p", script], capture_output=True, text=True)
    if run.returncode:
        fail(f"yosys_on_{top.name}: {(run.stderr or run.stdout).strip()[-300:]}")
    return json.loads(out.read_text())["modules"]["eFPGA"]


def nets(top, tiles):
    """The instances (name: tile) and the nets, each the set of what it joins:
    (instance, pin, bit), ("top", port, bit) and ("const", value). A pin alone
    on its net is unconnected and left out; x and z join nothing."""
    cells = {name: cell["type"] for name, cell in top["cells"].items()}
    logic = sorted({kind for kind in cells.values() if kind not in tiles})
    if logic:
        fail(f"logic_in_the_top: {logic[:5]}")
    joined = {}
    ends = [(("top", name), port["bits"]) for name, port in top["ports"].items()]
    ends += [((name, pin), bits) for name, cell in top["cells"].items()
             for pin, bits in cell["connections"].items()]
    for end, bits in ends:
        for i, bit in enumerate(bits):
            if bit not in ("x", "z"):
                joined.setdefault(bit, {("const", bit)} if isinstance(bit, str) else set()).add(end + (i,))
    return cells, {frozenset(net) for net in joined.values() if len(net) > 1}


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    run, fabric = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    version = subprocess.run(["yosys", "-V"], capture_output=True, text=True).stdout
    if not version.startswith("Yosys 0.62 "):
        fail(f"yosys_not_the_pinned_0.62: {version.strip()}")
    manifest = json.loads((run / "manifest.json").read_text())
    if manifest["fabric"]["manifest_sha256"] != hashlib.sha256((fabric / "manifest.json").read_bytes()).hexdigest():
        fail(f"stitched_from_another_fabric_than_{fabric}")
    tiles = {tile: Path(path) / "nl" / f"{tile}.nl.v" for tile, path in manifest["tile_macros"].items()}
    with tempfile.TemporaryDirectory() as tmp:
        rtl_cells, rtl = nets(read(fabric / "proj/Fabric/eFPGA.v", tiles, Path(tmp) / "rtl.json"), tiles)
        nl_cells, nl = nets(read(run / "macro/fabric/final_views/nl/eFPGA.nl.v", tiles, Path(tmp) / "nl.json"), tiles)
    if rtl_cells != nl_cells:
        differ = sorted(set(rtl_cells.items()) ^ set(nl_cells.items()))
        fail(f"instances_differ: {len(differ)}, first {differ[:4]}")
    if rtl != nl:
        only_rtl, only_nl = sorted(map(sorted, rtl - nl)), sorted(map(sorted, nl - rtl))
        print(f"in the RTL only, {len(only_rtl)} nets, first {only_rtl[:3]}")
        print(f"in the netlist only, {len(only_nl)} nets, first {only_nl[:3]}")
        fail("nets_differ")
    # The control: two tile pins on different nets swapped must differ.
    a, b = sorted((net for net in nl if any(end[0] in nl_cells for end in net)), key=sorted)[:2]
    pin_a = min(end for end in a if end[0] in nl_cells)
    pin_b = min(end for end in b if end[0] in nl_cells)
    swapped = (nl - {a, b}) | {(a - {pin_a}) | {pin_b}, (b - {pin_b}) | {pin_a}}
    if swapped == rtl:
        fail("control_swapped_pins_not_found")
    print(f"WIRING PASS run={run.name} instances={len(nl_cells)} nets={len(nl)} "
          f"pins={sum(map(len, nl))} control=swapped_pins_found")


if __name__ == "__main__":
    main()
