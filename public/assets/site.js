/* Dokimasia — progressive enhancement controls.
 * Strict CSP safe: zero inline style mutations, zero HTML string sinks.
 */

const SCREENSHOTS = [
  {
    title: "Overview — Daily triage & mailbox status",
    webp: "/assets/images/portal-overview.webp",
    png: "/assets/images/portal-overview.png",
    width: 1280,
    height: 1070,
    alt: "Overview screen showing one open decision, active investigation counters, 14-day investigated warning bars, recent confirmation receipts, and three healthy protected mailboxes.",
    caption: "One calm overview highlights anything needing your input, tracks two-week investigated warning trends, and monitors connected mailboxes."
  },
  {
    title: "Mail Stream — 7-day verdicts & search",
    webp: "/assets/images/portal-mail-stream.webp",
    png: "/assets/images/portal-mail-stream.png",
    width: 1280,
    height: 1074,
    alt: "Mail Stream screen displaying 7-day reviewed message counts, verdict filter buttons, auto-cleared callback and newsletter rows, cross-domain reply-to warning, and Show more pagination.",
    caption: "Filter every reviewed message by verdict, load 20 items instantly with progressive Show more controls (up to 50 or 100), and open a step-by-step Message Analysis Timeline or privacy-safe Case Diagnostics report."
  },
  {
    title: "Investigations — Deep AI, IBAN Receipts & Flag Checks",
    webp: "/assets/images/portal-investigations.webp",
    png: "/assets/images/portal-investigations.png",
    width: 1280,
    height: 1376,
    alt: "Investigations screen showing Deep AI, IBAN Receipts, and Flag Checks tabs with telemetry, auto-cleared callback and newsletter reassessments, and upgraded phishing cards.",
    caption: "Inspect plain-language summaries in English, Dutch, or German alongside explicit observed, verified, and revoked IBAN receipts with one-click Verify or Revoke controls."
  },
  {
    title: "Statistics — Accuracy, tactic memory & behavior",
    webp: "/assets/images/portal-statistics.webp",
    png: "/assets/images/portal-statistics.png",
    width: 1280,
    height: 1038,
    alt: "Statistics screen showing 7-day and 30-day mail and decision counts, mailbox profile metrics, 7-day verdict breakdown bars, and behavior calibration meters.",
    caption: "Track verdict breakdowns, personal tactic memory, newly registered domains, and per-mailbox behavior calibration."
  },
  {
    title: "Triggers & Sent Watch — What sparked deeper checks",
    webp: "/assets/images/portal-investigator-metrics.webp",
    png: "/assets/images/portal-investigator-metrics.png",
    width: 1280,
    height: 1000,
    alt: "Triggers and Sent Watch screen showing 30-day investigation outcomes, top review trigger gates, outbound Sent Watch health, and conversation identity maturity.",
    caption: "See which risk cues prompted deeper checks alongside outbound reply watch, dismissible alerts on Overview, and conversation maturity counts."
  },
  {
    title: "Mailbox Baselines — Learned inbox rhythm",
    webp: "/assets/images/portal-mailbox-baselines.webp",
    png: "/assets/images/portal-mailbox-baselines.png",
    width: 1280,
    height: 735,
    alt: "Mailbox Baselines screen showing mailbox profile cards, two-way ratio, normal arrival thresholds, and the conversation identity graph.",
    caption: "Each protected inbox combines an optional role preset with automatically learned arrival pace, reply ratio, language mix, and message categories."
  }
];

/* ---------- 1. Portal Tabs ---------- */

