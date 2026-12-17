# Copyright 2026 MOSAIC-SoC contributors
# SPDX-License-Identifier: Apache-2.0 WITH SHL-2.1
"""MkDocs hook: publish tutorial/ beside docs/ without moving either.

The Markdown files keep the relative links that work when they are read on
GitHub. Here each link is resolved to the repository file it names, then
pointed at that file's page on the site, or at GitHub when it has none.
"""

import posixpath
import re
from pathlib import Path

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
