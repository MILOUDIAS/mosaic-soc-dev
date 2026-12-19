# Status

What works today, how each claim is checked, and what is known to be wrong or
missing. Chip physical evidence updated 2026-11-17; older results retain their
individual dates.

Every design the generator can produce is at one of three levels.

## Level 1: signoff-clean on GF180MCU

**Block A, the GF180MCU reference design**
(`configs/mosaic_tapeout_ultra.yaml`, wrapper `mosaic_block_a`).

- Two SERV harts (one orchestrator, one worker), no on-chip SRAM pool, a
  128-byte scratchpad, a 1 KB boot ROM, code executed in place from external
  flash, one UART, the TDU, no DMA, no debug module, no PLIC.
- Run `blocka_d15_rstsync`: a 1110 um square die (1.2321 mm2), 82.9%
  utilisation, hardened against an external padframe DEF. Magic DRC, KLayout
  DRC, LVS, XOR, routing DRC, antenna and power-grid checks are all at zero.
  Setup slack is +2.199 ns and hold slack +0.054 ns at the worst corner on a
  50 ns clock, with no maximum-transition or maximum-capacitance violations.
- Two waivers are recorded for it in `flow/librelane/signoff_waivers.yaml`: two
  clock-tree root buffers above the project's fan-out limit, and eleven unused
  input terminals of output-only pads. Both are pinned to the exact violators
  and are due for review on 2026-11-30.
- The waiver record states that gate-level simulation of this netlist passed.
  That log is not in version control.

The same two-SERV configuration with `soc.efpga: {preset: small}` also has
physical evidence (`configs/mosaic_block_efpga.yaml`): the `block_efpga` run
contains the fabric as a macro, and `chip_efpga` adds its own GF180MCU pad ring.
The third chip layout completed on 2026-11-14: a 20.1397 mm² die, zero router,
Magic and KLayout DRC, zero LVS, XOR, antenna and density errors, setup
+8.939 ns and hold +0.496 ns at 20 MHz. The PPA gate accepts it with the
exact eleven unused output-pad readbacks named in its waiver. Two fanout
violations remain quality metrics; slew and capacitance pass.

