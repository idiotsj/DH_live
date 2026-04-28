from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import Callable, Deque, Dict, List, Optional

try:
    from .runtime_state import record_runtime_error, record_runtime_event
except ImportError:
    from runtime_state import record_runtime_error, record_runtime_event

DEFAULT_HISTORY_MESSAGES = 12
DEFAULT_SESSION_LIST_LIMIT = 20
DEFAULT_SESSION_DETAIL_LIMIT = 80
DEFAULT_TITLE_VISIBLE_LENGTH = 24
PERSONA_LABELS = {
    "default": "通用助教",
    "math": "数学老师",
    "english": "英语老师",
    "coding": "编程导师",
}


def _read_positive_int(env_name: str, default: int) -> int:
    raw_value = os.getenv(env_name, "").strip()
    if not raw_value:
        return default
    try:
        value = int(raw_value)
    except ValueError:
        return default
    return value if value > 0 else default


def _read_db_path() -> str:
    return os.getenv("DB_PATH", "").strip()


def _now() -> float:
    return time.time()


def _format_clock(timestamp: Optional[float] = None) -> str:
    return time.strftime("%m-%d %H:%M", time.localtime(timestamp or _now()))


def _default_title(persona: str, timestamp: Optional[float] = None) -> str:
    label = PERSONA_LABELS.get(persona, persona or "助教")
    return f"{label} · {_format_clock(timestamp)}"


def _build_user_title(content: str) -> str:
    normalized = " ".join(str(content or "").split())
    if not normalized:
        return "未命名会话"
    if len(normalized) <= DEFAULT_TITLE_VISIBLE_LENGTH:
        return normalized
    return f"{normalized[:DEFAULT_TITLE_VISIBLE_LENGTH]}..."


DEFAULT_SESSION_TTL_SECONDS = _read_positive_int("DEMO_SESSION_TTL_SECONDS", 2 * 60 * 60)
DEFAULT_MAX_SESSIONS = _read_positive_int("DEMO_SESSION_MAX_COUNT", 200)


