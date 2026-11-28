"""PostgreSQL-backed, user-scoped conversation memory."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from threading import Lock

from database import get_database_connection


MIGRATION_PATHS = (
    Path(__file__).resolve().parents[1] / "migrations" / "014_assistant_conversations.sql",
    Path(__file__).resolve().parents[1] / "migrations" / "015_assistant_spatial_analysis.sql",
)
_schema_ready = False
_schema_lock = Lock()


class ConversationNotFoundError(ValueError):
    pass


def ensure_assistant_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if _schema_ready:
            return
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                for migration_path in MIGRATION_PATHS:
                    cursor.execute(migration_path.read_text(encoding="utf-8"))
        _schema_ready = True


def get_or_create_conversation(
    conversation_id: str | None,
    user_id: str,
    context: dict,
) -> str:
    ensure_assistant_schema()
    try:
        identifier = uuid.UUID(conversation_id) if conversation_id else uuid.uuid4()
    except (TypeError, ValueError) as error:
        raise ConversationNotFoundError("Conversation identifier is invalid") from error
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT user_id FROM assistant_conversations WHERE conversation_id=%s",
                (identifier,),
            )
            row = cursor.fetchone()
            if row and row[0] != user_id:
                raise ConversationNotFoundError("Conversation was not found")
            if row:
                cursor.execute(
                    """
                    UPDATE assistant_conversations
                    SET context=context || %s::jsonb, updated_at=NOW()
                    WHERE conversation_id=%s
                    """,
                    (json.dumps(context), identifier),
                )
            else:
                cursor.execute(
                    """
                    INSERT INTO assistant_conversations (conversation_id, user_id, context)
                    VALUES (%s, %s, %s::jsonb)
                    """,
                    (identifier, user_id, json.dumps(context)),
                )
    return str(identifier)


def load_conversation_history(
    conversation_id: str,
    user_id: str,
    limit: int,
) -> list[dict]:
    ensure_assistant_schema()
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT message.role, message.content
                FROM assistant_messages AS message
                JOIN assistant_conversations AS conversation USING (conversation_id)
                WHERE message.conversation_id=%s AND conversation.user_id=%s
                ORDER BY message.message_id DESC
                LIMIT %s
                """,
                (conversation_id, user_id, limit),
            )
            rows = list(reversed(cursor.fetchall()))
    return [
        {"role": role, "content": [{"text": content}]}
        for role, content in rows
    ]


def load_conversation_context(conversation_id: str, user_id: str) -> dict:
    ensure_assistant_schema()
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT context
                FROM assistant_conversations
                WHERE conversation_id=%s AND user_id=%s
                """,
                (conversation_id, user_id),
            )
            row = cursor.fetchone()
    if not row:
        raise ConversationNotFoundError("Conversation was not found")
    return dict(row[0] or {})


def append_conversation_message(
    conversation_id: str,
    role: str,
    content: str,
    *,
    tool_calls: list[dict] | None = None,
    metadata: dict | None = None,
) -> int:
    if role not in {"user", "assistant"}:
        raise ValueError("Unsupported conversation role")
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO assistant_messages (
                    conversation_id, role, content, tool_calls, metadata
                ) VALUES (%s, %s, %s, %s::jsonb, %s::jsonb)
                RETURNING message_id
                """,
                (
                    conversation_id,
                    role,
                    content,
                    json.dumps(tool_calls or []),
                    json.dumps(metadata or {}),
                ),
            )
            return int(cursor.fetchone()[0])
