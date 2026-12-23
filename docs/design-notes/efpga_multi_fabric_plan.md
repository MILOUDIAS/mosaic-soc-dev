<!-- SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1 -->
# Several eFPGA fabrics in one SoC: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `soc.efpga` takes a list of fabrics, each with its own registers,
window, interrupt, TDU slot and pads, all running at the same time.

**Architecture:** One normalised list of fabrics feeds the generator. Fabric 0
keeps every name it has today and fabric k ≥ 1 adds `k` to them. The fabrics'
RTL is merged into `generated/efpga/` (one `soc.f`, one `efpga_inst.vh`), so
the build scripts and the bundle manifest do not change. The TDU gets one
hardware pop port per fabric.

**Tech Stack:** Python 3 (generator, harness, pytest), Mako templates,
SystemVerilog, C (rv32 firmware), bash runners, Verilator 5.050 and cocotb in
`nix develop .#sim`, FABulous 2.2.0 only through `efpga_gen.py`.

**Spec:** `docs/design-notes/efpga_multi_fabric_design.md`

## Global Constraints

- One fabric renders today's RTL byte for byte; the generated header only gains lines.
- Fabric 0 keeps today's names (`EFPGA_WIN_IDX`, `efpga_intr`, `mosaic_efpga_i`, `MOSAIC_EFPGA_BASE`, …); fabric k ≥ 1 is named with `efpga<k>` / `EFPGA<k>` (`EFPGA1_WIN_IDX`, `efpga1_intr`, `mosaic_efpga1_i`).
- Fabric k: registers at `0x000C0000 + k*0x1000` (always-on space), window at `0x5000_0000 + k*0x1000`, PLIC source `52 + k`, TDU slot `NUM_HARTS + k`, pads numbered on from fabric k-1's.
- Limits: harts + fabrics ≤ 16 with `scheduler.tdu`; pads of all fabrics ≤ 32; fabrics ≤ 12; a list is not empty.
- Several fabrics: no `macro`, `harden`, `--macro`, `--layout`, `--delays` or `--div`; refused with the reason.
- Launch every eFPGA, sim and firmware job with `env -u PDK_ROOT -u PDK -u PDK_PATH`; never run `FABulous` (AGENTS.md rule 10).
- New files carry SPDX `Apache-2.0 WITH SHL-2.1`; no edit under `hw/vendor/` except `hw/vendor/mosaic/`.
- A SoC run passes only on `EXIT SUCCESS`; a sweep step only on its marker.
- Nothing is committed: the user commits by hand. Each task ends with its ledger line; the commit messages come at the end.
- One heavy job at a time, after `free -m`; mutants live under `build/`.

## Review Focus

1. A list of one entry (`efpga: [{preset: small}]`) must behave as the mapping does, byte for byte. Test in Task 1 and Task 2.
2. Two entries of the same preset (identical fabrics): the merge must dedupe all tiles, rename both cores, and allow the same design with the same tag on both. Test in Task 2.
3. Two custom fabrics with different counts must not overwrite each other's `fabric.csv`. Test in Task 2.
4. More or fewer designs than fabrics, `--fabric 3` on two fabrics, and `x.v@2` on two fabrics are refused, naming the counts. Test in Task 6.
5. Two *different* unload streams with the same tag on different fabrics, where a wrong unload would pass the tag check, are refused before the run. Test in Task 6.

Known limit, documented and not fixed: a fabric woken while the TDU queue's head is another worker's gets 0 and sleeps. Its task waits for a push that wakes it again. The step pushes one task at a time.

---

### Task 0: Baseline of the one-fabric bundle

**Files:** none in the repo; `build/multi_baseline/` (ignored).

