<!-- SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1 -->
# A custom eFPGA fabric from counts in the YAML

> Design, 2026-12-11. Approved approach: counts in `soc.efpga`; the generator
> lays out the grid. Built 2026-12-11 (plan `efpga_custom_fabric_plan.md`);
> the reference is docs/efpga.md, "A custom fabric".

## Why

The user asked to choose the eFPGA's resources (LUTs, DSPs, memory) in the
SoC's YAML instead of only `small` or `medium`, as part of the standing goal:
make the eFPGA flow easy to use, with a robust verification suite. The first
custom fabric is a small one with LUTs, DSPs and memory.

## Goals

- `soc.efpga` takes counts instead of a preset:

  ```yaml
  efpga:
    luts: 64        # LUT4 with its flip-flop, 8 per LUT4AB tile
    dsps: 2         # MULADD: 8x8 multiply + 20-bit add or accumulate
    regfiles: 4     # RegFile_32x4: 32 words x 4 bits, 1 write, 2 read ports
    pads: 8         # bidirectional pads on the west edge
  ```

- The generator turns the counts into a FABulous `fabric.csv` and prints what
  it built, which can be more than asked: `efpga custom: 64 LUTs, 2 DSPs,
  4 RegFiles (asked 3), 8 pads, 4 rows x 6 columns`.
- A design uses a DSP through a plain `*` (inferred) or through a vector-port
  wrapper for accumulation; a memory maps onto RegFiles as it already would.
- `./mosaic efpga check`, `prove` and `run` work on a custom fabric.
- Every new path has a simulated test in the sweep, with negative controls.

## Non-goals (this step)

- A hardened macro, STA, `--macro`, `--delays` or `efpga macro` for a custom
  fabric. Its new tile types (DSP_top, DSP_bot, RegFile, N/S_term_DSP,
  N/S_term_single2) would need hardening: hours each, the user's approval.
  These commands refuse a custom fabric and say why.
- Block RAM from GF180 SRAM macros. It needs a second RAM_IO-style column
  outside the bus window, the macro wiring and physical work. The key
  `brams` stays free for it; `regfiles` names what this step builds.
- Choosing the columns by hand (option B). Add it when someone needs layout
  control.
- Inferring an accumulator (`acc <= acc + a * b`) onto a DSP. The wrapper
  covers it.

## Anti-goals

- `small` and `medium` change in any way: their CSVs, their fabrics, the
  bitstreams of the existing examples, their bundle keys. A check compares
  `small`'s manifest and streams before and after.
- A custom fabric that simulates but loads unsafely: no cell type may join
  the loader without a loading order (below).

## Approaches

- **A. Counts; the generator lays out the grid.** Chosen by the user. The user
  says what the design needs; rounding up is reported.
- **B. Columns listed by hand** (`rows`, `columns: [lut, dsp, ...]`). Exact,
  but the user does the arithmetic and must know the column rules. Deferred.
- **Both.** Two ways to say one thing; rejected until B is needed.

## What exists (2026-12-11)

- `soc.efpga: {preset: small | medium}` (`core_registry.py`,
  `VALID_EFPGA_PRESETS`). A preset is a hand-written FABulous grid in
  `configs/efpga/<name>.csv` using LUT4AB, W_IO and RAM_IO only.
- The shell binds the east RAM_IO column as the bus window (it needs 4 rows
  for wdata, rdata and the 32 control bits) and the west W_IO column as pads,
  two per row (`_shell_pins`).
- FABulous 2.2.0's template ships DSP (a supertile: DSP_top over DSP_bot, one
  MULADD per two rows, N/S_term_DSP) and RegFile (one RegFile_32x4 per tile,
  N/S_term_single2), laid out in its own `fabric.csv` as whole columns.
- Readers of the preset: `mosaic_config.py` (pads, via `preset_pads`),
  `mcu_gen.py` (`soc_fabric`), `software_gen.py` (manifest), the harness
  (`--preset`, `EFPGA_PRESET`), `run_diff.sh`, `run_equiv.sh`,
  `run_netlist.sh`.

### Probe (2026-12-11, `build/efpga_probe/`, throwaway)

