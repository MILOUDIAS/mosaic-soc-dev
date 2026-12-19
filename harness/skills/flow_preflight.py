"""Cheap checks before an expensive flow, each one bought with a wasted run.

WHY THIS EXISTS. On 2026-09-09/10 a three-block re-harden cost roughly seven
wasted hours, and not one of those hours was spent on a hard problem. Every
failure was a precondition that a five-second check would have caught, and
every one of them reported itself as something else:

  disk filled at step 53 of 60      3 h 06 lost, after routing had already
                                    reached 0 DRT and 0 antenna violations
  config missing the template       2 runs, ~10 min, surfaced as a yosys
                                    syntax error in a vendored lowrisc file
  bundle hash moved by a previous
  run's own output                  3 x ~30 min regeneration, reported as
                                    "no MOSAIC manifest. Generate the RTL
                                    first" -- a missing INPUT
  run tag reused                    ~15 min misdiagnosing a step config from
                                    the previous attempt as the live one
  NDR pinned to synthesis names     a 4 h run that could not converge

THE SHAPE OF ALL FIVE. A long flow consumed a precondition nobody checked,
failed late, and blamed something downstream. The cost is not the failed run;
it is that the error message points away from the cause.

WHAT THIS DOES NOT DO. It does not check whether the design is good. Every
check here is about whether the run can *mean* anything -- disk, inputs,
identity, and rules that will not survive the run they are written for. A
clean preflight says the flow will produce a result, not that the result will
be one you like.
"""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from ..core import REPO_ROOT, SkillResult

#: Free space a stage needs, in GB. Measured on this project's three blocks:
#: a hardening run's outputs are ~5 GB and an RTL bundle is ~20 GB. The
#: headroom is deliberate -- the run that filled the disk died with 0 bytes
#: left, three hours in.
NEEDS_GB: Dict[str, int] = {"harden": 12, "regen": 30, "efpga": 12}

#: What `efpga_gen.py --stitch` gates a macro on today: every tile check plus
#: KLayout's antenna deck (STITCH_CONFIG in util/mosaic_gen/efpga_gen.py says
#: why). A macro whose manifest lacks one was stitched by an earlier generator:
#: the macro of 2026-10-31 predates the deck, which its Metal2 feeds fail, and
#: nothing but its date told it apart from the one the chip was built with.
MACRO_GATE = ("magic__drc_error__count", "klayout__drc_error__count",
              "design__lvs_error__count", "antenna__violating__nets",
              "klayout__antenna_error__count")

#: Memory (RAM available plus swap free, GB) a hardening with the eFPGA macro
#: peaks at, measured on the 11.8 GB host. Chip: KLayout's DRC held 9 GB for 5
#: hours on 2026-11-14 and was killed at 8.6 GB without swap. Block: KLayout
#: 4 GB on block_efpga, and Magic's DRC took 6 GB on the larger chip.
NEEDS_MEM_GB: Dict[str, int] = {"chip": 10, "block": 7}

#: Keys a hardening config must carry to be a WHOLE config rather than a
#: fragment. run_signoff.sh does `cat CONFIG FRAGMENT`, so the config file is
#: the entire thing -- it does not merge the template. A file holding only
#: design keys parses, runs, and silently takes LibreLane's defaults:
#: USE_SLANG went False and yosys's Verilog-2005 frontend then rejected an
#: unpacked-array parameter that slang accepts.
TEMPLATE_MARKERS = ("meta", "USE_SLANG", "PNR_CORNERS", "CLOCK_PORT")

#: A net name of this shape is emitted by synthesis and does not denote the
#: same net across a re-synthesis. Two separate incidents: `_28773_` looked
#: like a smoking gun in the GLS investigation, and a DRT_ASSIGN_NDR pinned
#: to `_06890_` &c silently stopped applying after a re-harden.
_SYNTH_NET = re.compile(r"_\d{4,}_")


@dataclass
class Preflight:
    stage: str
    blocking: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    checked: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.blocking


def _free_gb(path: Path) -> float:
    return shutil.disk_usage(path).free / 1e9


