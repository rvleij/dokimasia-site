# Contact Form Setup (`dokimasia.dev/contact/`)

The Contact page uses a zero-dependency **Cloudflare Pages Function** (`functions/api/contact.js`) paired with:

- **Cloudflare Turnstile** (server-side Siteverify checking `success`, `action === "contact"`, and `hostname`)
- **Workers KV fixed-window rate limiting** (`CONTACT_RATE_LIMIT`, keyed on a salted SHA-256 hash of `CF-Connecting-IP` — raw IPs are never stored)
- **Hidden honeypot field** (`website`, off-screen and hidden from keyboard/assistive tech)
- **Strict plain-text validation & anti-attachment checks** (`multipart/form-data` returns `415`, request bodies are capped at 16 KiB, `reply_to` and `message` reject control/null characters)
- **Companion Worker (`workers/contact-mailer`)** using Cloudflare's native `send_email` binding over an internal **Service Binding** (no new third-party email vendor, no API keys to rotate, no public `workers.dev` URL)

> Because Cloudflare Pages Functions cannot bind `send_email` directly, the companion Worker owns that single binding and stays private (`workers_dev: false`, `preview_urls: false`).

## 1. Set up Cloudflare Email Service / Email Routing

1. In the Cloudflare dashboard for `dokimasia.dev`, ensure **Email Routing** has Robin's destination inbox added and **verified**.
2. Go to **Compute → Email Service → Email Sending** and onboard `dokimasia.dev` (required for sending from `contact@dokimasia.dev` via the structured `send_email` binding). Review the DNS records Cloudflare adds (SPF, DKIM, bounce MX, and DMARC if absent).

## 2. Deploy the companion `contact-mailer` Worker

```bash
cd workers/contact-mailer
cp wrangler.jsonc.example wrangler.jsonc
# Edit wrangler.jsonc: replace destination_address with Robin's verified inbox
# (keep wrangler.jsonc gitignored or out of public commits so your address stays private).

npx wrangler deploy
npx wrangler secret put CONTACT_TO_EMAIL
# Paste Robin's verified destination address when prompted.
```

> Do **not** commit your private `wrangler.jsonc` containing `destination_address`. Consider adding `workers/contact-mailer/wrangler.jsonc` locally or storing it in a private ops repo.

## 3. Create the Cloudflare Turnstile widget

1. In the Cloudflare dashboard, go to **Turnstile → Add widget**.
2. Name it `dokimasia-contact`, choose **Managed** mode, and add hostnames:
   - `dokimasia.dev`
   - `localhost` (local testing only)
   - `127.0.0.1` (local testing only)
3. Copy the **Site Key** and replace `REPLACE_WITH_TURNSTILE_SITEKEY` in `public/contact/index.html`.
4. Keep the **Secret Key** private and store it as `TURNSTILE_SECRET` on the `dokimasia` Pages project (Step 5).

> **Important:** In production (`TURNSTILE_HOSTNAMES`), set **only** `dokimasia.dev` — never include `localhost` or `127.0.0.1`.

## 4. Create the Workers KV namespace for rate limiting

```bash
npx wrangler kv namespace create CONTACT_RATE_LIMIT
```

Note the returned namespace ID.

## 5. Attach bindings & secrets to the `dokimasia` Pages project

In the Cloudflare dashboard (**Workers & Pages → dokimasia → Settings**), or by pulling your existing config first (`npx wrangler pages download config dokimasia`) and comparing with `wrangler.jsonc.example`:

- **Bindings** (Production):
  - KV namespace: `CONTACT_RATE_LIMIT` → namespace created in Step 4
  - Service binding: `CONTACT_MAILER` → Worker `dokimasia-contact-mailer`
- **Variables** (Production):
  - `TURNSTILE_HOSTNAMES` = `dokimasia.dev`
  - `RATE_LIMIT_MAX` = `5` (optional, default `5`)
  - `RATE_LIMIT_WINDOW_SECONDS` = `600` (optional, default `600`)
- **Secrets** (encrypted, Production):
  - `TURNSTILE_SECRET` = Turnstile widget secret key from Step 3
  - `RATE_LIMIT_SALT` = random secret (`openssl rand -hex 32`)

For Preview deployments (`*.pages.dev`), either leave the form unconfigured (it fails closed with `503`) or configure a separate preview KV namespace and preview Turnstile hostname.

Note that `public/_routes.json` restricts Functions invocation strictly to `/api/contact`, so all static pages and assets stay unlimited and free.

## 6. Add a Cloudflare WAF rate-limiting rule (recommended outer layer)

Workers KV counters are eventually consistent, so pair them with an edge WAF rule:

1. In Cloudflare dashboard for `dokimasia.dev`, go to **Security → WAF → Rate limiting rules**.
2. Create a rule matching:
   - `(http.request.method eq "POST" and http.request.uri.path eq "/api/contact")`
3. Set threshold (e.g., **10 requests per 1 minute** per IP) and action **Block** (or **Managed Challenge**).

## 7. Verify end-to-end

After deploying `main`:

1. Confirm `GET /contact/` loads cleanly with zero CSP errors in browser DevTools and that Turnstile renders.
2. Confirm `POST /api/contact` rejects:
   - `multipart/form-data` (`415`)
   - cross-origin `Origin` (`403`)
   - invalid email / short message (`400`)
   - missing/replayed Turnstile token (`403`)
3. Send one real test submission from `https://dokimasia.dev/contact/` and confirm it arrives in Robin's inbox with `Reply-To` set correctly.
4. Replay the same Turnstile token and confirm Cloudflare rejects it (`403`).
