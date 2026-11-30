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


def test_a_skipped_step_neither_passes_nor_fails_the_night(tmp_path):
    """Exit 77 is the sweep's SKIP: gls_blocka's when the checkout has no Block A
    netlist. A night with one passes and names it; a step that passed before and
    is skipped now is not newly failing."""
    for night, rows in (("2026-01-01_023000", "a\tPASS\t1s\tx\nb\tPASS\t1s\tx\n"),
                        ("2026-01-02_023000", "a\tPASS\t1s\tx\nb\tSKIP\t0s\tx\n")):
        (tmp_path / night).mkdir()
        (tmp_path / night / "results.tsv").write_text(rows)
    r = subprocess.run(["bash", "-c", 'eval "$(sed \\$d "$0")"; finish "$1" ""', str(SCRIPT),
                        str(tmp_path / "2026-01-02_023000")],
                       capture_output=True, text=True, env={**os.environ, "NIGHTLY_DIR": str(tmp_path)})
    assert r.stdout.strip() == "NIGHTLY PASS 1 steps, 1 skipped: b", r.stdout + r.stderr
    report = (tmp_path / "2026-01-02_023000/REPORT").read_text().splitlines()
    assert "newly failing, passed on 2026-01-01_023000: " in report


def test_gls_without_a_netlist_is_a_skip_and_a_named_run_without_one_fails(tmp_path):
    gls = REPO_ROOT / "tb/gls/run_gls.sh"
    if not list((REPO_ROOT / "flow/librelane/experimental/runs/blocka_signoff/final/pnl").glob("*.pnl.v")):
        env = {k: v for k, v in os.environ.items() if k not in ("GLS_RUN", "GLS_NETLIST")}
        r = subprocess.run(["bash", str(gls)], capture_output=True, text=True, env=env)
        assert r.returncode == 77 and r.stderr.startswith("SKIP: no netlist"), r.stderr
    r = subprocess.run(["bash", str(gls)], capture_output=True, text=True,
                       env={**os.environ, "GLS_RUN": str(tmp_path)})
    assert r.returncode == 2, r.stderr
