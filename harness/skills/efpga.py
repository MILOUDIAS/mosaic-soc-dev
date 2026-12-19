# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
"""efpga skill — the eFPGA's jobs behind one command.

    mosaic efpga new <name>          <name>.v and <name>_test.c to start from: the
                                     shell's ports, and a check that passes
    mosaic efpga check <design.v>    a user's design against itself on the fabric,
                                     in minutes, with no test of its own
    mosaic efpga prove <design.v>    the same proved, for every input in every cycle
    mosaic efpga run <design.v>      a user's design in the SoC's fabric, simulated;
                                     with --macro (and --layout) timed first
    mosaic efpga macro               the fabric hardened and stitched into a macro
    mosaic efpga harden --config X   the SoC with that macro, as a block or chip

Each job is a script with up to a dozen EFPGA_* variables (docs/efpga.md). This
module only translates named options into those scripts' inputs, checks what a
run of hours would otherwise find out late (flow_preflight, stage `efpga`), and
runs them as flow-runner flows, so each passes on its runner's verdict line,
never on an exit code.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

import yaml

from ..core import REPO_ROOT, SkillResult, user_path
from .flow_preflight import (Preflight, check_efpga_macro, check_layout_holds_macro,
                             check_pdk, preflight)
from .flow_runner import FlowRunner
from util.mosaic_gen import efpga_fabric

DEFAULT_CONFIG = "configs/mosaic_efpga_demo.yaml"
#: The macro `mosaic efpga macro` (tb/efpga/run_netlist.sh) writes.
DEFAULT_MACRO = "build/efpga_netlist/fabric"


def macro_path(preset: str = "small") -> str:
    """Where `mosaic efpga macro --preset <preset>` writes its macro."""
    return DEFAULT_MACRO if preset == "small" else f"{DEFAULT_MACRO}_{preset}"


def macro_preset(macro: Path) -> Optional[str]:
    """The preset a stitched macro was made from: the name of the fabric
    directory its manifest records (build/efpga/<preset>), or None."""
    try:
        fabric = json.loads((macro / "manifest.json").read_text())["fabric"]["path"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return Path(fabric).name


def _refused(skill_summary: str, errors: List[str]) -> SkillResult:
    return SkillResult(ok=False, skill="efpga", summary=skill_summary,
                       errors=errors)


def _preflight_result(rep: Preflight) -> Optional[SkillResult]:
    if rep.ok:
        return None
    return SkillResult(ok=False, skill="efpga",
                       summary=f"refused before running: {len(rep.blocking)} "
                               "blocking issue(s)",
                       details={"checked": rep.checked,
                                "warnings": rep.warnings},
                       errors=rep.blocking)


def _abs(p: Optional[str]) -> Optional[str]:
    """The scripts run from the repository; the user's paths are from theirs."""
    return str(user_path(p)) if p else None


#: What `mosaic efpga new` starts from: the example of the user flow.
EXAMPLE = REPO_ROOT / "tb/efpga/shell_regs.v"
EXAMPLE_TEST = REPO_ROOT / "tb/efpga/shell_regs_test.c"


def new_design(name: str, directory: str = ".") -> SkillResult:
    """<name>.v and <name>_test.c in ``directory``, the example of the user
    flow renamed, so a design starts from the shell's ports and a check that
    passes rather than from the table in docs/efpga.md."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) or name == "top_wrapper":
        return _refused("refused", [f"{name!r}: the module is named after its file, so the "
                                    "name must be a Verilog identifier other than top_wrapper "
                                    "(the shell's)"])
    where = user_path(directory, output=True)
    design, test = where / f"{name}.v", where / f"{name}_test.c"
    existing = [str(p) for p in (design, test) if p.exists()]
    if existing:
        return _refused("refused", [f"{p} exists; not overwritten" for p in existing])

    lines = EXAMPLE.read_text().splitlines(keepends=True)
    body = "".join(line for line in lines
                   if not line.startswith(("// Copyright", "// SPDX")))
    body, renamed = re.subn(r"\bmodule shell_regs\b", f"module {name}", body)
    assert renamed == 1, f"{EXAMPLE} no longer declares module shell_regs"
    lines = EXAMPLE_TEST.read_text().splitlines(keepends=True)
    start = next(i for i, line in enumerate(lines) if not line.startswith("//"))
    run = f"./mosaic efpga run {design} --test {test}"
    where.mkdir(parents=True, exist_ok=True)
    design.write_text(
        f"// {name}: written by ./mosaic efpga new from tb/efpga/shell_regs.v\n"
        "// (Apache-2.0 WITH SHL-2.1). The shell's TDU ports, task_valid, task_id,\n"
        "// task_done and task_result, and its interrupt, irq, are in docs/efpga.md;\n"
        "// tb/efpga/task_count.v and tb/efpga/irq_job.v use them.\n"
        + body)
    test.write_text(
        f"// The check of {name}.v that TITAN runs once the design is loaded:\n"
        f"//   ./mosaic efpga run {name}.v --test {name}_test.c\n"
        "// It returns 0, or the number of the check that failed. Written by\n"
        "// ./mosaic efpga new from tb/efpga/shell_regs_test.c (Apache-2.0 WITH SHL-2.1).\n"
        + "".join(lines[start:]))
    return SkillResult(ok=True, skill="efpga", summary=f"wrote {design} and {test}",
                       details={"design": str(design), "test": str(test), "markdown": (
                           f"Next:\n  ./mosaic efpga check {design}   # against its RTL on the "
                           f"fabric, minutes\n  {run}   # loaded by the SoC's firmware, "
                           "about 10 minutes")})


def _fabrics(config: str) -> List[Dict[str, Any]]:
    """The fabrics of a configuration's soc.efpga, a list (efpga_fabric.fabrics)."""
    return efpga_fabric.fabrics((yaml.safe_load(Path(config).read_text()).get("soc") or {}).get("efpga"))


