// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// The Yosys map of efpga_gen.py from the $__MUL8X8 cells that +/mul2dsp.v
// cuts a multiply into to the fabric's MULADD (soc.efpga.dsps). MULADD
// multiplies two operands of one signedness, extended to 9 bits by it. A
// piece of mixed signedness, which mul2dsp makes of a wide signed multiply,
// goes to the logic cells: Yosys has no $mul of mixed signedness, so as
// mul2dsp's _90_soft_mul, its unsigned operand one bit wider and signed, a
// $__soft_mul that efpga_gen.py's chtype makes a $mul.
(* techmap_celltype = "$__MUL8X8" *)
module _mosaic_mul8x8 (A, B, Y);
    parameter A_SIGNED = 0;
    parameter B_SIGNED = 0;
    parameter A_WIDTH = 1;
    parameter B_WIDTH = 1;
    parameter Y_WIDTH = 1;
    input  [A_WIDTH-1:0] A;
    input  [B_WIDTH-1:0] B;
    output [Y_WIDTH-1:0] Y;

    generate
    if (A_SIGNED != B_SIGNED) begin
        if (A_SIGNED) begin
            \$__soft_mul #(
                .A_SIGNED(1), .B_SIGNED(1),
                .A_WIDTH(A_WIDTH), .B_WIDTH(B_WIDTH + 1), .Y_WIDTH(Y_WIDTH)
            ) _TECHMAP_REPLACE_ (.A(A), .B({1'b0, B}), .Y(Y));
        end else begin
            \$__soft_mul #(
                .A_SIGNED(1), .B_SIGNED(1),
                .A_WIDTH(A_WIDTH + 1), .B_WIDTH(B_WIDTH), .Y_WIDTH(Y_WIDTH)
            ) _TECHMAP_REPLACE_ (.A({1'b0, A}), .B(B), .Y(Y));
        end
    end else begin
        wire [7:0] a, b;
        wire [19:0] q;
        if (A_SIGNED) begin
            assign a = $signed(A);
            assign b = $signed(B);
        end else begin
            assign a = A;
            assign b = B;
        end
        MULADD #(
            .A_reg(1'b0), .B_reg(1'b0), .C_reg(1'b0), .ACC(1'b0),
            .signExtension(A_SIGNED ? 1'b1 : 1'b0), .ACCout(1'b0)
        ) _TECHMAP_REPLACE_ (
            .A0(a[0]), .A1(a[1]), .A2(a[2]), .A3(a[3]), .A4(a[4]),
            .A5(a[5]), .A6(a[6]), .A7(a[7]),
            .B0(b[0]), .B1(b[1]), .B2(b[2]), .B3(b[3]), .B4(b[4]),
            .B5(b[5]), .B6(b[6]), .B7(b[7]),
            .C0(1'b0), .C1(1'b0), .C2(1'b0), .C3(1'b0), .C4(1'b0),
            .C5(1'b0), .C6(1'b0), .C7(1'b0), .C8(1'b0), .C9(1'b0),
            .C10(1'b0), .C11(1'b0), .C12(1'b0), .C13(1'b0), .C14(1'b0),
            .C15(1'b0), .C16(1'b0), .C17(1'b0), .C18(1'b0), .C19(1'b0),
            .Q0(q[0]), .Q1(q[1]), .Q2(q[2]), .Q3(q[3]), .Q4(q[4]),
            .Q5(q[5]), .Q6(q[6]), .Q7(q[7]), .Q8(q[8]), .Q9(q[9]),
            .Q10(q[10]), .Q11(q[11]), .Q12(q[12]), .Q13(q[13]), .Q14(q[14]),
            .Q15(q[15]), .Q16(q[16]), .Q17(q[17]), .Q18(q[18]), .Q19(q[19]),
            .clr(1'b0)  // no CLK: the fabric's clock, not routed (a constant on it cannot be)
        );
        assign Y = q[Y_WIDTH-1:0];
    end
    endgenerate
endmodule
