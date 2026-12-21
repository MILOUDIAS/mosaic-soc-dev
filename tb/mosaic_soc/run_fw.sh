#!/bin/bash
# MOSAIC full-SoC PRODUCTION-FIRMWARE simulation (Verilator).
#
# Builds the COMPLETE PoC SoC from the default config (mosaic.yaml: 1 cv32e20
# TITAN + 2 fazyrv ATLAS + 4 serv NANO + TDU + system_bus + peripherals +
# debug) and runs the deployable SPI-flash image (sw/firmware -> mosaic_fw.hex):
#   - The immutable boot ROM enables the memory-mapped SPI window and jumps to
#     the TITAN XIP image. TITAN validates the topology-bound deployment table,
#     copies and CRC32-checks every worker image into its SRAM boot slot, then
#     configures the TDU
#     (DYNAMIC mode, CPI estimates), queues all 6 task descriptors in the TDU
#     FIFO, then arms the wake mask and releases every worker with one
#     WAKE_REQ pulse (push-all-then-wake: a woken worker reaches TASK_POP in
#     a few instructions, so descriptors must be queued first).
#   - Each worker (atlas_worker.S / nano_worker.S) pops a UNIQUE descriptor
#     from TDU TASK_POP (hardware-atomic dequeue), runs its workload (MAC /
#     CRC loop), stores its result at 0x3100+slot*4 and its sentinel at
#     0x3000+slot*4 — slot = the popped descriptor's core_hint, so completion
#     reporting is correct no matter which worker pops which task.
#   - TITAN polls the 6 sentinel slots and signals soc_ctrl exit 0.
# So "EXIT SUCCESS" proves the full production stack: C runtime + TDU driver +
# task dispatch + 6 heterogeneous workers + completion protocol, in the real SoC.
#
# Needs: Verilator + a RISC-V GCC (rv32i, ld-linked, no multilib).
# Usage: tb/mosaic_soc/run_fw.sh   (MOSAIC_CFG / RISCV_TC override)
#
# EFPGA_DESIGN=<design>.v, on a configuration with soc.efpga: the user design
# for its eFPGA, a module named after its file whose ports are those of the
# shell (docs/efpga.md). It is compiled for the SoC's fabric
# (util/mosaic_gen/efpga_gen.py --shell, in `nix develop .#efpga`, entered
# here) and packed into the flash image, and TITAN loads it at cold boot
# before it wakes the workers: EXIT SUCCESS then also means the design was
# configured. A design the loader refuses ends the run with its STATUS.
# EFPGA_MACRO=<the --out of efpga_gen.py --stitch>, with EFPGA_DESIGN: the
# SoC's fabric hardened, on which the design is timed before anything runs, and
# refused if it fails; EFPGA_VIEWS=<the SoC's final views>, its layout with that
# macro, for the wrapper's side of the window (mosaic_efpga_design in tb/tools.sh).
# Without EFPGA_MACRO the result line says that the design was not timed.
# EFPGA_TEST=<test>.c, with EFPGA_DESIGN: the user's check of that design, a C
# function `uint32_t efpga_test(void)` that TITAN calls once the workers ran
# (sw/firmware/Makefile). 0 passes; any other value ends the run with
# 0x40000000 | that value.
# EFPGA_MORE="<design>.v ...", with EFPGA_TEST: more designs, compiled for the
# same fabric but not loaded at boot; the check loads them. Their streams, and
# those of EFPGA_DESIGN, are arrays of TITAN's image, which runs from flash:
# efpga_designs.h (sw/firmware/Makefile). They are not timed, so EFPGA_MACRO
# refuses them.
# Several fabrics (a soc.efpga list): EFPGA_DESIGN="<design>.v ..." has a
# design per fabric, in order, - for a fabric left empty; <design>.v@K in
# EFPGA_MORE is for fabric K (0 without @); EFPGA_MACRO, EFPGA_DIV and
# EFPGA_DELAYS are refused (mosaic_efpga_designs in tb/tools.sh).
# WARM_REBOOTS=<n>: reset the SoC after each of the first n successful boots
# (tb/tb_top.sv +warm_reboots), with the flash and an eFPGA's latches kept.
# VJOBS=<n>: compile jobs of the Verilator model; 0, the default, is one per core.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
for var in EFPGA_MACRO EFPGA_VIEWS; do  # relative to the caller
  [ -z "${!var:-}" ] || { path="$(realpath -e "${!var}")" || { echo "$var: no such file"; exit 1; }; declare "$var=$path"; }
done
designs=
for d in ${EFPGA_DESIGN:-}; do  # one per fabric, - for none
  [ "$d" = - ] && { designs+=" -"; continue; }
  designs+=" $(realpath -e "$d")" || { echo "EFPGA_DESIGN: $d: no such file"; exit 1; }
