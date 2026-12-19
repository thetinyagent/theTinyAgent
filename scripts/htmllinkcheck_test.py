#!/usr/bin/env python3
"""Tests for htmllinkcheck.py - run: python3 htmllinkcheck_test.py"""
from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import htmllinkcheck

INDEX = """<!doctype html>
<html><body id="top">
<a href="about/">dir link, ok</a>
<a href="about/#team">fragment, ok</a>
<a href="about/#nope">fragment, missing</a>
<a href="missing.html">page, missing</a>
<img src="assets/logo.png" alt="ok">
<img src="assets/nope.png" alt="missing">
<a href="https://example.com/x">external, skipped</a>
<a href="mailto:hi@example.com">mail, skipped</a>
<a href="//cdn.example.com/x.js">protocol-relative, skipped</a>
<a href="#top">self fragment, ok</a>
<a href="#gone">self fragment, missing</a>
<a href="/blog/post/">root-relative, ok</a>
<a href="/blog/post/?utm=x#comment-1">query and fragment, ok</a>
<script src="js/app.js"></script>
</body></html>
"""


def build_fixture(base: Path) -> Path:
    site = base / "site"
    files = {
        "index.html": INDEX,
        "about/index.html": '<h2 id="team">Team</h2>\n',
        "blog/post/index.html": '<div id="comment-1"></div>\n',
        "assets/logo.png": "",
    }
    for name, text in files.items():
        path = site / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return site


class HtmlLinkCheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.site = build_fixture(Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_check(self):
        pages = htmllinkcheck.parse_pages(self.site)
        return htmllinkcheck.check(self.site, pages)

    def test_counts(self) -> None:
        problems, checked = self.run_check()
        # 15 links in total, 4 skipped (external, mailto, protocol-relative)
        self.assertEqual(checked, 11)
        self.assertEqual(len(problems), 5)

    def test_problems(self) -> None:
        problems, _ = self.run_check()
        joined = "\n".join(problems)
        for expected in (
            "about/#nope (fragment not found)",
            "missing.html (target not found)",
            "assets/nope.png (target not found)",
            "#gone (fragment not found)",
            "js/app.js (target not found)",
        ):
            self.assertIn(expected, joined)
        self.assertNotIn("about/ (", joined)
        self.assertNotIn("#team", joined)
        self.assertNotIn("comment-1", joined)

    def test_line_numbers(self) -> None:
        problems, _ = self.run_check()
        index = [p for p in problems if p.startswith("index.html:")]
        self.assertEqual(len(index), 5)
        self.assertIn("index.html:5:", "\n".join(index))  # about/#nope

    def test_exit_codes(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(htmllinkcheck.main([str(self.site)]), 1)
            (self.site / "missing.html").write_text("<p>now it exists</p>", encoding="utf-8")
            (self.site / "js").mkdir()
            (self.site / "js/app.js").write_text("", encoding="utf-8")
            (self.site / "assets/nope.png").write_text("", encoding="utf-8")
            (self.site / "about/index.html").write_text(
                '<h2 id="team">Team</h2><i id="nope"></i>\n', encoding="utf-8")
            (self.site / "index.html").write_text(
                INDEX.replace("#gone", "#top"), encoding="utf-8")
            self.assertEqual(htmllinkcheck.main([str(self.site)]), 0)

    def test_empty_tree(self) -> None:
        empty = self.site / "empty"
        empty.mkdir()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(htmllinkcheck.main([str(empty)]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
