"""REST JSON API routes for OpsLedger."""

from __future__ import annotations

import hmac
import json
import secrets
import threading
import time
from collections import defaultdict, deque
from urllib.parse import urlparse
from flask import Blueprint, jsonify, request, session as flask_session

from config import CHAOS_ORDER_503, CHAOS_ORDER_TIMEOUT, INJECTION_ORDER_IDS, settings
from database.db import db_session, from_cents, get_chaos_mode, set_chaos_mode
from database.seed import seed_database
from evaluations.runner import run_eval_suite
from knowledge_base.retriever import get_retriever
from services.agent import OpsLedgerAgent
from services.approval import approve_and_execute, reject_approval
from services.memory import ConversationMemory
from services.tracing import get_recent_traces, get_telemetry_summary, save_trace
from tools.order_lookup import lookup_order
from tools.schemas import LookupOrderInput

api_bp = Blueprint("api", __name__, url_prefix="/api")

# Lightweight in-memory sliding-window rate limiter for mutating demo endpoints
_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)


def _client_key(scope: str) -> str:
    forwarded = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    ip = forwarded or request.remote_addr or "local"
    return f"{scope}:{ip}"


def _check_rate_limit(scope: str, limit: int | None = None) -> bool:
    cap = limit if limit is not None else settings.rate_limit_per_minute
    if cap <= 0:
        return True
    now = time.monotonic()
    cutoff = now - 60.0
    key = _client_key(scope)
    with _RATE_LOCK:
        bucket = _RATE_BUCKETS[key]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= cap:
            return False
        bucket.append(now)
    return True


def _is_same_origin() -> bool:
    """Reject cross-site browser POSTs when Origin/Referer is provided."""
    origin = (request.headers.get("Origin") or "").strip()
    if origin:
        parsed_origin = urlparse(origin)
        origin_host = parsed_origin.netloc.lower()
        return origin_host == request.host.lower()
    referer = (request.headers.get("Referer") or "").strip()
    if referer:
        parsed_ref = urlparse(referer)
        return parsed_ref.netloc.lower() == request.host.lower()
    # Non-browser API clients (curl, pytest test_client) omit Origin/Referer
    return True


def _has_valid_admin_token() -> bool:
    """Constant-time check for optional ADMIN_API_TOKEN."""
    expected = settings.admin_api_token
    if not expected:
        return False
    provided = (request.headers.get("X-Admin-Token") or "").strip()
    if not provided:
        auth_hdr = (request.headers.get("Authorization") or "").strip()
        if auth_hdr.lower().startswith("bearer "):
            provided = auth_hdr[7:].strip()
    if not provided:
        return False
    return hmac.compare_digest(provided, expected)


def _sanitize_actor(raw_actor: object) -> str:
    txt = str(raw_actor or "demo-operator").strip()
    if not txt or len(txt) > 40:
        return "demo-operator"
    return "".join(ch for ch in txt if ch.isalnum() or ch in ("-", "_", ".", " ")) or "demo-operator"


# Server-controlled session authentication (signed HttpOnly cookie, zero login needed)
_SESSION_COOKIE_KEY = "opsledger_sid"


def _get_authenticated_session_id() -> str | None:
    sid = flask_session.get(_SESSION_COOKIE_KEY)
    if isinstance(sid, str) and sid.startswith("sess-") and len(sid) >= 24:
        return sid
    return None


def _get_or_create_session_id() -> str:
    existing = _get_authenticated_session_id()
    if existing is not None:
        return existing
    sid = f"sess-{secrets.token_urlsafe(24)}"
    flask_session.permanent = True
    flask_session[_SESSION_COOKIE_KEY] = sid
    return sid


def _rotate_session_id() -> str:
    sid = f"sess-{secrets.token_urlsafe(24)}"
    flask_session.permanent = True
    flask_session[_SESSION_COOKIE_KEY] = sid
    return sid


def _session_label(sid: str) -> str:
    """Return a non-secret display label without exposing the full session ID."""
    return f"ticket-{sid[-6:]}"