def _soc_efpga(config: str, fabric: int = 0) -> Tuple[Dict[str, Any], List[str]]:
    """Fabric `fabric` of the soc.efpga of a configuration, or the errors that
    refuse it."""
    if not Path(config).is_file():
        return {}, [f"no configuration at {config}"]
    fabrics = _fabrics(config)
    if not fabrics:
        return {}, [f"{config} has no eFPGA (soc.efpga)"]
    if not 0 <= fabric < len(fabrics):
        return {}, [f"--fabric {fabric}: {config} has fabrics 0 to {len(fabrics) - 1}"]
    efpga = fabrics[fabric]
    return efpga, [] if "preset" in efpga else efpga_fabric.count_errors(efpga)


def _no_hardened(efpga: Dict[str, Any]) -> str:
    """The refusal of a macro, its layout or its delays for a custom fabric."""
    like = efpga_fabric.preset_like(efpga)
    return "a custom fabric has no hardened tiles yet" + (
        f": its counts build {like}'s grid, so use preset: {like}" if like else "")


def _fabric(preset: Optional[str], config: Optional[str],
            fabric: int = 0) -> Tuple[str, Dict[str, Any], List[str]]:
    """EFPGA_PRESET of check and prove, the soc.efpga it comes from, and the
    errors: --preset (small by default), or --config's soc.efpga (its fabric
    `fabric` if a list), its preset or the fabric.csv of its counts, written
    to build/efpga_custom/<the first 12 hex digits of its sha256>.csv."""
    if preset and config:
        return "", {}, ["give --preset or --config, not both"]
    if fabric and not config:
        return "", {}, ["--fabric picks a fabric of --config"]
    efpga, errors = _soc_efpga(config, fabric) if config else ({"preset": preset or "small"}, [])
    if errors:
        return "", efpga, errors
    if "preset" in efpga:
        if not (REPO_ROOT / "configs/efpga" / f"{efpga['preset']}.csv").is_file():
            errors.append(f"no preset {efpga['preset']} in configs/efpga/")
        return efpga["preset"], efpga, errors
    text = efpga_fabric.fabric_of(efpga)[0]
    csv = REPO_ROOT / "build" / "efpga_custom" / f"{hashlib.sha256(text.encode()).hexdigest()[:12]}.csv"
    csv.parent.mkdir(parents=True, exist_ok=True)
    csv.write_text(text)
    return str(csv), efpga, []


def check_designs(designs: List[str], *, preset: Optional[str] = None,
                  config: Optional[str] = None, fabric: int = 0,
                  macro: Optional[str] = None, runner: Optional[FlowRunner] = None,
                  on_output: Optional[Callable[[str], None]] = None) -> SkillResult:
    """tb/efpga/run_diff.sh: each design's RTL and the fabric configured with
    it get the same random stimulus, and every output it has must agree in
    every cycle; with --macro, on the hardened fabric's netlist. The fabric is
    --preset's or --config's (_fabric)."""
    designs, macro, config = [str(user_path(d)) for d in designs], _abs(macro), _abs(config)
    preset, efpga, errors = _fabric(preset, config, fabric)
    errors = [f"no design at {d}" for d in designs if not Path(d).is_file()] + errors
    rep = Preflight(stage="efpga")
    if macro and efpga and "preset" not in efpga:
        errors.append(_no_hardened(efpga))
    elif macro:
        check_efpga_macro(Path(macro).resolve(), rep, current=False)
        check_pdk(REPO_ROOT, rep)
        errors += rep.blocking
        made_from = macro_preset(Path(macro))
        if made_from and made_from != preset:
            errors.append(f"--macro is the fabric of {made_from}: give --preset {made_from}")
    if errors:
        return _refused("refused before running", errors)
    env = {"EFPGA_PRESET": preset}
    if macro:
        env["EFPGA_NETLIST"] = macro
    return (runner or FlowRunner()).run("efpga-diff", extra_args=[_abs(d) for d in designs],
                                        env=env, on_output=on_output)


