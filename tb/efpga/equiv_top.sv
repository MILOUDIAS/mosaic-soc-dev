// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// The formal counterpart of tb_efpga_diff.sv, for tb/efpga/run_equiv.sh: one
// design's RTL and the fabric core, bound to the shell's inputs as that bench
// binds them, and `bad`, high when an output the design has differs between
// the two. run_equiv.sh writes the configuration latches through FrameData
// and FrameSelect (Yosys sim, as load_bitstream.svh writes them), ties both to
// 0, and proves that `bad` is never high: for every input in every cycle, not
// for the 2000 cycles of three seeds the bench draws.
//
// Every flip-flop starts at 0, the fabric's as mosaic_efpga's loader leaves
// them, and the design's. A design with rst_n gets it low in cycles 0 to 3 and
// is compared from cycle 4, one without from cycle 0, as in the bench.
//
// Geometry: -DROWS -DCOLS -DFBPR -DMFPC. diff_designs.vh holds the one design
// (tb/efpga/diff_designs.py).
`default_nettype none

module equiv_top (
    input  wire                         clk,
    input  wire                         rst_n_in,
    input  wire                         valid,
    input  wire                         we,
    input  wire                         task_valid,
    input  wire [                  3:0] be,
    input  wire [                  7:0] addr,
    input  wire [                 31:0] wdata,
    input  wire [                 15:0] task_id,
    input  wire [           2*`ROWS-1:0] io_in,
    input  wire [`FBPR*(`ROWS+2)-1:0]   FrameData,
    input  wire [    `MFPC*`COLS-1:0]   FrameSelect,
    output wire                         bad
);
    localparam int ROWS = `ROWS;
    localparam int PADS = 2 * ROWS;

    // The names are those of eFPGA_top's port map, which efpga_inst.vh is.
    wire                CLK = clk;
    wire [    PADS-1:0] O_top = io_in;
    wire [    PADS-1:0] I_top;  // io_out
    wire [    PADS-1:0] T_top;  // ~io_oeb
    wire [  4*ROWS-1:0] A_config_C, B_config_C, Config_accessC;
    wire [ 16*ROWS-1:0] RAM2FAB_D_I;
    wire [ 16*ROWS-1:0] FAB2RAM_D_O;
    wire [  8*ROWS-1:0] FAB2RAM_A_O;
    wire [  4*ROWS-1:0] FAB2RAM_C_O;

    `include "efpga_inst.vh"

    // Cycles 0 to 3 hold rst_n low; from cycle 4 it is the input's.
    logic [2:0] cyc = 3'd0;
    always @(posedge clk) if (cyc != 3'd4) cyc <= cyc + 3'd1;
    wire rst_n = rst_n_in & (cyc == 3'd4);

    wire [31:0] ctl = {task_id, task_valid, addr, be, rst_n, we, valid};
    wire [31:0] f_rdata, f_result;
    for (genvar g = 0; g < ROWS; g++) begin : gen_east
        if (g < 4) begin : gen_window
            assign RAM2FAB_D_I[16*g+:16] = {ctl[8*g+:8], wdata[8*g+:8]};
            assign f_rdata[8*g+:8] = FAB2RAM_D_O[16*g+:8];
            assign f_result[8*g+:8] = FAB2RAM_D_O[16*g+8+:8];
        end else begin : gen_unused
            assign RAM2FAB_D_I[16*g+:16] = '0;
        end
    end

    `include "diff_designs.vh"

    localparam int OUTS = 3 + 32 + 32 + 2 * PADS;
    wire [OUTS-1:0] got = {FAB2RAM_C_O[0], FAB2RAM_C_O[1], FAB2RAM_C_O[2], f_rdata, f_result,
                           I_top, T_top};
    // The pad cell inverts the output enable.
    wire [OUTS-1:0] want = {g_ack[0], g_done[0], g_irq[0], g_rdata[31:0], g_result[31:0],
                            g_out[PADS-1:0], ~g_oeb[PADS-1:0]};
    // As the bench compares: ack, task_done, irq and every pad's enable always.
    wire [OUTS-1:0] mask = {3'b111, {32{HAS_RDATA[0]}}, {32{HAS_RESULT[0]}}, OUT_MASK[PADS-1:0],
                            {PADS{1'b1}}};
    assign bad = (!HAS_RST[0] || cyc == 3'd4) && |((got ^ want) & mask);
endmodule

`default_nettype wire