- [ ] **Step 1:** `env -u PDK_ROOT -u PDK -u PDK_PATH nix develop .#sim --command make mosaic-gen MOSAIC_CFG=configs/mosaic_efpga_demo.yaml`, and the same for `configs/mosaic_efpga_custom.yaml`.
- [ ] **Step 2:** For each bundle, write `sha256sum` of every file under `generated/hw/` and `generated/efpga/{soc.f,efpga_inst.vh}` (paths relative to `generated/`) to `build/multi_baseline/<config>.sha256`, and copy `generated/sw/**/memory_map.h` beside it.
Expected: two lists, about 100 files each.

### Task 1: The list in the schema and the configuration

**Files:**
- Modify: `util/mosaic_gen/efpga_fabric.py` (new function), `util/mosaic_gen/core_registry.py:883-905, 1228-1233`, `util/mosaic_gen/mosaic_config.py:148, 324, 532-542`, `harness/skills/flow_preflight.py:269-276`
- Test: `test/test_mosaic_gen/test_efpga_multi.py` (new)

**Interfaces:**
- Produces: `efpga_fabric.fabrics(value) -> list[dict]` (`None` → `[]`, a mapping → `[mapping]`, a list → the list); `MosaicConfig.efpgas: list[dict]` (normalised); `MosaicConfig.efpga` stays the first fabric's mapping or `None`; xheep extension `"efpgas"`: a list of dicts `{**entry, "index": k, "name": "efpga" | f"efpga{k}", "first_pad": int, "pads": int, "window_base": 0x5000_0000 + k*0x1000, "window_size": 0x1000}`; extension `"efpga"` = `efpgas[0]` or `None`.

- [ ] **Step 1: Write the failing tests** in `test_efpga_multi.py`, with `MULTI = {"efpga": [{"preset": "small"}, {"luts": 96, "dsps": 4, "regfiles": 4}]}` merged into the demo's `soc`:
  - `test_a_list_of_two_validates`: `validate(...)` has no error.
  - `test_a_list_of_one_is_the_mapping`: `mosaic_to_xheep_kwargs` gives the same `"efpga"` extension for `[{"preset": "small"}]` and `{"preset": "small"}`.
  - `test_refusals_name_the_entry` (parametrised): `[]` → `"soc.efpga: a list of at least one fabric"`; `[{"preset": "small"}, {"preset": "small", "luts": 8}]` → `"soc.efpga[1]: give preset or the counts, not both"`; 15 harts and 2 fabrics with the TDU → `"soc.efpga: 2 fabrics take the TDU's last 2 worker slots: at most 14 harts with scheduler.tdu, configuration has 15"`; 5 × `medium` (16 pads each, 80) → `"soc.efpga: the fabrics have 80 pads, the SoC 32"`; 13 × `small` → `"soc.efpga: 13 fabrics, at most 12"`.
  - `test_the_extension_numbers_the_fabrics`: the `"efpgas"` extension of `MULTI` has names `["efpga", "efpga1"]`, `first_pad` `[0, 8]`, `window_base` `[0x5000_0000, 0x5000_1000]`.
  - `test_the_physical_flow_refuses_several_fabrics`: `check_soc_has_efpga` on a YAML with `MULTI` puts `"has 2 eFPGA fabrics; the physical flow takes one"` in `rep.blocking`.
- [ ] **Step 2:** `python3 -m pytest test/test_mosaic_gen/test_efpga_multi.py -q` → FAIL (no `fabrics`, mapping-only messages).
- [ ] **Step 3:** Implement. Errors for a mapping keep today's `soc.efpga…` text; errors of an entry of a list say `soc.efpga[k]…`. The existing 15-hart message stays for one fabric. `configs/pad_cfg.py` counts the pads of all fabrics (`sum(f["pads"] for f in xheep.get_extension("efpgas") or [])`).
- [ ] **Step 4:** Run the new file, then `test_efpga_config.py`, `test_efpga_cli.py` and `test_efpga_fabric.py` → all PASS.

### Task 2: Generating and merging the fabrics

**Files:**
- Modify: `util/mosaic_gen/efpga_gen.py:1363-1406` (`fabric_csv`, `soc_fabric`), new `soc_fabrics`, `merge_fabrics`; `util/mosaic_gen/mcu_gen.py:353-381`
- Test: `test/test_mosaic_gen/test_efpga_multi.py`

