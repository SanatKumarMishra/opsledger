"""SQLite-persisted multi-turn conversation memory & state management."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from database.db import db_session, utc_now_iso


class ConversationMemory:
    """Stores multi-turn chat history and structured slot state per session_id."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = db_path

    def ensure_session(self, session_id: str | None = None, title: str = "New Support Ticket") -> str:
        sid = (session_id or f"sess-{uuid.uuid4().hex[:10]}").strip()
        now = utc_now_iso()
        with db_session(self.db_path) as conn:
            row = conn.execute("SELECT session_id FROM conversations WHERE session_id = ?", (sid,)).fetchone()
            if row is None:
                conn.execute(
                    """
                    INSERT INTO conversations (session_id, title, active_order_id, state_json, created_at, updated_at)
                    VALUES (?, ?, NULL, '{}', ?, ?)
                    """,
                    (sid, title[:80], now, now),
                )
        return sid

    def get_state(self, session_id: str) -> dict[str, Any]:
        with db_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT active_order_id, state_json FROM conversations WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        if row is None:
            return {}
        state = json.loads(row["state_json"] or "{}")
        if row["active_order_id"] and not state.get("active_order_id"):
            state["active_order_id"] = row["active_order_id"]
        return state

    def update_state(self, session_id: str, updates: dict[str, Any], title: str | None = None) -> dict[str, Any]:
        current = self.get_state(session_id)
        current.update(updates)
        now = utc_now_iso()
        active_oid = current.get("active_order_id")
        with db_session(self.db_path) as conn:
            if title:
                conn.execute(
                    """
                    UPDATE conversations
                    SET active_order_id = ?, state_json = ?, title = ?, updated_at = ?
                    WHERE session_id = ?
                    """,
                    (active_oid, json.dumps(current, default=str), title[:80], now, session_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE conversations
                    SET active_order_id = ?, state_json = ?, updated_at = ?
                    WHERE session_id = ?
                    """,
                    (active_oid, json.dumps(current, default=str), now, session_id),
                )
        return current

    def add_message(self, session_id: str, role: str, content: str, metadata: dict[str, Any] | None = None) -> None:
        now = utc_now_iso()
        with db_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO messages (session_id, role, content, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (session_id, role, content, json.dumps(metadata or {}, default=str), now),
            )
            conn.execute("UPDATE conversations SET updated_at = ? WHERE session_id = ?", (now, session_id))

    def get_messages(self, session_id: str, limit: int = 30) -> list[dict[str, Any]]:
        with db_session(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT message_id, role, content, metadata_json, created_at
                FROM messages
                WHERE session_id = ?
                ORDER BY message_id ASC
                LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
        return [
            {
                "message_id": r["message_id"],
                "role": r["role"],
                "content": r["content"],
                "metadata": json.loads(r["metadata_json"] or "{}"),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def get_conversation_summary(self, session_id: str) -> dict[str, Any] | None:
        with db_session(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT session_id, title, active_order_id, updated_at,
                       (SELECT COUNT(*) FROM messages m WHERE m.session_id = c.session_id) AS message_count
                FROM conversations c
                WHERE session_id = ?
                """,
                (session_id,),
            ).fetchone()
        return dict(row) if row is not None else None

    def list_conversations(self, limit: int = 20) -> list[dict[str, Any]]:
        with db_session(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT session_id, title, active_order_id, updated_at,
                       (SELECT COUNT(*) FROM messages m WHERE m.session_id = c.session_id) AS message_count
                FROM conversations c
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
