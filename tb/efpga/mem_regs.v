// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// mem_regs: the RegFiles of a custom fabric (soc.efpga.regfiles,
// docs/efpga.md), written by ./mosaic efpga new from tb/efpga/shell_regs.v.
// 64 bytes behind the user window, the four RegFile_32x4 of the fabric of
// configs/mosaic_efpga_custom.yaml:
//   word k (addr[5:0])  write: byte k = wdata[7:0]; read: byte k
// A byte not yet written reads as nothing in particular.
`default_nettype none
module mem_regs (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        valid,
    input  wire        we,
    input  wire [ 7:0] addr,  // the word address: bits 5:0 are decoded
    input  wire [31:0] wdata,
    output wire        ack,
    output wire [31:0] rdata
);
    reg [7:0] mem [0:63];
    reg       ack_q;

    always @(posedge clk) begin
        if (!rst_n) ack_q <= 1'b0;
        else ack_q <= valid;  // rises after valid, falls after it
    end
    always @(posedge clk) begin
        if (valid && !ack_q && we) mem[addr[5:0]] <= wdata[7:0];  // once per request
    end

    assign ack   = ack_q;
    assign rdata = {24'd0, mem[addr[5:0]]};
endmodule
`default_nettype wire
