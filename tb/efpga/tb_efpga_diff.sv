// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// A design bound by the shell (docs/efpga.md), against itself on the fabric:
// its RTL (the reference) and the fabric core configured with its bitstream
// get the same random stimulus on every port of the shell, and every output
// the design has must be equal at the end of every cycle. No test of the
// design's own is needed, so any design can be checked, in minutes.
//
// The fabric's edges are bound as hw/efpga/mosaic_efpga.sv binds them (with
// CLKDIV 0): wdata and ctl = {task_id, task_valid, addr, be, rst_n, we, valid}
// on RAM2FAB_D_I of the east rows 0 to 3, rdata and task_result on
// FAB2RAM_D_O, ack, task_done and irq on FAB2RAM_C_O[2:0], the pads on the west
// edge. Every design of the run is instantiated (diff_designs.vh, written by
// tb/efpga/diff_designs.py); +design=<n> picks the one compared.
//
// Geometry: -DROWS -DCOLS -DFBPR -DMFPC, as in tb_efpga_fabric.sv.
// Plusargs: +design=<n> (required), +seed=<s> (1), +cycles=<n> (2000), and
// those of load_bitstream.svh: the runner gives the loader's stream (+stream).
//
// The stimulus changes after a falling edge and holds, now and then, for up
// to eight cycles; rst_n is low in cycles 0 to 3 and then one cycle in 64. A
// design with rst_n is compared from cycle 4, one without from cycle 0. A bit
// the reference holds at x (Icarus, before a reset) is not compared.
//
// Pass criterion: "TB PASS", printed when no compared bit differed in any
// cycle and at least one of them changed (not vacuous). Every failure prints
// "TB FAIL reason=<r>" and ends with $fatal. The loop always advances, so
// there is no watchdog: a fabric that oscillates in zero time is cut by the
// runner's time limit (run_case in tb/efpga/common.sh).
`timescale 1ns / 1ps
`default_nettype none

