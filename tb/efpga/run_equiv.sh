#!/bin/bash
# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
#
# tb/efpga/run_equiv.sh — designs bound by the shell, each proved equal to
# itself on the fabric: the formal counterpart of run_diff.sh, which compares
# them for 2000 cycles of three random seeds.
#
#   1. Generate the fabric preset and compile the designs for it, as run_diff.sh.
#   2. For each design, tb/efpga/equiv_top.sv holds its RTL and the fabric core,
#      bound to the shell's inputs as tb_efpga_diff.sv binds them. Yosys writes
#      the configuration latches from the design's stream (equiv_load.py, then
#      sim), ties the frame ports to 0, folds the latches into constants,
#      starts every flip-flop at 0 and writes the miter as AIGER.
#   3. ABC proves that no output the design has ever differs, for every input
#      in every cycle: pdr (an invariant) and dprove (the flip-flops of the
#      two matched) must both say so.
#   4. The negative control of each design: the fabric loaded with the next
#      design's stream, or with none when there is one design, must give a
#      counterexample.
#
# It runs in `nix develop .#efpga` (entered here, with PDK_ROOT and PDK unset)
# and refuses another Yosys than the pinned 0.62. EFPGA_PRESET=<small | medium |
# the path of a fabric.csv> picks the fabric (small; efpga_preset in
# tb/efpga/common.sh); the hardened fabric's netlist is run_diff.sh's.
# EQUIV_TIMEOUT (600) bounds each engine, in seconds: past it, no verdict.
#
# Pass criterion: "TB PASS equiv=" on stdout, printed once, after every proof
# and every control gave the expected result. Usage:
#   tb/efpga/run_equiv.sh [design.v ...]   (the examples of tb/efpga/ without one)
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
if ! command -v FABulous >/dev/null; then
  exec env -u PDK_ROOT -u PDK nix develop "$REPO#efpga" --option warn-dirty false \
    --command bash "$0" "$@"
fi
[ $# -gt 0 ] || set -- "$HERE"/{shell_regs,task_count,long_chain,pad_dir,alu_regs,task_fsm,irq_job}.v
DESIGNS=()
for design; do DESIGNS+=("$(realpath -e "$design")"); done  # before the cd below
[[ "${EFPGA_PRESET:-}" != *.csv ]] || EFPGA_PRESET=$(realpath -e "$EFPGA_PRESET")

cd "$REPO"
source "$REPO/tb/efpga/common.sh"
case "$(yosys -V)" in
  "Yosys 0.62 "*) ;;
  *) echo "TB FAIL reason=yosys_not_the_pinned_0.62: $(command -v yosys)"; exit 1 ;;
esac
efpga_preset
EQUIV="$REPO/build/efpga_equiv"
OBJ="$EQUIV/obj"
OUT="$EQUIV/fabric_$PRESET"
BIT="$EQUIV/designs/bitstream"
NAMES=()
for design in "${DESIGNS[@]}"; do NAMES+=("$(basename "${design%.*}")"); done

rm -rf "$OBJ"
mkdir -p "$OBJ"

echo "### [1/3] generating the fabric $PRESET and compiling ${NAMES[*]} for it ..."
efpga_gen --preset "$CSV" --out "$OUT" > "$OBJ/fabric.log" 2>&1 \
  || { tail -n 15 "$OBJ/fabric.log"; echo "TB FAIL reason=fabric, see $OBJ/fabric.log"; exit 1; }
efpga_defs
gen=(--fabric "$OUT" --out "$EQUIV/designs")
for design in "${DESIGNS[@]}"; do gen+=(--shell "$design"); done
efpga_gen "${gen[@]}" > "$OBJ/compile.log" 2>&1 \
  || { sed -n '/^ERROR: /,$p' "$OBJ/compile.log" | head -n 20; echo "TB FAIL reason=compilation, see $OBJ/compile.log"; exit 1; }
sed -n 's/^efpga_gen: \(.* logic cells.*\)$/  \1/p' "$OBJ/compile.log"
PADS=$(python3 -c 'import json, sys; print(2 * json.load(open(sys.argv[1]))["geometry"]["rows"])' "$OUT/manifest.json")