function initPortalTabs() {
  const tablist = document.querySelector(".portal-tablist");
  if (!tablist) return;

  const tabs = Array.from(tablist.querySelectorAll('[role="tab"]'));
  const panels = Array.from(document.querySelectorAll(".portal-panel"));
  if (!tabs.length || tabs.length !== panels.length) return;

  let activeIndex = Math.max(
    0,
    tabs.findIndex((tab) => tab.getAttribute("aria-selected") === "true")
  );

  function activateTab(index, { focus = false, scrollTab = true } = {}) {
    const normalized = ((index % tabs.length) + tabs.length) % tabs.length;
    activeIndex = normalized;

    tabs.forEach((tab, idx) => {
      const selected = idx === normalized;
      tab.setAttribute("aria-selected", selected ? "true" : "false");
      tab.setAttribute("tabindex", selected ? "0" : "-1");
      tab.toggleAttribute("focusgroupstart", selected);
    });

    panels.forEach((panel, idx) => {
      const selected = idx === normalized;
      if (selected) {
        panel.removeAttribute("hidden");
        panel.setAttribute("tabindex", "0");
      } else {
        panel.setAttribute("hidden", "until-found");
        panel.removeAttribute("tabindex");
      }
    });

    const selectedTab = tabs[normalized];
    if (scrollTab && typeof selectedTab.scrollIntoView === "function") {
      selectedTab.scrollIntoView({
        block: "nearest",
        inline: "nearest",
        container: "nearest"
      });
    }
    if (focus) {
      selectedTab.focus();
    }
  }

  tablist.addEventListener("click", (event) => {
    const tab = event.target.closest('[role="tab"]');
    if (!tab) return;
    const index = tabs.indexOf(tab);
    if (index !== -1) {
      activateTab(index, { focus: false, scrollTab: true });
    }
  });

  tablist.addEventListener("keydown", (event) => {
    const tab = event.target.closest('[role="tab"]');
    if (!tab) return;

    let nextIndex = null;
    if (event.key === "ArrowRight") {
      nextIndex = activeIndex + 1;
    } else if (event.key === "ArrowLeft") {
      nextIndex = activeIndex - 1;
    } else if (event.key === "Home") {
      nextIndex = 0;
    } else if (event.key === "End") {
      nextIndex = tabs.length - 1;
    }

    if (nextIndex !== null) {
      event.preventDefault();
      activateTab(nextIndex, { focus: true, scrollTab: true });
    }
  });

  document.addEventListener("beforematch", (event) => {
    const panel = event.target instanceof Element ? event.target.closest(".portal-panel") : null;
    if (!panel) return;
    const index = panels.indexOf(panel);
    if (index !== -1) {
      activateTab(index, { focus: false, scrollTab: true });
    }
  });
}

/* ---------- 2. Native <dialog> Lightbox ---------- */

