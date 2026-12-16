// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// efpga_muladd: one DSP of a custom eFPGA fabric (soc.efpga.dsps,
// docs/efpga.md), for a design that wants its registers or its accumulator;
// a plain `*` of operands of 8 bits or less goes to a DSP by itself.
//
// This file is its behaviour, for the benches: that of the fabric's
// Tile/DSP/DSP_bot/MULADD.v, each parameter one of its six configuration
// bits. q = a * b + c, the operands sign-extended to 9 bits when SIGNED, the
// product to 20; the registers take a, b, c and the sum on every clock, clr
// puts the accumulator at 0. Not Yosys's prims.v MULADD, which multiplies 8
// bits unsigned and extends after. efpga_muladd_cell.v is the same module as
// the MULADD that efpga_gen.py compiles; clk is the fabric's clock.
module efpga_muladd #(
    parameter A_REG = 0,    // multiply the operand of the previous clock
    parameter B_REG = 0,
    parameter C_REG = 0,
    parameter ACC = 0,      // add the accumulator instead of c
    parameter SIGNED = 0,   // a and b are signed
    parameter ACC_OUT = 0   // q is the accumulator, not the sum
) (
    input  wire        clk,
    input  wire        clr,
    input  wire [ 7:0] a,
    input  wire [ 7:0] b,
    input  wire [19:0] c,
    output wire [19:0] q
);
    reg  [ 7:0] a_q, b_q;
    reg  [19:0] c_q, acc;
    wire [ 7:0] opa = A_REG ? a_q : a;
    wire [ 7:0] opb = B_REG ? b_q : b;
    wire [19:0] opc = C_REG ? c_q : c;
    wire signed [ 8:0] opa_x = SIGNED ? {opa[7], opa} : {1'b0, opa};
    wire signed [ 8:0] opb_x = SIGNED ? {opb[7], opb} : {1'b0, opb};
    wire signed [17:0] product = opa_x * opb_x;
    wire [19:0] sum = (SIGNED ? {{2{product[17]}}, product} : {2'b00, product}) + (ACC ? acc : opc);

    assign q = ACC_OUT ? acc : sum;

    always @(posedge clk) begin
        a_q <= a;
        b_q <= b;
        c_q <= c;
        acc <= clr ? 20'd0 : sum;
    end
endmodule
