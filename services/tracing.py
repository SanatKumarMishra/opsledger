"""Execution tracing, percentile latency telemetry (p50/p95), and cost accounting."""

from __future__ import annotations

import json
import math
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

from database.db import db_session, utc_now_iso


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 2)
    rank = (pct / 100.0) * (len(ordered) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return round(ordered[lo], 2)
    frac = rank - lo
    return round(ordered[lo] * (1.0 - frac) + ordered[hi] * frac, 2)


def save_trace(
    *,
    session_id: str | None,
    order_id: str | None,
    user_message: str,
    engine: str,
    retrieval_mode: str,
    status: str,
    steps: list[dict[str, Any]],
    retrieved_chunks: list[dict[str, Any]],
    tool_calls: list[dict[str, Any]],
    retries_count: int,
    total_latency_ms: float,
    input_tokens: int = 0,
    output_tokens: int = 0,
    estimated_cost_usd: str = "0.000000",
    evidence_guard_passed: bool = True,
    db_path: Path | str | None = None,
) -> str:
    trace_id = f"TRC-{uuid.uuid4().hex[:8].upper()}"
    with db_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO execution_traces (
                trace_id, session_id, order_id, user_message, engine, retrieval_mode,
                status, steps_json, retrieved_chunks_json, tool_calls_json,
                retries_count, total_latency_ms, input_tokens, output_tokens,
                estimated_cost_usd, evidence_guard_passed, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trace_id,
                session_id,
                order_id,
                user_message[:500],
                engine,
                retrieval_mode,
                status,
                json.dumps(steps, default=str),
                json.dumps(retrieved_chunks, default=str),
                json.dumps(tool_calls, default=str),
                retries_count,
                round(float(total_latency_ms), 2),
                input_tokens,
                output_tokens,
                estimated_cost_usd,
                1 if evidence_guard_passed else 0,
                utc_now_iso(),
            ),
        )
    return trace_id


def get_recent_traces(limit: int = 30, db_path: Path | str | None = None) -> list[dict[str, Any]]:
    with db_session(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM execution_traces ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "trace_id": r["trace_id"],
            "session_id": r["session_id"],
            "order_id": r["order_id"],
            "user_message": r["user_message"],
            "engine": r["engine"],
            "retrieval_mode": r["retrieval_mode"],
            "status": r["status"],
            "steps": json.loads(r["steps_json"] or "[]"),
            "retrieved_chunks": json.loads(r["retrieved_chunks_json"] or "[]"),
            "tool_calls": json.loads(r["tool_calls_json"] or "[]"),
            "retries_count": r["retries_count"],
            "total_latency_ms": r["total_latency_ms"],
            "input_tokens": r["input_tokens"],
            "output_tokens": r["output_tokens"],
            "estimated_cost_usd": r["estimated_cost_usd"],
            "evidence_guard_passed": bool(r["evidence_guard_passed"]),
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def get_telemetry_summary(db_path: Path | str | None = None) -> dict[str, Any]:
    with db_session(db_path) as conn:
        rows = conn.execute(
            "SELECT total_latency_ms, input_tokens, output_tokens, estimated_cost_usd, retries_count, evidence_guard_passed FROM execution_traces"
        ).fetchall()
    latencies = [float(r["total_latency_ms"]) for r in rows]
    total_in = sum(int(r["input_tokens"]) for r in rows)
    total_out = sum(int(r["output_tokens"]) for r in rows)
    total_cost = sum((Decimal(str(r["estimated_cost_usd"] or "0")) for r in rows), Decimal("0"))
    guard_pass = sum(int(r["evidence_guard_passed"]) for r in rows)
    return {
        "total_runs": len(rows),
        "p50_latency_ms": percentile(latencies, 50),
        "p95_latency_ms": percentile(latencies, 95),
        "avg_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
        "total_input_tokens": total_in,
        "total_output_tokens": total_out,
        "total_cost_usd": f"{total_cost:.6f}",
        "avg_cost_per_ticket_usd": f"{(total_cost / len(rows)):.6f}" if rows else "0.000000",
        "total_retries": sum(int(r["retries_count"]) for r in rows),
        "evidence_guard_pass_rate_pct": round((guard_pass / len(rows)) * 100.0, 1) if rows else 100.0,
    }
