# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
"""MkDocs hooks: the tutorial's pages, the links and the home page's chips.

tutorial/ is published beside docs/ without moving either. The Markdown files keep the relative links that work when they are read on
GitHub. Here each link is resolved to the repository file it names, then
pointed at that file's page on the site, or at GitHub when it has none.

A diagram under assets/diagrams/ is an image on GitHub. Here it goes into the
page itself, so it takes the page's fonts and its light or dark colours.

The chips on the home page are drawn from shipped configurations at build
time, so they follow the files.
"""

import posixpath
import re
from html import escape
from pathlib import Path

import yaml
from mkdocs.exceptions import PluginError
from mkdocs.structure.files import File

ROOT = Path(__file__).resolve().parent.parent
LINK = re.compile(r"(\]\()([^)\s#]+)(#[^)\s]*)?(\))")


def on_files(files, config):
    for path in sorted((ROOT / "tutorial").glob("*.md")):
        uri = f"tutorial/{path.name}"
        files.append(File.generated(config, uri, abs_src_path=str(path)))
    return files


def _repo_path(uri):
    return uri if uri.startswith("tutorial/") else f"docs/{uri}"


def on_page_markdown(markdown, page, config, files):
    if page.file.src_uri == "index.md":
        hide = ["navigation", "toc"]
        page.meta.update(template="home.html", title="Home", hide=hide)
        # The template's heading says what comes before this.
        markdown = markdown[markdown.index("It is a fork of") :]
    pages = {_repo_path(f.src_uri): f.src_uri for f in files.documentation_pages()}
    here = page.file.src_uri

    def rewrite(match):
        target, anchor = match[2], match[3] or ""
        if re.match(r"[a-z]+:|/", target):
            return match[0]
        base = posixpath.dirname(_repo_path(here))
        path = posixpath.normpath(posixpath.join(base, target))
        if path in pages:
            url = posixpath.relpath(pages[path], posixpath.dirname(here) or ".")
        elif (ROOT / path).exists():
            kind = "tree" if (ROOT / path).is_dir() else "blob"
            url = f"{config.repo_url.rstrip('/')}/{kind}/main/{path}"
        else:
            raise PluginError(f"{_repo_path(here)}: link to missing file {target}")
        return f"{match[1]}{url}{anchor}{match[4]}"

    return LINK.sub(rewrite, markdown)


DIAGRAM = re.compile(
    r'<p><img [^>]*src="[^"]*assets/diagrams/([\w-]+)\.svg"[^>]*?'
    r'title="([^"]*)"[^>]*></p>'
)


def on_page_content(html, page, config, files):
    def inline(match):
        svg = (ROOT / "docs/assets/diagrams" / f"{match[1]}.svg").read_text()
        return (
            f'<figure class="diagram"><div tabindex="0">{svg}</div>'
            f"<figcaption>{match[2]}</figcaption></figure>"
        )

    return DIAGRAM.sub(inline, html)


# The home page's chips: (configuration, name on the switch).
CHIPS = (
    ("mosaic.yaml", "Seven harts"),
    ("configs/mosaic_efpga_demo.yaml", "With an eFPGA"),
    ("configs/mosaic_tapeout_ultra.yaml", "Block A"),
)
COLS, CELL, EDGE = 24, 24, 26
ROLE_WIDTH = {"titan": 5, "atlas": 3, "nano": 2}


def on_env(env, config, files):
    env.globals["chips"] = [_chip(path, name) for path, name in CHIPS]
    return env


def _chip(path, name):
    text = (ROOT / path).read_text()
    soc = yaml.safe_load(text)["soc"]
    return {"path": path, "name": name, "yaml": _yaml_html(text), "svg": _svg(soc)}