def prove_designs(designs: List[str], *, preset: Optional[str] = None,
                  config: Optional[str] = None, fabric: int = 0,
                  runner: Optional[FlowRunner] = None,
                  on_output: Optional[Callable[[str], None]] = None) -> SkillResult:
    """tb/efpga/run_equiv.sh: each design's RTL and the fabric configured with
    it proved equal for every input in every cycle (ABC's pdr and dprove), and
    a negative control of each that must give a counterexample. The fabric is
    --preset's or --config's (_fabric)."""
    designs = [str(user_path(d)) for d in designs]
    preset, _, errors = _fabric(preset, _abs(config), fabric)
    errors = [f"no design at {d}" for d in designs if not Path(d).is_file()] + errors
    if errors:
        return _refused("refused before running", errors)
    return (runner or FlowRunner()).run("efpga-equiv", extra_args=designs,
                                        env={"EFPGA_PRESET": preset}, on_output=on_output)


def run_design(designs: Union[str, Sequence[str]], *, config: str = DEFAULT_CONFIG,
               test: Optional[str] = None, more: Sequence[str] = (),
               macro: Optional[str] = None,
               layout: Optional[str] = None, div: Optional[int] = None,
               delays: Optional[str] = None,
               runner: Optional[FlowRunner] = None,
               on_output: Optional[Callable[[str], None]] = None) -> SkillResult:
    """A design for the shell of the SoC's fabric, run by the SoC's firmware.

    A SoC with SRAM runs the production firmware (tb/mosaic_soc/run_fw.sh),
    which takes the user's C check; one without, as Block A, runs
    tb/mosaic_soc/run_generic.sh, whose hart 0 checks the design's window word 0
    (tb/efpga/shell_regs.v) and takes no user check. `more` are designs the
    check loads itself (EFPGA_MORE of run_fw.sh), untimed; DESIGN@K is one for
    fabric K. With several fabrics, `designs` has one design per fabric, in
    order, - for none."""
    designs = [designs] if isinstance(designs, str) else list(designs)
    designs = [d if d == "-" else _abs(d) for d in designs]
    config, test, macro, layout, delays = (_abs(p) for p in (config, test, macro, layout, delays))
    more = [_abs(m.rsplit("@", 1)[0]) + (f"@{m.rsplit('@', 1)[1]}" if "@" in m else "")
            for m in more]
    errors = []
    for path in [d for d in designs if d != "-"] + [m.rsplit("@", 1)[0] for m in more]:
        if not Path(path).is_file():
            errors.append(f"no design at {path}")
    if more and not test:
        errors.append("--more designs are loaded by the check: give --test")
    if more and macro:
        errors.append("--more designs are not timed: --macro times only the design")
    if not Path(config).is_file():
        return _refused("refused", errors + [f"no configuration at {config}"])
    soc = yaml.safe_load(Path(config).read_text()).get("soc") or {}
    fabrics = _fabrics(config)
    n = len(fabrics)
    if not fabrics:
        errors.append(f"{config} has no eFPGA (soc.efpga)")
    elif n > 1:
        for name, value in (("macro", macro), ("layout", layout), ("delays", delays),
                            ("div", div)):
            if value is not None:
                errors.append(f"--{name} is for one fabric: {config} has {n}")
        macro = layout = delays = div = None  # refused above; not checked again below
    elif "preset" not in fabrics[0] and (macro or layout or delays):
        errors.append(_no_hardened(fabrics[0]))
    if fabrics and len(designs) != n:
        errors.append(f"{len(designs)} design{'s' if len(designs) != 1 else ''} for {n} eFPGA "
                      f"fabric{'s' if n != 1 else ''}")
    for m in more:
        if "@" in m and not (m.rsplit("@", 1)[1].isdigit() and int(m.rsplit("@", 1)[1]) < max(n, 1)):
            errors.append(f"--more {m}: the SoC has fabrics 0 to {max(n, 1) - 1}")
    generic = (soc.get("memory") or {}).get("sram_kb", 32) == 0
    if generic and n > 1:
        errors.append(f"{config} has no SRAM: run_generic.sh runs one fabric")
    if test and generic:
        errors.append(f"{config} has no SRAM, so the design runs under "
                      "run_generic.sh, whose hart 0 checks window word 0 and "
                      "takes no --test")
    if test and not Path(test).is_file():
        errors.append(f"no test at {test}")
    if layout and not macro:
        errors.append("--layout is the SoC's layout with a macro: give --macro")
    if div is not None and not 1 <= div <= 16:
        errors.append(f"--div {div}: the fabric's clock is one cycle in 1 to 16")
    if delays and not (Path(delays) / "pips.txt").is_file():
        errors.append(f"--delays {delays}: not the --out of efpga_gen.py --delays")
    rep = Preflight(stage="efpga")
    if macro:
        check_efpga_macro(Path(macro).resolve(), rep, current=False)
        check_layout_holds_macro(Path(macro).resolve(),
                                 Path(layout).resolve() if layout else None, rep)
        check_pdk(REPO_ROOT, rep)
        errors += rep.blocking
    if errors:
        return _refused("refused before running", errors)

    env = {"EFPGA_DESIGN": " ".join(designs)}
    for key, value in (("EFPGA_TEST", _abs(test)), ("EFPGA_MACRO", _abs(macro)),
                       ("EFPGA_VIEWS", _abs(layout)),
                       ("EFPGA_DIV", str(div) if div else None), ("EFPGA_DELAYS", delays),
                       ("EFPGA_MORE", " ".join(more))):
        if value:
            env[key] = value
    flow = "tb-soc-generic" if generic else "tb-soc-fw"
    result = (runner or FlowRunner()).run(flow, config=_abs(config), env=env,
                                          on_output=on_output)
    if rep.warnings:
        result.details.setdefault("preflight", {"checked": rep.checked,
                                                "warnings": rep.warnings})
    return result


