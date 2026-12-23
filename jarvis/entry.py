"""Data-entry engines with checkpoint/resume and a CSV report.

Targets:
- dry-run / file : write entered records to CSV/Excel (safe checking/testing)
- web            : Playwright form filling using CSS selectors from config
- desktop        : pyautogui tab-sequence / coordinates from config

Real entry (web/desktop) requires explicit confirmation (yes=True, CLI --yes).
Checkpoint stores hashes of successfully entered records, so re-running the
same command resumes instead of creating duplicates.
"""
from __future__ import annotations

import csv
import json
import time
from pathlib import Path
from typing import Any, Callable

from .normalize import record_hash


class EntryError(Exception):
    pass


# --------------------------------------------------------------------------
# Checkpoint + report
# --------------------------------------------------------------------------
def load_checkpoint(path: str | Path | None) -> dict[str, Any]:
    if not path or not Path(path).exists():
        return {"completed_hashes": [], "results": []}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {"completed_hashes": [], "results": []}
    data.setdefault("completed_hashes", [])
    data.setdefault("results", [])
    return data


def save_checkpoint(path: str | Path | None, checkpoint: dict[str, Any]) -> None:
    if not path:
        return
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(checkpoint, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    tmp.replace(path)  # atomic on same filesystem


def write_report(path: str | Path | None, results: list[dict[str, Any]]) -> None:
    if not path:
        return
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["index", "record_hash", "status", "message", "record_json"])
        for result in results:
            writer.writerow(
                [
                    result["index"],
                    result["hash"],
                    result["status"],
                    result.get("message", ""),
                    json.dumps(result["record"], ensure_ascii=False),
                ]
            )


