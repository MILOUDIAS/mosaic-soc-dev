# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
"""`mosaic efpga`: what each option becomes, what is refused before a run, and
the checks of preflight's `efpga` stage, each bought with a run that found the
same thing out late (2026-11-23..26)."""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest
import yaml

import harness.skills.flow_runner as fr
from harness.core import REPO_ROOT, SkillResult
from harness.skills import efpga
from util.mosaic_gen.efpga_fabric import custom_fabric
from harness.skills.flow_preflight import (
    MACRO_GATE, NEEDS_MEM_GB, Preflight, check_efpga_macro,
    check_layout_holds_macro, check_memory, macro_views, preflight)

SHELL_REGS = str(REPO_ROOT / "tb/efpga/shell_regs.v")
SHELL_TEST = str(REPO_ROOT / "tb/efpga/shell_regs_test.c")
DEMO = str(REPO_ROOT / "configs/mosaic_efpga_demo.yaml")
BLOCK_A = str(REPO_ROOT / "configs/mosaic_block_efpga.yaml")
SLOT = str(REPO_ROOT / "flow/librelane/slots/slot_1x1_efpga.yaml")


class _Runner:
    """Records the flow it is asked for instead of running it."""

    def __init__(self):
        self.calls = []

    def run(self, flow, **kwargs):
        self.calls.append((flow, kwargs))
        return SkillResult(ok=True, skill="flow-runner", summary="recorded",
                           details={})


def _macro(tmp_path, gate=None, clean=True, name="macro", nl="n1", preset="small"):
    d = tmp_path / name
    d.mkdir()
    views = "macro/fabric/final_views/"
    (d / "manifest.json").write_text(json.dumps(
        {"fabric": {"path": str(REPO_ROOT / "build/efpga" / preset)},
         "fabric_macro": {"clean": clean,
                          "gate": {k: 0 for k in MACRO_GATE} if gate is None else gate},
         "outputs": {views + "def/eFPGA.def": "d", views + "lef/eFPGA.lef": "l",
                     views + "nl/eFPGA.nl.v": nl,
                     views + "gds/eFPGA.gds": f"dates-{name}"}}))
    return d


# ── check ────────────────────────────────────────────────────────────
def test_check_passes_the_designs_and_the_fabric(monkeypatch, tmp_path):
    monkeypatch.chdir(REPO_ROOT)
    r = _Runner()
    assert efpga.check_designs(["tb/efpga/shell_regs.v", "tb/efpga/task_count.v"],
                               preset="medium", runner=r).ok
    (flow, kw), = r.calls
    assert flow == "efpga-diff"
    assert kw["extra_args"] == [SHELL_REGS, str(REPO_ROOT / "tb/efpga/task_count.v")]
    assert kw["env"] == {"EFPGA_PRESET": "medium"}


def test_prove_passes_the_designs_and_the_fabric(monkeypatch):
    monkeypatch.chdir(REPO_ROOT)
    r = _Runner()
    assert efpga.prove_designs(["tb/efpga/shell_regs.v"], preset="medium", runner=r).ok
    (flow, kw), = r.calls
    assert flow == "efpga-equiv"
    assert kw["extra_args"] == [SHELL_REGS] and kw["env"] == {"EFPGA_PRESET": "medium"}


def test_check_on_a_macro_runs_its_netlist(monkeypatch, tmp_path):
    monkeypatch.setattr(efpga, "check_pdk", lambda root, rep: None)
    macro = _macro(tmp_path)
    r = _Runner()
    assert efpga.check_designs([SHELL_REGS], macro=str(macro), runner=r).ok
    assert r.calls[0][1]["env"] == {"EFPGA_PRESET": "small", "EFPGA_NETLIST": str(macro)}


@pytest.mark.parametrize("job", ["check_designs", "prove_designs"])
@pytest.mark.parametrize("designs,kwargs,expect", [
    (["no/such.v"], {}, f"no design at {REPO_ROOT}/no/such.v"),
    ([SHELL_REGS], {"preset": "huge"}, "no preset huge"),
])
def test_what_check_and_prove_refuse_before_running(job, designs, kwargs, expect):
    r = _Runner()
    result = getattr(efpga, job)(designs, runner=r, **kwargs)
    assert not result.ok and not r.calls
    assert any(expect in e for e in result.errors), result.errors


def test_check_refuses_a_macro_of_another_preset(monkeypatch, tmp_path):
    monkeypatch.setattr(efpga, "check_pdk", lambda root, rep: None)
    r = _Runner()
    result = efpga.check_designs([SHELL_REGS], preset="medium", macro=str(_macro(tmp_path)),
                                 runner=r)
    assert not result.ok and not r.calls
    assert any("fabric of small: give --preset small" in e for e in result.errors)


