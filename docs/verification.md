# Verification

This page describes the checks that ship with the repository, from the smallest
to the largest, and how to run each one. The simulation tools must be the pinned
versions; `nix develop .#sim` provides them ([reproducing.md](reproducing.md)).
The runners refuse a Verilator other than 5.050 instead of using whatever is on
`PATH`.

## One rule: the exit code is not the verdict

Several runners exit 0 after printing a failure. Every full-SoC bench therefore
ends by printing a marker line, and a run passes only if that line is present:

```
EXIT SUCCESS
```

The simulated program reaches this by writing an exit value of zero to the SoC
controller, through the real bus. The `mosaic flow-runner` command requires the
marker at the start of a line and treats its absence as a failure even when the
process exits 0. The regression sweep requires exit status 0 and the marker; for
the full-SoC steps other than the seven eFPGA ones its marker also matches the
line a runner prints on failure, so there the exit status decides.

## What is covered today

A feature counts as tested only when a bench exercises it in simulation and
checks the result. Validating a configuration or rendering a template is not
that test.

| Feature | Test | What it shows |
|---|---|---|
| Ten of the fourteen cores, in the complete SoC | the `wake_*` and `titan_smp_*` steps of the regression sweep | Liveness. Every hart runs a few instructions from SRAM and must store its word before the bench prints `EXIT SUCCESS`. These programs are plain RV32I: they use neither the M or C extensions nor RV64, and take no trap. |
| QERV | `mosaic_sci_wakeloop`, `mosaic_sci_cocotb` | Dormancy, wake and execution in the generated CPU subsystem, not in the complete SoC. |
| Bus fabrics `obi`, `log`, `floonoc` | `wake_obi`, `wake_log`, `wake_floonoc`, `titan_smp_*` | Hart access to SRAM, the TDU and the SoC controller. The flash window and a user peripheral are reached on `obi` only. |
| TDU | `tdu_soc_cocotb`, the wake and `titan_smp_*` steps, `firmware_7hart` | Wake, and a task queue of up to three entries. A full queue of eight, the TDU interrupt, and parking a hart then waking it again are not tested. |
| Boot by executing in place from SPI flash | `firmware_7hart`, `generic_boot_blocka` | The boot ROM hands off to the flash and the orchestrator runs there, against a behavioural flash model. |
| UART | `uart_bringup_blocka` | On Block A only: polled transmit, and receive through the internal loopback. The receive pin and the interrupts are not tested. |
| iDMA | `idma_cocotb` | Copies as a block against a testbench memory. No program drives it in the complete SoC. |
| eFPGA fabric, alone | `efpga_fabric` | A fabric of 64 LUT4 is configured with the real bitstream of an 8-bit counter and matches the counter's RTL for 600 cycles, in Icarus and in Verilator; in each simulator six faulty configurations must each fail for the reason expected of it. See [efpga.md](efpga.md). |
| eFPGA fabric as a bus peripheral and a worker | `efpga_wrapper`, `efpga_powerup`, `efpga_diff`, `efpga_equiv`, `efpga_soc`, `efpga_design`, `efpga_log`, `efpga_floonoc`, `efpga_serv`, `efpga_medium`, `efpga_task`, `efpga_irq`, `efpga_blocka`, `efpga_synth`, `efpga_custom` | Loading, unloading, isolation, the bus timeout, tasks from the TDU and the design's interrupt, in the wrapper alone and in the complete SoC. Any user design can be checked against its own RTL, and proved equal to it. What each step shows is in [status.md](status.md#what-is-proven-and-how). |