done
EFPGA_DESIGN="${designs# }"
if [ -n "${EFPGA_TEST:-}" ]; then
  [ -n "$EFPGA_DESIGN" ] || { echo "EFPGA_TEST checks the design of EFPGA_DESIGN"; exit 1; }
  EFPGA_TEST="$(realpath -e "$EFPGA_TEST")" || { echo "EFPGA_TEST: no such file"; exit 1; }
fi
EFPGA_TEST="${EFPGA_TEST:-}"
if [ -n "${EFPGA_MORE:-}" ]; then
  [ -n "$EFPGA_TEST" ] || { echo "EFPGA_MORE: designs for the check of EFPGA_TEST to load"; exit 1; }
  [ -z "${EFPGA_MACRO:-}" ] || { echo "EFPGA_MORE: EFPGA_MACRO times only EFPGA_DESIGN"; exit 1; }
  more=
  for f in $EFPGA_MORE; do  # <design>@<fabric> from here on
    k=0; [ "$f" = "${f%@*}" ] || { k="${f##*@}"; f="${f%@*}"; }
    more+=" $(realpath -e "$f")@$k" || { echo "EFPGA_MORE: $f: no such file"; exit 1; }
  done
  EFPGA_MORE="${more# }"
  twice="$({ k=0; for f in $EFPGA_DESIGN; do [ "$f" = - ] || echo "$(basename "${f%.*}")@$k"; k=$((k + 1)); done
             for f in $EFPGA_MORE; do echo "$(basename "${f%@*}" | sed 's/\.[^.]*$//')@${f##*@}"; done; } | sort | uniq -d)"
  [ -z "$twice" ] || { echo "EFPGA_MORE: two designs named ${twice%@0} for one fabric"; exit 1; }
fi
EFPGA_MORE="${EFPGA_MORE:-}"
WARM_REBOOTS="${WARM_REBOOTS:-0}"
cd "$REPO"
source "$REPO/tb/tools.sh"
mosaic_need_riscv_tc
mosaic_need_verilator
MOSAIC_CFG="${MOSAIC_CFG:-mosaic.yaml}"
OBJ="$HERE/obj_dir_fw"
PY="$REPO/.venv/bin/python"
[ -x "$PY" ] || PY=python3

echo "### [1/4] generating RTL ($MOSAIC_CFG) ..."
TPLS=$(mosaic_templates)
"$PY" util/mosaic_gen/mcu_gen.py --mosaic_config "$MOSAIC_CFG" --base_config configs/general.hjson \
    --pads_cfg configs/pad_cfg.py --output-root build/mosaic --outtpl "$TPLS" --externaltpl "" \
    > "$HERE/mcu-gen.log" 2>&1 || { echo "RTL gen failed — see $HERE/mcu-gen.log"; exit 1; }
MANIFEST="$("$PY" util/mosaic_gen/build_manifest.py locate --config "$MOSAIC_CFG" \
    --base-config configs/general.hjson --pads-cfg configs/pad_cfg.py --repo-root "$REPO")" || exit 1
MOSAIC_GENERATED_ROOT="$("$PY" -c \
    'import json,sys; print(json.load(open(sys.argv[1]))["generated_root"])' \
    "$MANIFEST")" || exit 1
[ -f "$MOSAIC_GENERATED_ROOT/sw/make/mosaic_isa.mk" ] \
    || { echo "generated software contract missing"; exit 1; }
"$PY" util/mosaic_gen/software_gen.py \
    --validate-production-demo "$MOSAIC_GENERATED_ROOT/sw/boot_images.json" \
    --isa-makefile "$MOSAIC_GENERATED_ROOT/sw/make/mosaic_isa.mk" \
    || exit 1
# FuseSoC setup regenerates the config-dependent regtool outputs (power
# manager banks etc.) — skipping it leaves stale per-bank RTL behind.
echo "###       running FuseSoC setup (register generators + filelist) ..."
RISCV_XHEEP="${RISCV_XHEEP:-$(dirname "$(dirname "$TC")")}" \
COMPILER_PREFIX="${COMPILER_PREFIX:-$(basename "$TC" | sed 's/elf$//')}" \
    scripts/fusesoc-setup.sh --manifest "$MANIFEST" > "$HERE/fusesoc-setup.log" 2>&1 \
    || { echo "FuseSoC setup failed — see $HERE/fusesoc-setup.log"; exit 1; }
BUILD_ROOT="$(sed -n 's/^FUSESOC_BUILD_ROOT=//p' "$HERE/fusesoc-setup.log" | tail -1)"
[ -n "$BUILD_ROOT" ] && [ -d "$BUILD_ROOT" ] || { echo "FuseSoC build root missing"; exit 1; }

