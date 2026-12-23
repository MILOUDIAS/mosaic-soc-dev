<!-- SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1 -->
# Several eFPGA fabrics in one SoC

> Design, 2026-12-18. Approved approach: every fabric works alone (approach 1
> below). Built 2026-12-19 (efpga_multi_fabric_plan.md); docs/efpga.md,
> "Several fabrics", is the reference.

## Why

The user wants several eFPGAs in one SoC, working at the same time, not
necessarily of the same fabric: for example `small` beside a custom fabric
with DSPs, each running its own design. This serves the standing goal: improve
the eFPGA integration, keep the flow easy to use, and verify it robustly. It
also serves programming on the fly: one fabric can be unloaded and loaded again
while the others keep running.

## Goals

- `soc.efpga` also takes a list. Each entry is what one `soc.efpga` mapping is
  today, a preset or counts, and fabric k is the k-th entry:

  ```yaml
  efpga:
    - preset: small
    - luts: 96
      dsps: 4
      regfiles: 4
  ```

  A single mapping still means one fabric, unchanged.
- Each fabric has its own registers, user window, interrupt, TDU worker slot
  and pads. The fabrics run at the same time, and firmware loads, swaps and
  unloads each one without stopping or disturbing the others.
- The production firmware loads one design per fabric from flash at boot.
- `./mosaic efpga run` takes one design per fabric, and `check` and `prove`
  take the fabric of a configuration by its index.
- A regression step shows that the fabrics work at the same time and stay
  independent, with controls that fail when they do not.

## Non-goals (this step)

- No physical flow. `efpga macro`, `harden`, `--macro` and `--layout` refuse a
  configuration with more than one fabric and say why. Designs on a multi-fabric
  SoC run untimed, as `--more` designs do today.
- No link between fabrics, and no fabric that masters the bus (approaches 2 and
  3 below). The cores move data between fabrics.
- No new tb-matrix axis for the fabric count.

## Anti-goals

- Changing anything for a SoC with one fabric. Its generated RTL stays byte for
  byte what it is today, so every hardened layout keeps its recorded inputs and
  stays resumable, and the `small` checksums (45 files) still match.
- A fabric that can see or disturb another's bus traffic, interrupt, task or
  pads.
- A new waiver, or an edit under `hw/vendor/` outside `hw/vendor/mosaic/`.

## Approaches

Discussed with the user on 2026-12-18:

1. **Every fabric works alone** (picked). It is the single-fabric path once per
   fabric, and every existing check carries over to each fabric.
2. Approach 1 plus a direct link from fabric k to fabric k+1, for example
   32 bits with a handshake. That needs new shell ports, a rule for when one
   side is unloaded during a transfer, and its own checks.
3. Approach 1 plus fabrics that master the bus. The wrapper has no master port,
   and a half-loaded design driving the bus is a real risk.

The user picked 1 because 2 and 3 build on it and can come when a design needs
them.

Within approach 1, the user window of each fabric is its own crossbar slave
(my call). That lets two cores reach two fabrics in the same cycle, and the
templates already list slaves by index, so no new demultiplexer is needed. The
alternative, one slave for all the windows and a demultiplexer in `mosaic_soc`,
would serialise the fabrics' bus traffic.

## What exists (read 2026-12-18)

One fabric is wired in these places, each of which becomes one per fabric:

