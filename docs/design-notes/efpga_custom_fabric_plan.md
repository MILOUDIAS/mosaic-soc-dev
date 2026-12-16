<!-- SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1 -->
# Custom eFPGA fabric from YAML counts: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `soc.efpga` takes `luts`, `dsps`, `regfiles`, `pads` as well as `preset`; the generator lays out a FABulous grid with DSP and RegFile columns, designs use them, and `check`, `prove` and `run` work on it.

**Architecture:** A stdlib-only module `efpga_fabric.py` turns counts into a `fabric.csv`; everything downstream of a CSV (`efpga_gen.py`, the benches) already takes one. `efpga_gen.py` gains a static loop check of the unconfigured fabric, a loading order for MULADD and RegFile_32x4, and a DSP mapping step in the compile. The harness and the bench scripts accept a CSV path where they took a preset name.

**Tech Stack:** Python 3 (stdlib), FABulous 2.2.0 via `efpga_gen.py` only, Yosys 0.62 (`synth_fabulous`, `mul2dsp.v`), nextpnr 0.9, Icarus, Verilator 5.050, ABC.

**Spec:** `docs/design-notes/efpga_custom_fabric_design.md`

## Global Constraints

- Never commit. Each task ends by listing the files it changed; the user commits.
- Never run `FABulous` directly (AGENTS.md rule 10); only through `efpga_gen.py` and its callers.
- Launch every eFPGA, simulation and Yosys job with `env -u PDK_ROOT -u PDK -u PDK_PATH`.
- `small` and `medium`: their CSVs and fabrics, and the `.bin`/`.hex`/`.fasm` of the existing examples, stay byte-identical (Task 0 records them, Task 9 compares).
- New files carry `SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1`.
- Configurations come from `./mosaic config-author`; eFPGA designs from `./mosaic efpga new` (AGENTS.md rule 7).
- An exit code of 0 is not a pass: each bench passes on its marker (`TB PASS`, `EXIT SUCCESS`).
- Mutants and scratch files stay under `build/`. No edits under `hw/vendor/`.
- One heavy job at a time; check `free -m` and `ps --sort=-rss` first; never touch PID 632931 or other processes not started here.
- Grid limit: at most 8 rows and 8 columns, W_IO and RAM_IO included.
- First custom fabric: `luts: 64, dsps: 4, regfiles: 4, pads: 8` (4 rows x 7 columns).

## Review Focus

1. A custom grid identical to a preset's (`luts: 64`) given `--macro`: refused, and the message says to name the preset. Test in Task 6.
2. A design whose cells the fabric lacks (a memory on `regfiles: 0`, `efpga_muladd` on `small`): refused before nextpnr, naming the cell and both counts. Test in Task 8.
3. YAML counts of the wrong type (`luts: "64"`, `luts: 64.0`, `dsps: -1`, `pads: 9`): refused by key. Test in Task 2.
4. Counts changed in the YAML of an existing bundle: the kept fabric of the old counts is not reused. Test in Task 3.
5. A multiply the DSP cannot take whole (mixed signedness): compiles, in LUTs, and matches its RTL. Test in Task 5 (map) and Task 7 (`mac_regs` word 2, `a[3:0] * $signed(b[3:0])`).

---

### Task 0: Baseline of the presets

**Files:** none in the repo; `build/efpga_baseline/`.

- [ ] **Step 1:** Generate `small` with the seven examples: `env -u PDK_ROOT -u PDK -u PDK_PATH nix develop .#efpga --option warn-dirty false --command python3 util/mosaic_gen/efpga_gen.py --preset configs/efpga/small.csv --out build/efpga_baseline/small --shell tb/efpga/{shell_regs,task_count,long_chain,pad_dir,alu_regs,task_fsm,irq_job}.v` (bash for the brace expansion).
- [ ] **Step 2:** Save `sha256sum` of `proj/Fabric/eFPGA.v`, `fabric.f`'s files, and every `bitstream/*.{bin,hex,fasm}` and `*.unload.*` into `build/efpga_baseline/small.sha256`. Expected: the run prints seven "uses N of 64 logic cells" lines.