# --------------------------------------------------------------------------
# File / dry-run target
# --------------------------------------------------------------------------
def _append_to_file(path: Path, records: list[dict[str, str]]) -> None:
    if not records:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    for record in records:
        for key in record:
            if key not in fields:
                fields.append(key)

    if path.suffix.lower() in {".xlsx", ".xlsm"}:
        from openpyxl import Workbook, load_workbook

        if path.exists():
            workbook = load_workbook(path)
            sheet = workbook.active
            existing = [c.value for c in sheet[1]] if sheet.max_row else []
            fields = [f for f in existing if f] or fields
        else:
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(fields)
        for record in records:
            sheet.append([record.get(f, "") for f in fields])
        workbook.save(path)
        return

    write_header = not path.exists() or path.stat().st_size == 0
    if not write_header:  # keep the existing column order
        with open(path, newline="", encoding="utf-8-sig") as handle:
            existing = next(csv.reader(handle), [])
        if existing:
            fields = existing
    with open(path, "a", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        if write_header:
            writer.writeheader()
        writer.writerows(records)


# --------------------------------------------------------------------------
# Web target (Playwright, optional dependency)
# --------------------------------------------------------------------------
def _make_web_enterer(config: dict[str, Any]) -> Callable[[dict[str, str]], str]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise EntryError(
            "Playwright is not installed. Run: pip install playwright && "
            "playwright install chromium"
        ) from exc

    url = config.get("url")
    selectors: dict[str, str] = config.get("fields", {})
    if not url or not selectors:
        raise EntryError("Web config needs 'url' and 'fields' {field: css_selector}")

    state: dict[str, Any] = {}

    def ensure_page():
        if "page" not in state:
            playwright = sync_playwright().start()
            browser = playwright.chromium.launch(
                headless=bool(config.get("headless", False))
            )
            state.update(playwright=playwright, browser=browser,
                         page=browser.new_page())
            state["page"].goto(url)
            if config.get("login_wait_seconds"):
                print(
                    "Log in manually in the browser window if needed "
                    f"({config['login_wait_seconds']}s)..."
                )
                time.sleep(float(config["login_wait_seconds"]))
        return state["page"]

    def enter(record: dict[str, str]) -> str:
        page = ensure_page()
        page.goto(url)  # fresh form for every record
        for field, selector in selectors.items():
            value = record.get(field, "")
            if value == "":
                continue
            page.fill(selector, value)
        submit = config.get("submit_selector")
        if submit:
            page.click(submit)
        page.wait_for_timeout(int(config.get("wait_ms", 800)))
        success_text = config.get("success_text")
        if success_text and success_text not in page.content():
            raise EntryError(f"Success text not found after submit: {success_text!r}")
        return "submitted via web form"

    enter.close = lambda: (  # type: ignore[attr-defined]
        state.get("browser") and state["browser"].close(),
        state.get("playwright") and state["playwright"].stop(),
    )
    return enter


# --------------------------------------------------------------------------
# Desktop target (pyautogui, optional dependency)
# --------------------------------------------------------------------------
def _make_desktop_enterer(config: dict[str, Any]) -> Callable[[dict[str, str]], str]:
    try:
        import pyautogui
    except ImportError as exc:
        raise EntryError(
            "pyautogui is not installed. Run: pip install pyautogui"
        ) from exc

    fields: list[str] = config.get("fields", [])
    if not fields:
        raise EntryError("Desktop config needs 'fields': [field, ...] in tab order")
    pyautogui.FAILSAFE = True  # slam mouse to top-left corner to abort
    pyautogui.PAUSE = float(config.get("pause_seconds", 0.15))
    coordinates: dict[str, Any] = config.get("field_coordinates", {}) or {}
    counter = {"index": 0}

    def screenshot(template: str | None) -> None:
        """Best-effort verification screenshot; never breaks entry."""
        if not template:
            return
        try:
            path = Path(str(template).format(index=counter["index"]))
            path.parent.mkdir(parents=True, exist_ok=True)
            pyautogui.screenshot(str(path))
        except Exception:
            pass

    def enter(record: dict[str, str]) -> str:
        counter["index"] += 1
        screenshot(config.get("screenshot_before"))
        first_click = config.get("first_field_xy")
        if first_click:
            pyautogui.click(int(first_click[0]), int(first_click[1]))
        for position, field in enumerate(fields):
            if config.get("click_each_field") and field in coordinates:
                xy = coordinates[field]
                pyautogui.click(int(xy[0]), int(xy[1]))
            value = record.get(field, "")
            if value:
                pyautogui.write(value, interval=float(config.get("type_interval", 0.01)))
            if position < len(fields) - 1 and not config.get("click_each_field"):
                pyautogui.press(config.get("next_key", "tab"))
        submit_key = config.get("submit_key", "enter")
        if submit_key:
            pyautogui.press(submit_key)
        time.sleep(float(config.get("wait_seconds", 1.0)))
        screenshot(config.get("screenshot_after"))
        new_key = config.get("new_record_key")
        if new_key:
            pyautogui.hotkey(*new_key.split("+"))
            time.sleep(0.5)
        return "typed into desktop software"

    return enter


# --------------------------------------------------------------------------
# Main entry runner
# --------------------------------------------------------------------------
def enter_records(
    records: list[dict[str, str]],
    target: str = "dry-run",
    output: str | Path | None = None,
    checkpoint_path: str | Path | None = None,
    report_path: str | Path | None = None,
    config: dict[str, Any] | None = None,
    yes: bool = False,
    stop_fn: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Enter records into the target. Returns summary + per-record results."""
    target = target.lower()
    config = config or {}
    if target in {"web", "desktop"} and not yes:
        raise EntryError(
            f"Real {target} entry needs explicit confirmation (--yes). "
            "Run preview first and check the records."
        )
    if target in {"dry-run", "file"} and not output:
        raise EntryError("dry-run/file target needs an output file (--output)")

    checkpoint = load_checkpoint(checkpoint_path)
    completed = set(checkpoint["completed_hashes"])
    results: list[dict[str, Any]] = []
    entered_now: list[dict[str, str]] = []

    enter_one: Callable[[dict[str, str]], str] | None = None
    if target == "web":
        enter_one = _make_web_enterer(config)
    elif target == "desktop":
        delay = float(config.get("start_delay_seconds", 5))
        print(
            f"Desktop entry starts in {delay:.0f}s. Focus the target software "
            "and its first field. Move mouse to top-left corner to abort."
        )
        time.sleep(delay)
        enter_one = _make_desktop_enterer(config)
    elif target not in {"dry-run", "file"}:
        raise EntryError(f"Unknown target '{target}'. Use dry-run, file, web or desktop.")

    try:
        for index, record in enumerate(records):
            if stop_fn is not None and stop_fn():
                results.append({
                    "index": index, "hash": record_hash(record),
                    "record": record, "status": "failed",
                    "message": "Emergency stop / জরুরি স্টপ — entry "
                               "halted; resume safely via checkpoint",
                })
                break
            digest = record_hash(record)
            if digest in completed:
                results.append({
                    "index": index, "hash": digest, "record": record,
                    "status": "skipped", "message": "already entered (checkpoint)",
                })
                continue
            try:
                if enter_one is not None:
                    message = enter_one(record)
                else:
                    entered_now.append(record)
                    message = f"written to {output}"
                completed.add(digest)
                checkpoint["completed_hashes"] = sorted(completed)
                save_checkpoint(checkpoint_path, checkpoint)
                results.append({
                    "index": index, "hash": digest, "record": record,
                    "status": "success", "message": message,
                })
            except Exception as exc:
                results.append({
                    "index": index, "hash": digest, "record": record,
                    "status": "failed", "message": str(exc),
                })
                if config.get("stop_on_error", True):
                    break
    finally:
        close = getattr(enter_one, "close", None)
        if callable(close):
            close()

    if entered_now and output:
        _append_to_file(Path(output), entered_now)
    checkpoint["results"] = results
    save_checkpoint(checkpoint_path, checkpoint)
    write_report(report_path, results)

    summary = {
        "total": len(records),
        "success": sum(1 for r in results if r["status"] == "success"),
        "failed": sum(1 for r in results if r["status"] == "failed"),
        "skipped": sum(1 for r in results if r["status"] == "skipped"),
        "results": results,
    }
    return summary


# --------------------------------------------------------------------------
# Emergency stop (file flag: GUI Stop button / `jarvis stop` / touch file)
# --------------------------------------------------------------------------
def stop_file_path() -> Path:
    import os

    home = os.getenv("JARVIS_HOME", "").strip()
    base = Path(home) if home else Path.home() / ".jarvis"
    return base / "STOP"


def request_stop(path: str | Path | None = None) -> Path:
    target = Path(path) if path else stop_file_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("stop\n", encoding="utf-8")
    return target


def clear_stop(path: str | Path | None = None) -> None:
    target = Path(path) if path else stop_file_path()
    try:
        target.unlink()
    except FileNotFoundError:
        pass


def stop_requested(path: str | Path | None = None) -> bool:
    target = Path(path) if path else stop_file_path()
    return target.exists()


def make_stop_fn(path: str | Path | None = None) -> Callable[[], bool]:
    return lambda: stop_requested(path)


# --------------------------------------------------------------------------
# Report summary (success/failure counts + Bengali summary text)
# --------------------------------------------------------------------------
def summarize_results(results: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {"success": 0, "failed": 0, "skipped": 0}
    failures = []
    for result in results:
        status = result.get("status", "")
        if status in counts:
            counts[status] += 1
        if status == "failed":
            failures.append({
                "index": result.get("index"),
                "record": result.get("record", {}),
                "message": result.get("message", ""),
            })
    total = len(results)
    summary = (
        f"মোট {total}টি: সফল {counts['success']}, "
        f"ব্যর্থ {counts['failed']}, বাদ (আগেই এন্ট্রি করা) "
        f"{counts['skipped']}।"
    )
    if failures:
        summary += (" ব্যর্থগুলো ঠিক করে আবার চালান — সফলগুলো "
                    "checkpoint-এর কারণে আবার এন্ট্রি হবে না।")
    return {"total": total, **counts, "failures": failures,
            "summary_bn": summary}


def write_summary(path: str | Path | None,
                  results: list[dict[str, Any]]) -> dict[str, Any]:
    summary = summarize_results(results)
    if path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        lines = [summary["summary_bn"], ""]
        for failure in summary["failures"]:
            lines.append(
                f"FAILED #{failure['index']}: "
                f"{json.dumps(failure['record'], ensure_ascii=False)}"
                f" — {failure['message']}")
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary
