// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// The example of the shell's interrupt (docs/efpga.md): a job that firmware
// starts, sleeps through, and is woken from by irq.
//   word 0   write: start a job of wdata[11:0] clocks of the fabric
//            read: the clocks left
//   word 1   write: drop the interrupt
//            read: [0] the interrupt
//   irq      high from the end of a job until firmware drops it
`default_nettype none
module irq_job (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        valid,
    input  wire        we,
    input  wire [ 7:0] addr,  // the word address: only bit 0 is decoded
    input  wire [31:0] wdata,
    output wire        ack,
    output wire [31:0] rdata,
    output wire        irq
);
    reg [11:0] left;
    reg        pending, ack_q;
    wire       take = valid && !ack_q && we;  // once per request

    always @(posedge clk) begin
        if (!rst_n) begin
            ack_q   <= 1'b0;
            left    <= 12'd0;
            pending <= 1'b0;
        end else begin
            ack_q <= valid;  // rises after valid, falls after it
            if (take && !addr[0]) left <= wdata[11:0];
            else if (left != 12'd0) left <= left - 12'd1;
            if (take && addr[0]) pending <= 1'b0;
            else if (left == 12'd1) pending <= 1'b1;
        end
    end

    assign ack   = ack_q;
    assign rdata = addr[0] ? {31'd0, pending} : {20'd0, left};
    assign irq   = pending;
endmodule
`default_nettype wire
