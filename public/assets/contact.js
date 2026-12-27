/* Dokimasia — Contact page progressive enhancement.
 * Strict CSP safe: zero inline style mutations, zero HTML string sinks.
 * Follows Modern Web Guidance for :user-invalid ARIA synchronization and
 * Cloudflare Turnstile explicit widget lifecycle (single-use token reset).
 */

const TURNSTILE_PLACEHOLDER_SITEKEY = "REPLACE_WITH_TURNSTILE_SITEKEY";

const linkError = (el, shown) => {
  const errorId = el.dataset.error;
  if (!errorId) return;
  const ids = (el.getAttribute("aria-describedby") || "")
    .split(/\s+/)
    .filter((id) => id && id !== errorId);
  if (shown) ids.push(errorId);
  if (ids.length) el.setAttribute("aria-describedby", ids.join(" "));
  else el.removeAttribute("aria-describedby");
};

const spokenText = (node) => {
  const copy = node.cloneNode(true);
  copy.querySelectorAll('[aria-hidden="true"]').forEach((n) => n.remove());
  copy.querySelectorAll('[role="img"][aria-label]').forEach((n) => {
    n.replaceWith(`${n.getAttribute("aria-label")}: `);
  });
  return copy.textContent.replace(/\s+/g, " ").trim();
};

function initAccessibleValidation(form) {
  const supportsUserInvalid = Boolean(window.CSS?.supports?.("selector(:user-invalid)"));
  const announcer = document.createElement("div");
  announcer.setAttribute("aria-live", "polite");
  announcer.classList.add("visually-hidden");
  document.body.append(announcer);

  let announceTimer;
  let announcedField;

  const flagged = new WeakSet();
  const announced = new WeakSet();
  const dirtyState = new WeakMap();

  const announceError = (el) => {
    const error = el.dataset.error ? document.getElementById(el.dataset.error) : null;
    if (!error) return;
    const label = el.labels?.[0] ? `${spokenText(el.labels[0])}: ` : "";
    clearTimeout(announceTimer);
    announcer.textContent = "";
    announcedField = el;
    announceTimer = setTimeout(() => {
      announcer.textContent = label + spokenText(error);
    }, 500);
  };

  const applyValidityState = (el, invalid, announce = false) => {
    if (!supportsUserInvalid) {
      el.classList.toggle("user-invalid-fallback", invalid);
      el.classList.toggle("user-valid-fallback", !invalid);
    }

    if (invalid) {
      if (announce && !announced.has(el)) {
        announceError(el);
        announced.add(el);
      }
      el.setAttribute("aria-invalid", "true");
      linkError(el, true);
      flagged.add(el);
    } else if (flagged.has(el) || el.getAttribute("aria-invalid") !== "true") {
      el.setAttribute("aria-invalid", "false");
      linkError(el, false);
      flagged.delete(el);
      announced.delete(el);
      if (announcedField === el) {
        clearTimeout(announceTimer);
        announcer.textContent = "";
      }
    }
  };

  const isFieldEl = (el) =>
    el instanceof HTMLElement &&
    el.matches("input, select, textarea") &&
    !el.closest(".contact-hp") &&
    el.type !== "hidden";

  const syncAria = (el, announce = false) => {
    if (!isFieldEl(el)) return;
    if (supportsUserInvalid) {
      applyValidityState(el, el.matches(":user-invalid"), announce);
    } else {
      const state = dirtyState.get(el);
      if (!state || (!state.hasBlurred && !state.submitted)) {
        el.setAttribute("aria-invalid", "false");
        linkError(el, false);
        return;
      }
      if (state.hasInteracted || state.submitted) {
        applyValidityState(el, !el.validity.valid, announce);
      }
    }
  };

  const resetAll = () => {
    clearTimeout(announceTimer);
    announcer.textContent = "";
    form.querySelectorAll("input, select, textarea").forEach((el) => {
      if (!isFieldEl(el)) return;
      dirtyState.delete(el);
      flagged.delete(el);
      announced.delete(el);
      el.classList.remove("user-invalid-fallback", "user-valid-fallback");
      el.setAttribute("aria-invalid", "false");
      linkError(el, false);
    });
  };

  form.querySelectorAll("input, select, textarea").forEach((el) => {
    if (isFieldEl(el)) {
      el.setAttribute("aria-invalid", "false");
    }
  });

  form.addEventListener(
    "blur",
    (event) => {
      const el = event.target;
      if (!isFieldEl(el)) return;
      if (!supportsUserInvalid) {
        const state = dirtyState.get(el) || { hasInteracted: false, hasBlurred: false, submitted: false };
        state.hasBlurred = true;
        dirtyState.set(el, state);
      }
      syncAria(el, true);
    },
    true
  );

  form.addEventListener("input", (event) => {
    const el = event.target;
    if (!isFieldEl(el)) return;
    if (!supportsUserInvalid) {
      const state = dirtyState.get(el) || { hasInteracted: false, hasBlurred: false, submitted: false };
      state.hasInteracted = true;
      dirtyState.set(el, state);
    }
    if (el.hasAttribute("aria-invalid")) {
      syncAria(el, false);
    }
  });

  form.addEventListener(
    "change",
    (event) => {
      const el = event.target;
      if (!isFieldEl(el)) return;
      syncAria(el, true);
    },
    true
  );

  form.addEventListener(
    "invalid",
    (event) => {
      const el = event.target;
      if (!isFieldEl(el)) return;
      if (!supportsUserInvalid) {
        dirtyState.set(el, { hasInteracted: true, hasBlurred: true, submitted: true });
      }
      announced.add(el);
      syncAria(el, false);
    },
    true
  );

  form.addEventListener(
    "reset",
    () => {
      setTimeout(resetAll);
    },
    true
  );

  return {
    resetAll,
    markServerError(fieldId) {
      const el = document.getElementById(fieldId);
      if (isFieldEl(el)) {
        el.setAttribute("aria-invalid", "true");
        linkError(el, true);
        el.focus();
      }
    }
  };
}