def test_check_on_a_medium_macro_runs_its_netlist(monkeypatch, tmp_path):
    monkeypatch.setattr(efpga, "check_pdk", lambda root, rep: None)
    macro = _macro(tmp_path, preset="medium")
    r = _Runner()
    assert not efpga.check_designs([SHELL_REGS], macro=str(macro), runner=r).ok
    assert efpga.check_designs([SHELL_REGS], preset="medium", macro=str(macro), runner=r).ok
    assert r.calls[0][1]["env"] == {"EFPGA_PRESET": "medium", "EFPGA_NETLIST": str(macro)}


# ── macro ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("preset", ["small", "medium"])
def test_macro_passes_its_preset(monkeypatch, preset):
    monkeypatch.setattr(efpga, "check_pdk", lambda root, rep: None)
    r = _Runner()
    assert efpga.build_macro(preset=preset, runner=r).ok
    (flow, kw), = r.calls
    assert flow == "efpga-macro" and kw["env"] == {"EFPGA_PRESET": preset}


def test_macro_refuses_an_unknown_preset():
    r = _Runner()
    result = efpga.build_macro(preset="huge", runner=r)
    assert not result.ok and not r.calls
    assert any("no preset huge" in e for e in result.errors)


def test_macro_path_is_what_run_netlist_writes():
    assert efpga.macro_path("small") == "build/efpga_netlist/fabric"
    assert efpga.macro_path("medium") == "build/efpga_netlist/fabric_medium"
    script = (REPO_ROOT / "tb/efpga/run_netlist.sh").read_text()
    assert 'FABRIC_RUN="$RUN/fabric$SUFFIX"' in script and 'SUFFIX="_$PRESET"' in script


def test_check_refuses_a_macro_failing_a_gate(tmp_path):
    r = _Runner()
    macro = _macro(tmp_path, gate={k: 1 for k in MACRO_GATE})
    assert not efpga.check_designs([SHELL_REGS], macro=str(macro), runner=r).ok
    assert not r.calls


# ── run ──────────────────────────────────────────────────────────────
def test_a_soc_with_sram_runs_the_production_firmware():
    r = _Runner()
    assert efpga.run_design(SHELL_REGS, config=DEMO, test=SHELL_TEST,
                            div=3, runner=r).ok
    (flow, kw), = r.calls
    assert flow == "tb-soc-fw"
    assert kw["config"] == DEMO
    assert kw["env"] == {"EFPGA_DESIGN": SHELL_REGS, "EFPGA_TEST": SHELL_TEST,
                         "EFPGA_DIV": "3"}


def test_more_designs_go_to_the_check_and_are_never_timed(tmp_path):
    """--more is EFPGA_MORE of run_fw.sh: the check loads them, nothing times them."""
    alu, swap = (str(REPO_ROOT / f"tb/efpga/{n}") for n in ("alu_regs.v", "swap_test.c"))
    r = _Runner()
    assert efpga.run_design(SHELL_REGS, config=DEMO, test=swap, more=[alu], runner=r).ok
    assert r.calls[0][1]["env"] == {"EFPGA_DESIGN": SHELL_REGS, "EFPGA_TEST": swap,
                                    "EFPGA_MORE": alu}
    for kw, why in (({}, "give --test"),
                    ({"test": swap, "macro": str(_macro(tmp_path))}, "not timed"),
                    ({"test": swap, "more": [str(tmp_path / "none.v")]}, "none.v")):
        r = _Runner()
        result = efpga.run_design(SHELL_REGS, config=DEMO, **{"more": [alu], **kw}, runner=r)
        assert not result.ok and any(why in e for e in result.errors), (kw, result.errors)
        assert not r.calls


def test_delays_go_to_the_compile(tmp_path):
    """--delays is EFPGA_DELAYS of tools.sh: nextpnr places by them, the STA still decides."""
    (tmp_path / "pips.txt").write_text("")
    r = _Runner()
    assert efpga.run_design(SHELL_REGS, config=DEMO, delays=str(tmp_path), runner=r).ok
    assert r.calls[0][1]["env"] == {"EFPGA_DESIGN": SHELL_REGS, "EFPGA_DELAYS": str(tmp_path)}
    script = (REPO_ROOT / "tb/tools.sh").read_text()
    assert '[ -z "${EFPGA_DELAYS:-}" ] || gen+=(--timed "$EFPGA_DELAYS")' in script


def test_a_soc_without_sram_runs_the_generic_bench():
    """Block A has sram_kb 0: run_fw.sh cannot run there (run_generic.sh's
    header), and the sweep runs it with run_generic.sh (efpga_blocka)."""
    r = _Runner()
    assert efpga.run_design(SHELL_REGS, config=BLOCK_A, runner=r).ok
    assert r.calls[0][0] == "tb-soc-generic"


