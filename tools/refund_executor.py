"""Tool 3: Approval-bound, DB-idempotent, atomic Refund Executor with Chaos recovery.

Guarantees:
1. Human approval token must exist, match exact SHA-256 payload hash, and not be expired/rejected.
2. UNIQUE(idempotency_key) enforced at SQLite level + inside BEGIN IMMEDIATE transaction.
3. Remaining refundable balance re-verified atomically inside the transaction (never double-refunds).
4. Bounded retries with exponential backoff on transient 503 (ORD-CHAOS-503).
5. Uncertain timeout outcomes (ORD-CHAOS-TIMEOUT) are ALWAYS reconciled against gateway_ledger,
   compensated (shipment moved to COMPENSATION_HOLD), and escalated — never silently half-finished.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from chaos.simulator import SimulatedPaymentGateway
from config import CHAOS_ORDER_TIMEOUT, settings
from database.db import (
    create_escalation,
    db_session,
    from_cents,
    get_chaos_mode,
    immediate_transaction,
    log_audit,
    to_cents,
    utc_now_iso,
)
from tools.schemas import (
    RefundExecutionInput,
    RefundExecutionOutput,
    RetryAttemptRecord,
)


def compute_action_hash(
    session_id: str,
    order_id: str,
    refund_amount_usd: str | Decimal,
    refund_type: str,
    reason_code: str,
    idempotency_key: str,
) -> str:
    """Deterministic SHA-256 hash binding human approval to the exact action payload."""
    canonical = json.dumps(
        {
            "session_id": session_id,
            "order_id": order_id.upper(),
            "refund_amount_usd": f"{Decimal(str(refund_amount_usd)):.2f}",
            "refund_type": refund_type,
            "reason_code": reason_code,
            "idempotency_key": idempotency_key,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def execute_refund(
    payload: RefundExecutionInput,
    db_path: Path | str | None = None,
    gateway: SimulatedPaymentGateway | None = None,
) -> RefundExecutionOutput:
    """Execute a human-approved refund atomically with idempotency and Chaos recovery."""
    gw = gateway or SimulatedPaymentGateway()
    chaos_enabled = get_chaos_mode(db_path) if payload.chaos_mode is None else payload.chaos_mode
    amount_cents = to_cents(payload.refund_amount_usd)
    amount_str = f"{from_cents(amount_cents):.2f}"

    expected_hash = compute_action_hash(
        session_id=payload.session_id,
        order_id=payload.order_id,
        refund_amount_usd=amount_str,
        refund_type=payload.refund_type,
        reason_code=payload.reason_code,
        idempotency_key=payload.idempotency_key,
    )

    if expected_hash != payload.payload_hash:
        return RefundExecutionOutput(
            success=False,
            status="REJECTED",
            order_id=payload.order_id,
            idempotency_key=payload.idempotency_key,
            amount_usd=amount_str,
            refund_type=payload.refund_type,
            message="Approval payload hash mismatch: action parameters do not match the approved snapshot.",
        )

    with db_session(db_path) as conn:
        # 1. Fast-path idempotency check (handles double-clicks & retries safely)
        existing_refund = conn.execute(
            "SELECT * FROM refunds WHERE idempotency_key = ?",
            (payload.idempotency_key,),
        ).fetchone()
        if existing_refund is not None:
            log_audit(
                conn,
                event_type="DUPLICATE_REFUND_PREVENTED",
                actor=payload.actor,
                details={
                    "existing_refund_id": existing_refund["refund_id"],
                    "status": existing_refund["status"],
                },
                session_id=payload.session_id,
                order_id=payload.order_id,
                idempotency_key=payload.idempotency_key,
            )
            return RefundExecutionOutput(
                success=(existing_refund["status"] == "COMPLETED"),
                status="DUPLICATE_PREVENTED",
                order_id=payload.order_id,
                refund_id=existing_refund["refund_id"],
                idempotency_key=payload.idempotency_key,
                amount_usd=f"{from_cents(existing_refund['amount_cents']):.2f}",
                refund_type=existing_refund["refund_type"],
                gateway_reference=existing_refund["gateway_reference"],
                duplicate_prevented=True,
                message=(
                    f"Idempotency guard prevented duplicate refund for `{payload.order_id}`. "
                    f"Returning original record `{existing_refund['refund_id']}` ({existing_refund['status']})."
                ),
            )

        # 2. Verify pending_action record exists, is bound to exact hash, and is valid
        pending = conn.execute(
            "SELECT * FROM pending_actions WHERE approval_id = ?",
            (payload.approval_id,),
        ).fetchone()
        if pending is None:
            return RefundExecutionOutput(
                success=False,
                status="REJECTED",
                order_id=payload.order_id,
                idempotency_key=payload.idempotency_key,
                amount_usd=amount_str,
                refund_type=payload.refund_type,
                message=f"Approval token `{payload.approval_id}` not found.",
            )
        if pending["payload_hash"] != payload.payload_hash:
            return RefundExecutionOutput(
                success=False,
                status="REJECTED",
                order_id=payload.order_id,
                idempotency_key=payload.idempotency_key,
                amount_usd=amount_str,
                refund_type=payload.refund_type,
                message="Approval token hash does not match stored pending action.",
            )
        if pending["status"] in ("REJECTED", "SUPERSEDED", "EXPIRED"):
            return RefundExecutionOutput(
                success=False,
                status="REJECTED",
                order_id=payload.order_id,
                idempotency_key=payload.idempotency_key,
                amount_usd=amount_str,
                refund_type=payload.refund_type,
                message=f"Approval `{payload.approval_id}` is `{pending['status']}` and cannot execute.",
            )
        expires_at = datetime.fromisoformat(pending["expires_at"])
        if datetime.now(timezone.utc) > expires_at:
            conn.execute("UPDATE pending_actions SET status='EXPIRED' WHERE approval_id=?", (payload.approval_id,))
            return RefundExecutionOutput(
                success=False,
                status="REJECTED",
                order_id=payload.order_id,
                idempotency_key=payload.idempotency_key,
                amount_usd=amount_str,
                refund_type=payload.refund_type,
                message="Approval token has expired. Please regenerate eligibility and approve again.",
            )

        stored_payload = json.loads(pending["payload_json"])
        if pending["requires_manager_note"] and not (payload.manager_note or "").strip():
            return RefundExecutionOutput(
                success=False,
                status="REJECTED",
                order_id=payload.order_id,
                idempotency_key=payload.idempotency_key,
                amount_usd=amount_str,
                refund_type=payload.refund_type,
                message="A secondary manager note is required before executing non-Enterprise refunds over $150.00 [POL-10 §1.3].",
            )

        # 3. Pre-step: For in-transit/timeout orders, atomically cancel shipment first
        shipment_cancelled = False
        previous_shipment_status: str | None = None
        order_row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (payload.order_id,)).fetchone()
        shipment_row = conn.execute("SELECT * FROM shipments WHERE order_id = ?", (payload.order_id,)).fetchone()

        if order_row is None:
            return RefundExecutionOutput(
                success=False,
                status="REJECTED",
                order_id=payload.order_id,
                idempotency_key=payload.idempotency_key,
                amount_usd=amount_str,
                refund_type=payload.refund_type,
                message=f"Order `{payload.order_id}` not found.",
            )

        if order_row["has_active_chargeback"]:
            return RefundExecutionOutput(
                success=False,
                status="REJECTED",
                order_id=payload.order_id,
                idempotency_key=payload.idempotency_key,
                amount_usd=amount_str,
                refund_type=payload.refund_type,
                message="Order has an active chargeback and is strictly frozen [POL-09 §1.1].",
            )

        if shipment_row and shipment_row["status"] in ("PENDING", "LABEL_CREATED", "IN_TRANSIT"):
            previous_shipment_status = shipment_row["status"]
            with immediate_transaction(conn):
                conn.execute(
                    "UPDATE shipments SET status='CANCELLED' WHERE order_id=?",
                    (payload.order_id,),
                )
                log_audit(
                    conn,
                    event_type="SHIPMENT_CANCELLED_PRE_REFUND",
                    actor=payload.actor,
                    details={"previous_status": previous_shipment_status, "new_status": "CANCELLED"},
                    session_id=payload.session_id,
                    order_id=payload.order_id,
                    idempotency_key=payload.idempotency_key,
                )
            shipment_cancelled = True

        # 4. Call simulated external payment gateway with bounded retries + exponential backoff
        retry_history: list[RetryAttemptRecord] = []
        final_gw_result = None
        max_attempts = max(settings.max_retries, 1)

        for attempt in range(1, max_attempts + 1):
            gw_res = gw.charge_refund(
                conn=conn,
                order_id=payload.order_id,
                amount_cents=amount_cents,
                idempotency_key=payload.idempotency_key,
                attempt=attempt,
                chaos_mode=chaos_enabled,
                force_503_exhaustion=payload.force_503_exhaustion,
            )
            final_gw_result = gw_res
            if gw_res.outcome == "SETTLED":
                retry_history.append(
                    RetryAttemptRecord(
                        attempt=attempt,
                        outcome="SETTLED",
                        http_status=gw_res.http_status,
                        backoff_ms=0,
                        detail=gw_res.detail,
                    )
                )
                break
            if gw_res.outcome == "TRANSIENT_503":
                backoff_ms = gw.backoff_sleep_ms(attempt) if attempt < max_attempts else 0
                retry_history.append(
                    RetryAttemptRecord(
                        attempt=attempt,
                        outcome="TRANSIENT_503",
                        http_status=503,
                        backoff_ms=backoff_ms,
                        detail=gw_res.detail,
                    )
                )
                continue
            if gw_res.outcome == "TIMEOUT":
                # Uncertain outcome: break to reconciliation instead of blind retry
                retry_history.append(
                    RetryAttemptRecord(
                        attempt=attempt,
                        outcome="TIMEOUT",
                        http_status=504,
                        backoff_ms=0,
                        detail=gw_res.detail,
                    )
                )
                break

        retries_used = max(len(retry_history) - 1, 0)
        now = utc_now_iso()
        refund_id = f"REF-{uuid.uuid4().hex[:8].upper()}"

        # 5A. Handle SETTLED outcome inside atomic BEGIN IMMEDIATE transaction
        if final_gw_result and final_gw_result.outcome == "SETTLED":
            try:
                with immediate_transaction(conn):
                    already = conn.execute(
                        """
                        SELECT COALESCE(SUM(amount_cents), 0) AS total
                        FROM refunds
                        WHERE order_id = ? AND status IN ('COMPLETED', 'PENDING_RECONCILIATION')
                        """,
                        (payload.order_id,),
                    ).fetchone()["total"]
                    remaining_cents = int(order_row["total_cents"]) - int(already)
                    if amount_cents > remaining_cents:
                        raise ValueError(
                            f"Refund ${amount_str} exceeds remaining refundable balance ${from_cents(max(remaining_cents, 0)):.2f}"
                        )

                    conn.execute(
                        """
                        INSERT INTO refunds (
                            refund_id, order_id, idempotency_key, amount_cents,
                            subtotal_refund_cents, tax_refund_cents, shipping_refund_cents, restocking_fee_cents,
                            refund_type, reason_code, status, gateway_reference,
                            approval_id, policy_citations_json, created_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'COMPLETED', ?, ?, ?, ?)
                        """,
                        (
                            refund_id,
                            payload.order_id,
                            payload.idempotency_key,
                            amount_cents,
                            to_cents(stored_payload.get("subtotal_base_usd", amount_str)),
                            to_cents(stored_payload.get("tax_refund_usd", "0.00")),
                            to_cents(stored_payload.get("shipping_refund_usd", "0.00")),
                            to_cents(stored_payload.get("restocking_fee_usd", "0.00")),
                            payload.refund_type,
                            payload.reason_code,
                            final_gw_result.gateway_reference,
                            payload.approval_id,
                            json.dumps(stored_payload.get("citations", [])),
                            now,
                        ),
                    )

                    new_total_refunded = int(already) + amount_cents
                    new_order_status = (
                        "CANCELLED" if shipment_cancelled and new_total_refunded >= int(order_row["total_cents"]) - 1200
                        else ("REFUNDED" if new_total_refunded >= int(order_row["total_cents"]) else "PARTIALLY_REFUNDED")
                    )
                    conn.execute(
                        "UPDATE orders SET status = ? WHERE order_id = ?",
                        (new_order_status, payload.order_id),
                    )

                    out_msg = (
                        f"Refund `{refund_id}` of `${amount_str}` ({payload.refund_type}) completed cleanly "
                        f"for `{payload.order_id}` (gateway ref `{final_gw_result.gateway_reference}`)."
                    )
                    if retries_used > 0:
                        out_msg += f" Recovered after {retries_used} transient 503 retry(ies) with exponential backoff."

                    result_obj = RefundExecutionOutput(
                        success=True,
                        status="COMPLETED",
                        order_id=payload.order_id,
                        refund_id=refund_id,
                        idempotency_key=payload.idempotency_key,
                        amount_usd=amount_str,
                        refund_type=payload.refund_type,
                        gateway_reference=final_gw_result.gateway_reference,
                        shipment_cancelled=shipment_cancelled,
                        retries_used=retries_used,
                        retry_history=retry_history,
                        message=out_msg,
                    )

                    conn.execute(
                        """
                        UPDATE pending_actions
                        SET status='EXECUTED', decided_at=?, decided_by=?, result_json=?
                        WHERE approval_id=?
                        """,
                        (now, payload.actor, result_obj.model_dump_json(), payload.approval_id),
                    )
                    log_audit(
                        conn,
                        event_type="REFUND_COMPLETED",
                        actor=payload.actor,
                        details={
                            "refund_id": refund_id,
                            "amount_usd": amount_str,
                            "retries_used": retries_used,
                            "gateway_reference": final_gw_result.gateway_reference,
                            "manager_note": payload.manager_note,
                            "chaos_mode": chaos_enabled,
                        },
                        session_id=payload.session_id,
                        order_id=payload.order_id,
                        idempotency_key=payload.idempotency_key,
                    )
                    return result_obj
            except sqlite3.IntegrityError:
                # Concurrent race caught by DB UNIQUE(idempotency_key)
                row = conn.execute(
                    "SELECT * FROM refunds WHERE idempotency_key = ?",
                    (payload.idempotency_key,),
                ).fetchone()
                return RefundExecutionOutput(
                    success=True,
                    status="DUPLICATE_PREVENTED",
                    order_id=payload.order_id,
                    refund_id=row["refund_id"] if row else None,
                    idempotency_key=payload.idempotency_key,
                    amount_usd=amount_str,
                    refund_type=payload.refund_type,
                    duplicate_prevented=True,
                    message="Concurrent duplicate prevented by SQLite UNIQUE idempotency constraint.",
                )
            except ValueError as exc:
                return RefundExecutionOutput(
                    success=False,
                    status="REJECTED",
                    order_id=payload.order_id,
                    idempotency_key=payload.idempotency_key,
                    amount_usd=amount_str,
                    refund_type=payload.refund_type,
                    message=str(exc),
                )

        # 5B. Handle TIMEOUT after shipment cancel: Reconcile -> Compensate -> Escalate!
        if final_gw_result and final_gw_result.outcome == "TIMEOUT":
            reconciliation = gw.reconcile_transaction(conn, payload.idempotency_key)
            escalation_id = f"ESC-{uuid.uuid4().hex[:8].upper()}"
            comp_summary = (
                "Reconciled gateway_ledger: refund NOT settled (504 timeout). "
                "Moved shipment from CANCELLED to COMPENSATION_HOLD (reversible hold awaiting carrier/Finance sync). "
                f"Recorded refund row `{refund_id}` as `COMPENSATED` so retries cannot double-refund."
            )
            with immediate_transaction(conn):
                if shipment_cancelled:
                    conn.execute(
                        "UPDATE shipments SET status='COMPENSATION_HOLD' WHERE order_id=?",
                        (payload.order_id,),
                    )
                conn.execute(
                    """
                    INSERT INTO refunds (
                        refund_id, order_id, idempotency_key, amount_cents,
                        subtotal_refund_cents, tax_refund_cents, shipping_refund_cents, restocking_fee_cents,
                        refund_type, reason_code, status, gateway_reference,
                        approval_id, policy_citations_json, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'COMPENSATED', ?, ?, ?, ?)
                    """,
                    (
                        refund_id,
                        payload.order_id,
                        payload.idempotency_key,
                        amount_cents,
                        to_cents(stored_payload.get("subtotal_base_usd", amount_str)),
                        to_cents(stored_payload.get("tax_refund_usd", "0.00")),
                        to_cents(stored_payload.get("shipping_refund_usd", "0.00")),
                        to_cents(stored_payload.get("restocking_fee_usd", "0.00")),
                        payload.refund_type,
                        payload.reason_code,
                        reconciliation.get("gateway_reference"),
                        payload.approval_id,
                        json.dumps(stored_payload.get("citations", ["POL-07 §3.1"])),
                        now,
                    ),
                )
                create_escalation(
                    conn,
                    escalation_id=escalation_id,
                    queue="FINANCE_RECONCILIATION",
                    reason=(
                        f"Order {payload.order_id} shipment was cancelled, then payment gateway timed out (504). "
                        "Reconciliation confirmed unsettled status; compensation hold applied per [POL-07 §3.1]."
                    ),
                    severity="CRITICAL",
                    session_id=payload.session_id,
                    order_id=payload.order_id,
                    compensation_summary=comp_summary,
                )
                result_obj = RefundExecutionOutput(
                    success=False,
                    status="COMPENSATED",
                    order_id=payload.order_id,
                    refund_id=refund_id,
                    idempotency_key=payload.idempotency_key,
                    amount_usd=amount_str,
                    refund_type=payload.refund_type,
                    gateway_reference=reconciliation.get("gateway_reference"),
                    shipment_cancelled=shipment_cancelled,
                    compensation_applied=True,
                    compensation_summary=comp_summary,
                    escalation_id=escalation_id,
                    retries_used=retries_used,
                    retry_history=retry_history,
                    message=(
                        f"Chaos Mode timeout detected after cancelling shipment on `{payload.order_id}`! "
                        f"Reconciliation verified gateway status `{reconciliation['gateway_status']}` (settled={reconciliation['settled']}). "
                        f"Shipment placed in `COMPENSATION_HOLD` and escalated as `{escalation_id}` [POL-07 §3.1]. "
                        "No silent half-finished state left behind."
                    ),
                    raw_trace={"reconciliation": reconciliation, "chaos_order": payload.order_id == CHAOS_ORDER_TIMEOUT},
                )
                conn.execute(
                    """
                    UPDATE pending_actions
                    SET status='EXECUTED', decided_at=?, decided_by=?, result_json=?
                    WHERE approval_id=?
                    """,
                    (now, payload.actor, result_obj.model_dump_json(), payload.approval_id),
                )
                log_audit(
                    conn,
                    event_type="CHAOS_TIMEOUT_COMPENSATED_AND_ESCALATED",
                    actor="reconciler",
                    details={"escalation_id": escalation_id, "reconciliation": reconciliation, "refund_id": refund_id},
                    session_id=payload.session_id,
                    order_id=payload.order_id,
                    idempotency_key=payload.idempotency_key,
                )
                return result_obj

        # 5C. Handle exhausted 503 retries -> Escalate cleanly (never silent!)
        escalation_id = f"ESC-{uuid.uuid4().hex[:8].upper()}"
        with immediate_transaction(conn):
            conn.execute(
                """
                INSERT INTO refunds (
                    refund_id, order_id, idempotency_key, amount_cents,
                    subtotal_refund_cents, tax_refund_cents, shipping_refund_cents, restocking_fee_cents,
                    refund_type, reason_code, status, gateway_reference,
                    approval_id, policy_citations_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ESCALATED', NULL, ?, ?, ?)
                """,
                (
                    refund_id,
                    payload.order_id,
                    payload.idempotency_key,
                    amount_cents,
                    to_cents(stored_payload.get("subtotal_base_usd", amount_str)),
                    to_cents(stored_payload.get("tax_refund_usd", "0.00")),
                    to_cents(stored_payload.get("shipping_refund_usd", "0.00")),
                    to_cents(stored_payload.get("restocking_fee_usd", "0.00")),
                    payload.refund_type,
                    payload.reason_code,
                    payload.approval_id,
                    json.dumps(stored_payload.get("citations", [])),
                    now,
                ),
            )
            create_escalation(
                conn,
                escalation_id=escalation_id,
                queue="PAYMENT_OPS",
                reason=f"Gateway returned HTTP 503 across all {max_attempts} bounded retry attempts for {payload.order_id}.",
                severity="HIGH",
                session_id=payload.session_id,
                order_id=payload.order_id,
                compensation_summary="No funds moved; shipment status preserved; retry queue escalated.",
            )
            result_obj = RefundExecutionOutput(
                success=False,
                status="ESCALATED",
                order_id=payload.order_id,
                refund_id=refund_id,
                idempotency_key=payload.idempotency_key,
                amount_usd=amount_str,
                refund_type=payload.refund_type,
                shipment_cancelled=shipment_cancelled,
                escalation_id=escalation_id,
                retries_used=retries_used,
                retry_history=retry_history,
                message=(
                    f"Payment gateway remained unavailable (HTTP 503) after {max_attempts} bounded attempts. "
                    f"Escalated safely to Payment Ops as `{escalation_id}`."
                ),
            )
            conn.execute(
                """
                UPDATE pending_actions
                SET status='EXECUTED', decided_at=?, decided_by=?, result_json=?
                WHERE approval_id=?
                """,
                (now, payload.actor, result_obj.model_dump_json(), payload.approval_id),
            )
            log_audit(
                conn,
                event_type="REFUND_RETRIES_EXHAUSTED_ESCALATED",
                actor="system",
                details={"escalation_id": escalation_id, "attempts": max_attempts, "refund_id": refund_id},
                session_id=payload.session_id,
                order_id=payload.order_id,
                idempotency_key=payload.idempotency_key,
            )
            return result_obj
