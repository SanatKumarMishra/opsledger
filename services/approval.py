"""Human approval lifecycle bound to exact SHA-256 pending action payloads."""

from __future__ import annotations

import hmac
import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from config import settings
from database.db import db_session, immediate_transaction, log_audit, utc_now_iso
from tools.refund_executor import compute_action_hash, execute_refund
from tools.schemas import EligibilityOutput, RefundExecutionInput, RefundExecutionOutput


def create_pending_refund_approval(
    session_id: str,
    eligibility: EligibilityOutput,
    db_path: Path | str | None = None,
    supersede_existing: bool = True,
) -> dict[str, Any]:
    """Create a pending human approval bound to the exact deterministic refund breakdown."""
    approval_id = f"APR-{uuid.uuid4().hex[:8].upper()}"
    idempotency_key = f"idem-{session_id[:10]}-{eligibility.order_id}-{uuid.uuid4().hex[:6]}"
    now_dt = datetime.now(timezone.utc).replace(microsecond=0)
    expires_at = (now_dt + timedelta(minutes=settings.approval_ttl_minutes)).isoformat()

    payload_hash = compute_action_hash(
        session_id=session_id,
        order_id=eligibility.order_id,
        refund_amount_usd=eligibility.net_refund_usd,
        refund_type=eligibility.recommended_refund_type,
        reason_code=eligibility.reason_code,
        idempotency_key=idempotency_key,
    )

    payload_data = {
        "order_id": eligibility.order_id,
        "refund_amount_usd": eligibility.net_refund_usd,
        "refund_type": eligibility.recommended_refund_type,
        "reason_code": eligibility.reason_code,
        "subtotal_base_usd": eligibility.subtotal_base_usd,
        "restocking_fee_rate_pct": eligibility.restocking_fee_rate_pct,
        "restocking_fee_usd": eligibility.restocking_fee_usd,
        "tax_refund_usd": eligibility.tax_refund_usd,
        "shipping_refund_usd": eligibility.shipping_refund_usd,
        "interception_fee_usd": eligibility.interception_fee_usd,
        "return_label_fee_usd": eligibility.return_label_fee_usd,
        "gift_card_credit_portion_usd": eligibility.gift_card_credit_portion_usd,
        "citations": eligibility.citations,
        "policy_conflicts_resolved": eligibility.policy_conflicts_resolved,
        "requires_manager_note": eligibility.requires_manager_note,
    }

    with db_session(db_path) as conn:
        with immediate_transaction(conn):
            if supersede_existing:
                conn.execute(
                    """
                    UPDATE pending_actions
                    SET status='SUPERSEDED', decided_at=?
                    WHERE session_id=? AND status='PENDING'
                    """,
                    (now_dt.isoformat(), session_id),
                )

            conn.execute(
                """
                INSERT INTO pending_actions (
                    approval_id, session_id, order_id, action_type, payload_json,
                    payload_hash, idempotency_key, status, requires_manager_note,
                    created_at, expires_at
                )
                VALUES (?, ?, ?, 'EXECUTE_REFUND', ?, ?, ?, 'PENDING', ?, ?, ?)
                """,
                (
                    approval_id,
                    session_id,
                    eligibility.order_id,
                    json.dumps(payload_data),
                    payload_hash,
                    idempotency_key,
                    1 if eligibility.requires_manager_note else 0,
                    now_dt.isoformat(),
                    expires_at,
                ),
            )
            log_audit(
                conn,
                event_type="APPROVAL_CREATED",
                actor="agent",
                details={
                    "approval_id": approval_id,
                    "payload_hash": payload_hash,
                    "amount_usd": eligibility.net_refund_usd,
                    "refund_type": eligibility.recommended_refund_type,
                },
                session_id=session_id,
                order_id=eligibility.order_id,
                idempotency_key=idempotency_key,
            )

    return {
        "approval_id": approval_id,
        "session_id": session_id,
        "order_id": eligibility.order_id,
        "idempotency_key": idempotency_key,
        "payload_hash": payload_hash,
        "status": "PENDING",
        "requires_manager_note": eligibility.requires_manager_note,
        "expires_at": expires_at,
        "payload": payload_data,
    }


def approve_and_execute(
    approval_id: str,
    actor: str = "operator",
    manager_note: str | None = None,
    override_amount_usd: str | None = None,
    session_id: str | None = None,
    db_path: Path | str | None = None,
    chaos_mode: bool | None = None,
) -> RefundExecutionOutput:
    """Verify approval binding (including optional session ownership) and execute."""
    with db_session(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM pending_actions WHERE approval_id = ?",
            (approval_id,),
        ).fetchone()
    if row is None:
        return RefundExecutionOutput(
            success=False,
            status="REJECTED",
            order_id="UNKNOWN",
            idempotency_key="none",
            amount_usd="0.00",
            refund_type="ORIGINAL_PAYMENT",
            message=f"Approval `{approval_id}` not found.",
        )

    if session_id is not None and not hmac.compare_digest(str(row["session_id"]), str(session_id)):
        return RefundExecutionOutput(
            success=False,
            status="REJECTED",
            order_id=row["order_id"],
            idempotency_key="redacted",
            amount_usd="0.00",
            refund_type="ORIGINAL_PAYMENT",
            message="Approval token is bound to a different ticket session.",
        )

    payload_data = json.loads(row["payload_json"])
    amount_to_run = override_amount_usd if override_amount_usd is not None else payload_data["refund_amount_usd"]

    exec_input = RefundExecutionInput(
        approval_id=row["approval_id"],
        session_id=row["session_id"],
        order_id=row["order_id"],
        refund_amount_usd=Decimal(str(amount_to_run)),
        refund_type=payload_data["refund_type"],
        reason_code=payload_data["reason_code"],
        idempotency_key=row["idempotency_key"],
        payload_hash=row["payload_hash"],
        actor=actor,
        manager_note=manager_note,
        chaos_mode=chaos_mode,
    )
    return execute_refund(exec_input, db_path=db_path)


def reject_approval(
    approval_id: str,
    actor: str = "operator",
    reason: str = "Rejected by operator",
    session_id: str | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    now = utc_now_iso()
    with db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM pending_actions WHERE approval_id=?", (approval_id,)).fetchone()
        if row is None:
            return {"ok": False, "error": "Approval not found."}
        if session_id is not None and not hmac.compare_digest(str(row["session_id"]), str(session_id)):
            return {"ok": False, "error": "Approval token is bound to a different ticket session.", "status_code": 403}
        if row["status"] != "PENDING":
            return {"ok": False, "error": f"Approval is already `{row['status']}`."}
        with immediate_transaction(conn):
            conn.execute(
                "UPDATE pending_actions SET status='REJECTED', decided_at=?, decided_by=?, result_json=? WHERE approval_id=?",
                (now, actor, json.dumps({"reason": reason}), approval_id),
            )
            log_audit(
                conn,
                event_type="APPROVAL_REJECTED",
                actor=actor,
                details={"approval_id": approval_id, "reason": reason},
                session_id=row["session_id"],
                order_id=row["order_id"],
                idempotency_key=row["idempotency_key"],
            )
    return {"ok": True, "approval_id": approval_id, "status": "REJECTED"}
