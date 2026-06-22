"""
Durable idempotency store for inbound Meta webhooks.

Meta may deliver the same webhook event multiple times during retries.
We deduplicate by message ``mid`` via a SQLite-backed store so the gateway
survives restarts without re-processing messages.

Also tracks per-conversation 24-hour customer-service windows required by
some Meta messaging products.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class MetaDedupStore:
    """SQLite-backed deduplication and conversation-window store."""

    def __init__(self, db_path: str):
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(
            str(self._db_path),
            check_same_thread=False,
        )
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._ensure_tables()

    def _ensure_tables(self) -> None:
        """Create required tables if they don't exist."""
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS meta_processed_messages (
                    idempotency_key TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL DEFAULT '',
                    page_id TEXT NOT NULL DEFAULT '',
                    channel TEXT NOT NULL DEFAULT '',
                    mid TEXT NOT NULL DEFAULT '',
                    first_seen_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS meta_conversation_windows (
                    chat_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    page_id TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    sender_id TEXT NOT NULL,
                    last_customer_message_at TEXT NOT NULL
                )
                """
            )
            self._conn.commit()

    def is_duplicate(self, idempotency_key: str) -> bool:
        """Return True if the idempotency key has been processed before."""
        cur = self._conn.execute(
            "SELECT 1 FROM meta_processed_messages WHERE idempotency_key = ?",
            (idempotency_key,),
        )
        return cur.fetchone() is not None

    def mark_processed(
        self,
        idempotency_key: str,
        tenant_id: str = "",
        page_id: str = "",
        channel: str = "",
        mid: str = "",
    ) -> None:
        """Record a processed message idempotency key."""
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO meta_processed_messages
                (idempotency_key, tenant_id, page_id, channel, mid, first_seen_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (idempotency_key, tenant_id, page_id, channel, mid, now),
            )
            self._conn.commit()

    def check_and_mark(self, idempotency_key: str, **metadata) -> bool:
        """Atomically check and record a processed key.

        Returns True if the message is new (not a duplicate), False if it has
        already been processed.
        """
        tenant_id = metadata.get("tenant_id", "")
        page_id = metadata.get("page_id", "")
        channel = metadata.get("channel", "")
        mid = metadata.get("mid", "")

        with self._lock:
            cur = self._conn.execute(
                "SELECT 1 FROM meta_processed_messages WHERE idempotency_key = ?",
                (idempotency_key,),
            )
            if cur.fetchone() is not None:
                return False

            now = datetime.now(timezone.utc).isoformat()
            self._conn.execute(
                """
                INSERT INTO meta_processed_messages
                (idempotency_key, tenant_id, page_id, channel, mid, first_seen_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (idempotency_key, tenant_id, page_id, channel, mid, now),
            )
            self._conn.commit()
            return True

    def cleanup_old(self, days: int = 30) -> int:
        """Remove entries older than ``days`` days. Returns count deleted."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        cutoff_iso = cutoff.isoformat()
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM meta_processed_messages WHERE first_seen_at < ?",
                (cutoff_iso,),
            )
            self._conn.commit()
            return cur.rowcount

    def close(self) -> None:
        """Close the database connection."""
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                logger.exception("meta: error closing dedup database")

    # ------------------------------------------------------------------
    # Conversation 24-hour window tracking
    # ------------------------------------------------------------------

    def update_last_customer_message(
        self,
        chat_id: str,
        tenant_id: str,
        page_id: str,
        channel: str,
        sender_id: str,
        timestamp: str,
    ) -> None:
        """Record the timestamp of the latest inbound customer message."""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO meta_conversation_windows
                (chat_id, tenant_id, page_id, channel, sender_id, last_customer_message_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET
                    tenant_id = excluded.tenant_id,
                    page_id = excluded.page_id,
                    channel = excluded.channel,
                    sender_id = excluded.sender_id,
                    last_customer_message_at = excluded.last_customer_message_at
                """,
                (chat_id, tenant_id, page_id, channel, sender_id, timestamp),
            )
            self._conn.commit()

    def get_last_customer_message(self, chat_id: str) -> Optional[str]:
        """Return the ISO timestamp of the last customer message, or None."""
        cur = self._conn.execute(
            "SELECT last_customer_message_at FROM meta_conversation_windows WHERE chat_id = ?",
            (chat_id,),
        )
        row = cur.fetchone()
        return row[0] if row else None

    def is_within_24h_window(self, chat_id: str) -> bool:
        """Return True if the last customer message was within 24 hours."""
        last = self.get_last_customer_message(chat_id)
        if not last:
            return False
        try:
            # Parse ISO timestamp; strip trailing 'Z' if present for fromisoformat
            last_dt = datetime.fromisoformat(last.replace("Z", "+00:00"))
        except ValueError:
            logger.warning("meta: cannot parse conversation window timestamp %r", last)
            return False
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - last_dt < timedelta(hours=24)
