# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
"""soc.efpga as a list: several fabrics in one SoC
(docs/design-notes/efpga_multi_fabric_design.md).

Checked here without FABulous: the list is validated and numbered, the
fabrics' RTL is merged, the templates, the headers and the flash packer give
each fabric its own registers, window, interrupt, TDU slot and pads. The SoC
running two fabrics at once is the sweep step `efpga_multi`.
"""

import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "util" / "mosaic_gen"))
sys.path.insert(0, str(REPO))

import efpga_fabric  # noqa: E402
from core_registry import validate_soc_config  # noqa: E402
from mosaic_config import load_mosaic_yaml, mosaic_to_xheep_kwargs  # noqa: E402

DEMO = REPO / "configs" / "mosaic_efpga_demo.yaml"
TWO = [{"preset": "small"}, {"luts": 96, "dsps": 4, "regfiles": 4}]


def _demo(efpga):
    cfg = yaml.safe_load(DEMO.read_text())
    cfg["soc"]["efpga"] = efpga
    return cfg


def _write(tmp_path, cfg, name="soc.yaml"):
    path = tmp_path / name
    path.write_text(yaml.safe_dump(cfg))
    return path


# ── the key ──────────────────────────────────────────────────────────


def test_fabrics_reads_a_mapping_as_a_list_of_one():
    assert efpga_fabric.fabrics(None) == []
    assert efpga_fabric.fabrics({"preset": "small"}) == [{"preset": "small"}]
    assert efpga_fabric.fabrics(TWO) == TWO


def test_a_list_of_two_validates():
    assert validate_soc_config(_demo(TWO)) == []


def test_a_list_of_one_is_the_mapping(tmp_path):
    one = mosaic_to_xheep_kwargs(load_mosaic_yaml(_write(tmp_path, _demo([{"preset": "small"}]))))
    mapping = mosaic_to_xheep_kwargs(load_mosaic_yaml(_write(tmp_path, _demo({"preset": "small"}), "m.yaml")))
    assert one["xheep"].get_extension("efpga") == mapping["xheep"].get_extension("efpga")
    assert one["xheep"].get_extension("efpgas") == mapping["xheep"].get_extension("efpgas")


def _harts(cfg, harts):
    cfg["soc"]["cores"][2]["count"] = harts - 2
    return cfg


@pytest.mark.parametrize("cfg, error", [
    (_demo([]), "soc.efpga: a list of at least one fabric"),
    (_demo([{"preset": "small"}, {"preset": "small", "luts": 8}]),
     "soc.efpga[1]: give preset or the counts, not both"),
    (_demo([{"preset": "small"}, {"luts": 96, "brams": 1}]), "soc.efpga[1].brams: unknown key"),
    (_harts(_demo(TWO), 15),
     "soc.efpga: 2 fabrics take the TDU's last 2 worker slots: at most 14 harts with "
     "scheduler.tdu, configuration has 15"),
    (_demo([{"preset": "medium"}] * 5), "soc.efpga: the fabrics have 80 pads, the SoC 32"),
    (_demo([{"preset": "small"}] * 13), "soc.efpga: 13 fabrics, at most 12"),
])
def test_refusals_name_the_entry(cfg, error):
    assert error in validate_soc_config(cfg)


def test_one_fabric_keeps_its_messages():
    assert "soc.efpga: give preset or the counts, not both" in validate_soc_config(
        _demo({"preset": "small", "luts": 8}))
    errors = validate_soc_config(_harts(_demo({"preset": "small"}), 16))
    assert any("soc.efpga takes the TDU's last worker slot: at most 15 harts" in e for e in errors)


def test_the_extension_numbers_the_fabrics(tmp_path):
    kwargs = mosaic_to_xheep_kwargs(load_mosaic_yaml(_write(tmp_path, _demo(TWO))))
    efpgas = kwargs["xheep"].get_extension("efpgas")
    assert [f["name"] for f in efpgas] == ["efpga", "efpga1"]
    assert [f["index"] for f in efpgas] == [0, 1]
    assert [f["first_pad"] for f in efpgas] == [0, 8]
    assert [f["pads"] for f in efpgas] == [8, 8]
    assert [f["window_base"] for f in efpgas] == [0x5000_0000, 0x5000_1000]
    assert kwargs["xheep"].get_extension("efpga") == efpgas[0]
    assert load_mosaic_yaml(_write(tmp_path, _demo(TWO))).efpga == TWO[0]


