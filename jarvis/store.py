"""Local SQLite store: long-term memory notes, reminders, audit log.

One file (default ~/.jarvis/jarvis.db, override with JARVIS_DB or --db).
Everything is local; nothing is sent anywhere. Audit entries record what
JARVIS did and, where feasible, undo information (e.g. file moves).
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    due_at TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    undo_json TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""


def default_db_path() -> Path:
    env = os.environ.get("JARVIS_DB")
    return Path(env).expanduser() if env else Path.home() / ".jarvis" / "jarvis.db"


def _now() -> datetime:
    return datetime.now().astimezone()


class Store:
    def __init__(self, db_path: str | Path | None = None):
        self.path = Path(db_path).expanduser() if db_path else default_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- memory ---------------------------------------------------------
    def remember(self, text: str, tags: str = "") -> int:
        if not text.strip():
            raise ValueError("Nothing to remember: text is empty")
        cur = self.conn.execute(
            "INSERT INTO memories(text, tags, created_at) VALUES (?,?,?)",
            (text.strip(), tags.strip(), _now().isoformat(timespec="seconds")))
        self.conn.commit()
        self.audit("remember", text.strip()[:200])
        return int(cur.lastrowid)

    def recall(self, query: str = "", limit: int = 20) -> list[dict[str, Any]]:
        if query.strip():
            like = f"%{query.strip()}%"
            rows = self.conn.execute(
                "SELECT * FROM memories WHERE text LIKE ? OR tags LIKE ? "
                "ORDER BY id DESC LIMIT ?", (like, like, limit))
        else:
            rows = self.conn.execute(
                "SELECT * FROM memories ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    def forget(self, memory_id: int) -> bool:
        cur = self.conn.execute("DELETE FROM memories WHERE id=?", (memory_id,))
        self.conn.commit()
        if cur.rowcount:
            self.audit("forget", f"memory id={memory_id}")
        return bool(cur.rowcount)

    # -- reminders --------------------------------------------------------
    def add_reminder(self, text: str, due_at: datetime) -> int:
        if not text.strip():
            raise ValueError("Reminder text is empty")
        cur = self.conn.execute(
            "INSERT INTO reminders(text, due_at, created_at) VALUES (?,?,?)",
            (text.strip(), due_at.isoformat(timespec="seconds"),
             _now().isoformat(timespec="seconds")))
        self.conn.commit()
        self.audit("reminder_add", f"{text.strip()} @ {due_at.isoformat()}")
        return int(cur.lastrowid)

    def list_reminders(self, include_done: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM reminders"
        if not include_done:
            sql += " WHERE done=0"
        sql += " ORDER BY due_at"
        return [dict(r) for r in self.conn.execute(sql)]

    def due_reminders(self, now: datetime | None = None) -> list[dict[str, Any]]:
        moment = (now or _now()).isoformat(timespec="seconds")
        rows = self.conn.execute(
            "SELECT * FROM reminders WHERE done=0 AND due_at<=? ORDER BY due_at",
            (moment,))
        return [dict(r) for r in rows]

    def complete_reminder(self, reminder_id: int) -> bool:
        cur = self.conn.execute(
            "UPDATE reminders SET done=1 WHERE id=? AND done=0", (reminder_id,))
        self.conn.commit()
        return bool(cur.rowcount)

    # -- audit ------------------------------------------------------------
    # -- chat history ---------------------------------------------------
    def add_chat(self, role: str, text: str) -> int:
        cur = self.conn.execute(
            "INSERT INTO chat_messages(role, text, created_at) "
            "VALUES (?,?,?)",
            (role, text, _now().isoformat(timespec="seconds")))
        self.conn.commit()
        return int(cur.lastrowid)

    def chat_history(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM (SELECT * FROM chat_messages "
            "ORDER BY id DESC LIMIT ?) ORDER BY id ASC", (limit,))
        return [dict(r) for r in rows]

    def clear_chat(self) -> int:
        cur = self.conn.execute("DELETE FROM chat_messages")
        self.conn.commit()
        return int(cur.rowcount)

    def audit(self, action: str, detail: str = "",
              undo: dict[str, Any] | None = None) -> int:
        cur = self.conn.execute(
            "INSERT INTO audit_log(action, detail, undo_json, created_at) "
            "VALUES (?,?,?,?)",
            (action, detail, json.dumps(undo, ensure_ascii=False) if undo else "",
             _now().isoformat(timespec="seconds")))
        self.conn.commit()
        return int(cur.lastrowid)

    def audit_entries(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]


def parse_when(text: str, now: datetime | None = None) -> datetime:
    """Parse a reminder time: '2026-12-24 09:00', '2026-12-24', '09:00'
    (today, or tomorrow if past), '+30m', '+2h', '+1d', 'tomorrow 09:00'."""
    moment = now or _now()
    raw = text.strip().lower()
    if raw.startswith("+") and raw[-1:] in {"m", "h", "d"}:
        try:
            amount = float(raw[1:-1])
        except ValueError as exc:
            raise ValueError(f"Cannot parse time: {text!r}") from exc
        delta = {"m": timedelta(minutes=amount), "h": timedelta(hours=amount),
                 "d": timedelta(days=amount)}[raw[-1]]
        return moment + delta
    if raw.startswith("tomorrow"):
        rest = raw[len("tomorrow"):].strip() or "09:00"
        base = (moment + timedelta(days=1)).date()
        return datetime.combine(base, _parse_clock(rest), tzinfo=moment.tzinfo)
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M",
                "%Y-%m-%d", "%d/%m/%Y"):
        try:
            parsed = datetime.strptime(raw, fmt)
            return parsed.replace(tzinfo=moment.tzinfo)
        except ValueError:
            continue
    try:
        clock = _parse_clock(raw)
    except ValueError as exc:
        raise ValueError(
            f"Cannot parse time {text!r}. Use '2026-12-24 09:00', '09:00', "
            "'+30m', '+2h' or 'tomorrow 09:00'.") from exc
    candidate = datetime.combine(moment.date(), clock, tzinfo=moment.tzinfo)
    return candidate if candidate > moment else candidate + timedelta(days=1)


def _parse_clock(text: str):
    for fmt in ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I %p"):
        try:
            return datetime.strptime(text.strip().upper(), fmt).time()
        except ValueError:
            continue
    raise ValueError(f"Cannot parse clock time: {text!r}")
