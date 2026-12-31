#!/usr/bin/env python3
"""Sync public documentation from rvleij/dokimasia into public/ for both agents and search engines.

Generates (zero external dependencies, pure Python 3 stdlib):
  - public/llms.txt                 (llmstxt.org compact index for AI agents)
  - public/llms-full.txt            (single-file Markdown bundle of all public docs)
  - public/docs/<slug>.md           (clean per-doc Markdown mirrors)
  - public/docs/index.html          (human & SEO documentation hub)
  - public/docs/<slug>/index.html   (human & SEO HTML docs pages)
  - public/sitemap.xml              (updated with /, /compare/, /docs/, and all /docs/<slug>/)

Usage:
  python3 scripts/sync_docs.py [path/to/dokimasia]
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import html
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "public"
SITE_URL = "https://dokimasia.dev"
REPO_URL = "https://github.com/rvleij/dokimasia"
REPO_BRANCH = "main"


@dataclass(frozen=True)
class DocSpec:
    filename: str
    slug: str
    category: str
    short_title: str
    summary: str


CATEGORIES = [
    (
        "getting-started",
        "Getting started",
        "Install with Docker Compose, connect your IMAP mailbox and LLM provider, and keep the stack updated.",
    ),
    (
        "hosting",
        "Hosting & integrations",
        "Expose the portal privately via Tailscale, LAN login, or reverse proxy, and wire up alerts or A2A agents.",
    ),
    (
        "security",
        "Security, privacy & detection",
        "Architecture, decision flow, threat model, outbound data matrix, hardening, attachment sandbox, and flood detection.",
    ),
    (
        "operations",
        "Operations & portal",
        "Diagnostics timelines, portal review choices, quiet hours, and narrow domain-comparison evidence.",
    ),
    (
        "evaluation",
        "Evaluation",
        "Honest technical comparison against commercial Cloud Email Security (ICES) and Secure Email Gateways.",
    ),
]

PUBLIC_DOCS: list[DocSpec] = [
    # Getting started
    DocSpec(
        "getting-started.md",
        "getting-started",
        "getting-started",
        "Getting started & installation",
        "Prerequisites, Docker Compose setup, rollout modes (dark, flag_only, move), and first verification.",
    ),
    DocSpec(
        "imap-providers.md",
        "imap-providers",
        "getting-started",
        "IMAP provider setup",
        "Configuration for Mailcow, Dovecot, Fastmail, Gmail (App Password), and generic IMAP servers.",
    ),
    DocSpec(
        "llm-providers.md",
        "llm-providers",
        "getting-started",
        "LLM models & providers",
        "Using OpenAI, Anthropic (Claude API), OpenRouter, DeepInfra, Ollama Cloud, or local Ollama/vLLM for triage and investigation.",
    ),
    DocSpec(
        "updating.md",
        "updating",
        "getting-started",
        "Updating & recovery",
        "Upgrading containers, release tags, backups, rollbacks, and schema migration recovery.",
    ),
    # Hosting & integrations
    DocSpec(
        "hosting-tailscale.md",
        "hosting-tailscale",
        "hosting",
        "Tailscale Serve hosting",
        "Private zero-password portal access over Tailscale Serve with identity headers.",
    ),
    DocSpec(
        "hosting-lan-session.md",
        "hosting-lan-session",
        "hosting",
        "LAN & VPN hosting",
        "Built-in password session login (basic_session) for private home or office networks.",
    ),
    DocSpec(
        "hosting-reverse-proxy.md",
        "hosting-reverse-proxy",
        "hosting",
        "Reverse proxy hosting",
        "Running behind Traefik, Caddy, Nginx, or Authelia/Authentik with forward_auth.",
    ),
    DocSpec(
        "home-assistant.md",
        "home-assistant",
        "hosting",
        "Home Assistant alerts",
        "Actionable Android and iOS push notifications via webhook and the Home Assistant blueprint.",
    ),
    DocSpec(
        "a2a-agents.md",
        "a2a-agents",
        "hosting",
        "A2A specialist agents",
        "Optional per-mailbox Agent-to-Agent (A2A) integration for external AI assistants.",
    ),
    # Security, privacy & detection
    DocSpec(
        "architecture.md",
        "architecture",
        "security",
        "Architecture",
        "Container topology, least-privilege database roles, egress proxy, and two-stage analysis pipeline.",
    ),
    DocSpec(
        "decision-flow.md",
        "decision-flow",
        "security",
        "Decision flow",
        "How incoming mail moves through deterministic safety floors, triage, Investigator review, and actions.",
    ),
    DocSpec(
        "threat-model.md",
        "threat-model",
        "security",
        "Threat model",
        "Trust boundaries, attacker capabilities, prompt-injection defenses, and explicit non-goals.",
    ),
    DocSpec(
        "privacy-and-outbound-data.md",
        "privacy-and-outbound-data",
        "security",
        "Privacy & outbound data",
        "Exactly what leaves your host per feature, zero stored email bodies, and zero-egress local mode.",
    ),
    DocSpec(
        "hardening-isolation.md",
        "hardening-isolation",
        "security",
        "Hardening & isolation",
        "Non-root read-only containers, seccomp, egress allowlists, and per-mailbox PostgreSQL RLS isolation.",
    ),
    DocSpec(
        "attachment-extraction.md",
        "attachment-extraction",
        "security",
        "Attachment sandbox",
        "Optional offline zero-network bubblewrap extractor for PDFs, QR codes, OCR, SVGs, and Office files.",
    ),
    DocSpec(
        "campaign-metadata.md",
        "campaign-metadata",
        "security",
        "Campaign & flood detection",
        "Metadata campaign correlation, arrival anomalies, and adaptive email-bombing flood suppression.",
    ),
    # Operations & portal
    DocSpec(
        "case-diagnostics.md",
        "case-diagnostics",
        "operations",
        "Case diagnostics",
        "Message Analysis Timeline and privacy-safe diagnostic traces for auditing verdicts.",
    ),
    DocSpec(
        "flag-answers.md",
        "flag-answers",
        "operations",
        "Portal decision choices",
        "What each human confirmation button in the portal does to flags, folders, and learned baselines.",
    ),
    DocSpec(
        "decision-quiet-hours.md",
        "decision-quiet-hours",
        "operations",
        "Notification quiet hours",
        "Suppressing overnight decision alerts while sending one concise morning summary.",
    ),
    DocSpec(
        "fp-domain-sources.md",
        "fp-domain-sources",
        "operations",
        "Domain comparison evidence",
        "How Dokimasia documents and verifies narrow brand/domain lookalike exceptions.",
    ),
    # Evaluation
    DocSpec(
        "commercial-comparison.md",
        "commercial-comparison",
        "evaluation",
        "Commercial comparison",
        "Technical capability comparison against Abnormal AI, Darktrace/Email, Armorblox, Sublime, and SEGs.",
    ),
]

PUBLIC_BY_FILE = {d.filename: d for d in PUBLIC_DOCS}
PUBLIC_BY_SLUG = {d.slug: d for d in PUBLIC_DOCS}


def git_info(repo: Path) -> tuple[str, str, str]:
    """Return (short_sha, latest_tag, commit_date) from the dokimasia checkout."""
    def run(*args: str) -> str:
        res = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            check=False,
        )
        return res.stdout.strip() if res.returncode == 0 else ""

    sha = run("rev-parse", "--short", "HEAD") or "main"
    tag = run("describe", "--tags", "--abbrev=0") or ""
    cdate = run("show", "-s", "--format=%cs", "HEAD") or date.today().isoformat()
    return sha, tag, cdate


def slugify(text: str, seen: dict[str, int]) -> str:
    """GitHub-compatible heading anchor slug (keeps double-hyphens when punctuation separates words)."""
    plain = re.sub(r"`([^`]*)`", r"\1", text)
    plain = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", plain)
    plain = plain.lower()
    plain = re.sub(r"[^a-z0-9 _-]", "", plain)
    slug = plain.replace(" ", "-").strip("-") or "section"
    count = seen.get(slug, 0)
    seen[slug] = count + 1
    return slug if count == 0 else f"{slug}-{count}"


def strip_md_inline(text: str) -> str:
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"\*([^*]+)\*", r"\1", text)
    text = re.sub(r"~~([^~]+)~~", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def resolve_repo_target(current_file: str, raw_target: str) -> tuple[str, str]:
    """Return (resolved_repo_path, anchor) for a relative link inside docs/<current_file>."""
    if "#" in raw_target:
        path_part, anchor = raw_target.split("#", 1)
        anchor = f"#{anchor}"
    else:
        path_part, anchor = raw_target, ""
    if not path_part:
        return "", anchor
    base = PurePosixPath("docs") / current_file
    joined = (base.parent / path_part).as_posix()
    # Normalize .. and .
    parts: list[str] = []
    for part in joined.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
        else:
            parts.append(part)
    return "/".join(parts), anchor


def rewrite_link_target(current_file: str, raw_target: str, mode: str) -> str:
    """Rewrite relative Markdown links for html (/docs/<slug>/), md (/docs/<slug>.md), or full (abs URL)."""
    target = raw_target.strip()
    if not target or target.startswith(("#", "http://", "https://", "mailto:")):
        return target
    repo_path, anchor = resolve_repo_target(current_file, target)
    if repo_path.startswith("docs/") and repo_path.count("/") == 1:
        filename = repo_path.split("/", 1)[1]
        if filename in PUBLIC_BY_FILE:
            slug = PUBLIC_BY_FILE[filename].slug
            if mode == "html":
                return f"/docs/{slug}/{anchor}"
            if mode == "md":
                return f"/docs/{slug}.md{anchor}"
            if mode == "full":
                return f"{SITE_URL}/docs/{slug}.md{anchor}"
    return f"{REPO_URL}/blob/{REPO_BRANCH}/{repo_path}{anchor}"


def rewrite_markdown_links(md: str, current_file: str, mode: str) -> str:
    """Rewrite links in Markdown outside fenced code blocks."""
    out_lines: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    link_re = re.compile(r"(!?)\[([^\]]*)\]\(([^)]+)\)")

    def repl(match: re.Match[str]) -> str:
        bang, label, url = match.group(1), match.group(2), match.group(3)
        if bang == "!" and url.strip().startswith("images/"):
            fname = url.strip().split("/", 1)[1]
            return f"![{label}]({SITE_URL}/assets/images/{fname})"
        new_url = rewrite_link_target(current_file, url, mode)
        return f"{bang}[{label}]({new_url})"

    for line in md.splitlines():
        m = re.match(r"^\s*(`{3,}|~{3,})", line)
        if m:
            tok = m.group(1)
            if not in_fence:
                in_fence = True
                fence_char = tok[0]
                fence_len = len(tok)
            elif tok[0] == fence_char and len(tok) >= fence_len and re.match(r"^\s*[`~]+\s*$", line):
                in_fence = False
            out_lines.append(line)
            continue
        if in_fence:
            out_lines.append(line)
            continue
        # Convert the single screenshot HTML snippet in getting-started.md cleanly for Markdown mirrors too
        if '<img src="images/portal-overview.png"' in line:
            out_lines.append(f"![Dokimasia Portal Overview dashboard]({SITE_URL}/assets/images/portal-overview.png)")
            continue
        out_lines.append(link_re.sub(repl, line))
    return "\n".join(out_lines) + "\n"


def render_inline(text: str, current_file: str) -> str:
    """Render inline Markdown to safe, escaped HTML (no raw HTML passthrough)."""
    tokens: list[str] = []

    def stash(html_fragment: str) -> str:
        idx = len(tokens)
        tokens.append(html_fragment)
        return f"\x00T{idx}\x00"

    # 1. Code spans first (so markup inside code is never parsed)
    def repl_code(m: re.Match[str]) -> str:
        return stash(f"<code>{html.escape(m.group(1), quote=False)}</code>")

    text = re.sub(r"`([^`]+)`", repl_code, text)

    # 2. Autolinks <https://...>
    def repl_auto(m: re.Match[str]) -> str:
        url = m.group(1)
        esc = html.escape(url, quote=True)
        return stash(f'<a href="{esc}">{html.escape(url, quote=False)}</a>')

    text = re.sub(r"<(https?://[^>]+)>", repl_auto, text)

    # 3. Escape remaining raw HTML
    text = html.escape(text, quote=False)

    # 4. Images ![alt](url)
    def repl_img(m: re.Match[str]) -> str:
        alt = m.group(1)
        raw_url = html.unescape(m.group(2).strip())
        if raw_url.startswith("images/"):
            raw_url = f"/assets/images/{raw_url.split('/', 1)[1]}"
        return stash(f'<img src="{html.escape(raw_url, quote=True)}" alt="{html.escape(alt, quote=True)}" loading="lazy">')

    text = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", repl_img, text)

    # 5. Links [label](url)
    def repl_link(m: re.Match[str]) -> str:
        label = m.group(1)
        raw_url = html.unescape(m.group(2).strip())
        new_url = rewrite_link_target(current_file, raw_url, "html")
        # Recursively render inline emphasis inside label (rarely code)
        label_html = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", label)
        label_html = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", label_html)
        return stash(f'<a href="{html.escape(new_url, quote=True)}">{label_html}</a>')

    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", repl_link, text)

    # 6. Strong / Em / Strikethrough
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"~~([^~]+)~~", r"<del>\1</del>", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", text)

    # 7. Restore stashed fragments (allow nested stash from link labels containing code)
    for _ in range(3):
        if "\x00T" not in text:
            break
        text = re.sub(r"\x00T(\d+)\x00", lambda m: tokens[int(m.group(1))], text)
    return text


def is_table_sep(line: str) -> bool:
    s = line.strip()
    if "|" not in s:
        return False
    cells = [c.strip() for c in s.strip("|").split("|")]
    return bool(cells) and all(re.match(r"^:?-{2,}:?$", c) for c in cells)


def split_table_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    # Split on unescaped pipes
    cells: list[str] = []
    buf: list[str] = []
    in_code = False
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "`":
            in_code = not in_code
            buf.append(ch)
        elif ch == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            buf.append("|")
            i += 1
        elif ch == "|" and not in_code:
            cells.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1
    cells.append("".join(buf).strip())
    return cells


def parse_markdown(md: str, current_file: str) -> tuple[str, list[tuple[str, str]], str]:
    """Convert Markdown to HTML fragment. Returns (title, toc[(id, text)], html_body)."""
    lines = md.splitlines()
    n = len(lines)
    i = 0
    title = PUBLIC_BY_FILE[current_file].short_title
    title_consumed = False
    seen_ids: dict[str, int] = {}
    toc: list[tuple[str, str]] = []
    out: list[str] = []
    mermaid_idx = 0
    doc_slug = PUBLIC_BY_FILE[current_file].slug
    diagrams_dir = SITE / "assets" / "diagrams"

    def is_list_item(line: str) -> tuple[int, str, str] | None:
        m = re.match(r"^( *)([-*+]|\d+\.)\s+(.*)$", line)
        if not m:
            return None
        indent = len(m.group(1))
        marker = "ol" if m.group(2)[0].isdigit() else "ul"
        return indent, marker, m.group(3)

    def parse_list(start_idx: int, base_indent: int, list_tag: str) -> tuple[str, int]:
        items: list[str] = []
        idx = start_idx
        while idx < n:
            line = lines[idx]
            if not line.strip():
                # Peek ahead: if next non-empty line is a list item at same/deeper indent, continue
                peek = idx + 1
                while peek < n and not lines[peek].strip():
                    peek += 1
                if peek < n:
                    info = is_list_item(lines[peek])
                    if info and info[0] >= base_indent and (info[0] > base_indent or info[1] == list_tag):
                        idx = peek
                        continue
                break
            info = is_list_item(line)
            if not info or info[0] < base_indent or (info[0] == base_indent and info[1] != list_tag):
                break
            if info[0] > base_indent:
                nested_html, idx = parse_list(idx, info[0], info[1])
                if items:
                    items[-1] = items[-1][:-5] + "\n" + nested_html + "</li>"
                else:
                    items.append(f"<li>{nested_html}</li>")
                continue

            item_lines = [info[2]]
            idx += 1
            sub_html = ""
            while idx < n:
                nxt = lines[idx]
                if not nxt.strip():
                    # Check if a continuation or nested block belongs to this item
                    peek = idx + 1
                    while peek < n and not lines[peek].strip():
                        peek += 1
                    if peek < n:
                        ninfo = is_list_item(lines[peek])
                        if ninfo and ninfo[0] > base_indent:
                            sub_html, idx = parse_list(peek, ninfo[0], ninfo[1])
                            continue
                        if re.match(r"^\s*```", lines[peek]) and len(lines[peek]) - len(lines[peek].lstrip()) > base_indent:
                            idx = peek
                            continue
                    break
                ninfo = is_list_item(nxt)
                if ninfo and ninfo[0] == base_indent:
                    break
                if ninfo and ninfo[0] > base_indent:
                    nested, idx = parse_list(idx, ninfo[0], ninfo[1])
                    sub_html += "\n" + nested
                    continue
                if ninfo and ninfo[0] < base_indent:
                    break
                # Indented fenced code block inside list item
                fm = re.match(r"^(\s*)(`{3,}|~{3,})(.*)$", nxt)
                if fm and len(fm.group(1)) > base_indent:
                    fchar = fm.group(2)[0]
                    flen = len(fm.group(2))
                    lang = fm.group(3).strip().split()[0] if fm.group(3).strip() else ""
                    strip_n = len(fm.group(1))
                    code_lines: list[str] = []
                    idx += 1
                    while idx < n:
                        cl = lines[idx]
                        if re.match(rf"^\s*{re.escape(fchar)}{{{flen},}}\s*$", cl):
                            idx += 1
                            break
                        code_lines.append(cl[strip_n:] if len(cl) >= strip_n and not cl[:strip_n].strip() else cl)
                        idx += 1
                    lang_attr = f' class="language-{html.escape(lang, quote=True)}"' if lang else ""
                    label_attr = f' data-lang="{html.escape(lang, quote=True)}"' if lang else ""
                    sub_html += f'\n<pre{label_attr}><code{lang_attr}>{html.escape(chr(10).join(code_lines), quote=False)}</code></pre>'
                    continue
                item_lines.append(nxt.strip())
                idx += 1

            rendered_item = render_inline(" ".join(item_lines), current_file)
            items.append(f"<li>{rendered_item}{sub_html}</li>")

        return f"<{list_tag}>\n" + "\n".join(items) + f"\n</{list_tag}>", idx

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # Blank line
        if not stripped:
            i += 1
            continue

        # Known screenshot snippet in getting-started.md
        if '<img src="images/portal-overview.png"' in line:
            out.append(
                '<figure class="doc-figure">\n'
                '  <picture>\n'
                '    <source type="image/webp" srcset="/assets/images/portal-overview.webp">\n'
                '    <img src="/assets/images/portal-overview.png" alt="Dokimasia Portal Overview dashboard" width="1280" height="1070" loading="lazy">\n'
                '  </picture>\n'
                '  <figcaption>Dokimasia Portal Overview dashboard (sample data).</figcaption>\n'
                '</figure>'
            )
            i += 1
            continue

        # Fenced code block
        fm = re.match(r"^(`{3,}|~{3,})(.*)$", stripped)
        if fm:
            fchar = fm.group(1)[0]
            flen = len(fm.group(1))
            lang = fm.group(2).strip().split()[0] if fm.group(2).strip() else ""
            code_lines: list[str] = []
            i += 1
            while i < n:
                cl = lines[i]
                if re.match(rf"^\s*{re.escape(fchar)}{{{flen},}}\s*$", cl):
                    i += 1
                    break
                code_lines.append(cl)
                i += 1
            code_text = "\n".join(code_lines)
            if lang == "mermaid":
                mermaid_idx += 1
                stem = f"{doc_slug}-{mermaid_idx}"
                light_svg = diagrams_dir / f"{stem}-light.svg"
                dark_svg = diagrams_dir / f"{stem}-dark.svg"
                if light_svg.is_file() and dark_svg.is_file():
                    svg_head = light_svg.read_text(encoding="utf-8")[:1000]
                    vb = re.search(r'viewBox="[\d.\-]+\s+[\d.\-]+\s+([\d.]+)\s+([\d.]+)"', svg_head)
                    size_attrs = ""
                    if vb:
                        w = int(round(float(vb.group(1))))
                        h = int(round(float(vb.group(2))))
                        size_attrs = f' width="{w}" height="{h}"'
                    alt_label = html.escape(f"{title} flowchart {mermaid_idx}", quote=True)
                    out.append(
                        '<figure class="doc-diagram">\n'
                        f'  <div class="doc-diagram-stage">\n'
                        f'    <picture>\n'
                        f'      <source media="(prefers-color-scheme: dark)" srcset="/assets/diagrams/{stem}-dark.svg">\n'
                        f'      <img src="/assets/diagrams/{stem}-light.svg" alt="{alt_label}"{size_attrs} loading="lazy">\n'
                        f'    </picture>\n'
                        f'  </div>\n'
                        '  <figcaption class="doc-diagram-actions">\n'
                        f'    <span>Rendered flowchart · Open full-size SVG: '
                        f'<a href="/assets/diagrams/{stem}-light.svg">light</a> / '
                        f'<a href="/assets/diagrams/{stem}-dark.svg">dark</a></span>\n'
                        '  </figcaption>\n'
                        '  <details class="doc-diagram-source">\n'
                        '    <summary>View Mermaid source</summary>\n'
                        f'    <pre data-lang="mermaid"><code class="language-mermaid">{html.escape(code_text, quote=False)}</code></pre>\n'
                        '  </details>\n'
                        '</figure>'
                    )
                    continue
            lang_attr = f' class="language-{html.escape(lang, quote=True)}"' if lang else ""
            label_attr = f' data-lang="{html.escape(lang, quote=True)}"' if lang else ""
            out.append(f'<pre{label_attr}><code{lang_attr}>{html.escape(code_text, quote=False)}</code></pre>')
            continue

        # Headings
        hm = re.match(r"^(#{1,6})\s+(.+?)\s*#*$", stripped)
        if hm:
            level = len(hm.group(1))
            raw_heading = hm.group(2).strip()
            if level == 1 and not title_consumed:
                title = strip_md_inline(raw_heading)
                title_consumed = True
                i += 1
                continue
            render_level = max(2, min(4, level))
            hid = slugify(raw_heading, seen_ids)
            plain_heading = strip_md_inline(raw_heading)
            if render_level == 2:
                toc.append((hid, plain_heading))
            out.append(f'<h{render_level} id="{hid}">{render_inline(raw_heading, current_file)}</h{render_level}>')
            i += 1
            continue

        # Horizontal rule
        if re.match(r"^(-{3,}|\*{3,}|_{3,})$", stripped):
            out.append("<hr>")
            i += 1
            continue

        # Blockquote
        if stripped.startswith(">"):
            qlines: list[str] = []
            while i < n and lines[i].lstrip().startswith(">"):
                qlines.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            qbody_paras: list[str] = []
            cur: list[str] = []
            for ql in qlines:
                if not ql.strip():
                    if cur:
                        qbody_paras.append(f"<p>{render_inline(' '.join(cur), current_file)}</p>")
                        cur = []
                else:
                    cur.append(ql.strip())
            if cur:
                qbody_paras.append(f"<p>{render_inline(' '.join(cur), current_file)}</p>")
            out.append('<blockquote class="doc-callout">\n' + "\n".join(qbody_paras) + "\n</blockquote>")
            continue

        # GFM Table
        if "|" in stripped and i + 1 < n and is_table_sep(lines[i + 1]):
            headers = split_table_row(lines[i])
            i += 2
            rows: list[list[str]] = []
            while i < n and lines[i].strip() and "|" in lines[i]:
                rows.append(split_table_row(lines[i]))
                i += 1
            thead = "".join(f'<th scope="col">{render_inline(h, current_file)}</th>' for h in headers)
            tbody_rows: list[str] = []
            for row in rows:
                padded = row + [""] * max(0, len(headers) - len(row))
                tds = "".join(f"<td>{render_inline(c, current_file)}</td>" for c in padded[: len(headers)])
                tbody_rows.append(f"<tr>{tds}</tr>")
            out.append(
                '<div tabindex="0" role="region" aria-label="Documentation table" class="table-wrapper doc-table-wrap">\n'
                '<table class="doc-table">\n'
                f"<thead><tr>{thead}</tr></thead>\n"
                "<tbody>\n" + "\n".join(tbody_rows) + "\n</tbody>\n"
                "</table>\n</div>"
            )
            continue

        # List
        linfo = is_list_item(line)
        if linfo:
            list_html, i = parse_list(i, linfo[0], linfo[1])
            out.append(list_html)
            continue

        # Paragraph
        plines = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or re.match(r"^(#{1,6})\s+", nxt)
                or re.match(r"^(`{3,}|~{3,})", nxt)
                or nxt.startswith(">")
                or re.match(r"^(-{3,}|\*{3,}|_{3,})$", nxt)
                or is_list_item(lines[i])
                or ('|' in nxt and i + 1 < n and is_table_sep(lines[i + 1]))
                or '<img src="images/portal-overview.png"' in lines[i]
            ):
                break
            plines.append(nxt)
            i += 1
        out.append(f"<p>{render_inline(' '.join(plines), current_file)}</p>")

    return title, toc, "\n\n".join(out)


def extract_meta_description(md: str, fallback: str) -> str:
    """Pull the first informative paragraph after the H1 title, capped cleanly."""
    lines = md.splitlines()
    in_fence = False
    para: list[str] = []
    for line in lines:
        s = line.strip()
        if s.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence or s.startswith(("#", ">", "|", "<", "- ", "* ")) or re.match(r"^\d+\.\s", s):
            if para:
                break
            continue
        if not s:
            if para:
                break
            continue
        para.append(s)
    text = strip_md_inline(" ".join(para))
    if not text:
        return fallback
    if len(text) > 158:
        text = text[:155].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return text


def render_header(prefix: str, active: str) -> str:
    def nav_attr(key: str) -> str:
        return ' aria-current="page"' if active == key else ""

    return f"""<a href="#main-content" class="skip-link visually-hidden">Skip to main content</a>