def test_paths_are_made_absolute_for_the_scripts(monkeypatch, tmp_path):
    """The flows run from the repository; `./mosaic` is called from anywhere."""
    monkeypatch.chdir(REPO_ROOT)
    r = _Runner()
    efpga.run_design("tb/efpga/shell_regs.v", config="configs/mosaic_efpga_demo.yaml",
                     runner=r)
    env = r.calls[0][1]["env"]
    assert env["EFPGA_DESIGN"] == SHELL_REGS
    assert r.calls[0][1]["config"] == DEMO


@pytest.mark.parametrize("kwargs,expect", [
    (dict(design="nope.v"), f"no design at {REPO_ROOT}/nope.v"),
    (dict(config=BLOCK_A, test=SHELL_TEST), "takes no --test"),
    (dict(layout="x"), "give --macro"),
    (dict(div=17), "one cycle in 1 to 16"),
    (dict(delays="build/no_delays"), "not the --out of efpga_gen.py --delays"),
    (dict(config=str(REPO_ROOT / "configs/mosaic_tapeout_ultra.yaml")), "has no eFPGA"),
])
def test_what_run_refuses_before_running(kwargs, expect):
    r = _Runner()
    kwargs = {"design": SHELL_REGS, **kwargs}
    result = efpga.run_design(kwargs.pop("design"), runner=r, **kwargs)
    assert not result.ok and not r.calls
    assert any(expect in e for e in result.errors), result.errors



# ── a custom fabric: soc.efpga with counts ───────────────────────────
def _custom(tmp_path, efpga_key=None):
    cfg = yaml.safe_load(Path(DEMO).read_text())
    cfg["soc"]["efpga"] = efpga_key or {"luts": 64, "dsps": 4, "regfiles": 4}
    path = tmp_path / "custom.yaml"
    path.write_text(yaml.safe_dump(cfg))
    return str(path)


@pytest.mark.parametrize("job", ["check_designs", "prove_designs"])
def test_a_custom_config_checks_on_its_own_fabric(tmp_path, job):
    r = _Runner()
    assert getattr(efpga, job)([SHELL_REGS], config=_custom(tmp_path), runner=r).ok
    csv = Path(r.calls[0][1]["env"]["EFPGA_PRESET"])
    assert csv.parent == REPO_ROOT / "build" / "efpga_custom" and csv.suffix == ".csv"
    assert csv.read_text() == custom_fabric(64, 4, 4)[0]
    assert csv.stem == hashlib.sha256(csv.read_bytes()).hexdigest()[:12]


@pytest.mark.parametrize("job", ["check_designs", "prove_designs"])
def test_a_preset_config_checks_on_its_preset(job):
    r = _Runner()
    assert getattr(efpga, job)([SHELL_REGS], config=DEMO, runner=r).ok
    assert r.calls[0][1]["env"] == {"EFPGA_PRESET": "small"}


@pytest.mark.parametrize("job", ["check_designs", "prove_designs"])
@pytest.mark.parametrize("kwargs,expect", [
    ({"preset": "medium", "config": DEMO}, "give --preset or --config, not both"),
    ({"config": str(REPO_ROOT / "configs/mosaic_tapeout_ultra.yaml")}, "has no eFPGA"),
    ({"config": "no/such.yaml"}, "no configuration at"),
])
def test_what_check_and_prove_refuse_of_a_config(job, kwargs, expect):
    r = _Runner()
    result = getattr(efpga, job)([SHELL_REGS], runner=r, **kwargs)
    assert not result.ok and not r.calls
    assert any(expect in e for e in result.errors), result.errors


def test_a_custom_fabric_is_refused_with_a_macro(tmp_path, monkeypatch):
    monkeypatch.setattr(efpga, "check_pdk", lambda root, rep: None)
    macro, delays = str(_macro(tmp_path)), tmp_path / "delays"
    delays.mkdir()
    (delays / "pips.txt").write_text("")
    for counts, hint in (({"luts": 64, "dsps": 4, "regfiles": 4}, False), ({"luts": 64}, True)):
        custom = _custom(tmp_path, counts)
        r = _Runner()
        for result in (efpga.check_designs([SHELL_REGS], config=custom, macro=macro, runner=r),
                       efpga.run_design(SHELL_REGS, config=custom, macro=macro, runner=r),
                       efpga.run_design(SHELL_REGS, config=custom, delays=str(delays), runner=r),
                       efpga.run_design(SHELL_REGS, config=custom, macro=macro, layout=macro,
                                        runner=r),
                       efpga.harden(config=custom, tag="t_custom", runner=r)):
            assert not result.ok, result.summary
            assert any("a custom fabric has no hardened tiles yet" in e for e in result.errors)
            assert any("use preset: small" in e for e in result.errors) == hint, result.errors
        assert not r.calls


