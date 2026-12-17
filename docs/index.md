# MOSAIC-SoC

MOSAIC-SoC reads one YAML file and writes a heterogeneous multi-core RISC-V
system on chip: its RTL, the linker scripts and boot images for its software, a
testbench, and the inputs of a GF180MCU physical design flow.

It is a fork of [X-HEEP](https://github.com/x-heep/x-heep), a single-core
microcontroller platform, extended to several cores of different kinds on one
bus.

## Start here

| I want to | Read |
|---|---|
| simulate an SoC for the first time | [Getting started](getting-started.md) |
| follow each step with its expected output | [Tutorial](../tutorial/README.md) |
| write a configuration | [Configuration reference](configuration.md) |
| choose or add a core | [Supported cores](cores.md) |
| understand the generated design | [Architecture](architecture.md) |
| put my own logic in the embedded FPGA | [eFPGA fabric](efpga.md) |
| run or read the tests | [Verification](verification.md) |
| harden a design into a layout | [Physical flow](physical-flow.md) |
| use the `mosaic` command or connect an AI agent | [Tool and agent harness](agent-harness.md) |
| match the pinned toolchain | [Reproducing results](reproducing.md) |

## How far each design has been taken

No fabricated silicon is claimed. The strongest result is a layout that passes
the signoff checks.

| Level | Designs |
|---|---|
| Signoff-clean on GF180MCU | Block A (two SERV harts), and the same SoC with an eFPGA, as a block and as a chip with its pad ring |
| Hardened, not qualified for tapeout | Block B (three SERV harts) and Block C (four) |
| RTL and simulation only | everything else; some features have no simulation test yet |

[Status](status.md) gives the evidence for each level and the known defects.
[Roadmap](roadmap.md) lists what is planned.