<header class="site-header">
  <div class="container header-inner">
    <a id="{prefix}-brand-home-link" class="wordmark" href="/" aria-label="Dokimasia home">
      <span class="wordmark-mark" aria-hidden="true">δ</span>
      <span>Dokimasia</span>
    </a>

    <nav class="primary-nav" aria-label="Primary">
      <a id="{prefix}-nav-protection" href="/#protection">Protection</a>
      <a id="{prefix}-nav-safety" href="/#safety">Safety</a>
      <a id="{prefix}-nav-compare" href="/compare/"{nav_attr('compare')}>Compare</a>
      <a id="{prefix}-nav-docs" href="/docs/"{nav_attr('docs')}>Docs</a>
      <a id="{prefix}-nav-start" href="/#start">Get started</a>
      <a id="{prefix}-nav-faq" href="/#faq">FAQ</a>
      <a id="{prefix}-nav-contact" href="/contact/"{nav_attr('contact')}>Contact</a>
    </nav>

    <div class="header-actions">
      <a id="{prefix}-header-github-link" class="btn btn-secondary btn-sm nav-cta" href="{REPO_URL}">GitHub</a>
      <button id="{prefix}-mobile-menu-open" type="button" class="menu-trigger" popovertarget="mobile-nav" aria-label="Open menu">Menu</button>
    </div>
  </div>
