import assert from "node:assert/strict";
import { describe, it, mock } from "node:test";
import { onRequest, onRequestPost } from "../functions/api/contact.js";
import mailerWorker from "../workers/contact-mailer/src/index.js";

function createMockKv() {
  const store = new Map();
  return {
    store,
    async get(key) {
      return store.has(key) ? store.get(key) : null;
    },
    async put(key, value) {
      store.set(key, value);
    },
  };
}

function createEnv(overrides = {}) {
  const kv = createMockKv();
  const sentToMailer = [];
  const env = {
    TURNSTILE_SECRET: "test-secret",
    TURNSTILE_HOSTNAMES: "dokimasia.dev",
    RATE_LIMIT_MAX: "5",
    RATE_LIMIT_WINDOW_SECONDS: "600",
    RATE_LIMIT_SALT: "test-salt",
    CONTACT_RATE_LIMIT: kv,
    CONTACT_MAILER: {
      async fetch(url, init) {
        sentToMailer.push({ url, body: JSON.parse(init.body) });
        return new Response(JSON.stringify({ ok: true, requestId: "req-1" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      },
    },
    ...overrides,
  };
  return { env, kv, sentToMailer };
}

function buildFormRequest(fields, options = {}) {
  const body = new URLSearchParams(fields).toString();
  return new Request("https://dokimasia.dev/api/contact", {
    method: options.method || "POST",
    headers: {
      Origin: options.origin ?? "https://dokimasia.dev",
      Accept: options.accept ?? "application/json",
      "Content-Type": options.contentType ?? "application/x-www-form-urlencoded",
      "CF-Connecting-IP": options.ip ?? "203.0.113.10",
      ...(options.headers || {}),
    },
    body,
  });
}

describe("Pages Function: /api/contact", () => {
  it("rejects non-POST methods with 405", async () => {
    const req = new Request("https://dokimasia.dev/api/contact", { method: "GET" });
    const res = await onRequest({ request: req, env: createEnv().env });
    assert.equal(res.status, 405);
    assert.equal(res.headers.get("Allow"), "POST");
  });

  it("fails closed with 503 when required bindings or secrets are missing", async () => {
    const req = buildFormRequest({
      reply_to: "alice@example.com",
      message: "Hello, this is a valid test message.",
    });
    const res = await onRequestPost({ request: req, env: {} });
    assert.equal(res.status, 503);
  });

  it("rejects multipart/form-data attachments with 415", async () => {
    const { env, sentToMailer } = createEnv();
    const req = new Request("https://dokimasia.dev/api/contact", {
      method: "POST",
      headers: {
        Origin: "https://dokimasia.dev",
        Accept: "application/json",
        "Content-Type": "multipart/form-data; boundary=----Test",
      },
      body: "------Test--",
    });
    const res = await onRequestPost({ request: req, env });
    assert.equal(res.status, 415);
    assert.equal(sentToMailer.length, 0);
  });

  it("rejects cross-origin and missing-origin requests with 403", async () => {
    const { env } = createEnv();
    const crossOrigin = buildFormRequest(
      { reply_to: "alice@example.com", message: "Valid message body text." },
      { origin: "https://evil.example" }
    );
    assert.equal((await onRequestPost({ request: crossOrigin, env })).status, 403);

    const noOrigin = new Request("https://dokimasia.dev/api/contact", {
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
      },
      body: "reply_to=alice%40example.com&message=Valid+message+body+text.",
    });
    assert.equal((await onRequestPost({ request: noOrigin, env })).status, 403);
  });

  it("rejects bodies larger than 16 KiB with 413", async () => {
    const { env } = createEnv();
    const req = buildFormRequest({
      reply_to: "alice@example.com",
      message: "a".repeat(20_000),
    });
    const res = await onRequestPost({ request: req, env });
    assert.equal(res.status, 413);
  });

  it("drops honeypot submissions quietly with 200 without invoking Turnstile or mailer", async () => {
    const { env, sentToMailer } = createEnv();
    const fetchMock = mock.method(globalThis, "fetch", async () => {
      throw new Error("Turnstile should not be called for honeypot");
    });
    try {
      const req = buildFormRequest({
        reply_to: "bot@example.com",
        message: "Buy cheap widgets now please!",
        website: "https://spam.example",
      });
      const res = await onRequestPost({ request: req, env });
      assert.equal(res.status, 200);
      assert.equal(sentToMailer.length, 0);
      assert.equal(fetchMock.mock.callCount(), 0);
    } finally {
      fetchMock.mock.restore();
    }
  });

  it("validates reply_to email and message bounds", async () => {
    const { env } = createEnv();
    const badEmail = buildFormRequest({
      reply_to: "alice@example.com\r\nBcc: evil@example.com",
      message: "Hello there, testing validation.",
    });
    const resEmail = await onRequestPost({ request: badEmail, env });
    assert.equal(resEmail.status, 400);
    assert.equal((await resEmail.json()).field, "reply_to");

    const shortMsg = buildFormRequest({
      reply_to: "alice@example.com",
      message: "Hi",
    });
    const resMsg = await onRequestPost({ request: shortMsg, env });
    assert.equal(resMsg.status, 400);
    assert.equal((await resMsg.json()).field, "message");
  });

  it("verifies Turnstile action and hostname and rejects mismatches", async () => {
    const { env, sentToMailer } = createEnv();
    const wrongActionMock = mock.method(globalThis, "fetch", async () =>
      new Response(JSON.stringify({ success: true, action: "login", hostname: "dokimasia.dev" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    try {
      const req = buildFormRequest({
        reply_to: "alice@example.com",
        message: "Hello Robin, checking in about Dokimasia.",
        "cf-turnstile-response": "tok-1",
      });
      assert.equal((await onRequestPost({ request: req, env })).status, 403);
      assert.equal(sentToMailer.length, 0);
    } finally {
      wrongActionMock.mock.restore();
    }

    const wrongHostMock = mock.method(globalThis, "fetch", async () =>
      new Response(JSON.stringify({ success: true, action: "contact", hostname: "localhost" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    try {
      const req = buildFormRequest({
        reply_to: "alice@example.com",
        message: "Hello Robin, checking in about Dokimasia.",
        "cf-turnstile-response": "tok-2",
      });
      assert.equal((await onRequestPost({ request: req, env })).status, 403);
      assert.equal(sentToMailer.length, 0);
    } finally {
      wrongHostMock.mock.restore();
    }
  });

  it("accepts a valid submission, stores only hashed IP in KV, and delivers via Service Binding", async () => {
    const { env, kv, sentToMailer } = createEnv();
    const okMock = mock.method(globalThis, "fetch", async () =>
      new Response(JSON.stringify({ success: true, action: "contact", hostname: "dokimasia.dev" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    try {
      const rawIp = "198.51.100.42";
      const req = buildFormRequest(
        {
          reply_to: "alice@example.com",
          message: "Hello Robin, quick question about self-hosting.",
          "cf-turnstile-response": "valid-token",
        },
        { ip: rawIp }
      );
      const res = await onRequestPost({ request: req, env });
      assert.equal(res.status, 200);
      const body = await res.json();
      assert.equal(body.ok, true);
      assert.equal(sentToMailer.length, 1);
      assert.equal(sentToMailer[0].body.replyTo, "alice@example.com");
      assert.equal(sentToMailer[0].body.message, "Hello Robin, quick question about self-hosting.");

      const keys = [...kv.store.keys()];
      assert.equal(keys.length, 1);
      assert.equal(keys[0].includes(rawIp), false);
    } finally {
      okMock.mock.restore();
    }
  });

  it("supports HTML response for no-JS form posts without echoing user input", async () => {
    const { env } = createEnv();
    const okMock = mock.method(globalThis, "fetch", async () =>
      new Response(JSON.stringify({ success: true, action: "contact", hostname: "dokimasia.dev" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    try {
      const req = buildFormRequest(
        {
          reply_to: "alice@example.com",
          message: "Testing HTML fallback <script>alert(1)</script> safely.",
          "cf-turnstile-response": "valid-token",
        },
        { accept: "text/html" }
      );
      const res = await onRequestPost({ request: req, env });
      assert.equal(res.status, 200);
      assert.match(res.headers.get("Content-Type") || "", /text\/html/);
      const html = await res.text();
      assert.equal(html.includes("<script>"), false);
      assert.match(html, /Back to Contact page/);
    } finally {
      okMock.mock.restore();
    }
  });

  it("enforces KV rate limiting with 429 and Retry-After", async () => {
    const { env } = createEnv({ RATE_LIMIT_MAX: "2" });
    const okMock = mock.method(globalThis, "fetch", async () =>
      new Response(JSON.stringify({ success: true, action: "contact", hostname: "dokimasia.dev" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    try {
      const makeReq = () =>
        buildFormRequest(
          {
            reply_to: "alice@example.com",
            message: "Testing rate limit window enforcement.",
            "cf-turnstile-response": "tok",
          },
          { ip: "203.0.113.99" }
        );
      assert.equal((await onRequestPost({ request: makeReq(), env })).status, 200);
      assert.equal((await onRequestPost({ request: makeReq(), env })).status, 200);
      const third = await onRequestPost({ request: makeReq(), env });
      assert.equal(third.status, 429);
      assert.ok(Number(third.headers.get("Retry-After")) >= 1);
    } finally {
      okMock.mock.restore();
    }
  });
});

describe("Companion Worker: contact-mailer", () => {
  it("sends plain-text email with pinned recipient/sender and zero attachments", async () => {
    const sent = [];
    const env = {
      CONTACT_FROM_EMAIL: "contact@dokimasia.dev",
      CONTACT_TO_EMAIL: "robin@example.com",
      EMAIL: {
        async send(msg) {
          sent.push(msg);
          return { messageId: "msg-123" };
        },
      },
    };
    const req = new Request("https://contact-mailer.internal/send", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        replyTo: "visitor@example.com",
        message: "Hello Robin, thanks for Dokimasia!",
        submittedAt: "2026-12-27T14:00:00Z",
        requestId: "req-abc-123",
      }),
    });
    const res = await mailerWorker.fetch(req, env);
    assert.equal(res.status, 200);
    assert.equal(sent.length, 1);
    assert.equal(sent[0].to, "robin@example.com");
    assert.deepEqual(sent[0].from, { email: "contact@dokimasia.dev", name: "Dokimasia Contact Form" });
    assert.equal(sent[0].replyTo, "visitor@example.com");
    assert.equal(sent[0].html, undefined);
    assert.equal(sent[0].attachments, undefined);
    assert.match(sent[0].text, /Hello Robin, thanks for Dokimasia!/);
  });

  it("rejects wrong path, CRLF replyTo, and unconfigured bindings", async () => {
    const env = {
      CONTACT_FROM_EMAIL: "contact@dokimasia.dev",
      CONTACT_TO_EMAIL: "robin@example.com",
      EMAIL: { async send() {} },
    };

    const badPath = new Request("https://contact-mailer.internal/other", { method: "POST" });
    assert.equal((await mailerWorker.fetch(badPath, env)).status, 404);

    const crlfReq = new Request("https://contact-mailer.internal/send", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        replyTo: "a@example.com\nBcc: x@example.com",
        message: "Valid body content here.",
      }),
    });
    assert.equal((await mailerWorker.fetch(crlfReq, env)).status, 400);

    const unconfigured = new Request("https://contact-mailer.internal/send", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        replyTo: "a@example.com",
        message: "Valid body content here.",
      }),
    });
    assert.equal((await mailerWorker.fetch(unconfigured, {})).status, 503);
  });

  it("maps EMAIL rate-limit errors to 429 cleanly", async () => {
    const env = {
      CONTACT_FROM_EMAIL: "contact@dokimasia.dev",
      CONTACT_TO_EMAIL: "robin@example.com",
      EMAIL: {
        async send() {
          const err = new Error("quota");
          err.code = "E_RATE_LIMIT_EXCEEDED";
          throw err;
        },
      },
    };
    const req = new Request("https://contact-mailer.internal/send", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        replyTo: "visitor@example.com",
        message: "Hello Robin, testing rate limit mapping.",
      }),
    });
    const res = await mailerWorker.fetch(req, env);
    assert.equal(res.status, 429);
  });
});