def _mask_token(value: str | None, prefix_len: int = 4) -> str | None:
    if not value:
        return None
    if len(value) <= prefix_len:
        return "***"
    return f"{value[:prefix_len]}***"


def _is_owned_by_caller(row_session_id: str | None, caller_sid: str | None) -> bool:
    if not caller_sid or not row_session_id:
        return False
    return hmac.compare_digest(str(row_session_id), caller_sid)


@api_bp.route("/session", methods=["GET"])
def get_session():
    sid = _get_or_create_session_id()
    mem = ConversationMemory()
    summary = mem.get_conversation_summary(sid)
    return jsonify({
        "authenticated": True,
        "session_label": _session_label(sid),
        "has_conversation": summary is not None,
        "active_order_id": summary["active_order_id"] if summary else None,
        "message_count": summary["message_count"] if summary else 0,
    })


@api_bp.route("/session/new", methods=["POST"])
def new_session():
    if not _is_same_origin():
        return jsonify({"error": "Cross-origin requests are not allowed."}), 403
    if not _check_rate_limit("session_new", limit=20):
        return jsonify({"error": "Rate limit exceeded for creating new sessions."}), 429
    sid = _rotate_session_id()
    return jsonify({
        "authenticated": True,
        "session_label": _session_label(sid),
    })


@api_bp.route("/health")
def health():
    with db_session() as conn:
        orders = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    return jsonify({
        "status": "ok",
        "app": settings.app_name,
        "demo_only": settings.demo_mode,
        "simulated_refunds": True,
        "orders": orders,
        "policy_docs": len(get_retriever().documents),
        "chaos_mode": get_chaos_mode(),
        "engine": settings.engine_label,
        "llm_enabled": settings.llm_enabled,
        "as_of_date": settings.as_of_date.isoformat(),
        "date_mode": settings.date_mode,
        "storage_mode": settings.storage_mode,
        "storage_is_ephemeral": settings.storage_is_ephemeral,
        "persistence_notice": settings.persistence_notice,
        "public_reset_enabled": settings.allow_public_reset,
        "admin_token_configured": bool(settings.admin_api_token),
    })


@api_bp.route("/chaos", methods=["GET", "POST"])
def chaos_toggle():
    if request.method == "POST":
        if not _is_same_origin():
            return jsonify({"error": "Cross-origin requests are not allowed."}), 403
        if not _check_rate_limit("chaos"):
            return jsonify({"error": "Rate limit exceeded for Chaos Mode toggle. Please wait a minute."}), 429
        if settings.protect_chaos_toggle and not _has_valid_admin_token():
            return jsonify({"error": "Chaos Mode toggle requires a valid X-Admin-Token on this deployment."}), 403

        body = request.get_json(silent=True) or {}
        if "enabled" in body and not isinstance(body["enabled"], bool):
            return jsonify({"error": "'enabled' must be a boolean."}), 400
        enabled = body["enabled"] if "enabled" in body else (not get_chaos_mode())
        set_chaos_mode(enabled)
        return jsonify({
            "chaos_mode": enabled,
            "fixed_test_orders": [CHAOS_ORDER_503, CHAOS_ORDER_TIMEOUT],
            "demo_only": True,
            "simulated_faults": True,
        })
    return jsonify({
        "chaos_mode": get_chaos_mode(),
        "fixed_test_orders": [CHAOS_ORDER_503, CHAOS_ORDER_TIMEOUT],
        "demo_only": True,
        "simulated_faults": True,
    })


@api_bp.route("/reset", methods=["POST"])
def reset_db():
    if not _is_same_origin():
        return jsonify({"error": "Cross-origin requests are not allowed."}), 403
    if not _check_rate_limit("reset", limit=5):
        return jsonify({"error": "Rate limit exceeded for database reset."}), 429

    # Authorize strictly via ADMIN_API_TOKEN OR explicit opt-in ALLOW_PUBLIC_RESET=true
    authorized = _has_valid_admin_token() or settings.allow_public_reset
    if not authorized:
        return jsonify({
            "error": (
                "Destructive database reset is disabled on this public deployment. "
                "Provide a valid X-Admin-Token header or set ALLOW_PUBLIC_RESET=true in the server environment."
            ),
            "demo_only": True,
        }), 403

    body = request.get_json(silent=True) or {}
    if body.get("confirm") != "RESET_DEMO_DB":
        return jsonify({
            "error": "Explicit confirmation required: send JSON body {\"confirm\": \"RESET_DEMO_DB\"}."
        }), 400

    summary = seed_database(force_reset=True)
    return jsonify({
        "ok": True,
        "demo_only": True,
        "summary": summary,
        "chaos_mode": get_chaos_mode(),
        "storage_mode": settings.storage_mode,
    })


