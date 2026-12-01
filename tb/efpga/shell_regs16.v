// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// tb/efpga/shell_regs.v on the 16 pads of the `medium` preset (sweep step
// efpga_medium, checked by shell_regs16_test.c). `small` has 8 pads, and the
// shell refuses a design wider than its preset, so shell_regs stays at 8.
//   word 0      R, 32 bits, written byte by byte (be), 0 after the user reset
//   word 1      read: R with its low 16 bits replaced by the pads' inputs
//   any word    write: R
//   pads 15:0   R[15:0], driven
`default_nettype none
module shell_regs16 (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        valid,
    input  wire        we,
    input  wire [ 3:0] be,
    input  wire [ 7:0] addr,  // the word address: only bit 0 is decoded
    input  wire [31:0] wdata,
    output wire        ack,
    output wire [31:0] rdata,
    input  wire [15:0] io_in,
    output wire [15:0] io_out,
    output wire [15:0] io_oeb
);
    reg [31:0] r;
    reg        ack_q;
    integer    k;

    always @(posedge clk) begin
        if (!rst_n) begin
            ack_q <= 1'b0;
            r     <= 32'd0;
        end else begin
            ack_q <= valid;  // rises after valid, falls after it
            if (valid && !ack_q && we) begin  // once per request
                for (k = 0; k < 4; k = k + 1) if (be[k]) r[8*k+:8] <= wdata[8*k+:8];
            end
        end
    end

    assign ack    = ack_q;
    assign rdata  = {r[31:16], addr[0] ? io_in : r[15:0]};
    assign io_out = r[15:0];
    assign io_oeb = 16'h0000;
endmodule
`default_nettype wire
