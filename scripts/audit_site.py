#!/usr/bin/env python3
"""Audit public/ for HTML validity, CSP safety, jargon removal, assets, and Safari compatibility."""
from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import json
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


def audit_html_page(page_path: Path, errors: list[str], *, check_jargon: bool = True) -> tuple[SiteHTMLAudit, str, str]:
    rel = page_path.relative_to(SITE)
    html_text = page_path.read_text(encoding="utf-8")
    parser = SiteHTMLAudit()
    parser.feed(html_text)

    if parser.h1_outside_dialog != 1:
        errors.append(f"{rel}: Expected 1 main <h1> outside dialog, found {parser.h1_outside_dialog}")
    if parser.duplicate_ids:
        errors.append(f"{rel}: Duplicate element IDs: {parser.duplicate_ids}")
    if parser.inline_violations:
        errors.append(f"{rel}: Inline CSP violations: {parser.inline_violations}")
    if "reveal" in parser.classes:
        errors.append(f"{rel}: Unexpected .reveal class found")

    for anchor in parser.href_anchors:
        if anchor not in parser.ids:
            errors.append(f"{rel}: Broken internal anchor #{anchor}")

    visible_text = " ".join(parser.visible_chunks)
    if check_jargon:
        for token in BANNED_TOKENS:
            if re.search(rf"(?<![A-Za-z0-9]){re.escape(token)}(?![A-Za-z0-9])", visible_text):
                errors.append(f"{rel}: Found banned jargon token in visible text: {token!r}")

    for idx, m in enumerate(re.finditer(r'<script type="application/ld\+json">(.*?)</script>', html_text, re.S), 1):
        raw_ld = m.group(1)
        try:
            json.loads(raw_ld)
        except json.JSONDecodeError as exc:
            errors.append(f"{rel}: Invalid JSON-LD block #{idx}: {exc}")
        if check_jargon:
            for token in BANNED_TOKENS:
                if re.search(rf"(?<![A-Za-z0-9]){re.escape(token)}(?![A-Za-z0-9])", raw_ld):
                    errors.append(f"{rel}: Found banned jargon token in JSON-LD: {token!r}")

    if 'type="text/markdown"' not in html_text:
        errors.append(f"{rel}: Missing <link rel=\"alternate\" type=\"text/markdown\"> discovery link")

    return parser, html_text, visible_text


