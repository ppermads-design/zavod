#!/usr/bin/env python3
"""Download explicitly supplied public HTML pages and create Markdown extracts.

No API key, Firecrawl account, or browser profile is used. This is a small
static-page helper; use a configured browser/reader tool for JS-heavy pages.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import re
import socket
import sys
import time
from datetime import datetime
from html import unescape
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, NavigableString, Tag

TZ = ZoneInfo("Europe/Minsk")
MAX_BYTES = 25 * 1024 * 1024
USER_AGENT = "Mozilla/5.0 (compatible; CompetitorPageResearch/1.0)"
SKIP_TAGS = {"script", "style", "noscript", "template", "svg", "iframe", "canvas", "nav", "footer", "form", "button"}
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
BLOCK_TAGS = {"body", "main", "article", "section", "div", "header", "ul", "ol", "blockquote"}


def now_minsk() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def validate_public_http_url(url: str) -> None:
    p = urlparse(url)
    if p.scheme not in {"http", "https"} or not p.hostname:
        raise ValueError("URL must use http:// or https:// and include a hostname")
    if p.username or p.password:
        raise ValueError("URLs containing usernames/passwords are not accepted")
    host = p.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".local"):
        raise ValueError("Local/internal hostnames are not accepted")
    try:
        addresses = {r[4][0] for r in socket.getaddrinfo(host, None)}
    except OSError as exc:
        raise ValueError(f"Could not resolve host: {exc}") from exc
    if not addresses:
        raise ValueError("Hostname resolved to no addresses")
    for value in addresses:
        ip = ipaddress.ip_address(value)
        if not ip.is_global:
            raise ValueError(f"Non-public IP target is not allowed: {value}")


class SafeRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_public_http_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def squash(s: str) -> str:
    return re.sub(r"\s+", " ", unescape(s or "")).strip()


def inline_md(node, base_url: str) -> str:
    if isinstance(node, NavigableString):
        return str(node)
    if not isinstance(node, Tag):
        return ""
    name = (node.name or "").lower()
    if name in SKIP_TAGS:
        return ""
    if name == "br":
        return "\n"
    if name == "img":
        alt = squash(node.get("alt", ""))
        src = node.get("src") or node.get("data-src") or ""
        if src.startswith("data:"):
            return alt
        return f"![{alt or 'image'}]({urljoin(base_url, src)})" if src else (alt or "")
    inner = "".join(inline_md(child, base_url) for child in node.children)
    inner = re.sub(r"\s+", " ", inner).strip()
    if name in {"strong", "b"} and inner:
        return f"**{inner}**"
    if name in {"em", "i"} and inner:
        return f"*{inner}*"
    if name == "a" and inner:
        href = node.get("href", "").strip()
        full = urljoin(base_url, href) if href else ""
        if full.startswith(("http://", "https://")):
            return f"[{inner}]({full})"
        return inner
    return inner


def render_md(node, base_url: str) -> str:
    if isinstance(node, NavigableString):
        return str(node)
    if not isinstance(node, Tag):
        return ""
    name = (node.name or "").lower()
    if name in SKIP_TAGS:
        return ""
    if name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
        text = squash(inline_md(node, base_url))
        return f"\n\n{'#' * int(name[1])} {text}\n\n" if text else ""
    if name == "p":
        text = squash(inline_md(node, base_url))
        return f"\n\n{text}\n\n" if text else ""
    if name == "li":
        text = squash(inline_md(node, base_url))
        # Preserve nested list text without duplicating it through inline_md.
        nested = "".join(render_md(c, base_url) for c in node.find_all(["ul", "ol"], recursive=False))
        return (f"\n- {text}\n" if text else "") + nested
    if name == "blockquote":
        text = squash(inline_md(node, base_url))
        return f"\n\n> {text}\n\n" if text else ""
    if name == "table":
        rows = []
        for tr in node.find_all("tr"):
            cells = [squash(inline_md(td, base_url)) for td in tr.find_all(["th", "td"], recursive=False)]
            if cells:
                rows.append("| " + " | ".join(cells) + " |")
        return "\n\n" + "\n".join(rows) + "\n\n" if rows else ""
    if name in {"ul", "ol"}:
        return "\n" + "".join(render_md(child, base_url) for child in node.find_all("li", recursive=False)) + "\n"
    if name in BLOCK_TAGS:
        return "\n" + "".join(render_md(child, base_url) for child in node.children) + "\n"
    return inline_md(node, base_url)


def clean_markdown(text: str) -> str:
    artifact = re.compile(r"^(?:T\d+|t\d+|nominify .+|Start (?:Top Header|Bottom Header|About Area|testimonials end)|End Top Header|END(?:: .*| Header)?|Navigation|end About|Stert Add area|start testimonial carousel|\.entry-header|Menu)$", re.I)
    lines = [re.sub(r"</?[a-zA-Z][^>]*>", "", line.strip()) for line in text.replace("\r", "").split("\n")]
    out = []
    blank = 0
    for line in lines:
        line = line.strip()
        if not line or artifact.match(line):
            blank += 1
            if blank <= 1 and out:
                out.append("")
            continue
        out.append(line)
        blank = 0
    return "\n".join(out).strip() + "\n"


def page_slug(url: str) -> str:
    p = urlparse(url)
    path = p.path.strip("/")
    stem = re.sub(r"[^a-zA-Z0-9._-]+", "-", path.replace("/", "--")).strip("-._")
    return stem[:80] or "home"


def read_urls(args) -> list[str]:
    values = list(args.url or [])
    if args.urls_file:
        for line in Path(args.urls_file).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                values.append(line)
    deduped = []
    seen = set()
    for value in values:
        if value not in seen:
            seen.add(value)
            deduped.append(value)
    return deduped


def fetch_one(url: str, out_root: Path, run_stamp: str) -> dict:
    result = {"source_url": url, "fetched_at": run_stamp, "status": "error"}
    try:
        validate_public_http_url(url)
        opener = build_opener(SafeRedirectHandler())
        request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5"})
        with opener.open(request, timeout=30) as response:
            status = response.status
            final_url = response.geturl()
            content_type = response.headers.get("Content-Type", "")
            data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            data = data[:MAX_BYTES]
            result["warning"] = f"Response exceeded {MAX_BYTES} bytes; saved first {MAX_BYTES} bytes only."
        result.update({"http_status": status, "final_url": final_url, "content_type": content_type, "html_bytes": len(data)})
        if status < 200 or status >= 300:
            result["error"] = f"HTTP {status}"
            return result
        if "html" not in content_type.lower():
            result["error"] = f"Non-HTML content type: {content_type}"
            return result
        validate_public_http_url(final_url)
        soup = BeautifulSoup(data, "html.parser")
        title = squash(soup.title.get_text(" ", strip=True) if soup.title else "")
        desc_tag = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
        description = squash(desc_tag.get("content", "")) if desc_tag else ""
        canonical_tag = soup.find("link", rel=lambda x: x and "canonical" in x)
        canonical = urljoin(final_url, canonical_tag.get("href", "")) if canonical_tag else ""
        for tag in soup.find_all(list(SKIP_TAGS)):
            tag.decompose()
        for tag in soup.select('[aria-hidden="true"]'):
            tag.decompose()
        root = soup.find("main") or soup.find("article") or soup.find(id="allrecords") or soup.body or soup
        body_md = clean_markdown(render_md(root, final_url))
        if not body_md.strip():
            body_md = clean_markdown(squash(root.get_text(" ", strip=True)))
        chars = len(body_md)
        words = len(re.findall(r"\b[\w-]+\b", body_md, flags=re.UNICODE))
        stamp = run_stamp
        host = (urlparse(final_url).hostname or "unknown-host").lower()
        folder = out_root / host
        folder.mkdir(parents=True, exist_ok=True)
        slug = page_slug(final_url)
        html_path = folder / f"{slug}.html"
        md_path = folder / f"{slug}.md"
        meta_path = folder / f"{slug}.metadata.json"
        html_path.write_bytes(data)
        front = (
            "---\n"
            f"source_url: {json.dumps(url, ensure_ascii=False)}\n"
            f"final_url: {json.dumps(final_url, ensure_ascii=False)}\n"
            f"title: {json.dumps(title, ensure_ascii=False)}\n"
            f"fetched_at: {json.dumps(stamp)}\n"
            f"http_status: {status}\n"
            "extraction: static-http + BeautifulSoup\n"
            "---\n\n"
        )
        md_path.write_text(front + body_md, encoding="utf-8")
        metadata = {
            "source_url": url,
            "final_url": final_url,
            "canonical_url": canonical or None,
            "title": title,
            "meta_description": description,
            "fetched_at": stamp,
            "timestamp_precision": "date-only" if len(stamp) == 10 else "seconds",
            "timezone": "Europe/Minsk",
            "http_status": status,
            "content_type": content_type,
            "fetch_method": "urllib static HTTP; BeautifulSoup HTML-to-Markdown extraction",
            "html_bytes": len(data),
            "markdown_chars": chars,
            "markdown_words": words,
            "html_file": html_path.name,
            "markdown_file": md_path.name,
            "warning": result.get("warning"),
        }
        meta_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        result.update({"status": "success", "title": title, "markdown_chars": chars, "markdown_words": words,
                       "html_file": html_path.relative_to(out_root).as_posix(),
                       "markdown_file": md_path.relative_to(out_root).as_posix(),
                       "metadata_file": meta_path.relative_to(out_root).as_posix(),
                       "canonical_url": canonical or None})
        if chars < 300:
            result["warning"] = (result.get("warning", "") + " Extracted body is short; validate with a browser reader.").strip()
        return result
    except HTTPError as exc:
        result.update({"http_status": exc.code, "error": f"HTTP {exc.code}: {exc.reason}"})
        return result
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", action="append", help="Explicit public page URL; may be repeated")
    parser.add_argument("--urls-file", help="UTF-8 text file, one URL per line; # lines are comments")
    parser.add_argument("--out", required=True, help="Run output directory")
    parser.add_argument("--delay", type=float, default=1.5, help="Seconds between requests (default: 1.5)")
    parser.add_argument("--as-of-date", help="Optional date-only override (YYYY-MM-DD), useful when the runtime clock differs from the project's authoritative local date")
    args = parser.parse_args()
    urls = read_urls(args)
    if not urls:
        parser.error("Provide at least one --url or --urls-file")
    if args.as_of_date:
        try:
            datetime.strptime(args.as_of_date, "%Y-%m-%d")
        except ValueError:
            parser.error("--as-of-date must be YYYY-MM-DD")
        run_stamp = args.as_of_date
    else:
        run_stamp = now_minsk()
    out_root = Path(args.out).expanduser().resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    results = []
    for index, url in enumerate(urls):
        if index:
            time.sleep(max(0, args.delay))
        results.append(fetch_one(url, out_root, run_stamp))
    manifest = {
        "run_at": run_stamp,
        "timestamp_precision": "date-only" if args.as_of_date else "seconds",
        "timezone": "Europe/Minsk",
        "requested_urls": urls,
        "pages_requested": len(urls),
        "pages_succeeded": sum(r.get("status") == "success" for r in results),
        "pages_failed": sum(r.get("status") != "success" for r in results),
        "results": results,
        "note": "Static HTTP only. A browser/JS fallback may be required for dynamic or blocked pages.",
    }
    manifest_path = out_root / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"manifest": str(manifest_path), "pages_succeeded": manifest["pages_succeeded"],
                      "pages_failed": manifest["pages_failed"], "results": results}, ensure_ascii=False, indent=2))
    return 0 if manifest["pages_failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