def test_the_physical_flow_refuses_several_fabrics(tmp_path):
    from harness.skills.flow_preflight import Preflight, check_soc_has_efpga
    rep = Preflight(stage="efpga")
    check_soc_has_efpga(_write(tmp_path, _demo(TWO)), rep)
    assert "soc.yaml has 2 eFPGA fabrics; the physical flow takes one" in rep.blocking


# ── generation: the fabrics' RTL merged into generated/efpga ─────────

import efpga_gen  # noqa: E402

CORE = "module eFPGA (input a);\n  LUT4AB t ();\nendmodule\n"


def _fabric(root, k, tile="module LUT4AB ();\nendmodule\n", core=CORE):
    """A fabric directory as efpga_gen writes one, without FABulous."""
    d = root / f"efpga_{k}"
    (d / "proj" / "Tile" / "LUT4AB").mkdir(parents=True)
    (d / "proj" / "Fabric").mkdir(parents=True)
    (d / "proj" / "Tile" / "LUT4AB" / "LUT4AB.v").write_text(tile)
    (d / "proj" / "Fabric" / "eFPGA.v").write_text(core)
    (d / "fabric.f").write_text(f"{d}/proj/Tile/LUT4AB/LUT4AB.v\n{d}/proj/Fabric/eFPGA.v\n")
    (d / "efpga_inst.vh").write_text("eFPGA eFPGA_inst (\n    .a(a)\n);\n")
    return d


def _soc_f(out):
    return (out / "soc.f").read_text().split()


def test_merge_renames_each_core(tmp_path):
    dirs = [_fabric(tmp_path, 0), _fabric(tmp_path, 1)]
    efpga_gen.merge_fabrics(dirs, tmp_path / "efpga")
    files = _soc_f(tmp_path / "efpga")
    assert str(dirs[1] / "eFPGA_1.v") in files and str(dirs[0] / "eFPGA_0.v") in files
    assert not any(f.endswith("/eFPGA.v") for f in files)
    assert (dirs[1] / "eFPGA_1.v").read_text().startswith("module eFPGA_1 (input a);")
    assert (dirs[0] / "proj" / "Fabric" / "eFPGA.v").read_text() == CORE  # FABulous's left as it is
    assert files[-1] == str(REPO / "hw" / "efpga" / "mosaic_efpga.sv")


def test_merge_lists_a_shared_tile_once(tmp_path):
    dirs = [_fabric(tmp_path, 0), _fabric(tmp_path, 1)]
    efpga_gen.merge_fabrics(dirs, tmp_path / "efpga")
    tiles = [f for f in _soc_f(tmp_path / "efpga") if f.endswith("LUT4AB.v")]
    assert tiles == [str(dirs[0] / "proj" / "Tile" / "LUT4AB" / "LUT4AB.v")]


def test_merge_refuses_a_shared_name_with_other_text(tmp_path):
    dirs = [_fabric(tmp_path, 0), _fabric(tmp_path, 1, tile="module LUT4AB (input x);\nendmodule\n")]
    with pytest.raises(RuntimeError, match=r"LUT4AB.*efpga_0.*efpga_1"):
        efpga_gen.merge_fabrics(dirs, tmp_path / "efpga")


def test_merge_of_two_identical_fabrics(tmp_path):
    dirs = [_fabric(tmp_path, 0), _fabric(tmp_path, 1)]
    efpga_gen.merge_fabrics(dirs, tmp_path / "efpga")
    files = _soc_f(tmp_path / "efpga")
    assert sum(f.endswith("LUT4AB.v") for f in files) == 1
    assert [Path(f).name for f in files if "eFPGA_" in f] == ["eFPGA_0.v", "eFPGA_1.v"]


def test_the_instance_file_picks_the_core_by_fabric(tmp_path):
    dirs = [_fabric(tmp_path, 0), _fabric(tmp_path, 1)]
    efpga_gen.merge_fabrics(dirs, tmp_path / "efpga")
    inst = (tmp_path / "efpga" / "efpga_inst.vh").read_text()
    assert "if (FABRIC == 0) begin : g_fabric0\neFPGA_0 eFPGA_inst (" in inst
    assert "if (FABRIC == 1) begin : g_fabric1\neFPGA_1 eFPGA_inst (" in inst
    assert "eFPGA eFPGA_inst" not in inst