A grid `W_IO | LUT4AB | LUT4AB | RegFile | DSP | RAM_IO`, 4 rows, through the
unedited `efpga_gen.py`:

1. FABulous generated the fabric. Our generator then refused it: `no loading
   order for the cells ['MULADD', 'RegFile_32x4'], see stream_words`.
2. With both added to `CELLS` in memory only (a throwaway script), a 32x8
   memory took 2 of 4 RegFile_32x4 and 2 logic cells, and a MULADD instance
   took 1 of 2 MULADD and 18 logic cells. nextpnr routed both; bit_gen wrote
   both bitstreams. Not simulated, and those streams are not safe to load.

## The design

### 1. Schema (`core_registry.py`)

`soc.efpga` holds either `preset` or the counts, never both.

- `luts`: integer, at least 1. `dsps`, `regfiles`: integers, at least 0,
  default 0. `pads`: even integer, at least 8, default 8.
- Unknown keys, both forms at once, or neither are refused with the key named.
- A grid over 8 rows or 8 columns (W_IO and RAM_IO included) is refused: the
  largest grid ever simulated is `medium`'s 8 x 8, and nothing larger is
  supported without a test. The message names the count to lower. Raising the
  limit takes a simulated fabric of the new size.

### 2. Sizing (one pure function in `efpga_gen.py`)

`custom_fabric(luts, dsps, regfiles, pads) -> (csv text, built counts)`:

- rows = max(4, pads / 2), plus one if odd and `dsps` > 0 (a DSP is two rows).
- LUT columns = max(1, ceil(luts / (8 * rows))); DSP columns =
  ceil(dsps / (rows / 2)); RegFile columns = ceil(regfiles / rows).
- Columns west to east: W_IO, the LUT columns with the DSP and RegFile
  columns spread among them, RAM_IO. The spread is deterministic and keeps a
  LUT column west of every special column. The template interleaves them the
  same way. The exact rule is the builder's call.
- North and south rows: the matching term tile of each column, NULL at the
  W_IO corners, as in `small.csv`. Tile and Supertile lines as the template's
  `ParametersBegin` block lists them, only for the types used.
- built counts: luts = 8 * rows * LUT columns, and so on; pads = 2 * rows.

The CSV is written into the SoC's bundle next to its fabric directory, so the
bundle key (the YAML and the generator) covers it. `preset_pads` and the
manifest of `software_gen.py` read the built counts for a custom fabric; the
manifest records `"custom": {...}` in place of `"preset"`.

### 3. Loading order (`stream_words`, `unload_words`, `CELLS`)

The loader holds every cell output on a register while a configuration is
incomplete: today every logic cell's flip-flop output. MULADD and
RegFile_32x4 have the same kind of switch:

- MULADD configuration bit 5 (`ACCout`): Q comes from the ACC register.
- RegFile_32x4 configuration bits 0 and 1: AD and BD come from their output
  registers.

With the clock stopped, those registers hold constants, so no route through
these cells can form a loop while frames go in. The `registered` bitstream
gains these features for every MULADD and RegFile in the fabric; the
one-bit-per-cell check counts them; both join `CELLS`. The unload path is
extended the same way. The builder takes the FASM feature names from
`bel.v2.txt`.

### 4. Using a DSP

- **Inference.** On a fabric with MULADD BELs only, the compile runs
  `synth_fabulous -run :coarse`, then maps each `$mul` with Yosys's
  `mul2dsp.v` (8 x 8 pieces) and a map file onto MULADD (`signExtension` set
  for signed x signed), then `synth_fabulous -run coarse:`. Without DSP BELs
  the compile is unchanged, so `small` and `medium` keep their bitstreams.
  Mixed signedness and the split of wider multiplies follow `mul2dsp`.
- **Accumulation.** A wrapper with vector ports and parameters (input
  registers, accumulate, signed, output from the accumulator) around MULADD,
  in a file the compile and the RTL benches both read. Its RTL model must be
  the fabric's `MULADD.v`, not Yosys's `prims.v`. The two differ for signed
  operands: Yosys's multiplies unsigned and then extends the product, so
  -1 x 1 gives 0x000FF where the fabric gives 0xFFFFF.
