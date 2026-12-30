// Execution Monitor: telemetry KPIs, escalations, expandable traces, audit logs
(function () {
  const { esc, toast, statusBadge, api } = window.OpsLedger;

  function renderTelemetry(t) {
    const tel = t || {};
    document.getElementById("monTotalRuns").textContent = tel.total_runs ?? 0;
    document.getElementById("monAvgLatencyMeta").textContent = `Avg latency: ${tel.avg_latency_ms ?? 0} ms`;
    document.getElementById("monP50").textContent = `${tel.p50_latency_ms ?? 0} ms`;
    document.getElementById("monP95").textContent = `${tel.p95_latency_ms ?? 0} ms`;
    document.getElementById("monRetries").textContent = tel.total_retries ?? 0;
    document.getElementById("monCost").textContent = `$${tel.total_cost_usd ?? "0.000000"}`;
    document.getElementById("monTokensMeta").textContent =
      `Tokens in/out: ${tel.total_input_tokens ?? 0} / ${tel.total_output_tokens ?? 0} · avg $${tel.avg_cost_per_ticket_usd ?? "0.000000"}/ticket`;
    document.getElementById("monGuardRate").textContent = `${tel.evidence_guard_pass_rate_pct ?? 100}%`;
  }

  function renderEscalations(rows) {
    const tbody = document.getElementById("escalationsBody");
    const sub = document.getElementById("monEscalationsSub");
    const openCount = rows.filter((r) => String(r.status).toUpperCase() === "OPEN").length;
    if (sub) sub.textContent = `${rows.length} total escalation${rows.length === 1 ? "" : "s"} (${openCount} open)`;

    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="7" style="color:var(--text-muted);">No escalations recorded.</td></tr>`;
      return;
    }

    tbody.innerHTML = rows.map((e) => `
      <tr>
        <td class="mono"><strong>${esc(e.escalation_id)}</strong></td>
        <td class="mono">${esc(e.order_id || "—")}</td>
        <td><span class="badge badge-accent">${esc(e.queue)}</span></td>
        <td>${statusBadge(e.severity)}</td>
        <td>${statusBadge(e.status)}</td>
        <td style="max-width:300px;color:var(--text-secondary);font-size:12.2px;">${esc(e.reason)}</td>
        <td style="max-width:260px;color:var(--text-secondary);font-size:12.2px;">${esc(e.compensation_summary || "—")}</td>
      </tr>
    `).join("");
  }

  function buildTraceDetailHtml(tr) {
    const steps = Array.isArray(tr.steps) ? tr.steps : [];
    const chunks = Array.isArray(tr.retrieved_chunks) ? tr.retrieved_chunks : [];
    const tools = Array.isArray(tr.tool_calls) ? tr.tool_calls : [];

    const stepsHtml = steps.length ? steps.map((s) => `
      <div class="trace-step">
        <strong><span>${esc(s.step)}. ${esc(s.name)}</span><span class="mono" style="color:var(--text-muted);">${esc(s.duration_ms)} ms</span></strong>
        <div style="color:var(--text-secondary);margin-top:3px;">${esc(s.detail)}</div>
      </div>
    `).join("") : `<div style="color:var(--text-muted);font-size:12px;">No steps logged.</div>`;

    const chunksHtml = chunks.length ? chunks.map((c) => `
      <div class="trace-step">
        <strong><span class="cite-pill">[${esc(c.citation)}]</span><span class="mono" style="font-size:10.5px;color:#6ee7b7;">RRF ${esc(c.rrf_score)}</span></strong>
        <div style="color:var(--text-secondary);margin-top:3px;">${esc(c.section_title || "")}</div>
        <div class="mono" style="font-size:10.5px;color:var(--text-muted);margin-top:2px;">BM25: ${esc(c.bm25_score)} · Vec: ${esc(c.vector_score)}</div>
      </div>
    `).join("") : `<div style="color:var(--text-muted);font-size:12px;">No policy chunks retrieved.</div>`;

    const toolsHtml = tools.length ? tools.map((t) => `
      <div style="margin-bottom:10px;">
        <div style="font-size:11.5px;font-weight:700;color:#c7d2fe;margin-bottom:4px;">Tool: ${esc(t.tool)}</div>
        <div class="json-box">${esc(JSON.stringify({ input: t.input, output: t.output }, null, 2))}</div>
      </div>
    `).join("") : `<div style="color:var(--text-muted);font-size:12px;">No tool calls recorded.</div>`;

    return `
      <div style="padding:12px;background:var(--bg-root);border:1px solid var(--border);border-radius:10px;">
        <div class="grid-2">
          <div>
            <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:6px;">Execution Steps</div>
            ${stepsHtml}
          </div>
          <div>
            <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:6px;">Retrieved Policy Chunks (${chunks.length})</div>
            ${chunksHtml}
          </div>
        </div>
        <div style="margin-top:12px;">
          <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:6px;">Tool Calls JSON (${tools.length})</div>
          ${toolsHtml}
        </div>
        <div class="mono" style="margin-top:6px;font-size:11px;color:var(--text-muted);">
          engine=${esc(tr.engine)} · session=${esc(tr.session_id || "—")} · tokens=${esc(tr.input_tokens)}/${esc(tr.output_tokens)} · cost=$${esc(tr.estimated_cost_usd)}
        </div>
      </div>
    `;
  }

  function renderTraces(traces) {
    const tbody = document.getElementById("tracesBody");
    const sub = document.getElementById("monTracesSub");
    if (sub) sub.textContent = `${traces.length} recent trace${traces.length === 1 ? "" : "s"} · Click any row to toggle steps, retrieved chunks & tool JSON`;

    if (!traces.length) {
      tbody.innerHTML = `<tr><td colspan="9" style="color:var(--text-muted);">No execution traces yet. Send a message in AI Workspace to generate traces.</td></tr>`;
      return;
    }

    tbody.innerHTML = traces.map((tr, idx) => `
      <tr class="clickable trace-summary-row" data-trace-idx="${idx}">
        <td class="mono"><strong>${esc(tr.trace_id)}</strong></td>
        <td class="mono">${esc(tr.order_id || "—")}</td>
        <td>${statusBadge(tr.status)}</td>
        <td><span class="badge badge-muted">${esc(tr.retrieval_mode)}</span></td>
        <td style="max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(tr.user_message)}">${esc(tr.user_message)}</td>
        <td class="mono tabular">${esc(tr.total_latency_ms)} ms</td>
        <td class="tabular">${esc(tr.retries_count)}</td>
        <td>${tr.evidence_guard_passed ? `<span class="badge badge-green">PASS</span>` : `<span class="badge badge-red">FLAGGED</span>`}</td>
        <td class="mono" style="font-size:11px;color:var(--text-muted);white-space:nowrap;">${esc(tr.created_at)}</td>
      </tr>
      <tr id="traceDetailRow-${idx}" style="display:none;">
        <td colspan="9" style="padding:10px 14px;background:#0b101a;">${buildTraceDetailHtml(tr)}</td>
      </tr>
    `).join("");

    tbody.querySelectorAll(".trace-summary-row").forEach((row) => {
      row.addEventListener("click", () => {
        const idx = row.getAttribute("data-trace-idx");
        const detail = document.getElementById(`traceDetailRow-${idx}`);
        if (detail) {
          detail.style.display = detail.style.display === "none" ? "table-row" : "none";
        }
      });
    });
  }

  function renderAuditLogs(logs) {
    const tbody = document.getElementById("auditLogsBody");
    const sub = document.getElementById("monAuditSub");
    if (sub) sub.textContent = `Showing latest ${logs.length} immutable audit log record${logs.length === 1 ? "" : "s"}`;

    if (!logs.length) {
      tbody.innerHTML = `<tr><td colspan="6" style="color:var(--text-muted);">No audit log entries yet.</td></tr>`;
      return;
    }

    tbody.innerHTML = logs.map((l) => `
      <tr>
        <td class="mono tabular">${esc(l.log_id)}</td>
        <td><span class="mono" style="font-size:11.5px;color:#e2e8f0;">${esc(l.event_type)}</span></td>
        <td style="color:var(--text-secondary);">${esc(l.actor)}</td>
        <td class="mono">${esc(l.order_id || "—")}</td>
        <td class="mono" style="font-size:11px;color:var(--text-muted);">${esc(l.idempotency_key || "—")}</td>
        <td class="mono" style="font-size:11px;color:var(--text-muted);white-space:nowrap;">${esc(l.created_at)}</td>
      </tr>
    `).join("");
  }

  async function loadMonitor() {
    const btn = document.getElementById("refreshMonitorBtn");
    if (btn) btn.disabled = true;
    const r = await api("/api/monitor");
    if (btn) btn.disabled = false;

    if (!r.ok) {
      toast("Failed to load execution telemetry.", "error");
      return;
    }
    renderTelemetry(r.data.telemetry);
    renderEscalations(r.data.escalations || []);
    renderTraces(r.data.traces || []);
    renderAuditLogs(r.data.audit_logs || []);
  }

  document.addEventListener("DOMContentLoaded", () => {
    loadMonitor();
    document.getElementById("refreshMonitorBtn").addEventListener("click", loadMonitor);
  });
})();
