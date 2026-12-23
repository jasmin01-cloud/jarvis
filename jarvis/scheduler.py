"""Scheduled tasks + reminder daemon for JARVIS.

Tasks live in their own SQLite file (default ~/.jarvis/schedule.db;
override with JARVIS_HOME or JARVIS_SCHEDULE_DB). Schedule specs:

  "daily 09:00"                every day at 09:00
  "weekly mon 09:00"           every Monday at 09:00 (mon..sun)
  "every 30 minutes"           repeating interval ("every 2 hours",
                               "every 45m", "every 1h" also work)
  "2026-12-24T09:00"           once, at that ISO datetime
  "2026-12-24 09:00"           once (date alone = 09:00 that day)

Actions: reminder (desktop notification), open (app/URL/file via
jarvis.computer.open_target), speak (text-to-speech), shell (only when
the task was created with confirmed=True — that stored confirmation is
what lets the daemon run it unattended; the computer denylist still
applies). run_daemon() polls Store reminders + scheduled tasks.
"""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, time as clock_time, timedelta
from pathlib import Path
from typing import Any, Callable

ACTIONS = ("reminder", "open", "shell", "speak")

_WEEKDAYS = {
    "mon": 0, "monday": 0, "tue": 1, "tues": 1, "tuesday": 1,
    "wed": 2, "wednesday": 2, "thu": 3, "thur": 3, "thurs": 3,
    "thursday": 3, "fri": 4, "friday": 4, "sat": 5, "saturday": 5,
    "sun": 6, "sunday": 6,
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS scheduled_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    action TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '',
    spec TEXT NOT NULL,
    next_run TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    confirmed INTEGER NOT NULL DEFAULT 0,
    last_run TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""


class SchedulerError(Exception):
    pass


def default_schedule_db_path() -> Path:
    env = os.environ.get("JARVIS_SCHEDULE_DB")
    if env:
        return Path(env).expanduser()
    home = os.environ.get("JARVIS_HOME")
    base = Path(home).expanduser() if home else Path.home() / ".jarvis"
    return base / "schedule.db"


def _now() -> datetime:
    return datetime.now().astimezone()


def _aware(moment: datetime) -> datetime:
    """Naive datetimes are treated as local time."""
    return moment if moment.tzinfo else moment.astimezone()


# --------------------------------------------------------------------------
# Schedule spec parsing (pure / offline-testable)
# --------------------------------------------------------------------------

def _parse_clock(text: str) -> clock_time:
    cleaned = text.strip().upper()
    for fmt in ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I %p"):
        try:
            return datetime.strptime(cleaned, fmt).time()
        except ValueError:
            continue
    raise SchedulerError(
        f"সময় বোঝা যায়নি: {text!r} — HH:MM ফরম্যাট ব্যবহার করুন, "
        f"যেমন 09:00। (cannot parse clock time {text!r}; use HH:MM)")


def parse_schedule(spec: str) -> dict[str, Any]:
    """Parse a schedule spec into a dict (see module docstring)."""
    raw = spec.strip()
    lowered = raw.lower()
    if not raw:
        raise SchedulerError(
            "খালি schedule দেওয়া যাবে না। উদাহরণ: 'daily 09:00', "
            "'weekly mon 09:00', 'every 30 minutes', '2026-12-24T09:00'। "
            "(empty schedule spec)")
    match = re.fullmatch(r"daily\s+(.+)", lowered)
    if match:
        return {"kind": "daily", "time": _parse_clock(match.group(1))}
    match = re.fullmatch(r"weekly\s+([a-z]+)\s+(.+)", lowered)
    if match:
        weekday = _WEEKDAYS.get(match.group(1))
        if weekday is None:
            raise SchedulerError(
                f"সপ্তাহের দিন বোঝা যায়নি: {match.group(1)!r} — mon, tue, "
                f"wed, thu, fri, sat বা sun ব্যবহার করুন। "
                f"(unknown weekday {match.group(1)!r})")
        return {"kind": "weekly", "weekday": weekday,
                "time": _parse_clock(match.group(2))}
    match = re.fullmatch(
        r"every\s+(\d+)\s*(m|min|mins|minute|minutes|h|hr|hrs|hour|hours)",
        lowered)
    if match:
        amount = int(match.group(1))
        if amount <= 0:
            raise SchedulerError(
                "ব্যবধান শূন্যের বেশি হতে হবে। (interval must be positive)")
        minutes = amount * 60 if match.group(2).startswith("h") else amount
        return {"kind": "every", "minutes": minutes}
    # One-off ISO datetime / date.
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SchedulerError(
            f"Schedule বোঝা যায়নি: {spec!r}। উদাহরণ: 'daily 09:00', "
            f"'weekly mon 09:00', 'every 30 minutes', '2026-12-24T09:00'। "
            f"(cannot parse schedule {spec!r})") from exc
    if "T" not in raw and ":" not in raw:
        parsed = parsed.replace(hour=9, minute=0)  # date only -> 09:00
    return {"kind": "once", "at": _aware(parsed)}


def next_run_for(spec: str | dict[str, Any],
                 after: datetime | None = None) -> datetime | None:
    """Next run time strictly after *after* (default: now).

    For a one-off spec this is the scheduled time itself (even if past,
    so an overdue task runs immediately); recurring specs always return
    a future time.
    """
    parsed = parse_schedule(spec) if isinstance(spec, str) else spec
    moment = _aware(after or _now())
    kind = parsed["kind"]
    if kind == "once":
        return _aware(parsed["at"])
    if kind == "every":
        return moment + timedelta(minutes=parsed["minutes"])
    if kind == "daily":
        candidate = datetime.combine(moment.date(), parsed["time"],
                                     tzinfo=moment.tzinfo)
        return candidate if candidate > moment else candidate + timedelta(days=1)
    if kind == "weekly":
        delta = (parsed["weekday"] - moment.weekday()) % 7
        candidate = datetime.combine(
            moment.date() + timedelta(days=delta), parsed["time"],
            tzinfo=moment.tzinfo)
        return candidate if candidate > moment else candidate + timedelta(days=7)
    raise SchedulerError(f"অজানা schedule ধরন: {kind!r} (unknown kind)")


# --------------------------------------------------------------------------
# Desktop notification
# --------------------------------------------------------------------------

def _optional_module(name: str):
    if importlib.util.find_spec(name) is None:
        return None
    try:
        return __import__(name)
    except Exception:
        return None


def notify(title: str, message: str) -> str:
    """Show a desktop notification; returns the backend used.

    Windows toast (win10toast) -> plyer -> notify-send (Linux) ->
    print fallback. Never raises for a missing notifier.
    """
    if sys.platform.startswith("win"):
        win10toast = _optional_module("win10toast")
        if win10toast is not None:
            try:
                win10toast.ToastNotifier().show_toast(
                    title, message, duration=10, threaded=True)
                return "win10toast"
            except Exception:
                pass
    plyer = _optional_module("plyer")
    if plyer is not None:
        try:
            plyer.notification.notify(title=title, message=message,
                                      app_name="JARVIS", timeout=10)
            return "plyer"
        except Exception:
            pass
    if shutil.which("notify-send"):
        try:
            subprocess.run(["notify-send", title, message],
                           capture_output=True, timeout=10)
            return "notify-send"
        except Exception:
            pass
    print(f"[JARVIS] {title}: {message}")
    return "print"


# --------------------------------------------------------------------------
# Scheduler store
# --------------------------------------------------------------------------

class Scheduler:
    def __init__(self, db_path: str | Path | None = None):
        self.path = (Path(db_path).expanduser() if db_path
                     else default_schedule_db_path())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Scheduler":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def add_task(self, name: str, action: str, payload: str, spec: str,
                 confirmed: bool = False,
                 now: datetime | None = None) -> int:
        """Add a scheduled task; returns its id. Shell tasks require
        confirmed=True (stored, so the daemon may run them later)."""
        action = action.strip().lower()
        if action not in ACTIONS:
            raise SchedulerError(
                f"অজানা action: {action!r} — {', '.join(ACTIONS)} এর একটি "
                f"ব্যবহার করুন। (unknown action {action!r})")
        if action == "shell" and not confirmed:
            raise SchedulerError(
                "নিশ্চিতকরণ ছাড়া shell task schedule করা যাবে না। "
                "(Shell tasks need confirmed=True / --yes when created.)")
        if not name.strip():
            raise SchedulerError("Task-এর নাম খালি। (Empty task name.)")
        moment = _aware(now or _now())
        next_run = next_run_for(spec, after=moment)
        assert next_run is not None
        cur = self.conn.execute(
            "INSERT INTO scheduled_tasks(name, action, payload, spec, "
            "next_run, confirmed, created_at) VALUES (?,?,?,?,?,?,?)",
            (name.strip(), action, payload, spec.strip(),
             next_run.isoformat(timespec="seconds"),
             1 if confirmed else 0,
             moment.isoformat(timespec="seconds")))
        self.conn.commit()
        return int(cur.lastrowid)

    def list_tasks(self, enabled_only: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM scheduled_tasks"
        if enabled_only:
            sql += " WHERE enabled=1"
        sql += " ORDER BY next_run, id"
        return [self._row(r) for r in self.conn.execute(sql)]

    def get_task(self, task_id: int) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM scheduled_tasks WHERE id=?", (task_id,)).fetchone()
        return self._row(row) if row else None

    def remove_task(self, task_id: int) -> bool:
        cur = self.conn.execute(
            "DELETE FROM scheduled_tasks WHERE id=?", (task_id,))
        self.conn.commit()
        return bool(cur.rowcount)

    def set_enabled(self, task_id: int, enabled: bool) -> bool:
        cur = self.conn.execute(
            "UPDATE scheduled_tasks SET enabled=? WHERE id=?",
            (1 if enabled else 0, task_id))
        self.conn.commit()
        return bool(cur.rowcount)

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, Any]:
        task = dict(row)
        task["enabled"] = bool(task["enabled"])
        task["confirmed"] = bool(task["confirmed"])
        return task

    def due_tasks(self, now: datetime | None = None) -> list[dict[str, Any]]:
        moment = _aware(now or _now())
        due = []
        for task in self.list_tasks(enabled_only=True):
            try:
                when = _aware(datetime.fromisoformat(task["next_run"]))
            except ValueError:
                continue
            if when <= moment:
                due.append(task)
        return due

    def run_due(self, now: datetime | None = None,
                executor: Callable[[dict[str, Any]], str] | None = None,
                notify_fn: Callable[[str, str], Any] | None = None,
                ) -> list[dict[str, Any]]:
        """Run every due task once, then advance/disable it.

        *executor(task) -> output string*; default is default_executor.
        Returns one result dict per task run: {id, name, action, ok,
        output, next_run}. A failing task is still advanced so it does
        not retry in a tight loop.
        """
        moment = _aware(now or _now())
        run = executor or (lambda task: default_executor(task, notify_fn))
        results = []
        for task in self.due_tasks(moment):
            try:
                output, ok = str(run(task)), True
            except Exception as exc:
                output, ok = str(exc), False
            parsed = parse_schedule(task["spec"])
            if parsed["kind"] == "once":
                self.conn.execute(
                    "UPDATE scheduled_tasks SET enabled=0, last_run=? "
                    "WHERE id=?",
                    (moment.isoformat(timespec="seconds"), task["id"]))
                new_next = None
            else:
                upcoming = next_run_for(parsed, after=moment)
                assert upcoming is not None
                self.conn.execute(
                    "UPDATE scheduled_tasks SET next_run=?, last_run=? "
                    "WHERE id=?",
                    (upcoming.isoformat(timespec="seconds"),
                     moment.isoformat(timespec="seconds"), task["id"]))
                new_next = upcoming.isoformat(timespec="seconds")
            self.conn.commit()
            results.append({"id": task["id"], "name": task["name"],
                            "action": task["action"], "ok": ok,
                            "output": output, "next_run": new_next})
        return results


