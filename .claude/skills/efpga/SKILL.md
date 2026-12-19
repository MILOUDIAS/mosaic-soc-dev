---
name: efpga
description: Check a Verilog design against itself on the eFPGA fabric, run it in the SoC's eFPGA, time it on a hardened layout, build the fabric's macro, or harden a SoC with it. Use for any eFPGA task instead of calling the tb/efpga, tb/mosaic_soc or flow/librelane/scripts/efpga_* scripts directly.
---

# efpga

One command for the eFPGA's jobs. It turns named options into the
scripts' `EFPGA_*` variables, refuses in seconds what would fail hours in, and
passes only on each runner's verdict line, never on an exit code.

```bash
# A design to start from, never written from nothing: <name>.v with the
# shell's ports and <name>_test.c, its check; both pass as written.
./mosaic efpga new my_design [--dir DIR]

# First, a design for the shell (docs/efpga.md, "A user's design") against its
# own RTL on the fabric: the same random stimulus, every output compared in
# every cycle, in Icarus and Verilator. No test needed. A few minutes.
./mosaic efpga check my_design.v [other.v ...]
./mosaic efpga check my_design.v --preset medium
./mosaic efpga check my_design.v --macro build/efpga_netlist/fabric   # on the macro's netlist
# medium's netlist needs more than 20 GB to build in Verilator (2026-12-06);
# its tiles are small's, and `efpga macro --preset medium` checks its wiring.
./mosaic efpga check my_design.v --preset medium --macro build/efpga_netlist/fabric_medium
# On the fabric of a configuration: its preset, or a custom fabric from its
# soc.efpga counts (luts, dsps, regfiles, pads; docs/efpga.md, "A custom
# fabric"). A custom fabric has no macro: --macro, --layout, --delays and
# `harden` refuse it. Preview the grid of a configuration's counts:
#   python3 util/mosaic_gen/efpga_fabric.py my_soc.yaml build/my_fabric.csv
./mosaic efpga check my_design.v --config configs/mosaic_efpga_custom.yaml
# Several fabrics (soc.efpga a list; docs/efpga.md, "Several fabrics"): check
# and prove take one with --fabric K; run takes one design per fabric, in
# order, - for none, and --more DESIGN@K, and refuses --macro, --delays and
# --div. With the custom fabric of mosaic_efpga_multi.yaml a run takes ~3 h.
./mosaic efpga check my_design.v --config configs/mosaic_efpga_multi.yaml --fabric 1
./mosaic efpga run a.v b.v --config configs/mosaic_efpga_multi.yaml --more c.v@1 --test my_test.c

# The same proved: equal to its RTL on the fabric for every input in every
# cycle, not for 2000 random ones (Yosys, ABC's pdr and dprove). Minutes.
./mosaic efpga prove my_design.v [other.v ...] [--preset medium | --config my_soc.yaml]

# The design loaded by the SoC's firmware from flash and simulated. Minutes.
./mosaic efpga run my_design.v --test my_design_test.c
./mosaic efpga run my_design.v --more other.v --test my_swap_test.c   # the check swaps them
./mosaic efpga run my_design.v --config configs/mosaic_block_efpga.yaml

# The same, timed first at nine corners on the hardened fabric and refused if
# it fails; --layout adds the wrapper's side measured on a SoC layout made with
# that macro (`efpga harden` writes final_<design name>).
./mosaic efpga run my_design.v --config configs/mosaic_block_efpga.yaml \
    --macro build/efpga_netlist/fabric \
    --layout flow/librelane/experimental/final_mosaic_block_efpga

# Placed and routed by the hardened fabric's pip delays at ss, with nextpnr's
# estimate of the clock between flip-flops (`efpga macro` writes the delays):
./mosaic efpga run my_design.v --delays build/efpga_netlist/delays \
    --macro build/efpga_netlist/fabric

# Physical, hours, a person runs them (MOSAIC_AGENT_TOOL=1 is refused):
./mosaic efpga macro                                   # ~4.5 h: tiles, stitch, timing, wiring, netlist benches
./mosaic efpga macro --preset medium                   # ~3.5 h: tiles, stitch, timing, wiring
./mosaic efpga harden --config configs/mosaic_block_efpga.yaml          # block
./mosaic efpga harden --config configs/mosaic_block_efpga.yaml \
    --chip flow/librelane/slots/slot_1x1_efpga.yaml                     # chip, ~14 h
# After a failure past the layout (timing, the netlist bench, a shutdown): keep
# the layout if it was made from the same inputs, time and simulate it again.
./mosaic efpga harden --config configs/mosaic_block_efpga.yaml --resume

# The checks alone:
./mosaic flow-preflight efpga --soc-config configs/mosaic_block_efpga.yaml \
    --macro build/efpga_netlist/fabric --chip
```

| job | runs | passes on |
|---|---|---|
| `check` | `tb/efpga/run_diff.sh` (flow `efpga-diff`) | `TB PASS diff=` |
| `prove` | `tb/efpga/run_equiv.sh` (flow `efpga-equiv`) | `TB PASS equiv=` |
| `run`, a SoC with SRAM | `tb/mosaic_soc/run_fw.sh` (flow `tb-soc-fw`) | `EXIT SUCCESS` |
| `run`, a SoC without SRAM (Block A) | `tb/mosaic_soc/run_generic.sh` (flow `tb-soc-generic`); no `--test` | `EXIT SUCCESS` |
| `macro` | `tb/efpga/run_netlist.sh` (flow `efpga-macro`), writes `build/efpga_netlist/fabric` and its pip delays `build/efpga_netlist/delays` | `TB PASS netlist=` |
| `harden` | `flow/librelane/scripts/efpga_harden.sh` (flow `efpga-harden`): layout, the bench designs timed on it, its netlist bench | `TB PASS block=` |

