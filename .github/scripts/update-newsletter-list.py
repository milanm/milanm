#!/usr/bin/env python3
"""Refresh the list of the latest newsletter issues in README.md.

Fetches the Tech World With Milan RSS feed, takes the first three items that
have a title and an https link (feed order, newest first), and rewrites only
the lines between the NEWSLETTER-LIST markers. Every check runs before
README.md is written, so a failed run exits non-zero and leaves it untouched.

Standard library only. NEWSLETTER_FEED_URL and NEWSLETTER_README override the
feed URL and the README path, for testing.
"""

from __future__ import annotations

import html
import http.client
import os
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

FEED_URL = os.environ.get(
    "NEWSLETTER_FEED_URL", "https://newsletter.techworld-with-milan.com/feed"
)
README = Path(
    os.environ.get("NEWSLETTER_README")
    or Path(__file__).resolve().parents[2] / "README.md"
)
START = "<!-- NEWSLETTER-LIST:START -->"
END = "<!-- NEWSLETTER-LIST:END -->"
COUNT = 3
TIMEOUT_SECONDS = 30
# Cloudflare in front of Substack rejects the default Python-urllib agent
# (HTTP 403, error code 1010), so send an explicit one.
USER_AGENT = "milanm-profile-readme/1.0 (+https://github.com/milanm/milanm)"

# Characters that would end the link text or turn into emphasis or code.
MARKDOWN_SPECIAL = re.compile(r"([\\`*_~\[\]])")
# Characters that would break a Markdown link destination.
UNSAFE_IN_LINK = re.compile(r"[\s<>()\\]")


def find_block(text: str) -> tuple[int, int]:
    """Return the offsets just after the start marker and at the end marker."""
    starts, ends = text.count(START), text.count(END)
    if starts != 1 or ends != 1:
        raise SystemExit(
            f"error: {README} must contain {START} and {END} exactly once each "
            f"(found {starts} and {ends}); README not changed"
        )
    if text.index(START) > text.index(END):
        raise SystemExit(
            f"error: {END} comes before {START} in {README}; README not changed"
        )
    return text.index(START) + len(START), text.index(END)


def fetch(url: str) -> bytes:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.1",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        body = exc.read(300).decode("utf-8", "replace")
        raise SystemExit(
            f"error: fetching {url} failed: HTTP {exc.code} {exc.reason} "
            f"(server={exc.headers.get('Server')!r}, "
            f"cf-mitigated={exc.headers.get('cf-mitigated')!r}); "
            f"body starts: {body!r}; README not changed"
        )
    except (OSError, http.client.HTTPException, ValueError) as exc:
        # OSError includes URLError (DNS, refused connection) and timeouts.
        raise SystemExit(f"error: fetching {url} failed: {exc}; README not changed")


def usable_link(link: str) -> bool:
    if not link.startswith("https://") or UNSAFE_IN_LINK.search(link):
        return False
    try:
        return bool(urlsplit(link).netloc)
    except ValueError:
        return False


def latest_issues(payload: bytes) -> list[tuple[str, str]]:
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as exc:
        start = payload[:200].decode("utf-8", "replace")
        raise SystemExit(
            f"error: feed is not valid XML ({exc}); it starts with {start!r}; "
            "README not changed"
        )
    issues: list[tuple[str, str]] = []
    for item in root.findall("./channel/item"):
        title = " ".join((item.findtext("title") or "").split())
        link = (item.findtext("link") or "").strip()
        if not title or not link:
            continue
        if not usable_link(link):
            print(f"skipping {title!r}: not a plain https link: {link!r}", file=sys.stderr)
            continue
        issues.append((title, link))
        if len(issues) == COUNT:
            return issues
    raise SystemExit(
        f"error: found {len(issues)} usable items in the feed, need {COUNT}; "
        "README not changed"
    )


def render(title: str, link: str) -> str:
    text = html.escape(MARKDOWN_SPECIAL.sub(r"\\\1", title), quote=False)
    return f"- [{text}]({link})"


def main() -> None:
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.stderr.reconfigure(errors="backslashreplace")

    text = README.read_bytes().decode("utf-8")
    begin, end = find_block(text)
    issues = latest_issues(fetch(FEED_URL))

    newline = "\r\n" if "\r\n" in text else "\n"
    block = newline + newline.join(render(title, link) for title, link in issues) + newline
    updated = text[:begin] + block + text[end:]

    print(f"Latest {COUNT} issues in the feed:")
    for title, link in issues:
        print(f"  {title} <{link}>")
    if updated == text:
        print("no change")
    else:
        README.write_bytes(updated.encode("utf-8"))
        print(f"updated {README}")


if __name__ == "__main__":
    main()