- **Too many.** A design needing more MULADD or RegFile than the fabric has is
  refused by the existing fit check. For a custom fabric its hint names the
  count to raise (`soc.efpga.dsps`).

### 5. Commands

- `./mosaic efpga check` and `prove` take `--config <yaml>` as well as
  `--preset`, for the fabric of its `soc.efpga`. The harness writes the CSV
  from the counts and passes its path; `run_diff.sh` and `run_equiv.sh` take a
  path to a CSV as well as a preset name.
- `./mosaic efpga run --config` works unchanged through `mcu_gen`.
- `--macro`, `--delays`, `--layout` and `efpga macro` refuse a custom fabric:
  "a custom fabric has no hardened tiles yet". They refuse it even when its
  grid equals a preset's; that user names the preset.

## Verification

Each item is a simulated or run test in the sweep or the Python suite:

1. **Sizing** (pytest, table): the default; rounding up of each count; odd
   rows made even by `dsps`; pads beyond 8; the order of columns; the grid of
   `luts: 64` alone equals `small.csv`'s, and `luts: 384, pads: 16` equals
   `medium.csv`'s. Refusals: both forms, neither,
   unknown key, `luts: 0`, odd pads, a grid over the limit.
2. **Presets untouched** (pytest and one run): `small`'s generated fabric,
   streams and manifest shas equal those before the change.
3. **Loading order** (pytest on `stream_words` with a fabric that has
   MULADD and RegFile): the registered pass sets ACCout and both output
   registers for every such cell; a missing bit is refused.
4. **Inference.** The compile prints each cell type a design uses
   (`mac_regs uses 40 of 64 logic cells, 3 of 4 DSPs, 0 of 4 RegFiles`), and
   the sweep step's marker requires the expected counts. Both a signed and an
   unsigned 8 x 8 must land on MULADD, never in LUTs. A pytest on the map
   file's parameters (signExtension for signed x signed only) covers the rule
   without Yosys. On `small` the compile of the existing examples prints what
   it does today.
5. **Example designs**, written with `./mosaic efpga new` and each with a C
   test:
   - `mac_regs.v`: bus registers a and b; reads back a * b (inferred),
     signed and unsigned, and an accumulator through the wrapper.
   - `mem_regs.v`: a 64 x 8 scratchpad over the bus (4 RegFiles), written
     then read back in another order.
6. **Fabric against RTL** (`check`, Icarus and Verilator) and **proof**
   (`prove`, ABC) of both designs and the existing examples on the first
   custom fabric (`luts: 64, dsps: 4, regfiles: 4`: 4 rows x 7 columns;
   `mac_regs` needs three DSPs).
7. **Negative controls:**
   - `mac_regs` on `small` is refused with "needs 1 MULADD and the fabric
     has 0".
   - A mutant wrapper whose model is Yosys's must fail `check` with
     `output_mismatch`.
   - A mutant map file with `signExtension` inverted must fail `check`.
8. **In the SoC:** `configs/mosaic_efpga_custom.yaml`, made with
   `./mosaic config-author` from the demonstration SoC with the counts above, runs both designs with their C tests to
   `EXIT SUCCESS`. Sweep step `efpga_custom`; default if it takes under
   30 minutes, otherwise opt-in.

Mutants stay under `build/`.

## Risks

- `prove` of a multiplier: ABC's `pdr` and `dprove` may be slow on the
  miter of an 8 x 8 multiply. If they time out, the report says so and the
  diff bench stays the check of that design.
- Reading a RegFile word never written gives X in the RTL; the example tests
  write before they read. The diff bench's handling of X is unchanged.

## Left to the builder

- The spread rule of special columns among LUT columns.
- The FASM feature names of the output-register bits.
- The wrapper's module name and file location.
- Where in the bundle the CSV goes, and the bench scripts' variable for a
  CSV path.

## Docs to update

`docs/efpga.md` (a section "A custom fabric"), `docs/configuration.md`
(`soc.efpga`), `docs/verification.md`, `docs/status.md`, `README.md`,
`.claude/skills/efpga/SKILL.md`.