def check_disk(stage: str, repo_root: Path, rep: Preflight) -> None:
    need = NEEDS_GB.get(stage, 0)
    have = _free_gb(repo_root)
    rep.checked.append(f"disk: {have:.0f}G free, {stage} needs {need}G")
    if have < need:
        rep.blocking.append(
            f"only {have:.0f}G free and {stage} needs about {need}G. The run "
            "that ignored this died at step 53 of 60 with OSError 28 after "
            "3 h 06, having already routed clean")


def check_config_is_whole(config: Optional[Path], rep: Preflight) -> None:
    if config is None:
        return
    if not config.is_file():
        rep.blocking.append(f"no hardening config at {config}")
        return
    text = config.read_text()
    missing = [k for k in TEMPLATE_MARKERS
               if not re.search(rf"^{re.escape(k)}\s*:", text, re.M)]
    rep.checked.append(f"config: {config.name}, "
                       f"{len(TEMPLATE_MARKERS) - len(missing)}/"
                       f"{len(TEMPLATE_MARKERS)} template markers")
    if missing:
        rep.blocking.append(
            f"{config.name} is missing {missing}, so it is a FRAGMENT, not a "
            "whole config. run_signoff.sh concatenates the config with the "
            "file list -- it does not merge the template. LibreLane will take "
            "its own defaults for everything absent, and the first symptom "
            "will be a syntax error in a vendored source")


def check_run_tag_is_fresh(tag: Optional[str], repo_root: Path,
                           rep: Preflight) -> None:
    if not tag:
        return
    d = repo_root / "flow/librelane/experimental/runs" / tag
    rep.checked.append(f"run tag: {tag}{' (exists)' if d.exists() else ''}")
    if d.exists():
        rep.warnings.append(
            f"runs/{tag} already exists. Step directories from the earlier "
            "attempt survive alongside the new ones, and reading a stale "
            "config.json as though it were the live run is a real "
            "misdiagnosis -- it cost ~15 minutes on 2026-09-10. Use a fresh "
            "tag or delete the directory first")


def _settings_only(text: str) -> str:
    """YAML with comment lines removed.

    Not fussiness: the first version of this check scanned the raw file and
    flagged `_06890_` out of a comment EXPLAINING that pinning to such names
    is a mistake. A guard that fires on prose describing the hazard is a
    guard people learn to ignore.
    """
    return "\n".join(l for l in text.splitlines()
                      if not l.lstrip().startswith("#"))


def check_rules_survive_resynthesis(config: Optional[Path],
                                    rep: Preflight) -> None:
    if config is None or not config.is_file():
        return
    pinned = sorted(set(_SYNTH_NET.findall(_settings_only(config.read_text()))))
    rep.checked.append(f"routing rules: {len(pinned)} synthesis-named nets")
    if pinned:
        rep.warnings.append(
            f"{len(pinned)} rule(s) name synthesis-generated nets "
            f"({', '.join(pinned[:3])}{'...' if len(pinned) > 3 else ''}). "
            "Those names do not denote the same nets after a re-synthesis, so "
            "the rule will quietly stop applying or apply to something else. "
            "Prefer a name derived from the RTL; if there is none, re-derive "
            "the list from THIS run and expect to do it again")


def check_efpga_macro(macro: Optional[Path], rep: Preflight, *,
                      current: bool = True) -> None:
    """Was this macro stitched clean and, with `current`, gated on everything
    the generator gates on now? A layout is built around a current macro; a
    design is timed on whichever macro its layout holds, old or not."""
    if macro is None:
        return
    manifest = macro / "manifest.json"
    if not manifest.is_file():
        rep.blocking.append(
            f"{macro} is not a stitched eFPGA macro: no manifest.json. Build "
            "one with: ./mosaic efpga macro")
        return
    record = json.loads(manifest.read_text()).get("fabric_macro") or {}
    gate = record.get("gate") or {}
    missing = [k for k in MACRO_GATE if k not in gate]
    rep.checked.append(f"eFPGA macro: {macro}, {len(MACRO_GATE) - len(missing)}"
                       f"/{len(MACRO_GATE)} gates recorded")
    if missing and current:
        rep.blocking.append(
            f"{macro} was stitched by an earlier generator: its manifest "
            f"records no {missing}. The macro of 2026-10-31 is one: it predates "
            "KLayout's antenna deck, which its Metal2 feeds fail. Rebuild it: "
            "./mosaic efpga macro")
    elif not record.get("clean") or any(v != 0 for v in gate.values()):
        rep.blocking.append(f"{macro} is not clean: {gate}")


