# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
"""tb/efpga/diff_designs.py: the references of tb/efpga/tb_efpga_diff.sv, and
what the bench compares of each. An output a design lacks must be held as the
shell holds it, or the bench compares the fabric against a floating value."""
from __future__ import annotations

import importlib.util
import json
import sys

import pytest

from harness.core import REPO_ROOT

_spec = importlib.util.spec_from_file_location("diff_designs", REPO_ROOT / "tb/efpga/diff_designs.py")
dd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dd)
_spec = importlib.util.spec_from_file_location("equiv_load", REPO_ROOT / "tb/efpga/equiv_load.py")
el = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(el)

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
                 "assign g_irq[0] = 1'b0;", "assign g_irq[1] = 1'b0;",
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


def test_the_interrupt_is_compared_as_the_design_drives_it():
    vh = dd.designs_vh(8, [("irq_job", {"clk": 1, "valid": 1, "ack": 1, "irq": 1})])
    assert ".irq(g_irq[0])" in vh and "assign g_irq[0]" not in vh


def test_a_port_outside_the_shell_is_refused():
    with pytest.raises(SystemExit, match="spi_clk"):
        dd.designs_vh(8, [("odd", {"clk": 1, "spi_clk": 1})])


def test_the_ports_are_read_from_what_efpga_gen_wrote(tmp_path):
    """<design>.ports.json is Yosys's write_json of the design alone."""
    (tmp_path / "task_count.ports.json").write_text(json.dumps({"modules": {"task_count": {
        "ports": {name: {"direction": "input", "bits": list(range(w))}
                  for name, w in TASK.items()}}}}))
    assert dd.ports(tmp_path, "task_count") == TASK


def test_the_proof_loads_the_frames_of_the_stream_as_the_bench_drives_them():
    """tb/efpga/run_equiv.sh proves the fabric as equiv_load.py loads it: each
    frame of the loader's stream, its first data word on row ROWS, its strobe
    bits in its column; check words, the end word and the CRC are not loaded."""
    sys.path.insert(0, str(REPO_ROOT / "util/mosaic_gen"))
    import efpga_gen
    frames = [[2 << 27 | 0b101, 0x11111111, 0x22222222], [1, 0xA, 0xB]]
    words = efpga_gen.seal([efpga_gen.SYNC], frames, 1 << 20)
    loaded = el.frames(words, 2)
    assert loaded == [(2, frames[0][0], frames[0][1:]), (0, 1, [0xA, 0xB])]
    geometry = {"rows": 2, "cols": 4, "frame_bits_per_row": 32, "max_frames_per_col": 20}
    vcd = el.vcd(geometry, loaded, "equiv_top").splitlines()
    value = lambda t: int(vcd[vcd.index(t) + 1].split()[0][1:], 2)
    assert value("#10") == 0x11111111 << 64 | 0x22222222 << 32  # rows 2 and 1; 0 and 3 hold none
    assert value("#12") == 0b101 << 40 and value("#16") == 0  # column 2's strobe lines, a pulse
    assert "$var wire 4 h9 io_in $end" in vcd  # the shell's other inputs, held at 0
    with pytest.raises(SystemExit, match="no end word"):
        el.frames(words[:-1], 2)
