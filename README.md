# Dokimasia Website (`dokimasia.dev`)

Public marketing landing page for **[Dokimasia](https://dokimasia.dev)** — open-source, self-hosted AI + deterministic email security (application source in [`rvleij/dokimasia`](https://github.com/rvleij/dokimasia)).

Built with zero build steps, zero runtime dependencies, self-hosted variable fonts, WebP + PNG portal screenshots, strict CSP headers, and [Modern Web Guidance](https://developer.chrome.com/docs/modern-web-guidance).

## Repository Layout

- `public/` — Deployable static site root served on Cloudflare Pages (`index.html`, `404.html`, `compare/`, `contact/`, `docs/`, `llms.txt`, `llms-full.txt`, `favicon.svg`, `robots.txt`, `sitemap.xml`, `_headers`, `_routes.json`, `assets/`).
- `functions/` — Cloudflare Pages Function (`api/contact.js`) protecting the private contact form with Turnstile verification, KV-backed IP-hash rate limiting, honeypot filtering, and strict plain-text validation.
- `workers/contact-mailer/` — Internal companion Worker using Cloudflare's native `send_email` binding, called solely over a Service Binding (`workers_dev: false`). See [`docs/contact-form-setup.md`](docs/contact-form-setup.md) for deployment steps.
- `scripts/sync_docs.py` — Syncs curated public docs from `../dokimasia/docs/` into `public/docs/`, `public/llms.txt`, `public/llms-full.txt`, and `public/sitemap.xml` (pure Python stdlib).
- `scripts/preview.py` — Local HTTP preview server enforcing `public/_headers`.
- `scripts/audit_site.py` — Checks unique IDs, anchors, image dimensions, CSP hygiene, jargon boundaries on marketing pages, docs links, `llms.txt`/`llms-full.txt`, and layout safety.
- `scripts/sync-screenshots.sh` — Copies redacted `portal-*.png` screenshots from `../dokimasia/docs/images` and encodes `.webp` versions with `cwebp`.
- `.github/workflows/` — SHA-pinned CI audits (`ci.yml`) and Cloudflare Pages deployment (`deploy.yml`).

## Local Preview & Audits

```bash
# Run integrity & Modern Web Guidance checks
python3 scripts/audit_site.py
npx --yes modern-web-guidance@latest legacy-scan public

# Preview locally with _headers CSP rules active
python3 scripts/preview.py
# Open http://127.0.0.1:8788/
```

## Syncing Documentation & Portal Screenshots

When documentation or portal screenshots change in `rvleij/dokimasia`:

```bash
python3 scripts/sync_docs.py /path/to/dokimasia
./scripts/sync-screenshots.sh /path/to/dokimasia
```

## Enabling Automatic Cloudflare Pages Deploys

Pushes to `main` automatically run `audit_site.py` and deploy `public/` to the `dokimasia` Cloudflare Pages project once two GitHub repository secrets are configured under **Settings → Secrets and variables → Actions**:

1. `CLOUDFLARE_API_TOKEN` — API token with **Account · Cloudflare Pages · Edit** permission.
2. `CLOUDFLARE_ACCOUNT_ID` — Your Cloudflare account ID.

Until those secrets are added, the `deploy` workflow skips deployment cleanly with an informational notice.

## License

Website source and scripts in this repository are licensed under the [MIT License](LICENSE). The Dokimasia email security application itself is licensed under `AGPL-3.0-or-later`.
