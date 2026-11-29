# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
"""The load of a stream of mosaic_efpga's loader (stream_words in
util/mosaic_gen/efpga_gen.py) as a VCD of FrameData and FrameSelect, for Yosys
sim in tb/efpga/run_equiv.sh: each frame as load_stream in
tb/efpga/load_bitstream.svh drives it. FrameData set, then the frame's strobe
bits high, then low, with FrameData held; the first data word on row ROWS.
The other inputs of tb/efpga/equiv_top.sv are held at 0, the clock stopped,
as the loader keeps it. With no stream, the negative control: no frame, every
latch at 0.

    python3 tb/efpga/equiv_load.py <manifest.json> <stream.hex | -> <load.vcd> <scope>

Standard library only."""
import json
import sys
from pathlib import Path

SYNC, COL_W, DESYNC_BIT = 0xFAB0FAB1, 5, 20
#: The inputs of equiv_top.sv besides FrameData and FrameSelect; io_in is 2 * ROWS.
HELD = {"clk": 1, "rst_n_in": 1, "valid": 1, "we": 1, "task_valid": 1, "be": 4, "addr": 8,
        "wdata": 32, "task_id": 16, "io_in": None}


def frames(words, rows):
    """[(column, strobe bits, data words)] of a stream: the sync word, each
    frame and its check word, the end word and the CRC."""
    if not words or words[0] != SYNC:
        raise SystemExit("no sync word")
    out, w = [], 1
    while not words[w] >> DESYNC_BIT & 1:
        if w + rows + 1 >= len(words):
            raise SystemExit("truncated frame")
        out.append((words[w] >> (32 - COL_W), words[w], words[w + 1:w + 1 + rows]))
        w += rows + 2
    if w != len(words) - 2:
        raise SystemExit("no end word")
    return out


def vcd(geometry, loaded, scope):
    rows, cols = geometry["rows"], geometry["cols"]
    fbpr, mfpc = geometry["frame_bits_per_row"], geometry["max_frames_per_col"]
    data_w, select_w = fbpr * (rows + 2), mfpc * cols
    lines = ["$timescale 1ns $end", f"$scope module {scope} $end",
             f"$var wire {data_w} ! FrameData $end", f"$var wire {select_w} \" FrameSelect $end"]
    held = [(f"h{i}", name, width or 2 * rows) for i, (name, width) in enumerate(HELD.items())]
    lines += [f"$var wire {width} {code} {name} $end" for code, name, width in held]
    lines += ["$upscope $end", "$enddefinitions $end", "#0", "b0 !", "b0 \""]
    lines += [f"b0 {code}" for code, _, _ in held]
    t = 10
    for col, header, data in loaded:
        if col >= cols:
            raise SystemExit(f"column {col} out of range")
        value = 0
        for r in range(rows, 0, -1):  # first word -> row ROWS
            value |= data[rows - r] << (fbpr * r)
        select = (header & ((1 << mfpc) - 1)) << (mfpc * col)
        lines += [f"#{t}", f"b{value:b} !", f"#{t + 2}", f"b{select:b} \"", f"#{t + 6}", "b0 \""]
        t += 8
    lines += [f"#{t}", "b0 !", f"#{t + 2}"]
    return "\n".join(lines) + "\n"


def main(argv):
    manifest, stream, out, scope = argv
    geometry = json.loads(Path(manifest).read_text())["geometry"]
    words = [] if stream == "-" else [int(line, 16) for line in Path(stream).read_text().split()]
    loaded = frames(words, geometry["rows"]) if words else []
    Path(out).write_text(vcd(geometry, loaded, scope))
    print(f"{len(loaded)} frames")


if __name__ == "__main__":
    main(sys.argv[1:])