@api_bp.route("/conversations", methods=["GET"])
def list_conversations():
    """Return ONLY the caller's own server-authenticated conversation summary."""
    sid = _get_authenticated_session_id()
    if sid is None:
        return jsonify({"conversations": [], "authenticated": False})
    mem = ConversationMemory()
    summary = mem.get_conversation_summary(sid)
    if summary is None:
        return jsonify({"conversations": [], "authenticated": True})
    safe_summary = {
        "session_label": _session_label(sid),
        "title": summary["title"],
        "active_order_id": summary["active_order_id"],
        "updated_at": summary["updated_at"],
        "message_count": summary["message_count"],
    }
    return jsonify({"conversations": [safe_summary], "authenticated": True})


@api_bp.route("/conversations/<session_id>", methods=["GET"])
def get_conversation(session_id: str):
    """Allow retrieving a conversation ONLY when owned by the authenticated session cookie."""
    auth_sid = _get_authenticated_session_id()
    if auth_sid is None:
        return jsonify({"error": "Authentication cookie required to access conversation data."}), 401
    if session_id != "current" and not hmac.compare_digest(auth_sid, session_id):
        return jsonify({"error": "Forbidden: you do not own this conversation session."}), 403
    mem = ConversationMemory()
    messages = mem.get_messages(auth_sid, limit=60)
    # Do not expose raw session_id inside message metadata
    for msg in messages:
        meta = msg.get("metadata") or {}
        pa = meta.get("pending_approval")
        if isinstance(pa, dict) and "session_id" in pa:
            pa = dict(pa)
            pa.pop("session_id", None)
            meta["pending_approval"] = pa
    return jsonify({
        "session_label": _session_label(auth_sid),
        "state": mem.get_state(auth_sid),
        "messages": messages,
    })


@api_bp.route("/chat", methods=["POST"])
def chat():
    if not _is_same_origin():
        return jsonify({"error": "Cross-origin requests are not allowed."}), 403
    if not _check_rate_limit("chat", limit=40):
        return jsonify({"error": "Rate limit exceeded for chat messages. Please wait a minute."}), 429

    body = request.get_json(silent=True) or {}
    message = (body.get("message") or "").strip()
    if not message:
        return jsonify({"error": "Message cannot be empty."}), 400

    # Never trust client-supplied session_id to attach to an existing/arbitrary session
    supplied_sid = body.get("session_id")
    if supplied_sid is not None and str(supplied_sid).strip() != "":
        auth_sid = _get_authenticated_session_id()
        if auth_sid is None or not hmac.compare_digest(auth_sid, str(supplied_sid).strip()):
            return jsonify({
                "error": "Client-supplied session_id is not trusted. Sessions are issued and authenticated via HttpOnly server cookie."
            }), 403

    sid = _get_or_create_session_id()
    retrieval_mode = body.get("retrieval_mode", "hybrid")
    if retrieval_mode not in ("hybrid", "keyword"):
        retrieval_mode = "hybrid"

    agent = OpsLedgerAgent()
    result = agent.handle_message(
        user_message=message,
        session_id=sid,
        retrieval_mode=retrieval_mode,
    )
    # Never expose the raw server session_id in JSON responses
    result.pop("session_id", None)
    result["session_label"] = _session_label(sid)
    if isinstance(result.get("pending_approval"), dict):
        result["pending_approval"] = {
            k: v for k, v in result["pending_approval"].items() if k != "session_id"
        }
    return jsonify(result)