def test_tools_refuses_a_macro_for_a_custom_soc(tmp_path):
    root = tmp_path / "generated"
    (root / "efpga").mkdir(parents=True)
    (root / "efpga" / "manifest.json").write_text("{}")
    (root / "efpga_custom.csv").write_text("")
    run = subprocess.run(
        ["bash", "-c", 'source tb/tools.sh; mosaic_efpga_design "$1" "$2"', "-",
         str(root), str(tmp_path / "log")], cwd=REPO_ROOT, capture_output=True, text=True,
        env={"PATH": "/usr/bin:/bin", "REPO": str(REPO_ROOT), "MOSAIC_CFG": "custom.yaml",
             "EFPGA_DESIGN": SHELL_REGS, "EFPGA_MACRO": "build/efpga_netlist/fabric"})
    assert run.returncode == 1
    assert "custom.yaml: a custom fabric has no hardened tiles yet" in run.stdout


# ── the stale macro ──────────────────────────────────────────────────
def test_a_macro_stitched_before_the_antenna_deck_is_refused(tmp_path):
    """build/efpga_netlist/fabric of 2026-10-31 records four gates, not the
    deck's, and was the step's default input until efpga_netlist ran again."""
    old = {k: 0 for k in MACRO_GATE if k != "klayout__antenna_error__count"}
    rep = Preflight(stage="efpga")
    check_efpga_macro(_macro(tmp_path, old), rep)
    assert not rep.ok and "earlier generator" in rep.blocking[0]


def test_a_current_clean_macro_passes(tmp_path):
    rep = Preflight(stage="efpga")
    check_efpga_macro(_macro(tmp_path, {k: 0 for k in MACRO_GATE}), rep)
    assert rep.ok and rep.checked


def test_a_macro_failing_a_gate_is_refused(tmp_path):
    gate = {k: 0 for k in MACRO_GATE} | {"klayout__antenna_error__count": 3}
    rep = Preflight(stage="efpga")
    check_efpga_macro(_macro(tmp_path, gate, clean=False), rep)
    assert not rep.ok and "not clean" in rep.blocking[0]


def test_an_old_macro_still_times_the_layout_built_with_it(tmp_path):
    """A design is timed on the macro its layout holds, which may predate the
    current gate: block_efpga was hardened with the macro of 2026-10-31."""
    old = {k: 0 for k in MACRO_GATE if k != "klayout__antenna_error__count"}
    rep = Preflight(stage="efpga")
    check_efpga_macro(_macro(tmp_path, old), rep, current=False)
    assert rep.ok


def _layout(tmp_path, macro):
    views = tmp_path / "final_t"
    views.mkdir()
    (views / "efpga_macro.json").write_text(json.dumps(
        {"macro": str(macro), "views": macro_views(macro)}))
    return views


def test_a_layout_and_the_macro_it_holds_pass(tmp_path):
    """Two stitches of one layout differ in their GDS (dates, Magic's cell
    prefix) and nowhere else that identifies them (2026-11-24)."""
    views = _layout(tmp_path, _macro(tmp_path, name="a"))
    rep = Preflight(stage="efpga")
    check_layout_holds_macro(_macro(tmp_path, name="b"), views, rep)
    assert rep.ok


def test_a_layout_with_another_macro_is_refused(tmp_path):
    views = _layout(tmp_path, _macro(tmp_path, name="a"))
    rep = Preflight(stage="efpga")
    check_layout_holds_macro(_macro(tmp_path, name="b", nl="n2"), views, rep)
    assert not rep.ok and "does not hold" in rep.blocking[0]


def test_a_layout_that_records_no_macro_warns(tmp_path):
    views = tmp_path / "final_old"
    views.mkdir()
    rep = Preflight(stage="efpga")
    check_layout_holds_macro(_macro(tmp_path), views, rep)
    assert rep.ok and "does not record" in rep.warnings[0]


def test_the_layout_records_its_macro_where_the_check_reads_it():
    src = (REPO_ROOT / "flow/librelane/scripts/efpga_block.sh").read_text()
    assert "efpga_macro.json" in src and "macro_views" in src


