#!/usr/bin/env python3
"""Check internal links and fragments in built HTML (e.g. a Hugo public/ tree).

Read-only: opens files, changes nothing. No build and no network needed.

What it checks, per HTML file:
  - href/src targets on a, area, link, img, script, iframe, source, video,
    audio, embed, object and use
  - relative targets against the file's own directory, root-relative ("/x/")
    against the site root
  - "#fragment" targets against the id attributes (and <a name>) of the file
    they point into
  - directory targets resolve to their index.html

Skipped by design: external URLs (http, https, mailto, tel, ...), protocol-
relative ("//host") links, srcset lists, and CSS url() references.

Usage:
  htmllinkcheck.py [PATH]          # default: ./public if it exists, else .
  htmllinkcheck.py --root DIR ...  # resolve "/..." against DIR (default PATH)
Exit: 0 clean, 1 broken links, 2 nothing to check.
"""
from __future__ import annotations

import argparse
import os
import sys
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path

LINK_ATTRS = {
    ("a", "href"), ("area", "href"), ("link", "href"), ("img", "src"),
    ("script", "src"), ("iframe", "src"), ("source", "src"), ("video", "src"),
    ("audio", "src"), ("embed", "src"), ("object", "data"), ("use", "href"),
}


class Page(HTMLParser):
    """One HTML file: its anchors (ids/names) and its outgoing links."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchors: set[str] = set()
        self.links: list[tuple[int, str, str]] = []  # (line, attribute, value)

    def handle_starttag(self, tag: str, attrs) -> None:
        values = dict(attrs)
        for key in ("id", "name"):
            if key == "name" and tag != "a":
                continue
            value = values.get(key)
            if value:
                self.anchors.add(value.strip())
        for attribute, value in attrs:
            if value and (tag, attribute) in LINK_ATTRS:
                self.links.append((self.getpos()[0], attribute, value.strip()))


def parse_pages(root: Path) -> dict[Path, Page]:
    pages: dict[Path, Page] = {}
    for path in sorted(root.rglob("*.htm*")):
        if not path.is_file():
            continue
        page = Page()
        page.feed(path.read_text(encoding="utf-8", errors="replace"))
        page.close()
        pages[path.resolve()] = page
    return pages


def resolve(source: Path, target: str, root: Path) -> tuple[Path, str] | None:
    """Map a link value to (file, fragment); None means 'not ours to check'."""
    target = target.strip()
    if not target or target.startswith("//"):
        return None
    parts = urllib.parse.urlsplit(target)
    if parts.scheme:  # http:, mailto:, javascript:, data:, ...
        return None
    path = urllib.parse.unquote(parts.path)
    if not path:
        return source, parts.fragment  # "#anchor" within the same file
    if path.startswith("/"):
        resolved = root / path.lstrip("/")
    else:
        resolved = source.parent / path
    resolved = Path(os.path.normpath(resolved))
    if path.endswith("/") or resolved.is_dir():
        resolved = resolved / "index.html"
    return resolved, parts.fragment


def check(root: Path, pages: dict[Path, Page]) -> tuple[list[str], int]:
    problems: list[str] = []
    checked = 0
    for source, page in pages.items():
        for line, attribute, value in page.links:
            hit = resolve(source, value, root)
            if hit is None:
                continue
            target, fragment = hit
            checked += 1
            where = f"{source.relative_to(root)}:{line}"
            if not target.is_file():
                problems.append(f"{where}: broken link: {value} (target not found)")
                continue
            if not fragment or target.suffix not in (".html", ".htm"):
                continue
            anchors = pages.get(target.resolve())
            if anchors is None:
                anchors = Page()
                anchors.feed(target.read_text(encoding="utf-8", errors="replace"))
                anchors.close()
            if fragment not in anchors.anchors:
                problems.append(f"{where}: broken link: {value} (fragment not found)")
    return problems, checked


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check internal links and anchors in built HTML.")
    parser.add_argument("path", nargs="?", type=Path, help="HTML tree to check (default: public/ or .)")
    parser.add_argument("--root", type=Path, help="site root for /-relative links (default: PATH)")
    args = parser.parse_args(argv)

    path = args.path or (Path("public") if Path("public").is_dir() else Path("."))
    if not path.is_dir():
        print(f"htmllinkcheck: not a directory: {path}", file=sys.stderr)
        return 2
    root = (args.root or path).resolve()
    pages = parse_pages(path)
    if not pages:
        print(f"htmllinkcheck: no HTML files under: {path}", file=sys.stderr)
        return 2

    problems, checked = check(root, pages)
    for problem in problems:
        print(problem)
    print(f"htmllinkcheck: {len(pages)} pages, {checked} internal links, "
          f"{len(problems)} broken", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