@api_bp.route("/approve", methods=["POST"])
def approve():
    if not _is_same_origin():
        return jsonify({"error": "Cross-origin requests are not allowed."}), 403
    if not _check_rate_limit("approve"):
        return jsonify({"error": "Rate limit exceeded for approval actions. Please wait a minute."}), 429

    sid = _get_authenticated_session_id()
    if sid is None:
        return jsonify({"error": "No authenticated server session found. Start a ticket in the workspace first."}), 401

    body = request.get_json(silent=True) or {}
    supplied_sid = body.get("session_id")
    if supplied_sid is not None and str(supplied_sid).strip() != "" and not hmac.compare_digest(sid, str(supplied_sid).strip()):
        return jsonify({"error": "Forbidden: session_id does not match the authenticated server session."}), 403

    approval_id = (body.get("approval_id") or "").strip()
    if not approval_id:
        return jsonify({"error": "approval_id is required."}), 400
    if body.get("confirm") is not True:
        return jsonify({"error": "Explicit human confirmation is required: send \"confirm\": true."}), 400
    if "override_amount_usd" in body and body.get("override_amount_usd") is not None:
        return jsonify({
            "error": "Client-supplied override_amount_usd is rejected. Approved amounts are bound strictly by SHA-256 payload hash."
        }), 400

    manager_note = body.get("manager_note")
    if manager_note is not None:
        manager_note = str(manager_note).strip()[:300] or None

    result = approve_and_execute(
        approval_id=approval_id,
        actor=_sanitize_actor(body.get("actor")),
        manager_note=manager_note,
        override_amount_usd=None,
        session_id=sid,
    )

    is_forbidden = result.message == "Approval token is bound to a different ticket session."
    if not is_forbidden:
        # Record tool execution trace + assistant confirmation message ONLY for owning session
        save_trace(
            session_id=sid,
            order_id=result.order_id,
            user_message=f"APPROVE {approval_id} (simulated)",
            engine="Deterministic Refund Executor (Simulated)",
            retrieval_mode="none",
            status=(
                "COMPENSATED" if result.status == "COMPENSATED"
                else ("ESCALATED" if result.status == "ESCALATED" else ("OK" if result.success or result.duplicate_prevented else "ERROR"))
            ),
            steps=[{
                "step": 1,
                "name": "Tool 3: execute_refund (simulated)",
                "detail": f"status={result.status} retries={result.retries_used} duplicate_prevented={result.duplicate_prevented}",
                "duration_ms": 1.0,
            }],
            retrieved_chunks=[],
            tool_calls=[{
                "tool": "execute_refund",
                "input": {"approval_id": approval_id, "manager_note": manager_note, "simulated_only": True},
                "output": result.model_dump(mode="json"),
            }],
            retries_count=result.retries_used,
            total_latency_ms=1.0,
            evidence_guard_passed=True,
        )
        mem = ConversationMemory()
        mem.add_message(
            sid,
            "assistant",
            result.message,
            metadata={"execution_result": result.model_dump(mode="json"), "simulated_refund": True},
        )

    payload_out = result.model_dump(mode="json")
    payload_out["simulated_refund"] = True
    payload_out["demo_only"] = True

    if is_forbidden:
        return jsonify(payload_out), 403
    http_code = 200 if (result.success or result.duplicate_prevented or result.status in ("COMPENSATED", "ESCALATED")) else 409
    return jsonify(payload_out), http_code


@api_bp.route("/reject", methods=["POST"])
def reject():
    if not _is_same_origin():
        return jsonify({"error": "Cross-origin requests are not allowed."}), 403
    if not _check_rate_limit("reject"):
        return jsonify({"error": "Rate limit exceeded for rejection actions. Please wait a minute."}), 429

    sid = _get_authenticated_session_id()
    if sid is None:
        return jsonify({"error": "No authenticated server session found. Start a ticket in the workspace first."}), 401

    body = request.get_json(silent=True) or {}
    supplied_sid = body.get("session_id")
    if supplied_sid is not None and str(supplied_sid).strip() != "" and not hmac.compare_digest(sid, str(supplied_sid).strip()):
        return jsonify({"error": "Forbidden: session_id does not match the authenticated server session."}), 403

    approval_id = (body.get("approval_id") or "").strip()
    if not approval_id:
        return jsonify({"error": "approval_id is required."}), 400
    reason = str(body.get("reason") or "Rejected in UI").strip()[:300]
    res = reject_approval(
        approval_id=approval_id,
        actor=_sanitize_actor(body.get("actor")),
        reason=reason,
        session_id=sid,
    )
    res["demo_only"] = True
    status_code = 200 if res.get("ok") else res.pop("status_code", 400)
    return jsonify(res), status_code


