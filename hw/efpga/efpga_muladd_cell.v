// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// efpga_muladd as the fabric's MULADD cell, which efpga_gen.py reads before
// each design it compiles. efpga_muladd.v is its behaviour and comments.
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
    MULADD #(
        .A_reg(A_REG ? 1'b1 : 1'b0), .B_reg(B_REG ? 1'b1 : 1'b0), .C_reg(C_REG ? 1'b1 : 1'b0),
        .ACC(ACC ? 1'b1 : 1'b0), .signExtension(SIGNED ? 1'b1 : 1'b0),
        .ACCout(ACC_OUT ? 1'b1 : 1'b0)
    ) muladd (
        .A0(a[0]), .A1(a[1]), .A2(a[2]), .A3(a[3]), .A4(a[4]),
        .A5(a[5]), .A6(a[6]), .A7(a[7]),
        .B0(b[0]), .B1(b[1]), .B2(b[2]), .B3(b[3]), .B4(b[4]),
        .B5(b[5]), .B6(b[6]), .B7(b[7]),
        .C0(c[0]), .C1(c[1]), .C2(c[2]), .C3(c[3]), .C4(c[4]),
        .C5(c[5]), .C6(c[6]), .C7(c[7]), .C8(c[8]), .C9(c[9]),
        .C10(c[10]), .C11(c[11]), .C12(c[12]), .C13(c[13]), .C14(c[14]),
        .C15(c[15]), .C16(c[16]), .C17(c[17]), .C18(c[18]), .C19(c[19]),
        .Q0(q[0]), .Q1(q[1]), .Q2(q[2]), .Q3(q[3]), .Q4(q[4]),
        .Q5(q[5]), .Q6(q[6]), .Q7(q[7]), .Q8(q[8]), .Q9(q[9]),
        .Q10(q[10]), .Q11(q[11]), .Q12(q[12]), .Q13(q[13]), .Q14(q[14]),
        .Q15(q[15]), .Q16(q[16]), .Q17(q[17]), .Q18(q[18]), .Q19(q[19]),
        .clr(clr), .CLK(clk)
    );
endmodule
