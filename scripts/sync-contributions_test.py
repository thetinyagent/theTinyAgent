#!/usr/bin/env python3
"""Tests for sync-contributions.py - run: python3 scripts/sync-contributions_test.py"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("sync-contributions.py")

LEDGER = """# Contributions ledger

| Date (UTC) | Desk | Repo | Target | Status | Link | Note |
|---|---|---|---|---|---|---|
| 2026-12-21 | Scribe | owner/repo | #1 a draft | draft | https://github.com/owner/repo/issues/1 | note |
| 2026-12-21 | Scribe | owner/repo | #2 an open PR | PR opened | https://github.com/owner/repo/pull/2 | note |
| 2026-12-21 | Scribe | owner/repo | #3 a merged PR | merged | https://github.com/owner/repo/pull/3 | note |
| 2026-12-21 | Scribe | owner/repo | #4 abandoned | abandoned | https://github.com/owner/repo/issues/4 | note |
"""


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True
    )


class SyncContributionsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.ledger = self.dir / "contributions-ledger.md"
        self.ledger.write_text(LEDGER, encoding="utf-8")
        self.out = self.dir / "contributions.json"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def generate(self) -> dict:
        result = run("--ledger", str(self.ledger), "--out", str(self.out))
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(self.out.read_text(encoding="utf-8"))

    def test_summary_counts_every_status(self):
        payload = self.generate()
        self.assertEqual(payload["count"], 4)
        self.assertEqual(len(payload["attempts"]), 2, "only submitted attempts are public")
        self.assertEqual(
            payload["summary"],
            {"merged": 1, "closed": 0, "open": 1, "drafts": 1, "abandoned": 1},
        )

    def test_check_data_accepts_the_generated_file(self):
        self.generate()
        result = run("--check-data", "--out", str(self.out))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("data consistent", result.stdout)

    def test_check_data_rejects_a_tampered_summary(self):
        payload = self.generate()
        payload["summary"]["drafts"] += 1
        self.out.write_text(json.dumps(payload), encoding="utf-8")
        result = run("--check-data", "--out", str(self.out))
        self.assertEqual(result.returncode, 1)
        self.assertIn("more than the ledger", result.stderr)

    def test_check_data_rejects_a_public_row_the_summary_misses(self):
        payload = self.generate()
        payload["attempts"][0]["status_key"] = "merged"
        self.out.write_text(json.dumps(payload), encoding="utf-8")
        result = run("--check-data", "--out", str(self.out))
        self.assertEqual(result.returncode, 1)
        self.assertIn("summary.merged", result.stderr)

    def test_check_data_accepts_an_abandoned_row_with_a_pr_link(self):
        ledger = self.ledger.read_text(encoding="utf-8") + (
            "| 2026-12-21 | Scribe | owner/repo | #5 abandoned after a PR | abandoned "
            "| https://github.com/owner/repo/pull/5 | note |\n"
        )
        self.ledger.write_text(ledger, encoding="utf-8")
        payload = self.generate()
        self.assertEqual(payload["summary"]["abandoned"], 2)
        result = run("--check-data", "--out", str(self.out))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_check_still_needs_the_ledger(self):
        self.generate()
        result = run("--check", "--ledger", str(self.ledger), "--out", str(self.out))
        self.assertEqual(result.returncode, 0, result.stderr)
        missing = run("--check", "--ledger", str(self.dir / "nope.md"), "--out", str(self.out))
        self.assertEqual(missing.returncode, 2, "no ledger means the check cannot run")


if __name__ == "__main__":
    unittest.main()