def default_executor(task: dict[str, Any],
                     notify_fn: Callable[[str, str], Any] | None = None,
                     ) -> str:
    """Execute one scheduled task by its action."""
    action, payload = task["action"], task.get("payload", "")
    if action == "reminder":
        (notify_fn or notify)("JARVIS reminder", payload or task["name"])
        return f"Reminder shown: {payload or task['name']}"
    if action == "open":
        from .computer import open_target

        return open_target(payload)
    if action == "speak":
        from .voice import speak

        speak(payload or task["name"])
        return f"Spoke: {payload or task['name']}"
    if action == "shell":
        if not task.get("confirmed"):
            raise SchedulerError(
                "নিশ্চিতকরণ ছাড়া shell task চালানো যাবে না। "
                "(Shell task was not confirmed at creation; not run.)")
        from .computer import safe_shell

        return safe_shell(payload, confirmed=True)
    raise SchedulerError(f"অজানা action: {action!r} (unknown action)")


# --------------------------------------------------------------------------
# Daemon
# --------------------------------------------------------------------------

def run_daemon(poll_seconds: float = 30,
               notify_fn: Callable[[str, str], Any] | None = None,
               max_iterations: int | None = None,
               scheduler: Scheduler | None = None,
               store: Any = None,
               executor: Callable[[dict[str, Any]], str] | None = None,
               sleep_fn: Callable[[float], None] = time.sleep,
               now_fn: Callable[[], datetime] | None = None) -> int:
    """Poll due Store reminders + scheduled tasks until stopped.

    *max_iterations* bounds the loop (for tests / one-shot checks);
    None runs forever until KeyboardInterrupt. *store* is a
    jarvis.store.Store (default: the standard ~/.jarvis/jarvis.db);
    pass store=False to skip reminders. Returns iterations completed.
    """
    show = notify_fn or notify
    own_scheduler = scheduler is None
    own_store = store is None
    sched = scheduler or Scheduler()
    reminder_store = None
    if store is not False:
        if own_store:
            from .store import Store

            reminder_store = Store()
        else:
            reminder_store = store
    iterations = 0
    try:
        while max_iterations is None or iterations < max_iterations:
            moment = _aware((now_fn or _now)())
            if reminder_store is not None:
                for reminder in reminder_store.due_reminders(moment):
                    show("JARVIS reminder", reminder["text"])
                    reminder_store.complete_reminder(reminder["id"])
            sched.run_due(now=moment, executor=executor, notify_fn=show)
            iterations += 1
            if max_iterations is not None and iterations >= max_iterations:
                break
            sleep_fn(poll_seconds)
    except KeyboardInterrupt:
        pass
    finally:
        if own_scheduler:
            sched.close()
        if own_store and reminder_store is not None:
            reminder_store.close()
    return iterations