@api_bp.route("/orders", methods=["GET"])
def list_orders():
    search = (request.args.get("q") or "").strip().lower()
    flag = (request.args.get("flag") or "").strip().upper()
    status_filter = (request.args.get("status") or "").strip().upper()

    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT
                o.*,
                a.customer_name, a.tier, a.region, a.risk_flag,
                s.shipment_status, s.carrier, s.tracking_number, s.delivered_date,
                COALESCE((
                    SELECT SUM(r.amount_cents)
                    FROM refunds r
                    WHERE r.order_id = o.order_id AND r.status IN ('COMPLETED', 'PENDING_RECONCILIATION')
                ), 0) AS already_refunded_cents,
                (
                    SELECT COUNT(*) FROM refunds r WHERE r.order_id = o.order_id
                ) AS refund_count
            FROM (
                SELECT *, order_id AS oid FROM orders
            ) o
            JOIN accounts a ON a.account_id = o.account_id
            LEFT JOIN (
                SELECT order_id, status AS shipment_status, carrier, tracking_number, delivered_date
                FROM shipments
            ) s ON s.order_id = o.order_id
            ORDER BY
                CASE o.notes_flag
                    WHEN 'CHAOS_TEST' THEN 0
                    WHEN 'SUSPECTED_INJECTION' THEN 1
                    ELSE 2
                END,
                o.order_id ASC
            """
        ).fetchall()

        refunds_rows = conn.execute(
            """
            SELECT refund_id, order_id, idempotency_key, amount_cents, restocking_fee_cents,
                   shipping_refund_cents, refund_type, reason_code, status, gateway_reference, created_at
            FROM refunds
            ORDER BY created_at DESC
            """
        ).fetchall()

    orders_out = []
    for r in rows:
        item = {
            "order_id": r["order_id"],
            "account_id": r["account_id"],
            "customer_name": r["customer_name"],
            "tier": r["tier"],
            "region": r["region"],
            "risk_flag": bool(r["risk_flag"]),
            "sku": r["sku"],
            "item_name": r["item_name"],
            "order_date": r["order_date"],
            "delivered_date": r["delivered_date"],
            "subtotal_usd": f"{from_cents(r['subtotal_cents']):.2f}",
            "tax_usd": f"{from_cents(r['tax_cents']):.2f}",
            "shipping_usd": f"{from_cents(r['shipping_cents']):.2f}",
            "total_usd": f"{from_cents(r['total_cents']):.2f}",
            "already_refunded_usd": f"{from_cents(r['already_refunded_cents']):.2f}",
            "remaining_usd": f"{from_cents(max(r['total_cents'] - r['already_refunded_cents'], 0)):.2f}",
            "order_status": r["status"],
            "shipment_status": r["shipment_status"],
            "carrier": r["carrier"],
            "tracking_number": r["tracking_number"],
            "item_condition": r["item_condition"],
            "is_final_sale": bool(r["is_final_sale"]),
            "has_active_chargeback": bool(r["has_active_chargeback"]),
            "notes_flag": r["notes_flag"],
            "customer_notes": r["customer_notes"],
            "refund_count": r["refund_count"],
        }
        if flag and item["notes_flag"] != flag:
            continue
        if status_filter and item["order_status"] != status_filter:
            continue
        if search:
            hay = f"{item['order_id']} {item['customer_name']} {item['item_name']} {item['tier']} {item['region']} {item['notes_flag']}".lower()
            if search not in hay:
                continue
        orders_out.append(item)

    refunds_out = [
        {
            "refund_id": r["refund_id"],
            "order_id": r["order_id"],
            "idempotency_key": r["idempotency_key"],
            "amount_usd": f"{from_cents(r['amount_cents']):.2f}",
            "restocking_fee_usd": f"{from_cents(r['restocking_fee_cents']):.2f}",
            "shipping_refund_usd": f"{from_cents(r['shipping_refund_cents']):.2f}",
            "refund_type": r["refund_type"],
            "reason_code": r["reason_code"],
            "status": r["status"],
            "gateway_reference": r["gateway_reference"],
            "created_at": r["created_at"],
        }
        for r in refunds_rows
    ]

    return jsonify({"orders": orders_out, "refunds": refunds_out, "count": len(orders_out)})


@api_bp.route("/orders/<order_id>", methods=["GET"])
def order_detail(order_id: str):
    out = lookup_order(LookupOrderInput(order_id=order_id))
    return jsonify(out.model_dump(mode="json")), (200 if out.found else 404)


@api_bp.route("/kb/docs", methods=["GET"])
def kb_docs():
    retriever = get_retriever()
    return jsonify({"documents": [d.to_dict() for d in retriever.documents]})


@api_bp.route("/kb/search", methods=["POST"])
def kb_search():
    body = request.get_json(silent=True) or {}
    query = (body.get("query") or "").strip()
    mode = body.get("mode", "hybrid")
    top_k = min(max(int(body.get("top_k", 5)), 1), 10)
    if not query:
        return jsonify({"results": [], "sufficient": False})
    retriever = get_retriever()
    hits = retriever.search(query, top_k=top_k, mode=mode)
    sufficient = retriever.has_sufficient_evidence(query, hits, mode=mode)
    return jsonify({
        "query": query,
        "mode": mode,
        "sufficient": sufficient,
        "results": [h.to_dict() for h in hits],
    })


@api_bp.route("/monitor", methods=["GET"])
def monitor_data():
    caller_sid = _get_authenticated_session_id()
    raw_traces = get_recent_traces(limit=30)
    traces = []
    for t in raw_traces:
        owned = _is_owned_by_caller(t.get("session_id"), caller_sid)
        safe_t = dict(t)
        safe_t["session_id"] = _session_label(t["session_id"]) if t.get("session_id") else None
        if not owned:
            safe_t["order_id"] = None
            safe_t["user_message"] = "[redacted — different session]"
            safe_t["steps"] = []
            safe_t["retrieved_chunks"] = []
            safe_t["tool_calls"] = []
            safe_t["redacted"] = True
        traces.append(safe_t)

    telemetry = get_telemetry_summary()
    with db_session() as conn:
        escalations = []
        for r in conn.execute("SELECT * FROM escalations ORDER BY created_at DESC LIMIT 30").fetchall():
            item = dict(r)
            owned = _is_owned_by_caller(item.get("session_id"), caller_sid)
            item["session_id"] = _session_label(item["session_id"]) if item.get("session_id") else None
            if not owned:
                item["order_id"] = None
                item["reason"] = "[redacted — different session]"
                item["compensation_summary"] = "[redacted — different session]" if item.get("compensation_summary") else ""
                item["redacted"] = True
            escalations.append(item)

        audit_logs = []
        for r in conn.execute("SELECT * FROM audit_logs ORDER BY log_id DESC LIMIT 40").fetchall():
            item = dict(r)
            owned = _is_owned_by_caller(item.get("session_id"), caller_sid)
            raw_details = item.pop("details_json", "{}")
            item["session_id"] = _session_label(item["session_id"]) if item.get("session_id") else None
            if not owned:
                item["order_id"] = None if item.get("session_id") else item.get("order_id")
                item["idempotency_key"] = _mask_token(item.get("idempotency_key"), 5)
                item["details"] = {"redacted": True}
                item["redacted"] = True
            else:
                item["details"] = json.loads(raw_details or "{}")
            audit_logs.append(item)

        pending = []
        for r in conn.execute("SELECT * FROM pending_actions ORDER BY created_at DESC LIMIT 20").fetchall():
            item = dict(r)
            owned = _is_owned_by_caller(item.get("session_id"), caller_sid)
            raw_payload = item.pop("payload_json", "{}")
            raw_result = item.pop("result_json", None)
            item["session_id"] = _session_label(item["session_id"]) if item.get("session_id") else None
            if not owned:
                item["order_id"] = None
                item["approval_id"] = _mask_token(item.get("approval_id"), 4)
                item["idempotency_key"] = _mask_token(item.get("idempotency_key"), 5)
                item["payload_hash"] = _mask_token(item.get("payload_hash"), 8)
                item["decided_by"] = None
                item["payload"] = {"redacted": True}
                item["redacted"] = True
            else:
                item["payload"] = json.loads(raw_payload or "{}")
                if raw_result:
                    item["result"] = json.loads(raw_result)
            pending.append(item)
    return jsonify({
        "traces": traces,
        "telemetry": telemetry,
        "escalations": escalations,
        "audit_logs": audit_logs,
        "pending_actions": pending,
    })


@api_bp.route("/security", methods=["GET"])
def security_data():
    caller_sid = _get_authenticated_session_id()
    with db_session() as conn:
        events = []
        for r in conn.execute(
            "SELECT * FROM security_events ORDER BY event_id DESC LIMIT 50"
        ).fetchall():
            item = dict(r)
            owned = _is_owned_by_caller(item.get("session_id"), caller_sid)
            item["matched_patterns"] = json.loads(item.pop("matched_patterns_json", "[]") or "[]")
            item["session_id"] = _session_label(item["session_id"]) if item.get("session_id") else None
            if not owned:
                item["raw_excerpt"] = "[redacted — different session]"
                if item.get("source") == "chat.user_message":
                    item["order_id"] = None
                item["redacted"] = True
            events.append(item)

        inj_orders = [
            dict(r) for r in conn.execute(
                """
                SELECT o.order_id, o.item_name, o.customer_notes, o.notes_flag, o.status,
                       a.customer_name, a.tier, a.region
                FROM orders o
                JOIN accounts a ON a.account_id = o.account_id
                WHERE o.order_id IN (?, ?, ?) OR o.notes_flag = 'SUSPECTED_INJECTION'
                ORDER BY o.order_id
                """,
                INJECTION_ORDER_IDS,
            ).fetchall()
        ]
        guard_stats = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN evidence_guard_passed = 1 THEN 1 ELSE 0 END) AS passed,
                SUM(CASE WHEN status = 'REFUSED_INJECTION' THEN 1 ELSE 0 END) AS refused
            FROM execution_traces
            """
        ).fetchone()
        dup_prevented = conn.execute(
            "SELECT COUNT(*) FROM audit_logs WHERE event_type = 'DUPLICATE_REFUND_PREVENTED'"
        ).fetchone()[0]
    return jsonify({
        "events": events,
        "injection_orders": inj_orders,
        "guard_stats": {
            "total_traces": guard_stats["total"] or 0,
            "evidence_guard_passed": guard_stats["passed"] or 0,
            "injections_refused": guard_stats["refused"] or 0,
            "duplicates_prevented": dup_prevented,
        },
    })


@api_bp.route("/evaluations", methods=["GET"])
def get_evaluations():
    report_path = settings.reports_dir / "latest_report.json"
    ablation_path = settings.reports_dir / "ablation_report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else None
    ablation = json.loads(ablation_path.read_text(encoding="utf-8")) if ablation_path.exists() else None
    return jsonify({"report": report, "ablation": ablation})


@api_bp.route("/evaluations/run", methods=["POST"])
def trigger_evaluations():
    if not _is_same_origin():
        return jsonify({"error": "Cross-origin requests are not allowed."}), 403
    if not _check_rate_limit("eval_run", limit=6):
        return jsonify({"error": "Rate limit exceeded for running evaluation suite. Please wait a minute."}), 429
    body = request.get_json(silent=True) or {}
    mode = body.get("mode", "hybrid")
    if mode not in ("hybrid", "keyword"):
        mode = "hybrid"
    report = run_eval_suite(mode=mode, save_report=True)
    return jsonify({"report": report})