def test_two_custom_fabrics_keep_their_csv(tmp_path):
    a, b = {"luts": 64}, {"luts": 96, "dsps": 4, "regfiles": 4}
    assert efpga_gen.fabric_csv(a, tmp_path / "efpga_0") == tmp_path / "efpga_0_custom.csv"
    assert efpga_gen.fabric_csv(b, tmp_path / "efpga_1") == tmp_path / "efpga_1_custom.csv"
    assert (tmp_path / "efpga_0_custom.csv").read_text() != (tmp_path / "efpga_1_custom.csv").read_text()
    assert efpga_gen.fabric_csv(a, tmp_path / "efpga") == tmp_path / "efpga_custom.csv"


# ── the SoC: each fabric its window, registers, interrupt, TDU slot, pads ──

from mako.template import Template  # noqa: E402

PKG = "hw/mosaic_soc/include/mosaic_soc_pkg.sv.tpl"
BUS = "hw/mosaic_soc/system_bus.sv.tpl"
XBAR = "hw/mosaic_soc/system_xbar.sv.tpl"
TOP = "hw/mosaic_soc/mosaic_soc.sv.tpl"
AO = "hw/mosaic_soc/ao_peripheral_subsystem.sv.tpl"
PERIPH = "hw/mosaic_soc/peripheral_subsystem.sv.tpl"
# What mcu_gen adds from each fabric's manifest.json.
GEOMETRY = [{"rows": 4, "cols": 4, "frame_bits_per_row": 32, "max_frames_per_col": 20},
            {"rows": 4, "cols": 8, "frame_bits_per_row": 32, "max_frames_per_col": 20}]


def _render(path, kwargs):
    return Template(filename=str(REPO / path), strict_undefined=True).render_unicode(**kwargs)


def _soc(tmp_path, efpga=TWO, bus=None):
    cfg = _demo(efpga)
    if bus:
        cfg["soc"]["bus"] = bus
        if bus == "floonoc":
            cfg["soc"].update(yaml.safe_load((REPO / "configs" / "mosaic_efpga_demo_floonoc.yaml")
                                             .read_text())["soc"].get("bus_opts") and
                              {"bus_opts": yaml.safe_load((REPO / "configs" / "mosaic_efpga_demo_floonoc.yaml")
                                                          .read_text())["soc"]["bus_opts"]} or {})
    kwargs = mosaic_to_xheep_kwargs(load_mosaic_yaml(_write(tmp_path, cfg, f"soc_{bus}.yaml")))
    xheep = kwargs["xheep"]
    efpgas = [{**f, **g} for f, g in zip(xheep.get_extension("efpgas"), GEOMETRY)]
    xheep.add_extension("efpgas", efpgas)
    xheep.add_extension("efpga", efpgas[0])
    return kwargs


def _instance(top, name):
    m = re.search(rf"mosaic_efpga #\(((?:(?!mosaic_efpga #).)*?)\) {name} \((.*?)\n  \);", top, re.S)
    assert m, f"no instance {name}"
    return m.group(1), m.group(2)


import re  # noqa: E402


def test_two_windows_two_slaves(tmp_path):
    kwargs = _soc(tmp_path)
    banks = kwargs["xheep"].memory_ss().ram_numbanks()
    package = _render(PKG, kwargs)
    assert f"SYSTEM_XBAR_NSLAVE = {banks + 7};" in package
    assert f"EFPGA1_WIN_IDX = 32'd{banks + 6};" in package
    assert "EFPGA1_WIN_START_ADDRESS = 32'h50001000;" in package
    assert ("'{ idx: EFPGA_WIN_IDX, start_addr: EFPGA_WIN_START_ADDRESS, end_addr: EFPGA_WIN_END_ADDRESS },\n"
            "      '{ idx: EFPGA1_WIN_IDX, start_addr: EFPGA1_WIN_START_ADDRESS, end_addr: EFPGA1_WIN_END_ADDRESS }\n"
            "  };") in package
    bus = _render(BUS, kwargs)
    assert "assign efpga1_slave_req_o = int_slave_req[mosaic_soc_pkg::EFPGA1_WIN_IDX];" in bus
    assert "assign int_slave_resp[mosaic_soc_pkg::EFPGA1_WIN_IDX] = efpga1_slave_resp_i;" in bus
    top = _render(TOP, kwargs)
    assert ".efpga1_slave_req_o(efpga1_win_req)" in top
    for kind in ("log", "floonoc"):
        kwargs = _soc(tmp_path, bus=kind)
        package, xbar = _render(PKG, kwargs), _render(XBAR, kwargs)
        assert "NONMEM_TIER_NSLAVE = 7;" in package and "NONMEM_EFPGA1_WIN_IDX = 32'd6;" in package
        assert "'{ idx: NONMEM_EFPGA1_WIN_IDX, start_addr: EFPGA1_WIN_START_ADDRESS" in package
        assert "slave_req_o[EFPGA1_WIN_IDX]" in xbar, kind