On the chip's layout, the four eFPGA designs pass timing at nine corners
(2026-11-18), and its netlist, pads included, boots, loads and checks
`shell_regs.v` in Verilator (2026-11-19); see
[efpga.md](efpga.md#the-chip-with-its-pad-ring).
This does not widen the core, bus or technology qualification matrix.

## Level 2: hardened but not tapeout-qualified

**Block B** (three SERV harts) and **Block C** (four SERV harts), the same
architecture as Block A with more workers.

- Both have runs that pass every hard check, timing and the transition and
  capacitance gates: `blockb_sdc`, `blockb_m45`, `blockc_sdc`, `blockc_m45`.
- Both report fan-out violations that no waiver accepts, and neither is in the
  tapeout matrix of `core_registry.py`, so `target: tapeout` refuses them.
- Later runs recorded in the source tree, but not tracked, show Block C routing
  at a 0.74 utilisation target on 1.9959 mm2 and Block B closing at 20 MHz.

The measured numbers and run names are in
[physical-flow.md](physical-flow.md#measured-results).

## Level 3: RTL and simulation only

Everything else:

- every core other than SERV;
- the `log` and `floonoc` bus fabrics;
- every design with an on-chip SRAM pool or external RAM;
- every design that keeps the DMA, the debug module or the PLIC;
- every design on `pdk: sky130` or `pdk: ihp-sg13g2`.

Simulation coverage differs by feature, and some of these have none. The
gaps are listed under [Known defects and gaps](#known-defects-and-gaps).

The IHP sg13g2 technology is declared in the technology store
(`harness/physical/technology.py`) with its site geometry and corner names, a
probe configuration (`configs/mosaic_ihp_probe.yaml`) and an unqualified signoff
template. `./mosaic pdk-port ihp-sg13g2` reports five of eight porting
requirements missing, starting with an area calibration from a hardened run.
For sky130, none of the eight is satisfied.

## What is proven, and how

| Area | Claim | How it is checked |
|---|---|---|
| Generation | One YAML file yields RTL, linker scripts, a boot manifest and a testbench in a bundle named by a hash of its inputs. | `make mosaic-gen`; `test_build_manifest.py` and the generator tests in `test/test_mosaic_gen/` |
| Validation | A configuration is refused before anything is generated if it breaks a rule. | `core_registry.py`; `./mosaic tb-matrix run --tier validate` over 248 configurations |
| Cores | Ten cores run a liveness program in the complete SoC: cv32e20, cv32e40x, serv, fazyrv, picorv32, snitch, hazard3, cva6, rocket, boom. | the `wake_*` and `titan_smp_*` steps of `scripts/run_sweep.sh` |
| Fabrics | The wake demonstration and the four-hart multiprocessor run on `obi`, `log` and `floonoc`. | sweep steps `wake_obi`, `wake_log`, `wake_floonoc`, `titan_smp_*` |
| TDU | Register access at the SoC address, a queue of up to three entries, per-hart wake. | `tb/tdu/soc`, `tb/mosaic/cocotb`, the full-SoC benches |
| DMA | As a block, the iDMA wrapper copies in one dimension on both streams and in two and three dimensions on stream 0. | `tb/idma/cocotb/run.sh` |
| eFPGA fabric | One FABulous 2.2.0 fabric preset (64 LUT4) is generated by pinned tools and, alone, runs the real bitstream of an 8-bit counter. Any design bound by the shell is checked against its own RTL on the fabric, with random stimulus on every port and every output compared in every cycle; seven examples pass on `small`, six of them on `medium` and on the hardened netlist of `small`. The same seven are proved equal to their RTL on `small` for every input in every cycle, two of them on `medium` too, and a negative control of each gives a counterexample. | sweep step `efpga_fabric` (`tb/efpga/run.sh`, Icarus and Verilator, 12 negative controls in 16 runs); sweep step `efpga_diff` (`tb/efpga/run_diff.sh`, `./mosaic efpga check`, 56 runs, 28 of them controls); sweep step `efpga_equiv` (`tb/efpga/run_equiv.sh`, `./mosaic efpga prove`, Yosys and ABC's `pdr` and `dprove`); `test_efpga_fabric.py`, `test_efpga_diff.py` |
| Custom eFPGA fabric | `soc.efpga` with counts of LUTs, DSPs, RegFiles and pads lays out a fabric of up to 8 rows x 8 columns. On one of 96 LUT4, 4 DSPs and 4 RegFiles, nine example designs match their RTL and are proved equal to it, two of them built on the DSPs (`mac_regs`) and the RegFiles (`mem_regs`); two faulty multipliers, tried once, are caught. Each of those two passes its own check in the demonstration SoC, loaded from flash by the production firmware. A custom fabric has no layout. | sweep step `efpga_custom` (16 runs, 8 of them controls, and two refusals); run only when named, `efpga_custom_nine` (check and proof of the nine) and `efpga_custom_soc`; `test_efpga_fabric.py`, `test_efpga_cli.py` |
| Several eFPGA fabrics | `soc.efpga` as a list puts up to 12 fabrics, not necessarily the same, in one SoC, each with its own registers, window, interrupt, TDU slot and pads. Two (`small` and a custom fabric) run at once in the demonstration SoC: jobs on both, each interrupt its own source, one fabric swapped while the other runs, each TDU slot taken by its own fabric, an unload refused on the wrong fabric. Not timed, no layout. | sweep step `efpga_multi`, run only when named, 2 h 40 min ([efpga.md](efpga.md#several-fabrics)) |
| eFPGA as a bus peripheral and a worker | `hw/efpga/mosaic_efpga.sv` wraps the fabric with a configuration loader, an unload for designs that have run, isolation and a bus timeout. `soc.efpga` puts it and the fabric of a preset in the generated SoC. Firmware on the wake-demonstration SoC with the key loads a bitstream through its registers, uses two registers of the user design, unloads it and loads it again; the production firmware loads a design from its flash image at cold boot, through the driver `sw/firmware/common/efpga.h`, before it wakes the workers. A user's Verilog written against the shell of the preset goes to such a boot in one command (`EFPGA_DESIGN` of `run_fw.sh`), with the user's C check of it (`EFPGA_TEST`); after a warm reset the firmware first removes the design the fabric kept, with its unload stream from flash. With the TDU the fabric is also a worker slot after the harts: a push with its `core_hint` wakes it, it takes the descriptor through the TDU's pop for a worker that is not a hart, and sleeps again when the design ends the task or the TDU parks it (`mosaic_efpga_task`). A design's `irq` is source 52 of the PLIC: TITAN sleeps in `wfi` through a job and the design's interrupt wakes it; the interrupt is a level, masked by the PLIC, and 0 while the fabric is cut off. | sweep steps `efpga_wrapper` (`tb/efpga/run_wrapper.sh`, Icarus and Verilator, 62 negative controls in 74 runs), `efpga_powerup` (`tb/efpga/run_powerup.sh`, a stand-in fabric of random noise, 16 runs in both simulators, six of them controls), `efpga_soc` (`tb/mosaic_soc/run_efpga.sh`, seven firmware runs, five of them controls) and `efpga_design`, `efpga_log`, `efpga_floonoc` and `efpga_serv` (`run_fw.sh` with `tb/efpga/shell_regs.v` and its check, on the OBI, LOG and FlooNoC buses and with a SERV hart 0); `efpga_medium` (`run_fw.sh` with `tb/efpga/shell_regs16.v` and its check, on the 8x8 preset's 16 pads); `efpga_task` (`run_fw.sh` with `tb/efpga/task_count.v` and its check: tasks through the real TDU, one parked, one cut); `efpga_irq` (`run_fw.sh` with `tb/efpga/irq_job.v` and its check: a job slept through in `wfi`, the level, the mask, the cut-off); `efpga_synth` (`flow/librelane/scripts/efpga_synth.sh`, the wrapper and the `small` fabric synthesised for GF180MCU, every cell mapped, no negative slack at 50 ns) |
| Memory profiles | An SRAM pool, and execute in place with a scratchpad, boot in simulation. Execute in place without a scratchpad and external RAM only validate. | sweep steps `wake_*`, `firmware_7hart`, `generic_boot_blocka`; `test_external_memory_profile.py` checks that software generation refuses the other two |
| Firmware | A deployable flash image boots the default seven-hart design. | sweep step `firmware_7hart` |
| Any SoC the generic bench accepts | Every configured hart must report before the bench passes. | `tb/mosaic_soc/run_generic.sh`, in the sweep on Block A only; the `tb-matrix` `sim` tier of 30 configurations is not part of the sweep |
| Physical flow | No step is skipped and a missing metric is not read as clean. | `flow/librelane/experimental/run_signoff.sh`; `harness/evidence/` and its tests |
| Reproducibility | The simulation and physical toolchains are pinned to the same nix-eda and nixpkgs revisions. | `flake.nix`; `test_toolchain_pin.py`; `./mosaic doctor` |
| Agent tooling | Tools reach the flows only through typed, gated calls. | `harness/gates.py`; `test_mcp_plugin_mode.py`, `test_agent_runtime.py` |
| Python suite | 1968 passed, 93 skipped, in `nix develop .#sim`. | `make test` |

The sweep steps are defined in the repository; their results depend on running
them with the pinned toolchain ([verification.md](verification.md)).

## Known defects and gaps

Cores and fabrics:

- **QERV** is exercised only inside the CPU subsystem testbench, not in the
  complete SoC.
- **Ibex** appears only in a configuration that is rendered, never simulated.
  **cv32e40p** and **cv32e40px** have no shipped MOSAIC configuration. All three
  are accepted by the generator and unproven.
- **CVA6, Rocket and BOOM** are simulation only and cannot enter a GF180MCU
  layout.
- Only the `obi` fabric has been through the physical flow.
- Six peripherals can be requested. The underlying platform has more that the
  configuration cannot name.

Verification:

- **Gate-level simulation is functional only.** The GF180MCU cell models cannot
  be timing-annotated under Icarus Verilog. A GLS pass is reported but is not a
  signoff hard check.
- **Equivalence checking** is wired as the `lec` flow and does not yet return a
  usable verdict.
- The `tb-*` flows have timeouts shorter than the RTL generation they can
  trigger on a cold build directory, so the first run can time out.
- **Boot from SRAM is untested.** Every bench that runs from SRAM has the
  testbench write the program into the RAM and set the boot ROM's exit flag.
  The boot ROM's copy from flash to RAM (`boot_select=1` with
  `execute_from_flash=0`) is selected by no runner.
- **The orchestrator firmware's SRAM builds are neither built nor simulated by
  a regression step.** `make` and `make demo` in `sw/firmware/` without a
  bundle, and the scheduling demo with one, link `sw/firmware/titan/start.S`
  without `MOSAIC_FLASH_XIP`. In that form the file sets no stack pointer and
  no global pointer and clears no `.bss` before it calls `main`. Only the
  `firmware-build` and `firmware-demo` flows build them, on demand. The image
  that is run is the execute-in-place one (`tb/mosaic_soc/run_fw.sh`).
- **The generated C start-up code runs nowhere.** No program in `sw/firmware/`
  or `tb/mosaic_soc/` links `startup/image_<n>_crt0.S`.
- **Five of the six peripherals have no test.** Only the UART is driven by a
  program (`tb/mosaic_soc/run_uart.sh`, on Block A): polled transmit and
  receive through the internal loopback, not the receive pin or the
  interrupts. GPIO, the timer and the SPI host are built into the simulated
  designs and never touched. I2C and the serial link are requested by no
  shipped configuration and are in no design the sweep builds.
- **The always-on blocks have no test**: the always-on GPIO and timer, the
  fast interrupt controller and the power manager, of which the boot ROM reads
  one register.
- **No hart takes an interrupt.** No program in `tb/mosaic_soc/` or
  `sw/firmware/` sets a trap vector, so delivery through the CLINT and the
  PLIC is untested in the complete SoC. The register-level testbenches of the
  CLINT and the TDU (`hw/tdu/tb/`) have no runner.
- **The TDU is tested with up to three queued tasks.** The full queue of
  eight, the TDU interrupt, and parking a hart then waking it again are not.
- **The core tests are liveness tests.** The wake and SMP programs are a few
  RV32I instructions per hart. They use neither the M or C extensions nor
  RV64, and on `log` and `floonoc` they reach only SRAM, the TDU and the SoC
  controller.
- **The JTAG debug module is untested.** It is on by default, and every bench
  disables the simulation JTAG bridge (`JTAG_DPI=0`).
- **Two memory profiles cannot be simulated.** For external RAM, and for
  execute in place without a scratchpad, the configuration validates and
  software generation then refuses it, so no bundle is produced.
- **`soc.dma: xheep` does not select X-HEEP's DMA.** A one-hart design
  generated with it contains the iDMA wrapper. No test covers the value.
- **Three software tests depend on a compiler the pinned shell does not
  provide.** They look for `riscv64-unknown-elf-gcc`; the pinned toolchain is
  `riscv32-none-elf`. Without the other compiler one test is skipped and two
  pass without compiling anything: the worker assembly, the `titan_main.c`
  compile, the generated start-up code, the bundle firmware build and the
  checks on the packed flash image do not run.
- **The sweep is run by hand.** There is no continuous integration. For the
  full-SoC steps other than the seven eFPGA ones the sweep's success marker
  also matches the line a runner prints on failure, so there the exit status
  alone decides.

eFPGA ([efpga.md](efpga.md)):

- **The fabric is in two simulated SoC designs, and one of them has a layout.**
  The wake demonstration with the key has been simulated on `obi`, `log` and
  `floonoc`, and Block A's SoC with it (`configs/mosaic_block_efpga.yaml`, sweep
  step `efpga_blocka`) loads a design from flash and checks it. In those SoCs the
  fabric's pads reach their package pins only through `pad_control`, on request.
  The wrapper and the fabric of `small` are synthesised for GF180MCU, with no
  negative slack at 20 MHz before layout, and the fabric alone is hardened as
  a macro clean in DRC, LVS and antenna, whose netlist passes the benches of
  the fabric and of the wrapper in Verilator (sweep step `efpga_netlist`, run
  only when named). FABulous's flows check no timing and size no driver;
  with `repair_design` added to the tile flow, `efpga_sta.sh` finds no slew,
  capacitance or fan-out violation at any of the nine corners. `LUT4AB` is at
  93 % utilisation, and the daisy-chained `UserCLK` has up to 17.0 ns of skew.
  With each design's configuration applied, the three bench designs meet setup
  and hold at the nine corners with the fabric's clock at one cycle in four, the
  wrapper's reset value; on every SoC clock edge `bus_regs` fails hold. The
  wrapper and that macro hardened as one block in MOSAIC's flow (sweep step
  `efpga_block`, run only when named; 2026-11-02), the first macro placed there,
  are 0 in DRC, LVS, XOR and antenna, with setup +14.27 ns and hold +0.53 ns. The
  PPA gate rejects that run on 53 disconnected pins, all address bits the wrapper
  does not read, and no waiver is recorded. With the wrapper's side measured on
  that layout the three designs still pass at one cycle in four, `task_count` by
  30 ns with no N to spare at ss, and they work through the block's ports on its
  netlist. Block A's SoC with that macro (sweep step `efpga_block_soc`, run only
  when named; 2026-11-02) is 0 in DRC, LVS, XOR and antenna, with no disconnected
  pin, setup +3.05 ns and hold +0.52 ns, and the PPA gate accepts it, after the
  wrapper was given a clock buffer before the macro's `UserCLK`. Its die, 5.16 mm²,
  does not fit Block A's slot. On its layout the three designs and `shell_regs`
  pass at one cycle in four. Its netlist, around the fabric's, boots from flash, loads
  `shell_regs.v` and runs it in Verilator (3 hours 45 minutes). Given that macro
  (`EFPGA_MACRO`), the command from a user's Verilog times the design at nine
  corners before it runs, sets the fabric's clock to the least division it passes
  at, and refuses one that fails: `shell_regs` runs at one cycle in 3 on Block A's
  layout, a chain of 24 LUTs at one in 10, and `task_count` held at one in 4 at
  32 MHz is refused on setup (sweep step `efpga_timed`, run only when named;
  2026-11-08). A path longer than 16 cycles of the fabric cannot run: a chain of
  40 LUTs needs all 16 at ss. Given the macro's pip delays (`--delays`), nextpnr
  places and routes by the hardened fabric's timing and estimates the design's
  clock. On four designs on 2026-12-10, between flip-flops at ss, the estimate
  came out 12 to 26 % above the STA, never below. The window's paths are not in
  the estimate, and the STA still decides. Placed this way, `bus_regs` meets one
  cycle in two instead of three (sweep step `efpga_delays`, run only when named). The command
  from a user's Verilog to a simulation shows that the design works only as far as the user's own
  check (`EFPGA_TEST`) tests it.
- **The macro of `medium` is not simulated whole.** Hardened on 2026-12-04
  (sweep step `efpga_netlist_medium`, run only when named), it is clean, and
  it passes timing at the nine corners; its strobes take 48.9 ns of the two
  loader periods the write check allows. Verilator needs more than 20 GB to
  build its netlist, so `run_netlist.sh` checks its top's wiring against the
  RTL and requires its tile netlists to be small's, byte for byte (2026-12-06).
- **`clear` is unsafe on a design that has run.** It zeroes every latch at
  once, and with one of the two test designs both simulators stop. The
  design's unload stream removes it instead, and a reset keeps it. A reset
  keeps a fabric only when 48 latches agree on a tag and its check, which
  latches that start at random do about once in 2^32; otherwise it clears
  them, as it did before.
- **Loading is safe only in the order the generator writes.** In `bit_gen`'s
  own order one of the two test designs oscillates half-way. The order the
  generator uses instead is argued from the RTL of the tiles, not proved,
  and the loader does not check it. A frame goes into the latches only after
  its check word: of 70 single-bit flips tried once, none stopped the
  simulator, where one of 70 did before the check words.
- **A pad the user design does not bind is driven** inside the fabric, with
  an output enable that follows the design's internal signals. It reaches its
  package pin only when firmware gives the pad to the fabric, and the shell
  holds the pads of a design that binds none released.
- **Two presets, six user designs and two loading cores are tested**:
  `small` with an 8-bit counter on the pads, two registers on the east edge,
  the shell example, one register, which a cv32e20 loads from SRAM and from
  flash and SERV from flash, and on the OBI bus only the worker example
  `task_count` and the interrupt's example `irq_job`; and `medium` with the
  shell example alone, in the SoC only, widened to all 16 of its pads
  (`shell_regs16`). A wrong configuration bit in a resource a design does
  not use is not detected. The wrapper cannot master the bus, and its interrupt
  goes to the PLIC only, not to a core's fast interrupts, which are all taken.
  Of the layouts, only `mosaic_block_efpga_irq` (2026-12-03) has the
  interrupt: `block_efpga` and `chip_efpga` were hardened before it.
- **Larger fabrics are unmeasured in the sweep.** The fabric of FABulous's
  default template did not build with Verilator on the development machine
  (`std::bad_alloc` at 4.0 GB).
- **Verilator simulates the fabric with every latch starting at 0.** With
  latches that start at random the simulation does not converge.
- **Place and route of a user design gives no timing result.** The delays the
  pinned nextpnr 0.9 uses are placeholders, the same for every LUT and every
  routing switch, so the frequency it prints is not a result. FABulous's own
  environment pins other Yosys and nextpnr revisions.

Physical:

- **Power is a proxy.** Energy per cycle is computed from the timing tool's
  default switching activity, not from a simulated workload.
- **The area model and the routability records are GF180MCU only**, and cover
  only SERV designs of 2 to 4 harts.
- **The routing guard** recognises a plateau only after it has happened; it does
  not predict one before routing starts.
- **The legacy chip-level Makefile targets have no inputs.** `make harden` and `make classic` in
  `flow/librelane/` need a physical bundle with SRAM macro views and a bound
  pad adapter that the repository does not contain. The eFPGA chip uses a
  separate, demonstrated path: `EFPGA_CHIP` with `efpga_block.sh`, its checked-in
  wrapper and slot file, and a stitched fabric macro.
- **The Block A fan-out waiver names a pre-rename instance.** Its two violator
  names start with `clkbuf_0_i_core_v_mini_mcu`, as in the netlist of
  `blocka_d15_rstsync`. The wrapper now names that instance `i_mosaic_soc`, so
  the names have to be re-based on the next Block A run. The signoff gate
  compares violator names only for disconnected pins; for this waiver the
  check that reports a difference is `./mosaic waiver-author`.

Tooling:

- **`make mcu-gen` ends in an error.** It renders the templates and runs the
  register generators in place, and then stops
  with `Cannot find floo_mosaic_noc_pkg.sv`. No bench needs it: since
  2026-11-29 `tb/idma/cocotb/run.sh` generates its two packages under `build/`. `make verilator-build`, the
  legacy single-core simulation build, fails on the same file while its exit
  status is 0, and the `verilator-lint` flow, which runs that target, judges
  it by the exit status.
- `./mosaic pdk-port` reports GF180MCU as incomplete until the PDK has been
  cloned with `make -C flow/librelane clone-pdk`.
- Model-driven use of the plugin has been checked by handshake and by the test
  suite, not by a live model session in every host
  ([agent-harness.md](agent-harness.md#host-plugins)).

## What is not included

MOSAIC-SoC keeps X-HEEP's hardware platform, its boot ROM and its device
library. It replaces X-HEEP's software build with linker scripts and memory-map
headers generated for each boot image and with its own firmware
(`sw/firmware/`, `tb/mosaic_soc/`), and it drops the FPGA and board layers.

It has no FPGA target and no board flow, none of X-HEEP's example applications,
no CMake build, no peripheral SDK, no RTOS port, no SystemC testbench, no
OpenOCD configuration for the generated SoC and no flash programmer. The device
library under `sw/device/lib/` is X-HEEP's, plus one driver written here
(`drivers/idma/`); it is carried for its register and helper headers, and no
flow builds any of its drivers.

[UPSTREAM.md](../UPSTREAM.md), section 4, lists the upstream parts that were left
out. Among them are X-HEEP's application regression, which is how these
peripherals are tested upstream, and its continuous integration.
