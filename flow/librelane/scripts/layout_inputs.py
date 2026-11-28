# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
"""What a layout of efpga_block.sh was made from, so that a resumed hardening
(EFPGA_RESUME, `mosaic efpga harden --resume`) keeps a layout only if nothing
it was made from changed.

    layout_inputs.py <repo> <config> <filelist> <lib dir> <macro> > inputs.json
    layout_inputs.py --compare <recorded inputs.json> <current inputs.json>

The inputs, each by the SHA-256 of its content: the flow configuration
efpga_block.sh generated, every source of the file list and every header of its
include directories, the macro's liberty files, the views that identify the
macro (macro_views in harness/skills/flow_preflight.py), and every file of
flow/librelane under version control but the recorded runs (runs/). More than the
layout reads, so an edit to a flow script also refuses a resume: a full run
costs hours, a layout kept from other inputs costs a wrong verdict.
--compare exits 1 and names what differs. Standard library and the harness only.
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HEADERS = (".svh", ".vh", ".h", ".sv", ".v")


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _list(filelist, key):
    """The entries of ``key`` in gen_filelist.py's YAML fragment ("- <path>" lines)."""
    entries, inside = [], False
    for line in Path(filelist).read_text().splitlines():
        if line.endswith(":") and not line.startswith("-"):
            inside = line == f"{key}:"
        elif inside and line.startswith("- "):
            entries.append(line[2:].strip())
    return entries


def inputs(repo, config, filelist, libs, macro):
    sys.path.insert(0, str(repo))
    from harness.skills.flow_preflight import macro_views
    sources = [_sha(p) for p in _list(filelist, "VERILOG_FILES")]
    # By the directory's place in the list, not its path: a bundle generated again
    # for the same RTL has another directory.
    headers = {f"{i}/{p.name}": _sha(p)
               for i, d in enumerate(_list(filelist, "VERILOG_INCLUDE_DIRS"))
               for p in sorted(Path(d).iterdir()) if p.is_file() and p.suffix in HEADERS}
    tracked = subprocess.run(["git", "-C", str(repo), "ls-files", "flow/librelane"],
                             capture_output=True, text=True, check=True).stdout.split()
    flow = {p: _sha(Path(repo) / p) for p in tracked
            if "/runs/" not in p and (Path(repo) / p).is_file()}
    return {"config": _sha(config), "sources": sources, "headers": headers,
            "libs": {p.name: _sha(p) for p in sorted(Path(libs).glob("*.lib"))},
            "macro": macro_views(Path(macro)), "flow": flow}


def differences(recorded, current):
    """What differs, in words; empty when the layout can be kept."""
    out = []
    for key in sorted(set(recorded) | set(current)):
        a, b = recorded.get(key), current.get(key)
        if a == b:
            continue
        if isinstance(a, dict) and isinstance(b, dict):
            names = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
            out.append(f"{key}: {', '.join(names[:5])}{' ...' if len(names) > 5 else ''}")
        elif isinstance(a, list) and isinstance(b, list):
            out.append(f"{key}: {sum(x != y for x, y in zip(a, b)) + abs(len(a) - len(b))} of "
                       f"{len(b)} files")
        else:
            out.append(key)
    return out


def main(argv):
    if argv[:1] == ["--compare"]:
        recorded, current = (json.loads(Path(p).read_text()) for p in argv[1:3])
        diff = differences(recorded, current)
        print("; ".join(diff))
        return 1 if diff else 0
    repo, config, filelist, libs, macro = argv
    json.dump(inputs(repo, config, filelist, libs, macro), sys.stdout, indent=1, sort_keys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