function setStatus(statusEl, kind, message) {
  if (!statusEl) return;
  statusEl.textContent = message;
  statusEl.classList.remove("is-success", "is-error", "is-info");
  statusEl.classList.add(`is-${kind}`);
  statusEl.removeAttribute("hidden");
}

function clearStatus(statusEl) {
  if (!statusEl) return;
  statusEl.textContent = "";
  statusEl.classList.remove("is-success", "is-error", "is-info");
  statusEl.setAttribute("hidden", "");
}

function initContactForm() {
  const form = document.getElementById("contact-form");
  if (!form) return;

  const submitBtn = document.getElementById("contact-submit");
  const statusEl = document.getElementById("contact-status");
  const turnstileEl = document.getElementById("contact-turnstile");
  const turnstileScript = document.getElementById("turnstile-api-script");
  const validation = initAccessibleValidation(form);

  let widgetId;
  let submitting = false;

  const sitekey = turnstileEl?.getAttribute("data-sitekey")?.trim() || "";
  const hasRealSitekey = Boolean(sitekey) && sitekey !== TURNSTILE_PLACEHOLDER_SITEKEY;

  function renderTurnstile() {
    if (!turnstileEl || widgetId !== undefined) return;
    if (!hasRealSitekey) {
      turnstileEl.setAttribute("data-unconfigured", "true");
      turnstileEl.textContent =
        "Bot verification is not yet configured for this preview. Set the Turnstile sitekey before publishing.";
      return;
    }
    if (typeof window.turnstile?.render !== "function") return;
    widgetId = window.turnstile.render(turnstileEl, {
      sitekey,
      action: turnstileEl.getAttribute("data-action") || "contact",
      theme: turnstileEl.getAttribute("data-theme") || "auto",
      "expired-callback": () => {
        if (widgetId !== undefined && typeof window.turnstile?.reset === "function") {
          window.turnstile.reset(widgetId);
        }
      },
      "error-callback": () => {
        setStatus(
          statusEl,
          "error",
          "Verification could not load. Please disable content blockers for challenges.cloudflare.com and try again."
        );
      }
    });
  }

  function resetTurnstile() {
    if (widgetId !== undefined && typeof window.turnstile?.reset === "function") {
      try {
        window.turnstile.reset(widgetId);
      } catch {
        // Ignore widget reset errors if script was unloaded
      }
    }
  }

  if (hasRealSitekey) {
    if (typeof window.turnstile?.render === "function") {
      renderTurnstile();
    } else if (turnstileScript) {
      turnstileScript.addEventListener("load", renderTurnstile, { once: true });
      turnstileScript.addEventListener(
        "error",
        () => {
          setStatus(
            statusEl,
            "error",
            "Verification script failed to load. Please check your network and reload the page."
          );
        },
        { once: true }
      );
    }
  } else {
    renderTurnstile();
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (submitting) return;

    clearStatus(statusEl);

    if (!form.checkValidity()) {
      const firstInvalid = form.querySelector(":invalid");
      if (firstInvalid instanceof HTMLElement) {
        firstInvalid.focus();
      }
      return;
    }

    const rawData = new FormData(form);
    const payload = new URLSearchParams();
    payload.set("reply_to", String(rawData.get("reply_to") || "").trim());
    payload.set("message", String(rawData.get("message") || "").trim());
    payload.set("website", String(rawData.get("website") || ""));

    const turnstileToken = String(rawData.get("cf-turnstile-response") || "").trim();
    if (hasRealSitekey && !turnstileToken) {
      setStatus(statusEl, "error", "Please complete the verification check before sending your message.");
      return;
    }
    if (turnstileToken) {
      payload.set("cf-turnstile-response", turnstileToken);
    }

    submitting = true;
    const originalLabel = submitBtn?.textContent || "Send message";
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = "Sending…";
    }
    setStatus(statusEl, "info", "Sending your message…");

    try {
      const res = await fetch(form.getAttribute("action") || "/api/contact", {
        method: "POST",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"
        },
        body: payload.toString()
      });

      let data = null;
      const contentType = res.headers.get("content-type") || "";
      if (contentType.includes("application/json")) {
        data = await res.json().catch(() => null);
      }

      if (!res.ok || !data?.ok) {
        const msg =
          data?.error ||
          (res.status === 429
            ? "Too many attempts right now. Please wait a few minutes and try again."
            : res.status === 403
              ? "Verification failed. Please complete the check again and resend."
              : "Could not send your message right now. Please try again later.");
        setStatus(statusEl, "error", msg);
        if (data?.field === "reply_to") validation.markServerError("contact-email");
        if (data?.field === "message") validation.markServerError("contact-message");
        return;
      }

      form.reset();
      validation.resetAll();
      setStatus(
        statusEl,
        "success",
        data.message || "Thank you — your message has been sent to Robin."
      );
    } catch {
      setStatus(
        statusEl,
        "error",
        "Network error while sending your message. Please check your connection and try again."
      );
    } finally {
      submitting = false;
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = originalLabel;
      }
      resetTurnstile();
    }
  });
}

initContactForm();