def test_two_wrappers(tmp_path):
    top = _render(TOP, _soc(tmp_path))
    params0, ports0 = _instance(top, "mosaic_efpga_i")
    params1, ports1 = _instance(top, "mosaic_efpga1_i")
    assert re.findall(r"\.(\w+)\((\d+)\)", params0) == [
        ("ROWS", "4"), ("COLS", "4"), ("FBPR", "32"), ("MFPC", "20"), ("FABRIC", "0")]
    assert re.findall(r"\.(\w+)\((\d+)\)", params1) == [
        ("ROWS", "4"), ("COLS", "8"), ("FBPR", "32"), ("MFPC", "20"), ("FABRIC", "1")]
    assert ".pad_in_i({efpga_pad_7_i, efpga_pad_6_i," in ports0 and "efpga_pad_0_i})" in ports0
    assert ".pad_in_i({efpga_pad_15_i, efpga_pad_14_i," in ports1 and "efpga_pad_8_i})" in ports1
    for port in (".reg_req_i(efpga1_reg_req)", ".obi_req_i(efpga1_win_req)", ".irq_o(efpga1_intr)",
                 ".task_pop_o(efpga1_task_pop)", ".task_wake_i(efpga1_task_wake)"):
        assert port in ports1


def test_the_register_port_is_split_by_fabric(tmp_path):
    kwargs = _soc(tmp_path)
    ao, top = _render(AO, kwargs), _render(TOP, kwargs)
    assert ao.count("output reg_req_t efpga_req_o,") == 1 and "efpga1_req_o" not in ao
    assert ".efpga_req_o(efpga_ao_req)" in top and ".efpga_rsp_i(efpga_ao_rsp)" in top
    assert "efpga_reg_req.valid = efpga_ao_req.valid && efpga_ao_req.addr[15:12] == 4'd0;" in top
    assert "efpga1_reg_req.valid = efpga_ao_req.valid && efpga_ao_req.addr[15:12] == 4'd1;" in top
    assert "4'd1: efpga_ao_rsp = efpga1_reg_rsp;" in top
    assert "default: efpga_ao_rsp = '{rdata: '0, error: 1'b0, ready: 1'b1};" in top


def test_two_interrupts(tmp_path):
    kwargs = _soc(tmp_path)
    periph, top = _render(PERIPH, kwargs), _render(TOP, kwargs)
    assert "assign intr_vector[52] = efpga_intr_i;" in periph
    assert "assign intr_vector[53] = efpga1_intr_i;" in periph
    assert ".efpga1_intr_i(efpga1_intr)" in top
    one = mosaic_to_xheep_kwargs(load_mosaic_yaml(DEMO))
    assert kwargs["interrupts"]["efpga1_intr"] == 53
    assert kwargs["plic_used_n_interrupts"] == one["plic_used_n_interrupts"] + 1
    assert "EXT_INTR_10" not in kwargs["interrupts"] and "EXT_INTR_10" in one["interrupts"]


def test_two_tdu_slots(tmp_path):
    kwargs = _soc(tmp_path)
    package, ao, top = _render(PKG, kwargs), _render(AO, kwargs), _render(TOP, kwargs)
    assert "TDU_SLOTS = NUM_HARTS + 2;" in package and "EFPGA1_TDU_SLOT = NUM_HARTS + 1;" in package
    assert ".NUM_HW_POP(2)" in ao
    assert "input  logic [1:0]       tdu_hw_pop_req_i," in ao
    assert "assign tdu_slot_sleep = {efpga1_task_sleep, efpga_task_sleep, core_sleep};" in top
    assert "assign efpga1_task_wake = tdu_slot_wake[mosaic_soc_pkg::EFPGA1_TDU_SLOT];" in top
    assert ".tdu_hw_pop_req_i({efpga1_task_pop, efpga_task_pop})" in top
    assert ".tdu_hw_pop_data_o({efpga1_task_pop_data, efpga_task_pop_data})" in top


