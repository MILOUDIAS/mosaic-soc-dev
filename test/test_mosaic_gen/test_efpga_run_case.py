# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
"""run_case in tb/efpga/common.sh, the verdict of every run of the eFPGA benches
(run.sh, run_wrapper.sh, run_powerup.sh, run_block.sh, run_diff.sh), given each
way a simulation can end. A run_case that took a crash, a time-out or a verdict
printed beside another for the expected result would pass every bench and its
negative controls with them."""
from __future__ import annotations

import subprocess

import pytest

from harness.core import REPO_ROOT


def _run_case(tmp_path, want, body, timeout=None):
    """run_case <sim> <case> <want> bash -c <body>; returns (its line, FAILED)."""
    script = (f'REPO="{REPO_ROOT}"\nsource "{REPO_ROOT}/tb/efpga/common.sh"\nOBJ="{tmp_path}"\n'
              + (f"RUN_TIMEOUT={timeout}\n" if timeout else "")
              + f'run_case sim case {want} bash -c {body!r}\necho "FAILED=$FAILED"\n')
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                         cwd=REPO_ROOT, timeout=60).stdout
    return out.splitlines()[0], out.splitlines()[-1] == "FAILED=1"


@pytest.mark.parametrize("want,body,line,failed", [
    # the bench's own verdicts
    ("pass", "echo 'TB PASS x'", "ok     sim_case: pass", False),
    ("output_mismatch", "echo 'TB FAIL reason=output_mismatch t=5'; exit 1",
     "ok     sim_case: output_mismatch", False),
    # a control that fails for another reason than its own
    ("output_mismatch", "echo 'TB FAIL reason=timeout t=5'; exit 1",
     "WRONG  sim_case: wanted output_mismatch, got timeout", True),
    # a pass where a failure was wanted: the control proves nothing
    ("output_mismatch", "echo 'TB PASS x'", "WRONG  sim_case: wanted output_mismatch, got pass", True),
    # exit 0 without the pass line, or with a failure beside it
    ("pass", "echo done", "WRONG  sim_case: wanted pass, got crash", True),
    ("pass", "echo 'TB PASS x'; echo 'TB FAIL reason=late'", "WRONG  sim_case: wanted pass, got crash", True),
    # a simulator that dies (Verilator's DIDNOTCONVERGE ends with exit 1, and no TB FAIL)
    ("output_mismatch", "echo '%Error-DIDNOTCONVERGE'; exit 1",
     "WRONG  sim_case: wanted output_mismatch, got crash", True),
    ("pass", "kill -SEGV $$", "WRONG  sim_case: wanted pass, got crash", True),
])
def test_each_ending_of_a_run(tmp_path, want, body, line, failed):
    got, is_failed = _run_case(tmp_path, want, body)
    assert got.startswith(line), got
    assert is_failed is failed


def test_a_run_past_its_time_limit_is_a_crash(tmp_path):
    """A configuration that oscillates in zero simulated time never reaches the
    bench's own watchdog."""
    got, failed = _run_case(tmp_path, "pass", "sleep 5; echo 'TB PASS x'", timeout=1)
    assert got.startswith("WRONG  sim_case: wanted pass, got crash (exit 124)") and failed