def test_the_gate_is_the_generators():
    """MACRO_GATE restates efpga_gen.py's: its tile gate plus the deck it adds
    to the stitch. If the generator gates on more, a macro without it is old."""
    import sys
    sys.path.insert(0, str(REPO_ROOT / "util"))
    from mosaic_gen.efpga_gen import TILE_GATE
    src = (REPO_ROOT / "util/mosaic_gen/efpga_gen.py").read_text()
    assert set(MACRO_GATE) == set(TILE_GATE) | {"klayout__antenna_error__count"}
    assert 'gate["gate"]["klayout__antenna_error__count"]' in src


# ── memory ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("avail_kb,swap_kb,kind,ok", [
    (3_000_000, 0, "chip", False),          # 2026-11-09: killed at 8.6 GB
    (3_000_000, 16_000_000, "chip", True),  # with the 16 GB swap file
    (7_500_000, 0, "block", True),
])
def test_memory_counts_ram_and_swap(tmp_path, avail_kb, swap_kb, kind, ok):
    info = tmp_path / "meminfo"
    info.write_text(f"MemTotal: 11819000 kB\nMemAvailable: {avail_kb} kB\n"
                    f"SwapFree: {swap_kb} kB\n")
    rep = Preflight(stage="efpga")
    check_memory(kind, rep, meminfo=info)
    assert rep.ok is ok
    if not ok:
        assert f"{NEEDS_MEM_GB[kind]} GB" in rep.blocking[0]


def test_unreadable_memory_warns_rather_than_blocks(tmp_path):
    rep = Preflight(stage="efpga")
    check_memory("chip", rep, meminfo=tmp_path / "absent")
    assert rep.ok and rep.warnings


# ── harden ───────────────────────────────────────────────────────────
def test_harden_refuses_to_delete_a_recorded_run():
    """efpga_block.sh starts with rm -rf of runs/<tag>; chip_efpga holds the
    committed evidence."""
    r = _Runner()
    result = efpga.harden(config=BLOCK_A, chip=SLOT, tag="chip_efpga", runner=r)
    assert not result.ok and not r.calls
    assert any("--overwrite" in e for e in result.errors)


def test_harden_names_the_run_after_the_design():
    assert efpga.default_tag(BLOCK_A, SLOT) == "mosaic_chip_efpga"
    assert efpga.default_tag(BLOCK_A, None) == "mosaic_block_efpga"


def test_harden_passes_the_chip_and_its_arguments(monkeypatch):
    monkeypatch.setattr(efpga, "preflight",
                        lambda *a, **k: Preflight(stage="efpga"))
    r = _Runner()
    efpga.harden(config=BLOCK_A, chip=SLOT, tag="t_new", runner=r)
    (flow, kw), = r.calls
    assert flow == "efpga-harden"
    assert kw["extra_args"] == [str(REPO_ROOT / efpga.DEFAULT_MACRO), "t_new", BLOCK_A]
    assert kw["env"] == {"EFPGA_CHIP": SLOT}


def test_a_missing_bundle_is_a_warning_not_a_refusal():
    """efpga_harden.sh makes the bundle: the sweep's efpga_chip died in 3 s on
    2026-11-24 for want of one after a commit moved the sources' hash."""
    rep = preflight("efpga", soc_config=BLOCK_A, repo_root=REPO_ROOT)
    assert not any("bundle" in b for b in rep.blocking)


def _bundle_step(tmp_path, *, present, make_rc=0, pinned=False):
    """The bundle step of efpga_harden.sh, run with stub tools. `locate` prints
    the bundle's path whether or not it exists, which the first version took
    for its existence: its first run failed in 12 s on 2026-11-27."""
    import subprocess
    script = (REPO_ROOT / "flow/librelane/scripts/efpga_harden.sh").read_text()
    start = script.index('MANIFEST="$(')
    step = script[start:script.index("\nfi\n", start) + 4]
    bundle = tmp_path / "bundle/manifest.json"
    if present:
        bundle.parent.mkdir()
        bundle.write_text("{}")
    (tmp_path / ".venv/bin").mkdir(parents=True)
    (tmp_path / "bin").mkdir()
    for path, body in ((tmp_path / ".venv/bin/python", f"echo {bundle}"),
                       (tmp_path / "bin/make", f'echo "make $*" >> {tmp_path}/made; exit {make_rc}')):
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(0o755)
    env = {"PATH": f"{tmp_path}/bin:/usr/bin:/bin", "HOME": str(tmp_path),
           **({"MOSAIC_MANIFEST": str(bundle)} if pinned else {})}
    run = subprocess.run(
        ["bash", "-c", f"set -euo pipefail\nREPO={tmp_path} SOC={tmp_path}/soc.yaml TAG=t\n"
         f"cd {tmp_path}\n{step}"],
        env=env, text=True, capture_output=True, timeout=30)
    made = (tmp_path / "made").read_text() if (tmp_path / "made").exists() else ""
    return run, made