**Interfaces:**
- Consumes: `MosaicConfig.efpgas`, the `"efpgas"` extension (Task 1).
- Produces: `efpga_gen.soc_fabrics(efpgas: list[dict], generated: Path) -> list[dict]` (the manifest of each fabric); `efpga_gen.merge_fabrics(dirs: list[Path], out: Path) -> None`, which raises `RuntimeError` on a clash. With one fabric, `soc_fabrics` is `[soc_fabric(efpgas[0], generated / "efpga")]`, unchanged. With several, fabric k goes to `generated/efpga_<k>/`, then `merge_fabrics` writes `generated/efpga/{soc.f,efpga_inst.vh}`. mcu_gen adds each fabric's geometry to its `"efpgas"` entry.

- [ ] **Step 1: Write the failing tests.** They use small hand-written fabric directories (`fabric.f`, `eFPGA.v` with `module eFPGA`, a tile file, `efpga_inst.vh` instantiating `eFPGA`), so no FABulous is needed:
  - `test_merge_renames_each_core`: `generated/efpga_1/eFPGA_1.v` defines `module eFPGA_1`, and `soc.f` lists it, never `eFPGA.v`.
  - `test_merge_lists_a_shared_tile_once`: the tile file of both fabrics, with the same text, appears once in `soc.f`.
  - `test_merge_refuses_a_shared_name_with_other_text`: the tile `LUT4AB` with different text → `RuntimeError` naming `LUT4AB`, `efpga_0` and `efpga_1`.
  - `test_merge_of_two_identical_fabrics`: two copies of one directory → one tile file, `eFPGA_0` and `eFPGA_1`.
  - `test_the_instance_file_picks_the_core_by_fabric`: `generated/efpga/efpga_inst.vh` holds `if (FABRIC == 0) begin` … `eFPGA_0` and `if (FABRIC == 1) begin` … `eFPGA_1`.
  - `test_two_custom_fabrics_keep_their_csv`: `fabric_csv` for `out=…/efpga_0` and `…/efpga_1` with different counts writes `efpga_0_custom.csv` and `efpga_1_custom.csv`, and `…/efpga` still writes `efpga_custom.csv`.
- [ ] **Step 2:** Run the tests → FAIL (`merge_fabrics` missing).
- [ ] **Step 3:** Implement. The core's renamed copy is written beside its fabric (`eFPGA_<k>.v`), and FABulous's project is left as it is. `hw/efpga/mosaic_efpga.sv` gets `parameter int unsigned FABRIC = 0`, with a comment that only the `efpga_inst.vh` of several fabrics reads it. mcu_gen loops over the fabrics and checks each fabric's `pads == 2 * rows`, as today. It records every generated file and prints one `eFPGA fabric k (…) ready` line per fabric.
- [ ] **Step 4:** Tests PASS. Then regenerate both baseline configurations (Task 0, Step 1) and compare with the baselines → every listed file identical (`hw/efpga/mosaic_efpga.sv` is a source, not in the lists). Ruling if anything differs.
- [ ] **Step 5:** Create `configs/mosaic_efpga_multi.yaml` (described in Task 7, Step 1), then `make mosaic-gen MOSAIC_CFG=configs/mosaic_efpga_multi.yaml` → two fabrics generated, `generated/efpga/soc.f` with `eFPGA_0.v` and `eFPGA_1.v`. It may stop at template rendering until Task 4: record where.

### Task 3: One hardware pop port of the TDU per fabric

**Files:**
- Modify: `hw/tdu/rtl/tdu.sv:29-62, 125-137`, `tb/tdu/soc/tdu_soc_tb_top.sv`, `tb/tdu/soc/cocotb/Makefile`, `tb/tdu/soc/cocotb/test_tdu_soc.py`