module tb_efpga_diff;
    localparam int ROWS = `ROWS;
    localparam int COLS = `COLS;
    localparam int FBPR = `FBPR;
    localparam int MFPC = `MFPC;
    localparam int PADS = 2 * ROWS;

    // The names are those of eFPGA_top's port map, which efpga_inst.vh is.
    logic                     clk_free = 1'b0;
    logic                     clk_en = 1'b0;
    wire                      CLK = clk_free & clk_en;  // UserCLK
    logic [FBPR*(ROWS+2)-1:0] FrameData = '0;
    logic [    MFPC*COLS-1:0] FrameSelect = '0;
    logic [         PADS-1:0] O_top = '0;  // io_in
    wire  [         PADS-1:0] I_top;  // io_out
    wire  [         PADS-1:0] T_top;  // ~io_oeb
    wire [4*ROWS-1:0] A_config_C, B_config_C, Config_accessC;
    wire  [      16*ROWS-1:0] RAM2FAB_D_I;
    wire  [      16*ROWS-1:0] FAB2RAM_D_O;
    wire  [       8*ROWS-1:0] FAB2RAM_A_O;
    wire  [       4*ROWS-1:0] FAB2RAM_C_O;

    `include "efpga_inst.vh"

    // The shell's inputs, the same for the fabric and for every reference.
    logic        rst_n = 1'b0, valid = 1'b0, we = 1'b0, task_valid = 1'b0;
    logic [ 3:0] be = '0;
    logic [ 7:0] addr = '0;
    logic [31:0] wdata = '0;
    logic [15:0] task_id = '0;
    wire  [31:0] ctl = {task_id, task_valid, addr, be, rst_n, we, valid};
    wire  [31:0] f_rdata, f_result;
    for (genvar g = 0; g < ROWS; g++) begin : gen_east
        if (g < 4) begin : gen_window
            assign RAM2FAB_D_I[16*g+:16] = {ctl[8*g+:8], wdata[8*g+:8]};
            assign f_rdata[8*g+:8] = FAB2RAM_D_O[16*g+:8];
            assign f_result[8*g+:8] = FAB2RAM_D_O[16*g+8+:8];
        end else begin : gen_unused
            assign RAM2FAB_D_I[16*g+:16] = '0;
        end
    end

    // The references: DESIGNS instances, their outputs side by side
    // (g_rdata[32*n +: 32], g_out[PADS*n +: PADS], ...), and which of them
    // each design has (HAS_RST, HAS_RDATA, HAS_RESULT, OUT_MASK).
    `include "diff_designs.vh"

    int sel = 0, seed, s, cycles, start, hold, mismatches, bad, toggled;
    localparam int OUTS = 3 + 32 + 32 + 2 * PADS;
    wire [OUTS-1:0] got = {FAB2RAM_C_O[0], FAB2RAM_C_O[1], FAB2RAM_C_O[2], f_rdata, f_result,
                           I_top, T_top};
    // The pad cell inverts the output enable.
    wire [OUTS-1:0] want = {g_ack[sel], g_done[sel], g_irq[sel], g_rdata[32*sel+:32],
                            g_result[32*sel+:32], g_out[PADS*sel+:PADS], ~g_oeb[PADS*sel+:PADS]};
    // ack, task_done, irq and every pad's enable always: the shell holds those
    // a design lacks (0, 0, 0, released).
    wire [OUTS-1:0] mask = {3'b111, {32{HAS_RDATA[sel]}}, {32{HAS_RESULT[sel]}},
                            OUT_MASK[PADS*sel+:PADS], {PADS{1'b1}}};
    logic [OUTS-1:0] last, changed;

    always #5 clk_free = ~clk_free;

    task automatic fail(input logic [8*32-1:0] reason);
        $display("TB FAIL reason=%0s t=%0t", reason, $time);
        $fatal(1, "TB FAIL");
    endtask

    `include "load_bitstream.svh"

    task automatic drive(input int k);
        if (hold > 0) begin
            hold--;
        end else begin
            valid = $random(s);
            we = $random(s);
            be = $random(s);
            addr = ($random(s) & 1) ? $random(s) & 3 : $random(s);  // words 0 to 3 often
            case ($random(s) & 7)
                0: wdata = '0;
                1: wdata = '1;
                default: wdata = $random(s);
            endcase
            task_valid = $random(s);
            task_id = ($random(s) & 7) == 0 ? 16'hFFFF : $random(s);
            O_top = $random(s);
            rst_n = ($random(s) & 63) != 0;
            if (($random(s) & 15) == 0) hold = $random(s) & 7;
        end
        if (k < 4) rst_n = 1'b0;
    endtask

    initial begin
        if (!$value$plusargs("design=%d", sel)) fail("no_design_plusarg");
        if (sel < 0 || sel >= DESIGNS) fail("no_such_design");
        if (!$value$plusargs("seed=%d", seed)) seed = 1;
        if (!$value$plusargs("cycles=%d", cycles)) cycles = 2000;
        s = seed;
        hold = 0;
        mismatches = 0;
        changed = '0;
        start = HAS_RST[sel] ? 4 : 0;
        #20;
        load_from_plusargs();
        @(negedge clk_free);
        clk_en = 1'b1;
        for (int k = 0; k < cycles; k++) begin
            drive(k);
            @(negedge clk_free);
            if (k >= start) begin
                bad = 0;
                for (int b = 0; b < OUTS; b++) begin
                    if (mask[b] && (want[b] === 1'b0 || want[b] === 1'b1)) begin
                        if (got[b] !== want[b]) bad++;
                        if (k > start && last[b] !== want[b]) changed[b] = 1'b1;
                    end
                end
                if (bad != 0 && mismatches++ < 5)
                    $display("mismatch cycle %0d: {ack,done,irq,rdata,result,out,oe} fabric %h reference %h compared %h",
                             k, got, want, mask);
                last = want;
            end
        end
        if (mismatches != 0) fail("output_mismatch");
        toggled = $countones(changed);
        if (toggled == 0) fail("vacuous");
        $display("TB PASS design=%0d seed=%0d cycles=%0d frames=%0d outputs_toggled=%0d of %0d",
                 sel, seed, cycles, frames, toggled, $countones(mask));
        $finish;
    end
endmodule
`default_nettype wire
