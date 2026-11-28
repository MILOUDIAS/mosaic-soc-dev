# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
"""A hardening resumed after a late failure (`mosaic efpga harden --resume`,
EFPGA_RESUME of efpga_block.sh): the layout is kept only when it was made from
the same inputs (flow/librelane/scripts/layout_inputs.py). On 2026-11-25 a
shutdown stopped the chip's netlist bench, and running it again meant a new
layout or running the bench by hand."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys

import pytest

from harness.core import REPO_ROOT
from harness.skills import efpga
from harness.skills.flow_preflight import Preflight

from test_efpga_cli import BLOCK_A, _Runner, _macro

_spec = importlib.util.spec_from_file_location(
    "layout_inputs", REPO_ROOT / "flow/librelane/scripts/layout_inputs.py")
li = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(li)


def _layout(tmp_path):
    """A configuration, a file list with one source and one include directory,
    a liberty and a macro, as efpga_block.sh has them before a layout."""
    (tmp_path / "inc").mkdir()
    (tmp_path / "inc/pkg.svh").write_text("`define A 1\n")
    (tmp_path / "inc/notes.txt").write_text("not a header\n")
    (tmp_path / "top.sv").write_text("module top; endmodule\n")
    (tmp_path / "config.yaml").write_text("DESIGN_NAME: top\n")
    (tmp_path / "filelist.yaml").write_text(
        f"VERILOG_FILES:\n- {tmp_path / 'top.sv'}\nVERILOG_INCLUDE_DIRS:\n- {tmp_path / 'inc'}\n")
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib/eFPGA__tt.lib").write_text("library (x) {}\n")
    macro = _macro(tmp_path)
    return [str(REPO_ROOT), str(tmp_path / "config.yaml"), str(tmp_path / "filelist.yaml"),
            str(tmp_path / "lib"), str(macro)]


def test_the_record_holds_each_kind_of_input(tmp_path):
    rec = li.inputs(*_layout(tmp_path))
    assert set(rec) == {"config", "sources", "headers", "libs", "macro", "flow"}
    assert len(rec["sources"]) == 1 and list(rec["headers"]) == ["0/pkg.svh"]
    assert list(rec["libs"]) == ["eFPGA__tt.lib"] and len(rec["macro"]) == 3
    assert "flow/librelane/scripts/efpga_block.sh" in rec["flow"]
    assert not any("/runs/" in p for p in rec["flow"])


@pytest.mark.parametrize("change,named", [
    (lambda t: (t / "top.sv").write_text("module top(input a); endmodule\n"), "sources: 1 of 1 files"),
    (lambda t: (t / "inc/pkg.svh").write_text("`define A 2\n"), "headers: 0/pkg.svh"),
    (lambda t: (t / "config.yaml").write_text("DESIGN_NAME: other\n"), "config"),
    (lambda t: (t / "lib/eFPGA__tt.lib").write_text("library (y) {}\n"), "libs: eFPGA__tt.lib"),
])
def test_any_change_of_an_input_is_named(tmp_path, change, named):
    args = _layout(tmp_path)
    before = li.inputs(*args)
    assert li.differences(before, li.inputs(*args)) == []
    change(tmp_path)
    assert li.differences(before, li.inputs(*args)) == [named]


def test_a_bundle_generated_again_for_the_same_rtl_keeps_the_layout(tmp_path):
    """Its directory is new, its headers the same."""
    args = _layout(tmp_path)
    before = li.inputs(*args)
    (tmp_path / "inc").rename(tmp_path / "inc2")
    (tmp_path / "filelist.yaml").write_text(
        f"VERILOG_FILES:\n- {tmp_path / 'top.sv'}\nVERILOG_INCLUDE_DIRS:\n- {tmp_path / 'inc2'}\n")
    assert li.differences(before, li.inputs(*args)) == []


def _resume_step(tmp_path, *, record, resume=True, metrics=True):
    """The layout step of efpga_block.sh, run with a stub run_signoff.sh."""
    script = (REPO_ROOT / "flow/librelane/scripts/efpga_block.sh").read_text()
    start = script.index("python3 flow/librelane/scripts/layout_inputs.py")
    step = script[start:script.index("\nfi\n", start) + 4]
    repo, config, filelist, libs, macro = _layout(tmp_path)
    work = tmp_path / "work"
    (work / "flow/librelane/scripts").mkdir(parents=True)
    (work / "flow/librelane/scripts/layout_inputs.py").symlink_to(
        REPO_ROOT / "flow/librelane/scripts/layout_inputs.py")
    exp = work / "flow/librelane/experimental"
    exp.mkdir()
    (exp / "run_signoff.sh").write_text(
        'mkdir -p "$(dirname "$0")/final_T" && echo laid-out > "$(dirname "$0")/laid_out"\n')
    (exp / "run_signoff.sh").chmod(0o755)
    if metrics:
        (exp / "runs/T/final").mkdir(parents=True)
        (exp / "runs/T/final/metrics.json").write_text("{}")
    out = tmp_path / "out"
    (out / "lib").mkdir(parents=True)
    (out / "lib/eFPGA__tt.lib").write_text((tmp_path / "lib/eFPGA__tt.lib").read_text())
    (out / "filelist.yaml").write_text((tmp_path / "filelist.yaml").read_text())
    if record is not None:
        (exp / "final_T").mkdir()
        (exp / "final_T/efpga_inputs.json").write_text(json.dumps(
            record(li.inputs(repo, config, str(out / "filelist.yaml"), str(out / "lib"), macro))))
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "python3").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')  # with PyYAML
    (bin_ / "python3").chmod(0o755)
    # PYTHONPATH: the macro record imports the harness from the working directory,
    # the repository in efpga_block.sh.
    env = {**os.environ, "PATH": f"{bin_}:{os.environ["PATH"]}", "REPO": repo, "PYTHONPATH": repo,
           "FLOW": str(work / "flow/librelane"), "OUT": str(out), "RUN": macro, "TAG": "T",
           "CONFIG": os.path.relpath(config, work / "flow/librelane")}
    env.pop("EFPGA_RESUME", None)
    if resume:
        env["EFPGA_RESUME"] = "1"
    proc = subprocess.run(["bash", "-c", 'set -euo pipefail\nfail() { echo "BLOCK FAIL tag=$TAG: $*"; exit 1; }\n'
                           + step], cwd=work, env=env, capture_output=True, text=True)
    return proc, (exp / "laid_out").exists(), exp


def test_resume_keeps_a_layout_made_from_the_same_inputs(tmp_path):
    proc, laid_out, _ = _resume_step(tmp_path, record=lambda r: r)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "### resuming: runs/T was laid out from these inputs" in proc.stdout
    assert not laid_out


@pytest.mark.parametrize("kwargs,reason", [
    ({"record": lambda r: {**r, "config": "0" * 64}}, "laid out from other inputs: config"),
    ({"record": None}, "records no inputs"),
    ({"record": lambda r: r, "metrics": False}, "nothing to resume"),
])
def test_resume_refuses_and_lays_out_nothing(tmp_path, kwargs, reason):
    proc, laid_out, _ = _resume_step(tmp_path, **kwargs)
    assert proc.returncode == 1 and reason in proc.stdout, proc.stdout + proc.stderr
    assert not laid_out


def test_a_layout_records_its_inputs(tmp_path):
    proc, laid_out, exp = _resume_step(tmp_path, record=None, resume=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert laid_out and (exp / "final_T/efpga_inputs.json").is_file()


# ── the command ──────────────────────────────────────────────────────
def test_harden_resume_keeps_the_run_and_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(efpga, "preflight", lambda *a, **k: Preflight(stage="efpga"))
    monkeypatch.setattr(efpga, "REPO_ROOT", tmp_path)
    (tmp_path / "flow/librelane/experimental/runs/T").mkdir(parents=True)
    r = _Runner()
    assert efpga.harden(config=BLOCK_A, tag="T", resume=True, runner=r).ok
    assert r.calls[0][1]["env"] == {"EFPGA_RESUME": "1"}


@pytest.mark.parametrize("kwargs,expect", [
    ({"tag": "no_such_run", "resume": True}, "no runs/no_such_run to resume"),
    ({"tag": "chip_efpga", "resume": True, "overwrite": True}, "one of them"),
])
def test_what_harden_resume_refuses(monkeypatch, kwargs, expect):
    monkeypatch.setattr(efpga, "preflight", lambda *a, **k: Preflight(stage="efpga"))
    r = _Runner()
    result = efpga.harden(config=BLOCK_A, runner=r, **kwargs)
    assert not result.ok and not r.calls
    assert any(expect in e for e in result.errors), result.errors
