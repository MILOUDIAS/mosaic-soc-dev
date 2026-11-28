#!/bin/bash
# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
#
# flow/librelane/scripts/efpga_harden.sh — a SoC holding the eFPGA macro, from its
# configuration to a verdict, in the four commands docs/efpga.md describes:
#
#   1. efpga_block.sh hardens the SoC around the macro, as a block or, with
#      EFPGA_CHIP=<slot>, as a chip in its pad ring;
#   2. the bench designs are compiled for the macro's fabric;
#   3. efpga_block_sta.sh times each of them on that layout, at nine corners;
#   4. tb/efpga/run_soc_block.sh runs the layout's netlist.
#
# efpga_block.sh hardens the SoC's RTL bundle for the current sources but does not
# make one, so it is generated here first when there is none (or pinned with
# MOSAIC_MANIFEST). Pass criterion: the bench's "TB PASS block=" line. Usage, inside
# `nix develop .#sim`, or through `./mosaic efpga harden`:
#   flow/librelane/scripts/efpga_harden.sh <the --out of efpga_gen.py --stitch> <tag> <SoC configuration>
set -euo pipefail
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
usage="usage: efpga_harden.sh <stitched macro> <tag> <SoC configuration>"
MACRO="$(cd "${1:?$usage}" && pwd)"
TAG="${2:?$usage}"
SOC="$(realpath -e "${3:?$usage}")"
cd "$REPO"
VIEWS="flow/librelane/experimental/final_$TAG"
# `locate` prints where the bundle of these sources would be, whether or not it is.
MANIFEST="$(.venv/bin/python util/mosaic_gen/build_manifest.py locate --config "$SOC" \
    --base-config configs/general.hjson --pads-cfg configs/pad_cfg.py --repo-root "$REPO")"
if [ -z "${MOSAIC_MANIFEST:-}" ] && [ ! -f "$MANIFEST" ]; then
  echo "### no bundle of $(basename "$SOC") for the current sources: make mosaic-gen ..."
  mkdir -p build
  make mosaic-gen MOSAIC_CFG="$SOC" > "build/efpga_harden_$TAG.mosaic-gen.log" 2>&1 \
    || { tail -n 20 "build/efpga_harden_$TAG.mosaic-gen.log"; echo "HARDEN FAIL reason=no_bundle"; exit 1; }
fi
flow/librelane/scripts/efpga_block.sh "$MACRO" "$TAG" "$SOC"
# The bench designs are compiled for the fabric the macro was stitched from.
FABRIC="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["fabric"]["path"])' "$MACRO/manifest.json")"
nix develop .#efpga --option warn-dirty false --command python3 util/mosaic_gen/efpga_gen.py \
  --fabric "$FABRIC" --out build/efpga_soc_designs --shell tb/efpga/shell_regs.v
flow/librelane/scripts/efpga_block_sta.sh "$MACRO" "$VIEWS" counter8_en bus_regs task_count \
  build/efpga_soc_designs/shell_regs
tb/efpga/run_soc_block.sh "$MACRO" "$SOC" "$VIEWS"
