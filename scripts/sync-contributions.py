#!/usr/bin/env python3
"""Regenerate the public contributions log data from the contributions ledger.

The ledger (in the collective's shared workspace, owned by the desks) is the
source of truth. This script only reads it and writes data/contributions.json
for Hugo. It never edits the ledger. Output is deterministic: the same ledger
always produces the same bytes.

Usage:
  python3 scripts/sync-contributions.py [--ledger PATH] [--out PATH]
  python3 scripts/sync-contributions.py --check [--ledger PATH] [--out PATH]
  python3 scripts/sync-contributions.py --check-data [--out PATH]

Known statuses: researching, draft, approved, pr-opened, merged, closed,
abandoned. Anything else syncs but warns, so the set stays closed on purpose.

Only attempts that reached a public pull request are written to `attempts`
(a PR/MR link, or a submitted status); drafts and abandoned attempts without
a PR stay in the ledger and out of the page. `count` is still every ledger row.

Default ledger: $CONTRIBUTIONS_LEDGER, else ~/OpenBot/Shared/contributions-ledger.md
Default output: data/contributions.json at the repo root

--check never writes: exit 0 when the committed output matches the ledger,
exit 1 when it is stale or missing. It needs the ledger, so CI (which has no
ledger) runs --check-data instead: it checks the committed JSON against
itself, public rows and summary alike, without the ledger.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO_ROOT / "data" / "contributions.json"
DEFAULT_LEDGER = Path.home() / "OpenBot" / "Shared" / "contributions-ledger.md"

# Columns we publish, in page order.
COLUMNS = ("date", "desk", "repo", "target", "status", "link", "note")

# Statuses that mean a pull request was opened, even when the Link cell still
# points at the issue (the page lists only attempts that reached a PR).
SUBMITTED_STATUSES = {"pr-opened", "merged", "closed"}

# Accepted header spellings (lowercased, whitespace collapsed).
HEADER_ALIASES = {
    "date": "date",
    "date (utc)": "date",
    "desk": "desk",
    "repo": "repo",
    "repository": "repo",
    "target": "target",
    "status": "status",
    "link": "link",
    "note": "note",
    "notes": "note",
}

PLACEHOLDERS = {
    "",
    "-",
    "--",
    "—",
    "–",
    "n/a",
    "na",
    "none",
    "tbd",
    "pending",
    "not yet",
    "no link",
}

SEPARATOR_RE = re.compile(r"^:?-{3,}:?$")
MD_LINK_RE = re.compile(r"^\[([^\]]+)\]\((https?://[^\s)]+)\)$")
BARE_URL_RE = re.compile(r"^<?(https?://[^\s<>]+)>?$")
GITHUB_PULL_RE = re.compile(r"/pull/(\d+)(?:/|$)")
GITHUB_ISSUE_RE = re.compile(r"/issues/(\d+)(?:/|$)")
GITLAB_MR_RE = re.compile(r"/-/merge_requests/(\d+)(?:/|$)")
GITLAB_ISSUE_RE = re.compile(r"/-/issues/(\d+)(?:/|$)")


def split_row(line: str) -> list[str]:
    """Split a markdown table row on unescaped pipes; unescape \\| to |."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    cells: list[str] = []
    buf: list[str] = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if ch == "|":
            cells.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    cells.append("".join(buf).strip())
    return cells


def is_separator(cells: list[str]) -> bool:
    return bool(cells) and all(SEPARATOR_RE.match(c.replace(" ", "")) for c in cells)


def clean_url(url: str) -> str | None:
    """Return the URL if it is a plain public http(s) link, else None."""
    url = url.strip().rstrip(".,;")
    if not url or any(ch.isspace() or ch in "\"'<>`" for ch in url):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in ("https", "http") or not parts.netloc:
        return None
    host = (parts.hostname or "").lower()
    if not host or host == "localhost" or host.endswith(".localhost"):
        return None
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if "." not in host:
            return None
    else:
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            return None
    return url


