#!/bin/bash
# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
#
# tb/efpga/run_diff.sh — designs bound by the shell, each against itself on the
# fabric (tb/efpga/tb_efpga_diff.sv): no test of their own is needed.
#
#   1. Generate the fabric preset (efpga_gen in tb/efpga/common.sh).
#   2. Compile the designs for it (efpga_gen.py --fabric --shell).
#   3. Build tb_efpga_diff.sv with every design as a reference, in Icarus and
#      in the pinned Verilator.
#   4. Each design, in Verilator at each seed and in Icarus at the first: its
#      fabric and its RTL must agree in every cycle on every output it has,
#      and some output must change. Two negative controls per design must each fail as expected:
#      no bitstream, and the next design's bitstream against this reference.
#
# EFPGA_PRESET=<small | medium | the path of a fabric.csv> picks the fabric
# (small; efpga_preset in tb/efpga/common.sh). With
# EFPGA_NETLIST=<the --out of efpga_gen.py --stitch>, the fabric is the
# hardened one, in Verilator only (efpga_fabric in tb/efpga/common.sh), which
# needs the preset it was stitched from. DIFF_SEEDS (1 2 3, or 1 on a netlist)
# and DIFF_CYCLES (2000) set the stimulus.
#
# Pass criterion: "TB PASS diff=" on stdout, printed once, after every run gave
# the expected result. Usage, inside `nix develop .#sim`:
#   tb/efpga/run_diff.sh [design.v ...]   (the examples of tb/efpga/ without one)
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
[ $# -gt 0 ] || set -- "$HERE"/{shell_regs,task_count,long_chain,pad_dir,alu_regs,task_fsm,irq_job}.v
DESIGNS=()
for design; do DESIGNS+=("$(realpath -e "$design")"); done  # before the cd below
[[ "${EFPGA_PRESET:-}" != *.csv ]] || EFPGA_PRESET=$(realpath -e "$EFPGA_PRESET")

cd "$REPO"
source "$REPO/tb/tools.sh"
mosaic_need_verilator
source "$REPO/tb/efpga/common.sh"
efpga_preset
[ -z "${EFPGA_NETLIST:-}" ] || [[ "$CSV" == configs/efpga/* ]] \
  || { echo "TB FAIL reason=a_custom_fabric_has_no_netlist"; exit 1; }
DIFF="$REPO/build/efpga_diff"
OBJ="$DIFF/obj"
NAMES=()
for design in "${DESIGNS[@]}"; do NAMES+=("$(basename "${design%.*}")"); done

rm -rf "$OBJ"
mkdir -p "$OBJ"

echo "### [1/4] generating the fabric $PRESET ..."
# A netlist is of the fabric it was stitched from, build/efpga/<preset> with
# the designs of efpga_generate_for_macro (efpga_fabric checks it, and refuses a
# macro of another preset); the RTL needs the preset alone.
if [ -n "${EFPGA_NETLIST:-}" ]; then
  efpga_generate_for_macro "$PRESET" > "$OBJ/fabric.log" 2>&1
else
  OUT="$DIFF/fabric_$PRESET"
  efpga_gen --preset "$CSV" --out "$OUT" > "$OBJ/fabric.log" 2>&1 && efpga_defs
fi || { tail -n 15 "$OBJ/fabric.log"; echo "TB FAIL reason=fabric, see $OBJ/fabric.log"; exit 1; }
# A run's time limit, past which run_case takes it for a fabric that
# oscillates in zero time: long_chain on medium needs 150 s in Verilator, each
# change of wdata settling through 24 LUTs (2026-11-28). A netlist's is
# efpga_fabric's.
RUN_TIMEOUT=600
efpga_fabric

echo "### [2/4] compiling ${NAMES[*]} for it ..."
gen=(--fabric "$OUT" --out "$DIFF/designs")
for design in "${DESIGNS[@]}"; do gen+=(--shell "$design"); done
efpga_gen "${gen[@]}" > "$OBJ/compile.log" 2>&1 \
  || { sed -n '/^ERROR: /,$p' "$OBJ/compile.log" | head -n 20; echo "TB FAIL reason=compilation, see $OBJ/compile.log"; exit 1; }
sed -n 's/^efpga_gen: \(.* logic cells.*\)$/  \1/p' "$OBJ/compile.log"
PADS=$(python3 -c 'import json, sys; print(2 * json.load(open(sys.argv[1]))["geometry"]["rows"])' "$OUT/manifest.json")
python3 "$HERE/diff_designs.py" "$PADS" "$DIFF/designs/bitstream" "$OBJ/diff_designs.vh" "${NAMES[@]}"
SRC="$FABRIC ${DESIGNS[*]} $HERE/tb_efpga_diff.sv"

echo "### [3/4] building the bench ($DEFS) ..."
# shellcheck disable=SC2086
if [ "$SIMS" != verilator ]; then
  iverilog -g2012 -s tb_efpga_diff $DEFS -I "$OUT" -I "$HERE" -I "$OBJ" -l "$HERE/fabulous_luts.v" -l "$REPO/hw/efpga/efpga_muladd.v" \
    -o "$OBJ/tb.vvp" $SRC
fi
# shellcheck disable=SC2086
verilator --binary -j "${VJOBS:-0}" --timing --timescale 1ns/1ps \
  --top-module tb_efpga_diff --Mdir "$OBJ/verilator" -o Vtb_efpga_diff $DEFS \
  -I"$OUT" -I"$HERE" -I"$OBJ" -v "$HERE/fabulous_luts.v" -v "$REPO/hw/efpga/efpga_muladd.v" \
  -Wno-fatal -Wno-UNOPTFLAT -Wno-TIMESCALEMOD -MAKEFLAGS OPT_FAST=-O0 -CFLAGS -Wno-cpp $SRC \
  > "$OBJ/verilator.log" 2>&1 || { tail -n 20 "$OBJ/verilator.log"; echo "TB FAIL reason=build"; exit 1; }

if [ -n "${EFPGA_NETLIST:-}" ]; then SEEDS="${DIFF_SEEDS:-1}"; else SEEDS="${DIFF_SEEDS:-1 2 3}"; fi
CYCLES="${DIFF_CYCLES:-2000}"
echo "### [4/4] running, seeds $SEEDS, $CYCLES cycles ..."
RUNS=0
n=${#NAMES[@]}
for sim in $SIMS; do
  case $sim in
    icarus) RUN=(vvp -n "$OBJ/tb.vvp") ;;
    verilator) RUN=("$OBJ/verilator/Vtb_efpga_diff") ;;
  esac
  for i in "${!NAMES[@]}"; do
    name=${NAMES[$i]} bit="$DIFF/designs/bitstream/${NAMES[$i]}.hex"
    # Icarus is there for its start at x, which one seed covers; at 17 s a run
    # against Verilator's 3 (2026-11-28), the other seeds run in Verilator only.
    seeds=$SEEDS
    [ "$sim" = verilator ] || seeds=${SEEDS%% *}
    for seed in $seeds; do
      run_case "$sim" "${name}_seed$seed" pass "${RUN[@]}" "+design=$i" "+seed=$seed" \
        "+cycles=$CYCLES" "+stream=$bit"
      RUNS=$((RUNS + 1))
    done
    run_case "$sim" "${name}_no_bitstream" output_mismatch "${RUN[@]}" "+design=$i" +no_bitstream
    RUNS=$((RUNS + 1))
    if [ "$n" -gt 1 ]; then
      other=${NAMES[$(((i + 1) % n))]}
      run_case "$sim" "${name}_with_${other}" output_mismatch "${RUN[@]}" "+design=$i" \
        "+stream=$DIFF/designs/bitstream/$other.hex"
      RUNS=$((RUNS + 1))
    fi
  done
done
for sim in $SIMS; do
  for name in "${NAMES[@]}"; do
    sed -n "s/^TB PASS design=[0-9]* /       $sim $name: /p" "$OBJ/${sim}_${name}_seed${SEEDS%% *}.log"
  done
done
[ $FAILED -eq 0 ] || { echo "TB FAIL reason=a_run_did_not_give_the_expected_result"; exit 1; }
DONE="${NAMES[*]}"
echo "TB PASS diff=$PRESET ${EFPGA_NETLIST:+netlist=$(basename "$EFPGA_NETLIST") }designs=${DONE// /,} simulators=${SIMS// /,} runs=$RUNS"