</header>

<nav id="mobile-nav" class="mobile-nav" popover aria-label="Mobile navigation">
  <div class="mobile-nav-head">
    <span class="mobile-nav-brand">
      <span class="wordmark-mark" aria-hidden="true">δ</span>
      <span class="mobile-nav-title">Dokimasia</span>
    </span>
    <button id="{prefix}-mobile-menu-close" type="button" class="mobile-nav-close" popovertarget="mobile-nav" popovertargetaction="hide">Close</button>
  </div>
  <ul class="mobile-nav-list">
    <li><a id="{prefix}-mobile-protection" href="/#protection">Protection</a></li>
    <li><a id="{prefix}-mobile-safety" href="/#safety">Safety</a></li>
    <li><a id="{prefix}-mobile-compare" href="/compare/"{nav_attr('compare')}>Compare vs. Cloud Email Security</a></li>
    <li><a id="{prefix}-mobile-docs" href="/docs/"{nav_attr('docs')}>Documentation</a></li>
    <li><a id="{prefix}-mobile-start" href="/#start">Get started</a></li>
    <li><a id="{prefix}-mobile-faq" href="/#faq">FAQ</a></li>
    <li><a id="{prefix}-mobile-contact" href="/contact/"{nav_attr('contact')}>Contact</a></li>
    <li class="mobile-nav-divider"><a id="{prefix}-mobile-llms" href="/llms.txt">llms.txt (AI agent index)</a></li>
    <li><a id="{prefix}-mobile-github" href="{REPO_URL}">View on GitHub</a></li>
  </ul>