def test_one_fabric_renders_as_today():
    """The demo's templates, rendered now, are the files of the Task 0
    bundle (build/multi_baseline, made before any change)."""
    base = REPO / "build" / "mosaic" / "mosaic_efpga_demo-c0d685de7412" / "generated" / "hw" / "mosaic_soc"
    if not base.is_dir():
        pytest.skip("the baseline bundle of configs/mosaic_efpga_demo.yaml is not here")
    kwargs = mosaic_to_xheep_kwargs(load_mosaic_yaml(DEMO))
    xheep = kwargs["xheep"]
    efpga = {**xheep.get_extension("efpga"), **GEOMETRY[0]}
    xheep.add_extension("efpga", efpga)
    xheep.add_extension("efpgas", [efpga])
    for tpl, out in ((PKG, "include/mosaic_soc_pkg.sv"), (BUS, "system_bus.sv"), (XBAR, "system_xbar.sv"),
                     (TOP, "mosaic_soc.sv"), (AO, "ao_peripheral_subsystem.sv"),
                     (PERIPH, "peripheral_subsystem.sv")):
        rendered = re.sub(r"[ \t]+$", "", _render(tpl, kwargs), flags=re.M)  # as mcu_gen writes it
        assert rendered == (base / out).read_text(), tpl


# ── firmware: the header and the flash image of several fabrics ──────

import json  # noqa: E402
import struct  # noqa: E402

import pack_flash  # noqa: E402
import software_gen  # noqa: E402


def test_the_header_numbers_the_fabrics(tmp_path):
    header = software_gen._memory_map_header(load_mosaic_yaml(_write(tmp_path, _demo(TWO))), 0x3000, 0x200)
    for line in ("#define MOSAIC_EFPGA_BASE 0x200C0000u", "#define MOSAIC_EFPGA_COUNT 2u",
                 "#define MOSAIC_EFPGA_STRIDE 0x00001000u", "#define MOSAIC_EFPGA_FIRST_PADS {0u, 8u}",
                 "#define MOSAIC_EFPGA_PAD_COUNTS {8u, 8u}", "#define MOSAIC_EFPGA_PLIC_SOURCE 52u",
                 "#define MOSAIC_EFPGA_TDU_SLOT 3u"):
        assert line + "\n" in header
    one = software_gen._memory_map_header(load_mosaic_yaml(DEMO), 0x3000, 0x200)
    assert "MOSAIC_EFPGA_COUNT" not in one  # efpga.h: 1 fabric when unset


def test_the_boot_manifest_counts_the_fabrics(tmp_path):
    artifacts = software_gen.generate_software_artifacts(
        load_mosaic_yaml(_write(tmp_path, _demo(TWO))), tmp_path / "sw")
    efpga = json.loads(artifacts.boot_manifest.read_text())["efpga"]
    assert (efpga["count"], efpga["stride"], efpga["registers"]) == (2, "0x00001000", "0x200C0000")
    one = software_gen.generate_software_artifacts(load_mosaic_yaml(DEMO), tmp_path / "one")
    assert "count" not in json.loads(one.boot_manifest.read_text())["efpga"]


def test_the_tdu_driver_takes_a_task_for_each_fabric(tmp_path):
    # tdu_task_push refuses a core_hint past the last slot: fabric 1's was.
    import shutil, subprocess
    cc = shutil.which("cc")
    if cc is None:
        pytest.skip("host C compiler unavailable")
    for name, efpga in (("two", TWO), ("one", None)):
        cfg = load_mosaic_yaml(_write(tmp_path, _demo(efpga), f"{name}.yaml")) if efpga else load_mosaic_yaml(DEMO)
        include = software_gen.generate_software_artifacts(cfg, tmp_path / name).memory_map_header.parent
        source = tmp_path / f"{name}.c"
        fabrics = 2 if efpga else 1
        source.write_text(f'#include "tdu.c"\n_Static_assert(TDU_SLOTS == MOSAIC_EFPGA_TDU_SLOT + {fabrics}u, "slots");\n')
        subprocess.run([cc, "-std=c11", "-fsyntax-only", "-DMOSAIC_USE_BUILD_GENERATED_HEADERS",
                        f"-I{REPO}/sw/firmware/common", f"-I{REPO}/sw/device/lib/base", f"-I{include}", str(source)],
                       check=True)


