/**
 * Cloudflare Pages Function: POST /api/contact
 *
 * Security controls (fail-closed):
 * 1. Method, Content-Type (blocks multipart/form-data attachments), and 16 KiB body cap.
 * 2. Exact Origin / Referer check against TURNSTILE_HOSTNAMES.
 * 3. Fixed-window IP-hash rate limiting via Workers KV (CONTACT_RATE_LIMIT).
 *    Note: KV is eventually consistent; pair with a Cloudflare WAF rate-limiting rule.
 * 4. Hidden honeypot field check (returns quiet 200 without sending).
 * 5. Strict field validation (reply_to email + plain-text message, CRLF/NUL rejected).
 * 6. Canonical Cloudflare Turnstile Siteverify (success, action === "contact", hostname allowlist).
 * 7. Internal Service Binding call to companion Worker (CONTACT_MAILER) using send_email.
 *
 * Privacy: never logs reply_to, message content, or raw client IP addresses.
 */

const EXPECTED_ACTION = "contact";
const MAX_BODY_BYTES = 16 * 1024; // 16 KiB hard limit (plain text only, no attachments)
const MAX_EMAIL_LEN = 254;
const MIN_MESSAGE_LEN = 10;
const MAX_MESSAGE_LEN = 4000;
const MAX_TOKEN_LEN = 2048;
const DEFAULT_RATE_LIMIT_MAX = 5;
const DEFAULT_RATE_LIMIT_WINDOW_SECONDS = 600; // 10 minutes
const SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify";
const SITEVERIFY_TIMEOUT_MS = 10_000;
const MAILER_URL = "https://contact-mailer.internal/send";

// Strict single-line email check without nested quantifiers (ReDoS-safe)
const EMAIL_RE = /^[^\s@<>()[\]\\,;:"]{1,64}@[^\s@<>()[\]\\,;:"]+\.[A-Za-z0-9-]{2,63}$/;
const CONTROL_CHARS_RE = /[\u0000-\u001F\u007F]/;

function baseSecurityHeaders() {
  return {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
  };
}

function prefersJson(request) {
  const accept = request.headers.get("Accept") || "";
  if (accept.includes("application/json")) return true;
  const contentType = request.headers.get("Content-Type") || "";
  return contentType.includes("application/json");
}

