// Policy Intelligence: Interactive Hybrid Search Tester & doc controls
(function () {
  const { esc, toast, api } = window.OpsLedger;

  function renderSearchResults(data) {
    const container = document.getElementById("kbResultsContainer");
    const badge = document.getElementById("kbSufficiencyBadge");
    const results = data.results || [];
    const sufficient = Boolean(data.sufficient);

    if (badge) {
      if (!sufficient) {
        badge.className = "badge badge-amber";
        badge.textContent = "HONEST ABSTENTION · INSUFFICIENT EVIDENCE";
      } else {
        badge.className = "badge badge-green";
        badge.textContent = `SUFFICIENT · ${results.length} HIT${results.length === 1 ? "" : "S"} (${String(data.mode || "hybrid").toUpperCase()})`;
      }
    }

    const abstainBanner = !sufficient ? `
      <div style="margin-bottom:12px;padding:12px 14px;border-radius:10px;border:1px dashed var(--amber);background:var(--amber-soft);color:#fde68a;">
        <strong>Honest Abstention Triggered (<code>sufficient === false</code>):</strong>
        No policy section sufficiently answers <em>"${esc(data.query)}"</em> in <code>${esc(data.mode)}</code> mode. The agent abstains instead of hallucinating and escalates to <code>POLICY_DESK</code>.
      </div>
    ` : "";

    if (!results.length) {
      container.innerHTML = abstainBanner + `<div style="color:var(--text-muted);">No matching policy chunks found.</div>`;
      return;
    }

    const hitsHtml = results.map((hit) => {
      const supersedes = hit.supersedes && hit.supersedes !== "none";
      const overlap = Array.isArray(hit.overlap_terms) ? hit.overlap_terms : [];
      return `
        <div class="trace-step" style="${hit.has_conflict_note || supersedes ? 'border-color:rgba(245,158,11,0.45);' : ''}">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              <span class="badge badge-muted mono">#${esc(hit.combined_rank)}</span>
              <span class="cite-pill">[${esc(hit.citation)}]</span>
              <strong style="display:inline;color:var(--text-primary);">${esc(hit.section_title)}</strong>
              ${hit.has_conflict_note ? `<span class="badge badge-amber">CONFLICT</span>` : ""}
              ${supersedes ? `<span class="badge badge-red">SUPERSEDES ${esc(hit.supersedes)}</span>` : ""}
            </div>
            <div class="mono" style="display:flex;gap:8px;flex-wrap:wrap;font-size:11px;">
              <span class="badge badge-cyan">BM25 ${esc(hit.bm25_score)}</span>
              <span class="badge badge-accent">VEC ${esc(hit.vector_score)}</span>
              <span class="badge badge-green">RRF ${esc(hit.rrf_score)}</span>
            </div>
          </div>
          <div style="color:var(--text-secondary);margin-top:6px;line-height:1.5;white-space:pre-wrap;">${esc(hit.text)}</div>
          <div style="margin-top:6px;font-size:11px;color:var(--text-muted);display:flex;justify-content:space-between;flex-wrap:wrap;gap:6px;">
            <span>${esc(hit.doc_title)} · Effective <span class="mono">${esc(hit.effective_date)}</span></span>
            ${overlap.length ? `<span class="mono">matched: ${esc(overlap.join(", "))}</span>` : ""}
          </div>
        </div>
      `;
    }).join("");

    container.innerHTML = abstainBanner + hitsHtml;
  }

  async function runSearch(query, mode) {
    const q = String(query || "").trim();
    if (!q) {
      toast("Enter a policy search query first.", "info");
      return;
    }
    const btn = document.getElementById("kbSearchBtn");
    btn.disabled = true;
    btn.textContent = "Searching…";

    const r = await api("/api/kb/search", {
      method: "POST",
      body: JSON.stringify({ query: q, mode: mode || "hybrid", top_k: 5 }),
    });
    btn.disabled = false;
    btn.textContent = "Search Policies";

    if (!r.ok) {
      toast(r.data.error || "Policy search failed.", "error");
      return;
    }
    renderSearchResults(r.data);
  }

  document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("kbSearchForm");
    const inp = document.getElementById("kbQueryInput");
    const modeSel = document.getElementById("kbModeSelect");

    form.addEventListener("submit", (e) => {
      e.preventDefault();
      runSearch(inp.value, modeSel.value);
    });

    modeSel.addEventListener("change", () => {
      if (inp.value.trim()) runSearch(inp.value, modeSel.value);
    });

    document.querySelectorAll(".kb-sample-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const q = btn.getAttribute("data-query") || "";
        inp.value = q;
        runSearch(q, modeSel.value);
      });
    });

    document.getElementById("expandAllDocsBtn").addEventListener("click", () => {
      document.querySelectorAll(".doc-details").forEach((d) => { d.open = true; });
    });
    document.getElementById("collapseAllDocsBtn").addEventListener("click", () => {
      document.querySelectorAll(".doc-details").forEach((d) => { d.open = false; });
    });
  });
})();
