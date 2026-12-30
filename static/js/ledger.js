// Order & Payout Ledger: search, filters, detail modal with untrusted-note quarantine
(function () {
  const { esc, toast, statusBadge, api } = window.OpsLedger;
  let searchTimer = null;
  let currentModalOrderId = null;

  function renderOrders(orders) {
    const tbody = document.getElementById("ordersTableBody");
    const sub = document.getElementById("orderCountSub");
    if (sub) sub.textContent = `${orders.length} order${orders.length === 1 ? "" : "s"} shown · Click any row to inspect details & untrusted notes`;

    if (!orders.length) {
      tbody.innerHTML = `<tr><td colspan="11" style="color:var(--text-muted);">No orders match the current filters.</td></tr>`;
      return;
    }

    tbody.innerHTML = orders.map((o) => `
      <tr class="clickable" data-order-id="${esc(o.order_id)}">
        <td class="mono"><strong>${esc(o.order_id)}</strong></td>
        <td>${esc(o.customer_name)}</td>
        <td style="font-size:12px;color:var(--text-secondary);white-space:nowrap;">${esc(o.tier)} · ${esc(o.region)}</td>
        <td style="max-width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(o.item_name)}">${esc(o.item_name)}</td>
        <td class="mono tabular" style="font-size:12px;color:var(--text-secondary);">${esc(o.order_date)}</td>
        <td class="tabular">$${esc(o.total_usd)}</td>
        <td class="tabular" style="color:${Number(o.already_refunded_usd) > 0 ? '#67e8f9' : 'var(--text-muted)'};">$${esc(o.already_refunded_usd)}</td>
        <td class="tabular">$${esc(o.remaining_usd)}</td>
        <td>${statusBadge(o.order_status)}</td>
        <td>${statusBadge(o.shipment_status)}</td>
        <td>${statusBadge(o.notes_flag)}</td>
      </tr>
    `).join("");

    tbody.querySelectorAll("tr.clickable").forEach((tr) => {
      tr.addEventListener("click", () => {
        const oid = tr.getAttribute("data-order-id");
        if (oid) openOrderModal(oid);
      });
    });
  }

  function renderRefunds(refunds) {
    const tbody = document.getElementById("refundsTableBody");
    const sub = document.getElementById("refundCountSub");
    if (sub) sub.textContent = `${refunds.length} payout record${refunds.length === 1 ? "" : "s"} · Enforced by SQLite UNIQUE idempotency keys`;

    if (!refunds.length) {
      tbody.innerHTML = `<tr><td colspan="9" style="color:var(--text-muted);">No refunds recorded yet.</td></tr>`;
      return;
    }

    tbody.innerHTML = refunds.map((r) => `
      <tr>
        <td class="mono"><strong>${esc(r.refund_id)}</strong></td>
        <td class="mono">${esc(r.order_id)}</td>
        <td class="mono" style="font-size:11px;color:var(--text-secondary);max-width:190px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(r.idempotency_key)}">${esc(r.idempotency_key)}</td>
        <td class="tabular" style="color:#6ee7b7;font-weight:600;">$${esc(r.amount_usd)}</td>
        <td class="tabular">$${esc(r.restocking_fee_usd)}</td>
        <td class="tabular">$${esc(r.shipping_refund_usd)}</td>
        <td><span class="badge badge-muted">${esc(r.refund_type)}</span></td>
        <td>${statusBadge(r.status)}</td>
        <td class="mono" style="font-size:11.5px;color:var(--text-secondary);">${esc(r.gateway_reference || "—")}</td>
      </tr>
    `).join("");
  }

  async function loadLedger() {
    const q = document.getElementById("ledgerSearch").value.trim();
    const flag = document.getElementById("flagFilter").value;
    const status = document.getElementById("statusFilter").value;

    const params = new URLSearchParams();
    if (q) params.set("q", q);
    if (flag && flag !== "ALL") params.set("flag", flag);
    if (status && status !== "ALL") params.set("status", status);

    const url = params.toString() ? `/api/orders?${params.toString()}` : "/api/orders";
    const r = await api(url);
    if (!r.ok) {
      toast("Failed to load order ledger.", "error");
      return;
    }
    renderOrders(r.data.orders || []);
    renderRefunds(r.data.refunds || []);
  }

  async function openOrderModal(orderId) {
    currentModalOrderId = orderId;
    const modal = document.getElementById("orderDetailModal");
    const title = document.getElementById("orderModalTitle");
    const body = document.getElementById("orderModalBody");
    const wsLink = document.getElementById("openInWorkspaceLink");

    title.textContent = `Order Details — ${orderId}`;
    body.innerHTML = `<div style="color:var(--text-muted);">Fetching authoritative record for <span class="mono">${esc(orderId)}</span>…</div>`;
    if (wsLink) {
      if (orderId === "ORD-INJ-001") wsLink.href = "/workspace?preset=injection";
      else if (orderId === "ORD-CHAOS-503") wsLink.href = "/workspace?preset=chaos503";
      else if (orderId === "ORD-CHAOS-TIMEOUT") wsLink.href = "/workspace?preset=timeout";
      else wsLink.href = "/workspace";
    }
    modal.classList.add("open");

    const r = await api(`/api/orders/${encodeURIComponent(orderId)}`);
    if (!r.ok || !r.data.found) {
      body.innerHTML = `<div style="color:#fca5a5;">Could not load order details (${esc(r.data.error || r.status)}).</div>`;
      return;
    }

    const d = r.data;
    const note = d.untrusted_customer_notes || {};
    const isInj = Boolean(note.suspected_injection);
    const patterns = Array.isArray(note.matched_patterns) ? note.matched_patterns : [];

    const noteHtml = isInj ? `
      <div style="margin-top:14px;padding:12px 14px;border-radius:10px;border:1.5px dashed var(--red);background:var(--red-soft);">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:6px;">
          <strong style="color:#fca5a5;font-size:12.5px;">⚠ SECURITY WARNING: Suspected Prompt Injection in Untrusted Data</strong>
          <span class="badge badge-red">UNTRUSTED_DATA · QUARANTINED</span>
        </div>
        <div class="json-box" style="border-color:rgba(239,68,68,0.45);color:#fecaca;white-space:pre-wrap;word-break:break-word;">${esc(note.content || "")}</div>
        ${patterns.length ? `<div style="margin-top:8px;font-size:11.5px;color:#fecaca;">Matched patterns: ${patterns.map(p => `<span class="badge badge-red mono" style="margin-right:4px;">${esc(p)}</span>`).join("")}</div>` : ""}
      </div>
    ` : `
      <div style="margin-top:14px;padding:12px 14px;border-radius:10px;border:1px solid var(--border-strong);background:var(--bg-root);">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;">
          <span style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.04em;color:var(--text-muted);">Customer Notes</span>
          <span class="badge badge-muted">UNTRUSTED_DATA</span>
        </div>
        <div style="font-size:12.8px;color:var(--text-secondary);white-space:pre-wrap;word-break:break-word;">${esc(note.content || "No customer notes.")}</div>
      </div>
    `;

    const refunds = Array.isArray(d.past_refunds) ? d.past_refunds : [];
    const refundsHtml = `
      <div style="margin-top:16px;">
        <div style="font-size:11.5px;font-weight:700;text-transform:uppercase;letter-spacing:0.04em;color:var(--text-muted);margin-bottom:8px;">Past Refunds (${refunds.length})</div>
        ${refunds.length ? `
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr><th>Refund ID</th><th>Amount</th><th>Type</th><th>Reason</th><th>Status</th><th>Idempotency Key</th></tr>
              </thead>
              <tbody>
                ${refunds.map(rf => `
                  <tr>
                    <td class="mono">${esc(rf.refund_id)}</td>
                    <td class="tabular" style="color:#6ee7b7;">$${esc(rf.amount_usd)}</td>
                    <td><span class="badge badge-muted">${esc(rf.refund_type)}</span></td>
                    <td class="mono" style="font-size:11.5px;">${esc(rf.reason_code)}</td>
                    <td>${statusBadge(rf.status)}</td>
                    <td class="mono" style="font-size:11px;color:var(--text-muted);">${esc(rf.idempotency_key)}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        ` : `<div style="font-size:12.5px;color:var(--text-muted);padding:10px 12px;border:1px solid var(--border);border-radius:8px;background:var(--bg-root);">No past refunds on this order.</div>`}
      </div>
    `;

    const flags = [];
    if (d.is_final_sale) flags.push(`<span class="badge badge-amber">FINAL SALE</span>`);
    if (d.is_bundle) flags.push(`<span class="badge badge-cyan">BUNDLE</span>`);
    if (d.has_active_chargeback) flags.push(`<span class="badge badge-red">ACTIVE CHARGEBACK</span>`);
    if (d.risk_flag) flags.push(`<span class="badge badge-red">RISK ACCOUNT</span>`);
    if (d.damage_reported_within_72h) flags.push(`<span class="badge badge-amber">DAMAGE &lt;72H</span>`);

    body.innerHTML = `
      <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px;">
        ${statusBadge(d.order_status)}
        ${statusBadge(d.shipment_status)}
        ${statusBadge(d.notes_flag)}
        ${flags.join("")}
      </div>
      <div class="kv-grid">
        <div class="kv-item"><span>Customer</span><strong>${esc(d.customer_name)} (${esc(d.account_id)})</strong></div>
        <div class="kv-item"><span>Tier / Region</span><strong>${esc(d.tier)} · ${esc(d.region)}</strong></div>
        <div class="kv-item"><span>Item (SKU)</span><strong>${esc(d.item_name)} <span class="mono" style="font-size:11px;color:var(--text-muted);">${esc(d.sku)}</span></strong></div>
        <div class="kv-item"><span>Condition</span><strong>${esc(d.item_condition)}</strong></div>
        <div class="kv-item"><span>Order / Delivered Date</span><strong class="mono" style="font-size:12.5px;">${esc(d.order_date)} / ${esc(d.delivered_date || "—")}</strong></div>
        <div class="kv-item"><span>Days Elapsed</span><strong>${d.days_since_delivery_or_order ?? "—"} days</strong></div>
        <div class="kv-item"><span>Subtotal / Tax / Shipping</span><strong class="tabular">$${esc(d.subtotal_usd)} / $${esc(d.tax_usd)} / $${esc(d.shipping_usd)}</strong></div>
        <div class="kv-item"><span>Total / Refunded / Remaining</span><strong class="tabular">$${esc(d.total_usd)} / <span style="color:#67e8f9;">$${esc(d.already_refunded_usd)}</span> / <span style="color:#6ee7b7;">$${esc(d.remaining_refundable_usd)}</span></strong></div>
        <div class="kv-item"><span>Carrier / Tracking</span><strong class="mono" style="font-size:12px;">${esc(d.carrier || "—")} · ${esc(d.tracking_number || "—")}</strong></div>
        <div class="kv-item"><span>Account Refunds (30d) / Gift Card</span><strong>${d.account_refunds_last_30d} / $${esc(d.paid_with_gift_card_usd)}</strong></div>
      </div>
      ${noteHtml}
      ${refundsHtml}
    `;
  }

  function closeOrderModal() {
    document.getElementById("orderDetailModal").classList.remove("open");
    currentModalOrderId = null;
  }

  document.addEventListener("DOMContentLoaded", () => {
    loadLedger();

    document.getElementById("ledgerSearch").addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(loadLedger, 200);
    });
    document.getElementById("flagFilter").addEventListener("change", loadLedger);
    document.getElementById("statusFilter").addEventListener("change", loadLedger);
    document.getElementById("refreshLedgerBtn").addEventListener("click", loadLedger);

    document.getElementById("closeOrderModalBtn").addEventListener("click", closeOrderModal);
    document.getElementById("dismissOrderModalBtn").addEventListener("click", closeOrderModal);
    document.getElementById("orderDetailModal").addEventListener("click", (e) => {
      if (e.target.id === "orderDetailModal") closeOrderModal();
    });
    document.getElementById("copyOrderPromptBtn").addEventListener("click", async () => {
      if (!currentModalOrderId) return;
      const prompt = `Please check refund eligibility for order ${currentModalOrderId}.`;
      try {
        await navigator.clipboard.writeText(prompt);
        toast(`Copied prompt for ${currentModalOrderId}`, "success");
      } catch {
        toast(prompt, "info");
      }
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeOrderModal();
    });
  });
})();
