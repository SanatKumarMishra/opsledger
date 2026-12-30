"""SQLite connection management, schema initialization, and atomic helpers."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Iterator

from config import settings

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def to_cents(amount: Decimal | str | int | float) -> int:
    dec = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return int(dec * 100)


def from_cents(cents: int) -> Decimal:
    return (Decimal(int(cents)) / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def fmt_usd(cents: int) -> str:
    return f"${from_cents(cents):.2f}"


def get_connection(db_path: Path | str | None = None) -> sqlite3.Connection:
    target = Path(db_path) if db_path else settings.database_path
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


@contextmanager
def db_session(db_path: Path | str | None = None) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def immediate_transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run an atomic SQLite BEGIN IMMEDIATE transaction for safe writes."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def init_schema(db_path: Path | str | None = None) -> None:
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    with db_session(db_path) as conn:
        conn.executescript(schema_sql)


def get_chaos_mode(db_path: Path | str | None = None) -> bool:
    with db_session(db_path) as conn:
        row = conn.execute(
            "SELECT value FROM app_config WHERE key = 'chaos_mode'"
        ).fetchone()
    if row is None:
        return settings.default_chaos_mode
    return row["value"].lower() in ("1", "true", "yes")


def set_chaos_mode(enabled: bool, db_path: Path | str | None = None) -> bool:
    now = utc_now_iso()
    with db_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO app_config (key, value, updated_at)
            VALUES ('chaos_mode', ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            ("true" if enabled else "false", now),
        )
        conn.execute(
            """
            INSERT INTO audit_logs (event_type, actor, details_json, created_at)
            VALUES ('CHAOS_MODE_TOGGLED', 'operator', ?, ?)
            """,
            (json.dumps({"chaos_mode": enabled}), now),
        )
    return enabled


def log_audit(
    conn: sqlite3.Connection,
    event_type: str,
    actor: str,
    details: dict[str, Any],
    session_id: str | None = None,
    order_id: str | None = None,
    idempotency_key: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_logs (event_type, actor, session_id, order_id, idempotency_key, details_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_type,
            actor,
            session_id,
            order_id,
            idempotency_key,
            json.dumps(details, default=str),
            utc_now_iso(),
        ),
    )


def log_security_event(
    conn: sqlite3.Connection,
    source: str,
    severity: str,
    event_type: str,
    matched_patterns: list[str],
    raw_excerpt: str,
    action_taken: str,
    session_id: str | None = None,
    order_id: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO security_events (
            session_id, order_id, source, severity, event_type,
            matched_patterns_json, raw_excerpt, action_taken, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            session_id,
            order_id,
            source,
            severity,
            event_type,
            json.dumps(matched_patterns),
            raw_excerpt[:500],
            action_taken,
            utc_now_iso(),
        ),
    )


def create_escalation(
    conn: sqlite3.Connection,
    escalation_id: str,
    queue: str,
    reason: str,
    severity: str = "HIGH",
    session_id: str | None = None,
    order_id: str | None = None,
    compensation_summary: str = "",
) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO escalations (
            escalation_id, session_id, order_id, queue, reason,
            severity, status, compensation_summary, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, 'OPEN', ?, ?)
        """,
        (
            escalation_id,
            session_id,
            order_id,
            queue,
            reason,
            severity,
            compensation_summary,
            utc_now_iso(),
        ),
    )