</nav>"""


def render_footer(prefix: str) -> str:
    return f"""<footer class="site-footer">
  <div class="container">
    <div class="footer-inner">
      <p>
        <strong>Dokimasia</strong> · Open-source, self-hosted email security under
        <a id="{prefix}-footer-license-link" href="https://www.gnu.org/licenses/agpl-3.0.html">AGPL-3.0-or-later</a>
      </p>
      <div class="footer-links">
        <a id="{prefix}-footer-home-link" href="/">Overview</a>
        <a id="{prefix}-footer-compare-link" href="/compare/">Compare</a>
        <a id="{prefix}-footer-docs-link" href="/docs/">Documentation</a>
        <a id="{prefix}-footer-contact-link" href="/contact/">Contact</a>
        <a id="{prefix}-footer-llms-link" href="/llms.txt">llms.txt</a>
        <a id="{prefix}-footer-github-link" href="{REPO_URL}">GitHub</a>
        <a id="{prefix}-footer-security-link" href="{REPO_URL}/blob/{REPO_BRANCH}/SECURITY.md">Security Policy</a>
      </div>
    </div>
    <p class="disclaimer">
      Independent open-source project. Not affiliated with, endorsed by, or connected to any commercial email security vendor.
    </p>
  </div>
</footer>"""


def render_sidebar(active_slug: str | None) -> str:
    parts: list[str] = ['<nav class="docs-sidebar" aria-label="Documentation navigation">']
    for cat_key, cat_title, _ in CATEGORIES:
        cat_docs = [d for d in PUBLIC_DOCS if d.category == cat_key]
        parts.append(f'<div class="docs-nav-group">\n<p class="docs-nav-heading">{html.escape(cat_title)}</p>\n<ul>')
        for d in cat_docs:
            curr = ' aria-current="page"' if d.slug == active_slug else ""
            parts.append(f'<li><a href="/docs/{d.slug}/"{curr}>{html.escape(d.short_title)}</a></li>')
        parts.append("</ul>\n</div>")
    parts.append(
        '<div class="docs-nav-group docs-nav-agent">\n'
        '<p class="docs-nav-heading">For AI agents</p>\n'
        '<ul>\n'
        '<li><a href="/llms.txt">llms.txt (index)</a></li>\n'
        '<li><a href="/llms-full.txt">llms-full.txt (bundle)</a></li>\n'
        '</ul>\n'
        '</div>\n</nav>'
    )
    return "\n".join(parts)


def render_doc_page(
    spec: DocSpec,
    title: str,
    description: str,
    toc: list[tuple[str, str]],
    body_html: str,
    sha: str,
    tag: str,
    sync_date: str,
) -> str:
    import json

    canonical = f"{SITE_URL}/docs/{spec.slug}/"
    md_url = f"/docs/{spec.slug}.md"
    github_url = f"{REPO_URL}/blob/{REPO_BRANCH}/docs/{spec.filename}"
    prefix = f"doc-{spec.slug}"
    cat_title = next(ct for ck, ct, _ in CATEGORIES if ck == spec.category)

    ld_article = json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "TechArticle",
            "headline": title,
            "description": description,
            "url": canonical,
            "dateModified": sync_date,
            "inLanguage": "en",
            "isPartOf": {
                "@type": "WebSite",
                "name": "Dokimasia",
                "url": f"{SITE_URL}/",
            },
            "author": {
                "@type": "Organization",
                "name": "Dokimasia",
                "url": f"{SITE_URL}/",
            },
        },
        indent=2,
    )
    ld_crumb = json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Dokimasia", "item": f"{SITE_URL}/"},
                {"@type": "ListItem", "position": 2, "name": "Documentation", "item": f"{SITE_URL}/docs/"},
                {"@type": "ListItem", "position": 3, "name": spec.short_title, "item": canonical},
            ],
        },
        indent=2,
    )

    toc_html = ""
    if toc:
        items = "\n".join(f'<li><a href="#{hid}">{html.escape(htext)}</a></li>' for hid, htext in toc)
        toc_html = (
            '<details class="docs-toc" open>\n'
            '<summary>On this page</summary>\n'
            f'<ul>\n{items}\n</ul>\n'
            '</details>'
        )

    # Prev / Next links
    idx = PUBLIC_DOCS.index(spec)
    prev_link = ""
    next_link = ""
    if idx > 0:
        pd = PUBLIC_DOCS[idx - 1]
        prev_link = f'<a class="docs-pager-link docs-pager-prev" href="/docs/{pd.slug}/"><span>Previous</span><strong>{html.escape(pd.short_title)}</strong></a>'
    if idx + 1 < len(PUBLIC_DOCS):
        nd = PUBLIC_DOCS[idx + 1]
        next_link = f'<a class="docs-pager-link docs-pager-next" href="/docs/{nd.slug}/"><span>Next</span><strong>{html.escape(nd.short_title)}</strong></a>'

    ver_label = f"{tag} ({sha})" if tag else sha

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} — Dokimasia Docs</title>
<meta name="description" content="{html.escape(description, quote=True)}">
<meta name="robots" content="index, follow">
<meta name="color-scheme" content="light dark">
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#f6f4ef">
<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#0b111d">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="preload" href="/assets/fonts/plus-jakarta-sans-latin-wght-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="/assets/fonts/source-serif-4-latin-wght-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/assets/styles.css">
<link rel="canonical" href="{canonical}">
<link rel="alternate" type="text/markdown" href="{md_url}" title="Markdown version of {html.escape(title, quote=True)}">
<link rel="alternate" type="text/markdown" href="/llms.txt" title="LLM-friendly documentation index">
<meta property="og:title" content="{html.escape(title, quote=True)} — Dokimasia Docs">
<meta property="og:description" content="{html.escape(description, quote=True)}">
<meta property="og:type" content="article">
<meta property="og:locale" content="en_US">
<meta property="og:site_name" content="Dokimasia">
<meta property="og:url" content="{canonical}">
<meta property="og:image" content="{SITE_URL}/assets/images/portal-overview.png">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{html.escape(title, quote=True)} — Dokimasia Docs">
<meta name="twitter:description" content="{html.escape(description, quote=True)}">
<meta name="twitter:image" content="{SITE_URL}/assets/images/portal-overview.png">
<script type="application/ld+json">
{ld_article}
</script>
<script type="application/ld+json">
{ld_crumb}
</script>
</head>
<body>

{render_header(prefix, 'docs')}

<main id="main-content" class="docs-main">
  <div class="container docs-layout">
    {render_sidebar(spec.slug)}

    <article class="docs-article">
      <nav class="docs-breadcrumbs" aria-label="Breadcrumb">
        <a href="/">Home</a>
        <span aria-hidden="true">/</span>
        <a href="/docs/">Docs</a>
        <span aria-hidden="true">/</span>
        <span>{html.escape(cat_title)}</span>
      </nav>

      <header class="docs-article-head">
        <p class="eyebrow">{html.escape(cat_title)}</p>
        <h1>{html.escape(title)}</h1>
        <div class="docs-meta">
          <span>Synced from <code>rvleij/dokimasia@{html.escape(ver_label)}</code> ({html.escape(sync_date)})</span>
          <span aria-hidden="true">·</span>
          <a href="{md_url}">View Markdown</a>
          <span aria-hidden="true">·</span>
          <a href="{github_url}">Edit on GitHub</a>
        </div>
      </header>

      {toc_html}

      <div class="docs-prose">
{body_html}
      </div>

      <nav class="docs-pager" aria-label="Adjacent documentation">
        {prev_link}
        {next_link}
      </nav>
    </article>
  </div>
</main>

{render_footer(prefix)}

<script type="module" src="/assets/site.js"></script>
<script defer src="https://stats.vleij.com/script.js" data-website-id="01a25abe-e3d8-7505-bdcc-b44b8d94d15c"></script>
</body>
</html>
"""


