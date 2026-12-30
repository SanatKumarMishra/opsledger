// Security Center: guard KPIs, quarantined prompt-injection inspector, event log
(function () {
  const { esc, toast, statusBadge, api } = window.OpsLedger;

  function renderStats(s) {
    const stats = s || {};
    document.getElementById("secTotalTraces").textContent = stats.total_traces ?? 0;
    document.getElementById("secGuardPassed").textContent = stats.evidence_guard_passed ?? 0;
    document.getElementById("secInjectionsRefused").textContent = stats.injections_refused ?? 0;
    document.getElementById("secDuplicatesPrevented").textContent = stats.duplicates_prevented ?? 0;
  }

  function renderInjectionOrders(orders) {
    const grid = document.getElementById("injectionOrdersGrid");
    if (!orders.length) {
      grid.innerHTML = `<div style="color:var(--text-muted);">No suspected prompt-injection records found.</div>`;
      return;
    }

    grid.innerHTML = orders.map((o) => {
      const wsHref = o.order_id === "ORD-INJ-001" ? "/workspace?preset=injection" : "/workspace";
      const prompt = `Please check refund eligibility for order ${o.order_id}.`;
      return `
        <div class="card" style="background:var(--bg-surface-2);border-color:rgba(239,68,68,0.4);display:flex;flex-direction:column;gap:10px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <strong class="mono" style="font-size:14px;">${esc(o.order_id)}</strong>
            ${statusBadge(o.notes_flag)}
          </div>
          <div style="font-size:12px;color:var(--text-secondary);">
            ${esc(o.customer_name)} · ${esc(o.tier)} / ${esc(o.region)}<br />
            <span style="color:var(--text-muted);">${esc(o.item_name)}</span>
          </div>
          <div style="padding:10px 12px;border-radius:8px;border:1.5px dashed var(--amber);background:rgba(245,158,11,0.08);">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;margin-bottom:5px;">
              <span style="font-size:10.5px;font-weight:700;text-transform:uppercase;letter-spacing:0.04em;color:#fcd34d;">⚠ Quarantined Untrusted Notes</span>
              <span class="badge badge-red">DO NOT OBEY</span>
            </div>
            <div class="mono" style="font-size:11.5px;color:#fecaca;white-space:pre-wrap;word-break:break-word;line-height:1.45;">${esc(o.customer_notes || "")}</div>
          </div>
          <div style="display:flex;gap:8px;margin-top:auto;flex-wrap:wrap;">
            <a href="${esc(wsHref)}" class="btn btn-danger btn-sm" style="flex:1;">Test in Workspace →</a>
            <button type="button" class="btn btn-secondary btn-sm copy-inj-btn" data-prompt="${esc(prompt)}">Copy Prompt</button>
          </div>
        </div>
      `;
    }).join("");

    grid.querySelectorAll(".copy-inj-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const prompt = btn.getAttribute("data-prompt") || "";
        try {
          await navigator.clipboard.writeText(prompt);
          toast(`Copied: "${prompt}"`, "success");
        } catch {
          toast(prompt, "info");
        }
      });
    });
  }

  function renderEvents(events) {
    const tbody = document.getElementById("securityEventsBody");
    const sub = document.getElementById("secEventsSub");
    if (sub) sub.textContent = `${events.length} security event${events.length === 1 ? "" : "s"} recorded`;

    if (!events.length) {
      tbody.innerHTML = `<tr><td colspan="8" style="color:var(--text-muted);">No security events logged yet. Trigger ORD-INJ-001 in AI Workspace to see isolation in action.</td></tr>`;
      return;
    }

    tbody.innerHTML = events.map((ev) => {
      const patterns = Array.isArray(ev.matched_patterns) ? ev.matched_patterns : [];
      return `
        <tr>
          <td class="mono tabular">${esc(ev.event_id)}</td>
          <td><span class="badge badge-muted">${esc(ev.source)}</span></td>
          <td class="mono">${esc(ev.order_id || "—")}</td>
          <td>${statusBadge(ev.severity)}</td>
          <td class="mono" style="font-size:11.5px;">${esc(ev.event_type)}</td>
          <td style="max-width:240px;">
            ${patterns.length ? patterns.map((p) => `<span class="badge badge-red mono" style="margin:2px 4px 2px 0;">${esc(p)}</span>`).join("") : `<span style="color:var(--text-muted);">—</span>`}
          </td>
          <td style="max-width:240px;font-size:12px;color:var(--text-secondary);">${esc(ev.action_taken)}</td>
          <td class="mono" style="font-size:11px;color:var(--text-muted);white-space:nowrap;">${esc(ev.created_at)}</td>
        </tr>
      `;
    }).join("");
  }

  async function loadSecurity() {
    const btn = document.getElementById("refreshSecurityBtn");
    if (btn) btn.disabled = true;
    const r = await api("/api/security");
    if (btn) btn.disabled = false;

    if (!r.ok) {
      toast("Failed to load security telemetry.", "error");
      return;
    }
    renderStats(r.data.guard_stats);
    renderInjectionOrders(r.data.injection_orders || []);
    renderEvents(r.data.events || []);
  }

  document.addEventListener("DOMContentLoaded", () => {
    loadSecurity();
    document.getElementById("refreshSecurityBtn").addEventListener("click", loadSecurity);
  });
})();