def main() -> int:
    errors: list[str] = []

    pages = [SITE / "index.html", SITE / "compare/index.html", SITE / "contact/index.html"]
    missing = [p for p in pages if not p.exists()]
    if missing:
        print("AUDIT FAILED:")
        for p in missing:
            print(f"  - Missing {p}")
        return 1

    index_parser, index_html, index_visible = audit_html_page(pages[0], errors)
    compare_parser, _, _ = audit_html_page(pages[1], errors)
    contact_parser, contact_html, _ = audit_html_page(pages[2], errors)

    if 'type="file"' in contact_html.lower() or "multipart/form-data" in contact_html.lower():
        errors.append("contact/index.html: Attachments must stay disabled (no file input or multipart/form-data)")
    if 'action="/api/contact"' not in contact_html or 'method="POST"' not in contact_html:
        errors.append("contact/index.html: Contact form must POST to /api/contact")

    # Audit generated docs HTML pages & Markdown mirrors
    docs_dir = SITE / "docs"
    doc_pages = sorted(docs_dir.rglob("index.html")) if docs_dir.is_dir() else []
    if not doc_pages:
        errors.append("Missing public/docs/index.html and docs subpages")
    doc_ids = 0
    doc_anchors = 0
    for dp in doc_pages:
        p_res, dp_html, _ = audit_html_page(dp, errors, check_jargon=False)
        doc_ids += len(p_res.ids)
        doc_anchors += len(p_res.href_anchors)
        # Verify internal /docs/... links resolve on disk
        for m in re.finditer(r'href="(/docs/[^"#?]+)', dp_html):
            target = m.group(1)
            local = SITE / target.lstrip("/")
            if target.endswith("/"):
                if not (local / "index.html").is_file():
                    errors.append(f"{dp.relative_to(SITE)}: Broken local docs link {target}")
            elif not local.is_file():
                errors.append(f"{dp.relative_to(SITE)}: Broken local docs file link {target}")
        # Ensure Mermaid diagrams are rendered as SVG figures, not bare code blocks
        stripped_src = re.sub(r'<details class="doc-diagram-source">.*?</details>', "", dp_html, flags=re.S)
        if 'data-lang="mermaid"' in stripped_src:
            errors.append(f"{dp.relative_to(SITE)}: Raw unrendered Mermaid code block found outside .doc-diagram-source")
        for m in re.finditer(r'(?:src|srcset)="(/assets/diagrams/[^"]+\.svg)"', dp_html):
            svg_rel = m.group(1)
            svg_path = SITE / svg_rel.lstrip("/")
            if not svg_path.is_file():
                errors.append(f"{dp.relative_to(SITE)}: Missing diagram SVG {svg_rel}")
            elif "<foreignObject" in svg_path.read_text(encoding="utf-8"):
                errors.append(f"{svg_rel}: Diagram SVG must not contain <foreignObject> (use pure SVG labels)")

    for agent_file in ("llms.txt", "llms-full.txt"):
        af = SITE / agent_file
        if not af.is_file() or af.stat().st_size == 0:
            errors.append(f"Missing or empty public/{agent_file}")

    md_mirrors = sorted(docs_dir.glob("*.md")) if docs_dir.is_dir() else []
    expected_md_count = max(0, len(doc_pages) - 1)
    if len(md_mirrors) != expected_md_count:
        errors.append(f"Expected {expected_md_count} public/docs/*.md mirrors, found {len(md_mirrors)}")

    sitemap_path = SITE / "sitemap.xml"
    if not sitemap_path.exists():
        errors.append("Missing public/sitemap.xml")
    else:
        sitemap_text = sitemap_path.read_text(encoding="utf-8")
        for expected_url in (
            "https://dokimasia.dev/",
            "https://dokimasia.dev/compare/",
            "https://dokimasia.dev/contact/",
            "https://dokimasia.dev/docs/",
        ):
            if f"<loc>{expected_url}</loc>" not in sitemap_text:
                errors.append(f"Missing {expected_url} in public/sitemap.xml")
        for dp in doc_pages:
            if dp == docs_dir / "index.html":
                continue
            slug = dp.parent.name
            expected_url = f"https://dokimasia.dev/docs/{slug}/"
            if f"<loc>{expected_url}</loc>" not in sitemap_text:
                errors.append(f"Missing {expected_url} in public/sitemap.xml")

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
        matched = [img for img in index_parser.imgs if img.get("src", "").endswith(f"{stem}.png")]
        if not matched:
            errors.append(f"Screenshot {stem}.png not referenced in index.html")
        for img in matched:
            if img.get("width") != str(w) or img.get("height") != str(h):
                errors.append(f"Dimension mismatch on {stem}: HTML {img.get('width')}x{img.get('height')} != {w}x{h}")

    css_text = (SITE / "assets/styles.css").read_text(encoding="utf-8")
    if "animation-timeline: view()" in css_text or "gentle-rise" in css_text or ".reveal" in css_text:
        errors.append("Scroll-driven .reveal / animation-timeline: view() opacity fade must not be present in styles.css")

    for js_name in ("site.js", "contact.js"):
        js_path = SITE / "assets" / js_name
        if not js_path.exists():
            errors.append(f"Missing public/assets/{js_name}")
            continue
        js_text = js_path.read_text(encoding="utf-8")
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", ".style."):
            if sink in js_text:
                errors.append(f"Forbidden sink/mutation {sink!r} found in {js_name}")

    routes_path = SITE / "_routes.json"
    if not routes_path.exists():
        errors.append("Missing public/_routes.json")
    else:
        try:
            routes_data = json.loads(routes_path.read_text(encoding="utf-8"))
            if routes_data.get("version") != 1 or "/api/contact" not in routes_data.get("include", []):
                errors.append("public/_routes.json must use version 1 and include '/api/contact'")
        except json.JSONDecodeError as exc:
            errors.append(f"Invalid JSON in public/_routes.json: {exc}")

    headers_path = SITE / "_headers"
    if not headers_path.exists():
        errors.append("Missing public/_headers")
    else:
        headers_text = headers_path.read_text(encoding="utf-8")
        for req_header in ("Content-Security-Policy:", "Strict-Transport-Security:"):
            if req_header not in headers_text:
                errors.append(f"Missing {req_header} in public/_headers")
        if "form-action 'none'" not in headers_text:
            errors.append("Global /* CSP in public/_headers should keep form-action 'none'")
        if "! Content-Security-Policy" not in headers_text or "https://challenges.cloudflare.com" not in headers_text:
            errors.append("public/_headers must detach CSP on /contact/ and allow https://challenges.cloudflare.com")

    jsonld_ver = re.search(r'"softwareVersion"\s*:\s*"([^"]+)"', index_html)
    visible_ver = re.search(r"Release v([0-9]+\.[0-9]+\.[0-9]+(?:\.[0-9]+)?)", index_visible)
    if not jsonld_ver:
        errors.append("Missing JSON-LD softwareVersion in index.html")
    if not visible_ver:
        errors.append("Missing visible 'Release vX.Y.Z[.P]' text in index.html")
    if jsonld_ver and visible_ver and jsonld_ver.group(1) != visible_ver.group(1):
        errors.append(
            f"Version mismatch: JSON-LD softwareVersion={jsonld_ver.group(1)!r} != Release v{visible_ver.group(1)}"
        )

    if errors:
        print("AUDIT FAILED:")
        for err in errors:
            print(f"  - {err}")
        return 1

    total_ids = len(index_parser.ids) + len(compare_parser.ids) + len(contact_parser.ids) + doc_ids
    total_anchors = (
        len(index_parser.href_anchors) + len(compare_parser.href_anchors) + len(contact_parser.href_anchors) + doc_anchors
    )
    print("ALL AUDITS PASSED!")
    print(
        f"Verified {len(pages)} marketing pages + {len(doc_pages)} docs pages + {len(md_mirrors)} .md mirrors, "
        f"llms.txt/llms-full.txt, {len(expected_shots)} portal screenshot pairs, {total_ids} unique IDs, "
        f"{total_anchors} anchors, valid JSON-LD, 0 marketing jargon leaks, 0 CSP sink violations, and 0 scroll-reveal traps."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
