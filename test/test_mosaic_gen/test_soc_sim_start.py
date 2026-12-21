# Copyright 2026 MOSAIC-SoC Contributors
# Solderpad Hardware License, Version 2.1, see LICENSE.md for details.
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
"""How a full-SoC simulation starts, and what its runners call a pass.

TITAN's reset is a power-manager flop that Verilator starts at 0, and TITAN's
clock runs only after that reset rises. Without an edge at time 0 its
asynchronous-reset flops never reset: a cv32e20 TITAN booted in user mode,
trapped at its first CSR access and booted the SoC a second time.
"""

import re
import subprocess

import pytest

from harness.core import REPO_ROOT

RUNNERS = ["run", "run_efpga", "run_fw", "run_generic", "run_titan", "run_uart"]


def _verilator_command(script: str) -> str:
    lines = script.splitlines()
    start = next(i for i, l in enumerate(lines) if "--top-module tb_top" in l)
    end = start
    while lines[end].rstrip().endswith("\\"):
        end += 1
    return "\n".join(lines[start : end + 1])


@pytest.mark.parametrize("runner", RUNNERS)
def test_every_full_soc_build_gives_verilator_its_start_up_edges(runner):
    script = (REPO_ROOT / f"tb/mosaic_soc/{runner}.sh").read_text()
    assert "--x-initial-edge" in _verilator_command(script)


def test_the_fusesoc_verilator_target_gives_its_start_up_edges():
    assert "'--x-initial-edge'" in (REPO_ROOT / "mosaic_soc.core").read_text()


@pytest.mark.parametrize("runner", RUNNERS)
def test_every_runner_judges_its_log_with_mosaic_sim_passed(runner):
    script = (REPO_ROOT / f"tb/mosaic_soc/{runner}.sh").read_text()
    assert re.search(r"mosaic_sim_passed \"\$HERE/sim[^\"]*\.log\"", script)


@pytest.mark.parametrize(
    "log, passed",
    [
        ("EXIT SUCCESS\n", True),
        ("Illegal instruction (hart 0) at PC 0x400009bc: 0xf14027f3\nEXIT SUCCESS\n", False),
        ("EXIT FAILURE: 12\n", False),
    ],
)
def test_an_illegal_instruction_fails_a_run_that_reached_exit_success(tmp_path, log, passed):
    path = tmp_path / "sim.log"
    path.write_text(log)
    rc = subprocess.run(
        ["bash", "-c", 'source tb/tools.sh; mosaic_sim_passed "$1"', "-", str(path)],
        cwd=REPO_ROOT,
    ).returncode
    assert (rc == 0) is passed
