# MOSAIC-SoC

MOSAIC-SoC turns one YAML file into a heterogeneous multi-core RISC-V system on
chip. You choose the cores, memory, bus and peripherals; it generates the RTL,
boot images, a testbench and the inputs of a GF180MCU physical design flow.

**[Read the documentation](https://mosaiclab-org.github.io/mosaic-soc/)**

```yaml
soc:
  name: my_soc
  pdk: gf180mcu
  cores:
    - {ip: cv32e20, isa: rv32emc, count: 1, role: titan}                    # boots first
    - {ip: serv, isa: rv32i, count: 2, role: nano, boot_addr: 0x2000}       # woken workers
  memory: {sram_kb: 32, boot_rom_kb: 2}
  bus: obi
  scheduler: {tdu: true, mode: dynamic}
  peripherals: [uart, gpio, timer]
```

## Features

- Fourteen registered RISC-V cores, from bit-serial SERV to BOOM, mixed on one bus
- Three bus fabrics: an OBI crossbar, a logarithmic interconnect and a FlooNoC
  network on chip
- A hardware Task Dispatch Unit that wakes worker cores and hands them tasks
- An optional embedded FPGA, programmed with your own Verilog
- A command-line tool, `./mosaic`, also available to AI coding agents over MCP

## Quick start

You need Linux, git, Python 3.10 or later, and [Nix](https://nixos.org/) with
flakes enabled. The first `nix develop` takes about ten minutes.

```bash
git clone https://github.com/mosaiclab-org/mosaic-soc
cd mosaic-soc
nix develop .#sim
make venv
./tutorial/run_all.sh
```

This generates a three-core SoC and simulates it. It worked if the output
contains `EXIT SUCCESS`. Continue with
[Getting started](https://mosaiclab-org.github.io/mosaic-soc/getting-started/) to
build your own.

## Status

Two-core SERV designs, with and without the embedded FPGA, have layouts that pass
signoff on GF180MCU. Nothing has been fabricated. Most other configurations are
RTL and simulation only, and some features have no test yet:
[Status](https://mosaiclab-org.github.io/mosaic-soc/status/) lists what is proven
and what is not.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). AI coding agents should read
[AGENTS.md](AGENTS.md). The documentation's source is in [docs/](docs/) and
[tutorial/](tutorial/).

## Licence

MOSAIC-SoC is a fork of [X-HEEP](https://github.com/x-heep/x-heep). Its own files
are licensed under `Apache-2.0 WITH SHL-2.1` ([LICENSE](LICENSE)); vendored code
keeps its own licence ([UPSTREAM.md](UPSTREAM.md), [NOTICE](NOTICE)).
