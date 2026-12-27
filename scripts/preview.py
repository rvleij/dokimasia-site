#!/usr/bin/env python3
"""Local static preview server for public/ that enforces Cloudflare _headers rules."""
from __future__ import annotations

import functools
import http.server
from pathlib import Path
import socketserver
import sys

ROOT = Path(__file__).resolve().parents[1] / "public"
DEFAULT_PORT = 8788


def load_headers(path: Path) -> list[tuple[str, list[tuple[str, str]]]]:
    blocks: list[tuple[str, list[tuple[str, str]]]] = []
    current_pattern: str | None = None
    current_headers: list[tuple[str, str]] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip():
            continue
        if not raw_line.startswith((" ", "\t")):
            if current_pattern is not None:
                blocks.append((current_pattern, current_headers))
            current_pattern = raw_line.strip()
            current_headers = []
        elif current_pattern is not None:
            stripped = raw_line.strip()
            if stripped.startswith("!"):
                current_headers.append((stripped[1:].strip(), None))
            elif ":" in stripped:
                name, val = stripped.split(":", 1)
                current_headers.append((name.strip(), val.strip()))
    if current_pattern is not None:
        blocks.append((current_pattern, current_headers))
    return blocks


HEADER_BLOCKS = load_headers(ROOT / "_headers")


def match_pattern(pattern: str, req_path: str) -> bool:
    if pattern == "/*":
        return True
    if pattern.endswith("/*"):
        return req_path.startswith(pattern[:-1])
    return req_path == pattern


class PreviewHandler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".webp": "image/webp",
        ".woff2": "font/woff2",
        ".svg": "image/svg+xml",
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".html": "text/html; charset=utf-8",
    }

    def end_headers(self) -> None:
        clean_path = self.path.split("?", 1)[0]
        resolved: list[tuple[str, str]] = []
        for pattern, headers in HEADER_BLOCKS:
            if match_pattern(pattern, clean_path):
                for name, val in headers:
                    if val is None:
                        resolved = [(n, v) for (n, v) in resolved if n.lower() != name.lower()]
                        continue
                    if name.lower() == "strict-transport-security":
                        continue
                    resolved.append((name, val))
        for name, val in resolved:
            self.send_header(name, val)
        super().end_headers()

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        if code == 404 and (ROOT / "404.html").exists():
            body = (ROOT / "404.html").read_bytes()
            self.send_response(404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().send_error(code, message, explain)


class ReusableTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PORT
    handler = functools.partial(PreviewHandler, directory=str(ROOT))
    with ReusableTCPServer(("127.0.0.1", port), handler) as httpd:
        print(f"Serving {ROOT} at http://127.0.0.1:{port}/", flush=True)
        httpd.serve_forever()