#: The views that identify a stitched macro. Its GDS does not: two stitches of
#: one layout differ in the GDS's dates and Magic's cell-name prefix
#: (2026-11-24), while their DEF, LEF and netlist are byte for byte the same.
MACRO_VIEWS = ("/eFPGA.def", "/eFPGA.lef", "/eFPGA.nl.v")


def macro_views(macro: Path) -> Dict[str, str]:
    outputs = json.loads((macro / "manifest.json").read_text()).get("outputs") or {}
    return {k: v for k, v in outputs.items()
            if "/final_views/" in k and k.endswith(MACRO_VIEWS)}


def check_layout_holds_macro(macro: Optional[Path], views: Optional[Path],
                             rep: Preflight) -> None:
    """Is `views` (a SoC's final views) the layout of this macro? The design is
    timed on the macro's fabric with the window measured on the layout, so with
    another macro it is timed on a fabric the layout does not hold."""
    if macro is None or views is None or not (macro / "manifest.json").is_file():
        return
    record = views / "efpga_macro.json"
    if not record.is_file():
        rep.warnings.append(
            f"{views} does not record which macro it holds (hardened before "
            f"2026-11-27), so it is assumed to hold {macro}. final_block_efpga "
            "holds the macro of 2026-10-31, not the current one")
        return
    held = json.loads(record.read_text())
    same = held.get("views") == macro_views(macro)
    rep.checked.append(f"layout: {views.name} holds "
                       f"{'this macro' if same else 'ANOTHER macro'}")
    if not same:
        rep.blocking.append(
            f"{views} was hardened with {held.get('macro')}, whose DEF, LEF or "
            f"netlist differ from {macro}'s: the design would be timed on a "
            "fabric the layout does not hold. Give that macro, or harden the "
            "SoC with this one (./mosaic efpga harden)")


def check_pdk(repo_root: Path, rep: Preflight) -> None:
    pdk = repo_root / "flow/librelane/gf180mcu/gf180mcuD/libs.ref"
    rep.checked.append(f"GF180MCU PDK: {'present' if pdk.is_dir() else 'ABSENT'}")
    if not pdk.is_dir():
        rep.blocking.append(
            f"no GF180MCU PDK at {pdk.parent}: make -C flow/librelane clone-pdk")


def _meminfo_gb(path: Path = Path("/proc/meminfo")) -> Optional[float]:
    """RAM available plus swap free, in GB, or None off Linux."""
    try:
        kb = dict(l.split(":", 1) for l in path.read_text().splitlines())
        return (int(kb["MemAvailable"].split()[0])
                + int(kb["SwapFree"].split()[0])) / 1e6
    except (OSError, KeyError, ValueError):
        return None


def check_memory(kind: str, rep: Preflight,
                 meminfo: Path = Path("/proc/meminfo")) -> None:
    need, have = NEEDS_MEM_GB[kind], _meminfo_gb(meminfo)
    if have is None:
        rep.warnings.append(f"could not read {meminfo}; a {kind} needs about "
                            f"{need} GB of RAM and swap")
        return
    rep.checked.append(f"memory: {have:.1f} GB RAM available + swap free, "
                       f"a {kind} needs {need} GB")
    if have < need:
        rep.blocking.append(
            f"{have:.1f} GB of RAM and swap free and a {kind} peaks near "
            f"{need} GB. On 2026-11-09 the kernel killed KLayout's DRC at "
            "8.6 GB, 2 h 22 into it. Close programs or add swap (sudo swapon "
            "/swapfile on this machine)")


