#!/bin/bash
# Build + run the iDMA cocotb tests (cocotb + Verilator), both levels:
#   per-block : iDMA + dual-port memory          (TOPLEVEL=idma_tb_top)
#   SoC-level : iDMA + shared, arbitrated memory  (TOPLEVEL=idma_soc_tb_top)
# The iDMA is static RTL; its two packages are generated: mosaic_soc_pkg from
# configs/mosaic_sim.yaml (4 channels, 2 master ports: the tests use both) and
# dma_reg_pkg by regtool from that bundle's dma.hjson, into build/idma_cocotb.
# Requires cocotb + verilator.
# Usage: tb/idma/cocotb/run.sh

set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../../.." && pwd)"
source "$HERE/../../tools.sh"
mosaic_need_verilator
PY="${PYTHON:-python3}"
CFG=configs/mosaic_sim.yaml
REG="$REPO/build/idma_cocotb"

echo "### generating the packages ($CFG) ..."
cd "$REPO"
$PY util/mosaic_gen/mcu_gen.py --mosaic_config "$CFG" \
    --base_config configs/general.hjson --pads_cfg configs/pad_cfg.py \
    --outtpl "$(mosaic_templates)" --externaltpl "" >/dev/null || { echo "RTL gen failed"; exit 1; }
MANIFEST=$($PY util/mosaic_gen/build_manifest.py locate --config "$CFG" \
    --base-config configs/general.hjson --pads-cfg configs/pad_cfg.py \
    --repo-root "$REPO") || exit 1
GENERATED_ROOT=$($PY -c \
    'import json,sys; print(json.load(open(sys.argv[1]))["generated_root"])' "$MANIFEST") || exit 1
mkdir -p "$REG"
$PY hw/vendor/pulp_platform/register_interface/vendor/lowrisc_opentitan/util/regtool.py \
    -r -t "$REG" "$GENERATED_ROOT/hw/vendor/xheep/dma/data/dma.hjson" || { echo "regtool failed"; exit 1; }
cd "$HERE"

rc=0
for top in idma_tb_top idma_soc_tb_top; do
  echo "### ===== iDMA cocotb: TOPLEVEL=$top ====="
  if [[ "$top" == "idma_tb_top" ]]; then
    build_dir="sim_build_block"
  else
    build_dir="sim_build_soc"
  fi
  make SIM=verilator TOPLEVEL="$top" SIM_BUILD="$build_dir" \
    MOSAIC_GENERATED_ROOT="$GENERATED_ROOT" DMA_REG="$REG" || rc=1
done
exit $rc
