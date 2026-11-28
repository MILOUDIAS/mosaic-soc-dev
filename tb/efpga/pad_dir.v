// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// The pads as general-purpose I/O, through the shell (docs/efpga.md): a pad
// is driven where its direction bit is 1 and released elsewhere, so the
// fabric's output enables change at run time. Byte 0 of a write, once per
// request, as shell_regs.v:
//   word 0      R/W  out[7:0]
//   word 1      R/W  dir[7:0], 1 drives the pad
//   words 2, 3  R    the pads' inputs
//   pads 7:0         out where dir is 1
`default_nettype none
module pad_dir (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        valid,
    input  wire        we,
    input  wire [ 3:0] be,
    input  wire [ 7:0] addr,
    input  wire [31:0] wdata,
    output wire        ack,
    output wire [31:0] rdata,
    input  wire [ 7:0] io_in,
    output wire [ 7:0] io_out,
    output wire [ 7:0] io_oeb
);
    reg [7:0] out, dir;
    reg       ack_q;

    always @(posedge clk) begin
        if (!rst_n) begin
            ack_q <= 1'b0;
            out   <= 8'd0;
            dir   <= 8'd0;
        end else begin
            ack_q <= valid;
            if (valid && !ack_q && we && be[0] && !addr[1]) begin
                if (addr[0]) dir <= wdata[7:0];
                else out <= wdata[7:0];
            end
        end
    end

    assign ack    = ack_q;
    assign rdata  = {24'd0, addr[1] ? io_in : addr[0] ? dir : out};
    assign io_out = out;
    assign io_oeb = ~dir;
endmodule
`default_nettype wire
