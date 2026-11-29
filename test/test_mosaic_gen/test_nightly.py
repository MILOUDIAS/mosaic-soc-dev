# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
"""scripts/nightly.sh: the sweep once a night, out of the way of the machine's
owner. Its guards are exercised on the machine (docs/verification.md); these
check what must hold wherever the suite runs, including inside the nightly
sweep's own pytest step."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from harness.core import REPO_ROOT

SCRIPT = REPO_ROOT / "scripts/nightly.sh"


def nightly(*args, **env):
    return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True,
                          env={**os.environ, **env})


def test_a_sweep_runs_only_in_its_own_unit_and_never_inside_another():
    """A stopped sweep ends every process of its cgroup, so in a terminal's it
    would end the terminal; and the nightly's pytest runs in the nightly's."""
    r = nightly("sweep", MOSAIC_NIGHTLY_SWEEP="build/nightly/x")
    assert r.returncode == 2 and "inside the sweep" in r.stderr
    if "mosaic-nightly" not in Path("/proc/self/cgroup").read_text():
        r = nightly("sweep", MOSAIC_NIGHTLY_SWEEP="")
        assert r.returncode == 2 and "only in its own unit" in r.stderr


def test_the_units_keep_the_sweep_out_of_the_way():
    lines = nightly("units").stdout.splitlines()
    for line in ("Nice=19", "IOSchedulingClass=idle", "OOMScoreAdjust=1000",
                 "UnsetEnvironment=PDK_ROOT PDK", "Persistent=false", f"ExecStart={SCRIPT} sweep"):
        assert line in lines, line
