// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// Arithmetic through the shell (docs/efpga.md), for the fabric's carry
// chain: two 8-bit operands written with byte 0, once per request, and what a
// read returns, combinationally from them (the 64 LUTs of `small` hold no
// more than this, 2026-11-28):
//   word 0       W A, R {23'd0, A + B}
//   word 1       W B, R {31'd0, A < B}
//   words 2, 3   R as word 1
`default_nettype none
module alu_regs (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        valid,
    input  wire        we,
    input  wire [ 3:0] be,
    input  wire [ 7:0] addr,
    input  wire [31:0] wdata,
    output wire        ack,
    output wire [31:0] rdata
);
    reg [7:0] a, b;
    reg       ack_q;

    always @(posedge clk) begin
        if (!rst_n) begin
            ack_q <= 1'b0;
            a     <= 8'd0;
            b     <= 8'd0;
        end else begin
            ack_q <= valid;
            if (valid && !ack_q && we && be[0] && addr[1:0] == 2'd0) a <= wdata[7:0];
            if (valid && !ack_q && we && be[0] && addr[1:0] == 2'd1) b <= wdata[7:0];
        end
    end

    assign rdata = addr[1:0] == 2'd0 ? {23'd0, {1'b0, a} + {1'b0, b}} : {31'd0, a < b};

    assign ack = ack_q;
endmodule
`default_nettype wire