# The Yosys script of one miter: <its directory> <design.v> <load.vcd> <out.aig>.
# memory_map makes flip-flops of a design's memory and of the RegFiles of a
# custom fabric (AIGER has no memories); like every flip-flop, they start at 0.
miter() {
  cat <<EOF
read_verilog -sv $DEFS -I$OUT -I$1 -I$HERE $(tr '\n' ' ' < "$OUT/fabric.f") $HERE/fabulous_luts.v $REPO/hw/efpga/efpga_muladd.v $2 $HERE/equiv_top.sv
hierarchy -check -top equiv_top
proc
flatten
hierarchy -top equiv_top
opt_clean
sim -r $3 -scope equiv_top -w
cd equiv_top
delete -port w:FrameData w:FrameSelect
connect -set FrameData 0
connect -set FrameSelect 0
cd ..
opt -full
select -assert-none t:\$dlatch t:\$adlatch t:\$dlatchsr t:\$_DLATCH_* t:\$_DLATCHSR_*
memory_map
setattr -unset init w:*
setundef -zero -init
async2sync
opt -full
dffunmap
techmap
opt -fast -nodffe -nosdff
aigmap
write_aiger -zinit $4
EOF
}

# One miter through ABC; sets VERDICT to proved, cex_<frame>, unknown or
# yosys_failed, and SEE to the file that says why.
prove() {  # <case directory> <load.vcd> <design.v>
  miter "$1" "$3" "$2" "$1/$(basename "$2" .vcd).aig" > "$1/$(basename "$2" .vcd).ys"
  yosys -q -l "$1/$(basename "$2" .vcd).log" -s "$1/$(basename "$2" .vcd).ys" > /dev/null 2>&1 \
    || { VERDICT=yosys_failed SEE="$1/$(basename "$2" .vcd).log"; return; }
  local aig="$1/$(basename "$2" .vcd).aig" out
  SEE="$1/$(basename "$2" .vcd).abc"
  out=$(timeout "${EQUIV_TIMEOUT:-600}" yosys-abc -c "read_aiger $aig; strash; pdr" 2>&1
        timeout "${EQUIV_TIMEOUT:-600}" yosys-abc -c "read_aiger $aig; strash; dprove" 2>&1) || true
  printf '%s\n' "$out" > "$1/$(basename "$2" .vcd).abc"
  if grep -q '^Property proved' <<< "$out" && grep -q '^Networks are equivalent' <<< "$out"; then
    VERDICT=proved
  elif grep -q 'was asserted in frame' <<< "$out"; then
    VERDICT="cex_$(sed -n 's/.*was asserted in frame \([0-9]*\).*/\1/p' <<< "$out" | head -n 1)"
  else
    VERDICT=unknown
  fi
}

echo "### [2/3] proving each design equal to its RTL on the fabric ..."
FAILED=0 PROOFS=0 CONTROLS=0
n=${#NAMES[@]}
for i in "${!NAMES[@]}"; do
  name=${NAMES[$i]} dir="$OBJ/${NAMES[$i]}"
  mkdir -p "$dir"
  python3 "$HERE/diff_designs.py" "$PADS" "$BIT" "$dir/diff_designs.vh" "$name"
  python3 "$HERE/equiv_load.py" "$OUT/manifest.json" "$BIT/$name.hex" "$dir/own.vcd" equiv_top > /dev/null
  prove "$dir" "$dir/own.vcd" "${DESIGNS[$i]}"
  PROOFS=$((PROOFS + 1))
  if [ "$VERDICT" = proved ]; then
    echo "  $name: proved, every input in every cycle (pdr, dprove)"
  else
    echo "WRONG ${name}: $VERDICT, see $SEE"
    FAILED=$((FAILED + 1))
  fi
  if [ "$n" -gt 1 ]; then
    other=${NAMES[$(((i + 1) % n))]} stream="$BIT/${NAMES[$(((i + 1) % n))]}.hex"
    with="with ${other}'s stream"
  else
    other=no_bitstream stream=- with="with no stream"
  fi
  python3 "$HERE/equiv_load.py" "$OUT/manifest.json" "$stream" "$dir/control.vcd" equiv_top > /dev/null
  prove "$dir" "$dir/control.vcd" "${DESIGNS[$i]}"
  CONTROLS=$((CONTROLS + 1))
  case "$VERDICT" in
    cex_*) echo "    $with: a counterexample in cycle ${VERDICT#cex_}, as it must" ;;
    *) echo "WRONG ${name}_with_${other}: $VERDICT where a counterexample must be, see $SEE"
       FAILED=$((FAILED + 1)) ;;
  esac
done

echo "### [3/3] verdict"
[ $FAILED -eq 0 ] || { echo "TB FAIL reason=$FAILED of $((PROOFS + CONTROLS)) did not give the expected result"; exit 1; }
DONE="${NAMES[*]}"
echo "TB PASS equiv=$PRESET designs=${DONE// /,} proofs=$PROOFS controls=$CONTROLS"