def test_the_bundle_is_generated_when_absent(tmp_path):
    run, made = _bundle_step(tmp_path, present=False)
    assert run.returncode == 0, run.stdout + run.stderr
    assert made == f"make mosaic-gen MOSAIC_CFG={tmp_path}/soc.yaml\n"
    assert "no bundle of soc.yaml" in run.stdout


@pytest.mark.parametrize("present,pinned", [(True, False), (False, True)])
def test_the_bundle_is_not_regenerated_when_present_or_pinned(tmp_path, present, pinned):
    run, made = _bundle_step(tmp_path, present=present, pinned=pinned)
    assert run.returncode == 0 and made == ""


def test_a_failed_generation_stops_the_run(tmp_path):
    run, made = _bundle_step(tmp_path, present=False, make_rc=2)
    assert run.returncode == 1 and "HARDEN FAIL reason=no_bundle" in run.stdout


def test_the_sweep_checks_every_example_design_against_the_fabric():
    """run_diff.sh with no argument checks the examples bound by the shell."""
    sweep = (REPO_ROOT / "scripts/run_sweep.sh").read_text()
    line = next(l for l in sweep.splitlines() if '"efpga_diff|' in l)
    assert line.endswith('|tb/efpga/run_diff.sh"')
    script = (REPO_ROOT / "tb/efpga/run_diff.sh").read_text()
    examples = script.split('"$HERE"/{', 1)[1].split("}", 1)[0].split(",")
    for name in examples:
        assert (REPO_ROOT / f"tb/efpga/{name}.v").is_file(), name


def test_the_sweep_steps_use_the_same_script():
    sweep = (REPO_ROOT / "scripts/run_sweep.sh").read_text()
    for step in ("efpga_block_soc", "efpga_chip"):
        line = next(l for l in sweep.splitlines() if f'"{step}|' in l)
        assert "efpga_harden.sh" in line, step


# ── the flows ────────────────────────────────────────────────────────
@pytest.mark.parametrize("flow,verdict", [
    ("efpga-diff", "TB PASS diff=small designs=shell_regs simulators=icarus,verilator runs=10"),
    ("efpga-equiv", "TB PASS equiv=small designs=shell_regs proofs=1 controls=1"),
    ("efpga-macro", "TB PASS netlist=small tiles=7"),
    ("efpga-harden", "TB PASS block=mosaic_chip_efpga fabric=small"),
])
def test_an_efpga_flow_passes_only_on_its_verdict(monkeypatch, flow, verdict):
    """Exit 0 without the line is a FAIL (AGENTS.md rule 5)."""
    for stdout, ok in (("done\n", False), (f"### [4/4]\n{verdict}\n", True)):
        class _P:
            returncode = 0
            stderr = ""
        _P.stdout = stdout
        monkeypatch.setattr(fr, "run_cmd", lambda *a, **k: _P())
        assert fr.FlowRunner().run(flow).ok is ok


def test_the_agent_tool_is_refused_every_flow_that_needs_approval(monkeypatch, capsys):
    """The guard named harden-classic and harden-chip; lec and the eFPGA
    hardening flows also need a person. In-process, with the runners replaced
    by a tripwire: a regressed guard must fail here, not start a run (efpga_gen
    deletes the macro it rebuilds before anything else)."""
    import sys
    import harness.__main__ as cli

    def tripwire(*a, **k):
        raise AssertionError("the guard let a physical flow run")

    monkeypatch.setenv("MOSAIC_AGENT_TOOL", "1")
    monkeypatch.setattr(fr.FlowRunner, "run", tripwire)
    for name in ("build_macro", "harden"):
        monkeypatch.setattr(efpga, name, tripwire)
    for argv in (["flow-runner", "run", "lec"], ["flow-runner", "run", "efpga-macro"],
                 ["efpga", "macro"], ["efpga", "harden", "--config", BLOCK_A]):
        monkeypatch.setattr(sys, "argv", ["mosaic", *argv])
        with pytest.raises(SystemExit) as exit_:
            cli.main()
        assert exit_.value.code != 0, argv
        assert "explicit user-run command" in capsys.readouterr().out, argv


def test_a_timed_run_refuses_a_layout_with_another_macro(tmp_path):
    views = _layout(tmp_path, _macro(tmp_path, name="a"))
    other = _macro(tmp_path, name="b", nl="n2")
    r = _Runner()
    result = efpga.run_design(SHELL_REGS, config=BLOCK_A, macro=str(other),
                              layout=str(views), runner=r)
    assert not result.ok and not r.calls
    assert any("does not hold" in e for e in result.errors)


