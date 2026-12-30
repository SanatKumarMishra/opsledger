// Shared OpsLedger UI utilities: toasts, escaping, Chaos toggle, DB reset
window.OpsLedger = (function () {
  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function toast(msg, type = "info") {
    const c = document.getElementById("toastContainer");
    if (!c) return;
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = msg;
    c.appendChild(el);
    setTimeout(() => { el.remove(); }, 4200);
  }

  function statusBadge(status) {
    const s = String(status || "").toUpperCase();
    if (["COMPLETED", "DELIVERED", "OK", "ELIGIBLE", "EXECUTED", "CLEAN", "RESOLVED"].includes(s)) return `<span class="badge badge-green">${esc(s)}</span>`;
    if (["PENDING", "IN_TRANSIT", "AWAITING_APPROVAL", "PARTIALLY_REFUNDED", "ELIGIBLE_STORE_CREDIT_ONLY", "CHAOS_TEST", "LABEL_CREATED", "ABSTAINED"].includes(s)) return `<span class="badge badge-amber">${esc(s)}</span>`;
    if (["COMPENSATED", "COMPENSATION_HOLD", "DISPUTED", "ESCALATED", "SUSPECTED_INJECTION", "REFUSED_INJECTION", "REJECTED", "ERROR", "CRITICAL", "HIGH", "LOST_IN_TRANSIT", "DAMAGED", "CANCELLED"].includes(s)) return `<span class="badge badge-red">${esc(s)}</span>`;
    if (["REFUNDED", "DUPLICATE_PREVENTED"].includes(s)) return `<span class="badge badge-cyan">${esc(s)}</span>`;
    return `<span class="badge badge-muted">${esc(s || "—")}</span>`;
  }

  function formatInlineMarkdown(text) {
    let html = esc(text);
    html = html.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    html = html.replace(/`([^`]+)`/g, "<code style='background:rgba(0,0,0,0.35);padding:1px 5px;border-radius:4px;font-size:12px;'>$1</code>");
    html = html.replace(/\[(POL-\d{2}\s*§\s*\d+(?:\.\d+)?)\]/g, '<span class="cite-pill">$1</span>');
    return html;
  }

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  }

  async function setChaos(enabled) {
    const r = await api("/api/chaos", { method: "POST", body: JSON.stringify({ enabled }) });
    if (r.ok) {
      const btn = document.getElementById("globalChaosToggle");
      const lbl = document.getElementById("chaosLabel");
      if (btn) {
        btn.classList.toggle("active", r.data.chaos_mode);
        btn.setAttribute("aria-checked", r.data.chaos_mode ? "true" : "false");
      }
      if (lbl) lbl.textContent = r.data.chaos_mode ? "ON" : "OFF";
      toast(`Chaos Mode turned ${r.data.chaos_mode ? "ON (ORD-CHAOS-503 & ORD-CHAOS-TIMEOUT active)" : "OFF"}`, r.data.chaos_mode ? "error" : "success");
    }
    return r.data;
  }

  document.addEventListener("DOMContentLoaded", () => {
    const chaosBtn = document.getElementById("globalChaosToggle");
    if (chaosBtn) {
      chaosBtn.addEventListener("click", () => {
        const currentlyOn = chaosBtn.classList.contains("active");
        setChaos(!currentlyOn);
      });
    }
    const resetBtn = document.getElementById("globalResetBtn");
    if (resetBtn) {
      resetBtn.addEventListener("click", async () => {
        const publicReset = resetBtn.getAttribute("data-public-reset") === "true";
        const tokenConfigured = resetBtn.getAttribute("data-admin-token") === "true";
        const headers = {};
        if (!publicReset) {
          if (!tokenConfigured) {
            toast("Demo DB reset is disabled on this public deployment (set ALLOW_PUBLIC_RESET=true or configure ADMIN_API_TOKEN).", "error");
            return;
          }
          const token = prompt("Enter ADMIN_API_TOKEN to authorize resetting the SQLite demo database:");
          if (!token) return;
          headers["X-Admin-Token"] = token.trim();
        }
        if (!confirm("Reset SQLite database back to the clean 38-order seed snapshot?")) return;
        resetBtn.disabled = true;
        const r = await api("/api/reset", {
          method: "POST",
          headers,
          body: JSON.stringify({ confirm: "RESET_DEMO_DB" }),
        });
        resetBtn.disabled = false;
        if (r.ok) {
          toast("Database reset to clean seed snapshot.", "success");
          setTimeout(() => window.location.reload(), 450);
        } else {
          toast(r.data.error || "Reset failed.", "error");
        }
      });
    }
  });

  return { esc, toast, statusBadge, formatInlineMarkdown, api, setChaos };
})();