A design that `does not fit the fabric` names what it needs against what the
fabric has: make it smaller, use a larger preset (`--preset medium` for
`check`, `soc.efpga.preset` of the configuration for `run`), or raise the count
the message names in a custom fabric (`soc.efpga.luts`, `dsps`, `regfiles`).
`needs 1 MULADD and the fabric has 0` is a design with `efpga_muladd`, and
`needs 4 RegFile_32x4 and the fabric has 0` one whose memory Yosys put in
RegFiles, on a fabric without them: every preset. A `*` of operands of 8 bits or less goes to a DSP
by itself on a fabric that has them, and to logic cells on one that has not.

`prove` reporting `unknown` stopped at `EQUIV_TIMEOUT` (600 s an engine)
without a verdict. A multiplier is slow for `pdr`: `mac_regs` took 44 minutes
(2026-12-11), so prove a design with DSPs with `EQUIV_TIMEOUT=3600`.

A design `run` refuses to time (`### RESULT: refused`) fails setup or hold at
its clock division. Ask for a larger one with `--div`, up to 16, or shorten the
design's paths. `--delays` makes nextpnr place by the fabric's timing, which
shortened `bus_regs`'s paths from one cycle in three to one in two.

nextpnr's estimate (`<design> estimated at <MHz>`) covers paths between
flip-flops only, never the window's. The STA decides. `### WARNING: nextpnr's
estimate ... is faster than the STA's` means the delays missed something:
report it with both numbers, and trust the STA.

## What it refuses before running, and what each cost

| check | the run that paid for it |
|---|---|
| RAM plus swap under 10 GB for a chip, 7 GB for a block | KLayout's DRC was killed at 8.6 GB, 2 h 22 in (2026-11-09) |
| `--layout` hardened with another macro than `--macro` (recorded in its `efpga_macro.json`; a layout made before 2026-11-27 records none and only warns) | the stale pairing docs/efpga.md warned of: `final_block_efpga` holds the macro of 2026-10-31 |
| `harden` with a macro the current generator would not pass | a layout around the 2026-10-31 macro fails KLayout's antenna deck |
| a run tag that exists, without `--overwrite` or `--resume` | `efpga_block.sh` deletes `runs/<tag>` first; `chip_efpga` holds committed evidence |
| `--resume` of a layout made from other inputs (its `efpga_inputs.json` beside the final views: configuration, sources, headers, the macro's liberty and views, the flow's files), or of one that records none | a shutdown stopped the chip's netlist bench on 2026-11-25, 4 h in, after a 9-hour layout |
| `--test` on a SoC without SRAM | `run_generic.sh` checks window word 0 only |
| `--more` without `--test`, or with `--macro` | the check loads those designs, and nothing times them |
| `--delays` that are not the `--out` of `efpga_gen.py --delays`; then, in the compile, delays of another fabric's routing | delays only describe the fabric whose pips they hold |
| no GF180MCU PDK | `make -C flow/librelane clone-pdk` |

It does not refuse a missing RTL bundle: `efpga_harden.sh` generates it and
says so. The sweep's `efpga_chip` died in 3 s on 2026-11-24 for want of one.

## Failure playbook

- **`refused before running`**: the message names the fix.
- **`check` fails**: `WRONG <simulator>_<design>_seed<n>` with `output_mismatch`
  is the fabric disagreeing with the design's RTL; its log in
  `build/efpga_diff/obj/` prints the first cycles that differ, as
  `{ack,done,rdata,result,out,oe}`. `vacuous` means no output changed: the
  design does nothing the stimulus reaches. `TB FAIL reason=compilation` is the
  design itself (ports not the shell's, or more logic cells than the preset
  has: 64 in `small`, 384 in `medium`).
- **`prove` fails**: `WRONG <design>: cex_<n>` is a counterexample in cycle
  `n`: the fabric and the RTL differ for some inputs. `check` on the same
  design gives the cycles of a random run, if it meets them. `unknown` is an
  engine past `EQUIV_TIMEOUT` (600 s); `yosys_failed` the netlist, see the
  `.log` beside the `.abc` in `build/efpga_equiv/obj/<design>/`. A
  `WRONG <design>_with_<other>` is a negative control that found no
  difference, and means the check itself proves nothing.
- **`run` fails without `EXIT SUCCESS`**: read `stdout_tail`. `eFPGA compilation
  failed` is the design (ports not the shell's, or it does not fit).
- **`harden` fails**: the step's own line says where. `BLOCK FAIL` is the layout
  (`flow/librelane/experimental/runs/<tag>/`), `STA ... FAIL` the timing,
  `TB FAIL` the netlist bench (`build/efpga_soc_obj/`).
- Never run `FABulous` yourself (AGENTS.md rule 10). Every job here reaches it
  only through `util/mosaic_gen/efpga_gen.py`.

## MCP tools

Every MCP session starts with `session_new` (the user's request, verbatim) and `request_scope` (a scope the installation allows; `physical`/`integration` also need a person to run `mosaic approve <scope>` in a terminal). Before claiming success, call `session_status` and report its verdict.

No MCP tool exposes this skill yet. In a gated session (plugin or `mosaic agent --driver claude|omp`) do not run it through a shell: ask the user to run the CLI command shown above and paste the JSON back.
