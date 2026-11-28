// Copyright 2026 MOSAIC-SoC contributors
// SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
//
// The bench as the configuration loader, included in the module of
// tb_efpga_fabric.sv and tb_efpga_diff.sv: it parses a bit_gen .bin file, or the
// stream of hw/efpga/mosaic_efpga.sv's loader, and drives FrameData /
// FrameStrobe itself. FABulous's eFPGA_top and its configuration logic are not
// compiled. The module declares ROWS, COLS, FBPR,
// MFPC, FrameData, FrameSelect and fail(reason).
//
// load_from_plusargs(): +bitstream=<file.bin> in the file's order, or
// +stream=<file.hex>, the words of mosaic_efpga's loader (stream_words in
// util/mosaic_gen/efpga_gen.py), whose order never passes through a half-written
// configuration that oscillates; with +no_bitstream (a negative control)
// nothing. Returns with every strobe line pulsed at least once.

// The bitstream format of bit_gen (FABulous's ConfigFSM reads the same).
localparam logic [31:0] SYNC = 32'hFAB0_FAB1;
localparam int COL_W = 5;  // column of a frame: header[31:27]
localparam int DESYNC_BIT = 20;  // header bit that ends the bitstream
localparam int MAX_BYTES = 65536;

logic [7:0] bs[MAX_BYTES];
logic [8*1024-1:0] bs_path;  // a shorter vector silently truncates a long path
int fd, nbytes, nwords, w, col, frames;
logic [31:0] hdr;
logic [MFPC*COLS-1:0] strobed = '0;  // every strobe line the loader pulsed

function automatic logic [31:0] word(input int idx);
    return {bs[4*idx], bs[4*idx+1], bs[4*idx+2], bs[4*idx+3]};  // big-endian
endfunction

// One frame at the core boundary: FrameData stable, then the strobe bits of
// one column high, then low, with FrameData held across the falling edge.
// The configuration cells are latches, transparent while their strobe is 1.
// First data word -> row Y<ROWS>, last -> row Y1. Y0 and Y<ROWS+1> are the
// terminal rows and hold no configuration.
task automatic load_frame(input logic [31:0] h, input int at);
    col = h >> (32 - COL_W);
    if (col >= COLS) fail("column_out_of_range");
    for (int r = ROWS; r >= 1; r--) FrameData[FBPR*r+:FBPR] = word(at + ROWS - r);
    #2 FrameSelect[MFPC*col+:MFPC] = h[MFPC-1:0];
    strobed |= FrameSelect;
    #4 FrameSelect = '0;
    #2 frames++;
endtask

task automatic load_bitstream;
    w = 0;
    while (w < nwords && word(w) !== SYNC) w++;
    if (w >= nwords) fail("no_sync_word");
    w++;
    if (w >= nwords) fail("no_desync_word");
    hdr = word(w);
    while (hdr[DESYNC_BIT] !== 1'b1) begin
        if (w + ROWS >= nwords) fail("truncated_frame");
        load_frame(hdr, w + 1);
        w += 1 + ROWS;
        if (w >= nwords) fail("no_desync_word");
        hdr = word(w);
    end
endtask

// The loader's stream: the sync word, then each frame followed by its check
// word, then the end word and the CRC (seal in efpga_gen.py). The checks are
// the loader's to make (tb/efpga/tb_mosaic_efpga.sv tests them); here they are
// skipped.
task automatic load_stream;
    logic [31:0] v;
    fd = $fopen(bs_path, "r");
    if (fd == 0) fail("cannot_open_bitstream");
    nwords = 0;
    while (nwords < MAX_BYTES / 4 && $fscanf(fd, "%h\n", v) == 1) begin
        {bs[4*nwords], bs[4*nwords+1], bs[4*nwords+2], bs[4*nwords+3]} = v;
        nwords++;
    end
    $fclose(fd);
    nbytes = 4 * nwords;
    if (nwords == 0 || word(0) !== SYNC) fail("no_sync_word");
    w = 1;
    hdr = word(w);
    while (hdr[DESYNC_BIT] !== 1'b1) begin
        if (w + ROWS + 1 >= nwords) fail("truncated_frame");
        load_frame(hdr, w + 1);
        w += 1 + ROWS + 1;
        hdr = word(w);
    end
    if (w != nwords - 2) fail("no_desync_word");  // the end word, then the CRC
endtask

task automatic load_from_plusargs;
    frames = 0;
    if ($test$plusargs("no_bitstream")) begin
        $display("negative control: no bitstream loaded");
        return;
    end
    if ($value$plusargs("stream=%s", bs_path)) begin
        load_stream();
    end else begin
        if (!$value$plusargs("bitstream=%s", bs_path)) fail("no_bitstream_plusarg");
        fd = $fopen(bs_path, "rb");
        if (fd == 0) fail("cannot_open_bitstream");
        nbytes = $fread(bs, fd);
        $fclose(fd);
        nwords = nbytes / 4;
        if (nbytes <= 0 || nbytes % 4 != 0) fail("bitstream_size");
        load_bitstream();
    end
    $display("loaded %0d frames from %0d bytes", frames, nbytes);
    // Every latch is enabled by one strobe line of its column and every
    // frame carries all rows, so once every strobe line was pulsed every
    // latch was written: the result cannot depend on the power-up state.
    if (strobed !== '1) fail("strobe_lines_not_all_pulsed");
endtask
