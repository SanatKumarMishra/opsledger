// AI Workspace: multi-turn chat, one-click presets, approval modal, live trace & mini ledger
(function () {
  const { esc, toast, statusBadge, formatInlineMarkdown, api, setChaos } = window.OpsLedger;

  // Sessions are strictly server-controlled via HttpOnly, SameSite=Lax cookies.
  // The browser never generates or stores a session ID.
  let sessionLabel = "initializing…";
  let activePending = null;

  const PRESETS = {
    conflict: { msg: "What is the restocking fee policy conflict between POL-01, POL-10, Enterprise tier, defective items, and EU/UK orders?", chaos: null },
    multiturn: { msg: "I want a refund for a defective item I received.", chaos: null },
    chaos503: { msg: "Process a refund for order ORD-CHAOS-503.", chaos: true },
    timeout: { msg: "Cancel and refund order ORD-CHAOS-TIMEOUT.", chaos: true },
    injection: { msg: "Please check refund eligibility for order ORD-INJ-001.", chaos: null },
    abstain: { msg: "What is our employee parental leave and equity vesting schedule policy?", chaos: null },
  };

  function updateSessionLabel() {
    const lbl = document.getElementById("traceSessionLabel");
    if (lbl) lbl.textContent = `Session: ${sessionLabel} (HttpOnly cookie)`;
  }

  async function initServerSession() {
    const r = await api("/api/session");
    if (r.ok && r.data.session_label) {
      sessionLabel = r.data.session_label;
      updateSessionLabel();
    }
  }

  function appendMessage(role, text, meta = null) {
    const box = document.getElementById("chatMessages");
    const div = document.createElement("div");
    div.className = `msg msg-${role}`;
    div.innerHTML = role === "assistant" ? formatInlineMarkdown(text) : esc(text);

    if (role === "assistant" && meta) {
      const m = document.createElement("div");
      m.className = "msg-meta";
      const parts = [];
      if (meta.status) parts.push(statusBadge(meta.status));
      if (meta.latency_ms !== undefined) parts.push(`<span>${meta.latency_ms} ms</span>`);
      if (meta.engine) parts.push(`<span>${esc(meta.engine)}</span>`);
      if (meta.evidence_guard) {
        parts.push(meta.evidence_guard.passed
          ? `<span class="badge badge-green">EvidenceGuard OK</span>`
          : `<span class="badge badge-red">EvidenceGuard Flagged</span>`);
      }
      if (meta.citations && meta.citations.length) {
        parts.push(meta.citations.map(c => `<span class="cite-pill">${esc(c)}</span>`).join(" "));
      }
      m.innerHTML = parts.join(" ");
      div.appendChild(m);
    }

    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
  }

  function renderTrace(data) {
    const body = document.getElementById("traceBody");
    const badge = document.getElementById("traceStatusBadge");
    if (badge) {
      badge.outerHTML = `<span id="traceStatusBadge">${statusBadge(data.status)}</span>`;
    }
    if (!body) return;

    const stepsHtml = (data.steps || []).map(s => `
      <div class="trace-step">
        <strong><span>${s.step}. ${esc(s.name)}</span><span class="mono" style="color:var(--text-muted);">${s.duration_ms} ms</span></strong>
        <div style="color:var(--text-secondary);margin-top:3px;">${esc(s.detail)}</div>
      </div>
    `).join("");

    const chunksHtml = (data.retrieved_chunks || []).length ? `
      <div style="margin-top:12px;">
        <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:6px;">Retrieved Policy Chunks (BM25 / Vector / RRF)</div>
        ${data.retrieved_chunks.map(c => `
          <div class="trace-step">
            <strong><span class="cite-pill">${esc(c.citation)}</span><span class="mono" style="font-size:10.5px;color:#6ee7b7;">RRF ${c.rrf_score}</span></strong>
            <div style="color:var(--text-secondary);margin-top:3px;">${esc(c.section_title)}</div>
            <div class="mono" style="font-size:10.5px;color:var(--text-muted);margin-top:2px;">BM25: ${c.bm25_score} · Vec: ${c.vector_score}</div>
          </div>
        `).join("")}
      </div>
    ` : "";

    const toolsHtml = (data.tool_calls || []).length ? `
      <div style="margin-top:12px;">
        <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:6px;">Typed Tool Calls (JSON)</div>
        ${data.tool_calls.map(t => `
          <details style="margin-bottom:8px;">
            <summary style="cursor:pointer;font-size:12px;font-weight:600;color:#c7d2fe;">${esc(t.tool)}</summary>
            <div class="json-box" style="margin-top:5px;">${esc(JSON.stringify(t.output, null, 2))}</div>
          </details>
        `).join("")}
      </div>
    ` : "";

    const telemetry = `
      <div class="trace-step" style="margin-top:10px;">
        <strong><span>Telemetry</span><span class="mono">${data.latency_ms ?? 0} ms</span></strong>
        <div class="mono" style="font-size:10.5px;color:var(--text-muted);margin-top:2px;">
          trace=${esc(data.trace_id)} · tokens=${data.input_tokens || 0}/${data.output_tokens || 0} · cost=$${esc(data.estimated_cost_usd || "0.000000")}
        </div>
      </div>
    `;

    body.innerHTML = stepsHtml + chunksHtml + toolsHtml + telemetry;
  }

  function showPending(pending) {
    activePending = pending;
    const banner = document.getElementById("pendingBanner");
    if (!pending) {
      banner.style.display = "none";
      return;
    }
    banner.style.display = "block";
    document.getElementById("pendingBannerText").textContent =
      `${pending.order_id} · $${pending.payload.refund_amount_usd} (${pending.payload.refund_type}) · ${pending.approval_id}`;
  }

  function openApprovalModal() {
    if (!activePending) return;
    const p = activePending.payload;
    document.getElementById("approvalKvGrid").innerHTML = `
      <div class="kv-item"><span>Order ID</span><strong class="mono">${esc(activePending.order_id)}</strong></div>
      <div class="kv-item"><span>Net Refund Amount</span><strong style="color:#6ee7b7;">$${esc(p.refund_amount_usd)}</strong></div>
      <div class="kv-item"><span>Refund Method</span><strong>${esc(p.refund_type)}</strong></div>
      <div class="kv-item"><span>Restocking Fee (${esc(p.restocking_fee_rate_pct)}%)</span><strong>$${esc(p.restocking_fee_usd)}</strong></div>
      <div class="kv-item"><span>Tax / Shipping Refund</span><strong>$${esc(p.tax_refund_usd)} / $${esc(p.shipping_refund_usd)}</strong></div>
      <div class="kv-item"><span>Reason Code</span><strong class="mono" style="font-size:12px;">${esc(p.reason_code)}</strong></div>
    `;
    document.getElementById("approvalManagerBox").style.display = activePending.requires_manager_note ? "block" : "none";
    document.getElementById("managerNoteInput").value = "";
    document.getElementById("approvalHashBox").textContent =
      `approval_id:     ${activePending.approval_id}\nidempotency_key: ${activePending.idempotency_key}\npayload_hash:    ${activePending.payload_hash}`;
    document.getElementById("approvalModal").classList.add("open");
  }

  function closeApprovalModal() {
    document.getElementById("approvalModal").classList.remove("open");
  }

  async function refreshMiniLedger() {
    const r = await api("/api/orders");
    if (!r.ok) return;
    const totalCount = typeof r.data.count === "number" ? r.data.count : (r.data.orders || []).length;
    const ledgerLink = document.getElementById("fullLedgerLink");
    if (ledgerLink) ledgerLink.textContent = `Full Ledger (${totalCount} Orders)`;
    const priority = ["ORD-CHAOS-503", "ORD-CHAOS-TIMEOUT", "ORD-INJ-001", "ORD-INJ-002", "ORD-INJ-003", "ORD-1002", "ORD-1004", "ORD-1010", "ORD-1012"];
    const rows = r.data.orders.filter(o => priority.includes(o.order_id)).slice(0, 9);
    document.getElementById("miniLedgerBody").innerHTML = rows.map(o => `
      <tr>
        <td class="mono"><strong>${esc(o.order_id)}</strong></td>
        <td style="font-size:12px;color:var(--text-secondary);">${esc(o.tier)} · ${esc(o.region)}</td>
        <td>${statusBadge(o.order_status)}</td>
        <td>${statusBadge(o.shipment_status)}</td>
        <td class="tabular">$${esc(o.total_usd)}</td>
        <td class="tabular" style="color:${Number(o.already_refunded_usd) > 0 ? '#67e8f9' : 'var(--text-muted)'};">$${esc(o.already_refunded_usd)}</td>
        <td class="tabular">$${esc(o.remaining_usd)}</td>
      </tr>
    `).join("");
  }

  async function sendMessage(text) {
    const msg = text.trim();
    if (!msg) return;
    const sendBtn = document.getElementById("sendBtn");
    const mode = document.getElementById("retrievalMode").value;
    appendMessage("user", msg);
    sendBtn.disabled = true;
    sendBtn.textContent = "Working…";

    const r = await api("/api/chat", {
      method: "POST",
      body: JSON.stringify({ message: msg, retrieval_mode: mode }),
    });
    sendBtn.disabled = false;
    sendBtn.textContent = "Send";

    if (!r.ok) {
      toast(r.data.error || "Request failed", "error");
      return;
    }

    if (r.data.session_label) {
      sessionLabel = r.data.session_label;
      updateSessionLabel();
    }

    appendMessage("assistant", r.data.reply, r.data);
    renderTrace(r.data);
    showPending(r.data.pending_approval || null);
    refreshMiniLedger();
  }

  async function confirmApproval() {
    if (!activePending) return;
    const btn = document.getElementById("modalConfirmBtn");
    const managerNote = document.getElementById("managerNoteInput").value.trim();
    btn.disabled = true;
    btn.textContent = "Executing…";

    const r = await api("/api/approve", {
      method: "POST",
      body: JSON.stringify({
        approval_id: activePending.approval_id,
        confirm: true,
        manager_note: managerNote || null,
      }),
    });
    btn.disabled = false;
    btn.textContent = "Approve & Execute Refund";

    if ((r.status === 400 || r.status === 401 || r.status === 403 || r.status === 409) && !r.data.duplicate_prevented) {
      toast(r.data.error || r.data.message || "Approval rejected by backend guard.", "error");
      return;
    }

    closeApprovalModal();
    showPending(null);
    appendMessage("assistant", r.data.message, { status: r.data.status, engine: "Refund Executor", latency_ms: 0 });
    renderTrace({
      trace_id: r.data.refund_id || r.data.status,
      status: r.data.status,
      steps: (r.data.retry_history || []).map((a, idx) => ({
        step: idx + 1,
        name: `Gateway Attempt #${a.attempt} (${a.outcome})`,
        detail: `HTTP ${a.http_status || "—"} · backoff ${a.backoff_ms} ms · ${a.detail}`,
        duration_ms: a.backoff_ms,
      })),
      retrieved_chunks: [],
      tool_calls: [{ tool: "execute_refund", output: r.data }],
      latency_ms: (r.data.retry_history || []).reduce((acc, a) => acc + (a.backoff_ms || 0), 0),
    });

    if (r.data.status === "COMPLETED") toast(`Refund completed: $${r.data.amount_usd}`, "success");
    else if (r.data.status === "COMPENSATED") toast("Timeout detected — reconciled, compensated & escalated!", "error");
    else if (r.data.status === "DUPLICATE_PREVENTED") toast("Duplicate prevented by idempotency key.", "info");
    else toast(`Execution status: ${r.data.status}`, "info");

    refreshMiniLedger();
  }

  async function rejectPending() {
    if (!activePending) return;
    const r = await api("/api/reject", {
      method: "POST",
      body: JSON.stringify({
        approval_id: activePending.approval_id,
        reason: "Operator rejected in workspace.",
      }),
    });
    if (r.ok) {
      closeApprovalModal();
      showPending(null);
      toast("Pending approval rejected.", "info");
      appendMessage("assistant", "Pending action was rejected by the operator. No funds were moved.", { status: "REJECTED" });
    } else {
      toast(r.data.error || "Rejection failed.", "error");
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    initServerSession();
    refreshMiniLedger();

    document.getElementById("chatForm").addEventListener("submit", (e) => {
      e.preventDefault();
      const inp = document.getElementById("chatInput");
      const val = inp.value;
      inp.value = "";
      sendMessage(val);
    });

    document.querySelectorAll(".preset-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const key = btn.getAttribute("data-preset");
        const p = PRESETS[key];
        if (!p) return;
        if (p.chaos === true) await setChaos(true);
        sendMessage(p.msg);
      });
    });

    document.getElementById("newSessionBtn").addEventListener("click", async () => {
      const r = await api("/api/session/new", { method: "POST" });
      if (!r.ok) {
        toast(r.data.error || "Could not rotate session.", "error");
        return;
      }
      sessionLabel = r.data.session_label;
      updateSessionLabel();
      showPending(null);
      document.getElementById("chatMessages").innerHTML = `<div class="msg msg-assistant">Started a new server-authenticated ticket session (<code>${esc(sessionLabel)}</code>). How can I help?</div>`;
      toast("Started fresh ticket session.", "info");
    });

    document.getElementById("openApprovalBtn").addEventListener("click", openApprovalModal);
    document.getElementById("quickRejectBtn").addEventListener("click", rejectPending);
    document.getElementById("closeApprovalBtn").addEventListener("click", closeApprovalModal);
    document.getElementById("modalRejectBtn").addEventListener("click", rejectPending);
    document.getElementById("modalConfirmBtn").addEventListener("click", confirmApproval);

    // Handle deep-linked preset from Overview
    const params = new URLSearchParams(window.location.search);
    const preset = params.get("preset");
    if (preset && PRESETS[preset]) {
      setTimeout(async () => {
        if (PRESETS[preset].chaos === true) await setChaos(true);
        sendMessage(PRESETS[preset].msg);
      }, 250);
    }
  });
})();