function initLightbox() {
  const dialog = document.getElementById("screenshot-lightbox");
  if (!dialog) return;

  const titleEl = document.getElementById("lightbox-title");
  const webpEl = document.getElementById("lightbox-source-webp");
  const imgEl = document.getElementById("lightbox-image");
  const captionEl = document.getElementById("lightbox-caption");
  const counterEl = document.getElementById("lightbox-counter");
  const prevBtn = document.getElementById("lightbox-prev-btn");
  const nextBtn = document.getElementById("lightbox-next-btn");
  const zoomBtn = document.getElementById("lightbox-zoom-btn");
  const stageEl = dialog.querySelector(".lightbox-stage");

  let currentIndex = 0;
  let closing = false;

  function setZoomed(zoomed) {
    dialog.classList.toggle("is-zoomed", zoomed);
    if (zoomBtn) {
      zoomBtn.setAttribute("aria-pressed", zoomed ? "true" : "false");
      zoomBtn.textContent = zoomed ? "Fit screen" : "Zoom 100%";
    }
    if (!zoomed && stageEl) {
      stageEl.scrollTop = 0;
      stageEl.scrollLeft = 0;
    }
  }

  function renderSlide(index) {
    setZoomed(false);
    const normalized = ((index % SCREENSHOTS.length) + SCREENSHOTS.length) % SCREENSHOTS.length;
    currentIndex = normalized;
    const item = SCREENSHOTS[normalized];

    if (titleEl) titleEl.textContent = item.title;
    if (webpEl) webpEl.setAttribute("srcset", item.webp);
    if (imgEl) {
      imgEl.setAttribute("src", item.png);
      imgEl.setAttribute("alt", item.alt);
      imgEl.setAttribute("width", String(item.width));
      imgEl.setAttribute("height", String(item.height));
    }
    if (captionEl) captionEl.textContent = item.caption;
    if (counterEl) counterEl.textContent = `${normalized + 1} of ${SCREENSHOTS.length}`;
  }

  function supportsNativeTopLayerExit() {
    return Boolean(
      window.CSS?.supports?.("overlay", "auto") &&
        window.CSS?.supports?.("transition-behavior", "allow-discrete")
    );
  }

  async function closeLightbox() {
    if (!dialog.open || closing) return;
    closing = true;

    if (!supportsNativeTopLayerExit()) {
      dialog.setAttribute("data-closing", "");
      const animations = typeof dialog.getAnimations === "function"
        ? dialog.getAnimations({ subtree: true })
        : [];
      if (animations.length > 0) {
        await Promise.race([
          Promise.allSettled(animations.map((a) => a.finished)),
          new Promise((resolve) => setTimeout(resolve, 350))
        ]);
      }
      dialog.removeAttribute("data-closing");
    }

    if (dialog.open) {
      dialog.close();
    }
    closing = false;
  }

  document.addEventListener("click", (event) => {
    const trigger = event.target instanceof Element
      ? event.target.closest("[data-lightbox-open]")
      : null;
    if (!trigger) return;

    const index = Number.parseInt(trigger.getAttribute("data-lightbox-open") || "0", 10);
    renderSlide(Number.isNaN(index) ? 0 : index);
    dialog.removeAttribute("data-closing");
    dialog.showModal();
  });

  if (zoomBtn) {
    zoomBtn.addEventListener("click", () => {
      setZoomed(!dialog.classList.contains("is-zoomed"));
    });
  }

  if (imgEl) {
    imgEl.addEventListener("click", () => {
      setZoomed(!dialog.classList.contains("is-zoomed"));
    });
  }

  if (prevBtn) {
    prevBtn.addEventListener("click", () => {
      renderSlide(currentIndex - 1);
    });
  }

  if (nextBtn) {
    nextBtn.addEventListener("click", () => {
      renderSlide(currentIndex + 1);
    });
  }

  dialog.addEventListener("keydown", (event) => {
    if (!dialog.open) return;
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      renderSlide(currentIndex - 1);
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      renderSlide(currentIndex + 1);
    }
  });

  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    closeLightbox();
  });

  dialog.addEventListener("close", () => {
    setZoomed(false);
    dialog.removeAttribute("data-closing");
    dialog.returnValue = "";
    closing = false;
  });

  if (!("closedBy" in HTMLDialogElement.prototype)) {
    const isOutside = (event) => {
      const rect = dialog.getBoundingClientRect();
      return (
        event.clientX < rect.left ||
        event.clientX > rect.right ||
        event.clientY < rect.top ||
        event.clientY > rect.bottom
      );
    };
    let pressedOutside = false;
    dialog.addEventListener("pointerdown", (event) => {
      pressedOutside = isOutside(event);
    });
    dialog.addEventListener("pointerup", (event) => {
      if (pressedOutside && isOutside(event)) {
        closeLightbox();
      }
      pressedOutside = false;
    });
  }
}

/* ---------- 3. Mobile Nav Popover ---------- */

function initMobileNav() {
  const mobileNav = document.getElementById("mobile-nav");
  if (!mobileNav) return;

  mobileNav.addEventListener("click", (event) => {
    const link = event.target instanceof Element ? event.target.closest("a") : null;
    if (!link) return;
    if (typeof mobileNav.hidePopover === "function") {
      try {
        mobileNav.hidePopover();
      } catch {
        // Ignore if already closed
      }
    }
  });
}

/* ---------- 4. Scroll-State Sticky Header Fallback ---------- */

function initStickyHeaderFallback() {
  if (window.CSS?.supports?.("container-type", "scroll-state")) return;
  const header = document.querySelector(".site-header");
  if (!header) return;

  let lastY = window.scrollY;
  window.addEventListener(
    "scroll",
    () => {
      const maxScroll = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
      const y = Math.max(0, Math.min(window.scrollY, maxScroll));
      if (y === lastY) return;
      header.classList.toggle("is-hidden", y > lastY && y > header.offsetHeight);
      lastY = y;
    },
    { passive: true }
  );
}

initPortalTabs();
initLightbox();
initMobileNav();
initStickyHeaderFallback();
