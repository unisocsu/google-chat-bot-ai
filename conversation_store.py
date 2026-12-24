"""Persistent per-sender conversation history stored in Render PostgreSQL."""
import hashlib
import logging
import os

import psycopg
from psycopg.rows import dict_row

logger = logging.getLogger(__name__)
MAX_HISTORY_MESSAGES = max(2, int(os.environ.get("MAX_HISTORY_MESSAGES", "40")))


def _conversation_id(space_name, sender_id):
    raw = "{}:{}".format(space_name or "default-space", sender_id or "default-user")
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _connect():
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        return None
    return psycopg.connect(database_url, connect_timeout=8, row_factory=dict_row)


def _ensure_schema(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS chat_conversation_messages (
            id BIGSERIAL PRIMARY KEY,
            conversation_id TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
            content TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS chat_conversation_messages_lookup
        ON chat_conversation_messages (conversation_id, id DESC)
    """)


def get_history(space_name, sender_id):
    """Return recent turns in chronological order, or [] until DATABASE_URL is configured."""
    conn = _connect()
    if conn is None:
        logger.warning("Conversation memory disabled: DATABASE_URL is not configured")
        return []
    try:
        with conn:
            _ensure_schema(conn)
            rows = conn.execute(
                """SELECT role, content FROM chat_conversation_messages
                   WHERE conversation_id = %s ORDER BY id DESC LIMIT %s""",
                (_conversation_id(space_name, sender_id), MAX_HISTORY_MESSAGES),
            ).fetchall()
            return list(reversed(rows))
    finally:
        conn.close()


def save_exchange(space_name, sender_id, user_text, assistant_text):
    """Save one completed user/assistant turn in a single transaction."""
    conn = _connect()
    if conn is None:
        logger.warning("Conversation exchange not persisted: DATABASE_URL is not configured")
        return False
    try:
        with conn:
            _ensure_schema(conn)
            conversation_id = _conversation_id(space_name, sender_id)
            conn.execute(
                """INSERT INTO chat_conversation_messages (conversation_id, role, content)
                   VALUES (%s, 'user', %s), (%s, 'assistant', %s)""",
                (conversation_id, user_text, conversation_id, assistant_text),
            )
            conn.execute(
                """DELETE FROM chat_conversation_messages
                   WHERE conversation_id = %s AND id NOT IN (
                       SELECT id FROM chat_conversation_messages
                       WHERE conversation_id = %s ORDER BY id DESC LIMIT %s
                   )""",
                (conversation_id, conversation_id, MAX_HISTORY_MESSAGES),
            )
        return True
    finally:
        conn.close()
