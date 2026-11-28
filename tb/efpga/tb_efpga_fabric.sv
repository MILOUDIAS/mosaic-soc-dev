// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// The FABulous fabric core `eFPGA` simulated alone, configured with a real
// bitstream, which the bench loads itself (tb/efpga/load_bitstream.svh).
//
// The fabric is the `small` preset (8 pads); the user design is counter8_en.
// The geometry comes from the generated RTL (tb/efpga/run.sh passes it):
//   -DROWS=<logic rows> -DCOLS=<columns> -DFBPR=<frame bits per row>
//   -DMFPC=<frames per column>
//
// Plusargs:
//   +bitstream=<file.bin>  bit_gen output (required unless +no_bitstream)
//   +no_bitstream          negative control: load nothing
//   +clk_during_cfg        keep UserCLK running while the frames are loaded
//
// Pass criterion: "TB PASS", printed only after the fabric matched the RTL
// counter in every cycle and shows the exact final count. Every failure prints
// "TB FAIL reason=<r>" and ends with $fatal. The watchdog only covers a hang in
// which simulated time advances: a wrong bitstream can make the fabric
// oscillate in zero time, so tb/efpga/run.sh also limits each run's wall time.
`timescale 1ns / 1ps
`default_nettype none

module tb_efpga_fabric;
    localparam int ROWS = `ROWS;  // rows that hold configuration: Y1..Y<ROWS>
    localparam int COLS = `COLS;
    localparam int FBPR = `FBPR;
    localparam int MFPC = `MFPC;
    localparam int PADS = 2 * ROWS;  // two W_IO pads per row
    localparam int CYCLES = 600;
    localparam logic [7:0] FINAL = 8'd199;  // the count after the stimulus below

    // The names are those of eFPGA_top's port map, which efpga_inst.vh is.
    logic                     clk_free = 1'b0;
    logic                     clk_en = 1'b0;
    wire                      CLK = clk_free & clk_en;  // UserCLK
    logic [FBPR*(ROWS+2)-1:0] FrameData = '0;
    logic [    MFPC*COLS-1:0] FrameSelect = '0;  // the core's FrameStrobe
    logic [         PADS-1:0] O_top = '0;  // pads -> fabric
    wire  [         PADS-1:0] I_top;  // fabric -> pads
    wire  [         PADS-1:0] T_top;
    wire [4*ROWS-1:0] A_config_C, B_config_C, Config_accessC;
    wire  [      16*ROWS-1:0] RAM2FAB_D_I = '0;
    wire  [      16*ROWS-1:0] FAB2RAM_D_O;
    wire  [       8*ROWS-1:0] FAB2RAM_A_O;
    wire  [       4*ROWS-1:0] FAB2RAM_C_O;

    // `eFPGA eFPGA_inst (...)`, cut from the generated eFPGA_top.v by efpga_gen.py.
    `include "efpga_inst.vh"

    // Reference: the same RTL the bitstream was compiled from.
    wire [7:0] I_gold, oeb_gold;
    counter8_en gold_i (
        .clk   (CLK),
        .io_in (O_top),
        .io_out(I_gold),
        .io_oeb(oeb_gold)
    );
    wire [7:0] T_gold = ~oeb_gold;  // the pad cell inverts the output enable

    always #5 clk_free = ~clk_free;
    int errors, oe_errors;

    task automatic fail(input logic [8*32-1:0] reason);
        $display("TB FAIL reason=%0s t=%0t", reason, $time);
        $fatal(1, "TB FAIL");
    endtask

    `include "load_bitstream.svh"

    initial begin
        errors = 0;
        oe_errors = 0;
        if (PADS != 8) fail("bench_needs_8_pads");
        clk_en = $test$plusargs("clk_during_cfg");
        #20;
        load_from_plusargs();

        // Release the user design: clock on, counter enabled and in reset.
        @(negedge clk_free);
        clk_en = 1'b1;
        O_top  = 8'd3;  // io_in[0] = rst, io_in[1] = en
        repeat (5) @(negedge clk_free);
        // Counting alone leaves much of the design unobserved, so in cycles
        // 100..109 en is low and the count must hold, in cycle 400 a reset
        // restarts it, and in cycle 450 a reset with en low must leave it
        // alone (en gates the reset). The count wraps once, in cycle 266:
        // 99 held, +290 = 389 = 133 mod 256, reset, +49, held, +150 = FINAL.
        for (int k = 1; k <= CYCLES; k++) begin
            O_top[1] = !((k >= 100 && k < 110) || k == 450);  // en
            O_top[0] = (k == 400 || k == 450);  // rst
            @(negedge clk_free);
            if (I_top !== I_gold || T_top !== T_gold) begin
                if (errors + oe_errors < 5)
                    $display("mismatch cycle %0d: I_top=%h gold=%h  T_top=%h gold=%h",
                             k, I_top, I_gold, T_top, T_gold);
                if (I_top !== I_gold) errors++;
                else oe_errors++;
            end
        end
        // Two reasons, so that a negative control can prove each comparison.
        if (errors != 0) fail("output_mismatch");
        if (oe_errors != 0) fail("output_enable_mismatch");
        // Not vacuous: the fabric itself must show the exact count.
        if (I_top !== FINAL) fail("final_count");
        $display("TB PASS frames=%0d cycles=%0d final_count=%0d", frames, CYCLES, I_top);
        $finish;
    end

    initial begin
        #2_000_000;
        fail("timeout");
    end
endmodule
`default_nettype wire