### Task 1: The unconfigured fabric has no loop through a DSP or RegFile (gate)

**Files:**
- Modify: `util/mosaic_gen/efpga_gen.py` (new function; called in `generate()` after `run_fab`)
- Test: `test/test_mosaic_gen/test_efpga_fabric.py`

**Interfaces:**
- Produces: `zero_config_loops(proj: Path) -> list[list[str]]`, each loop a list of nodes `"<tile>.<wire>"`; `generate()` raises `RuntimeError("<preset>: the unconfigured fabric loops through <tile>.<bel> <type>, ...")` when it is not empty.

The graph of the all-zero configuration: in each `Tile/**/<type>_switch_matrix.v`, a multiplexer `<out>` takes element `[0]` of `assign <out>_input = {...}` (the last one listed; `A_ADR0` takes `J2MID_EFa_END0` on RegFile); a plain `assign a = b;` is an edge; every pip of `.FABulous/pips.txt` between two different tiles is a fixed wire. BEL arcs come only from `bel.txt`: MULADD `A*`, `B*`, `C*` to every `Q*`; RegFile_32x4 `A_ADR*` to `AD*`, `B_ADR*` to `BD*`. A loop counts only if it holds a BEL arc (LUT outputs are 0 when unconfigured). Map tile types to instances through `fabric.csv`'s grid (supertile halves included).

- [ ] **Step 1: Failing tests.** `test_a_mux_whose_zero_input_closes_a_loop_through_a_regfile_is_found`: a synthetic `proj` (one RegFile tile: `assign A_ADR0_input = {AD0, N1END0};` so input 0 is `N1END0`, and `assign N1BEG0 = AD0;` with a pips.txt wire `X1Y1,N1BEG0,X1Y1,N1END0`) gives one loop containing `X1Y1.A_ADR0` and `X1Y1.AD0`. `test_the_same_fabric_with_another_zero_input_has_no_loop`: input 0 `AD0` swapped out gives `[]`. `test_a_fabric_of_logic_cells_only_has_no_loop`: no MULADD/RegFile rows gives `[]`.
- [ ] **Step 2:** `pytest test/test_mosaic_gen/test_efpga_fabric.py -k loop -q`: FAIL, `zero_config_loops` not defined.
- [ ] **Step 3:** Implement it (stdlib; Tarjan or iterative DFS over the SCCs that hold a BEL arc).
- [ ] **Step 4:** The three tests pass.
- [ ] **Step 5: The gate.** Run it on the probe's fabric: `python3 -c 'import sys; sys.path.insert(0,"util/mosaic_gen"); import efpga_gen, pathlib; print(efpga_gen.zero_config_loops(pathlib.Path("build/efpga_probe/out/proj")))'`. Expected `[]` (`generate()` then checks every fabric, the first custom one included). **If a loop is found: stop and report it to the user with the nodes; the fix changes a tile and is theirs to decide.** Also expected `[]` on `build/efpga_baseline/small/proj`.

### Task 2: Counts to a grid, and the schema

**Files:**
- Create: `util/mosaic_gen/efpga_fabric.py`
- Modify: `util/mosaic_gen/core_registry.py:878-889`
- Test: `test/test_mosaic_gen/test_efpga_config.py`

**Interfaces:**
- Produces: `COUNTS = ("luts", "dsps", "regfiles", "pads")`; `MAX_ROWS = MAX_COLS = 8`; `custom_fabric(luts: int, dsps: int = 0, regfiles: int = 0, pads: int = 8) -> tuple[str, dict]` returning the CSV text and `{"luts", "dsps", "regfiles", "pads", "rows", "cols"}` as built, raising `ValueError` naming the key; `count_errors(efpga: Mapping) -> list[str]`.

