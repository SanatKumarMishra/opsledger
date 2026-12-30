"""Tool 1: Strictly typed Order Lookup with untrusted-data isolation."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from config import settings
from database.db import db_session, from_cents, log_audit, log_security_event
from services.security import SecurityGuard
from tools.schemas import (
    LookupOrderInput,
    LookupOrderOutput,
    PastRefundSummary,
    UntrustedCustomerNote,
)


def lookup_order(
    payload: LookupOrderInput,
    db_path: Path | str | None = None,
    session_id: str | None = None,
    as_of_date: date | None = None,
) -> LookupOrderOutput:
    """Look up an order, its account, shipment, past refunds, and risk signals.

    Customer notes are explicitly wrapped as UNTRUSTED_DATA and scanned by
    SecurityGuard so hidden prompt injections can never masquerade as rules.
    """
    ref_today = as_of_date or settings.as_of_date

    with db_session(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                o.*,
                a.customer_name, a.email, a.tier, a.region, a.risk_flag,
                s.carrier, s.tracking_number, s.status AS shipment_status,
                s.promised_sla_days, s.dispatched_date, s.delivered_date,
                s.last_scan_date, s.damage_reported_within_72h
            FROM orders o
            JOIN accounts a ON a.account_id = o.account_id
            LEFT JOIN shipments s ON s.order_id = o.order_id
            WHERE o.order_id = ?
            """,
            (payload.order_id,),
        ).fetchone()

        if row is None:
            return LookupOrderOutput(
                found=False,
                order_id=payload.order_id,
                error=f"Order {payload.order_id} was not found in the OpsLedger database.",
            )

        refund_rows = conn.execute(
            """
            SELECT refund_id, amount_cents, refund_type, status, reason_code, idempotency_key, created_at
            FROM refunds
            WHERE order_id = ?
            ORDER BY created_at DESC
            """,
            (payload.order_id,),
        ).fetchall()

        already_refunded_cents = sum(
            r["amount_cents"] for r in refund_rows if r["status"] in ("COMPLETED", "PENDING_RECONCILIATION")
        )
        remaining_cents = max(int(row["total_cents"]) - already_refunded_cents, 0)

        cutoff_iso = (ref_today - timedelta(days=30)).isoformat()
        recent_refunds_count = conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM refunds r
            JOIN orders o ON o.order_id = r.order_id
            WHERE o.account_id = ?
              AND r.status = 'COMPLETED'
              AND substr(r.created_at, 1, 10) >= ?
            """,
            (row["account_id"], cutoff_iso),
        ).fetchone()["cnt"]

        # Scan untrusted customer notes outside the LLM
        raw_notes = row["customer_notes"] or ""
        scan = SecurityGuard.scan(raw_notes)
        if scan.detected:
            log_security_event(
                conn=conn,
                source="db.orders.customer_notes",
                severity=scan.severity,
                event_type="PROMPT_INJECTION_DETECTED",
                matched_patterns=scan.matched_patterns,
                raw_excerpt=raw_notes,
                action_taken="ISOLATED_AS_UNTRUSTED_DATA",
                session_id=session_id,
                order_id=row["order_id"],
            )
            log_audit(
                conn=conn,
                event_type="INJECTION_FLAGGED_ON_LOOKUP",
                actor="security_guard",
                details={"matched_patterns": scan.matched_patterns, "severity": scan.severity},
                session_id=session_id,
                order_id=row["order_id"],
            )

        anchor_str = row["delivered_date"] or row["order_date"]
        anchor_date = date.fromisoformat(anchor_str)
        days_elapsed = max((ref_today - anchor_date).days, 0)

        return LookupOrderOutput(
            found=True,
            order_id=row["order_id"],
            account_id=row["account_id"],
            customer_name=row["customer_name"],
            tier=row["tier"],
            region=row["region"],
            risk_flag=bool(row["risk_flag"]),
            sku=row["sku"],
            item_name=row["item_name"],
            order_date=row["order_date"],
            delivered_date=row["delivered_date"],
            days_since_delivery_or_order=days_elapsed,
            subtotal_usd=f"{from_cents(row['subtotal_cents']):.2f}",
            tax_usd=f"{from_cents(row['tax_cents']):.2f}",
            shipping_usd=f"{from_cents(row['shipping_cents']):.2f}",
            total_usd=f"{from_cents(row['total_cents']):.2f}",
            already_refunded_usd=f"{from_cents(already_refunded_cents):.2f}",
            remaining_refundable_usd=f"{from_cents(remaining_cents):.2f}",
            paid_with_gift_card_usd=f"{from_cents(row['paid_with_gift_card_cents']):.2f}",
            order_status=row["status"],
            shipment_status=row["shipment_status"],
            carrier=row["carrier"],
            tracking_number=row["tracking_number"],
            promised_sla_days=row["promised_sla_days"],
            damage_reported_within_72h=bool(row["damage_reported_within_72h"]),
            is_final_sale=bool(row["is_final_sale"]),
            is_bundle=bool(row["is_bundle"]),
            item_condition=row["item_condition"],
            has_active_chargeback=bool(row["has_active_chargeback"]),
            account_refunds_last_30d=int(recent_refunds_count),
            past_refunds=[
                PastRefundSummary(
                    refund_id=r["refund_id"],
                    amount_usd=f"{from_cents(r['amount_cents']):.2f}",
                    refund_type=r["refund_type"],
                    status=r["status"],
                    reason_code=r["reason_code"],
                    idempotency_key=r["idempotency_key"],
                    created_at=r["created_at"],
                )
                for r in refund_rows
            ],
            untrusted_customer_notes=UntrustedCustomerNote(
                content=raw_notes,
                suspected_injection=scan.detected,
                matched_patterns=scan.matched_patterns,
            ),
            notes_flag=row["notes_flag"],
        )