What has no test yet is listed under
[Known defects and gaps](status.md#known-defects-and-gaps), and the tests to
write are in [roadmap.md](roadmap.md).

## Testbench tiers under `tb/`

| Directory | What is tested | Simulator | Entry point |
|---|---|---|---|
| `hw/tdu/tb/` | the TDU and the CLINT alone, at register level | Verilator | testbench sources `tdu_tb.sv`, `mosaic_clint_tb.sv`; no script runs them |
| `tb/tdu/soc/` | the TDU at its SoC address, through the always-on peripheral bus tap | cocotb + Verilator | `tb/tdu/soc/cocotb/run.sh` |
| `tb/idma/` | the iDMA wrapper: 1D, 2D and 3D copies, stream ownership, interrupt | cocotb + Verilator | `tb/idma/cocotb/run.sh` |
| `tb/log_xbar/` | the logarithmic bus fabric | Verilator | `tb/log_xbar/run.sh` |
| `tb/floonoc/` | the OBI and AXI bridges, then the generated network on chip | cocotb + Verilator | `tb/floonoc/cocotb/run.sh`, `tb/floonoc/cocotb/run.sh stage2` |
| `tb/tl_obi/` | the TileLink to OBI bridge used by Rocket and BOOM | Verilator | `tb/tl_obi/run.sh` |
| `tb/sci/<core>/` | one SCI wrapper with its core: dormancy, wake, execution | Verilator | `tb/sci/<core>/run.sh` (serv, fazyrv, picorv32, hazard3) |
| `tb/efpga/` | a generated eFPGA fabric alone, configured with a real bitstream; then the wrapper that makes it a bus peripheral and a worker of the TDU, with the bench as bus master and as the TDU ([efpga.md](efpga.md)); the wrapper out of power-up, with a stand-in for the fabric whose outputs toggle at random; with `EFPGA_NETLIST`, the first two on the hardened fabric macro, in Verilator only (`efpga_netlist`, [efpga.md](efpga.md#hardening-for-gf180mcu)); any design bound by the shell against its own RTL on the fabric, with random stimulus (`efpga_diff`, [efpga.md](efpga.md#a-design-against-its-rtl)) | Icarus Verilog and Verilator | `tb/efpga/run.sh`, `tb/efpga/run_wrapper.sh`, `tb/efpga/run_powerup.sh`, `tb/efpga/run_diff.sh` |
| `tb/mosaic/` | the generated `cpu_subsystem` with three serial cores and per-hart memories | Verilator; cocotb for the wake loop | `tb/mosaic/run.sh`, `tb/mosaic/cocotb/run.sh` |
| `tb/mosaic_soc/` | the complete generated SoC | Verilator | see below |
| `tb/gls/` | the placed-and-routed netlist | Icarus Verilog | `tb/gls/run_gls.sh` |

cocotb is a Python testbench framework that drives a simulator.

## Full-SoC benches

Each runner in `tb/mosaic_soc/` generates the RTL for the configuration named by
the `MOSAIC_CFG` environment variable, builds firmware, builds a Verilator model
of the whole SoC inside X-HEEP's test harness, and runs it.

| Runner | Flow name | What it proves |
|---|---|---|
| `run_generic.sh` | `tb-soc-generic` | Works for any configuration. Reads the generated `boot_images.json`, builds one liveness image per boot slot, wakes every worker through the TDU, and prints `EXIT SUCCESS` only after every configured hart has written its own value `hart + 1` to its sentinel word. |
| `run.sh` | `tb-soc-wake` | The three-hart wake demonstration: the `titan` boots from the boot ROM, wakes two workers through the TDU, each worker runs its own program and reports. |
| `run_titan.sh` | `tb-soc-titan` | Four `titan` harts as a symmetric multiprocessor running one program that branches on the hart identifier. |
| `run_fw.sh` | `tb-soc-fw` | The deployable firmware image on the default seven-hart design, loaded only through the SPI flash model: boot ROM hand-off, execution in place, worker image copy with checksum, TDU dispatch. With `EFPGA_DESIGN=<design>.v`, on a design with `soc.efpga`, the user design compiled for the fabric and loaded at cold boot, and with `EFPGA_TEST=<test>.c` the user's C check of it; with `WARM_REBOOTS=1` again after a reset that keeps power, through its unload (sweep step `efpga_design`, with `tb/efpga/shell_regs.v` and `shell_regs_test.c`, and without a reboot on the LOG and FlooNoC buses with a SERV hart 0, `efpga_log`, `efpga_floonoc` and `efpga_serv`; on the 8x8 preset with `shell_regs16.v` and `shell_regs16_test.c`, on its 16 pads, `efpga_medium`; [efpga.md](efpga.md#a-users-design)); with `EFPGA_MORE=<design>.v ...`, more designs whose streams the check holds in flash, and loads at run time (`efpga_swap`, `shell_regs.v` swapped for `tb/efpga/alu_regs.v` and back by `swap_test.c`, with one warm reboot); with `tb/efpga/task_count.v` and `task_count_test.c`, tasks given to the fabric through the TDU (`efpga_task`, [efpga.md](efpga.md#as-a-worker-of-the-tdu)); with `tb/efpga/irq_job.v` and `irq_job_test.c`, the design's interrupt through the PLIC, which wakes TITAN from `wfi` (`efpga_irq`, [efpga.md](efpga.md#the-designs-interrupt)). |
| `run_uart.sh` | (sweep only) | The UART of a design whose only peripheral is the UART. |
| `run_efpga.sh` | (sweep only) | The wake-demonstration SoC generated with `soc.efpga`: hart 0 loads a bitstream through the wrapper's registers, uses the user design in its window, unloads it and loads it again; then the production firmware boots from flash past a stream its loader refuses, and into a user's check that must report its value. Seven firmware runs, five of which must fail with a named exit value ([efpga.md](efpga.md)). |

Run one directly or through the tool:

```bash
MOSAIC_CFG=configs/mosaic_picorv32.yaml tb/mosaic_soc/run_generic.sh

./mosaic flow-runner run mosaic-gen-config --config configs/mosaic_picorv32.yaml
./mosaic flow-runner run tb-soc-generic    --config configs/mosaic_picorv32.yaml
```

`./mosaic flow-runner list` prints all 25 registered flows. A flow run outside a
Nix shell enters `nix develop .#sim` by itself, except the hardening flows, the
Python suite and gate-level simulation.

## The regression sweep

`scripts/run_sweep.sh` runs every suite in sequence: the Python suite, the
`tb-matrix` validation tier, the subsystem benches, the wrapper benches, the
30 eFPGA steps, the wake demonstration on each fabric and for each wrapped
core, the multiprocessor demonstration on each fabric, the firmware run, and
the Block A checks including gate-level simulation. It has 63 steps. Thirteen of
them run only when named. `efpga_netlist` hardens the fabric of `small`, times
it and the bench designs at nine corners and simulates its netlist, about 4
hours. `efpga_diff_netlist`, after it, checks the example designs against their
RTL on that netlist, 25 minutes. `efpga_block`, after it, hardens the wrapper with that macro as one block,
times the designs on that layout and simulates its netlist, about 1 hour.
`efpga_block_soc` does the same with Block A's SoC around the macro
(`configs/mosaic_block_efpga.yaml`), and `efpga_chip` with that SoC as a chip
in its own GF180MCU pad ring. On the measured 11.8 GB host, Magic DRC needed
6 GB for about an hour; KLayout DRC needed a 16 GB swap file, peaked at 9 GB
and took about five hours. Extraction and LVS took about twelve minutes,
peaking at 3 GB and 1 GB respectively. The layout and its signoff took
about 9 hours, and the netlist bench 4 hours 15 minutes. `efpga_timed`, after `efpga_netlist` and `efpga_block_soc`, runs the
one command on a user's design with that macro and layout, which times it before
it runs at the least division of the fabric's clock it passes at, runs a chain
of 24 LUTs that needs more than four cycles, and requires a design too slow at
32 MHz with one cycle in four to be refused, about an hour. `efpga_delays`,
after `efpga_netlist`, gives each pip of that macro its delay at the slow corner
(`efpga_gen.py --delays`, about 7 minutes). It then runs `task_count` placed and
routed by them, timed on the macro, in the demonstration SoC, and fails if
nextpnr's estimate between flip-flops is faster than the STA's
([efpga.md](efpga.md#delays-for-nextpnr)), about 70 minutes in all.
`efpga_custom` checks the two designs that use the DSPs and the RegFiles of a
[custom fabric](efpga.md#a-custom-fabric), and that `small` refuses both by
naming the cell it lacks. `efpga_custom_nine`, run only when named, checks and
proves all nine example designs on that fabric, about two hours, and
`efpga_custom_soc`, also only when named, boots the SoC of
`configs/mosaic_efpga_custom.yaml` with each of those two designs.
`efpga_multi`, also only when named, boots two different fabrics at once in
one SoC, `small` and that custom fabric, and checks that each works alone
([efpga.md](efpga.md#several-fabrics)), about 2 hours 40 minutes;
`efpga_multi_log` and `efpga_multi_floonoc` do the same on the LOG and FlooNoC
buses. Each
step has a success marker that must
appear in its log, and the script exits non-zero if any step fails. A step whose
input is not in this checkout exits 77 and is reported as `SKIP`, never as a
pass: `gls_blocka` does when Block A's run holds no netlist, as in a clone.

```bash
scripts/run_sweep.sh --list                 # print the step names
scripts/run_sweep.sh --only wake            # steps whose name matches
scripts/run_sweep.sh --only efpga_netlist   # a step run only when named, in full
scripts/run_sweep.sh                        # everything else; logs under build/sweep/
```

The gate-level step, `efpga_synth`, `efpga_netlist`, `efpga_block`, `efpga_block_soc`, `efpga_chip`, `efpga_timed` and `efpga_delays` need the GF180MCU PDK
clone on disk (`make -C flow/librelane clone-pdk`), the gate-level step also a
hardened run; see below. The `efpga_*` steps enter `nix develop .#efpga` by themselves, and
the first entry downloads its Python environment from PyPI
([reproducing.md](reproducing.md#the-efpga-shell)); `efpga_synth` also enters
`nix develop .#physical`, `efpga_netlist` both `.#fabric` and `.#physical`, and
`efpga_block`, `efpga_block_soc`, `efpga_chip` and `efpga_timed` `.#physical`,
and `efpga_delays` `.#fabric` and `.#physical`.
`efpga_block_soc` and `efpga_chip` run `flow/librelane/scripts/efpga_harden.sh`,
which generates the bundle of `configs/mosaic_block_efpga.yaml` first when none
matches the current sources (a change to the generator or under `flow/` moves
them); before 2026-11-27 the steps stopped at once with `no bundle of
configs/mosaic_block_efpga.yaml for these sources`. `./mosaic efpga harden` runs
the same script after `./mosaic flow-preflight efpga`'s checks.

### Every night

`scripts/nightly.sh` runs the sweep's default steps once a night, from a
systemd user timer, in its own unit:

```bash
scripts/nightly.sh install           # the timer, every night at 02:30
scripts/nightly.sh status            # the timer, a run in progress, the last nights
scripts/nightly.sh run [--only RE]   # one guarded sweep now
scripts/nightly.sh units             # the unit files install writes
scripts/nightly.sh uninstall         # the timer; build/nightly/ stays
```

Each night writes `build/nightly/<date>_<time>/`: the sweep's logs and
`results.tsv`, and a `REPORT` whose first line is the verdict (`NIGHTLY PASS`,
`FAIL`, `SKIPPED` or `STOPPED`, followed by the steps the sweep skipped).
A skipped step neither passes nor fails. The `REPORT` also lists the steps that passed
the previous night and fail now, and those fixed since. It names the commit
and how many files were uncommitted, because the sweep tests the tree as it
is. It also names any file that changed while the sweep ran.
`build/nightly/latest` is the last night, `history.tsv` one line per night,
and a failure or a stop sends a desktop notification. Fourteen nights are
kept.

The machine is the one people work on, so the sweep stays out of their way:

| Guard | What it does |
|---|---|
| Before it starts | it does not start while a sweep, a simulator, a synthesis, nextpnr or a physical flow runs, or with under 8 GiB of memory and swap or 20 GiB of disk free |
| While it runs | it stops, keeping the steps it ran, when OpenROAD, KLayout, Magic, Netgen or another sweep starts outside its unit, when memory and swap fall under 2 GiB, or after 8 hours (the first full pass, 2026-11-30, took 4 h 53 min, of which `efpga_medium` took 2 h 4 min; the pass of 2026-12-17, with `efpga_swap` and `efpga_custom`, took 5 h 56 min); the unit's cgroup ends every process it started |
| Priority | nice 19, idle I/O, `OOMScoreAdjust=1000`: a shortage kills the sweep first |
| PDKs | `PDK_ROOT` and `PDK` are unset; the opt-in steps never run |
| Where it writes | `build/nightly/` and the build directories the steps always use |

A user timer runs while its user is logged in (`loginctl enable-linger` makes
it run without a login), and a night the machine is off or asleep is not made
up at boot. On 2026-11-28, `run` passed six steps in 9 minutes. Every
process of the unit ran at nice 19 and idle I/O with an OOM score of 1000,
and none had `PDK_ROOT`. It refused to start while a process named `yosys`
ran, and stopped 18 s after one named `klayout` started, leaving no process
in its cgroup.

The first night, 2026-11-29, ran the 47 default steps in 268 minutes:
41 passed, and 6 failed. None of the six failures was in a design:

- Four FlooNoC steps: the `.venv` numpy could not load `libstdc++`.
  Since then the sim shell gives `floogen` the libraries in `MOSAIC_FLOOGEN_LIBS`.
- `idma_cocotb`: the bench read two generated packages from places in the
  tree that no generator writes any more. It now generates them itself.
  Its build then took 3 h 44 min. Nearly all of that went on one 4,000-line
  constructor that Verilator writes for cocotb, which nix's compiler wrapper
  builds at `-O2`. At `-O0` the step takes 2 minutes.
- `gls_blocka`: this checkout has no Block A netlist. That step is now a
  `SKIP`.

The second night, 2026-11-30, passed 46 steps and skipped `gls_blocka`, in
293 minutes. `idma_cocotb` took 118 s.

## tb-matrix: coverage of the design space

The shipped configurations are examples. `tb-matrix` tests the space the
generator accepts. It derives 11 axes from the core registry (topology shape,
orchestrator core, worker core, second worker, counts, instruction-set and
parameter variants, bus, scheduler mode, SRAM size, peripheral set) and builds:

- a **pairwise covering array**: a set of configurations in which every legal
  pair of values of every two axes appears at least once. It currently has 248
  configurations. Pairs that no legal configuration can contain are reported as
  blocked, each with the rule that blocks it (68 at present), never dropped
  silently;
- a **curated simulation set** of 30 configurations: every core as a woken
  worker, each fabric with each port shape, and the corner cases.

Each configuration then passes through tiers of increasing cost:

```bash
./mosaic tb-matrix axes                      # the derived axes
./mosaic tb-matrix plan --tier render        # list the configurations
./mosaic tb-matrix run --tier validate       # schema check, seconds for all
./mosaic tb-matrix run --tier render --limit 20   # generate RTL for each
./mosaic tb-matrix run --tier sim --limit 5       # run_generic.sh on each
./mosaic tb-matrix report
```

Results accumulate in `build/tb_matrix/report.json`, and a rerun skips what
already passed. The `validate` tier covers all 248 configurations; the `sim`
tier covers the 30 curated ones. A failure in the report is a defect in the
generator for a combination nobody had tried.

## Gate-level simulation

Gate-level simulation (GLS) runs the netlist produced by place and route, with
the PDK's own cell models, instead of the RTL. `tb/gls/run_gls.sh` boots the
netlist from a behavioural SPI flash model and observes only the pins of the
delivery wrapper: no memory is preloaded and no internal signal is forced.

```bash
GLS_RUN=flow/librelane/experimental/runs/<tag> tb/gls/run_gls.sh
./mosaic gls-triage flow/librelane/experimental/runs/<tag>
```

It needs the run's `final/` netlist and the PDK clone, neither of which is in
version control, so it can be run only after a hardening run on the same
machine. Without `GLS_RUN` it reads Block A's run, of which this repository
holds only `final/metrics.json`; it then exits 77, which the sweep reports as
`SKIP`.

What it does and does not establish:

- It is a functional check. The GF180MCU cell models cannot be timing-annotated
  under Icarus, so the runner refuses `--sdf` rather than run without delays and
  call the result timing-annotated. Timing is established by static timing
  analysis at nine corners.
- Flip-flops without reset start with a deposited value, from a per-design list
  written by `tb/gls/gen_powerup_init.py`. Without it the unknown state
  propagates and the netlist never fetches an instruction.
- A pass is reported in the run's metrics but is not one of the signoff hard
  checks.

Details are in `tb/gls/README.md`. `gls-triage` reads a GLS log and states what
the verdict can support.

Equivalence checking between the netlist and the RTL is wired as the `lec` flow
(`flow/librelane/scripts/run_lec.sh`, using kepler-formal). It does not yet
produce a usable verdict on these designs.

## The Python suite

```bash
make venv                                  # once
make test                                  # or:
python3 -m pytest test/test_mosaic_gen -q
```

`.github/workflows/python.yml` runs `make venv` and `make test` on every push
and pull request, on Ubuntu 24.04 with Python 3.13. The simulations and the
flows need the pinned nix shells and hours, so they stay in
`scripts/run_sweep.sh`.

The suite covers configuration validation, template rendering, the software
layout, the harness gates, the physical models, the evidence parsers, and the
eFPGA generator's tool pins, PDK isolation and frame order (with fake tools:
no test runs FABulous). On
2026-11-28 this tree gave **2057 passed and 94 skipped** outside `nix develop
.#sim`, where the pinned Verilator is missing and one test more is skipped. Most skipped
tests need hardening run trees or a PDK clone that are not in version control.
One is skipped when no `riscv64-unknown-elf-gcc` is on the host, and
`test_socview.py` adds one test per bundle under `build/mosaic/` whose
configuration file is unchanged (56 here), so the counts depend on the
machine.
Tests marked `slow` build or run an RTL simulator.

Run one file while working:

```bash
python3 -m pytest test/test_mosaic_gen/test_bus_types.py -q
```
