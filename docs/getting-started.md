# Getting started

This page goes from a clone to a simulated SoC, then to a configuration of your
own.

## Requirements

You need:

- Linux and git;
- [Nix](https://nixos.org/) with flakes enabled, which provides the pinned
  simulation tools (Verilator 5.050, a bare-metal RISC-V GCC, Icarus Verilog,
  cocotb);
- Python 3.10 or later, for the virtual environment that holds the generator's
  dependencies.

The simulation runners accept Verilator 5.050 and refuse any other version, so
a system Verilator is not a substitute. The first `nix develop .#sim` builds
Verilator, which takes about ten minutes. Working without Nix is described in
[the tutorial](../tutorial/01-generator.md) and
[reproducing.md](reproducing.md).

## Simulate the tutorial SoC

```bash
git clone https://github.com/mosaiclab-org/mosaic-soc
cd mosaic-soc
nix develop .#sim
make venv
./tutorial/run_all.sh
```

The script validates the tutorial configuration
(`tutorial/configs/tutorial_soc.yaml`, three harts), renders its topology
diagram, generates the RTL, and simulates the complete SoC. It stops at the
first stage that fails. A successful run ends with these lines:

```text
### RESULT: EXIT SUCCESS — all 3 configured harts executed ✓
### Tutorial complete
### Topology: build/tutorial/tutorial_soc_topology.html
```

`EXIT SUCCESS` means that the orchestrator booted, woke both workers through
the TDU, and every hart wrote its own value to its sentinel word. It says
nothing about the physical flow. The [tutorial](../tutorial/README.md) walks
through the same steps one at a time.

## Describe your own SoC

This is `configs/mosaic_efpga_demo.yaml` with its comments removed. It describes
three cores of three different kinds and an eFPGA fabric:

```yaml
soc:
  name: mosaic_efpga_demo
  pdk: gf180mcu
  cores:
    - ip: cv32e20
      isa: rv32emc
      count: 1
      role: titan
    - ip: fazyrv
      isa: rv32i
      chunksize: 8
      count: 1
      role: atlas
      boot_addr: 0x1000
    - ip: serv
      isa: rv32i
      count: 1
      role: nano
      boot_addr: 0x2000
  memory:
    sram_kb: 32
    boot_rom_kb: 2
  dma: idma
  bus: obi
  scheduler:
    tdu: true
    mode: dynamic
  peripherals:
    - uart
    - gpio
    - timer
    - spi
  efpga:
    preset: small
```

A *hart* is one hardware thread; every core here has exactly one. The `role`
says how a hart leaves reset. The `titan` is the orchestrator: it runs from
reset and boots from the boot ROM. `atlas` and `nano` harts are workers: they
stay dormant until the orchestrator wakes them.

`efpga` adds an eFPGA fabric, `small` (4x4, 64 LUT4, 8 pads) or `medium`
(8x8, 384 LUT4, 16 pads), as a bus peripheral: its registers at `0x200C_0000`,
the user design's window at `0x5000_0000`, and its interrupt as a source of the
PLIC. With the TDU it is also a worker slot after the harts. Leave the key out
for a SoC without one; `configs/mosaic_wake_demo.yaml` is this SoC without it.
See [efpga.md](efpga.md).

[configuration.md](configuration.md) lists every key and its allowed values.

## Generate and simulate it

Copy a shipped configuration from `configs/`, edit it, and run two commands
inside the simulation shell:

```bash
make mosaic-gen MOSAIC_CFG=configs/mosaic_wake_demo.yaml
MOSAIC_CFG=configs/mosaic_wake_demo.yaml tb/mosaic_soc/run_generic.sh
```

The first writes the bundle to `build/mosaic/mosaic_wake_demo-<hash>/`. The
second builds one small program per boot image, builds a Verilator model of the
whole SoC, wakes every worker, and prints `EXIT SUCCESS` only after every
configured hart has reported. A run passes only if that line is present; the
exit code alone is not the verdict.

### What was generated

Everything generated goes into one directory, called a bundle:

```
build/mosaic/<name>-<hash>/
    manifest.json            the inputs this bundle was generated from
    generated/hw/            the rendered RTL
    generated/sw/            linker scripts, start-up code, memory-map headers,
                             and boot_images.json (which image each hart runs)
    generated/tb/            the testbench
```

The hash covers the configuration and the contents of the source directories,
so the directory name identifies its inputs and two configurations never
overwrite each other. `build/` is not version controlled.

## The mosaic command line

`./mosaic` wraps the operations of this repository behind commands that
validate their inputs and return a structured result. It runs from the
repository root with no install.

```bash
./mosaic config-author validate configs/mosaic_wake_demo.yaml   # check a configuration
./mosaic topo-viz check configs/mosaic_wake_demo.yaml           # checks on the derived design
./mosaic topo-viz render configs/mosaic_wake_demo.yaml -o build/topology.html
./mosaic flow-runner list                                       # the 25 registered flows
./mosaic flow-runner run tb-soc-generic --config configs/mosaic_wake_demo.yaml
./mosaic doctor                                                 # tools against the pinned versions
```

Put `--json` before the command to get the result as a JSON object; the exit
status is 1 when the result is not ok. `.venv/bin/python -m pip install -e .`
installs the same tool as the console script `mosaic`.

There is also a path from a text request to a configuration. It uses a fixed
grammar, not a language model:

```bash
./mosaic soc-from-prompt plan "one cv32e20 controller, two picorv32 workers, 64KB sram, tdu, a uart"
```

[agent-harness.md](agent-harness.md) lists every command.

### Web viewer

```bash
./mosaic web serve
```

builds a read-only site showing the configurations, the hardening runs and the
waivers, and serves it on `127.0.0.1:8765`. `./mosaic web build` writes the
site without serving it.

### Use from an AI coding agent

The same commands are offered to AI coding agents as typed tools through a
Model Context Protocol (MCP) server. MCP is the interface an agent host uses to
call external tools.

```bash
./mosaic install --host claude        # prints the host configuration; also codex, opencode, omp
./mosaic install --host claude --write
./mosaic mcp-server                   # the server itself, on standard input and output
./mosaic approve physical --minutes 60
```

Each request has a *scope*, which names the furthest kind of action it may
take (for example `analysis`, `config`, `simulation` or `physical`); the user
sets the allowed scopes in the host configuration as `MOSAIC_SCOPES`, and the
default leaves out `integration` and `physical`. Within a scope, the tools
enforce an order: RTL generation is refused until the configuration has passed
the topology check, and a simulation is refused until generation has passed.
Actions that cost hours or write lasting evidence need an approval token from
`./mosaic approve`, which runs only from a terminal, so an agent cannot grant
its own approval.

The agent contract is [AGENTS.md](../AGENTS.md). The skill cards in
`.claude/skills/` describe each command, and the Claude Code plugin is in
`plugins/mosaic/`.

## Where to go next

- [The tutorial](../tutorial/README.md) explains each stage of the script above.
- [Architecture](architecture.md) describes the SoC that was generated.
- [Physical flow](physical-flow.md) takes a design from RTL to a layout.
- [Status](status.md) says what is proven and what is not.