**Interfaces:**
- Produces: `tdu #(.NUM_HARTS(n), .NUM_HW_POP(m))` with `hw_pop_req_i [m-1:0]`, `hw_pop_gnt_o [m-1:0]`, `hw_pop_data_o [m-1:0][31:0]`. Port i takes only a head whose `core_hint` is `NUM_HARTS - m + i`. `NUM_HW_POP` defaults to 1, which is today's logic.

- [ ] **Step 1: Write the failing test** `test_each_hw_port_takes_its_own_slot` in `test_tdu_soc.py`, with the bench at `NUM_HW_POP=2` (slots 5 and 6). A head for slot 5 is taken by port 0, while port 1 gets gnt with data 0 and the queue keeps it. A head for slot 6 is taken by port 1 only. Both ports requesting in one cycle: only the slot of the head takes, and the other gets 0. The existing `hw_pop` helper gets `port=1`, so the existing tests keep slot 6.
- [ ] **Step 2:** `env -u PDK_ROOT -u PDK -u PDK_PATH nix develop .#sim --command tb/tdu/soc/cocotb/run.sh` → FAIL (no parameter `NUM_HW_POP`).
- [ ] **Step 3:** Implement. The grant rule per port is unchanged; `pop` is set by any port's take.
- [ ] **Step 4:** The same command → `PASS`, all tests. Then `scripts/run_sweep.sh --only tdu_soc_cocotb` → PASS.

### Task 4: The SoC with several fabrics (templates)

**Files:**
- Modify: `hw/mosaic_soc/include/mosaic_soc_pkg.sv.tpl:95, 148-152, 165-218`, `hw/mosaic_soc/system_bus.sv.tpl:89-93, 231-233, 289-291`, `hw/mosaic_soc/system_xbar.sv.tpl:11-12`, `hw/mosaic_soc/mosaic_soc.sv.tpl:270-295, 588-591, 692-718, 729-758, 770-772`, `hw/mosaic_soc/ao_peripheral_subsystem.sv.tpl:20-22, 130-165, 220-222, 723-744`, `hw/mosaic_soc/peripheral_subsystem.sv.tpl:39-41, 209-213`, `util/mosaic_gen/mcu_gen.py:143-149` (the interrupt list)
- Test: `test/test_mosaic_gen/test_efpga_multi.py`

**Interfaces:**
- Consumes: the `"efpgas"` extension with geometry (Tasks 1-2), `tdu #(.NUM_HW_POP)` (Task 3), `mosaic_efpga #(.FABRIC)` (Task 2).
- Produces: per fabric k, the package names `EFPGA<k>_WIN_START_ADDRESS`, `EFPGA<k>_WIN_IDX` (`EFPGA_WIN_IDX + k`), `NONMEM_EFPGA<k>_WIN_IDX`, `EFPGA<k>_TDU_SLOT` (`NUM_HARTS + k`), `TDU_SLOTS = NUM_HARTS + N`; the interrupt list entry `efpga<k>_intr: 52 + k` for k ≥ 1, added before `plic_used_n_interrupts` is counted.

- [ ] **Step 1: Write the failing tests**, rendering with `MULTI` and two geometries:
  - `test_two_windows_two_slaves`: `SYSTEM_XBAR_NSLAVE = {banks + 7}`, `EFPGA1_WIN_IDX = 32'd{banks + 6}`, `EFPGA1_WIN_START_ADDRESS = 32'h50001000`, and `NONMEM_TIER_NSLAVE = 7` for `log` and `floonoc`.
  - `test_two_wrappers`: instances `mosaic_efpga_i` with `.FABRIC(0)` and `mosaic_efpga1_i` with `.FABRIC(1)`, each with its own `ROWS`/`COLS`, and pad ranges `efpga_pad_0..7` and `efpga_pad_8..`.
  - `test_the_register_port_is_split_by_fabric`: the ao subsystem still has one `efpga_req_o`. `mosaic_soc` decodes `efpga_reg_req.addr[15:12]` into `efpga_reg_req` (k=0) and `efpga1_reg_req` (k=1); an address of no fabric is answered `ready=1`, `rdata=0`, `error=0`.
  - `test_two_interrupts`: `intr_vector[52] = efpga_intr_i` and `intr_vector[53] = efpga1_intr_i`; `NEXT_INT` is one less than with one fabric.
  - `test_two_tdu_slots`: `TDU_SLOTS = NUM_HARTS + 2`, `.NUM_HW_POP(2)`, `tdu_slot_sleep = {efpga1_task_sleep, efpga_task_sleep, core_sleep}`.
  - `test_one_fabric_renders_as_today`: for the demo, every rendered template equals its text from the Task 0 bundle.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement. A one-fabric render must not change by a byte: guard each new line with `% if len(efpgas) > 1` or a loop that emits fabric 0 exactly as today.