| Where | Today |
|---|---|
| `core_registry.py` | `soc.efpga` must be a mapping; with `scheduler.tdu`, at most 15 harts, since the fabric is the 16th slot |
| `mcu_gen.py`, `efpga_gen.soc_fabric` | the fabric is generated into `generated/efpga/`; `soc.f` lists its files and `hw/efpga/mosaic_efpga.sv` |
| `hw/efpga/mosaic_efpga.sv` | instantiates the core `eFPGA` through `` `include "efpga_inst.vh" `` |
| `mosaic_soc_pkg.sv.tpl` | one window slave `EFPGA_WIN_IDX`, `NONMEM_EFPGA_WIN_IDX`, `EFPGA_TDU_SLOT = NUM_HARTS`, `TDU_SLOTS = NUM_HARTS + 1` |
| `mosaic_soc.sv.tpl`, `system_bus.sv.tpl`, `ao_peripheral_subsystem.sv.tpl`, `peripheral_subsystem.sv.tpl` | one instance, one window port, one register port, one interrupt `efpga_intr` |
| `configs/*.hjson` | `efpga` registers at 0x000C0000, length 0x10000; PLIC source `efpga_intr: 52`, the last one used |
| `core_registry.py` | `EFPGA_WINDOW_BASE = 0x5000_0000`, `EFPGA_WINDOW_SIZE = 0x1000` |
| `configs/pad_cfg.py` | pins `efpga_pad_0..p-1`, each on `gpio_k`, out of 32 GPIO pins |
| `software_gen.py` | `MOSAIC_EFPGA_BASE`, `_WINDOW_BASE`, `_PLIC_SOURCE`, `_TDU_SLOT`, the pad table |
| `sw/firmware/common/efpga.h`, `cold_boot.c`, `titan_main.c` | the driver and the boot load at `MOSAIC_EFPGA_BASE` only |
| `pack_flash.py`, `sw/firmware/Makefile` | one stream, its unload and its clock (`--efpga`, `EFPGA_STREAM`, `EFPGA_DIV`), and `EFPGA_MORE` |
| `tb/mosaic_soc/run_fw.sh`, `harness/skills/efpga.py` | `EFPGA_DESIGN` and `--more` for the one fabric |

Measured on 2026-12-18 with the bundles of `mosaic_block_efpga` (`small`) and
`mosaic_efpga_custom`: the two fabrics share 31 module names. 30 of them are
identical, comment for comment. Only the core `eFPGA` differs. Hence renaming
`eFPGA` alone is enough for two different fabrics to be compiled together.

Limits that bound the count:

- the TDU's `CORE_STATUS` has 16 bits each for running and sleeping: harts plus
  fabrics at most 16 with `scheduler.tdu`;
- the PLIC has 64 sources. 0 to 52 are named in `configs/*.hjson`, and the 11
  after them are the SoC's external interrupt inputs (`intr_vector_ext_i`,
  `NEXT_INT`). Each fabric after the first takes one of those, so at most 12
  fabrics, and the SoC has one external interrupt fewer per fabric after the
  first;
- 32 GPIO pins: the fabrics' pads at most 32 in all (`small` has 8,
  `medium` 16);
- 15 entries in the boot table, of which a fabric with a design takes 2, or 3
  with its clock.

## The design

### 1. Schema (`core_registry.py`)

`soc.efpga` is a mapping or a non-empty list of mappings. Each entry is checked
as a mapping is today, and its errors name it: `soc.efpga[1]: give preset or
the counts, not both`. New rules, each naming the numbers:

- with `scheduler.tdu`: harts plus fabrics at most 16;
- the pads of all fabrics at most 32;
- at most 12 fabrics.

Everything downstream sees a list. A mapping is read as a list of one, at
parse time, in one place.

### 2. Generation (`efpga_gen.py`, `mcu_gen.py`)

- One fabric: unchanged, in `generated/efpga/`.
- Several: fabric k is generated into `generated/efpga_<k>/`, and its core
  `eFPGA` is renamed `eFPGA_<k>`, in its definition and in its
  `efpga_inst.vh`. `soc.f` lists each file once. A file of fabric k whose
  modules are all defined, with the same text, by a file already listed is
  left out. A module of the same name with other text is refused, naming the
  module and both fabrics. The file `generated/efpga/efpga_inst.vh` then holds
  one `if (FABRIC == k)` branch per fabric, each instantiating `eFPGA_<k>`.
- `mosaic_efpga` gets a parameter `FABRIC` (default 0). The include is the only
  part of the wrapper that changes with it.

### 3. The SoC (templates)

For fabric k of N (N = 1 renders exactly today's text):

| | Fabric k |
|---|---|
| Registers | `0x000C0000 + k * 0x1000` of the always-on space, inside today's 64 KiB block. `mosaic_soc` splits the one register port by `addr[15:12]`. An address of no fabric reads 0 and drops writes, as the wrapper never answers an error |
| User window | `0x5000_0000 + k * 0x1000`, its own slave `EFPGA_WIN_IDX + k` on the system bus and in the non-memory tier, on `obi`, `log` and `floonoc` |
| Interrupt | PLIC source `52 + k`. For k ≥ 1 that source leaves the external interrupt inputs, so `NEXT_INT` is `11 - (N - 1)` |
| TDU slot | `NUM_HARTS + k`; `TDU_SLOTS = NUM_HARTS + N` |
| Pads | pins `efpga_pad_<j>`, numbered across fabrics: fabric k's start after fabric k-1's, on the GPIO pins of the same numbers |
| `CLKDIV` | its own, in its registers, as today |

### 4. Firmware

- The generated header keeps every name it has (fabric 0) and adds
  `MOSAIC_EFPGA_COUNT`, `MOSAIC_EFPGA_STRIDE` (0x1000, for both the registers
  and the windows), and for each fabric its first pad and pad count.
- `efpga.h`: each function gets a form taking the fabric's index
  (`mosaic_efpga_load_at(k, words, count)` and so on). The existing names are
  fabric 0, so existing checks such as `swap_test.c` and the code of
  `efpga new` compile unchanged.
- The boot table keeps format version 2. An eFPGA entry's destination is the
  register base of its fabric. `cold_boot.c` accepts the base of any fabric
  below `MOSAIC_EFPGA_COUNT`, and refuses any other address as it does today.
  TITAN loads every fabric before it wakes the workers. A failure keeps today's
  value with the fabric's index in bits [15:12], so fabric 0's values do not
  change. (The builder confirms those bits are free in both failure values.)
- `pack_flash.py` takes a stream, its unload and its clock per fabric, refuses
  a fabric the manifest does not have, and counts all entries against the 15.

### 5. Commands

```bash
# One design per fabric, in the order of soc.efpga; "-" leaves a fabric empty.
./mosaic efpga run a.v b.v --config configs/mosaic_efpga_multi.yaml --test both_test.c
# A design for run-time swaps, compiled for fabric 1.
./mosaic efpga run a.v b.v --config ... --more c.v@1 --test swap_test.c
# The fabric of a configuration, by index (default 0).
./mosaic efpga check b.v --config configs/mosaic_efpga_multi.yaml --fabric 1
```

`run_fw.sh` takes `EFPGA_DESIGN` as a space-separated list, one per fabric.
With several fabrics, `--div` (`EFPGA_DIV`) is refused like `--macro`: nothing
times those designs, so every fabric runs at its clock out of reset, one cycle
in 4.
`efpga_designs.h` names the arrays `efpga_<design>` as today for fabric 0 and
`efpga<k>_<design>` for fabric k ≥ 1.

## Verification

1. **Nothing moves for one fabric.** A test renders `configs/mosaic_efpga_demo.yaml`
   before and after: every generated RTL file is byte-identical, and the
   generated header only gains lines. The `small` checksums pass (45/45). The
   existing eFPGA sweep steps pass unchanged.
2. **Python tests**, written first:
   - schema: a list is accepted; a mapping still is; an empty list, too many
     harts with the TDU, too many pads, more than 12 fabrics, and an error
     inside entry 1 are each refused with a message naming them;
   - generation: the rename, the dedupe, and the refusal of a same-named
     module with other text;
   - rendering with N = 2: windows and register blocks do not overlap, the
     PLIC sources are 52 and 53 with one external interrupt fewer, the TDU slots are `NUM_HARTS` and
     `NUM_HARTS + 1`, and the pads are numbered across fabrics;
   - `pack_flash.py`: two fabrics' entries and their destinations, a fabric the
     manifest lacks, the entry limit;
   - the header values.
3. **`configs/mosaic_efpga_multi.yaml`:** `small` plus a custom fabric, two
   different shapes, as the user asked.
4. **A new default sweep step, `efpga_multi`:** the production firmware boots
   with one design in each fabric, loaded from flash. A C check then shows:
   - both designs answer through their own windows, and run at the same time:
     a design that counts on its own advances in both, read alternately;
   - each fabric's interrupt arrives as its own PLIC source;
   - a TDU task pushed to each fabric's slot is taken by that fabric only;
   - fabric 0 is unloaded and loaded with another design while fabric 1 keeps
     counting without a gap;
   - the unload of fabric 0's design written to fabric 1 is refused (cause 5).

   Budget: under 30 minutes. The nightly took 5 h 56 min of its 8 hours on
   2026-12-17.
5. **Controls** (mutants under `build/`, each must fail the step): the two
   windows decoded to the same fabric, the two interrupt sources swapped, and
   the two TDU slots swapped.
6. **The other buses:** `efpga_multi_log` and `efpga_multi_floonoc`, run only
   when named, boot the same check on `log` and `floonoc`.

## Risks

- FlooNoC: a new slave per fabric changes the NoC's endpoint map (floogen). If
  that is large, FlooNoC alone may take one endpoint for all the windows and
  demultiplex inside. That is a ruling for the builder, to be recorded.
- Verilator time and memory with two fabrics. A custom fabric running
  `mac_regs` took 36 min in the SoC. The step's designs are chosen to keep it
  under budget, not to use the DSPs.
- A rename by text of generated Verilog. It touches one declaration and one
  instance per fabric, and the build of the multi-fabric SoC compiles it.

## Left to the builder

- How the register port is split (a small decoder in `mosaic_soc`, or the
  always-on bus's own demultiplexer), provided no fabric sees another's
  accesses.
- Whether two entries of the same preset share one generated directory.
- The exact designs of `efpga_multi` within its budget.
- Whether topo-viz draws each fabric, if it draws the one today.

## Docs to update

`docs/efpga.md` (a section "Several fabrics", the quick start, the limits),
`docs/status.md` (a row), `docs/verification.md` (steps and counts),
`docs/roadmap.md`, the configuration reference for `soc.efpga`,
`.claude/skills/efpga/SKILL.md`, and `mkdocs.yml` (this note).