def _images(tmp_path, manifest):
    images = {}
    for image in json.loads(manifest.read_text())["images"]:
        path = tmp_path / f"image_{image['image_id']}.bin"
        path.write_bytes(bytes([image["image_id"]]) * 8)
        images[int(image["image_id"])] = path
    return images


def _streams(tmp_path, name, word):
    stream, unload = tmp_path / f"{name}.hex", tmp_path / f"{name}.unload.hex"
    stream.write_text(f"{word:08x}\n{word + 1:08x}\n")
    unload.write_text(f"{word + 2:08x}\n")
    return stream, unload


def _entries(flash):
    count = struct.unpack_from("<8I", flash)[3]
    return [struct.unpack_from("<5I", flash, 32 + 20 * i) for i in range(count)]


def test_pack_two_fabrics(tmp_path):
    artifacts = software_gen.generate_software_artifacts(
        load_mosaic_yaml(_write(tmp_path, _demo(TWO))), tmp_path / "sw")
    a, b = _streams(tmp_path, "a", 0x100), _streams(tmp_path, "b", 0x200)
    out = tmp_path / "flash.bin"
    deployment = pack_flash.pack(artifacts.boot_manifest, _images(tmp_path, artifacts.boot_manifest), out,
                                 efpgas=[(0, *a, None), (1, *b, None)])
    efpga = [(kind, dest) for kind, dest, *_ in _entries(out.read_bytes()) if kind != pack_flash.KIND_COPY]
    assert efpga == [(2, 0x200C0000), (1, 0x200C0000), (2, 0x200C1000), (1, 0x200C1000)]
    assert [f["fabric"] for f in deployment["efpga_fabrics"]] == [0, 1]
    assert deployment["efpga_bitstream"]["source"] == "a.hex"


def test_pack_refuses_a_fabric_it_lacks(tmp_path):
    artifacts = software_gen.generate_software_artifacts(
        load_mosaic_yaml(_write(tmp_path, _demo(TWO))), tmp_path / "sw")
    a = _streams(tmp_path, "a", 0x100)
    with pytest.raises(pack_flash.PackError, match="fabric 2: the design has 2 eFPGA fabrics"):
        pack_flash.pack(artifacts.boot_manifest, _images(tmp_path, artifacts.boot_manifest),
                        tmp_path / "flash.bin", efpgas=[(2, *a, None)])
    with pytest.raises(pack_flash.PackError, match="fabric 1 twice"):
        pack_flash.pack(artifacts.boot_manifest, _images(tmp_path, artifacts.boot_manifest),
                        tmp_path / "flash.bin", efpgas=[(1, *a, None), (1, *a, None)])
    with pytest.raises(pack_flash.PackError, match="--efpga-div is for one fabric"):
        pack_flash.pack(artifacts.boot_manifest, _images(tmp_path, artifacts.boot_manifest),
                        tmp_path / "flash.bin", efpgas=[(0, *a, 2), (1, *a, None)])


def test_the_cli_numbers_the_streams_in_order(tmp_path):
    artifacts = software_gen.generate_software_artifacts(
        load_mosaic_yaml(_write(tmp_path, _demo(TWO))), tmp_path / "sw")
    b = _streams(tmp_path, "b", 0x200)
    images = _images(tmp_path, artifacts.boot_manifest)
    out = tmp_path / "flash.bin"
    assert pack_flash.main(["--manifest", str(artifacts.boot_manifest), "--output", str(out),
                            *[f"--image={k}={p}" for k, p in images.items()],
                            "--efpga", "-", "--efpga-unload", "-",
                            "--efpga", str(b[0]), "--efpga-unload", str(b[1])]) == 0
    efpga = [(kind, dest) for kind, dest, *_ in _entries(out.read_bytes()) if kind != pack_flash.KIND_COPY]
    assert efpga == [(2, 0x200C1000), (1, 0x200C1000)]


def test_the_old_arguments_are_fabric_0(tmp_path):
    artifacts = software_gen.generate_software_artifacts(load_mosaic_yaml(DEMO), tmp_path / "sw")
    a = _streams(tmp_path, "a", 0x100)
    images = _images(tmp_path, artifacts.boot_manifest)
    old, new = tmp_path / "old.bin", tmp_path / "new.bin"
    pack_flash.pack(artifacts.boot_manifest, images, old, *a, 3)
    pack_flash.pack(artifacts.boot_manifest, images, new, efpgas=[(0, *a, 3)])
    assert old.read_bytes() == new.read_bytes()
