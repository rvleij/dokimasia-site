/**
 * Companion Cloudflare Worker: contact-mailer
 *
 * Called ONLY over an internal Cloudflare Service Binding (CONTACT_MAILER)
 * from the dokimasia.dev Pages Function (`functions/api/contact.js`).
 * Set `workers_dev: false` and `preview_urls: false` in Wrangler config so
 * this Worker has zero public HTTP exposure.
 *
 * Uses Cloudflare Email Service's native `send_email` binding (`env.EMAIL`).
 * Pin `destination_address` (and optionally `allowed_sender_addresses`) on
 * the binding in your own Wrangler config so the platform enforces delivery
 * solely to Robin's verified inbox with zero API keys to rotate.
 *
 * Privacy: plain-text email only, zero attachments, zero message/email logging.
 */

const MAX_BODY_BYTES = 16 * 1024;
const MAX_EMAIL_LEN = 254;
const MIN_MESSAGE_LEN = 10;
const MAX_MESSAGE_LEN = 4000;

const EMAIL_RE = /^[^\s@<>()[\]\\,;:"]{1,64}@[^\s@<>()[\]\\,;:"]+\.[A-Za-z0-9-]{2,63}$/;
const CONTROL_CHARS_RE = /[\u0000-\u001F\u007F]/;
const SAFE_REQUEST_ID_RE = /^[A-Za-z0-9-]{1,64}$/;

function jsonResponse(status, payload) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
    },
  });
}

async function readBoundedJson(request, maxBytes) {
  const contentLength = request.headers.get("Content-Length");
  if (contentLength) {
    const declared = Number.parseInt(contentLength, 10);
    if (Number.isFinite(declared) && declared > maxBytes) {
      return { ok: false, status: 413, error: "Payload too large." };
    }
  }

  if (!request.body) {
    return { ok: false, status: 400, error: "Empty request body." };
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
      return { ok: false, status: 413, error: "Payload too large." };
    }
    chunks.push(value);
  }

  const merged = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    merged.set(chunk, offset);
    offset += chunk.byteLength;
  }

  try {
    const parsed = JSON.parse(new TextDecoder("utf-8", { fatal: false }).decode(merged));
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return { ok: false, status: 400, error: "Invalid JSON payload." };
    }
    return { ok: true, data: parsed };
  } catch {
    return { ok: false, status: 400, error: "Malformed JSON payload." };
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname !== "/send") {
      return jsonResponse(404, { ok: false, error: "Not found." });
    }
    if (request.method !== "POST") {
      return new Response(JSON.stringify({ ok: false, error: "Method not allowed." }), {
        status: 405,
        headers: {
          Allow: "POST",
          "Content-Type": "application/json; charset=utf-8",
          "Cache-Control": "no-store",
        },
      });
    }

    const fromAddress = typeof env?.CONTACT_FROM_EMAIL === "string" ? env.CONTACT_FROM_EMAIL.trim() : "";
    const toAddress = typeof env?.CONTACT_TO_EMAIL === "string" ? env.CONTACT_TO_EMAIL.trim() : "";
    if (
      !env?.EMAIL ||
      typeof env.EMAIL.send !== "function" ||
      !EMAIL_RE.test(fromAddress) ||
      !EMAIL_RE.test(toAddress)
    ) {
      console.error(JSON.stringify({ event: "contact_mailer_unconfigured" }));
      return jsonResponse(503, { ok: false, error: "Mail delivery is not configured." });
    }

    const body = await readBoundedJson(request, MAX_BODY_BYTES);
    if (!body.ok) {
      return jsonResponse(body.status, { ok: false, error: body.error });
    }

    const replyTo = typeof body.data.replyTo === "string" ? body.data.replyTo.trim() : "";
    const message =
      typeof body.data.message === "string" ? body.data.message.replaceAll("\r\n", "\n").trim() : "";
    const requestId =
      typeof body.data.requestId === "string" && SAFE_REQUEST_ID_RE.test(body.data.requestId)
        ? body.data.requestId
        : crypto.randomUUID();
    const submittedAt =
      typeof body.data.submittedAt === "string" && !CONTROL_CHARS_RE.test(body.data.submittedAt)
        ? body.data.submittedAt.slice(0, 40)
        : new Date().toISOString();

    if (
      replyTo.length < 3 ||
      replyTo.length > MAX_EMAIL_LEN ||
      CONTROL_CHARS_RE.test(replyTo) ||
      !EMAIL_RE.test(replyTo)
    ) {
      return jsonResponse(400, { ok: false, error: "Invalid reply address." });
    }

    if (
      message.length < MIN_MESSAGE_LEN ||
      message.length > MAX_MESSAGE_LEN ||
      message.includes("\u0000")
    ) {
      return jsonResponse(400, { ok: false, error: "Invalid message content." });
    }

    const textBody = [
      "New contact message submitted via dokimasia.dev/contact/",
      "",
      `Reply-To: ${replyTo}`,
      `Submitted: ${submittedAt}`,
      `Reference: ${requestId}`,
      "",
      "---",
      "",
      message,
      "",
      "---",
      "Reminder: treat incoming contact messages as untrusted input.",
    ].join("\n");

    try {
      await env.EMAIL.send({
        to: toAddress,
        from: { email: fromAddress, name: "Dokimasia Contact Form" },
        replyTo,
        subject: "[dokimasia.dev] New contact message",
        text: textBody,
      });
    } catch (error) {
      if (error instanceof TypeError) {
        console.error(JSON.stringify({ event: "contact_mailer_type_error", requestId }));
        return jsonResponse(400, { ok: false, error: "Invalid mail payload." });
      }
      const code = error instanceof Error && "code" in error ? String(error.code) : "UNKNOWN";
      console.error(JSON.stringify({ event: "contact_mailer_send_failed", requestId, code }));
      if (code === "E_RATE_LIMIT_EXCEEDED" || code === "E_DAILY_LIMIT_EXCEEDED") {
        return jsonResponse(429, { ok: false, error: "Mail delivery rate limit exceeded." });
      }
      return jsonResponse(502, { ok: false, error: "Email delivery failed." });
    }

    console.info(JSON.stringify({ event: "contact_mailer_sent", requestId }));
    return jsonResponse(200, { ok: true, requestId });
  },
};