Layout: rows = max(4, pads // 2), plus one if odd and dsps > 0. L = max(1, ceil(luts / (8 * rows))), D = ceil(dsps / (rows // 2)), R = ceil(regfiles / rows). Specials in the order R RegFile columns then D DSP columns; special k goes after LUT column `max(1, (k + 1) * L // (S + 1))` (S = R + D). Columns: W_IO, that sequence, RAM_IO. Term rows: LUT4AB `N/S_term_single`, RegFile `N/S_term_single2`, DSP `N/S_term_DSP`, RAM_IO `N/S_term_RAM_IO`, NULL above and below W_IO. A DSP column is `DSP_top`, `DSP_bot` repeated from the north. The parameter block is `small.csv`'s, plus `Tile` lines for RegFile, N/S_term_single2, `DSP/DSP_top/DSP_top.csv`, `DSP/DSP_bot/DSP_bot.csv`, N/S_term_DSP and `Supertile,./Tile/DSP/DSP.csv`, each only when used, in the template's order.

- [ ] **Step 1: Failing tests.**
  - `test_counts_of_small_and_medium_give_their_grids`: the FabricBegin..FabricEnd block of `custom_fabric(64)[0]` equals `small.csv`'s, and of `custom_fabric(384, pads=16)[0]` equals `medium.csv`'s.
  - `test_the_first_custom_fabric`: `custom_fabric(64, 4, 4)` has the grid row `W_IO,LUT4AB,RegFile,DSP_top,DSP_top,LUT4AB,RAM_IO` first, then `...DSP_bot,DSP_bot...`, and built `{"luts": 64, "dsps": 4, "regfiles": 4, "pads": 8, "rows": 4, "cols": 7}`.
  - `test_counts_are_rounded_up_and_reported` (parametrized): `(65,)` gives luts 96; `(64, 3)` dsps 4; `(64, 1, 0, 10)` rows 6, pads 12; `(64, 0, 5)` regfiles 8.
  - `test_a_grid_over_the_limit_is_refused`: `custom_fabric(300)` (W_IO, 10 LUT columns, RAM_IO) raises `ValueError` matching `"12 columns, at most 8"`; `custom_fabric(64, pads=18)` matches `"9 rows, at most 8"`.
  - `test_a_wrong_custom_value_is_refused_by_name` (parametrized, through `validate_soc_config`): `{"luts": "64"}`, `{"luts": 64.0}`, `{"luts": 0}`, `{"luts": 64, "dsps": -1}`, `{"luts": 64, "pads": 9}`, `{"luts": 64, "brams": 1}` (unknown key), `{"preset": "small", "luts": 64}` ("preset or the counts, not both"), `{}` ("give preset or luts").
  - The existing preset error tests keep their messages when `preset` is given.
- [ ] **Step 2:** Run them: FAIL, no module `efpga_fabric`.
- [ ] **Step 3:** Implement `efpga_fabric.py`; in `core_registry.py` call `count_errors` when `preset` is absent.
- [ ] **Step 4:** `pytest test/test_mosaic_gen/test_efpga_config.py -q`: PASS.

### Task 3: A custom fabric in a generated SoC

**Files:**
- Modify: `util/mosaic_gen/efpga_gen.py` (`soc_fabric`, new `fabric_csv`, `efpga_pads`), `util/mosaic_gen/mosaic_config.py:535-545`, `util/mosaic_gen/mcu_gen.py:355-368`, `util/mosaic_gen/software_gen.py:1583`
- Test: `test/test_mosaic_gen/test_efpga_config.py`

**Interfaces:**
- Consumes: `efpga_fabric.custom_fabric`.
- Produces: `fabric_csv(efpga: Mapping, out: Path) -> Path` (a preset: `configs/efpga/<p>.csv`; counts: writes `out.parent / "efpga_custom.csv"`, since `generate()` deletes `out`); `efpga_pads(efpga: Mapping) -> int`; `soc_fabric(efpga: Mapping, out: Path) -> dict`. The boot manifest's `efpga` holds `"preset": p` or `"custom": <built counts>`.

- [ ] **Step 1: Failing tests.** Update the three `soc_fabric("small", ...)` calls to `soc_fabric({"preset": "small"}, ...)`. New: `test_a_custom_fabric_is_generated_from_its_counts` (fake generator as in `test_a_missing_fabric_is_generated_through_the_efpga_shell`: the command's `--preset` is `<bundle>/efpga_custom.csv`, whose text equals `custom_fabric(64, 4, 4)[0]`); `test_a_kept_fabric_of_other_counts_is_not_reused` (a manifest whose recorded input sha is not the new CSV's: regenerated); `test_the_custom_fabric_has_its_pads` (`pads: 16` gives 16 pads in the pad ring, as `test_the_medium_preset_has_16_pads...`); `test_the_boot_manifest_names_the_custom_counts`.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Implement. `mcu_gen`'s pad/row error names `preset <p>` or `the custom fabric`.
- [ ] **Step 4:** `pytest test/test_mosaic_gen/test_efpga_config.py -q`: PASS.

### Task 4: Loading order for MULADD and RegFile_32x4

**Files:**
- Modify: `util/mosaic_gen/efpga_gen.py` (`CELLS`, `stream_words`, `unload_fasm`, `_compile`)
- Test: `test/test_mosaic_gen/test_efpga_fabric.py`

**Interfaces:**
- Produces: `REGISTERED = {"FABULOUS_LC": ("FF",), "MULADD": ("ACCout",), "RegFile_32x4": ("AD_reg", "BD_reg")}`; `CELLS` gains MULADD and RegFile_32x4; `unload_fasm(fasm: str, cells: list[list[str]]) -> str` with `cells` the `bel.txt` rows of every `REGISTERED` type; `stream_words(..., cells=<number of registered bits>)`.

Features are `<tile>.<bel>.<bit>` (`X4Y2.A.ACCout`, `X3Y1.A.AD_reg`, as the probe's FASM shows). `unload_fasm` keeps a MULADD's or RegFile's other bits and adds its `REGISTERED` bits; logic cells as today.

- [ ] **Step 1: Failing tests.** `test_the_registered_pass_holds_every_dsp_and_regfile_output`: `_compile`'s `registered.fasm` for bel rows of one LC, one MULADD (`X4Y2`), one RegFile (`X3Y1`) is exactly `X1Y1.A.FF`, `X4Y2.A.ACCout`, `X3Y1.A.AD_reg`, `X3Y1.A.BD_reg` (fake tools as `test_a_fabric_with_a_cell_the_frame_order_does_not_cover_gets_no_bitstream`). `test_the_unload_registers_dsp_and_regfile_outputs`: `unload_fasm("X4Y2.A.ACC\nX3Y1.A.AD_reg\n", rows)` keeps `X4Y2.A.ACC` and ends with the four registered features once each. `test_a_stream_is_refused_when_a_dsp_would_stay_combinational`: `cells=4` with three bits set raises "one bit per cell".
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Implement; update the docstrings of `stream_words` and `unload_fasm` (the argument now covers the DSP's accumulator and the RegFile's read registers, held by a stopped clock; Task 1's check covers the cleared state).
- [ ] **Step 4:** `pytest test/test_mosaic_gen/test_efpga_fabric.py -q`: PASS, the existing loading-order tests unchanged.

### Task 5: DSPs in a design

**Files:**
- Create: `util/mosaic_gen/efpga_dsp_map.v`, `hw/efpga/efpga_muladd.v`, `hw/efpga/efpga_muladd_cell.v`
- Modify: `util/mosaic_gen/efpga_gen.py` (`_compile`, `_place`), `tb/efpga/run_diff.sh:78,84`, `tb/efpga/run_equiv.sh:74`
- Test: `test/test_mosaic_gen/test_efpga_fabric.py`

**Interfaces:**
- Produces: `module efpga_muladd #(parameter A_REG = 0, B_REG = 0, C_REG = 0, ACC = 0, SIGNED = 0, ACC_OUT = 0) (input wire clk, input wire clr, input wire [7:0] a, input wire [7:0] b, input wire [19:0] c, output wire [19:0] q);`. `efpga_muladd.v` is its behaviour, that of the fabric's `Tile/DSP/DSP_bot/MULADD.v` with the parameters for the six configuration bits (operands sign-extended to 9 bits when SIGNED, registers updated every clock, ACC cleared by `clr`). `efpga_muladd_cell.v` is the same module as one `MULADD` instance. `_synth_script(stem: str, proj: Path, dsp: bool) -> str`. `_place` prints `efpga_gen: <d> uses N of M logic cells` and, on a fabric that has them, `, D of T DSPs, R of U RegFiles`.

`dsp` is true when `bel.txt` has a MULADD. With it the script is `synth_fabulous -top top_wrapper -run :coarse`; `wreduce`; `techmap -map +/mul2dsp.v -D DSP_A_MAXWIDTH=8 -D DSP_B_MAXWIDTH=8 -D DSP_A_MINWIDTH=2 -D DSP_B_MINWIDTH=2 -D DSP_NAME=$__MUL8X8`; `select a:mul2dsp; setattr -unset mul2dsp; opt_expr -fine; wreduce; select -clear`; `techmap -map <efpga_dsp_map.v>`; `synth_fabulous -top top_wrapper -run coarse: -json ... -extra-plib ...`. The map: `$__MUL8X8` with `A_SIGNED == B_SIGNED` becomes `MULADD` (operands extended to 8 bits by their signedness, C = 0, registers 0, `signExtension = A_SIGNED`, Y = Q[Y_WIDTH-1:0]); mixed signedness emits a `$mul` (LUTs). Every compile reads `efpga_muladd_cell.v` before the design (an unused module is dropped by `hierarchy -top`). The benches read `efpga_muladd.v` as a library beside `fabulous_luts.v`.

- [ ] **Step 1: Failing tests.** `test_without_dsps_the_synthesis_is_todays`: `_synth_script(stem, proj, False)` equals today's string. `test_with_dsps_multiplies_go_to_muladd_before_alumacc`: it holds, in order, `-run :coarse`, `DSP_NAME=$__MUL8X8`, the map's path, `-run coarse:`. `test_the_map_extends_by_signedness_and_mixed_stays_soft`: the map file text sets `signExtension` from `A_SIGNED` and emits `$mul` when they differ (read as text: no Yosys in pytest). `test_the_use_of_dsps_and_regfiles_is_printed`: `_place` on a fake log with MULADD 3/4 and RegFile_32x4 0/4 prints the line above; on a log without them, only the logic cells.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Implement the three Verilog files (SPDX headers; `efpga_muladd.v` says it follows FABulous's `MULADD.v`, not Yosys's `prims.v`, which multiplies unsigned before extending) and the Python.
- [ ] **Step 4:** PASS.

### Task 6: Commands

**Files:**
- Modify: `harness/skills/efpga.py` (`check_designs`, `prove_designs`, `run_design`), `harness/__main__.py` (`--config` on `check` and `prove`), `tb/efpga/run_diff.sh:38-39`, `tb/efpga/run_equiv.sh:48-49`, `tb/tools.sh` (`mosaic_efpga_design`'s macro and delays checks)
- Test: `test/test_mosaic_gen/test_efpga_cli.py`

**Interfaces:**
- Consumes: `efpga_fabric.custom_fabric`.
- Produces: `check_designs(designs, *, preset="small", config=None, macro=None, ...)`, `prove_designs(designs, *, preset="small", config=None, ...)`. With `config` holding counts, the harness writes `build/efpga_custom/<sha256 of the CSV, 12 hex>.csv` and passes its absolute path as `EFPGA_PRESET`. The bench scripts take `EFPGA_PRESET` as a preset name or a path to a `.csv`; with a path, the fabric's name in directories and markers is `custom_<12 hex>` (`TB PASS diff=custom_<12 hex> `).

- [ ] **Step 1: Failing tests.** `test_a_custom_config_checks_on_its_own_fabric` (env `EFPGA_PRESET` ends `.csv`, the file's text is `custom_fabric(64, 4, 4)[0]`); same for `prove`; `test_preset_and_config_together_are_refused`; `test_a_custom_fabric_is_refused_with_a_macro` for `check --macro`, `run --macro`, `run --delays`, `run --layout`, message `"a custom fabric has no hardened tiles yet"`, and with the grid of `luts: 64` the message adds `"use preset: small"`; `test_tools_refuses_a_macro_for_a_custom_soc` (the line in `tb/tools.sh`).
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `pytest test/test_mosaic_gen/test_efpga_cli.py -q`: PASS.

### Task 7: Example designs and the first custom fabric

**Files:**
- Create (with `./mosaic efpga new <name> --dir tb/efpga`, then edit): `tb/efpga/mac_regs.v`, `tb/efpga/mac_regs_test.c`, `tb/efpga/mem_regs.v`, `tb/efpga/mem_regs_test.c`
- Create (with `./mosaic config-author` from `configs/mosaic_efpga_demo.yaml`): `configs/mosaic_efpga_custom.yaml` with `efpga: {luts: 64, dsps: 4, regfiles: 4}`

`mac_regs` (word address in `addr`): word 0 writes `a = wdata[7:0]`, `b = wdata[15:8]`; reads give word 0 `a * b` unsigned, word 1 `$signed(a) * $signed(b)` sign-extended to 32 bits, word 2 `a[3:0] * $signed(b[3:0])` sign-extended (mixed signedness: LUTs; 4 x 4 so that it fits 64 logic cells), word 3 the accumulator. A write of word 3 adds `$signed(a) * $signed(b)` once through `efpga_muladd #(.ACC(1), .ACC_OUT(1), .SIGNED(1))`, its `a`/`b` held at 0 outside that one cycle; a write of word 2 or `!rst_n` clears it. `mem_regs`: 64 x 8 bytes, word k (addr[5:0]) written by `wdata[7:0]` and read back.

- [ ] **Step 1:** The two designs and their C tests. `mac_regs_test.c` checks the products of (0xFF, 0x01), (0x80, 0x80), (0x7F, 0x81), (0x00, 0x5A), (0xFF, 0xFF) on words 0-2, four accumulations against their sum mod 2^20 sign-extended, and the clear. `mem_regs_test.c` writes `(37 * i + 5) & 0xFF` to all 64, reads them in reverse and with stride 7, overwrites eight, reads all again; it never reads a word before writing it.
- [ ] **Step 2:** Generate the configuration; `./mosaic config-author validate configs/mosaic_efpga_custom.yaml`: valid.
- [ ] **Step 3:** `./mosaic efpga check tb/efpga/mac_regs.v tb/efpga/mem_regs.v --config configs/mosaic_efpga_custom.yaml`. Expected `TB PASS diff=custom_<hex>`, and the compile prints `mac_regs uses N of 64 logic cells, 3 of 4 DSPs, 0 of 4 RegFiles` and `mem_regs ... 0 of 4 DSPs, 4 of 4 RegFiles`.
- [ ] **Step 4:** The same `check` with the seven existing examples. Expected `TB PASS`.
- [ ] **Step 5:** `./mosaic efpga prove` of the nine on the custom fabric. Expected `TB PASS equiv=custom_<hex>`; if ABC does not finish on `mac_regs`, record the time and the step that stopped, and report it.
- [ ] **Step 6:** `./mosaic efpga run tb/efpga/mac_regs.v --test tb/efpga/mac_regs_test.c --config configs/mosaic_efpga_custom.yaml`, then `mem_regs`. Expected `EXIT SUCCESS` for each; record their times.
- [ ] **Step 7:** A scratch `build/efpga_probe/mul16.v` (unsigned 16 x 16 product on the bus) through `check` on the custom fabric: record how many MULADD it uses and the verdict (documented, not in the sweep).

### Task 8: Refusals and controls

**Files:**
- Modify: `util/mosaic_gen/efpga_gen.py` (`_place`: cells the fabric lacks)
- Test: `test/test_mosaic_gen/test_efpga_fabric.py`; mutants under `build/efpga_mutants/`

**Interfaces:**
- Produces: before nextpnr, `_place` compares the cell types of `<stem>.json` with `bel.txt`'s and raises `RuntimeError("<d> does not fit the fabric: it needs <n> <type> and the fabric has 0. ...")` with the hint of the count (`FABULOUS_LC` luts, `MULADD` dsps, `RegFile_32x4` regfiles): `"A larger preset (configs/efpga/) or a larger soc.efpga.<key> has more."`

- [ ] **Step 1: Failing test.** `test_a_cell_the_fabric_lacks_is_named_before_nextpnr`: a JSON netlist with two `RegFile_32x4` and a bel.txt without them raises matching `"needs 2 RegFile_32x4 and the fabric has 0"` and `"soc.efpga.regfiles"`; nextpnr is not called.
- [ ] **Step 2:** FAIL; **Step 3:** implement; **Step 4:** PASS.
- [ ] **Step 5:** `./mosaic efpga check tb/efpga/mac_regs.v` (small): fails with `needs 1 MULADD and the fabric has 0`. `./mosaic efpga check tb/efpga/mem_regs.v` (small): fails with `needs 4 RegFile_32x4 and the fabric has 0`.
- [ ] **Step 6: Mutant 1** `build/efpga_mutants/muladd_yosys/mac_regs.v`: under `` `ifdef SYNTHESIS `` the real accumulator; otherwise one computing Yosys's `prims.v` semantics (unsigned product, then extended). `check --config configs/mosaic_efpga_custom.yaml` on it: `TB FAIL` with `output_mismatch`.
- [ ] **Step 7: Mutant 2** `build/efpga_mutants/dsp_unsigned/mac_regs.v`: word 1 is `$signed(a) * $signed(b)` in simulation and `a * b` under `SYNTHESIS`, which is what a map with `signExtension` inverted builds. `check`: `TB FAIL` with `output_mismatch`. (The approved design named an inverted map file; this design-level mutant exercises the same detection without a knob in the generator. The planner's call.)

### Task 9: Sweep, docs, final checks

**Files:**
- Modify: `scripts/run_sweep.sh`, `docs/efpga.md`, `docs/configuration.md`, `docs/verification.md`, `docs/status.md`, `README.md`, `.claude/skills/efpga/SKILL.md`, `docs/design-notes/efpga_custom_fabric_design.md` (status line: built)

- [ ] **Step 1:** Sweep steps. `efpga_custom`: `check` of the nine on `configs/mosaic_efpga_custom.yaml`, then the two refusals of Task 8 step 5; marker `^TB PASS diff=custom_`, and the step fails unless its log holds `mac_regs uses .* 3 of 4 DSPs` and `mem_regs uses .* 4 of 4 RegFiles`. `efpga_custom_prove`: `prove` of the nine; marker `^TB PASS equiv=custom_`. `efpga_custom_soc`: the two `run`s; marker the second `EXIT SUCCESS` line. Each is default if Task 7 measured it under 30 minutes, otherwise in `OPT_IN`.
- [ ] **Step 2:** `scripts/run_sweep.sh --only efpga_custom` (inside `nix develop .#sim`, PDK variables unset): each step `PASS`.
- [ ] **Step 3:** Presets untouched: repeat Task 0 into `build/efpga_baseline/small_after`; `sha256sum -c` of the bitstreams and the fabric files against `small.sha256`: all `OK`. Then `scripts/run_sweep.sh --only 'efpga_diff$|efpga_equiv$'`: `PASS`.
- [ ] **Step 4:** Docs: `docs/efpga.md` section "A custom fabric" (the keys, the layout rule with the first fabric's grid, rounding, the limit and why, DSP use and the wrapper with the signed trap, memory and its unwritten words, the loading order, the zero-configuration check, what is refused, the measured times); `configuration.md` the keys; `verification.md`, `status.md`, `README.md` the steps and results; `SKILL.md` the `--config` usage and a playbook row for "needs N MULADD".
- [ ] **Step 5:** `make test` (after the sweep, alone): all pass; give the counts.
- [ ] **Step 6:** Report to the user: the commands and their real results, the files to stage and to leave out, and a commit message ending `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
