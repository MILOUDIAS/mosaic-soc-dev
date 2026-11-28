# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
"""tb/efpga/diff_designs.py: the references of tb/efpga/tb_efpga_diff.sv, and
what the bench compares of each. An output a design lacks must be held as the
shell holds it, or the bench compares the fabric against a floating value."""
from __future__ import annotations

import importlib.util
import json

import pytest

from harness.core import REPO_ROOT

_spec = importlib.util.spec_from_file_location("diff_designs", REPO_ROOT / "tb/efpga/diff_designs.py")
dd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dd)

BUS = {"clk": 1, "rst_n": 1, "valid": 1, "we": 1, "be": 4, "addr": 8, "wdata": 32,
       "ack": 1, "rdata": 32, "io_in": 8, "io_out": 8, "io_oeb": 8}
TASK = {"clk": 1, "rst_n": 1, "task_valid": 1, "task_id": 16, "task_done": 1,
        "task_result": 32}


def test_each_port_is_bound_to_the_benchs_signal():
    vh = dd.designs_vh(8, [("shell_regs", BUS)])
    line = next(l for l in vh.splitlines() if l.startswith("shell_regs gold_0"))
    for binding in (".clk(CLK)", ".rst_n(rst_n)", ".io_in(O_top[7:0])", ".ack(g_ack[0])",
                    ".rdata(g_rdata[0+:32])", ".io_out(g_out[0+:8])", ".io_oeb(g_oeb[0+:8])"):
        assert binding in line


def test_outputs_a_design_lacks_are_held_as_the_shell_holds_them():
    vh = dd.designs_vh(16, [("shell_regs", BUS), ("task_count", TASK)])
    for held in ("assign g_done[0] = 1'b0;", "assign g_result[0+:32] = '0;",
                 "assign g_ack[1] = 1'b0;", "assign g_rdata[32+:32] = '0;",
                 "assign g_oeb[8+:8] = '1;",      # pads 8..15 of the first: released
                 "assign g_oeb[16+:16] = '1;"):  # the second has no pad
        assert held in vh, held


def test_what_the_bench_compares_of_each_design():
    vh = dd.designs_vh(8, [("shell_regs", BUS), ("task_count", TASK),
                           ("no_reset", {"clk": 1, "valid": 1, "ack": 1})])
    assert "localparam logic [2:0] HAS_RST = 3'b011;" in vh
    assert "localparam logic [2:0] HAS_RDATA = 3'b001;" in vh
    assert "localparam logic [2:0] HAS_RESULT = 3'b010;" in vh
    assert "localparam logic [23:0] OUT_MASK = 24'hff;" in vh


def test_a_port_outside_the_shell_is_refused():
    with pytest.raises(SystemExit, match="spi_clk"):
        dd.designs_vh(8, [("odd", {"clk": 1, "spi_clk": 1})])


def test_the_ports_are_read_from_what_efpga_gen_wrote(tmp_path):
    """<design>.ports.json is Yosys's write_json of the design alone."""
    (tmp_path / "task_count.ports.json").write_text(json.dumps({"modules": {"task_count": {
        "ports": {name: {"direction": "input", "bits": list(range(w))}
                  for name, w in TASK.items()}}}}))
    assert dd.ports(tmp_path, "task_count") == TASK
