# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
"""The eFPGA fabric generator runs only the pinned FABulous, and never near a PDK.

FABulous installs a PDK through ciel into $PDK_ROOT on any project command once
FAB_PDK is set, and `create-project` always sets it: a run with the shell's own
environment downloaded 782 MB into a PDK checkout. efpga_gen.py therefore runs
every tool without the PDK variables and with its own HOME, and removes the
FAB_PDK line from the project. The first version of these tests checked the two
helpers and not that generate() uses them: a fake FABulous now records what it
is really run with.

The FABulous release is named in three places (the hash-locked requirements
file, the script that writes it, efpga_gen.FABULOUS), which must agree.

Nothing here runs FABulous. The simulated check is the sweep step
`efpga_fabric` (tb/efpga/run.sh).
"""

import json
import os
import re
import sys
import zlib
from pathlib import Path

import pytest

from harness.core import REPO_ROOT

sys.path.append(str(REPO_ROOT / "util" / "mosaic_gen"))

import efpga_gen  # noqa: E402

REQUIREMENTS = REPO_ROOT / "util/efpga-requirements.txt"

# What the pinned tools print (nextpnr on stderr); bit_gen has no version flag.
PINNED = {
    "FABulous": (1, "FABulous CLI 2.2.0"),
    "yosys": (1, "Yosys 0.62 (git sha1 7326bb7d, clang++ 21.1.2 -fPIC -O3)"),
    "nextpnr-generic": (2, '"nextpnr-generic" -- Next Generation Place and Route '
                           "(Version nextpnr-refs/tags/nextpnr-0.9)"),
    "bit_gen": (1, ""),
}


def _fake_tools(bin_dir, **replaced):
    for name, (stream, line) in {**PINNED, **replaced}.items():
        tool = bin_dir / name
        tool.write_text(f"#!/bin/sh\necho '{line}' >&{stream}\n")
        tool.chmod(0o755)
    return {"PATH": str(bin_dir)}


# FABulous reads FAB_* in any letter case; Yosys prefers XDG_STATE_HOME to HOME.
HOSTILE = {"HOME": "/home/user", "PDK_ROOT": "/pdk", "PDK": "ihp-sg13g2",
           "PDKPATH": "/pdk/ihp-sg13g2", "FAB_PDK": "ihp-sg13g2", "FAB_PDK_ROOT": "/pdk",
           "fab_pdk": "ihp-sg13g2", "Fab_Pdk_Root": "/pdk", "pdk_root": "/pdk",
           "XDG_STATE_HOME": "/home/user/.local/state"}

# What generate() needs from FABulous, and a record of how each call was made.
FAKE_FABULOUS = r"""#!/bin/sh
{ echo "CALL $*"; env; } >> "$RECORD"
case "$1" in
  --version) echo "FABulous CLI 2.2.0" ;;
  create-project)
    mkdir -p "$2/.FABulous" "$2/Fabric"
    printf "FAB_PROJ_LANG='verilog'\\nFAB_PDK='ihp-sg13g2'\\n" > "$2/.FABulous/.env" ;;
  -p)
    echo "CALL env-file $(tr '\\n' ' ' < "$2/.FABulous/.env")" >> "$RECORD"
    for name in NumberOfRows NumberOfCols FrameBitsPerRow MaxFramesPerCol; do
      echo "parameter $name=4,"
    done > "$2/Fabric/eFPGA_top.v"
    printf 'eFPGA eFPGA_inst (\n);\n' >> "$2/Fabric/eFPGA_top.v"
    echo "X1Y1,X1,Y1,A,MYSTERY_CELL,x" > "$2/.FABulous/bel.txt"
    touch "$2/Fabric/eFPGA.v" "$2/Fabric/models_pack.v" ;;
esac
"""


def test_the_tools_run_without_a_pdk_and_with_their_own_home(tmp_path):
    env = efpga_gen.tool_env({"PATH": "/bin", **HOSTILE}, tmp_path)
    assert env == {"PATH": "/bin", "HOME": str(tmp_path)}


