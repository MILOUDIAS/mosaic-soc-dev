#!/bin/bash
# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
#
# tb/efpga/run_netlist.sh — the fabric of a preset hardened for GF180MCU, from
# nothing, and its netlist checked (docs/efpga.md, Hardening for GF180MCU):
#
#   1. Generate the fabric (efpga_generate_for_macro in tb/efpga/common.sh).
#   2. Harden every tile type it places, then stitch the fabric macro, with
#      efpga_gen.py in `nix develop .#fabric`: about 70 minutes for `small`.
#      Each fails unless DRC, LVS and antenna are 0 and the PDK clone is
#      unchanged. Then the delay of each pip at the slow corner, from the
#      tiles' netlists and parasitics, for nextpnr (efpga_gen.py --delays,
#      about 7 minutes for `small`; `mosaic efpga run --delays`).
#   3. Static timing at nine corners (flow/librelane/scripts/efpga_sta.sh): of
#      the macro, and of designs with their configuration applied. On `small`,
#      the bench designs, after a wrapper that moves on the fabric's own clock
#      edge failed hold on bus_regs: about 25 minutes. On another preset, the
#      shell examples task_count and shell_regs.
#   4. The netlist. Its top, wiring alone, joins the tiles as the generated
#      RTL does (tb/efpga/check_wiring.py, seconds). On `small`, the benches in
#      Verilator: tb/efpga/run.sh and tb/efpga/run_wrapper.sh with
#      EFPGA_NETLIST, 8 and 37 runs, and every latch read back after the
#      loader, about 3 hours. Another preset's tile netlists must be small's,
#      byte for byte, which those benches simulate: Verilator ran out of memory
#      at 19.9 GB building all of medium's netlist (2026-12-06), which
#      tb/efpga/run_diff.sh with EFPGA_NETLIST still does where it fits.
#
# EFPGA_PRESET=<small | medium> picks the fabric (small). `small` writes
# build/efpga_netlist/{tiles,fabric,delays}, another preset
# build/efpga_netlist/{tiles,fabric,delays}_<preset>.
#
# Pass criterion: "TB PASS netlist=<preset>" on stdout, printed once, after the
# timing, the wiring and the benches on the netlist passed. Usage: tb/efpga/run_netlist.sh
# (inside `nix develop .#sim`; sweep steps efpga_netlist and
# efpga_netlist_medium, which run only when named)
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)

cd "$REPO"
source "$REPO/tb/tools.sh"
mosaic_need_verilator
source "$REPO/tb/efpga/common.sh"
PRESET="${EFPGA_PRESET:-small}"
[ -f "configs/efpga/$PRESET.csv" ] || { echo "TB FAIL reason=no_preset_$PRESET"; exit 1; }
RUN="$REPO/build/efpga_netlist"
SUFFIX=""
[ "$PRESET" = small ] || SUFFIX="_$PRESET"
TILES="$RUN/tiles$SUFFIX"
FABRIC_RUN="$RUN/fabric$SUFFIX"

echo "### [1/4] generating the fabric $PRESET ..."
efpga_generate_for_macro "$PRESET"

echo "### [2/4] hardening the tiles and stitching the fabric ..."
mapfile -t HARDEN < <(python3 -c 'import sys; from pathlib import Path
sys.path.insert(0, "util/mosaic_gen")
from efpga_gen import _fabric_tiles
for tile in sorted(_fabric_tiles(Path(sys.argv[1]))): print("--harden"); print(tile)' "$OUT")
gen=(nix develop "$REPO#fabric" --option warn-dirty false --command python3 util/mosaic_gen/efpga_gen.py --fabric "$OUT")
"${gen[@]}" "${HARDEN[@]}" --out "$TILES"
"${gen[@]}" --stitch "$TILES" --out "$FABRIC_RUN"
nix develop "$REPO#fabric" --option warn-dirty false --command python3 util/mosaic_gen/efpga_gen.py \
  --delays "$FABRIC_RUN" --out "$RUN/delays$SUFFIX"

echo "### [3/4] static timing of the macro and of the designs ..."
if [ "$PRESET" = small ]; then
  same_edge=$(EFPGA_STA_DIV=1 flow/librelane/scripts/efpga_sta.sh "$FABRIC_RUN" bus_regs) || true
  grep -E '^STA DESIGN FAIL design=bus_regs .* hold_ns=-' <<< "$same_edge" \
    || { echo "TB FAIL reason=hold_on_the_fabrics_own_edge_not_seen"; exit 1; }
  STA_DESIGNS=(counter8_en bus_regs task_count)
else
  STA_DESIGNS=(task_count shell_regs)
fi
flow/librelane/scripts/efpga_sta.sh "$FABRIC_RUN" "${STA_DESIGNS[@]}"

echo "### [4/4] the wiring and the benches on the netlist ..."
log="$RUN/wiring$SUFFIX.log"
env -u PDK_ROOT -u PDK nix develop "$REPO#efpga" --option warn-dirty false \
  --command python3 tb/efpga/check_wiring.py "$FABRIC_RUN" "$OUT" | tee "$log" || true
grep -q "^WIRING PASS " "$log" || { echo "TB FAIL reason=wiring_of_the_netlist, log $log"; exit 1; }
BENCHES=(wiring)
if [ "$PRESET" = small ]; then
  for bench in run run_wrapper; do
    EFPGA_NETLIST="$FABRIC_RUN" tb/efpga/$bench.sh | tee "$RUN/$bench.log" | grep -E '^(###|WRONG|TB )' || true
    grep -q "^TB PASS .*netlist=fabric " "$RUN/$bench.log" \
      || { echo "TB FAIL reason=${bench}_on_the_netlist, log $RUN/$bench.log"; exit 1; }
    BENCHES+=("$bench")
  done
else
  for nl in "$TILES"/macro/*/final_views/nl/*.nl.v; do
    cmp -s "$nl" "$RUN/tiles/macro/${nl#"$TILES"/macro/}" \
      || { echo "TB FAIL reason=tile_netlist_not_smalls: $nl (small's benches simulate only theirs)"; exit 1; }
  done
  BENCHES+=(tiles_as_small)
fi
benches="${BENCHES[*]}"
echo "TB PASS netlist=$PRESET tiles=$((${#HARDEN[@]} / 2)) sta=9_corners designs=${#STA_DESIGNS[@]} benches=${benches// /,}"