function escapeHtml(text) {
  return String(text)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function respond(request, status, payload, extraHeaders = {}) {
  const headers = { ...baseSecurityHeaders(), ...extraHeaders };

  if (prefersJson(request)) {
    return new Response(JSON.stringify(payload), {
      status,
      headers: {
        ...headers,
        "Content-Type": "application/json; charset=utf-8",
      },
    });
  }

  const heading = payload.ok ? "Message received" : "Could not send message";
  const bodyText = payload.ok
    ? payload.message || "Thank you — your message has been sent to Robin."
    : payload.error || "Please return to the contact page and try again.";

  const html = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>${escapeHtml(heading)} — Dokimasia</title>
</head>
<body>
<main>
<h1>${escapeHtml(heading)}</h1>
<p>${escapeHtml(bodyText)}</p>
<p><a href="/contact/">Back to Contact page</a></p>
</main>
</body>
</html>`;

  return new Response(html, {
    status,
    headers: {
      ...headers,
      "Content-Type": "text/html; charset=utf-8",
    },
  });
}

function parseExpectedHostnames(raw) {
  return new Set(
    String(raw || "")
      .split(",")
      .map((item) => item.trim().toLowerCase())
      .filter(Boolean)
  );
}

function parsePositiveInt(raw, fallback, min, max) {
  const parsed = Number.parseInt(String(raw ?? ""), 10);
  if (!Number.isFinite(parsed) || parsed < min || parsed > max) return fallback;
  return parsed;
}

function extractRequestOriginHostname(request) {
  const origin = request.headers.get("Origin");
  if (origin) {
    if (origin === "null") return null;
    try {
      const parsed = new URL(origin);
      if (parsed.protocol !== "https:" && parsed.protocol !== "http:") return null;
      return parsed.hostname.toLowerCase();
    } catch {
      return null;
    }
  }

  const referer = request.headers.get("Referer");
  if (referer) {
    try {
      const parsed = new URL(referer);
      if (parsed.protocol !== "https:" && parsed.protocol !== "http:") return null;
      return parsed.hostname.toLowerCase();
    } catch {
      return null;
    }
  }

  return null;
}

async function readBoundedText(request, maxBytes) {
  const contentLength = request.headers.get("Content-Length");
  if (contentLength) {
    const declared = Number.parseInt(contentLength, 10);
    if (Number.isFinite(declared) && declared > maxBytes) {
      return { ok: false, reason: "too_large" };
    }
  }

  if (!request.body) {
    return { ok: true, text: "" };
  }

  const reader = request.body.getReader();
  const chunks = [];
  let total = 0;

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > maxBytes) {
      await reader.cancel().catch(() => {});
      return { ok: false, reason: "too_large" };
    }
    chunks.push(value);
  }

  const merged = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    merged.set(chunk, offset);
    offset += chunk.byteLength;
  }

  return { ok: true, text: new TextDecoder("utf-8", { fatal: false }).decode(merged) };
}

function parseBody(contentType, rawText) {
  const lower = contentType.toLowerCase();
  if (lower.includes("application/x-www-form-urlencoded")) {
    const params = new URLSearchParams(rawText);
    return {
      reply_to: params.get("reply_to") ?? "",
      message: params.get("message") ?? "",
      website: params.get("website") ?? "",
      turnstileToken: params.get("cf-turnstile-response") ?? "",
    };
  }

  if (lower.includes("application/json")) {
    let parsed;
    try {
      parsed = JSON.parse(rawText);
    } catch {
      return null;
    }
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return null;
    }
    return {
      reply_to: typeof parsed.reply_to === "string" ? parsed.reply_to : "",
      message: typeof parsed.message === "string" ? parsed.message : "",
      website: typeof parsed.website === "string" ? parsed.website : "",
      turnstileToken:
        typeof parsed["cf-turnstile-response"] === "string" ? parsed["cf-turnstile-response"] : "",
    };
  }

  return null;
}

async function sha256Hex(input) {
  const data = new TextEncoder().encode(input);
  const digest = await crypto.subtle.digest("SHA-256", data);
  const bytes = new Uint8Array(digest);
  let hex = "";
  for (const byte of bytes) {
    hex += byte.toString(16).padStart(2, "0");
  }
  return hex;
}

async function checkRateLimit(env, clientIp) {
  const maxRequests = parsePositiveInt(env.RATE_LIMIT_MAX, DEFAULT_RATE_LIMIT_MAX, 1, 100);
  const windowSeconds = parsePositiveInt(
    env.RATE_LIMIT_WINDOW_SECONDS,
    DEFAULT_RATE_LIMIT_WINDOW_SECONDS,
    60,
    86_400
  );

  const nowSeconds = Math.floor(Date.now() / 1000);
  const bucket = Math.floor(nowSeconds / windowSeconds);
  const retryAfter = Math.max(1, (bucket + 1) * windowSeconds - nowSeconds);

  const salt = typeof env.RATE_LIMIT_SALT === "string" ? env.RATE_LIMIT_SALT : "";
  const ipHash = (await sha256Hex(`${salt}:${bucket}:${clientIp || "unknown"}`)).slice(0, 32);
  const key = `rl:${bucket}:${ipHash}`;

  const rawCount = await env.CONTACT_RATE_LIMIT.get(key);
  const currentCount = rawCount ? Number.parseInt(rawCount, 10) : 0;
  const safeCount = Number.isFinite(currentCount) && currentCount > 0 ? currentCount : 0;

  if (safeCount >= maxRequests) {
    return { allowed: false, retryAfter };
  }

  await env.CONTACT_RATE_LIMIT.put(key, String(safeCount + 1), {
    expirationTtl: Math.max(60, windowSeconds + 60),
  });

  return { allowed: true, retryAfter };
}

function validateFields(fields) {
  const replyTo = String(fields.reply_to || "").trim();
  const message = String(fields.message || "").replaceAll("\r\n", "\n").trim();

  if (
    replyTo.length < 3 ||
    replyTo.length > MAX_EMAIL_LEN ||
    CONTROL_CHARS_RE.test(replyTo) ||
    !EMAIL_RE.test(replyTo)
  ) {
    return {
      ok: false,
      field: "reply_to",
      error: "Please enter a valid reply email address in the format you@example.com.",
    };
  }

  if (
    message.length < MIN_MESSAGE_LEN ||
    message.length > MAX_MESSAGE_LEN ||
    message.includes("\u0000")
  ) {
    return {
      ok: false,
      field: "message",
      error: `Please enter a message between ${MIN_MESSAGE_LEN} and ${MAX_MESSAGE_LEN} characters.`,
    };
  }

  return { ok: true, replyTo, message };
}

async function verifyTurnstile({ secret, token, expectedHostnames, clientIp }) {
  if (typeof token !== "string" || token.length === 0 || token.length > MAX_TOKEN_LEN) {
    return false;
  }

  const formBody = new URLSearchParams({
    secret,
    response: token,
  });
  if (clientIp) {
    formBody.set("remoteip", clientIp);
  }

  try {
    const res = await fetch(SITEVERIFY_URL, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      signal: AbortSignal.timeout(SITEVERIFY_TIMEOUT_MS),
      body: formBody,
    });
    if (!res.ok) return false;
    const result = await res.json();
    if (
      !result ||
      result.success !== true ||
      result.action !== EXPECTED_ACTION ||
      typeof result.hostname !== "string" ||
      !expectedHostnames.has(result.hostname.toLowerCase())
    ) {
      return false;
    }
    return true;
  } catch {
    return false;
  }
}

export async function onRequestPost(context) {
  const { request, env } = context;
  const requestId = crypto.randomUUID();

  // Fail closed if required security bindings or secrets are missing.
  const expectedHostnames = parseExpectedHostnames(env?.TURNSTILE_HOSTNAMES);
  const turnstileSecret = typeof env?.TURNSTILE_SECRET === "string" ? env.TURNSTILE_SECRET.trim() : "";

  if (
    !turnstileSecret ||
    expectedHostnames.size === 0 ||
    !env?.CONTACT_RATE_LIMIT ||
    typeof env.CONTACT_RATE_LIMIT.get !== "function" ||
    typeof env.CONTACT_RATE_LIMIT.put !== "function" ||
    !env?.CONTACT_MAILER ||
    typeof env.CONTACT_MAILER.fetch !== "function"
  ) {
    console.error(JSON.stringify({ event: "contact_unconfigured", requestId }));
    return respond(request, 503, {
      ok: false,
      error: "The contact form is temporarily unavailable. Please try again later.",
    });
  }

  // Reject multipart/form-data (no attachments allowed) and unexpected content types.
  const contentType = request.headers.get("Content-Type") || "";
  if (contentType.toLowerCase().includes("multipart/form-data")) {
    return respond(request, 415, {
      ok: false,
      error: "Attachments are disabled. Please submit a plain-text message without files.",
    });
  }
  if (
    !contentType.toLowerCase().includes("application/x-www-form-urlencoded") &&
    !contentType.toLowerCase().includes("application/json")
  ) {
    return respond(request, 415, {
      ok: false,
      error: "Unsupported request format.",
    });
  }

  // Same-origin CSRF guard against allowed frontend hostnames.
  const originHostname = extractRequestOriginHostname(request);
  if (!originHostname || !expectedHostnames.has(originHostname)) {
    console.warn(JSON.stringify({ event: "contact_origin_rejected", requestId }));
    return respond(request, 403, {
      ok: false,
      error: "Request origin was not accepted. Please submit the form directly from dokimasia.dev.",
    });
  }

  // Enforce bounded request body size before parsing.
  const bodyRead = await readBoundedText(request, MAX_BODY_BYTES);
  if (!bodyRead.ok) {
    return respond(request, 413, {
      ok: false,
      error: "Message payload is too large. Keep your message under 4,000 characters with no attachments.",
    });
  }

  const fields = parseBody(contentType, bodyRead.text);
  if (!fields) {
    return respond(request, 400, {
      ok: false,
      error: "Could not read form submission. Please check your entries and try again.",
    });
  }

  // Server-side rate limit keyed on salted SHA-256 hash of CF-Connecting-IP (no raw IPs stored).
  const clientIp = (request.headers.get("CF-Connecting-IP") || "").trim();
  let rate;
  try {
    rate = await checkRateLimit(env, clientIp);
  } catch {
    console.error(JSON.stringify({ event: "contact_ratelimit_error", requestId }));
    return respond(request, 503, {
      ok: false,
      error: "The contact form is temporarily unavailable. Please try again later.",
    });
  }

  if (!rate.allowed) {
    console.warn(JSON.stringify({ event: "contact_rate_limited", requestId }));
    return respond(
      request,
      429,
      {
        ok: false,
        error: "Too many messages submitted recently. Please wait a few minutes and try again.",
      },
      { "Retry-After": String(rate.retryAfter) }
    );
  }

  // Hidden honeypot field: acknowledge quietly without invoking Turnstile or sending mail.
  if (typeof fields.website === "string" && fields.website.trim().length > 0) {
    console.info(JSON.stringify({ event: "contact_honeypot_dropped", requestId }));
    return respond(request, 200, {
      ok: true,
      message: "Thank you — your message has been sent to Robin.",
    });
  }

  // Validate reply email and plain-text message.
  const validated = validateFields(fields);
  if (!validated.ok) {
    return respond(request, 400, {
      ok: false,
      field: validated.field,
      error: validated.error,
    });
  }

  // Canonical Cloudflare Turnstile Siteverify (must pass success, action, and hostname checks).
  const turnstileOk = await verifyTurnstile({
    secret: turnstileSecret,
    token: fields.turnstileToken,
    expectedHostnames,
    clientIp,
  });
  if (!turnstileOk) {
    console.warn(JSON.stringify({ event: "contact_turnstile_failed", requestId }));
    return respond(request, 403, {
      ok: false,
      error: "Verification failed or expired. Please complete the check again and resend.",
    });
  }

  // Deliver via internal Service Binding to companion contact-mailer Worker.
  try {
    const mailRes = await env.CONTACT_MAILER.fetch(MAILER_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        replyTo: validated.replyTo,
        message: validated.message,
        submittedAt: new Date().toISOString(),
        requestId,
      }),
    });

    if (!mailRes.ok) {
      console.error(JSON.stringify({ event: "contact_mailer_failed", requestId, status: mailRes.status }));
      const status = mailRes.status === 429 ? 429 : 502;
      return respond(request, status, {
        ok: false,
        error:
          status === 429
            ? "Message delivery is temporarily rate-limited. Please try again in a few minutes."
            : "Could not deliver your message right now. Please try again later.",
      });
    }
  } catch {
    console.error(JSON.stringify({ event: "contact_mailer_exception", requestId }));
    return respond(request, 502, {
      ok: false,
      error: "Could not deliver your message right now. Please try again later.",
    });
  }

  console.info(JSON.stringify({ event: "contact_sent", requestId }));
  return respond(request, 200, {
    ok: true,
    message: "Thank you — your message has been sent to Robin.",
  });
}

export function onRequest(context) {
  if (context.request.method === "POST") {
    return onRequestPost(context);
  }
  return new Response(JSON.stringify({ ok: false, error: "Method not allowed." }), {
    status: 405,
    headers: {
      ...baseSecurityHeaders(),
      Allow: "POST",
      "Content-Type": "application/json; charset=utf-8",
    },
  });
}
