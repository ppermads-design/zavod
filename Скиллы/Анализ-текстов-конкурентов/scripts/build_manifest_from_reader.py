#!/usr/bin/env python3
"""Build a download-run manifest from pages captured by a platform reader tool.

Use this only when the runtime has no outbound HTTP (so ``download_pages.py``
cannot run) but a browser/reader tool can still return page text. You paste the
text into ``<host>/<slug>.md`` with the same YAML-ish frontmatter that
``download_pages.py`` writes, then run this helper to produce the per-page
``.metadata.json`` files and the ``manifest.json`` that
``analyze_ru_pages.py`` expects.

The output schema mirrors ``download_pages.py`` on purpose, so downstream
analysis code does not need to know which capture path produced the corpus.
Fields that only a real HTTP fetch can provide (``html_bytes``, ``http_status``)
stay null unless the frontmatter supplies them, and the manifest records the
capture method so nobody mistakes a reader capture for a scripted download.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Minsk")
REQUIRED = ("source_url", "title")
WORD_RE = re.compile(r"\b[\w-]+\b", flags=re.UNICODE)


def now_minsk() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Return (frontmatter dict, body). Values are read as JSON when possible."""
    if not text.startswith("---\n"):
        raise ValueError("file does not start with a frontmatter block")
    end = text.find("\n---", 4)
    if end < 0:
        raise ValueError("frontmatter block is not closed")
    raw = text[4:end]
    body = text[end + 4 :].lstrip("\n")
    meta = {}
    for line in raw.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        value = value.strip()
        try:
            meta[key.strip()] = json.loads(value)
        except json.JSONDecodeError:
            meta[key.strip()] = value
    return meta, body


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True, help="Run directory containing <host>/*.md")
    parser.add_argument("--as-of-date", help="Date-only override (YYYY-MM-DD) for fetched_at when frontmatter has none")
    parser.add_argument("--note", help="Free-form note stored in the manifest")
    args = parser.parse_args()

    run_dir = Path(args.run_dir).expanduser().resolve()
    if not run_dir.is_dir():
        parser.error(f"not a directory: {run_dir}")
    fallback_stamp = args.as_of_date or now_minsk()
    if args.as_of_date:
        datetime.strptime(args.as_of_date, "%Y-%m-%d")

    results = []
    for md_path in sorted(run_dir.rglob("*.md")):
        if md_path.name.lower() in {"readme.md"}:
            continue
        text = md_path.read_text(encoding="utf-8")
        try:
            meta, body = parse_frontmatter(text)
        except ValueError as exc:
            print(f"skip {md_path.relative_to(run_dir)}: {exc}", file=sys.stderr)
            continue
        missing = [key for key in REQUIRED if not meta.get(key)]
        if missing:
            print(f"skip {md_path.relative_to(run_dir)}: missing {', '.join(missing)}", file=sys.stderr)
            continue
        chars = len(body)
        words = len(WORD_RE.findall(body))
        stamp = meta.get("fetched_at") or fallback_stamp
        metadata = {
            "source_url": meta["source_url"],
            "final_url": meta.get("final_url") or meta["source_url"],
            "canonical_url": meta.get("canonical_url"),
            "title": meta["title"],
            "meta_description": meta.get("meta_description"),
            "fetched_at": stamp,
            "timestamp_precision": meta.get("timestamp_precision")
            or ("date-only" if len(str(stamp)) == 10 else "seconds"),
            "timezone": "Europe/Minsk",
            "http_status": meta.get("http_status"),
            "content_type": meta.get("content_type", "text/html"),
            "fetch_method": "platform reader tool (text only; no HTML saved) + manual extraction cleanup",
            "html_bytes": None,
            "markdown_chars": chars,
            "markdown_words": words,
            "html_file": None,
            "markdown_file": md_path.name,
            "warning": meta.get("warning")
            or "Captured by a reader tool, not by download_pages.py: raw HTML is not stored and boilerplate removal is manual, so word counts differ from a scripted fetch.",
        }
        meta_path = md_path.with_name(md_path.stem + ".metadata.json")
        meta_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        results.append(
            {
                "source_url": meta["source_url"],
                "fetched_at": stamp,
                "status": "success",
                "title": meta["title"],
                "http_status": meta.get("http_status"),
                "final_url": metadata["final_url"],
                "content_type": metadata["content_type"],
                "html_bytes": None,
                "markdown_chars": chars,
                "markdown_words": words,
                "html_file": None,
                "markdown_file": md_path.relative_to(run_dir).as_posix(),
                "metadata_file": meta_path.relative_to(run_dir).as_posix(),
                "canonical_url": meta.get("canonical_url"),
                "capture_method": "reader-tool",
                "warning": metadata["warning"],
            }
        )

    if not results:
        parser.error("no pages with valid frontmatter found")

    manifest = {
        "run_at": args.as_of_date or now_minsk(),
        "timestamp_precision": "date-only" if args.as_of_date else "seconds",
        "timezone": "Europe/Minsk",
        "capture_method": "platform reader tool; download_pages.py could not run because the runtime blocks outbound HTTP",
        "requested_urls": [r["source_url"] for r in results],
        "pages_requested": len(results),
        "pages_succeeded": len(results),
        "pages_failed": 0,
        "results": results,
        "note": args.note
        or "Reader-tool capture. Body text was copied from the reader output with navigation, footer and button blocks removed; raw HTML is not available.",
    }
    manifest_path = run_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    index_path = run_dir / "pages.csv"
    with index_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["source_url", "title", "markdown_file", "markdown_chars", "markdown_words"])
        for row in results:
            writer.writerow([row["source_url"], row["title"], row["markdown_file"], row["markdown_chars"], row["markdown_words"]])

    print(json.dumps({"manifest": str(manifest_path), "pages": len(results), "index": str(index_path)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
