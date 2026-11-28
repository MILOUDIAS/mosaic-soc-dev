---
name: efpga
description: Run a Verilog design in the SoC's eFPGA, time it on a hardened layout, build the fabric's macro, or harden a SoC with it. Use for any eFPGA task instead of calling the tb/efpga, tb/mosaic_soc or flow/librelane/scripts/efpga_* scripts directly.
---

# efpga

One command for the eFPGA's three jobs. It turns named options into the
scripts' `EFPGA_*` variables, refuses in seconds what would fail hours in, and
passes only on each runner's verdict line, never on an exit code.

```bash
# A design for the shell (docs/efpga.md, "A user's design"), loaded by the SoC's
# firmware from flash and simulated. Minutes.
./mosaic efpga run my_design.v --test my_design_test.c
./mosaic efpga run my_design.v --config configs/mosaic_block_efpga.yaml

# The same, timed first at nine corners on the hardened fabric and refused if
# it fails; --layout adds the wrapper's side measured on a SoC layout made with
# that macro (`efpga harden` writes final_<design name>).
./mosaic efpga run my_design.v --config configs/mosaic_block_efpga.yaml \
    --macro build/efpga_netlist/fabric \
    --layout flow/librelane/experimental/final_mosaic_block_efpga

# Physical, hours, a person runs them (MOSAIC_AGENT_TOOL=1 is refused):
./mosaic efpga macro                                   # ~4.5 h: tiles, stitch, netlist benches
./mosaic efpga harden --config configs/mosaic_block_efpga.yaml          # block
./mosaic efpga harden --config configs/mosaic_block_efpga.yaml \
    --chip flow/librelane/slots/slot_1x1_efpga.yaml                     # chip, ~14 h

# The checks alone:
./mosaic flow-preflight efpga --soc-config configs/mosaic_block_efpga.yaml \
    --macro build/efpga_netlist/fabric --chip
```

| job | runs | passes on |
|---|---|---|
| `run`, a SoC with SRAM | `tb/mosaic_soc/run_fw.sh` (flow `tb-soc-fw`) | `EXIT SUCCESS` |
| `run`, a SoC without SRAM (Block A) | `tb/mosaic_soc/run_generic.sh` (flow `tb-soc-generic`); no `--test` | `EXIT SUCCESS` |
| `macro` | `tb/efpga/run_netlist.sh` (flow `efpga-macro`), writes `build/efpga_netlist/fabric` | `TB PASS netlist=` |
| `harden` | `flow/librelane/scripts/efpga_harden.sh` (flow `efpga-harden`): layout, the bench designs timed on it, its netlist bench | `TB PASS block=` |

A design `run` refuses to time (`### RESULT: refused`) fails setup or hold at
its clock division. Ask for a larger one with `--div`, up to 16, or shorten the
design's paths.

## What it refuses before running, and what each cost

| check | the run that paid for it |
|---|---|
| RAM plus swap under 10 GB for a chip, 7 GB for a block | KLayout's DRC was killed at 8.6 GB, 2 h 22 in (2026-11-09) |
| `--layout` hardened with another macro than `--macro` (recorded in its `efpga_macro.json`; a layout made before 2026-11-27 records none and only warns) | the stale pairing docs/efpga.md warned of: `final_block_efpga` holds the macro of 2026-10-31 |
| `harden` with a macro the current generator would not pass | a layout around the 2026-10-31 macro fails KLayout's antenna deck |
| a run tag that exists, without `--overwrite` | `efpga_block.sh` deletes `runs/<tag>` first; `chip_efpga` holds committed evidence |
| `--test` on a SoC without SRAM | `run_generic.sh` checks window word 0 only |
| no GF180MCU PDK | `make -C flow/librelane clone-pdk` |

It does not refuse a missing RTL bundle: `efpga_harden.sh` generates it and
says so. The sweep's `efpga_chip` died in 3 s on 2026-11-24 for want of one.

## Failure playbook

- **`refused before running`**: the message names the fix.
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