def build_macro(*, preset: str = "small", runner: Optional[FlowRunner] = None,
                on_output: Optional[Callable[[str], None]] = None) -> SkillResult:
    """A preset hardened tile by tile, stitched, timed, and its netlist checked
    (its wiring; simulated on small, tiles as small's on another preset):
    tb/efpga/run_netlist.sh, writing macro_path(preset)."""
    if not (REPO_ROOT / "configs/efpga" / f"{preset}.csv").is_file():
        return _refused("refused before running", [f"no preset {preset} in configs/efpga/"])
    rep = Preflight(stage="efpga")
    check_pdk(REPO_ROOT, rep)
    refused = _preflight_result(rep)
    return refused or (runner or FlowRunner()).run("efpga-macro", env={"EFPGA_PRESET": preset},
                                                   on_output=on_output)


def default_tag(config: str, chip: Optional[str]) -> str:
    """The name of the design hardened: the slot's DESIGN_NAME for a chip, the
    SoC's name for a block. Never the tag of a recorded run by accident."""
    if chip:
        return yaml.safe_load(Path(chip).read_text())["DESIGN_NAME"]
    return yaml.safe_load(Path(config).read_text())["soc"]["name"]


def harden(*, config: str, chip: Optional[str] = None,
           macro: str = DEFAULT_MACRO, tag: Optional[str] = None,
           overwrite: bool = False, resume: bool = False,
           runner: Optional[FlowRunner] = None,
           on_output: Optional[Callable[[str], None]] = None) -> SkillResult:
    """flow/librelane/scripts/efpga_harden.sh: layout, timing, netlist bench.
    ``resume`` keeps the layout of ``tag`` when it was made from the same
    inputs (EFPGA_RESUME of efpga_block.sh, which refuses one made from
    others), and times and simulates it again: hours less after a late
    failure."""
    config, chip, macro = _abs(config), _abs(chip), _abs(macro)
    for what, p in (("configuration", config), ("slot", chip)):
        if p and not Path(p).is_file():
            return _refused("refused before running", [f"no {what} at {p}"])
    efpga, errors = _soc_efpga(config)
    if not errors and "preset" not in efpga:
        errors.append(_no_hardened(efpga))
    if errors:
        return _refused("refused before running", errors)
    tag = tag or default_tag(config, chip)
    rep = preflight("efpga", soc_config=_abs(config), tag=tag,
                    macro=_abs(macro), chip=bool(chip))
    run_dir = REPO_ROOT / "flow/librelane/experimental/runs" / tag
    if resume and overwrite:
        rep.blocking.append(f"--resume keeps runs/{tag}, --overwrite replaces it: one of them")
    elif resume and not run_dir.exists():
        rep.blocking.append(f"--resume: there is no runs/{tag} to resume")
    elif run_dir.exists() and not overwrite and not resume:
        rep.blocking.append(
            f"runs/{tag} exists and efpga_block.sh deletes it first; pass "
            "--resume to keep its layout, --overwrite to replace it, or --tag for a new run")
    refused = _preflight_result(rep)
    if refused:
        return refused
    env = {"EFPGA_CHIP": _abs(chip)} if chip else {}
    if resume:
        env["EFPGA_RESUME"] = "1"
    result = (runner or FlowRunner()).run(
        "efpga-harden", extra_args=[_abs(macro), tag, _abs(config)], env=env,
        on_output=on_output)
    result.details.setdefault("preflight", {"checked": rep.checked,
                                            "warnings": rep.warnings})
    return result