@dataclass
class ConversationSession:
    session_id: str
    persona: str = "default"
    title: str = ""
    messages: Deque[dict] = field(
        default_factory=lambda: deque(maxlen=DEFAULT_HISTORY_MESSAGES)
    )
    created_at: float = field(default_factory=_now)
    updated_at: float = field(default_factory=_now)
    on_change: Optional[Callable[["ConversationSession", str, dict], None]] = field(
        default=None,
        repr=False,
        compare=False,
    )

    def __post_init__(self) -> None:
        if not self.title:
            self.title = _default_title(self.persona, self.created_at)

    def _notify(self, action: str, payload: Optional[dict] = None) -> None:
        if self.on_change is not None:
            self.on_change(self, action, payload or {})

    def _has_user_messages(self) -> bool:
        return any(msg.get("role") == "user" for msg in self.messages)

    def set_persona(self, persona: str) -> None:
        if not persona:
            return
        self.persona = persona
        self.updated_at = _now()
        if not self._has_user_messages():
            self.title = _default_title(self.persona, self.updated_at)
        self._notify("session", {"reason": "persona"})

    def add_message(
        self,
        role: str,
        content: str,
        *,
        sources: Optional[list] = None,
        created_at: Optional[float] = None,
    ) -> None:
        if not content:
            return
        message_time = created_at if created_at is not None else _now()
        is_first_user_message = role == "user" and not self._has_user_messages()
        message = {
            "role": role,
            "content": content,
            "sources": sources or [],
            "created_at": message_time,
        }
        self.messages.append(message)
        self.updated_at = message_time
        if is_first_user_message:
            self.title = _build_user_title(content)
        self._notify(
            "message",
            {
                "role": role,
                "content": content,
                "sources": sources or [],
                "created_at": message_time,
            },
        )

    def replace_messages(self, messages: List[dict]) -> None:
        self.messages = deque(messages, maxlen=DEFAULT_HISTORY_MESSAGES)
        if messages:
            self.updated_at = float(messages[-1].get("created_at", self.updated_at))

    def reset(self) -> None:
        self.messages.clear()
        self.updated_at = _now()
        self.title = _default_title(self.persona, self.updated_at)
        self._notify("reset", {})

    def last_user_message(self, exclude_current: bool = False) -> Optional[str]:
        user_messages = [msg["content"] for msg in self.messages if msg["role"] == "user"]
        if exclude_current and user_messages:
            user_messages = user_messages[:-1]
        if not user_messages:
            return None
        return user_messages[-1]

    def build_messages(
        self, system_prompt: str, knowledge_context: str = ""
    ) -> List[dict]:
        content = system_prompt
        if knowledge_context:
            content = (
                f"{system_prompt}\n\n"
                "【以下是教材或知识库中的相关内容，请优先基于这些内容回答，并尽量点出来源】\n"
                f"{knowledge_context}\n"
                "【知识库内容结束】"
            )
        history = [
            {"role": msg["role"], "content": msg["content"]}
            for msg in list(self.messages)
        ]
        return [{"role": "system", "content": content}, *history]

    def summary(self) -> dict:
        return {
            "session_id": self.session_id,
            "title": self.title,
            "persona": self.persona,
            "message_count": len(self.messages),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class SQLiteSessionStore:
    def __init__(self, db_path: str) -> None:
        self.db_path = str(Path(db_path).expanduser().resolve())
        self.ready = False
        self.error = ""
        self._lock = Lock()
        try:
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
            self._initialize()
            self.ready = True
        except Exception as exc:
            self.error = str(exc)
            record_runtime_error(
                "session.persistence.init_failed",
                "SQLite 会话持久化初始化失败",
                db_path=self.db_path,
                error=str(exc),
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _connection(self):
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    persona TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    sources_json TEXT,
                    created_at REAL NOT NULL,
                    FOREIGN KEY(session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_sessions_updated_at
                    ON sessions(updated_at DESC);

                CREATE INDEX IF NOT EXISTS idx_messages_session_id
                    ON messages(session_id, id);
                """
            )

    def upsert_session(self, session: ConversationSession) -> None:
        with self._lock:
            with self._connection() as connection:
                connection.execute(
                    """
                    INSERT INTO sessions (session_id, title, persona, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(session_id) DO UPDATE SET
                        title = excluded.title,
                        persona = excluded.persona,
                        updated_at = excluded.updated_at
                    """,
                    (
                        session.session_id,
                        session.title,
                        session.persona,
                        session.created_at,
                        session.updated_at,
                    ),
                )

    def append_message(
        self,
        session_id: str,
        role: str,
        content: str,
        sources: Optional[list],
        created_at: float,
    ) -> None:
        with self._lock:
            with self._connection() as connection:
                connection.execute(
                    """
                    INSERT INTO messages (session_id, role, content, sources_json, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        session_id,
                        role,
                        content,
                        json.dumps(sources or [], ensure_ascii=False),
                        created_at,
                    ),
                )
                connection.execute(
                    """
                    UPDATE sessions
                    SET updated_at = ?
                    WHERE session_id = ?
                    """,
                    (created_at, session_id),
                )

    def reset_session(self, session: ConversationSession) -> None:
        with self._lock:
            with self._connection() as connection:
                connection.execute(
                    "DELETE FROM messages WHERE session_id = ?",
                    (session.session_id,),
                )
                connection.execute(
                    """
                    INSERT INTO sessions (session_id, title, persona, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(session_id) DO UPDATE SET
                        title = excluded.title,
                        persona = excluded.persona,
                        updated_at = excluded.updated_at
                    """,
                    (
                        session.session_id,
                        session.title,
                        session.persona,
                        session.created_at,
                        session.updated_at,
                    ),
                )

    def delete_session(self, session_id: str) -> None:
        with self._lock:
            with self._connection() as connection:
                connection.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))

    def count_sessions(self) -> int:
        with self._lock:
            with self._connection() as connection:
                row = connection.execute("SELECT COUNT(*) AS total FROM sessions").fetchone()
        return int(row["total"]) if row else 0

    def list_sessions(self, limit: int = DEFAULT_SESSION_LIST_LIMIT) -> List[dict]:
        with self._lock:
            with self._connection() as connection:
                rows = connection.execute(
                    """
                    SELECT
                        s.session_id,
                        s.title,
                        s.persona,
                        s.created_at,
                        s.updated_at,
                        COUNT(m.id) AS message_count
                    FROM sessions AS s
                    LEFT JOIN messages AS m
                        ON m.session_id = s.session_id
                    GROUP BY s.session_id
                    ORDER BY s.updated_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [
            {
                "session_id": row["session_id"],
                "title": row["title"],
                "persona": row["persona"],
                "message_count": int(row["message_count"] or 0),
                "created_at": float(row["created_at"]),
                "updated_at": float(row["updated_at"]),
            }
            for row in rows
        ]

    def get_session_detail(
        self,
        session_id: str,
        message_limit: int = DEFAULT_SESSION_DETAIL_LIMIT,
    ) -> Optional[dict]:
        with self._lock:
            with self._connection() as connection:
                session_row = connection.execute(
                    """
                    SELECT session_id, title, persona, created_at, updated_at
                    FROM sessions
                    WHERE session_id = ?
                    """,
                    (session_id,),
                ).fetchone()
                if session_row is None:
                    return None

                message_rows = connection.execute(
                    """
                    SELECT role, content, sources_json, created_at
                    FROM messages
                    WHERE session_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (session_id, message_limit),
                ).fetchall()

        messages = []
        for row in reversed(message_rows):
            try:
                sources = json.loads(row["sources_json"] or "[]")
            except Exception:
                sources = []
            messages.append(
                {
                    "role": row["role"],
                    "content": row["content"],
                    "sources": sources,
                    "created_at": float(row["created_at"]),
                }
            )

        return {
            "session_id": session_row["session_id"],
            "title": session_row["title"],
            "persona": session_row["persona"],
            "created_at": float(session_row["created_at"]),
            "updated_at": float(session_row["updated_at"]),
            "messages": messages,
            "message_count": len(messages),
        }


class SessionRegistry:
    def __init__(
        self,
        max_sessions: int = DEFAULT_MAX_SESSIONS,
        session_ttl_seconds: int = DEFAULT_SESSION_TTL_SECONDS,
        db_path: Optional[str] = None,
    ) -> None:
        self._sessions: Dict[str, ConversationSession] = {}
        self._lock = Lock()
        self.max_sessions = max_sessions
        self.session_ttl_seconds = session_ttl_seconds
        configured_db_path = (db_path if db_path is not None else _read_db_path()).strip()
        self.store = SQLiteSessionStore(configured_db_path) if configured_db_path else None

    def _build_session(
        self,
        *,
        session_id: str,
        persona: str,
        title: str,
        created_at: float,
        updated_at: float,
        messages: Optional[List[dict]] = None,
    ) -> ConversationSession:
        session = ConversationSession(
            session_id=session_id,
            persona=persona,
            title=title,
            created_at=created_at,
            updated_at=updated_at,
        )
        session.replace_messages(messages or [])
        session.on_change = self._handle_session_change
        return session

    def _is_expired(self, session: ConversationSession, now: Optional[float] = None) -> bool:
        if self.session_ttl_seconds <= 0:
            return False
        current_time = _now() if now is None else now
        return (current_time - session.updated_at) > self.session_ttl_seconds

    def _prune_locked(self) -> None:
        now = _now()
        expired_ids = [
            session_id
            for session_id, session in self._sessions.items()
            if self._is_expired(session, now=now)
        ]
        for session_id in expired_ids:
            self._sessions.pop(session_id, None)

        while len(self._sessions) > self.max_sessions:
            oldest_session_id = min(
                self._sessions,
                key=lambda current_session_id: self._sessions[current_session_id].updated_at,
            )
            self._sessions.pop(oldest_session_id, None)

    def _handle_session_change(
        self,
        session: ConversationSession,
        action: str,
        payload: dict,
    ) -> None:
        if self.store is None or not self.store.ready:
            return
        try:
            self.store.upsert_session(session)
            if action == "message":
                self.store.append_message(
                    session_id=session.session_id,
                    role=payload["role"],
                    content=payload["content"],
                    sources=payload.get("sources", []),
                    created_at=float(payload.get("created_at", session.updated_at)),
                )
            elif action == "reset":
                self.store.reset_session(session)
        except Exception as exc:
            record_runtime_error(
                "session.persistence.write_failed",
                "会话写入 SQLite 失败",
                session_id=session.session_id,
                action=action,
                error=str(exc),
            )

    def _load_persisted_session_locked(self, session_id: str) -> Optional[ConversationSession]:
        if self.store is None or not self.store.ready:
            return None
        detail = self.store.get_session_detail(session_id)
        if detail is None:
            return None
        session = self._build_session(
            session_id=detail["session_id"],
            persona=detail["persona"],
            title=detail["title"],
            created_at=detail["created_at"],
            updated_at=detail["updated_at"],
            messages=detail["messages"],
        )
        self._sessions[session_id] = session
        self._prune_locked()
        record_runtime_event(
            "session.restored",
            "已从 SQLite 恢复会话",
            session_id=session_id,
            message_count=len(detail["messages"]),
        )
        return session

    def create_session(self, persona: str = "default") -> ConversationSession:
        with self._lock:
            self._prune_locked()
            session_id = uuid.uuid4().hex[:8]
            session = ConversationSession(
                session_id=session_id,
                persona=persona,
                on_change=self._handle_session_change,
            )
            self._sessions[session_id] = session
            self._prune_locked()
            self._handle_session_change(session, "session", {"reason": "create"})
            return session

    def get_session(self, session_id: Optional[str]) -> Optional[ConversationSession]:
        if not session_id:
            return None
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return self._load_persisted_session_locked(session_id)
            if self._is_expired(session):
                self._sessions.pop(session_id, None)
                return None
            return session

    def get_or_create_session(
        self, session_id: Optional[str], persona: str = "default"
    ) -> ConversationSession:
        session = self.get_session(session_id)
        if session is None:
            session = self.create_session(persona=persona)
        else:
            session.set_persona(persona)
        return session

    def reset_session(self, session_id: str) -> Optional[ConversationSession]:
        session = self.get_session(session_id)
        if session is None:
            return None
        session.reset()
        record_runtime_event("session.reset", "会话记忆已清空", session_id=session_id)
        return session

    def delete_session(self, session_id: str) -> bool:
        removed = False
        with self._lock:
            if session_id in self._sessions:
                self._sessions.pop(session_id, None)
                removed = True
            if self.store is not None and self.store.ready:
                detail = self.store.get_session_detail(session_id)
                if detail is not None:
                    self.store.delete_session(session_id)
                    removed = True
        if removed:
            record_runtime_event("session.deleted", "会话已删除", session_id=session_id)
        return removed

    def list_sessions(self, limit: int = DEFAULT_SESSION_LIST_LIMIT) -> List[dict]:
        if self.store is not None and self.store.ready:
            return self.store.list_sessions(limit=limit)
        with self._lock:
            self._prune_locked()
            sessions = sorted(
                (session.summary() for session in self._sessions.values()),
                key=lambda item: item["updated_at"],
                reverse=True,
            )
        return sessions[:limit]

    def count_sessions(self) -> int:
        if self.store is not None and self.store.ready:
            return self.store.count_sessions()
        with self._lock:
            self._prune_locked()
            return len(self._sessions)

    def get_session_detail(
        self,
        session_id: str,
        message_limit: int = DEFAULT_SESSION_DETAIL_LIMIT,
    ) -> Optional[dict]:
        if self.store is not None and self.store.ready:
            detail = self.store.get_session_detail(session_id, message_limit=message_limit)
            if detail is None:
                return None
            with self._lock:
                self._sessions[session_id] = self._build_session(
                    session_id=detail["session_id"],
                    persona=detail["persona"],
                    title=detail["title"],
                    created_at=detail["created_at"],
                    updated_at=detail["updated_at"],
                    messages=detail["messages"],
                )
                self._prune_locked()
            return detail

        session = self.get_session(session_id)
        if session is None:
            return None
        messages = list(session.messages)[-message_limit:]
        return {
            "session_id": session.session_id,
            "title": session.title,
            "persona": session.persona,
            "created_at": session.created_at,
            "updated_at": session.updated_at,
            "messages": messages,
            "message_count": len(messages),
        }

    def get_persistence_status(self) -> dict:
        if self.store is None:
            return {
                "mode": "memory",
                "db_path": "",
                "ready": True,
                "error": "",
            }
        return {
            "mode": "sqlite" if self.store.ready else "memory",
            "db_path": self.store.db_path,
            "ready": self.store.ready,
            "error": self.store.error,
        }