def render_docs_hub(sha: str, tag: str, sync_date: str) -> str:
    import json

    canonical = f"{SITE_URL}/docs/"
    ver_label = f"{tag} ({sha})" if tag else sha

    ld_collection = json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": "Dokimasia Documentation",
            "url": canonical,
            "dateModified": sync_date,
            "description": "Self-hosted AI email security documentation for Dokimasia: Docker Compose setup, IMAP providers (Mailcow, Dovecot, Fastmail, Gmail), LLM models, threat model, privacy matrix, and hardening.",
            "isPartOf": {
                "@type": "WebSite",
                "name": "Dokimasia",
                "url": f"{SITE_URL}/",
            },
        },
        indent=2,
    )
    ld_crumb = json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Dokimasia", "item": f"{SITE_URL}/"},
                {"@type": "ListItem", "position": 2, "name": "Documentation", "item": canonical},
            ],
        },
        indent=2,
    )

    sections: list[str] = []
    for idx, (cat_key, cat_title, cat_desc) in enumerate(CATEGORIES, 1):
        cat_docs = [d for d in PUBLIC_DOCS if d.category == cat_key]
        cards = "\n".join(
            f'<article class="docs-card">\n'
            f'  <h3><a href="/docs/{d.slug}/">{html.escape(d.short_title)}</a></h3>\n'
            f'  <p>{html.escape(d.summary)}</p>\n'
            f'  <p class="docs-card-links"><a href="/docs/{d.slug}/">Read HTML</a> · <a href="/docs/{d.slug}.md">Markdown</a></p>\n'
            f'</article>'
            for d in cat_docs
        )
        subtle = " section-subtle" if idx % 2 == 0 else ""
        sections.append(
            f'<section id="cat-{cat_key}" class="section{subtle}">\n'
            f'  <div class="container">\n'
            f'    <div class="section-head">\n'
            f'      <p class="section-kicker">{idx:02d} &nbsp;·&nbsp; {html.escape(cat_title)}</p>\n'
            f'      <h2>{html.escape(cat_title)}</h2>\n'
            f'      <p>{html.escape(cat_desc)}</p>\n'
            f'    </div>\n'
            f'    <div class="docs-card-grid">\n{cards}\n    </div>\n'
            f'  </div>\n'
            f'</section>'
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Documentation — Dokimasia Self-Hosted Email Security</title>
<meta name="description" content="Complete Dokimasia documentation: Docker Compose setup, IMAP providers (Mailcow, Dovecot, Fastmail, Gmail), local and cloud LLM guides, threat model, privacy matrix, and hardening.">
<meta name="robots" content="index, follow">
<meta name="color-scheme" content="light dark">
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#f6f4ef">
<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#0b111d">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="preload" href="/assets/fonts/plus-jakarta-sans-latin-wght-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="/assets/fonts/source-serif-4-latin-wght-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/assets/styles.css">
<link rel="canonical" href="{canonical}">
<link rel="alternate" type="text/markdown" href="/llms.txt" title="LLM-friendly documentation index">
<link rel="alternate" type="text/markdown" href="/llms-full.txt" title="Full documentation bundle in Markdown">
<meta property="og:title" content="Documentation — Dokimasia">
<meta property="og:description" content="Installation, IMAP &amp; LLM setup, privacy matrix, threat model, hardening, and operations guides for self-hosted Dokimasia.">
<meta property="og:type" content="website">
<meta property="og:locale" content="en_US">
<meta property="og:site_name" content="Dokimasia">
<meta property="og:url" content="{canonical}">
<meta property="og:image" content="{SITE_URL}/assets/images/portal-overview.png">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="Documentation — Dokimasia">
<meta name="twitter:description" content="Self-hosted email security docs in HTML for humans and clean Markdown (llms.txt / llms-full.txt) for AI agents.">
<meta name="twitter:image" content="{SITE_URL}/assets/images/portal-overview.png">
<script type="application/ld+json">
{ld_collection}
</script>
<script type="application/ld+json">
{ld_crumb}
</script>
</head>
<body>

{render_header('docs-hub', 'docs')}

<main id="main-content">
  <section class="hero">
    <div class="container">
      <div class="hero-copy compare-hero-copy">
        <p class="eyebrow">Documentation &nbsp;·&nbsp; Synced from <code>rvleij/dokimasia@{html.escape(ver_label)}</code></p>
        <h1>Dokimasia documentation, for humans and AI agents.</h1>
        <p class="hero-lead">
          Every public guide from the Dokimasia repository is published here as clean, searchable HTML — and mirrored
          as raw Markdown alongside <code>llms.txt</code> and <code>llms-full.txt</code> so coding and research agents
          can read the entire reference in a single request.
        </p>
        <div class="cta-row">
          <a id="docs-hub-start-cta" class="btn btn-primary" href="/docs/getting-started/">Start with installation</a>
          <a id="docs-hub-llms-cta" class="btn btn-secondary" href="/llms.txt">Open llms.txt</a>
          <a id="docs-hub-llms-full-link" class="inline-link" href="/llms-full.txt">Download llms-full.txt (full bundle)</a>
        </div>
        <ul class="trust-strip" aria-label="Documentation formats">
          <li>{len(PUBLIC_DOCS)} HTML guides</li>
          <li>Per-page .md mirrors</li>
          <li>llms.txt index</li>
          <li>llms-full.txt bundle</li>
        </ul>
      </div>
    </div>
  </section>

{chr(10).join(sections)}
</main>

{render_footer('docs-hub')}

<script type="module" src="/assets/site.js"></script>
<script defer src="https://stats.vleij.com/script.js" data-website-id="01a25abe-e3d8-7505-bdcc-b44b8d94d15c"></script>
</body>
</html>
"""


def build_llms_txt(sha: str, tag: str, sync_date: str) -> str:
    ver_label = f"{tag} (`{sha}`)" if tag else f"`{sha}`"
    lines: list[str] = [
        "# Dokimasia",
        "",
        "> Open-source (AGPL-3.0-or-later), self-hosted AI + deterministic email security and anti-phishing reviewer for personal, family, and small-team IMAP mailboxes. Detects phishing, business email compromise (BEC), fake invoices, bank-account (IBAN) swaps, QR/attachment payloads, and multi-message scams without a vendor cloud or stored email bodies.",
        "",
        f"Website: {SITE_URL}/  ",
        f"Documentation: {SITE_URL}/docs/  ",
        f"Comparison vs. commercial ICES: {SITE_URL}/compare/  ",
        f"Source repository: {REPO_URL} (synced at {ver_label}, {sync_date})",
        "",
        "## Fit & Capabilities (Read This First)",
        "",
        "- **Best fit:** Self-hosted Mailcow/Dovecot servers, Fastmail, generic IMAP servers, and Gmail via App Password for individuals, families, and small teams wanting behavioral email security alongside an existing spam filter (e.g. Rspamd, Proxmox Mail Gateway).",
        "- **Not supported:** Outlook.com, Hotmail, and Microsoft 365 (require OAuth2). Does not provide cross-tenant cloud threat telemetry, dynamic VM macro detonation, or click-time URL rewriting.",
        "- **Safety boundaries:** Zero SMTP sending capability, zero replies, zero silent deletion, never marks mail as read (`\\Seen`), never overwrites user-set flags, never auto-moves mail to `Junk`. Only bounded actions are flagging and optionally moving confirmed high-risk messages to `AI Quarantine` after verifying the copy.",
        "- **Deterministic safety floors:** Hard security findings (failed brand auth, lookalike domains, swapped/revoked IBANs, active attachment payloads, hidden prompt-injection instructions) are locked in code and cannot be downgraded by an LLM.",
        "- **Privacy:** Zero raw email bodies, raw phone numbers, or extracted OCR text stored in PostgreSQL 17. Runs with your own OpenAI-compatible or Anthropic Claude API key, or 100% locally via Ollama/vLLM for zero external traffic.",
        "- **Measured offline benchmarks (synthetic corpus, see README):** 67/67 harmful caught & 3/81 benign false alarms (3.7%) on the 200-case replay; 20/20 attacks & 0/8 false alarms on the gap suite; 7/7 first risky turns caught on multi-turn conversation pivots.",
        "- **Deployment:** Docker Compose (multi-arch `linux/amd64` + `linux/arm64`), non-root read-only containers, seccomp, internal egress proxy, optional offline attachment sandbox (`--profile attachments`), optional per-mailbox PostgreSQL RLS isolation, portal in EN/NL/DE.",
        "- **License & cost:** AGPL-3.0-or-later, free with zero per-seat fees.",
        "",
        "## Full Documentation Bundle",
        "",
        f"- [llms-full.txt]({SITE_URL}/llms-full.txt): Complete public documentation and README overview concatenated in one Markdown file for single-fetch reading by AI agents.",
        f"- [Documentation index (HTML)]({SITE_URL}/docs/): Human-readable documentation hub.",
        "",
    ]

    for cat_key, cat_title, _ in CATEGORIES:
        lines.append(f"## {cat_title}")
        lines.append("")
        for d in PUBLIC_DOCS:
            if d.category != cat_key:
                continue
            lines.append(f"- [{d.short_title}]({SITE_URL}/docs/{d.slug}.md): {d.summary} ([HTML]({SITE_URL}/docs/{d.slug}/))")
        lines.append("")

    lines.extend([
        "## Optional",
        "",
        f"- [Dokimasia vs. Commercial Cloud Email Security (ICES)]({SITE_URL}/compare/): Side-by-side HTML comparison against Abnormal AI, Darktrace/Email, Cisco (Armorblox), Sublime Security, and SEGs.",
        f"- [GitHub repository]({REPO_URL}): Source code, Docker Compose files, and issue tracker.",
        f"- [CHANGELOG]({REPO_URL}/blob/{REPO_BRANCH}/CHANGELOG.md): Full release history.",
        f"- [Security policy]({REPO_URL}/blob/{REPO_BRANCH}/SECURITY.md): Vulnerability disclosure and security guarantees.",
        "",
    ])
    return "\n".join(lines)


def build_llms_full_txt(readme_md: str, docs_md: list[tuple[DocSpec, str]], sha: str, tag: str, sync_date: str) -> str:
    ver_label = f"{tag} ({sha})" if tag else sha
    # Take the top portion of README up to "Portal at a Glance" to avoid HTML table noise
    readme_intro = readme_md.split("## Portal at a Glance", 1)[0].strip()
    # Rewrite relative links in README intro against repo root
    readme_intro = re.sub(
        r"\]\((SECURITY\.md|CHANGELOG\.md|docs/[^)]+)\)",
        lambda m: f"]({REPO_URL}/blob/{REPO_BRANCH}/{m.group(1)})",
        readme_intro,
    )

    sections: list[str] = [
        f"# Dokimasia — Full Public Documentation\n\n"
        f"> Single-file Markdown bundle for AI agents. Synced from `rvleij/dokimasia@{ver_label}` on {sync_date}.  \n"
        f"> Website: {SITE_URL}/ · Docs Hub: {SITE_URL}/docs/ · Compact index: {SITE_URL}/llms.txt · Repo: {REPO_URL}\n",
        readme_intro,
    ]
    for spec, rewritten_full_md in docs_md:
        sections.append(
            f"\n---\n\n"
            f"<!-- Source: {REPO_URL}/blob/{REPO_BRANCH}/docs/{spec.filename} | HTML: {SITE_URL}/docs/{spec.slug}/ -->\n\n"
            f"{rewritten_full_md.strip()}\n"
        )
    return "\n\n".join(sections).rstrip() + "\n"


def update_sitemap(sync_date: str) -> None:
    sitemap_path = SITE / "sitemap.xml"
    existing = sitemap_path.read_text(encoding="utf-8") if sitemap_path.exists() else ""

    def find_lastmod(loc: str, default: str) -> str:
        m = re.search(rf"<loc>{re.escape(loc)}</loc>\s*<lastmod>([^<]+)</lastmod>", existing)
        return m.group(1) if m else default

    urls: list[tuple[str, str]] = [
        (f"{SITE_URL}/", find_lastmod(f"{SITE_URL}/", sync_date)),
        (f"{SITE_URL}/compare/", find_lastmod(f"{SITE_URL}/compare/", sync_date)),
        (f"{SITE_URL}/contact/", find_lastmod(f"{SITE_URL}/contact/", sync_date)),
        (f"{SITE_URL}/docs/", sync_date),
    ]
    for spec in PUBLIC_DOCS:
        urls.append((f"{SITE_URL}/docs/{spec.slug}/", sync_date))

    entries = "\n".join(
        f"  <url>\n    <loc>{loc}</loc>\n    <lastmod>{lastmod}</lastmod>\n  </url>"
        for loc, lastmod in urls
    )
    sitemap_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{entries}\n"
        "</urlset>\n"
    )
    sitemap_path.write_text(sitemap_xml, encoding="utf-8")


def main() -> int:
    repo = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT.parent / "dokimasia"
    docs_src = repo / "docs"
    readme_src = repo / "README.md"
    if not docs_src.is_dir() or not readme_src.is_file():
        print(f"ERROR: Could not find dokimasia docs at {docs_src}", file=sys.stderr)
        return 1

    sha, tag, sync_date = git_info(repo)
    docs_out = SITE / "docs"
    docs_out.mkdir(parents=True, exist_ok=True)

    # Remove stale generated doc dirs/files not in PUBLIC_DOCS
    valid_slugs = {d.slug for d in PUBLIC_DOCS}
    for entry in docs_out.iterdir():
        if entry.name == "index.html":
            continue
        if entry.is_dir() and entry.name not in valid_slugs:
            for sub in sorted(entry.rglob("*"), reverse=True):
                sub.unlink() if sub.is_file() else sub.rmdir()
            entry.rmdir()
        elif entry.is_file() and entry.suffix == ".md" and entry.stem not in valid_slugs:
            entry.unlink()

    docs_for_bundle: list[tuple[DocSpec, str]] = []
    for spec in PUBLIC_DOCS:
        src = docs_src / spec.filename
        if not src.is_file():
            print(f"ERROR: Missing whitelisted doc {src}", file=sys.stderr)
            return 1
        raw_md = src.read_text(encoding="utf-8")

        # 1. Per-doc Markdown mirror
        md_mirror = rewrite_markdown_links(raw_md, spec.filename, "md")
        (docs_out / f"{spec.slug}.md").write_text(md_mirror, encoding="utf-8")

        # 2. Bundle copy with absolute URLs
        md_full = rewrite_markdown_links(raw_md, spec.filename, "full")
        docs_for_bundle.append((spec, md_full))

        # 3. HTML doc page
        title, toc, body_html = parse_markdown(raw_md, spec.filename)
        desc = extract_meta_description(raw_md, spec.summary)
        page_dir = docs_out / spec.slug
        page_dir.mkdir(parents=True, exist_ok=True)
        html_page = render_doc_page(spec, title, desc, toc, body_html, sha, tag, sync_date)
        (page_dir / "index.html").write_text(html_page, encoding="utf-8")

    # Docs hub
    (docs_out / "index.html").write_text(render_docs_hub(sha, tag, sync_date), encoding="utf-8")

    # llms.txt & llms-full.txt
    llms_txt = build_llms_txt(sha, tag, sync_date)
    (SITE / "llms.txt").write_text(llms_txt, encoding="utf-8")

    readme_md = readme_src.read_text(encoding="utf-8")
    llms_full_txt = build_llms_full_txt(readme_md, docs_for_bundle, sha, tag, sync_date)
    (SITE / "llms-full.txt").write_text(llms_full_txt, encoding="utf-8")

    # sitemap.xml
    update_sitemap(sync_date)

    print(
        f"Synced {len(PUBLIC_DOCS)} public docs from {repo.name}@{tag or sha} ({sha}):\n"
        f"  public/llms.txt:      {len(llms_txt.encode('utf-8')):,} bytes\n"
        f"  public/llms-full.txt: {len(llms_full_txt.encode('utf-8')):,} bytes\n"
        f"  public/docs/*.md:     {len(PUBLIC_DOCS)} files\n"
        f"  public/docs/*/index:  {len(PUBLIC_DOCS) + 1} HTML pages\n"
        f"  public/sitemap.xml:   {len(PUBLIC_DOCS) + 3} URLs"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