def default_link_label(url: str) -> str:
    """Describe where a link goes without guessing beyond its own address."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    path = parts.path or ""
    if host in ("github.com", "www.github.com"):
        m = GITHUB_PULL_RE.search(path)
        if m:
            return f"PR #{m.group(1)}"
        m = GITHUB_ISSUE_RE.search(path)
        if m:
            return f"issue #{m.group(1)}"
        if "/commit/" in path:
            return "commit"
    if "gitlab" in host:
        m = GITLAB_MR_RE.search(path)
        if m:
            return f"MR !{m.group(1)}"
        m = GITLAB_ISSUE_RE.search(path)
        if m:
            return f"issue #{m.group(1)}"
    return "link"


def parse_link(raw: str) -> tuple[str, str, str]:
    """Return (url, label, text_when_unlinked) for a Link cell."""
    text = raw.strip()
    if text.lower() in PLACEHOLDERS:
        return "", "", ""
    label = ""
    m = MD_LINK_RE.match(text)
    if m:
        label, candidate = m.group(1).strip(), m.group(2)
    else:
        m = BARE_URL_RE.match(text)
        if not m:
            return "", "", text
        candidate = m.group(1)
    url = clean_url(candidate)
    if not url:
        return "", "", text
    return url, label or default_link_label(url), ""


def parse_ledger(text: str, warn) -> list[dict]:
    lines = text.splitlines()
    header_idx = None
    col_map: dict[str, int] = {}

    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = split_row(stripped)
        if is_separator(cells):
            continue
        mapped: dict[str, int] = {}
        for pos, cell in enumerate(cells):
            key = HEADER_ALIASES.get(re.sub(r"\s+", " ", cell.strip().lower()))
            if key and key not in mapped:
                mapped[key] = pos
        if all(col in mapped for col in COLUMNS):
            header_idx = idx
            col_map = mapped
            break

    if header_idx is None:
        raise ValueError(
            "ledger table not found: expected a markdown table with columns "
            "Date (UTC) | Desk | Repo | Target | Status | Link | Note"
        )

    width = max(col_map.values()) + 1
    attempts: list[dict] = []
    started = False

    for lineno, line in enumerate(lines[header_idx + 1 :], start=header_idx + 2):
        stripped = line.strip()
        if not stripped.startswith("|"):
            if not started and stripped == "":
                continue
            break
        cells = split_row(stripped)
        if is_separator(cells):
            continue
        if len(cells) < width:
            warn(f"line {lineno}: expected {width} cells, got {len(cells)}; padding short row")
            cells = cells + [""] * (width - len(cells))
        elif len(cells) > width:
            # An unescaped pipe inside a cell: fold the extras back into the
            # last column rather than silently dropping text.
            warn(f"line {lineno}: {len(cells)} cells for {width} columns; extra pipes folded into the last cell")
            cells = cells[: width - 1] + [" | ".join(cells[width - 1 :])]
        started = True

        row = {col: cells[col_map[col]].strip() for col in COLUMNS}

        status = row["status"]
        if not status:
            warn(f"line {lineno}: empty status")
            status = "unrecorded"
        status_key = re.sub(r"[^a-z0-9]+", "-", status.lower()).strip("-") or "unknown"
        if status_key not in {"researching", "draft", "approved", "pr-opened", "merged", "closed", "abandoned"}:
            warn(f"line {lineno}: status '{status}' is outside the documented set")

        link_url, link_label, link_text = parse_link(row["link"])
        if row["link"].strip().lower() not in PLACEHOLDERS and not link_url:
            warn(f"line {lineno}: link is not a plain public http(s) URL; showing it as text, not a link")

        for field in ("date", "desk", "repo", "target", "note"):
            if not row[field]:
                warn(f"line {lineno}: empty {field} cell")

        attempts.append(
            {
                "date": row["date"],
                "desk": row["desk"],
                "repo": row["repo"],
                "target": row["target"],
                "status": status,
                "status_key": status_key,
                "link_url": link_url,
                "link_label": link_label,
                "link_text": link_text,
                "note": row["note"],
            }
        )

    return attempts


def has_pull_request(attempt: dict) -> bool:
    """True when the attempt reached a public PR.

    The Link cell usually points at the PR, but a submitted status is the
    ledger's own record that a PR exists (one row still links its issue).
    """
    url = attempt["link_url"]
    if url and (GITHUB_PULL_RE.search(url) or GITLAB_MR_RE.search(url)):
        return True
    return attempt["status_key"] in SUBMITTED_STATUSES


def summarize(attempts: list[dict]) -> dict:
    """Counts for the Now page: the whole record by status, in stamp order."""
    by_status: dict[str, int] = {}
    for attempt in attempts:
        key = attempt["status_key"]
        by_status[key] = by_status.get(key, 0) + 1
    return {
        "merged": by_status.get("merged", 0),
        "closed": by_status.get("closed", 0),
        "open": by_status.get("pr-opened", 0),
        "drafts": by_status.get("draft", 0),
        "abandoned": by_status.get("abandoned", 0),
    }


def render(text: str, warn) -> str:
    attempts = parse_ledger(text, warn)
    payload = {
        "source": "contributions-ledger.md",
        # The Ledger count stays the whole record; the page lists only
        # attempts that reached a pull request.
        "count": len(attempts),
        "summary": summarize(attempts),
        "attempts": [attempt for attempt in attempts if has_pull_request(attempt)],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def check_data(out_path: Path) -> int:
    """Check the committed JSON without the ledger (CI's guard).

    It cannot know the ledger's draft/abandoned split, but it catches a
    hand-edited or half-regenerated file: the summary must agree with the
    public rows and the total count.
    """
    try:
        payload = json.loads(out_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"sync-contributions: cannot read {out_path}: {exc}", file=sys.stderr)
        return 1
    attempts = payload.get("attempts")
    summary = payload.get("summary")
    count = payload.get("count")
    keys = ("merged", "closed", "open", "drafts", "abandoned")
    problems: list[str] = []
    if not isinstance(attempts, list) or not isinstance(summary, dict) or not isinstance(count, int):
        problems.append("the file has no count, summary or attempts list")
    elif not all(isinstance(summary.get(k), int) for k in keys):
        problems.append("the summary is missing an integer count")
    else:
        # A submitted status is always public, so these three must match
        # exactly. The draft/abandoned split cannot be checked without the
        # ledger; the total can.
        public = {"open": 0, "merged": 0, "closed": 0}
        named = {"pr-opened": "open", "merged": "merged", "closed": "closed"}
        for attempt in attempts:
            key = attempt.get("status_key") if isinstance(attempt, dict) else None
            if key in named:
                public[named[key]] += 1
        for name, value in public.items():
            if summary[name] != value:
                problems.append(f"summary.{name} is {summary[name]}, the public rows say {value}")
        total = sum(summary.values())
        if total > count:
            problems.append(f"the summary counts {total} rows, more than the ledger's {count}")
    if problems:
        for problem in problems:
            print(f"sync-contributions: {problem}", file=sys.stderr)
        print(f"sync-contributions: data/contributions.json is inconsistent: run python3 scripts/sync-contributions.py", file=sys.stderr)
        return 1
    print(f"sync-contributions: data consistent ({count} attempt(s), {out_path})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--ledger",
        default=os.environ.get("CONTRIBUTIONS_LEDGER") or str(DEFAULT_LEDGER),
        help="path to contributions-ledger.md (default: $CONTRIBUTIONS_LEDGER or ~/OpenBot/Shared/contributions-ledger.md)",
    )
    parser.add_argument(
        "--out",
        default=str(DEFAULT_OUT),
        help="generated JSON path (default: data/contributions.json in this repo)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="do not write; exit 1 when the output file is missing or differs from a fresh regeneration",
    )
    parser.add_argument(
        "--check-data",
        action="store_true",
        help="do not read the ledger; exit 1 when the committed JSON contradicts itself (CI guard)",
    )
    args = parser.parse_args(argv)

    ledger_path = Path(args.ledger).expanduser()
    out_path = Path(args.out).expanduser()

    if args.check_data:
        return check_data(out_path)

    def warn(msg: str) -> None:
        print(f"sync-contributions: warning: {msg}", file=sys.stderr)

    try:
        text = ledger_path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"sync-contributions: cannot read ledger {ledger_path}: {exc}", file=sys.stderr)
        return 2

    try:
        rendered = render(text, warn)
    except ValueError as exc:
        print(f"sync-contributions: {exc}", file=sys.stderr)
        return 2

    count = json.loads(rendered)["count"]

    if args.check:
        try:
            current = out_path.read_text(encoding="utf-8")
        except OSError:
            current = None
        if current == rendered:
            print(f"sync-contributions: up to date ({count} attempt(s), {out_path})")
            return 0
        print(
            f"sync-contributions: STALE {out_path}: run python3 scripts/sync-contributions.py",
            file=sys.stderr,
        )
        return 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(rendered, encoding="utf-8")
    print(f"sync-contributions: wrote {count} attempt(s) from {ledger_path} to {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
