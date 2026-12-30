"""Chaos Mode simulator with bounded retries, exponential backoff, reconciliation,
and compensation for half-finished external operations.

Fixed Chaos Mode test order IDs:
1. ORD-CHAOS-503     -> Returns transient HTTP 503 on attempts 1 & 2, succeeds on attempt 3
                        (or escalates when retries exhausted).
2. ORD-CHAOS-TIMEOUT -> Cancels shipment locally, then times out on external refund gateway.
                        Reconciliation probes gateway_ledger, confirms NOT settled, applies
                        compensation (places shipment into COMPENSATION_HOLD), and opens a
                        high-priority Finance reconciliation escalation.
"""

from __future__ import annotations

import hashlib
import sqlite3
import time
from dataclasses import dataclass
from typing import Any

from config import CHAOS_ORDER_503, CHAOS_ORDER_TIMEOUT, settings
from database.db import utc_now_iso


@dataclass
class GatewayCallResult:
    outcome: str  # 'SETTLED', 'TRANSIENT_503', 'TIMEOUT'
    http_status: int | None
    gateway_reference: str | None
    detail: str


class SimulatedPaymentGateway:
    """Deterministic simulated payment & refund gateway with Chaos Mode fault injection."""

    def __init__(self, base_delay_ms: int | None = None) -> None:
        self.base_delay_ms = settings.retry_base_delay_ms if base_delay_ms is None else base_delay_ms

    @staticmethod
    def _make_ref(order_id: str, idempotency_key: str) -> str:
        digest = hashlib.sha256(f"{order_id}:{idempotency_key}".encode("utf-8")).hexdigest()[:10].upper()
        return f"GW-{digest}"

    def charge_refund(
        self,
        conn: sqlite3.Connection,
        order_id: str,
        amount_cents: int,
        idempotency_key: str,
        attempt: int,
        chaos_mode: bool,
        force_503_exhaustion: bool = False,
    ) -> GatewayCallResult:
        """Execute a single refund attempt against the simulated payment gateway."""
        # Gateway-side idempotency guard: never double-settle an already settled key
        existing = conn.execute(
            "SELECT gateway_reference, status FROM gateway_ledger WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        if existing and existing["status"] == "SETTLED":
            return GatewayCallResult(
                outcome="SETTLED",
                http_status=200,
                gateway_reference=existing["gateway_reference"],
                detail="Gateway ledger returned previously settled idempotent refund.",
            )

        gw_ref = self._make_ref(order_id, idempotency_key)
        now = utc_now_iso()

        # Chaos Fault #1: Temporary HTTP 503 on ORD-CHAOS-503
        if chaos_mode and order_id == CHAOS_ORDER_503:
            should_fail = force_503_exhaustion or attempt < 3
            if should_fail:
                conn.execute(
                    """
                    INSERT INTO gateway_ledger (idempotency_key, order_id, amount_cents, gateway_reference, status, recorded_at)
                    VALUES (?, ?, ?, ?, 'FAILED_503', ?)
                    ON CONFLICT(idempotency_key) DO UPDATE SET status='FAILED_503', recorded_at=excluded.recorded_at
                    """,
                    (idempotency_key, order_id, amount_cents, gw_ref, now),
                )
                return GatewayCallResult(
                    outcome="TRANSIENT_503",
                    http_status=503,
                    gateway_reference=None,
                    detail=f"Chaos Mode injected HTTP 503 Service Unavailable on attempt {attempt}.",
                )

        # Chaos Fault #2: Timeout AFTER shipment cancellation on ORD-CHAOS-TIMEOUT
        if chaos_mode and order_id == CHAOS_ORDER_TIMEOUT:
            conn.execute(
                """
                INSERT INTO gateway_ledger (idempotency_key, order_id, amount_cents, gateway_reference, status, recorded_at)
                VALUES (?, ?, ?, ?, 'TIMEOUT_NOT_SETTLED', ?)
                ON CONFLICT(idempotency_key) DO UPDATE SET status='TIMEOUT_NOT_SETTLED', recorded_at=excluded.recorded_at
                """,
                (idempotency_key, order_id, amount_cents, gw_ref, now),
            )
            return GatewayCallResult(
                outcome="TIMEOUT",
                http_status=504,
                gateway_reference=gw_ref,
                detail=f"Chaos Mode injected gateway read timeout (504) after shipment cancel on attempt {attempt}.",
            )

        # Normal settled outcome
        conn.execute(
            """
            INSERT INTO gateway_ledger (idempotency_key, order_id, amount_cents, gateway_reference, status, recorded_at)
            VALUES (?, ?, ?, ?, 'SETTLED', ?)
            ON CONFLICT(idempotency_key) DO UPDATE SET status='SETTLED', recorded_at=excluded.recorded_at
            """,
            (idempotency_key, order_id, amount_cents, gw_ref, now),
        )
        return GatewayCallResult(
            outcome="SETTLED",
            http_status=200,
            gateway_reference=gw_ref,
            detail="Payment gateway settled refund.",
        )

    def reconcile_transaction(self, conn: sqlite3.Connection, idempotency_key: str) -> dict[str, Any]:
        """Query the simulated gateway ledger to resolve uncertain timeout outcomes."""
        row = conn.execute(
            "SELECT order_id, amount_cents, gateway_reference, status, recorded_at FROM gateway_ledger WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        if row is None:
            return {
                "found": False,
                "gateway_status": "NOT_FOUND",
                "settled": False,
                "gateway_reference": None,
            }
        return {
            "found": True,
            "order_id": row["order_id"],
            "amount_cents": row["amount_cents"],
            "gateway_reference": row["gateway_reference"],
            "gateway_status": row["status"],
            "settled": row["status"] == "SETTLED",
            "recorded_at": row["recorded_at"],
        }

    def backoff_sleep_ms(self, attempt: int) -> int:
        """Compute bounded exponential backoff (attempt 1 -> base, 2 -> 2x, 3 -> 4x)."""
        delay_ms = min(self.base_delay_ms * (2 ** (attempt - 1)), 1500)
        time.sleep(delay_ms / 1000.0)
        return delay_ms