def check_soc_has_efpga(soc: Optional[Path], rep: Preflight) -> None:
    if soc is None:
        return
    import yaml
    efpga = (yaml.safe_load(soc.read_text()).get("soc") or {}).get("efpga")
    has = bool(efpga)
    rep.checked.append(f"SoC: {soc.name} {'has' if has else 'has NO'} soc.efpga")
    if not has:
        rep.blocking.append(f"{soc.name} has no eFPGA (soc.efpga)")
    elif isinstance(efpga, list) and len(efpga) > 1:
        rep.blocking.append(f"{soc.name} has {len(efpga)} eFPGA fabrics; the physical flow takes one")


def check_bundle(config_yaml: Optional[Path], repo_root: Path,
                 rep: Preflight, *, generated_by: Optional[str] = None) -> None:
    """Is there an RTL bundle for the current source closure?

    `generated_by` names the script that makes one itself; its absence is then
    a warning, since the run will spend minutes on it, not a refusal."""
    if config_yaml is None:
        return
    try:
        import sys
        sys.path.insert(0, str(repo_root / "util"))
        from mosaic_gen.build_manifest import compute_identity
        _, key, _ = compute_identity(
            str(config_yaml), str(repo_root / "configs/general.hjson"),
            str(repo_root / "configs/pad_cfg.py"), str(repo_root))
    except Exception as exc:                        # pragma: no cover
        rep.warnings.append(f"could not compute the bundle key: {exc}")
        return
    present = (repo_root / "build/mosaic" / key).is_dir()
    rep.checked.append(f"bundle: {key} {'present' if present else 'ABSENT'}")
    if not present and generated_by:
        rep.warnings.append(f"no RTL bundle for {key}: {generated_by} will "
                            "generate it first, a few minutes")
    elif not present:
        rep.blocking.append(
            f"no RTL bundle for {key}. The flow will abort with 'no MOSAIC "
            "manifest. Generate the RTL first', which reads as a missing "
            "input and is usually a previous run's OUTPUT having moved the "
            f"hash. Run: make mosaic-gen MOSAIC_CFG={config_yaml}")


def preflight(stage: str = "harden", *, config: Optional[str] = None,
              soc_config: Optional[str] = None, tag: Optional[str] = None,
              macro: Optional[str] = None, chip: bool = False,
              repo_root: Optional[Path] = None) -> Preflight:
    """`efpga` is a hardening with the eFPGA macro (flow/librelane/scripts/
    efpga_harden.sh): `macro` is the stitched fabric and `chip` whether the SoC
    goes in a pad ring."""
    root = Path(repo_root or REPO_ROOT)
    rep = Preflight(stage=stage)

    def path(p):
        p = Path(p) if p else None
        return root / p if p is not None and not p.is_absolute() else p

    cfg, soc = path(config), path(soc_config)
    check_disk(stage, root, rep)
    check_config_is_whole(cfg, rep)
    check_run_tag_is_fresh(tag, root, rep)
    check_rules_survive_resynthesis(cfg, rep)
    if stage == "harden":
        check_bundle(soc, root, rep)
    if stage == "efpga":
        check_soc_has_efpga(soc, rep)
        check_bundle(soc, root, rep, generated_by="efpga_harden.sh")
        check_efpga_macro(path(macro), rep)
        check_pdk(root, rep)
        check_memory("chip" if chip else "block", rep)
    return rep


def audit(stage: str = "harden", *, config: Optional[str] = None,
          soc_config: Optional[str] = None, tag: Optional[str] = None,
          macro: Optional[str] = None, chip: bool = False,
          repo_root: Optional[Path] = None) -> SkillResult:
    """Check what a long flow needs before it spends hours finding out."""

    rep = preflight(stage, config=config, soc_config=soc_config, tag=tag,
                    macro=macro, chip=chip, repo_root=repo_root)
    return SkillResult(
        ok=rep.ok,
        skill="flow-preflight",
        summary=(f"{rep.stage}: ready" if rep.ok else
                 f"{rep.stage}: {len(rep.blocking)} blocking issue(s)")
        + (f", {len(rep.warnings)} warning(s)" if rep.warnings else ""),
        details={"stage": rep.stage, "checked": rep.checked,
                 "warnings": rep.warnings},
        errors=rep.blocking,
    )
