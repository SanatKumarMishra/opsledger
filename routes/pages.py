"""Jinja2 page routes for all 7 OpsLedger dark enterprise views."""

from __future__ import annotations

import hmac
from pathlib import Path
from flask import Blueprint, abort, render_template, send_from_directory, session as flask_session

from config import settings
from database.db import db_session, get_chaos_mode
from knowledge_base.retriever import get_retriever
from services.tracing import get_telemetry_summary

pages_bp = Blueprint("pages", __name__)

REACT_DIST_DIR = Path(__file__).resolve().parent.parent / "static" / "react"


def _serve_react_index():
    index_file = REACT_DIST_DIR / "index.html"
    if not index_file.exists():
        abort(503, description="React frontend build missing in static/react/.")
    return send_from_directory(REACT_DIST_DIR, "index.html")


def _common_ctx(active_page: str) -> dict:
    return {
        "active_page": active_page,
        "chaos_mode": get_chaos_mode(),
        "engine_label": settings.engine_label,
        "llm_enabled": settings.llm_enabled,
        "as_of_date": settings.as_of_date.isoformat(),
        "date_mode": settings.date_mode,
        "storage_mode": settings.storage_mode,
        "storage_is_ephemeral": settings.storage_is_ephemeral,
        "persistence_notice": settings.persistence_notice,
        "public_reset_enabled": settings.allow_public_reset,
        "admin_token_configured": bool(settings.admin_api_token),
        "demo_mode": settings.demo_mode,
    }


# ---------------------------------------------------------------------------
# Integrated Dyad React SPA routes (same-origin with /api/* and HttpOnly cookie)
# ---------------------------------------------------------------------------

@pages_bp.route("/")
@pages_bp.route("/workspace")
@pages_bp.route("/ledger")
@pages_bp.route("/policies")
@pages_bp.route("/monitor")
@pages_bp.route("/security")
@pages_bp.route("/evaluations")
def react_spa():
    return _serve_react_index()


@pages_bp.route("/assets/<path:filename>")
def react_assets(filename: str):
    return send_from_directory(REACT_DIST_DIR / "assets", filename)


@pages_bp.route("/favicon.ico")
def react_favicon():
    return send_from_directory(REACT_DIST_DIR, "favicon.ico")


@pages_bp.route("/placeholder.svg")
def react_placeholder():
    return send_from_directory(REACT_DIST_DIR, "placeholder.svg")


@pages_bp.route("/robots.txt")
def react_robots():
    return send_from_directory(REACT_DIST_DIR, "robots.txt")


# ---------------------------------------------------------------------------
# Legacy Jinja2 fallback views (preserved intact under /legacy/*)
# ---------------------------------------------------------------------------

@pages_bp.route("/legacy")
@pages_bp.route("/legacy/")
def overview():
    with db_session() as conn:
        total_orders = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        total_accounts = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
        completed_refunds = conn.execute("SELECT COUNT(*), COALESCE(SUM(amount_cents), 0) FROM refunds WHERE status='COMPLETED'").fetchone()
        open_escalations = conn.execute("SELECT COUNT(*) FROM escalations WHERE status='OPEN'").fetchone()[0]
        blocked_injections = conn.execute("SELECT COUNT(*) FROM security_events").fetchone()[0]
        chaos_compensations = conn.execute("SELECT COUNT(*) FROM audit_logs WHERE event_type IN ('CHAOS_TIMEOUT_COMPENSATED_AND_ESCALATED', 'REFUND_RETRIES_EXHAUSTED_ESCALATED')").fetchone()[0]
        caller_sid = flask_session.get("opsledger_sid")
        recent_audit = []
        for r in conn.execute(
            "SELECT event_type, actor, session_id, order_id, idempotency_key, created_at FROM audit_logs ORDER BY log_id DESC LIMIT 10"
        ).fetchall():
            item = dict(r)
            row_sid = item.pop("session_id", None)
            owned = bool(caller_sid and row_sid and hmac.compare_digest(str(row_sid), str(caller_sid)))
            if row_sid and not owned:
                item["order_id"] = None
                item["idempotency_key"] = None
            recent_audit.append(item)
    telemetry = get_telemetry_summary()
    retriever = get_retriever()

    report_path = settings.reports_dir / "latest_report.json"
    eval_pass_rate = None
    if report_path.exists():
        import json
        data = json.loads(report_path.read_text(encoding="utf-8"))
        eval_pass_rate = data.get("overall_pass_rate_pct")

    kpis = {
        "total_orders": total_orders,
        "total_accounts": total_accounts,
        "policy_docs": len(retriever.documents),
        "policy_chunks": len(retriever.chunks),
        "refunds_count": completed_refunds[0],
        "total_refunded_usd": f"{completed_refunds[1] / 100:.2f}",
        "open_escalations": open_escalations,
        "blocked_injections": blocked_injections,
        "chaos_recoveries": chaos_compensations,
        "eval_pass_rate": eval_pass_rate,
        "telemetry": telemetry,
    }
    return render_template("overview.html", kpis=kpis, recent_audit=recent_audit, **_common_ctx("overview"))


@pages_bp.route("/legacy/workspace")
def workspace():
    return render_template("workspace.html", **_common_ctx("workspace"))


@pages_bp.route("/legacy/ledger")
def ledger():
    return render_template("ledger.html", **_common_ctx("ledger"))


@pages_bp.route("/legacy/policies")
def policies():
    retriever = get_retriever()
    docs = [d.to_dict() for d in retriever.documents]
    return render_template("policies.html", docs=docs, **_common_ctx("policies"))


@pages_bp.route("/legacy/monitor")
def monitor():
    return render_template("monitor.html", **_common_ctx("monitor"))


@pages_bp.route("/legacy/security")
def security():
    return render_template("security.html", **_common_ctx("security"))


@pages_bp.route("/legacy/evaluations")
def evaluations():
    return render_template("evaluations.html", **_common_ctx("evaluations"))
