#!/usr/bin/env python3
"""Audit public/ for HTML validity, CSP safety, jargon removal, assets, and Safari compatibility."""
from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "public"

BANNED_TOKENS = [
    "EXAMINE",
    "BODY.PEEK",
    "PERMANENTFLAGS",
    "UIDPLUS",
    "bubblewrap",
    "network_mode",
    "pgvector",
    "basic_session",
    "forward_auth",
    "local_single_user",
    "flag_only",
    "stdlib",
    "JSON-RPC",
    "SSRF",
    "RDAP",
    "CNAME",
    "127.0.0.1:8793",
    "dokimasia_cards",
    "\\Seen",
    "\\Flagged",
    "Message-ID",
    "guarded expunge",
    "Phase-1",
    "Agent Harness",
    "CONDSTORE",
    "outbox",
    "init_cli",
    "compose.yaml",
    "IMAP",
    "Tesseract",
    "OCR",
    "SPF",
    "DKIM",
    "DMARC",
    "A2A",
    "SearXNG",
]


class SiteHTMLAudit(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: set[str] = set()
        self.duplicate_ids: list[str] = []
        self.href_anchors: list[str] = []
        self.inline_violations: list[str] = []
        self.imgs: list[dict[str, str]] = []
        self.classes: set[str] = set()
        self.h1_outside_dialog = 0
        self.in_dialog = 0
        self.skip_text_depth = 0
        self.visible_chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag == "dialog":
            self.in_dialog += 1
        if tag in ("script", "style"):
            self.skip_text_depth += 1
            if tag == "style":
                self.inline_violations.append("inline <style> tag")
            if tag == "script" and "src" not in attr_map and attr_map.get("type") != "application/ld+json":
                self.inline_violations.append("inline executable <script> tag")
        if tag == "h1" and self.in_dialog == 0:
            self.h1_outside_dialog += 1
        for k, v in attrs:
            if k == "style":
                self.inline_violations.append(f"style= attribute on <{tag}>")
            if k.startswith("on"):
                self.inline_violations.append(f"{k}= attribute on <{tag}>")
        cls = attr_map.get("class")
        if cls:
            self.classes.update(cls.split())
        el_id = attr_map.get("id")
        if el_id:
            if el_id in self.ids:
                self.duplicate_ids.append(el_id)
            self.ids.add(el_id)
        href = attr_map.get("href")
        if href and href.startswith("#") and len(href) > 1:
            self.href_anchors.append(href[1:])
        if tag == "img":
            self.imgs.append({k: (v or "") for k, v in attrs})
        alt = attr_map.get("alt")
        if alt:
            self.visible_chunks.append(alt)

    def handle_endtag(self, tag: str) -> None:
        if tag == "dialog" and self.in_dialog > 0:
            self.in_dialog -= 1
        if tag in ("script", "style") and self.skip_text_depth > 0:
            self.skip_text_depth -= 1

    def handle_data(self, data: str) -> None:
        if self.skip_text_depth == 0:
            self.visible_chunks.append(data)


def read_png_size(path: Path) -> tuple[int, int]:
    header = path.read_bytes()[:24]
    if header[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Not a PNG file: {path}")
    return struct.unpack(">II", header[16:24])


def main() -> int:
    errors: list[str] = []

    index_path = SITE / "index.html"
    if not index_path.exists():
        print(f"AUDIT FAILED:\n  - Missing {index_path}")
        return 1

    index_html = index_path.read_text(encoding="utf-8")
    parser = SiteHTMLAudit()
    parser.feed(index_html)

    if parser.h1_outside_dialog != 1:
        errors.append(f"Expected 1 main <h1> outside dialog, found {parser.h1_outside_dialog}")
    if parser.duplicate_ids:
        errors.append(f"Duplicate element IDs: {parser.duplicate_ids}")
    if parser.inline_violations:
        errors.append(f"Inline CSP violations: {parser.inline_violations}")
    if "reveal" in parser.classes:
        errors.append("Unexpected .reveal class found in index.html")

    for anchor in parser.href_anchors:
        if anchor not in parser.ids:
            errors.append(f"Broken internal anchor #{anchor}")

    visible_text = " ".join(parser.visible_chunks)
    for token in BANNED_TOKENS:
        if re.search(rf"(?<![A-Za-z0-9]){re.escape(token)}(?![A-Za-z0-9])", visible_text):
            errors.append(f"Found banned jargon token in visible text: {token!r}")

    for m in re.finditer(r'<script type="application/ld\+json">(.*?)</script>', index_html, re.S):
        for token in BANNED_TOKENS:
            if re.search(rf"(?<![A-Za-z0-9]){re.escape(token)}(?![A-Za-z0-9])", m.group(1)):
                errors.append(f"Found banned jargon token in JSON-LD: {token!r}")

    expected_shots = [
        "portal-overview",
        "portal-mail-stream",
        "portal-investigations",
        "portal-statistics",
        "portal-investigator-metrics",
        "portal-mailbox-baselines",
    ]
    for stem in expected_shots:
        png = SITE / "assets/images" / f"{stem}.png"
        webp = SITE / "assets/images" / f"{stem}.webp"
        if not png.exists() or not webp.exists():
            errors.append(f"Missing screenshot asset for {stem}")
            continue
        w, h = read_png_size(png)
        matched = [img for img in parser.imgs if img.get("src", "").endswith(f"{stem}.png")]
        if not matched:
            errors.append(f"Screenshot {stem}.png not referenced in index.html")
        for img in matched:
            if img.get("width") != str(w) or img.get("height") != str(h):
                errors.append(f"Dimension mismatch on {stem}: HTML {img.get('width')}x{img.get('height')} != {w}x{h}")

    css_text = (SITE / "assets/styles.css").read_text(encoding="utf-8")
    if "animation-timeline: view()" in css_text or "gentle-rise" in css_text or ".reveal" in css_text:
        errors.append("Scroll-driven .reveal / animation-timeline: view() opacity fade must not be present in styles.css")

    js_text = (SITE / "assets/site.js").read_text(encoding="utf-8")
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", ".style."):
        if sink in js_text:
            errors.append(f"Forbidden sink/mutation {sink!r} found in site.js")

    headers_path = SITE / "_headers"
    if not headers_path.exists():
        errors.append("Missing public/_headers")
    else:
        headers_text = headers_path.read_text(encoding="utf-8")
        for req_header in ("Content-Security-Policy:", "Strict-Transport-Security:"):
            if req_header not in headers_text:
                errors.append(f"Missing {req_header} in public/_headers")

    jsonld_ver = re.search(r'"softwareVersion"\s*:\s*"([^"]+)"', index_html)
    visible_ver = re.search(r"Release v([0-9]+\.[0-9]+\.[0-9]+)", visible_text)
    if not jsonld_ver:
        errors.append("Missing JSON-LD softwareVersion in index.html")
    if not visible_ver:
        errors.append("Missing visible 'Release vX.Y.Z' text in index.html")
    if jsonld_ver and visible_ver and jsonld_ver.group(1) != visible_ver.group(1):
        errors.append(
            f"Version mismatch: JSON-LD softwareVersion={jsonld_ver.group(1)!r} != Release v{visible_ver.group(1)}"
        )

    if errors:
        print("AUDIT FAILED:")
        for err in errors:
            print(f"  - {err}")
        return 1

    print("ALL AUDITS PASSED!")
    print(
        f"Verified {len(expected_shots)} portal screenshot pairs, {len(parser.ids)} unique IDs, "
        f"{len(parser.href_anchors)} anchors, 0 jargon leaks, 0 CSP sink violations, and 0 scroll-reveal traps."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
