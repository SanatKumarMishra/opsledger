// Evaluation Lab: live suite runs, KPI strip, group bars, ablation matrix, 15-case breakdown
(function () {
  const { esc, toast, api } = window.OpsLedger;

  function extractGroups(report) {
    if (!report) return [];
    const raw = report.groups || report.group_stats || report.by_group || report.group_summary;
    if (Array.isArray(raw)) {
      return raw.map((g) => ({
        group: g.group || g.name || "Unknown",
        passed: Number(g.passed ?? 0),
        total: Number(g.total ?? g.count ?? 0),
        pass_rate_pct: g.pass_rate_pct ?? (g.total ? Math.round((g.passed / g.total) * 1000) / 10 : 0),
      }));
    }
    if (raw && typeof raw === "object") {
      return Object.entries(raw).map(([name, val]) => {
        if (typeof val === "number") {
          return { group: name, passed: null, total: null, pass_rate_pct: val };
        }
        const passed = Number(val.passed ?? 0);
        const total = Number(val.total ?? val.count ?? 0);
        const pct = val.pass_rate_pct ?? val.rate_pct ?? (total ? Math.round((passed / total) * 1000) / 10 : 0);
        return { group: name, passed, total, pass_rate_pct: pct };
      });
    }
    // Derive from cases if report lacks group summary
    const cases = report.cases || report.results || [];
    const map = new Map();
    cases.forEach((c) => {
      const k = c.group || "Other";
      if (!map.has(k)) map.set(k, { group: k, passed: 0, total: 0 });
      const entry = map.get(k);
      entry.total += 1;
      if (c.passed) entry.passed += 1;
    });
    return Array.from(map.values()).map((g) => ({
      ...g,
      pass_rate_pct: g.total ? Math.round((g.passed / g.total) * 1000) / 10 : 0,
    }));
  }

  function renderReport(report) {
    const metaLine = document.getElementById("evalMetaLine");
    const groupsEl = document.getElementById("evalGroupsContainer");
    const casesBody = document.getElementById("evalCasesBody");
    const casesSub = document.getElementById("evalCasesSub");

    if (!report) {
      metaLine.textContent = "No saved evaluation report found. Click a button to run the 15-case AntBox suite.";
      document.getElementById("evalPassRate").textContent = "—";
      document.getElementById("evalPassedCounts").textContent = "—";
      document.getElementById("evalLatency").textContent = "—";
      document.getElementById("evalAvgCost").textContent = "—";
      document.getElementById("evalMode").textContent = "—";
      document.getElementById("evalTimestamp").textContent = "Timestamp: —";
      groupsEl.innerHTML = `<div style="color:var(--text-muted);">No report available yet.</div>`;
      casesBody.innerHTML = `<tr><td colspan="6" style="color:var(--text-muted);">Run the evaluation suite to inspect all 15 cases.</td></tr>`;
      return;
    }

    const cases = report.cases || report.results || [];
    const total = report.total_cases ?? cases.length;
    const passed = report.passed_cases ?? cases.filter((c) => c.passed).length;
    const passPct = report.overall_pass_rate_pct ?? (total ? Math.round((passed / total) * 1000) / 10 : 0);
    const p50 = report.p50_latency_ms ?? 0;
    const p95 = report.p95_latency_ms ?? 0;
    const avgCost = report.avg_cost_per_ticket_usd ?? "0.000000";
    const mode = report.retrieval_mode || report.mode || "hybrid";
    const ts = report.generated_at || report.timestamp || report.run_at || "—";

    metaLine.textContent = `Latest report (${mode.toUpperCase()}) · ${passed}/${total} passed · generated ${ts}`;
    document.getElementById("evalPassRate").textContent = `${passPct}%`;
    document.getElementById("evalPassRate").style.color = passPct >= 90 ? "#6ee7b7" : (passPct >= 70 ? "#fcd34d" : "#fca5a5");
    document.getElementById("evalPassedCounts").textContent = `${passed} of ${total} cases passed`;
    document.getElementById("evalLatency").textContent = `${p50} / ${p95} ms`;
    document.getElementById("evalAvgCost").textContent = `$${avgCost}`;
    document.getElementById("evalMode").textContent = String(mode).toUpperCase();
    document.getElementById("evalTimestamp").textContent = `Timestamp: ${ts}`;

    const groups = extractGroups(report);
    if (!groups.length) {
      groupsEl.innerHTML = `<div style="color:var(--text-muted);">No group metrics in report.</div>`;
    } else {
      groupsEl.innerHTML = groups.map((g) => {
        const pct = Math.min(Math.max(Number(g.pass_rate_pct || 0), 0), 100);
        const countLabel = g.total !== null ? `${g.passed}/${g.total}` : "";
        return `
          <div class="kpi-card" style="padding:14px 16px;">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">
              <strong style="font-size:12.5px;">${esc(g.group)}</strong>
              <span class="mono tabular" style="font-size:12px;color:${pct === 100 ? '#6ee7b7' : (pct >= 66 ? '#fcd34d' : '#fca5a5')};">${esc(pct)}%${countLabel ? ` (${esc(countLabel)})` : ""}</span>
            </div>
            <div class="bar-bg">
              <div class="bar-fill" style="width:${pct}%;"></div>
            </div>
          </div>
        `;
      }).join("");
    }

    if (casesSub) casesSub.textContent = `${cases.length} benchmark case${cases.length === 1 ? "" : "s"}`;
    if (!cases.length) {
      casesBody.innerHTML = `<tr><td colspan="6" style="color:var(--text-muted);">Report contains no case-level rows.</td></tr>`;
    } else {
      casesBody.innerHTML = cases.map((c) => `
        <tr>
          <td class="mono"><strong>${esc(c.case_id)}</strong></td>
          <td><span class="badge badge-muted">${esc(c.group)}</span></td>
          <td>${c.passed ? `<span class="badge badge-green">PASS</span>` : `<span class="badge badge-red">FAIL</span>`}</td>
          <td class="mono tabular">${esc(c.latency_ms ?? 0)} ms</td>
          <td style="max-width:260px;font-size:12px;color:var(--text-secondary);">${esc(c.expected ?? "—")}</td>
          <td style="max-width:320px;font-size:12px;color:var(--text-primary);">${esc(c.actual_summary ?? c.actual ?? "—")}</td>
        </tr>
      `).join("");
    }
  }

  function renderAblation(ablation) {
    const card = document.getElementById("ablationCard");
    const tbody = document.getElementById("ablationTableBody");
    if (!ablation) {
      card.style.display = "none";
      return;
    }

    const hyb = ablation.hybrid || ablation.hybrid_report;
    const kw = ablation.keyword || ablation.keyword_report;
    let rows = [];

    if (Array.isArray(ablation.comparison)) {
      rows = ablation.comparison.map((r) => ({
        group: r.group,
        hybrid_pct: Number(r.hybrid_pass_rate_pct ?? r.hybrid ?? 0),
        keyword_pct: Number(r.keyword_pass_rate_pct ?? r.keyword ?? 0),
      }));
    } else if (hyb && kw) {
      const hybGroups = new Map(extractGroups(hyb).map((g) => [g.group, Number(g.pass_rate_pct || 0)]));
      const kwGroups = new Map(extractGroups(kw).map((g) => [g.group, Number(g.pass_rate_pct || 0)]));
      const names = new Set([...hybGroups.keys(), ...kwGroups.keys()]);
      names.forEach((name) => {
        rows.push({
          group: name,
          hybrid_pct: hybGroups.get(name) ?? 0,
          keyword_pct: kwGroups.get(name) ?? 0,
        });
      });
      if (hyb.overall_pass_rate_pct !== undefined || kw.overall_pass_rate_pct !== undefined) {
        rows.push({
          group: "OVERALL",
          hybrid_pct: Number(hyb.overall_pass_rate_pct ?? 0),
          keyword_pct: Number(kw.overall_pass_rate_pct ?? 0),
          isOverall: true,
        });
      }
    } else if (ablation.overall) {
      rows.push({
        group: "OVERALL",
        hybrid_pct: Number(ablation.overall.hybrid_pass_rate_pct ?? ablation.overall.hybrid ?? 0),
        keyword_pct: Number(ablation.overall.keyword_pass_rate_pct ?? ablation.overall.keyword ?? 0),
        isOverall: true,
      });
    }

    if (!rows.length) {
      card.style.display = "none";
      return;
    }

    card.style.display = "block";
    tbody.innerHTML = rows.map((r) => {
      const delta = Math.round((r.hybrid_pct - r.keyword_pct) * 10) / 10;
      const deltaClass = delta > 0 ? "badge-green" : (delta < 0 ? "badge-red" : "badge-muted");
      const deltaText = delta > 0 ? `+${delta}%` : `${delta}%`;
      const rowStyle = r.isOverall ? "background:rgba(99,102,241,0.08);font-weight:700;" : "";
      return `
        <tr style="${rowStyle}">
          <td>${esc(r.group)}</td>
          <td class="mono tabular" style="color:#6ee7b7;">${esc(r.hybrid_pct)}%</td>
          <td class="mono tabular" style="color:var(--text-secondary);">${esc(r.keyword_pct)}%</td>
          <td><span class="badge ${deltaClass} mono tabular">${esc(deltaText)}</span></td>
        </tr>
      `;
    }).join("");
  }

  async function loadEvaluations() {
    const r = await api("/api/evaluations");
    if (!r.ok) {
      toast("Failed to load evaluation reports.", "error");
      return;
    }
    renderReport(r.data.report || null);
    renderAblation(r.data.ablation || null);
  }

  async function runEvaluation(mode) {
    const hybBtn = document.getElementById("runHybridEvalBtn");
    const kwBtn = document.getElementById("runKeywordEvalBtn");
    hybBtn.disabled = true;
    kwBtn.disabled = true;
    const activeBtn = mode === "hybrid" ? hybBtn : kwBtn;
    const prevText = activeBtn.textContent;
    activeBtn.textContent = "Running 15 cases…";

    const r = await api("/api/evaluations/run", {
      method: "POST",
      body: JSON.stringify({ mode }),
    });

    hybBtn.disabled = false;
    kwBtn.disabled = false;
    activeBtn.textContent = prevText;

    if (!r.ok) {
      toast(r.data.error || "Evaluation run failed.", "error");
      return;
    }
    renderReport(r.data.report || null);
    toast(`Evaluation complete (${mode.toUpperCase()}): ${r.data.report?.overall_pass_rate_pct ?? "?"}% pass rate`, "success");
    // Refresh in case ablation file updated
    const latest = await api("/api/evaluations");
    if (latest.ok) renderAblation(latest.data.ablation || null);
  }

  document.addEventListener("DOMContentLoaded", () => {
    loadEvaluations();
    document.getElementById("runHybridEvalBtn").addEventListener("click", () => runEvaluation("hybrid"));
    document.getElementById("runKeywordEvalBtn").addEventListener("click", () => runEvaluation("keyword"));
  });
})();