EFPGA_STREAM= MORE_STREAMS= IN_EFPGA=
if [ -n "$EFPGA_DESIGN" ]; then
  mosaic_efpga_design "$MOSAIC_GENERATED_ROOT" "$HERE/efpga-design.log" || exit 1
  if [ -d "$MOSAIC_GENERATED_ROOT/efpga_0" ]; then  # several fabrics
    k=0
    for d in $EFPGA_DESIGN; do
      [ "$d" = - ] && EFPGA_STREAM+=" -" \
          || EFPGA_STREAM+=" $MOSAIC_GENERATED_ROOT/efpga_design_$k/bitstream/$(basename "${d%.*}").hex"
      k=$((k + 1))
    done
    EFPGA_STREAM="${EFPGA_STREAM# }"
    for f in $EFPGA_MORE; do
      k="${f##*@}" f="${f%@*}"
      MORE_STREAMS+=" $MOSAIC_GENERATED_ROOT/efpga_design_$k/bitstream/$(basename "${f%.*}").hex@$k"
    done
    IN_EFPGA=" with $(k=0; for d in $EFPGA_DESIGN; do [ "$d" = - ] || echo "$(basename "$d") in eFPGA $k"; k=$((k + 1)); done | awk 'NR > 1 { printf " and " } { printf "%s", $0 }')"
  else
    EFPGA_STREAM="$MOSAIC_GENERATED_ROOT/efpga_design/bitstream/$(basename "${EFPGA_DESIGN%.*}").hex"
    for f in $EFPGA_MORE; do
      f="${f%@*}"
      MORE_STREAMS+=" $MOSAIC_GENERATED_ROOT/efpga_design/bitstream/$(basename "${f%.*}").hex"
    done
    IN_EFPGA=" with $(basename "$EFPGA_DESIGN") in its eFPGA"
  fi
fi

echo "### [2/4] building the production firmware (sw/firmware, rv32i) ..."
make -C sw/firmware clean >/dev/null
make -C sw/firmware RISCV_TC="$TC" EFPGA_STREAM="$EFPGA_STREAM" EFPGA_MORE="$(echo $MORE_STREAMS)" EFPGA_TEST="$EFPGA_TEST" EFPGA_DIV="${EFPGA_DIV:-}" \
    MOSAIC_GENERATED_ROOT="$MOSAIC_GENERATED_ROOT" > "$HERE/fw-build.log" 2>&1 \
    || { echo "firmware build failed — see $HERE/fw-build.log"; exit 1; }
echo "    flash image: sw/firmware/build/mosaic_fw.hex"
echo "    deployment:  sw/firmware/build/mosaic_flash.json"

echo "### [3/4] building the full-SoC Verilator model (this takes a few minutes) ..."
rm -rf "$OBJ"
"$PY" "$HERE/gen_filelist.py" "$REPO" --manifest "$MANIFEST" --build-root "$BUILD_ROOT" \
    > "$HERE/soc.f" || { echo "filelist gen failed"; exit 1; }
verilator --binary -j "${VJOBS:-0}" --top-module tb_top \
    --Mdir "$OBJ" -o Vtb_top --timescale 1ns/1ps --x-initial-edge \
    -GUSE_EXTERNAL_DEVICE_EXAMPLE=1 -GJTAG_DPI=0 \
    -f "$HERE/soc.f" > "$HERE/build-fw.log" 2>&1
[ -x "$OBJ/Vtb_top" ] || { echo "### BUILD FAILED (no Vtb_top) — see $HERE/build-fw.log"; grep -iE "%Error|error:|undefined" "$HERE/build-fw.log" | head; exit 1; }

echo "### [4/4] running the simulation (production firmware) ..."
# SPI XIP makes TITAN fetches deliberately slow; worker loading plus the serv
# CRC loops remain bounded by the 20M-cycle cold-boot watchdog.
# This is a real cold boot: the testbench initializes only the external flash
# model. boot_sel=1 prevents tb_loadHEX from touching SRAM; execute_from_flash=1
# selects the same SPI-memory-mapped path used by silicon straps.
"$OBJ/Vtb_top" +firmware="$REPO/sw/firmware/build/mosaic_fw.hex" +boot_sel=1 \
    +execute_from_flash=1 +warm_reboots="$WARM_REBOOTS" \
    +maxcycles=20000000 2>&1 | tee "$HERE/sim-fw.log" | tail -20
SIM_RC=${PIPESTATUS[0]}
REBOOTS=$(grep -c '^\[TESTBENCH\].*: warm reboot$' "$HERE/sim-fw.log")
echo ""
if [ "$SIM_RC" -eq 0 ] && mosaic_sim_passed "$HERE/sim-fw.log" && [ "$REBOOTS" -eq "$WARM_REBOOTS" ]; then
  echo "### RESULT: EXIT SUCCESS — production firmware ran on $MOSAIC_CFG$IN_EFPGA${EFPGA_MORE:+ and $(for f in $EFPGA_MORE; do basename "${f%@0}"; done | paste -sd' ') in flash}${EFPGA_TEST:+, checked by $(basename "$EFPGA_TEST")}, warm reboots: $REBOOTS${EFPGA_DESIGN:+ — $EFPGA_TIMING} ✓"
else
  echo "### RESULT: simulation failed or no EXIT SUCCESS (see $HERE/sim-fw.log)"
  exit 1
fi