def test_a_timed_run_passes_the_macro_and_layout(tmp_path, monkeypatch):
    monkeypatch.setattr(efpga, "check_pdk", lambda root, rep: None)
    macro = _macro(tmp_path, name="a")
    views = _layout(tmp_path, macro)
    r = _Runner()
    assert efpga.run_design(SHELL_REGS, config=BLOCK_A, macro=str(macro),
                            layout=str(views), runner=r).ok
    env = r.calls[0][1]["env"]
    assert env["EFPGA_MACRO"] == str(macro) and env["EFPGA_VIEWS"] == str(views)


def test_new_writes_the_example_renamed(tmp_path):
    result = efpga.new_design("my_design", str(tmp_path / "work"))
    assert result.ok
    design = (tmp_path / "work/my_design.v").read_text()
    test = (tmp_path / "work/my_design_test.c").read_text()
    assert "module my_design (" in design and "shell_regs (" not in design
    # The example's code, unchanged but for the module's name; its own check.
    example = efpga.EXAMPLE.read_text().replace("module shell_regs", "module my_design")
    assert design.split("`default_nettype none", 1)[1] == example.split("`default_nettype none", 1)[1]
    assert test.split("#include", 1)[1] == efpga.EXAMPLE_TEST.read_text().split("#include", 1)[1]
    assert "./mosaic efpga run" in test and "efpga check" in result.details["markdown"]


@pytest.mark.parametrize("name", ["1st", "my-design", "a.b", "top_wrapper", ""])
def test_new_refuses_a_name_that_cannot_be_the_module(tmp_path, name):
    assert not efpga.new_design(name, str(tmp_path)).ok
    assert not list(tmp_path.iterdir())


def test_new_never_overwrites(tmp_path):
    (tmp_path / "d_test.c").write_text("mine")
    result = efpga.new_design("d", str(tmp_path))
    assert not result.ok and "d_test.c exists" in result.errors[0]
    assert (tmp_path / "d_test.c").read_text() == "mine" and not (tmp_path / "d.v").exists()


def test_a_relative_path_is_the_callers_and_a_default_the_repositorys(monkeypatch, tmp_path):
    """./mosaic runs in the repository; `check my_design.v` typed elsewhere was
    read from the repository and refused (2026-11-28)."""
    from harness import core
    from harness.core import user_path
    monkeypatch.setattr(core, "CALLER_CWD", str(tmp_path))
    (tmp_path / "mine.v").write_text("")
    assert user_path("mine.v") == tmp_path / "mine.v"
    assert user_path("configs/mosaic_efpga_demo.yaml") == REPO_ROOT / "configs/mosaic_efpga_demo.yaml"
    assert user_path("missing.v") == tmp_path / "missing.v"  # the error names the caller's
    assert user_path("out", output=True) == tmp_path / "out"
    r = _Runner()
    assert efpga.check_designs(["mine.v"], runner=r).ok
    assert r.calls[0][1]["extra_args"] == [str(tmp_path / "mine.v")]
    assert efpga.new_design("d").ok and (tmp_path / "d.v").is_file()


# ── several fabrics (docs/design-notes/efpga_multi_fabric_design.md) ──

MULTI = str(REPO_ROOT / "configs/mosaic_efpga_multi.yaml")
IRQ_JOB, TASK_COUNT, MULTI_TEST = (str(REPO_ROOT / f"tb/efpga/{n}")
                                   for n in ("irq_job.v", "task_count.v", "swap_test.c"))


def test_run_takes_one_design_per_fabric():
    r = _Runner()
    assert efpga.run_design([IRQ_JOB, TASK_COUNT], config=MULTI, test=MULTI_TEST,
                            more=[f"{TASK_COUNT}@0"], runner=r).ok
    (flow, kw), = r.calls
    assert flow == "tb-soc-fw"
    assert kw["env"] == {"EFPGA_DESIGN": f"{IRQ_JOB} {TASK_COUNT}", "EFPGA_TEST": MULTI_TEST,
                         "EFPGA_MORE": f"{TASK_COUNT}@0"}
    r = _Runner()
    assert efpga.run_design(["-", TASK_COUNT], config=MULTI, runner=r).ok
    assert r.calls[0][1]["env"] == {"EFPGA_DESIGN": f"- {TASK_COUNT}"}


