// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// mac_regs: the DSPs of a custom fabric (soc.efpga.dsps, docs/efpga.md),
// written by ./mosaic efpga new from tb/efpga/shell_regs.v. Two operands and
// four products behind the user window, one DSP each; the fabric of
// configs/mosaic_efpga_custom.yaml has the four:
//   word 0  write: a = wdata[7:0], b = wdata[15:8]
//           read: a * b, unsigned
//   word 1  read: $signed(a) * $signed(b), sign-extended
//   word 2  read: $signed(a[3:0]) * $signed(b[3:0]), sign-extended (a DSP's
//           operands extended from 4 bits)
//           write: the accumulator to 0
//   word 3  read: the accumulator, its 20 bits sign-extended
//           write: adds $signed(a) * $signed(b) to it, once (efpga_muladd)
// The user reset puts a, b and the accumulator at 0.
`default_nettype none
module mac_regs (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        valid,
    input  wire        we,
    input  wire [ 7:0] addr,  // the word address: bits 1:0 are decoded
    input  wire [31:0] wdata,
    output wire        ack,
    output wire [31:0] rdata
);
    reg  [ 7:0] a, b;
    reg         ack_q;
    wire        write = valid && !ack_q && we;  // once per request
    wire [15:0] product = a * b;
    wire signed [15:0] product_signed = $signed(a) * $signed(b);
    wire signed [ 7:0] product_narrow = $signed(a[3:0]) * $signed(b[3:0]);
    wire [19:0] acc;

    always @(posedge clk) begin
        if (!rst_n) begin
            ack_q <= 1'b0;
            a     <= 8'd0;
            b     <= 8'd0;
        end else begin
            ack_q <= valid;  // rises after valid, falls after it
            if (write && addr[1:0] == 2'd0) begin
                a <= wdata[7:0];
                b <= wdata[15:8];
            end
        end
    end

    // Its registers take a value every clock: the accumulator adds a * b in
    // the cycle of a write of word 3, and a * 0 in every other.
    efpga_muladd #(.ACC(1), .SIGNED(1), .ACC_OUT(1)) mac (
        .clk(clk),
        .clr(!rst_n || (write && addr[1:0] == 2'd2)),
        .a  (a),
        .b  (write && addr[1:0] == 2'd3 ? b : 8'd0),
        .c  (20'd0),
        .q  (acc)
    );

    assign ack   = ack_q;
    assign rdata = addr[1] ? (addr[0] ? {{12{acc[19]}}, acc} : {{24{product_narrow[7]}}, product_narrow})
                           : (addr[0] ? {{16{product_signed[15]}}, product_signed} : {16'd0, product});
endmodule
`default_nettype wire