def _rows(soc):
    """The chip's rows: (height in cells, [(width, key, kind, label, note)])."""
    cores = [
        (ROLE_WIDTH[g["role"]], f"core{i}", g["role"], g["ip"], g["role"])
        for i, g in enumerate(soc["cores"])
        for _ in range(g["count"])
    ]
    mem = soc["memory"]
    middle = []
    if mem["sram_kb"]:
        middle.append((7, "memory", "memory", "SRAM", f"{mem['sram_kb']} KB"))
    elif mem.get("scratchpad_bytes"):
        note = f"{mem['scratchpad_bytes']} bytes"
        middle.append((5, "memory", "memory", "Scratchpad", note))
    middle.append((3, "memory", "memory", "ROM", f"{mem['boot_rom_kb']} KB"))
    if soc.get("scheduler", {}).get("tdu"):
        middle.append((4, "scheduler", "tdu", "TDU", "dispatch"))
    if soc.get("dma", "idma") != "none":
        middle.append((4, "dma", "io", "DMA", soc.get("dma", "idma")))
    if "efpga" in soc:
        middle.append((6, "efpga", "efpga", "eFPGA", soc["efpga"]["preset"]))
    edge = [(1, "peripherals", "io", p, "") for p in soc["peripherals"]]
    edge += [(1, k, "io", k, "") for k in ("plic", "debug") if soc.get(k, True)]
    bus = [(1, "bus", "bus", f"{soc.get('bus', 'obi')} bus", "")]
    return [(6, cores), (2, bus), (5, middle), (2, edge)]


def _svg(soc):
    out, y = [], 0
    for height, blocks in _rows(soc):
        total, acc, x = sum(b[0] for b in blocks), 0, 0
        for weight, key, kind, label, note in blocks:
            acc += weight
            end = round(COLS * acc / total)
            out.append(_block(x, y, end - x, height, key, kind, label, note))
            x = end
        y += height
    width, depth = COLS * CELL + 2 * EDGE, y * CELL + 2 * EDGE
    pads = [
        f'<rect x="{EDGE + i * CELL + 6}" y="{py}" width="12" height="10"/>'
        for i in range(COLS)
        for py in (7, depth - 17)
    ] + [
        f'<rect x="{px}" y="{EDGE + i * CELL + 6}" width="10" height="12"/>'
        for i in range(y)
        for px in (7, width - 17)
    ]
    label = "Block diagram: " + ", ".join(
        f"{b[3]} {b[4]}".strip() for _, blocks in _rows(soc) for b in blocks
    )
    return (
        f'<svg viewBox="0 0 {width} {depth}" role="img" aria-label="{escape(label)}">'
        f'<rect class="die" width="{width}" height="{depth}" rx="10"/>'
        f'<g class="pads">{"".join(pads)}</g>{"".join(out)}</svg>'
    )


def _block(x, y, w, h, key, kind, label, note):
    tiles = "".join(
        f'<rect x="{EDGE + cx * CELL + 1}" y="{EDGE + cy * CELL + 1}" width="22" '
        f'height="22" rx="1.5" opacity="{1 - (cx * 7 + cy * 13 + cx * cy * 5) % 6 / 34:.2f}"/>'
        for cx in range(x, x + w)
        for cy in range(y, y + h)
    )
    # A wide joint around the block sets it apart from a neighbour of its kind.
    tiles += (
        f'<rect class="joint" x="{EDGE + x * CELL}" y="{EDGE + y * CELL}" '
        f'width="{w * CELL}" height="{h * CELL}"/>'
    )
    mx, my = EDGE + (x + w / 2) * CELL, EDGE + (y + h / 2) * CELL
    # A plain plate under the words keeps the tile joints out of them.
    plate = max(len(label) * 10.5, len(note) * 7.5) + 8
    plate = min(plate, w * CELL - 6)
    tall = 44 if note else 26
    text = f'<text x="{mx}" y="{my - 2 if note else my + 6}">{escape(label)}</text>'
    if note:
        text += f'<text class="note" x="{mx}" y="{my + 15}">{escape(note)}</text>'
    return (
        f'<g class="b {kind}" data-k="{key}">{tiles}<rect x="{mx - plate / 2:.1f}" '
        f'y="{my - tall / 2}" width="{plate:.1f}" height="{tall}"/>{text}</g>'
    )


def _yaml_html(text):
    """The file without comments, each line marked with the block it sets."""
    out, key, core, indent = [], "", -1, None
    for line in text.splitlines():
        line = re.sub(r"(^|\s+)#.*$", "", line).rstrip()
        if not line:
            continue
        depth = len(line) - len(line.lstrip())
        if line != "soc:" and indent is None:
            indent = depth
        top = re.match(r"\s*(\w+):", line)
        if top and depth == indent:
            key = top[1]
        elif key.startswith("core") and line.lstrip().startswith("- "):
            core += 1
            key = f"core{core}"
        shown = re.sub(r"^(\s*(?:- )?)(\w+)(:)", r"\1<b>\2</b>\3", escape(line))
        out.append(f'<span data-k="{key}">{shown}</span>')
    return "\n".join(out)