def test_the_fab_pdk_line_of_a_new_project_is_removed(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("FAB_PROJ_LANG='verilog'\nFAB_PDK='ihp-sg13g2'\n"
                        "export fab_pdk_root=/pdk\nFAB_PROJ_VERSION='2.2.0'\n")
    efpga_gen.drop_pdk(env_file)
    assert env_file.read_text() == "FAB_PROJ_LANG='verilog'\nFAB_PROJ_VERSION='2.2.0'\n"


def test_generate_runs_fabulous_without_a_pdk(tmp_path):
    bin_dir, out, record = tmp_path / "bin", tmp_path / "out", tmp_path / "record"
    bin_dir.mkdir()
    _fake_tools(bin_dir)
    (bin_dir / "FABulous").write_text(FAKE_FABULOUS)
    environ = {**HOSTILE, "RECORD": str(record),
               "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    manifest = efpga_gen.generate(REPO_ROOT / "configs/efpga/small.csv", out, environ=environ)

    calls = record.read_text().split("CALL ")[1:]
    assert [call.split()[0] for call in calls] == ["--version", "create-project", "-p", "env-file"]
    for call in calls[:3]:
        names = [line.split("=")[0] for line in call.splitlines()[1:]]
        assert not [n for n in names if n.upper().startswith(("PDK", "FAB_", "XDG_"))]
        assert "HOME=/home/user" not in call.splitlines()
    for call in calls[1:3]:  # the two project commands
        assert f"HOME={out}/home" in call.splitlines()
    assert "FAB_PDK" not in calls[3]  # the project's .env when the fabric flow starts
    assert manifest["geometry"]["rows"] == 4
    assert json.loads((out / "manifest.json").read_text()) == manifest


@pytest.mark.parametrize("script", [
    "echo 'INFO | Using PDK at /pdk/ihp-sg13g2'",
    "echo 'not found locally, attempting to download'",
    'mkdir "$HOME/.ciel"',
])
def test_a_tool_that_touches_a_pdk_fails_the_run(tmp_path, script):
    tool = tmp_path / "tool"
    tool.write_text(f"#!/bin/sh\n{script}\n")
    tool.chmod(0o755)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    with pytest.raises(RuntimeError, match="touched a PDK"):
        efpga_gen._run([str(tool)], env, tmp_path / "tool.log")


def test_the_pinned_tools_are_accepted(tmp_path):
    found = efpga_gen.check_tools(_fake_tools(tmp_path))
    assert {name: tool.get("version") for name, tool in found.items()} == {
        name: line or None for name, (_, line) in PINNED.items()}
    assert all(tool["path"] == str(tmp_path / name) for name, tool in found.items())


@pytest.mark.parametrize("tool, prints", [
    ("FABulous", "FABulous CLI 2.1.0"),
    ("yosys", "Yosys 0.53 (git sha1 53c22ab7, g++ 15.1.1 -fPIC -O3)"),  # this host's
    ("nextpnr-generic", "(Version nextpnr-0.8)"),
])
def test_a_tool_of_another_version_is_refused(tmp_path, tool, prints):
    env = _fake_tools(tmp_path, **{tool: (1, prints)})
    with pytest.raises(RuntimeError, match=rf"^{tool}: .*nix develop \.#efpga"):
        efpga_gen.check_tools(env)


@pytest.mark.parametrize("tool", sorted(PINNED))
def test_a_missing_tool_is_refused(tmp_path, tool):
    env = _fake_tools(tmp_path)
    (tmp_path / tool).unlink()
    with pytest.raises(RuntimeError, match=rf"^{tool}: .*nix develop \.#efpga"):
        efpga_gen.check_tools(env)


@pytest.mark.parametrize("stamp", [None, "", "/some/other/directory"])
def test_a_directory_the_generator_did_not_make_is_not_deleted(tmp_path, stamp):
    (tmp_path / "keep.txt").write_text("not a fabric bundle")
    if stamp is not None:
        (tmp_path / efpga_gen.STAMP).write_text(stamp)  # a copied stamp names another place
    with pytest.raises(RuntimeError, match="refusing to delete"):
        efpga_gen.generate(REPO_ROOT / "configs/efpga/small.csv", tmp_path, environ={})
    assert (tmp_path / "keep.txt").exists()


def test_a_refused_run_leaves_the_previous_bundle(tmp_path):
    (tmp_path / efpga_gen.STAMP).write_text(str(tmp_path))
    (tmp_path / "manifest.json").write_text("{}")
    for out in (tmp_path, tmp_path / "fresh"):
        with pytest.raises(RuntimeError, match="FABulous: .*nix develop"):
            efpga_gen.generate(REPO_ROOT / "configs/efpga/small.csv", out,
                               environ={"PATH": str(tmp_path / "no-tools")})
    assert sorted(p.name for p in tmp_path.iterdir()) == [efpga_gen.STAMP, "manifest.json"]


def test_an_input_that_is_missing_or_inside_the_output_is_refused(tmp_path):
    inside = tmp_path / "out" / "preset.csv"
    inside.parent.mkdir()
    inside.write_text("FabricBegin\nFabricEnd\n")
    for preset in (tmp_path / "missing.csv", inside):
        with pytest.raises(RuntimeError, match="not a file outside"):
            efpga_gen.generate(preset, tmp_path / "out", environ={})
    assert inside.exists()


def test_the_requirements_file_locks_the_pinned_fabulous_by_hash():
    lines = [line for line in REQUIREMENTS.read_text().replace("\\\n", " ").splitlines()
             if line and not line.startswith("#")]
    assert len(lines) > 50
    for line in lines:
        assert "==" in line and "--hash=sha256:" in line, line
        assert "git+" not in line and " @ " not in line, line
    pin = f"fabulous-fpga=={efpga_gen.FABULOUS} "
    assert [line for line in lines if line.startswith(pin)]
    assert pin in (REPO_ROOT / "util/efpga-lock.sh").read_text()


def test_the_efpga_shell_installs_only_from_the_hash_locked_file():
    flake = (REPO_ROOT / "flake.nix").read_text()
    assert "inherit sim efpga fabric;" in flake
    assert '--no-build --python "$efpga_dir/venv/bin/python" --require-hashes "$efpga_req"' in flake
    assert 'efpga_req="$PWD/util/efpga-requirements.txt"' in flake
    # Of the venv only the wrapper directory is on PATH, and the wrapper drops
    # the PDK variables and does not pass a PYTHONPATH on.
    assert 'export PATH="$efpga_dir/bin:$PATH"' in flake
    assert flake.count("export PATH=") == 2  # this one and the sim shell's .venv
    assert "unset PDK_ROOT PDK PDKPATH FAB_PDK FAB_PDK_ROOT" in flake
    assert "PYTHONPATH= exec" in flake


def _bitstream(frames):
    """A bit_gen bitstream of one-row frames: {header: data word}."""
    words = [0x00AAFF01, 1, 0, 0, efpga_gen.SYNC]
    for header, data in frames.items():
        words += [header, data]
    return b"".join(word.to_bytes(4, "big") for word in words + [1 << 20])


def _sealed(head, frames, end):
    """What the loader expects: a check word after each frame and the end word,
    each the CRC-32 of the words from the sync word on, check words left out."""
    plain, words = list(head), list(head)
    for part in frames + [[end]]:
        plain += part
        words += part + [zlib.crc32(b"".join(w.to_bytes(4, "big") for w in plain))]
    return words


def test_the_stream_keeps_every_cell_registered_until_the_third_pass_and_the_tag_to_the_last():
    design = _bitstream({0x1: 0xA0, 0x2: 0x0B, 0x4: 0x3C})
    registered = _bitstream({0x1: 0x00, 0x2: 0xF0, 0x4: 0x00})
    tagged = _bitstream({0x1: 0x00, 0x2: 0x00, 0x4: 0x30})
    words = efpga_gen.stream_words(design, registered, tagged, rows=1, cells=4)
    assert words == _sealed([efpga_gen.SYNC], [
        [0x2, 0xF0],                            # the flip-flop outputs alone
        [0x1, 0xA0], [0x2, 0xFB], [0x4, 0x0C],  # the design, those bits still set, no tag
        [0x2, 0x0B],                            # as designed
        [0x4, 0x3C]], 1 << 20)                  # the tag


def test_a_dsp_or_regfile_output_switch_goes_out_with_the_flip_flop_outputs():
    """Our switches (register_by_default): 0 takes the output from the
    register, so a switch stays 0 until the third pass, like the tag."""
    design = _bitstream({0x1: 0xA0, 0x2: 0x0B, 0x4: 0x3C, 0x8: 0x05})
    registered = _bitstream({0x1: 0x00, 0x2: 0xF0, 0x4: 0x00, 0x8: 0x00})
    tagged = _bitstream({0x1: 0x00, 0x2: 0x00, 0x4: 0x30, 0x8: 0x00})
    switches = _bitstream({0x1: 0x00, 0x2: 0x01, 0x4: 0x00, 0x8: 0x04})
    words = efpga_gen.stream_words(design, registered, tagged, rows=1, cells=4, switches=switches)
    assert words == _sealed([efpga_gen.SYNC], [
        [0x2, 0xF0],                                         # the flip-flop outputs alone
        [0x1, 0xA0], [0x2, 0xFA], [0x4, 0x0C], [0x8, 0x01],  # no switch, no tag
        [0x2, 0x0B], [0x8, 0x05],                            # as designed
        [0x4, 0x3C]], 1 << 20)                               # the tag


def test_the_unload_turns_the_dsp_and_regfile_switches_off_first():
    design = _bitstream({0x1: 0xA0, 0x2: 0x0B, 0x8: 0x05})
    unload = _bitstream({0x1: 0x80, 0x2: 0xF0, 0x8: 0x01})
    registered = _bitstream({0x1: 0x00, 0x2: 0xF0, 0x8: 0x00})
    switches = _bitstream({0x1: 0x00, 0x2: 0x01, 0x8: 0x04})
    words = efpga_gen.unload_words(design, unload, registered, rows=1, tag=0x1234,
                                   switches=switches)
    assert words == _sealed([efpga_gen.SYNC, 0xFAB21234], [
        [0x2, 0xFA], [0x8, 0x01],                # every output from its register
        [0x1, 0x80], [0x2, 0xF0], [0x8, 0x01]], 1 << 20)
    with pytest.raises(RuntimeError, match="every cell on its flip-flop"):
        efpga_gen.unload_words(design, _bitstream({0x1: 0x80, 0x2: 0xF0, 0x8: 0x05}),
                               registered, rows=1, tag=1, switches=switches)


def test_the_unload_fasm_turns_the_switches_off():
    switches = ["X4Y2.A.ACCout", "X3Y1.A.AD_reg", "X3Y1.A.BD_reg"]
    assert efpga_gen.unload_fasm("X4Y2.A.ACC\nX4Y2.A.ACCout\nX3Y1.A.BD_reg\n", [],
                                 switches) == "X4Y2.A.ACC\n"


def test_the_compile_sets_the_switches_of_the_outputs_a_design_reads_combinationally():
    def cell(kind, bel, params, pins):
        return {"type": kind, "attributes": {"NEXTPNR_BEL": bel}, "parameters": params,
                "connections": pins}
    pnr = json.dumps({"modules": {"top_wrapper": {"ports": {"o": {"bits": [7]}}, "cells": {
        # port A unread, port B read and combinational in FABulous's sense
        "rf": cell("RegFile_32x4", "X3Y4/A", {"AD_reg": "1", "BD_reg": "0"},
                   {"AD0": [2], "BD0": [3], "BD1": [4]}),
        "mac": cell("MULADD", "X4Y4/A", {}, {"A0": [6], "Q0": [5]}),
        "acc": cell("MULADD", "X4Y2/A", {"ACCout": "00000000000000000000000000000001"},
                    {"Q0": [7]}),
        "lut": cell("FABULOUS_LC", "X1Y1/A", {}, {"I0": [3], "I1": [5], "O": [6]})}}}})
    fasm = "X3Y4.A.AD_reg\nX4Y2.A.ACCout\nX4Y2.A.ACC\nX1Y1.A.FF\n"
    assert efpga_gen.set_output_switches(fasm, pnr).splitlines() == [
        "X4Y2.A.ACC", "X1Y1.A.FF", "X3Y4.A.BD_reg", "X4Y4.A.ACCout"]


def test_a_tag_bit_that_selects_a_flip_flop_is_refused():
    with pytest.raises(RuntimeError, match="also a flip-flop output selection"):
        efpga_gen.stream_words(_bitstream({0x1: 0x1}), _bitstream({0x1: 0x1}),
                               _bitstream({0x1: 0x1}), rows=1, cells=1)


def test_the_unload_registers_every_cell_before_any_function_changes():
    design = _bitstream({0x1: 0xA0, 0x2: 0x0B, 0x4: 0x3C})
    unload = _bitstream({0x1: 0x80, 0x2: 0xF0, 0x4: 0x3C})  # INIT bits gone, every cell registered
    registered = _bitstream({0x1: 0x00, 0x2: 0xF0, 0x4: 0x00})
    words = efpga_gen.unload_words(design, unload, registered, rows=1, tag=0x1234)
    assert words == _sealed([efpga_gen.SYNC, 0xFAB21234], [
        [0x2, 0xFB],                            # the frame of the flip-flop outputs, the rest as designed
        [0x1, 0x80], [0x2, 0xF0], [0x4, 0x3C]], 1 << 20)
    with pytest.raises(RuntimeError, match="every cell on its flip-flop"):
        efpga_gen.unload_words(design, design, registered, rows=1, tag=1)


def test_the_unload_keeps_the_routes_and_puts_every_cell_on_its_flip_flop():
    fasm = ("# routing for net 'x'\n"
            "X1Y1.A.INIT[15:0] = 16'b1010101000000000\n"
            "X1Y1.A.FF\n"
            "X1Y1.A.IOmux\n"
            "X1Y1.B.SET_NORESET\n"
            "X1Y1.J_EN_END0.LA_EN\n"
            "X1Y1.J_SR_END0.LB_SR\n"
            "X1Y1.LA_O.E1BEG0\n"
            "X3Y4.L.C_bit1\n")
    flops = [["X1Y1", "X1", "Y1", bel, "FABULOUS_LC", ""] for bel in "AB"]
    assert efpga_gen.unload_fasm(fasm, flops).splitlines() == [
        "# routing for net 'x'", "X1Y1.A.IOmux", "X1Y1.LA_O.E1BEG0", "X3Y4.L.C_bit1",
        "X1Y1.A.FF", "X1Y1.B.FF"]


def test_the_tag_and_its_check_are_the_configuration_outputs_of_the_edges():
    inst = "".join(f"    .Tile_X3Y{4 - k // 4}_Config_accessC_bit{k % 4}(Config_accessC[{k}]),\n"
                   f"    .Tile_X0Y{4 - k // 4}_A_config_C_bit{k % 4}(A_config_C[{k}]),\n"
                   f"    .Tile_X0Y{4 - k // 4}_B_config_C_bit{k % 4}(B_config_C[{k}]),\n"
                   for k in range(16))
    bels = "".join(f"BelBegin,X3Y{y},L,Config_access,Config_access\n"
                   f"BelBegin,X0Y{y},C,Config_access,A_config_\n"
                   f"BelBegin,X0Y{y},D,Config_access,B_config_\n" for y in range(1, 5))
    tag, a, b = efpga_gen.tag_features(inst, bels)
    assert tag[0] == "X3Y4.L.C_bit0" and tag[5] == "X3Y3.L.C_bit1" and tag[15] == "X3Y1.L.C_bit3"
    assert a[0] == "X0Y4.C.C_bit0" and b[15] == "X0Y1.D.C_bit3"
    lines = efpga_gen.tag_lines(0x0001, (tag, a, b))
    assert lines == [tag[0]] + a[1:] + b[1:]  # the tag, then its complement twice
    with pytest.raises(RuntimeError, match="lacks 16 configuration outputs"):
        efpga_gen.tag_features(inst, bels.replace("BelBegin,X0Y1,D,Config_access,B_config_\n", ""))


@pytest.mark.parametrize("design, registered", [
    (_bitstream({0x1: 1, 0x2: 2, 0x4: 3}), _bitstream({0x1: 0, 0x2: 0})),          # a frame short
    (_bitstream({0x1: 1, 0x2: 2, 0x4: 3}), _bitstream({0x1: 0, 0x4: 0, 0x2: 0})),  # another order
    (b"\0" * 16, b"\0" * 16),                                                      # no sync word
    (b"", b""),
])
def test_a_stream_is_refused_when_the_two_bitstreams_differ_in_shape(design, registered):
    with pytest.raises(RuntimeError, match="not frames of the same fabric"):
        efpga_gen.stream_words(design, registered, registered, rows=1, cells=0)


def test_a_stream_is_refused_when_a_cell_would_stay_combinational():
    design = _bitstream({0x1: 0xA0, 0x2: 0x0B})
    with pytest.raises(RuntimeError, match="one bit per cell"):
        efpga_gen.stream_words(design, _bitstream({0x1: 0x00, 0x2: 0x70}), design, rows=1, cells=4)


def test_two_designs_of_the_same_name_are_refused_before_anything_runs(tmp_path):
    for name in ("a/d.v", "b/d.v", "w.v"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("")
    pairs = [(tmp_path / "a/d.v", tmp_path / "w.v"), (tmp_path / "b/d.v", tmp_path / "w.v")]
    with pytest.raises(RuntimeError, match="same file name"):
        efpga_gen.generate(REPO_ROOT / "configs/efpga/small.csv", tmp_path / "out", pairs, environ={})
    assert not (tmp_path / "out").exists()


def test_a_fabric_with_a_cell_the_frame_order_does_not_cover_gets_no_bitstream(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _fake_tools(bin_dir)
    (bin_dir / "FABulous").write_text(FAKE_FABULOUS)
    for name in ("d.v", "w.v"):
        (tmp_path / name).write_text("")
    environ = {**HOSTILE, "RECORD": str(tmp_path / "record"),
               "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    with pytest.raises(RuntimeError, match="MYSTERY_CELL"):
        efpga_gen.generate(REPO_ROOT / "configs/efpga/small.csv", tmp_path / "out",
                           [(tmp_path / "d.v", tmp_path / "w.v")], environ=environ)
    assert not (tmp_path / "out" / "bitstream").exists()


# ── the shell: a top_wrapper generated from a design's ports ─────────

SMALL = {"rows": 4, "cols": 4, "frame_bits_per_row": 32, "max_frames_per_col": 20}
MEDIUM = {"rows": 8, "cols": 8, "frame_bits_per_row": 32, "max_frames_per_col": 20}


def _all_ports(geometry):
    """Every port of the shell, the pads as wide as the preset has them."""
    return {name: (direction, width or 2 * geometry["rows"])
            for name, (direction, width) in efpga_gen.SHELL.items()}
INSTANCE = re.compile(r'\(\* keep(?:, BEL="([^"]*)")? \*\) (\w+) \w+ \((.*)\);')


def _pins(wrapper_text, rename=None):
    """{signal bit: (BEL, cell, pin)} of a top_wrapper's cell instances."""
    pins = {}
    for bel, cell, connections in INSTANCE.findall(wrapper_text):
        for pin, signal in re.findall(r"\.(\w+)\(([^)]+)\)", connections):
            if signal[0].isdigit():  # a constant the shell holds
                continue
            signal = (rename or {}).get(signal, signal)
            assert signal not in pins, signal
            pins[signal] = (bel, cell, pin)
    return pins


def test_the_shell_binds_every_signal_where_the_tested_wrappers_do():
    """bus_regs_wrapper.v and counter8_en_wrapper.v were written by hand and
    simulated (efpga_wrapper, efpga_soc): the shell puts each of their
    signals on the same cell and pin."""
    bus = _pins((REPO_ROOT / "tb/efpga/bus_regs_wrapper.v").read_text(), {"addr0": "addr[0]"})
    assert len(bus) == 70  # wdata, rdata, valid, we, rst_n, addr0, ack, clk
    shell = _pins(efpga_gen.shell_wrapper("bus_regs", {
        "clk": ("input", 1), "rst_n": ("input", 1), "valid": ("input", 1), "we": ("input", 1),
        "addr": ("input", 8), "wdata": ("input", 32), "ack": ("output", 1),
        "rdata": ("output", 32)}, SMALL))
    assert {signal: shell[signal] for signal in bus} == bus
    assert len(set(shell.values())) == len(shell)  # one pin per signal

    pads = _pins((REPO_ROOT / "tb/efpga/counter8_en_wrapper.v").read_text())
    assert len(pads) == 25
    assert _pins(efpga_gen.shell_wrapper("counter8_en", {
        "clk": ("input", 1), "io_in": ("input", 8), "io_out": ("output", 8),
        "io_oeb": ("output", 8)}, SMALL)) == pads


@pytest.mark.parametrize("geometry", [SMALL, MEDIUM])
def test_the_whole_shell_uses_each_pin_once(geometry):
    ports = _all_ports(geometry)
    shell = _pins(efpga_gen.shell_wrapper("all", ports, geometry))
    assert len(shell) == sum(width for _, width in ports.values())
    assert len(set(shell.values())) == len(shell)
    assert "all top_i (.clk(clk), .rst_n(rst_n)" in efpga_gen.shell_wrapper("all", ports, geometry)


def test_the_shell_holds_ack_low_and_the_pads_released_when_unbound():
    held = efpga_gen.shell_wrapper("leds", {"clk": ("input", 1)}, SMALL)
    assert held.count(".T(1'b1)") == 8
    assert held.count(".I0(1'b0)") == 1 and '"X3Y4.FAB2RAM_C"' in held
    bound = efpga_gen.shell_wrapper("all", _all_ports(SMALL), SMALL)
    assert "1'b" not in bound
    # On the 16 pads of `medium`, a design that drives 8 leaves the other 8 released.
    narrow = efpga_gen.shell_wrapper("leds", {"io_out": ("output", 8), "io_oeb": ("output", 8)},
                                     MEDIUM)
    assert narrow.count(".T(1'b1)") == 8 and narrow.count(".T(io_oeb[") == 8
    assert '"X0Y8.B"' in narrow and '"X0Y1.A"' in narrow  # pad 0, pad 15


def test_the_task_ports_are_where_the_wrapper_drives_them():
    """hw/efpga/mosaic_efpga.sv puts task_valid on ctl[15] and task_id on
    ctl[31:16] of the east edge, reads task_result from the second byte of
    each row's outputs and task_done from FAB2RAM_C.I1 of the first row."""
    pins = _pins(efpga_gen.shell_wrapper("all", _all_ports(SMALL), SMALL))
    assert pins["task_valid"] == ("X3Y3.RAM2FAB_D3", "InPass4_frame_config_mux", "O3")
    assert pins["task_id[0]"] == ("X3Y2.RAM2FAB_D2", "InPass4_frame_config_mux", "O0")
    assert pins["task_id[15]"] == ("X3Y1.RAM2FAB_D3", "InPass4_frame_config_mux", "O3")
    assert pins["task_result[0]"] == ("X3Y4.FAB2RAM_D2", "OutPass4_frame_config_mux", "I0")
    assert pins["task_result[31]"] == ("X3Y1.FAB2RAM_D3", "OutPass4_frame_config_mux", "I3")
    assert pins["task_done"] == ("X3Y4.FAB2RAM_C", "OutPass4_frame_config_mux", "I1")
    wrapper = (REPO_ROOT / "hw/efpga/mosaic_efpga.sv").read_text()
    assert "{task_q[31:16], t_valid_q, u_addr_q, u_be_q, ~user_rst_q, u_we_q," in wrapper
    assert "assign result_x[8*g+:8] = FAB2RAM_D_O[16*g+8+:8];" in wrapper
    assert "done_q <= fab_en & (fab_tick ? FAB2RAM_C_O[1] : done_q);" in wrapper
    # Without task_done the shell holds it low: no task ends.
    held = efpga_gen.shell_wrapper("leds", {"clk": ("input", 1)}, SMALL)
    assert held.count(".I1(1'b0)") == 1


def test_the_interrupt_is_where_the_wrapper_reads_it():
    """hw/efpga/mosaic_efpga.sv takes irq from FAB2RAM_C.I2 of the first row,
    as ack and task_done, and holds it at 0 while the fabric is cut off; the
    shell holds it low for a design without it."""
    pins = _pins(efpga_gen.shell_wrapper("all", _all_ports(MEDIUM), MEDIUM))
    assert pins["irq"] == ("X7Y8.FAB2RAM_C", "OutPass4_frame_config_mux", "I2")
    wrapper = (REPO_ROOT / "hw/efpga/mosaic_efpga.sv").read_text()
    assert "irq_o <= fab_en & (fab_tick ? FAB2RAM_C_O[2] : irq_o);" in wrapper
    held = efpga_gen.shell_wrapper("leds", {"clk": ("input", 1)}, SMALL)
    assert held.count(".I2(1'b0)") == 1
    assert ".I2(1'b0)" not in efpga_gen.shell_wrapper("job", {"irq": ("output", 1)}, SMALL)


@pytest.mark.parametrize("ports, error", [
    ({"dma_req": ("output", 1)}, "port dma_req .* is not in the shell"),
    ({"irq": ("output", 2)}, "port irq .* is not in the shell"),
    ({"addr": ("input", 30)}, "port addr .* is not in the shell"),
    ({"ack": ("input", 1)}, "port ack .* is not in the shell"),
    ({"io_out": ("output", 8)}, "io_out and io_oeb go together"),
    ({"io_out": ("output", 8), "io_oeb": ("output", 4)}, "io_out and io_oeb go together"),
    ({"io_in": ("input", 9)}, "port io_in .* is not in the shell"),
])
def test_a_port_outside_the_shell_is_refused(ports, error):
    with pytest.raises(RuntimeError, match=f"^mine: {error}"):
        efpga_gen.shell_wrapper("mine", ports, SMALL)


def test_designs_compile_only_for_a_fabric_of_this_script(tmp_path):
    design = tmp_path / "mine.v"
    design.write_text("module mine; endmodule\n")
    with pytest.raises(RuntimeError, match="not a fabric this script generated"):
        efpga_gen.compile_designs(tmp_path / "nothing", tmp_path / "out", [(design, None)])
    fabric = tmp_path / "fabric"
    (fabric / "proj").mkdir(parents=True)
    (fabric / "manifest.json").write_text("{}")
    with pytest.raises(RuntimeError, match="neither inside"):
        efpga_gen.compile_designs(fabric, fabric / "out", [(design, None)], environ={})


# ── hardening tiles for GF180MCU (harden; `nix develop .#fabric`) ──────


def _fabric_dir(tmp_path):
    fabric = tmp_path / "fabric"
    (fabric / "proj").mkdir(parents=True)
    (fabric / "manifest.json").write_text(json.dumps({"geometry": SMALL}))
    return fabric


def test_the_tile_flow_runs_only_in_the_fabric_shell(tmp_path):
    with pytest.raises(RuntimeError, match=r"fabric shell. fix: nix develop \.#fabric"):
        efpga_gen.harden(_fabric_dir(tmp_path), tmp_path / "out", ["LUT4AB"], environ={})
    assert not (tmp_path / "out").exists()


def test_the_tile_flow_refuses_a_directory_it_did_not_generate_or_no_pdk(tmp_path):
    shell = {"MOSAIC_FABRIC_SHELL": "librelane-3.0.11", "MOSAIC_FABULOUS_PYTHON": "python",
             "MOSAIC_FABRIC_PYTHONPATH": "site-packages"}
    with pytest.raises(RuntimeError, match="not a fabric this script generated"):
        efpga_gen.harden(tmp_path, tmp_path / "out", ["LUT4AB"], environ=shell)
    with pytest.raises(RuntimeError, match="no gf180mcuD in it"):
        efpga_gen.harden(_fabric_dir(tmp_path), tmp_path / "out", ["LUT4AB"],
                         pdk_root=tmp_path / "nopdk", environ=shell)
    assert not (tmp_path / "out").exists()


def test_the_tile_flow_gets_the_pdk_itself_and_turns_no_check_off():
    """FABulous's settings enable a PDK through ciel (a download) whenever
    FAB_PDK names a family ciel knows: the driver keeps that check out of the
    context and hands the clone to the flow. No check is turned off: the loop
    check stays on for tiles, which hold no loop (docs/efpga.md). What the flow
    is told adds repair steps: the one step it takes out, it puts back later."""
    driver = efpga_gen.HARDEN
    compile(driver, "harden", "exec")  # it runs under another interpreter: check it parses
    assert "FABulousSettings.model_construct(" in driver  # no validation: no ciel
    assert "init_context" not in driver and "FAB_PDK" not in driver and "ciel." not in driver
    assert 'custom_config_overrides=job["config"]' in driver and "ERROR_ON" not in driver
    assert "ConditionalMagicDRC.run = DRC.run" in driver  # Magic DRC always runs
    config = efpga_gen.TILE_CONFIG
    assert set(config) == {"FABULOUS_LOOP_SUBSTITUTE_STEPS", "EXTRA_EXCLUDED_CELLS",
                           "OUTPUT_CAP_LOAD", "FABULOUS_DRT_TIMEOUT"}
    steps = config["FABULOUS_LOOP_SUBSTITUTE_STEPS"]
    assert [step for step, by in steps.items() if by is None] == ["FABulous.DiodesOnPorts"]
    assert all(step.startswith("+") for step, by in steps.items() if by is not None)
    assert list(steps.values())[1:] == ["OpenROAD.RepairDesignPostGPL", "FABulous.DiodesOnPorts",
                                        "OpenROAD.RepairDesignPostGRT"]
    assert efpga_gen.TILE_GATE == ("magic__drc_error__count", "klayout__drc_error__count",
                                   "design__lvs_error__count", "antenna__violating__nets")


def test_the_fabric_shell_takes_librelane_3_0_11_on_the_signoff_nix_eda():
    flake = (REPO_ROOT / "flake.nix").read_text()
    assert 'librelane-fabric.url = "github:librelane/librelane/3.0.11";' in flake
    assert 'librelane-fabric.inputs.nix-eda.follows = "librelane/nix-eda";' in flake
    assert 'librelane.url = "github:librelane/librelane/3.0.0";' in flake  # signoff unchanged
    assert "unset PDK_ROOT PDK PDKPATH FAB_PDK FAB_PDK_ROOT" in flake
    lock = json.loads((REPO_ROOT / "flake.lock").read_text())["nodes"]
    assert lock["librelane-fabric"]["inputs"]["nix-eda"] == ["librelane", "nix-eda"]
    assert lock["librelane-fabric"]["locked"]["rev"].startswith("33ab64861c55")


def _tile_run(tmp_path, fabric, name, tiles):
    run = tmp_path / name
    run.mkdir()
    (run / "manifest.json").write_text(json.dumps({
        "fabric": {"manifest_sha256": efpga_gen._sha256(fabric / "manifest.json")},
        "tiles": {tile: {"clean": clean} for tile, clean in tiles.items()}}))
    return run


def test_the_fabric_is_stitched_only_from_clean_macros_of_its_own_tiles(tmp_path):
    fabric = _fabric_dir(tmp_path)
    (fabric / "proj" / "fabric.csv").write_text(
        "FabricBegin\nNULL,N_term_single,NULL\nW_IO,LUT4AB,RAM_IO\nFabricEnd\n")
    good = _tile_run(tmp_path, fabric, "good", {"W_IO": True, "LUT4AB": True, "RAM_IO": True})
    with pytest.raises(RuntimeError, match="no clean macro of N_term_single"):
        efpga_gen.stitch(fabric, tmp_path / "out", [good], environ={})
    dirty = _tile_run(tmp_path, fabric, "dirty", {"N_term_single": False})
    with pytest.raises(RuntimeError, match="N_term_single is not clean"):
        efpga_gen.stitch(fabric, tmp_path / "out", [good, dirty], environ={})
    twice = _tile_run(tmp_path, fabric, "twice", {"LUT4AB": True})
    with pytest.raises(RuntimeError, match="LUT4AB: a macro in two runs"):
        efpga_gen.stitch(fabric, tmp_path / "out", [good, twice], environ={})
    other = tmp_path / "other"
    (other).mkdir()
    (other / "manifest.json").write_text(json.dumps({"fabric": {"manifest_sha256": "0"}}))
    with pytest.raises(RuntimeError, match="its tiles are not of"):
        efpga_gen.stitch(fabric, tmp_path / "out", [other], environ={})
    assert not (tmp_path / "out").exists()


def test_the_stitching_driver_parses_and_uses_the_projects_fabric_config():
    compile(efpga_gen.STITCH, "stitch", "exec")
    assert 'base_config_path=proj / "Fabric" / "gds_config.yaml", **job["config"]' in efpga_gen.STITCH
    assert "ConditionalMagicDRC.run = DRC.run" in efpga_gen.STITCH  # Magic DRC always runs
    # its long feeds above Metal2, where a tile's diode may not reach (STITCH_CONFIG)
    assert efpga_gen.STITCH_CONFIG == {"RT_MIN_LAYER": "Metal3"}


def _fake_klayout(tmp_path, items):
    """A `klayout` that writes a report of ``items`` errors and its arguments."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "klayout").write_text(
        '#!/bin/sh\necho "$@" > "$HOME/args"\n'
        'for a in "$@"; do case "$a" in report=*) r="${a#report=}";; esac; done\n'
        f'printf "<report><items>{"<item></item>" * items}</items></report>" > "$r"\n')
    (bin_dir / "klayout").chmod(0o755)
    return {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path)}


def test_the_klayout_antenna_deck_counts_the_reports_errors(tmp_path):
    env = _fake_klayout(tmp_path, 2)
    gds = tmp_path / "eFPGA.gds"
    assert efpga_gen._klayout_antenna(gds, tmp_path / "pdk", env, tmp_path / "ant.log") == 2
    args = (tmp_path / "args").read_text()
    assert str(tmp_path / "pdk" / efpga_gen.ANTENNA_DECK) in args
    assert f"input={gds}" in args and "topcell=eFPGA" in args


def test_an_antenna_error_leaves_the_stitched_fabric_unclean(tmp_path, monkeypatch):
    """Clean by every metric of the stitch's flow, unclean by the deck's."""
    fabric = _fabric_dir(tmp_path)
    (fabric / "proj" / "fabric.csv").write_text("FabricBegin\nW_IO\nFabricEnd\n")
    run = _tile_run(tmp_path, fabric, "tiles", {"W_IO": True})
    seen = {}

    def flow(driver, job, macro, *rest):
        seen["job"] = job
        (macro / "final_views" / "gds").mkdir(parents=True)
        (macro / "final_views" / "gds" / "eFPGA.gds").write_text("")
        return {"gate": {key: 0 for key in efpga_gen.TILE_GATE}, "clean": True}

    monkeypatch.setattr(efpga_gen, "_macro_flows",
                        lambda *a: ("python", {}, _fake_klayout(tmp_path, 2), ("rev", "")))
    monkeypatch.setattr(efpga_gen, "_macro_flow", flow)
    monkeypatch.setattr(efpga_gen, "_macro_manifest", lambda *a, **k: None)
    gate = efpga_gen.stitch(fabric, tmp_path / "out", [run], pdk_root=tmp_path / "pdk")
    assert seen["job"]["config"] == efpga_gen.STITCH_CONFIG
    assert gate["gate"]["klayout__antenna_error__count"] == 2 and not gate["clean"]


# nextpnr's log for a design of 96 flip-flops on small (2026-11-28), cut to its
# table and its error.
TOO_LARGE = """Info: Checksum: 0x8c50f487

Info: Device utilisation:
Info: \t         FABULOUS_LC:     162/     64   253%
Info: \tIO_1_bidirectional_frame_config_pass:       8/      8   100%
Info: \t       FABULOUS_MUX2:       0/     32     0%

Info: Placed 29 cells based on constraints.
ERROR: Unable to place cell '$abc$783$auto$blifparse.cc:557:parse_blif$881', no BELs remaining to implement cell type 'FABULOUS_LC'
"""


def test_the_utilisation_is_read_from_nextpnrs_table():
    assert efpga_gen.utilisation(TOO_LARGE) == {
        "FABULOUS_LC": (162, 64), "IO_1_bidirectional_frame_config_pass": (8, 8),
        "FABULOUS_MUX2": (0, 32)}
    assert efpga_gen.utilisation("ERROR: no such file") == {}


def _nextpnr(monkeypatch, log_text, fails):
    def run(argv, env, log, cwd=None):
        log.write_text(log_text)
        if fails:
            raise RuntimeError(f"{argv[0]} failed (exit 255), see {log}")
    monkeypatch.setattr(efpga_gen, "_run", run)


def test_a_design_too_large_is_named_with_what_it_needs(monkeypatch, tmp_path):
    _nextpnr(monkeypatch, TOO_LARGE, fails=True)
    with pytest.raises(RuntimeError, match=r"^big does not fit the fabric: it needs 162 "
                                           r"FABULOUS_LC and the fabric has 64\."):
        efpga_gen._place("big", ["nextpnr-generic"], {}, tmp_path / "n.log")


def test_a_failure_that_is_not_the_size_keeps_nextpnrs_message(monkeypatch, tmp_path):
    _nextpnr(monkeypatch, TOO_LARGE.replace("162/", "60/"), fails=True)
    with pytest.raises(RuntimeError, match="nextpnr-generic failed"):
        efpga_gen._place("big", ["nextpnr-generic"], {}, tmp_path / "n.log")


def test_a_placed_design_reports_its_logic_cells(monkeypatch, tmp_path, capsys):
    _nextpnr(monkeypatch, TOO_LARGE.replace("162/", "53/"), fails=False)
    efpga_gen._place("alu", ["nextpnr-generic"], {}, tmp_path / "n.log")
    assert capsys.readouterr().out == "efpga_gen: alu uses 53 of 64 logic cells\n"



def test_a_cell_the_fabric_lacks_is_named_before_nextpnr(monkeypatch, tmp_path):
    netlist = tmp_path / "d.json"
    # Yosys writes its library's cells, which hold none, before the design.
    netlist.write_text(json.dumps({"modules": {"FABULOUS_LC": {"cells": {}}, "top_wrapper": {"cells": {
        "m0": {"type": "RegFile_32x4"}, "m1": {"type": "RegFile_32x4"},
        "l0": {"type": "FABULOUS_LC"}}}}}))
    monkeypatch.setattr(efpga_gen, "_run", lambda *a, **k: pytest.fail("nextpnr ran"))
    with pytest.raises(RuntimeError, match=r"^d does not fit the fabric: it needs 2 RegFile_32x4 "
                                           r"and the fabric has 0\. .*soc\.efpga\.regfiles"):
        efpga_gen._place("d", ["nextpnr-generic", "--json", str(netlist)], {}, tmp_path / "n.log",
                         {"FABULOUS_LC"})


def test_a_design_too_large_names_the_count_to_raise(monkeypatch, tmp_path):
    _nextpnr(monkeypatch, TOO_LARGE, fails=True)
    with pytest.raises(RuntimeError, match=r"or a larger soc\.efpga\.luts has more"):
        efpga_gen._place("big", ["nextpnr-generic"], {}, tmp_path / "n.log")


def test_the_use_of_dsps_and_regfiles_is_printed(monkeypatch, tmp_path, capsys):
    log = ("Info: Device utilisation:\n"
           "Info: \t         FABULOUS_LC:      40/     64    62%\n"
           "Info: \t        RegFile_32x4:       0/      4     0%\n"
           "Info: \t              MULADD:       3/      4    75%\n\n")
    _nextpnr(monkeypatch, log, fails=False)
    efpga_gen._place("mac_regs", ["nextpnr-generic"], {}, tmp_path / "n.log")
    assert capsys.readouterr().out == (
        "efpga_gen: mac_regs uses 40 of 64 logic cells, 3 of 4 DSPs, 0 of 4 RegFiles\n")


# ── DSPs in a design: multiplies to MULADD, efpga_muladd ─────────────


def test_without_dsps_the_synthesis_is_todays():
    assert efpga_gen._synth_script("/o/d", Path("/p"), False) == (
        "synth_fabulous -top top_wrapper -json /o/d.json -extra-plib /p/user_design/custom_prims.v")


def test_with_dsps_multiplies_go_to_muladd_before_alumacc():
    script = efpga_gen._synth_script("/o/d", Path("/p"), True)
    steps = ["synth_fabulous -top top_wrapper", "-run :coarse", "DSP_NAME=$__MUL8X8",
             f"techmap -map {efpga_gen.DSP_MAP}", "chtype -set $mul t:$__soft_mul", "-run coarse:"]
    at = [script.index(step) for step in steps]
    assert at == sorted(at)
    last = script.split(";")[-1]
    assert "-run coarse:" in last and "-json /o/d.json" in last
    assert script.count("-json") == 1


def test_the_map_extends_by_signedness_and_mixed_stays_soft():
    text = efpga_gen.DSP_MAP.read_text()
    assert '(* techmap_celltype = "$__MUL8X8" *)' in text
    assert ".signExtension(A_SIGNED ? 1'b1 : 1'b0)" in text
    # Yosys refuses a $mul of mixed signedness: as mul2dsp's _90_soft_mul, the
    # unsigned operand one bit wider and signed, a $__soft_mul until chtype.
    assert "if (A_SIGNED != B_SIGNED)" in text and "\\$__soft_mul #(" in text
    assert "\\$mul #(" not in text
    assert ".A({1'b0, A})" in text and ".B({1'b0, B})" in text
    assert "assign a = $signed(A);" in text and "assign b = $signed(B);" in text


def test_the_wrapper_has_one_interface_for_the_model_and_the_cell():
    def ports(path):
        text = (REPO_ROOT / "hw" / "efpga" / path).read_text()
        return re.search(r"module efpga_muladd\s*#\((.*?)\)\s*\((.*?)\);", text, re.S).groups()
    model, cell = ports("efpga_muladd.v"), ports("efpga_muladd_cell.v")
    assert model == cell
    assert "MULADD #(" in (REPO_ROOT / "hw/efpga/efpga_muladd_cell.v").read_text()
    for name in ("A_REG", "B_REG", "C_REG", "ACC", "SIGNED", "ACC_OUT"):
        assert f"parameter {name} = 0" in model[0]


# ── the delays of the pips (delays, --timed; `nix develop .#fabric`) ───────

# A column as eFPGA.v chains it: the pin clocks X1Y2, whose UserCLKo clocks X1Y1.
TOP = """(* keep *) S_term_single Tile_X1Y2_S_term_single (
    .UserCLK(UserCLK),
    .UserCLKo(Tile_X1Y2_UserCLKo));
`ifdef EMULATION
`endif
    Tile_X1Y1_LUT4AB
    (
    .N1END(Tile_X1Y2_N1BEG),
    .UserCLK(Tile_X1Y2_UserCLKo),
    .UserCLKo(Tile_X1Y1_UserCLKo)
    );
    Tile_X2Y1_LUT4AB
    (
    .UserCLK(UserCLK),
    .UserCLKo(Tile_X2Y1_UserCLKo)
    );
"""
CLOCK = {"S_term_single": {"through": 3.1, "flops": None},
         "LUT4AB": {"through": 4.4, "flops": 1.7}}

PIPS = ("#Tile-internal pips on tile X1Y1:\n"
        "X1Y1,N1END0,X1Y1,LA_I0,{a},N1END0.LA_I0\n"
        "X1Y1,LA_O,X1Y1,E1BEG0,{b},LA_O.E1BEG0\n"
        "#Tile-external pips on tile X1Y1:\n"
        "X1Y1,E1BEG0,X2Y1,E1END0,{c},E1BEG0.E1END0\n")


def _routing_dirs(tmp_path, delays):
    proj = tmp_path / "proj"
    (proj / ".FABulous").mkdir(parents=True)
    (proj / ".FABulous" / "pips.txt").write_text(PIPS.format(a=8, b=8, c=8))
    (proj / ".FABulous" / "bel.v2.txt").write_text("BelBegin,X1Y1,A,FABULOUS_LC,LA_\n")
    timed = tmp_path / "timed"
    timed.mkdir()
    (timed / "pips.txt").write_text(delays)
    return proj, timed


def test_nextpnr_gets_the_fabrics_bels_and_the_timed_pips(tmp_path):
    proj, timed = _routing_dirs(tmp_path, PIPS.format(a=81, b=3, c=1))
    efpga_gen.timed_root(proj, timed, tmp_path / "root")
    assert (tmp_path / "root/.FABulous/pips.txt").read_text() == PIPS.format(a=81, b=3, c=1)
    assert (tmp_path / "root/.FABulous/bel.v2.txt").read_text() == \
        (proj / ".FABulous/bel.v2.txt").read_text()


@pytest.mark.parametrize("other", [
    PIPS.format(a=81, b=3, c=1).replace("LA_I0,81", "LA_I1,81"),  # another pip
    "".join(PIPS.format(a=81, b=3, c=1).splitlines(True)[:-1]),  # one pip fewer
])
def test_delays_of_another_routing_are_refused(tmp_path, other):
    proj, timed = _routing_dirs(tmp_path, other)
    with pytest.raises(RuntimeError, match="the delays of another fabric's routing"):
        efpga_gen.timed_root(proj, timed, tmp_path / "root")
    assert not (tmp_path / "root").exists()


def test_the_estimate_is_nextpnrs_last_after_routing():
    log = ("Info: Max frequency for clock 'clk': 20.62 MHz (PASS at 12.00 MHz)\n"
           "Info: Max frequency for clock 'clk': 9.87 MHz (FAIL at 12.00 MHz)\n")
    assert efpga_gen.estimate(log) == ("clk", 9.87)
    assert efpga_gen.estimate("Info: no clocks\n") is None


def _stitched(tmp_path, clean=True):
    fabric = _fabric_dir(tmp_path)
    (fabric / "proj" / ".FABulous").mkdir()
    (fabric / "proj" / ".FABulous" / "pips.txt").write_text(PIPS.format(a=8, b=8, c=8))
    (fabric / "proj" / "Fabric").mkdir()
    (fabric / "proj" / "Fabric" / "eFPGA.v").write_text(TOP)
    run = tmp_path / "stitched"
    run.mkdir()
    for view in ("nl/LUT4AB.nl.v", "spef/max/LUT4AB.max.spef"):
        (tmp_path / "views" / view).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "views" / view).write_text(view)
    (tmp_path / "tiles").mkdir()
    (tmp_path / "tiles" / "manifest.json").write_text("{}")
    inputs = {str(path): efpga_gen._sha256(path)
              for path in (fabric / "manifest.json", tmp_path / "tiles" / "manifest.json")}
    (run / "manifest.json").write_text(json.dumps({
        "fabric": {"path": str(fabric), "manifest_sha256": inputs[str(fabric / "manifest.json")]},
        "inputs": inputs,
        "fabric_macro": {"clean": clean}, "geometry": SMALL,
        "tile_macros": {"LUT4AB": str(tmp_path / "views")}}))
    return fabric, run


def _timing_model(monkeypatch, tmp_path, ns):
    """delays() with its flow replaced: the model writes ``ns`` as pips.ns.txt."""
    jobs = []

    def flows(fabric, out, pdk_root, environ):
        out.mkdir()
        return "python", {}, {"HOME": str(out)}, ["rev\n", ""]

    def run(argv, env, log, cwd=None):
        jobs.append(json.loads(argv[-1]))
        (Path(argv[6]) / "pips.ns.txt").write_text(ns)
        (Path(argv[6]) / "clock.json").write_text(json.dumps(CLOCK))

    monkeypatch.setattr(efpga_gen, "_macro_flows", flows)
    monkeypatch.setattr(efpga_gen, "_run", run)
    monkeypatch.setattr(efpga_gen, "_git_state", lambda path: ["rev\n", ""])
    return jobs


def test_the_clock_reaches_each_tile_down_its_chain():
    assert efpga_gen.clock_arrival(TOP, CLOCK) == {
        "X1Y2": 0.0, "X1Y1": 3.1 + 1.7, "X2Y1": 1.7}
    with pytest.raises(RuntimeError, match="X1Y2: no delay to its UserCLKo"):
        efpga_gen.clock_arrival(TOP, {**CLOCK, "S_term_single": {"through": None, "flops": None}})


def test_a_pip_toward_an_earlier_clock_pays_the_difference():
    arrival = {"X1Y1": 8.0, "X1Y2": 3.6, "X2Y1": 8.0}
    pips = ("#Tile-external pips on tile X1Y1:\n"
            "X1Y1,S1BEG0,X1Y2,S1END0,1.5,S1BEG0.S1END0\n"  # down the chain: 4.4 more
            "X1Y2,N1BEG0,X1Y1,N1END0,1.5,N1BEG0.N1END0\n"  # up: as it is
            "X1Y1,E1BEG0,X2Y1,E1END0,1.5,E1BEG0.E1END0\n"  # same clock
            "X1Y1,N1END0,X1Y1,LA_I0,2.0,N1END0.LA_I0\n")  # inside a tile
    assert [line.split(",")[4] for line in efpga_gen.skewed(pips, arrival).splitlines()[1:]] \
        == [repr(1.5 + 4.4), "1.5", "1.5", "2.0"]


def test_the_delays_are_rounded_up_to_nextpnrs_step(monkeypatch, tmp_path):
    _, run = _stitched(tmp_path)
    jobs = _timing_model(monkeypatch, tmp_path, PIPS.format(a=4.001, b=0.05, c=0.001))
    result = efpga_gen.delays(run, tmp_path / "out")
    # nextpnr 0.9 reads a whole number of 0.05 ns: never less than the model's,
    # and X1Y1's clock is 3.1 ns after X2Y1's (TOP), which the pip between them pays
    assert (tmp_path / "out/pips.txt").read_text() == PIPS.format(a=81, b=1, c=63)
    assert json.loads((tmp_path / "out/manifest.json").read_text())["clock_ns"] == {
        "X1Y1": 4.8, "X1Y2": 0.0, "X2Y1": 1.7}
    assert result == {"pips": 3, "min_ns": 0.05, "max_ns": 4.001}  # with the skew
    assert jobs == [{"tiles": ["LUT4AB"], "library": "ss_125C_4v50",
                     "gen": str(efpga_gen.REPO / "util/mosaic_gen"), "latch_map": str(
                         efpga_gen.REPO / "flow/librelane/scripts/gf180_latch_map.v")}]
    # FABulous reads copies of the tile's netlist and slow-corner parasitics
    assert (tmp_path / "out/views/LUT4AB.nl.v").read_text() == "nl/LUT4AB.nl.v"
    assert (tmp_path / "out/views/LUT4AB.spef").read_text() == "spef/max/LUT4AB.max.spef"
    manifest = json.loads((tmp_path / "out/manifest.json").read_text())
    assert manifest["corner"] == "max_ss_125C_4v50"
    assert manifest["macro"]["manifest_sha256"] == efpga_gen._sha256(run / "manifest.json")
    assert manifest["outputs"] == {"pips.txt": efpga_gen._sha256(tmp_path / "out/pips.txt")}


def test_delays_are_made_only_from_a_clean_macro_of_an_unchanged_fabric(monkeypatch, tmp_path):
    _timing_model(monkeypatch, tmp_path, PIPS.format(a=1, b=1, c=1))
    fabric, run = _stitched(tmp_path, clean=False)
    with pytest.raises(RuntimeError, match="not a clean stitched macro"):
        efpga_gen.delays(run, tmp_path / "out")
    for changed in ("fabric/manifest.json", "tiles/manifest.json"):  # re-made since
        fabric, run = _stitched(tmp_path / changed.split("/")[0])
        (tmp_path / changed.split("/")[0] / changed).write_text('{"again": 1}')
        with pytest.raises(RuntimeError, match=f"{changed} changed since it was stitched"):
            efpga_gen.delays(run, tmp_path / "out")


def test_delays_of_another_routing_are_not_written_as_this_fabrics(monkeypatch, tmp_path):
    _, run = _stitched(tmp_path)
    _timing_model(monkeypatch, tmp_path, PIPS.format(a=1, b=1, c=1).replace("LA_I0", "LA_I1"))
    with pytest.raises(RuntimeError, match="not the routing of"):
        efpga_gen.delays(run, tmp_path / "out")


def test_the_delay_driver_parses_and_reads_gf180_through_the_rewrites():
    compile(efpga_gen.DELAYS, "delays", "exec")
    assert "mode=TimingModelMode.PHYSICAL" in efpga_gen.DELAYS
    assert "fabulous_netlist(self.netlist_path" in efpga_gen.DELAYS
    assert "fabulous_sdf(self.sdf_path" in efpga_gen.DELAYS


def test_yosys_latch_names_lose_their_dollar_and_only_they():
    assert efpga_gen.fabulous_netlist("latq_1 \\Q$_DLATCH_P_ (.Q(x$y));") == \
        "latq_1 \\Q__DLATCH_P_ (.Q(x$y));"


MUX4 = """ (CELL
  (CELLTYPE "gf180mcu_fd_sc_mcu7t5v0__mux4_1")
  (INSTANCE m/_0_)
  (DELAY
   (ABSOLUTE
    (IOPATH I0 Z (0.953::0.953) (1.104::1.104))
    (COND I1===1'b1 && I2===1'b1
     (IOPATH I0 Z (0.953::0.953) (1.204::1.204)))
    (IOPATH S0 Z (1.083::1.083) (1.385::1.386))
    (COND I0===1'b1 && S1===1'b1
     (IOPATH S0 Z (1.082::1.083) (1.374::1.375)))
    (IOPATH S0 Z (1.445::1.446) (1.292::1.292))
   )
  )
 )
 (CELL
  (CELLTYPE "gf180mcu_fd_sc_mcu7t5v0__dffq_1")
  (INSTANCE f)
  (DELAY
   (ABSOLUTE
    (IOPATH CLK Q (0.5::0.5) (0.6::0.6))
   )
  )
  (TIMINGCHECK
    (SETUP (posedge D) (posedge CLK) (0.2::0.2))
    (PERIOD CLK (1.0::1.0))
  )
 )
"""


def test_each_pin_pair_keeps_one_arc_at_its_worst_delay():
    # sdf_timing doubles a list at every COND, and FABulous keeps the last
    # arc of a pin pair: one arc each, as slow as the slowest, conditional or not
    assert efpga_gen.fabulous_sdf(MUX4) == """ (CELL
  (CELLTYPE "gf180mcu_fd_sc_mcu7t5v0__mux4_1")
  (INSTANCE m/_0_)
  (DELAY
   (ABSOLUTE
    (IOPATH I0 Z (1.204::1.204) (1.204::1.204))
    (IOPATH S0 Z (1.446::1.446) (1.446::1.446))
   )
  )
 )
 (CELL
  (CELLTYPE "gf180mcu_fd_sc_mcu7t5v0__dffq_1")
  (INSTANCE f)
  (DELAY
   (ABSOLUTE
    (IOPATH CLK Q (0.6::0.6) (0.6::0.6))
   )
  )
  (TIMINGCHECK
    (SETUP (posedge D) (posedge CLK) (0.2::0.2))
  )
 )
"""


def test_a_cond_without_its_arc_is_refused():
    with pytest.raises(RuntimeError, match="a COND without its IOPATH"):
        efpga_gen.fabulous_sdf("    (COND A===1'b1\n    (SETUP D CLK (1::1)))\n")


# The unconfigured fabric (every configuration bit 0): a RegFile or a DSP has a
# path from its inputs to its outputs then, and a loop through it could
# oscillate. zero_config_loops follows each multiplexer's input 0, the last one
# FABulous lists in `<out>_input = {...}`.
FABULOUS_REGFILE = ("    assign AD = ConfigBits[0] ? AD_reg : AD_comb;\n"
                    "    assign BD = ConfigBits[1] ? BD_reg : BD_comb;\n")
FABULOUS_MULADD = "    assign Q = ConfigBits[5] ? ACC : sum;\n"


def _zero_fabric(tmp_path, mux_inputs, bel="RegFile_32x4,A_ADR0,AD0"):
    proj = tmp_path / "proj"
    (proj / "Tile" / "RegFile").mkdir(parents=True)
    (proj / ".FABulous").mkdir()
    (proj / "Tile" / "RegFile" / "RegFile_32x4.v").write_text(FABULOUS_REGFILE)
    (proj / "Tile" / "RegFile" / "MULADD.v").write_text(FABULOUS_MULADD)
    (proj / "fabric.csv").write_text("FabricBegin\nRegFile\nFabricEnd\n")
    (proj / "Tile" / "RegFile" / "RegFile_switch_matrix.v").write_text(
        f"assign A_ADR0_input = {{{mux_inputs}}};\n"
        "cus_mux21 inst_cus_mux21_A_ADR0 (\n"
        "    .A0(A_ADR0_input[0]),\n    .A1(A_ADR0_input[1]),\n    .X(A_ADR0)\n);\n"
        "assign N1BEG0 = AD0;\n")
    sources = [w.strip() for w in mux_inputs.split(",")]
    (proj / ".FABulous" / "pips.txt").write_text(
        "#Tile-internal pips on tile X0Y0:\n"
        "X0Y0,AD0,X0Y0,N1BEG0,8,AD0.N1BEG0\n"
        + "".join(f"X0Y0,{w},X0Y0,A_ADR0,8,{w}.A_ADR0\n" for w in sources)
        + "#Tile-external pips on tile X0Y0:\n"
        "X0Y0,N1BEG0,X0Y0,N1END0,8,N1BEG0.N1END0\n")
    (proj / ".FABulous" / "bel.txt").write_text(f"X0Y0,X0,Y0,A,{bel}\n")
    return proj


def test_a_mux_whose_zero_input_closes_a_loop_through_a_regfile_is_found(tmp_path):
    loops = efpga_gen.zero_config_loops(_zero_fabric(tmp_path, "AD0, N1END0"))
    assert len(loops) == 1
    assert {"X0Y0.A_ADR0", "X0Y0.AD0", "X0Y0.N1BEG0", "X0Y0.N1END0"} == set(loops[0])


def test_the_same_fabric_with_another_zero_input_has_no_loop(tmp_path):
    assert efpga_gen.zero_config_loops(_zero_fabric(tmp_path, "N1END0, W1END0")) == []


def test_a_fabric_of_logic_cells_only_has_no_loop(tmp_path):
    proj = _zero_fabric(tmp_path, "AD0, N1END0", bel="FABULOUS_LC,A_ADR0,AD0")
    assert efpga_gen.zero_config_loops(proj) == []


def test_a_dsp_input_reaches_only_its_own_and_higher_output_bits(tmp_path):
    # Q = A * B + C: bit i of A, B or C changes Q[i] and above, never below.
    proj = _zero_fabric(tmp_path, "AD0, N1END0", bel="MULADD,C18,Q3,Q18")
    pips = proj / ".FABulous" / "pips.txt"  # the RegFile's wires renamed as the DSP's
    pips.write_text(pips.read_text().replace("AD0", "Q3").replace("A_ADR0", "C18"))
    matrix = proj / "Tile" / "RegFile" / "RegFile_switch_matrix.v"
    matrix.write_text(matrix.read_text().replace("AD0", "Q3").replace("A_ADR0", "C18"))
    assert efpga_gen.zero_config_loops(proj) == []                      # Q3 -> ... -> C18 -/-> Q3
    for path in (pips, matrix):
        path.write_text(path.read_text().replace("Q3", "Q18"))
    assert len(efpga_gen.zero_config_loops(proj)) == 1                  # Q18 -> ... -> C18 -> Q18


def test_with_our_output_registers_the_unconfigured_fabric_has_no_loop(tmp_path):
    proj = _zero_fabric(tmp_path, "AD0, N1END0")
    efpga_gen.register_by_default(proj)
    assert efpga_gen.zero_config_loops(proj) == []


def test_our_tiles_take_their_outputs_from_the_registers_at_zero(tmp_path):
    proj = _zero_fabric(tmp_path, "AD0, N1END0")
    efpga_gen.register_by_default(proj)
    efpga_gen.register_by_default(proj)  # a second time changes nothing
    assert (proj / "Tile" / "RegFile" / "RegFile_32x4.v").read_text() == (
        "    assign AD = ConfigBits[0] ? AD_comb : AD_reg;\n"
        "    assign BD = ConfigBits[1] ? BD_comb : BD_reg;\n")
    assert (proj / "Tile" / "RegFile" / "MULADD.v").read_text() == \
        "    assign Q = ConfigBits[5] ? sum : ACC;\n"
    (proj / "Tile" / "RegFile" / "MULADD.v").write_text("assign Q = sum;\n")
    with pytest.raises(RuntimeError, match="not the FABulous 2.2.0 code"):
        efpga_gen.register_by_default(proj)


def test_a_fabric_whose_unconfigured_state_loops_is_refused(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _fake_tools(bin_dir)
    (bin_dir / "FABulous").write_text(FAKE_FABULOUS)
    environ = {**HOSTILE, "RECORD": str(tmp_path / "record"),
               "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    monkeypatch.setattr(efpga_gen, "zero_config_loops",
                        lambda proj: [["X3Y4.BD0", "X3Y4.N1BEG2", "X3Y4.B_ADR0"]])
    with pytest.raises(RuntimeError, match="unconfigured fabric loops: X3Y4.BD0 -> X3Y4.N1BEG2"):
        efpga_gen.generate(REPO_ROOT / "configs/efpga/small.csv", tmp_path / "out", environ=environ)