- [ ] **Step 4:** Tests PASS; `test_efpga_config.py` PASS; `make mosaic-gen` of the multi configuration renders. Then `env -u PDK_ROOT -u PDK -u PDK_PATH nix develop .#sim --command scripts/run_sweep.sh --only 'efpga_soc|efpga_task|efpga_irq'` → PASS (the one-fabric SoC with the changed TDU and wrapper).

### Task 5: Firmware for several fabrics

**Files:**
- Modify: `util/mosaic_gen/software_gen.py:605-625, 736-760, 770-775, 1588`, `sw/firmware/common/efpga.h`, `sw/firmware/common/cold_boot.c:71-118`, `sw/firmware/titan/titan_main.c:160-175`, `util/mosaic_gen/pack_flash.py:56-148` and its CLI, `sw/firmware/Makefile:130-200, 268-282`
- Test: `test/test_mosaic_gen/test_efpga_multi.py`

**Interfaces:**
- Consumes: `MosaicConfig.efpgas`, the `"efpgas"` extension.
- Produces:
  - header: today's defines plus `MOSAIC_EFPGA_COUNT`, `MOSAIC_EFPGA_STRIDE 0x1000u`, `MOSAIC_EFPGA_FIRST_PADS {…}` and `MOSAIC_EFPGA_PAD_COUNTS {…}` (one per fabric);
  - `efpga.h`: `mosaic_efpga_reg_at(k, off)`, `mosaic_efpga_load_at(k, words, count)`, `mosaic_efpga_connect_at(k)`, `mosaic_efpga_irq_enable_at(k, target, on)`, `mosaic_efpga_irq_pending_at(k)`, `mosaic_efpga_task_at(k, …)` (the TDU helper's form). Each existing name is its `_at(0, …)`. Source of fabric k: `MOSAIC_EFPGA_PLIC_SOURCE + k`; TDU slot: `MOSAIC_EFPGA_TDU_SLOT + k`;
  - `pack_flash.pack(..., efpgas: list[tuple[int, Path, Path, int | None]] = ())`, one `(fabric, stream, unload, div)` per fabric. The old keyword arguments map to fabric 0. The CLI's `--efpga`, `--efpga-unload` and `--efpga-div` take an optional `K=` prefix (`--efpga 1=b.hex`), with none meaning 0;
  - the boot manifest's `"efpga"` gains `"count"` and `"stride"`;
  - Makefile: `EFPGA_STREAM` is a space-separated list, one per fabric, where `-` means none. `efpga_designs.h` names fabric k ≥ 1's arrays `efpga<k>_<design>`, and `EFPGA_MORE` takes `<stream>@k`.

- [ ] **Step 1: Write the failing tests**:
  - `test_the_header_numbers_the_fabrics`: `MOSAIC_EFPGA_COUNT 2u`, `MOSAIC_EFPGA_STRIDE 0x00001000u`, `MOSAIC_EFPGA_FIRST_PADS {0u, 8u}`. For the demo, the header equals the baseline's plus only `COUNT`, `STRIDE` and the pad lines.
  - `test_pack_two_fabrics`: the destination of fabric 1's entries is `registers + 0x1000`, in order unload, stream, after fabric 0's.
  - `test_pack_refuses_a_fabric_it_lacks`: fabric 2 on a two-fabric manifest → `PackError("fabric 2: the design has 2 eFPGA fabrics")`.
  - `test_pack_counts_every_entry`: entries over 15 → today's message.
  - `test_the_old_arguments_are_fabric_0`: `pack(..., efpga_stream=…, efpga_unload=…)` gives today's bytes.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement. `cold_boot.c` accepts a destination `MOSAIC_EFPGA_BASE + k*MOSAIC_EFPGA_STRIDE` (plus `CLKDIV` for kind 3) with `k < MOSAIC_EFPGA_COUNT`, and takes `k` from it. Each fabric keeps its own "unload refused, so no load" state. A failure value is today's with `k << 12` ORed in: first confirm that bits [15:12] are 0 in both failure forms (STATUS uses [10:0], CLKDIV-refused uses [3:0] and bit 20), and rule otherwise. TITAN loads every fabric before it wakes the workers and reports the first failure.
- [ ] **Step 4:** Tests PASS; `make -C sw/firmware` for the demo builds, and its flash image is byte-identical to one built before the change (keep a copy from Task 0 when building there).

### Task 6: Commands and runners

**Files:**
- Modify: `tb/tools.sh:87-150` (`mosaic_efpga_design`), `tb/mosaic_soc/run_fw.sh:27-75, 111-150`, `harness/skills/efpga.py:125-280`, `harness/__main__.py:978-990, 1806-1840`
- Test: `test/test_mosaic_gen/test_efpga_cli.py`

**Interfaces:**
- Consumes: Tasks 1, 2 and 5.
- Produces:
  - `run_design(designs: list[str], *, config, test, more, …)`, with a `str` still accepted as one design;
  - `check_designs(..., fabric: int = 0)` and `prove_designs(..., fabric: int = 0)`;
  - CLI: `efpga run D [D ...]`, `efpga check|prove --fabric K`;
  - `run_fw.sh`: `EFPGA_DESIGN="a.v b.v"` (`-` for none), `EFPGA_MORE="c.v@1"`. Fabric k's designs compile with `--fabric generated/efpga_<k>` into `generated/efpga_design_<k>/` (fabric 0 of one fabric keeps `efpga_design/`). The result line names each: `with a.v in eFPGA 0 and b.v in eFPGA 1`.

- [ ] **Step 1: Write the failing tests** (with a fake runner, as the file does today):
  - `test_run_takes_one_design_per_fabric`: env `EFPGA_DESIGN` is `"<abs a.v> <abs b.v>"`.
  - `test_run_refuses_a_wrong_count`: 3 designs on 2 fabrics → `"3 designs for 2 eFPGA fabrics"`.
  - `test_more_names_a_fabric_it_has`: `c.v@2` on 2 fabrics → `"--more c.v@2: the SoC has fabrics 0 to 1"`.
  - `test_several_fabrics_refuse_timing` (parametrised over `macro`, `layout`, `delays`, `div`) → `"… is for one fabric: <config> has 2"`.
  - `test_check_takes_the_fabric_by_index`: `--fabric 1` gives `EFPGA_PRESET` = the custom csv; `--fabric 2` → `"--fabric 2: <config> has fabrics 0 to 1"`.
  - `test_a_tag_shared_by_different_streams_is_refused`: `tools.sh`'s tag check (a small Python helper it calls, `efpga_gen.shared_tags(manifests) -> list[str]`), with two manifests giving tag 0x1234 to unload streams of different sha256 → `["tag 0x1234: a.v on eFPGA 0 and a.v on eFPGA 1"]`; the same sha256 → `[]`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement; `macro` and `harden` refuse several fabrics through `check_soc_has_efpga` (Task 1).
- [ ] **Step 4:** Tests PASS, the whole file PASS.

### Task 7: The configuration, the check and the sweep step

**Files:**
- Create: `configs/mosaic_efpga_multi.yaml` (the demo with `efpga: [{preset: small}, {luts: 64, dsps: 2, regfiles: 2}]`, sized to fit `irq_job` and `task_count` and keep the step under 30 min), `tb/efpga/multi_test.c`
- Modify: `scripts/run_sweep.sh` (steps `efpga_multi`, default; `efpga_multi_log`, `efpga_multi_floonoc`, opt-in, with `configs/mosaic_efpga_multi_log.yaml` and `…_floonoc.yaml` created like the existing demo variants)

- [ ] **Step 1:** Write `tb/efpga/multi_test.c` (the configuration exists since Task 2). Boot with `irq_job.v` in both fabrics, plus `--more task_count.v@0 task_count.v@1`. `efpga_test()` returns 0 or the number of the first failed check:
  1. jobs of 4000 and 2000 clocks started on fabric 0 and fabric 1; read alternately, both counts fall;
  2. fabric 1 ends first: source 53 pending, not 52; then 52; each claim returns its own source;
  3. a job of 4000 on fabric 1; during it, fabric 0 is unloaded and loaded with `task_count`. Fabric 1's count falls at each read before, between and after, and its interrupt arrives;
  4. a TDU task (id 0x0101) to slot `MOSAIC_EFPGA_TDU_SLOT + 0`: fabric 0's `RESULT` = `{1, 0x0101 ^ 0xA5A5}`, and fabric 1's `TASK` is unchanged;
  5. fabric 1 is swapped to `task_count`, a task (id 0x0202) goes to slot `+1`: fabric 1's `RESULT` = `{1, 0x0202 ^ 0xA5A5}`, and fabric 0's `RESULT` is unchanged;
  6. fabric 0's `task_count` unload written to fabric 1 → `STATUS` error, cause 5. Fabric 1 is cut off with its design in, and its own unload then removes it.
- [ ] **Step 2:** `env -u PDK_ROOT -u PDK -u PDK_PATH nix develop .#sim --command ./mosaic efpga run tb/efpga/irq_job.v tb/efpga/irq_job.v --config configs/mosaic_efpga_multi.yaml --more tb/efpga/task_count.v@0 --more tb/efpga/task_count.v@1 --test tb/efpga/multi_test.c` → `EXIT SUCCESS`. Record the time.
- [ ] **Step 3:** Add the three steps to `scripts/run_sweep.sh` (with `OPT_IN` and the comment block) and run `--only efpga_multi` → PASS.
- [ ] **Step 4: Controls**, each a copy of the bundle under `build/multi_mutants/` with one edit, run with the same command, each must not reach `EXIT SUCCESS`: (a) `EFPGA1_WIN_START_ADDRESS` decoded to fabric 0's slave; (b) `intr_vector[52]`/`[53]` swapped; (c) the two `hw_pop` ports' slots swapped. Record each verdict and its failing check number.
- [ ] **Step 5:** `--only 'efpga_multi_log|efpga_multi_floonoc'` → PASS.

### Task 8: Docs and the whole check

**Files:** `docs/efpga.md` (section "Several fabrics", quick start, limits: the TDU head-of-line note), `docs/status.md` (a row), `docs/verification.md` (steps, counts, opt-in list), `docs/roadmap.md`, `docs/configuration.md` or wherever `soc.efpga` is described, `.claude/skills/efpga/SKILL.md`, `docs/design-notes/efpga_multi_fabric_design.md` (status line).

- [ ] **Step 1:** Write the docs, giving each measured time and verdict from this run.
- [ ] **Step 2:** `make test` → no failure; skips as before plus any new ones explained. `mkdocs build --strict` passes; `git diff --check` is clean.
- [ ] **Step 3:** Regenerate both baseline configurations; RTL identical to Task 0 (Global Constraints, first line).
- [ ] **Step 4:** `scripts/run_sweep.sh --only 'efpga_'` minus the opt-in ones → all PASS. Then the user's commit messages: the TDU, the generator and templates, the firmware, the commands, the step, and the docs, with the files of each and those to leave out.
