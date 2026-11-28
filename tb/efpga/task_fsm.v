// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// A worker of the TDU whose tasks take a time of their own (docs/efpga.md):
// a task lasts task_id[2:0] + 1 cycles, then task_done holds until
// task_valid falls, with
//   task_result = {s, task_id}
// s the sum, modulo 2^16, of task_id[7:0] over the tasks ended since the user
// reset, this one included. A task_valid that falls early cuts the task,
// which then adds nothing.
`default_nettype none
module task_fsm (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        task_valid,
    input  wire [15:0] task_id,
    output wire        task_done,
    output wire [31:0] task_result
);
    reg        busy, done_q;
    reg [ 2:0] left;
    reg [15:0] s;

    always @(posedge clk) begin
        if (!rst_n) begin
            busy   <= 1'b0;
            done_q <= 1'b0;
            left   <= 3'd0;
            s      <= 16'd0;
        end else if (!task_valid) begin
            busy   <= 1'b0;
            done_q <= 1'b0;
        end else if (!busy && !done_q) begin
            busy <= 1'b1;
            left <= task_id[2:0];
        end else if (busy) begin
            if (left == 3'd0) begin
                busy   <= 1'b0;
                done_q <= 1'b1;
                s      <= s + {8'd0, task_id[7:0]};
            end else begin
                left <= left - 3'd1;
            end
        end
    end

    assign task_done   = done_q;
    assign task_result = {s, task_id};
endmodule
`default_nettype wire
