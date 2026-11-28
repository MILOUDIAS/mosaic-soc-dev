// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// The LUTs a design may instantiate for the fabric (as tb/efpga/long_chain.v
// does), for its reference in tb/efpga/tb_efpga_diff.sv: O = INIT[{I3..I0}],
// the meaning of Yosys's techlibs/fabulous/prims.v. Read as a library, so
// only a design that instantiates one compiles it.
`default_nettype none
module LUT1 #(parameter [1:0] INIT = 0) (output wire O, input wire I0);
    assign O = INIT[I0];
endmodule
module LUT2 #(parameter [3:0] INIT = 0) (output wire O, input wire I0, I1);
    assign O = INIT[{I1, I0}];
endmodule
module LUT3 #(parameter [7:0] INIT = 0) (output wire O, input wire I0, I1, I2);
    assign O = INIT[{I2, I1, I0}];
endmodule
module LUT4 #(parameter [15:0] INIT = 0) (output wire O, input wire I0, I1, I2, I3);
    assign O = INIT[{I3, I2, I1, I0}];
endmodule
`default_nettype wire