@pytest.mark.parametrize("designs,kwargs,expect", [
    ([IRQ_JOB, IRQ_JOB, IRQ_JOB], {}, "3 designs for 2 eFPGA fabrics"),
    ([IRQ_JOB], {}, "1 design for 2 eFPGA fabrics"),
    ([IRQ_JOB, IRQ_JOB], {"test": MULTI_TEST, "more": [f"{TASK_COUNT}@2"]},
     f"--more {TASK_COUNT}@2: the SoC has fabrics 0 to 1"),
    ([IRQ_JOB, IRQ_JOB], {"div": 2}, f"--div is for one fabric: {MULTI} has 2"),
    ([IRQ_JOB, IRQ_JOB], {"delays": "/nonexistent"}, f"--delays is for one fabric: {MULTI} has 2"),
    ([IRQ_JOB, IRQ_JOB], {"macro": "/nonexistent"}, f"--macro is for one fabric: {MULTI} has 2"),
    ([IRQ_JOB, IRQ_JOB], {"layout": "/nonexistent"}, f"--layout is for one fabric: {MULTI} has 2"),
    ([IRQ_JOB, IRQ_JOB], {}, None),
])
def test_several_fabrics_refuse_what_is_for_one(designs, kwargs, expect):
    r = _Runner()
    result = efpga.run_design(designs, config=MULTI, runner=r, **kwargs)
    if expect is None:
        assert result.ok and r.calls
        return
    assert not result.ok and not r.calls
    assert any(expect in e for e in result.errors), result.errors


def test_one_fabric_takes_more_at_0():
    r = _Runner()
    assert efpga.run_design(SHELL_REGS, config=DEMO, test=SHELL_TEST, more=[f"{TASK_COUNT}@0"],
                            runner=r).ok
    result = efpga.run_design(SHELL_REGS, config=DEMO, test=SHELL_TEST, more=[f"{TASK_COUNT}@1"],
                              runner=_Runner())
    assert not result.ok and f"--more {TASK_COUNT}@1: the SoC has fabrics 0 to 0" in result.errors


def test_check_takes_the_fabric_by_index():
    r = _Runner()
    assert efpga.check_designs([SHELL_REGS], config=MULTI, fabric=1, runner=r).ok
    preset = r.calls[0][1]["env"]["EFPGA_PRESET"]
    assert preset.endswith(".csv") and "luts 96" in Path(preset).read_text()
    r = _Runner()
    assert efpga.check_designs([SHELL_REGS], config=MULTI, runner=r).ok
    assert r.calls[0][1]["env"]["EFPGA_PRESET"] == "small"
    for job in ("check_designs", "prove_designs"):
        result = getattr(efpga, job)([SHELL_REGS], config=MULTI, fabric=2, runner=_Runner())
        assert not result.ok and f"--fabric 2: {MULTI} has fabrics 0 to 1" in result.errors
    result = efpga.check_designs([SHELL_REGS], preset="small", fabric=1, runner=_Runner())
    assert not result.ok and "--fabric picks a fabric of --config" in result.errors


def test_a_tag_shared_by_different_streams_is_refused():
    from util.mosaic_gen.efpga_gen import shared_tags
    a = {"tags": {"a": 0x1234}, "outputs": {"bitstream/a.unload.hex": "s1"}}
    b = {"tags": {"b": 0x1234, "c": 7}, "outputs": {"bitstream/b.unload.hex": "s2",
                                                     "bitstream/c.unload.hex": "s3"}}
    same = {"tags": {"a": 0x1234}, "outputs": {"bitstream/a.unload.hex": "s1"}}
    assert shared_tags([a, b]) == ["tag 0x1234: a.v on eFPGA 0 and b.v on eFPGA 1"]
    assert shared_tags([a, same]) == []
    assert shared_tags([a, None]) == []  # an empty fabric
    script = (REPO_ROOT / "tb/tools.sh").read_text()
    assert "shared_tags" in script


def test_the_cli_takes_several_designs_and_a_fabric(monkeypatch):
    import sys
    import harness.__main__ as cli
    calls = []

    def record(name):
        def job(*args, **kwargs):
            calls.append((name, args, kwargs))
            return SkillResult(ok=True, skill="efpga", summary="recorded", details={})
        return job

    for name in ("run_design", "check_designs", "prove_designs"):
        monkeypatch.setattr(efpga, name, record(name))
    for argv in (["efpga", "run", "a.v", "b.v", "--config", MULTI, "--more", "c.v@1", "--test", "t.c"],
                 ["efpga", "check", "a.v", "--config", MULTI, "--fabric", "1"],
                 ["efpga", "prove", "a.v", "--config", MULTI, "--fabric", "1"]):
        monkeypatch.setattr(sys, "argv", ["mosaic", *argv])
        try:
            cli.main()
        except SystemExit as e:
            assert not e.code, argv
    (run, args, kw), (check, _, ckw), (prove, _, pkw) = calls
    assert run == "run_design" and args == (["a.v", "b.v"],) and kw["more"] == ["c.v@1"]
    assert ckw["fabric"] == 1 and pkw["fabric"] == 1
