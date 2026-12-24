"""JARVIS desktop GUI (Tkinter, Bengali-first) + headless logic helpers.

Tabs: Dashboard / Chat / Data Entry / Calibration / Settings / Memory /
Reminders / Reports / Help. Data Entry covers all six Troyee modules
(purchase, sales, payment, receipt, journal, contra): pick a file,
preview/edit rows in a table, validate against master lists, view the
exact entry plan, then run live desktop entry in a worker thread with a
progress bar and a Stop button (stop is honoured between records, at
every confirm prompt, and before every mouse/key action via
:class:`StopCheckingGui`).

Importing this module is headless-safe: Tkinter is imported lazily in
:func:`run_gui`, and all logic helpers (module registry, preview rows,
cell editing, validation/plan dispatch, entry runner, dashboard/report
summaries, chat-with-memory) are pure or injectable for offline tests.
The module APIs of purchase/sales/voucher/store/llm/documents are used
read-only.
"""
from __future__ import annotations

import copy
import csv
import os
import queue
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from . import __version__
from .calibrate import (
    MODULES as CALIBRATION_MODULES,
    CalibrateError,
    apply_profile,
    base_config_for_module,
    load_profile,
    normalize_module,
    profile_status,
)
from .config import Settings, normalize_language
from .ui_components import (
    FONT_SCALE_MAX,
    FONT_SCALE_MIN,
    MIN_WINDOW_SIZE,
    SPACING,
    CollapsiblePanel,
    PanelGroup,
    ScrollableFrame,
    UiStateStore,
    add_tree_scrollbars,
    avatar_size_for_width,
    clamp_font_scale,
    enable_dpi_awareness,
    layout_mode,
    palette,
    reduced_motion_env,
    scaled_font_size,
)

__all__ = [
    "MODULES", "ModuleSpec", "GuiError", "LABELS", "label",
    "module_label", "preview_columns", "build_preview_rows",
    "apply_cell_edit", "load_source_file", "load_master_names",
    "load_master_map", "load_master_lists", "validate_module",
    "grouped_records", "summarize_report", "module_config",
    "build_module_plan", "format_module_plan", "run_entry",
    "StopCheckingGui", "ConfirmBridge", "LogBuffer",
    "dashboard_status", "list_reports", "report_summary", "open_report",
    "chat_prompt_with_memory", "ask_chat", "run_connection_test",
    "format_connection_test", "help_sections", "run_gui",
]


class GuiError(Exception):
    pass


# --------------------------------------------------------------------------
# Labels (Bengali first, English toggle via Settings.language)
# --------------------------------------------------------------------------
LABELS: dict[str, dict[str, str]] = {
    "dashboard": {"bn": "ড্যাশবোর্ড", "en": "Dashboard"},
    "chat": {"bn": "চ্যাট", "en": "Chat"},
    "data_entry": {"bn": "ডেটা এন্ট্রি", "en": "Data Entry"},
    "calibration": {"bn": "ক্যালিব্রেশন", "en": "Calibration"},
    "settings": {"bn": "সেটিংস", "en": "Settings"},
    "memory": {"bn": "মেমোরি", "en": "Memory"},
    "reminders": {"bn": "রিমাইন্ডার", "en": "Reminders"},
    "reports": {"bn": "রিপোর্ট", "en": "Reports"},
    "help": {"bn": "সাহায্য", "en": "Help"},
    "module": {"bn": "মডিউল", "en": "Module"},
    "source_file": {"bn": "সোর্স ফাইল (Excel/CSV/PDF)",
                    "en": "Source file (Excel/CSV/PDF)"},
    "browse": {"bn": "বেছে নিন…", "en": "Browse…"},
    "load": {"bn": "লোড করুন", "en": "Load"},
    "validate": {"bn": "যাচাই করুন", "en": "Validate"},
    "plan": {"bn": "এন্ট্রি পরিকল্পনা দেখুন", "en": "View entry plan"},
    "dry_run": {"bn": "Dry-run (পরিকল্পনা সেভ)", "en": "Dry-run (save plan)"},
    "live_entry": {"bn": "Troyee-তে লাইভ এন্ট্রি", "en": "Live entry to Troyee"},
    "stop": {"bn": "স্টপ", "en": "Stop"},
    "refresh": {"bn": "রিফ্রেশ", "en": "Refresh"},
    "send": {"bn": "পাঠান", "en": "Send"},
    "add": {"bn": "যোগ করুন", "en": "Add"},
    "delete": {"bn": "মুছুন", "en": "Delete"},
    "complete": {"bn": "সম্পন্ন", "en": "Mark done"},
    "search": {"bn": "খুঁজুন", "en": "Search"},
    "open": {"bn": "খুলুন", "en": "Open"},
    "save_profile": {"bn": "প্রোফাইল সেভ করুন", "en": "Save profile"},
    "capture": {"bn": "ধরুন (৩ সেকেন্ড)", "en": "Capture (3s)"},
    "test_move": {"bn": "মাউস নিয়ে পরীক্ষা", "en": "Test move"},
    "log": {"bn": "লগ", "en": "Log"},
    "expand_all": {"bn": "সব খুলুন", "en": "Expand all"},
    "collapse_all": {"bn": "সব বন্ধ করুন", "en": "Collapse all"},
    "ready": {"bn": "প্রস্তুত", "en": "Ready"},
    "not_set": {"bn": "বসানো নেই", "en": "not set"},
    "set": {"bn": "বসানো আছে", "en": "set"},
}


def label(key: str, language: str = "bn") -> str:
    entry = LABELS.get(key, {})
    return entry.get(normalize_language(language)) or entry.get("en") or key


# --------------------------------------------------------------------------
# Module registry
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class ModuleSpec:
    key: str
    label_bn: str
    label_en: str
    kind: str  # "invoice" (purchase/sales) | "voucher"
    grouped_key: str  # key in the validation report: invoices|vouchers


MODULES: dict[str, ModuleSpec] = {
    "purchase": ModuleSpec("purchase", "ক্রয় (Purchase)", "Purchase",
                           "invoice", "invoices"),
    "sales": ModuleSpec("sales", "বিক্রয় (Sales)", "Sales",
                        "invoice", "invoices"),
    "payment": ModuleSpec("payment", "পেমেন্ট ভাউচার", "Payment voucher",
                          "voucher", "vouchers"),
    "receipt": ModuleSpec("receipt", "রিসিপ্ট ভাউচার", "Receipt voucher",
                          "voucher", "vouchers"),
    "journal": ModuleSpec("journal", "জার্নাল ভাউচার", "Journal voucher",
                          "voucher", "vouchers"),
    "contra": ModuleSpec("contra", "কন্ট্রা ভাউচার", "Contra voucher",
                         "voucher", "vouchers"),
}
assert tuple(MODULES) == CALIBRATION_MODULES


def module_label(module: str, language: str = "bn") -> str:
    spec = MODULES[normalize_module(module)]
    return spec.label_bn if normalize_language(language) == "bn" \
        else spec.label_en


def _module_api(module: str) -> dict[str, Callable[..., Any]]:
    """Resolve validate/format/plan/enter for a module (lazy imports)."""
    name = normalize_module(module)
    if name == "purchase":
        from . import purchase as mod

        return {"validate": mod.validate_purchase,
                "format_report": mod.format_purchase_report,
                "build_plan": mod.build_purchase_plan,
                "format_plan": mod.format_purchase_plan,
                "enter": mod.enter_purchase_invoices}
    if name == "sales":
        from . import sales as mod

        return {"validate": mod.validate_sales,
                "format_report": mod.format_sales_report,
                "build_plan": mod.build_sales_plan,
                "format_plan": mod.format_sales_plan,
                "enter": mod.enter_sales_invoices}
    from . import voucher as mod

    return {"validate": mod.validate_vouchers,
            "format_report": mod.format_voucher_report,
            "build_plan": mod.build_voucher_plan,
            "format_plan": mod.format_voucher_plan,
            "enter": mod.enter_vouchers}


# Master-list picker slots per module:
# (slot, validate-kwarg kind, is name->value map, label bn, label en)
MASTER_SLOTS: dict[str, tuple[tuple[str, str, bool, str, str], ...]] = {
    "purchase": (
        ("party", "suppliers", False, "সাপ্লায়ার তালিকা", "Suppliers"),
        ("items", "items", False, "আইটেম তালিকা", "Items"),
        ("ledgers", "ledgers", False, "লেজার তালিকা", "Ledgers"),
    ),
    "sales": (
        ("party", "customers", False, "কাস্টমার তালিকা", "Customers"),
        ("items", "items", False, "আইটেম তালিকা", "Items"),
        ("ledgers", "ledgers", False, "লেজার তালিকা", "Ledgers"),
        ("stock", "stock", True, "স্টক (আইটেম = পরিমাণ)", "Stock (item = qty)"),
    ),
    "payment": (
        ("party", "parties", False, "পার্টি তালিকা", "Parties"),
        ("ledgers", "ledgers", False, "লেজার তালিকা", "Ledgers"),
        ("party_balances", "party_balances", True,
         "পার্টি ব্যালেন্স (নাম = টাকা)", "Party balances (name = amount)"),
        ("ledger_types", "ledger_types", True,
         "লেজার ধরন (নাম = cash/bank/…)", "Ledger types (name = type)"),
    ),
    "receipt": (
        ("party", "parties", False, "পার্টি তালিকা", "Parties"),
        ("ledgers", "ledgers", False, "লেজার তালিকা", "Ledgers"),
        ("party_balances", "party_balances", True,
         "পার্টি ব্যালেন্স (নাম = টাকা)", "Party balances (name = amount)"),
        ("ledger_types", "ledger_types", True,
         "লেজার ধরন (নাম = cash/bank/…)", "Ledger types (name = type)"),
    ),
    "journal": (
        ("party", "parties", False, "পার্টি তালিকা", "Parties"),
        ("ledgers", "ledgers", False, "লেজার তালিকা", "Ledgers"),
        ("ledger_types", "ledger_types", True,
         "লেজার ধরন (নাম = cash/bank/…)", "Ledger types (name = type)"),
    ),
    "contra": (
        ("ledgers", "ledgers", False, "লেজার তালিকা", "Ledgers"),
        ("ledger_types", "ledger_types", True,
         "লেজার ধরন (নাম = cash/bank)", "Ledger types (name = cash/bank)"),
    ),
}

# Settings.master_paths kind for each validate-kind (default picker file).
_MASTER_PATH_KIND = {
    "suppliers": "supplier", "customers": "customer", "parties": "party",
    "items": "item", "ledgers": "ledger", "stock": "stock",
    "party_balances": "party_balances", "ledger_types": "ledger_types",
}


def default_master_path(settings: Settings, kind: str) -> str:
    """Prefill path for a master picker ('' when the file doesn't exist)."""
    path = settings.master_paths.get(_MASTER_PATH_KIND.get(kind, kind))
    return str(path) if path is not None and path.exists() else ""


# --------------------------------------------------------------------------
# Source file + preview table helpers
# --------------------------------------------------------------------------
def load_source_file(path: str | Path) -> dict[str, Any]:
    """Read Excel/CSV/PDF (Troyee registers auto-detected).

    Returns ``{records, meta, is_register, register_kind, warning}``.
    Register exports are already-entered data: ``warning`` must be shown
    and re-entry confirmed explicitly before live entry.
    """
    from .documents import read_document_with_meta

    records, meta = read_document_with_meta(path)
    return {
        "records": records,
        "meta": meta,
        "is_register": bool(meta.get("is_register")),
        "register_kind": meta.get("register_kind"),
        "warning": meta.get("warning", ""),
    }


_PREFERRED_COLUMNS = (
    "invoice_no", "voucher_no", "voucher_type", "date", "supplier",
    "customer", "party", "purchase_ledger", "sales_ledger", "item",
    "ledger", "description", "unit", "quantity", "rate", "per",
    "discount", "amount", "debit", "credit", "dr_cr", "line_amount",
    "invoice_total", "total", "payment_mode", "cash_bank_ledger",
    "narration",
)


def preview_columns(records: Iterable[dict[str, Any]],
                    module: str | None = None) -> list[str]:
    """Ordered union of record keys (module fields first, then the rest)."""
    seen: list[str] = []
    for record in records:
        for key in record:
            if key not in seen:
                seen.append(str(key))
    preferred = [c for c in _PREFERRED_COLUMNS if c in seen]
    return preferred + [c for c in seen if c not in preferred]


def build_preview_rows(records: list[dict[str, Any]],
                       columns: list[str] | None = None) \
        -> tuple[list[str], list[list[str]]]:
    """(columns, string rows) for the preview Treeview."""
    cols = columns or preview_columns(records)
    rows = [[str(record.get(col, "") if record.get(col) is not None else "")
             for col in cols] for record in records]
    return cols, rows


def apply_cell_edit(records: list[dict[str, Any]], row_index: int,
                    column: str, value: Any) -> list[dict[str, Any]]:
    """Return a copy of ``records`` with one cell edited (original kept).

    The GUI calls this on double-click edit; validation must be re-run
    afterwards because totals may have changed.
    """
    if not 0 <= row_index < len(records):
        raise GuiError(f"Row {row_index} is out of range "
                       f"(0..{len(records) - 1})")
    if not str(column).strip():
        raise GuiError("Column name is empty")
    edited = [dict(record) for record in records]
    edited[row_index][str(column)] = str(value)
    return edited


# --------------------------------------------------------------------------
# Master lists
# --------------------------------------------------------------------------
def load_master_names(path: str | Path | None) -> list[str] | None:
    """Names from a master file (txt/csv/xlsx via jarvis.masterdata).

    Empty path -> None (validator then skips the unknown-name check).
    """
    if not path or not str(path).strip():
        return None
    try:
        from .masterdata import load_master_list

        names = load_master_list(path)
    except Exception:
        text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
        names = [line.split("=")[0].strip()
                 for line in text.replace(",", "\n").splitlines()]
        names = [n for n in names if n and not n.startswith("#")]
    return names or None


def load_master_map(path: str | Path | None) -> dict[str, str] | None:
    """``name = value`` / ``name,value`` / ``name<TAB>value`` mapping file
    (stock quantities, party balances, ledger types)."""
    if not path or not str(path).strip():
        return None
    result: dict[str, str] = {}
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        for sep in ("=", "\t", ","):
            if sep in line:
                name, _, value = line.rpartition(sep)
                break
        else:
            parts = line.rsplit(None, 1)
            if len(parts) != 2:
                continue
            name, value = parts
        name, value = name.strip().strip('"'), value.strip().strip('"')
        if name.lower() in {"item", "name", "party", "ledger"}:
            continue  # header row
        if name and value:
            result[name] = value
    return result or None


def load_master_lists(module: str,
                      paths: dict[str, str | Path | None]) \
        -> dict[str, Any]:
    """Load picker files into the ``master_lists`` dict for validation.

    ``paths`` is keyed by picker slot (see :data:`MASTER_SLOTS`).
    """
    name = normalize_module(module)
    lists: dict[str, Any] = {}
    for slot, kind, is_map, _bn, _en in MASTER_SLOTS[name]:
        path = paths.get(slot)
        lists[kind] = load_master_map(path) if is_map \
            else load_master_names(path)
    return lists


# --------------------------------------------------------------------------
# Validate / plan dispatch
# --------------------------------------------------------------------------
def validate_module(module: str, records: list[dict[str, Any]],
                    master_lists: dict[str, Any] | None = None,
                    tolerance: Any = None) -> dict[str, Any]:
    """Validate records for any of the six modules (report dict)."""
    name = normalize_module(module)
    masters = master_lists or {}
    api = _module_api(name)
    kwargs: dict[str, Any] = {}
    if tolerance is not None:
        kwargs["tolerance"] = tolerance
    if name == "purchase":
        return api["validate"](
            records, known_suppliers=masters.get("suppliers"),
            known_items=masters.get("items"),
            known_ledgers=masters.get("ledgers"), **kwargs)
    if name == "sales":
        return api["validate"](
            records, known_customers=masters.get("customers"),
            known_items=masters.get("items"),
            known_ledgers=masters.get("ledgers"),
            known_stock=masters.get("stock"), **kwargs)
    return api["validate"](
        records, voucher_type=name,
        known_ledgers=masters.get("ledgers"),
        known_parties=masters.get("parties"),
        known_party_balances=masters.get("party_balances"),
        known_ledger_types=masters.get("ledger_types"), **kwargs)


def grouped_records(module: str, report: dict[str, Any]) \
        -> list[dict[str, Any]]:
    """Invoices/vouchers list out of a validation report."""
    return list(report.get(MODULES[normalize_module(module)].grouped_key)
                or [])


def summarize_report(report: dict[str, Any]) -> dict[str, Any]:
    """Counts for status lines: ok, errors, warnings, totals."""
    grouped = report.get("invoices") or report.get("vouchers") or []
    return {
        "ok": bool(report.get("ok")),
        "errors": len(report.get("errors") or []),
        "warnings": len(report.get("warnings") or []),
        "error_messages": [str(e.get("message", e))
                           for e in report.get("errors") or []],
        "warning_messages": [str(w.get("message", w))
                             for w in report.get("warnings") or []],
        "total_records": report.get("total_records", 0),
        "total_grouped": len(grouped),
        "grand_total": str(report.get("grand_total", "")),
    }


def format_module_report(module: str, report: dict[str, Any]) -> str:
    return _module_api(module)["format_report"](report)


def module_config(module: str,
                  profiles_dir: str | Path | None = None,
                  profile: dict[str, Any] | None = None,
                  current_screen_size: Any = None) \
        -> tuple[dict[str, Any], dict[str, Any] | None, list[str]]:
    """(desktop config, profile used or None, warnings) for a module.

    With a saved calibration profile the config is the calibrated,
    ready-to-enter one; without it, the shipped Troyee config (relative
    coordinates, live entry blocked by placeholders) plus a warning.
    """
    name = normalize_module(module)
    warnings: list[str] = []
    used = profile
    if used is None:
        try:
            used = load_profile(name, profiles_dir)
        except CalibrateError as exc:
            warnings.append(str(exc))
            used = None
    if used is None:
        warnings.append(
            f"{module_label(name)} মডিউলের ক্যালিব্রেশন প্রোফাইল নেই — "
            "Calibration ট্যাবে ক্যালিব্রেট করুন, নইলে লাইভ এন্ট্রি চলবে না। / "
            f"No calibration profile for {name}; calibrate it before "
            "live entry.")
        return base_config_for_module(name), None, warnings
    config = apply_profile(used, current_screen_size=current_screen_size)
    calibration = config.get("_calibration") or {}
    if calibration.get("resolution_warning"):
        warnings.append(calibration["resolution_warning"])
    if calibration.get("missing"):
        warnings.append(
            "ক্যালিব্রেশন অসম্পূর্ণ: " + ", ".join(calibration["missing"])
            + " / Calibration incomplete")
    return config, used, warnings


def build_module_plan(module: str, grouped: list[dict[str, Any]],
                      config: dict[str, Any] | None = None) \
        -> dict[str, Any]:
    name = normalize_module(module)
    api = _module_api(name)
    if name in ("purchase", "sales"):
        return api["build_plan"](grouped, config)
    return api["build_plan"](grouped, config, voucher_type=name)


def format_module_plan(module: str, plan: dict[str, Any],
                       grouped: list[dict[str, Any]] | None = None) -> str:
    return _module_api(module)["format_plan"](plan, grouped)


# --------------------------------------------------------------------------
# Live entry runner (thread-friendly, stoppable)
# --------------------------------------------------------------------------
def _stop_requested(stop_event: Any) -> bool:
    if stop_event is None:
        return False
    if callable(stop_event):
        return bool(stop_event())
    is_set = getattr(stop_event, "is_set", None)
    return bool(is_set()) if callable(is_set) else bool(stop_event)


class StopCheckingGui:
    """pyautogui proxy that refuses to act once Stop is pressed.

    The plan executor checks no stop flag itself, so wrapping the gui
    object is how the GUI halts entry at the very next click/keypress
    instead of only between records. Raises
    :class:`jarvis.purchase.EmergencyStop`, which the enter functions
    record as a failed/stopped record (checkpoint prevents duplicates).
    """

    _GUARDED = ("click", "write", "typewrite", "press", "hotkey",
                "moveTo", "move_to", "doubleClick", "rightClick")

    def __init__(self, gui: Any, stop_event: Any = None):
        object.__setattr__(self, "_gui", gui)
        object.__setattr__(self, "_stop_event", stop_event)

    def __getattr__(self, name: str) -> Any:
        target = getattr(object.__getattribute__(self, "_gui"), name)
        if name in self._GUARDED and callable(target):
            stop_event = object.__getattribute__(self, "_stop_event")

            def guarded(*args: Any, **kwargs: Any) -> Any:
                if _stop_requested(stop_event):
                    from .purchase import EmergencyStop

                    raise EmergencyStop(
                        "Emergency stop pressed / জরুরি স্টপ চাপা হয়েছে "
                        "— entry halted. Check Troyee before resuming; "
                        "checkpoint prevents duplicates.")
                return target(*args, **kwargs)

            return guarded
        return target

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(object.__getattribute__(self, "_gui"), name, value)


class ConfirmBridge:
    """Thread-safe yes/no prompts between entry worker and the GUI.

    The worker thread calls :meth:`ask` (as ``confirm_fn``); the Tk
    main thread polls :meth:`poll_request` and answers with
    :meth:`respond`. With a direct ``handler`` callable it answers
    synchronously (tests / CLI-style use).
    """

    def __init__(self, handler: Callable[[str], Any] | None = None,
                 timeout: float | None = None):
        self.handler = handler
        self.timeout = timeout
        self._queue: queue.Queue = queue.Queue()

    @staticmethod
    def _as_yes(answer: Any) -> bool:
        return answer is True or str(answer).strip().lower() in (
            "y", "yes", "হ্যাঁ", "true", "1")

    def ask(self, prompt: str) -> str:
        """confirm_fn-compatible: returns 'y' or 'n' (safe default)."""
        if self.handler is not None:
            return "y" if self._as_yes(self.handler(prompt)) else "n"
        request: dict[str, Any] = {"prompt": prompt,
                                   "event": threading.Event(),
                                   "answer": False}
        self._queue.put(request)
        request["event"].wait(self.timeout)
        return "y" if request["answer"] else "n"

    def poll_request(self) -> dict[str, Any] | None:
        try:
            return self._queue.get_nowait()
        except queue.Empty:
            return None

    def respond(self, request: dict[str, Any], answer: Any) -> None:
        request["answer"] = self._as_yes(answer)
        request["event"].set()


class LogBuffer:
    """Thread-safe in-memory log shown in the GUI log panel."""

    def __init__(self, max_lines: int = 500):
        self.max_lines = max_lines
        self._lines: list[str] = []
        self._lock = threading.Lock()

    def append(self, message: str, level: str = "info") -> str:
        stamp = datetime.now().strftime("%H:%M:%S")
        line = f"[{stamp}] {level.upper()}: {message}"
        with self._lock:
            self._lines.append(line)
            del self._lines[:-self.max_lines]
        return line

    def lines(self) -> list[str]:
        with self._lock:
            return list(self._lines)

    def text(self) -> str:
        return "\n".join(self.lines())

    def clear(self) -> None:
        with self._lock:
            self._lines.clear()


def _default_enter(module: str, grouped: list[dict[str, Any]],
                   config: dict[str, Any], *,
                   target: str = "desktop",
                   confirm_fn: Callable[[str], Any] | None = None,
                   gui: Any = None,
                   checkpoint_path: str | Path | None = None,
                   report_path: str | Path | None = None,
                   output: str | Path | None = None) -> dict[str, Any]:
    api = _module_api(module)
    kwargs: dict[str, Any] = {
        "target": target, "output": output,
        "checkpoint_path": checkpoint_path, "report_path": report_path,
        "config": config, "yes": target == "desktop",
        "gui": gui, "confirm_fn": confirm_fn,
    }
    if module in ("purchase", "sales"):
        return api["enter"](grouped, **kwargs)
    return api["enter"](grouped, voucher_type=module, **kwargs)


def run_entry(module: str, grouped: list[dict[str, Any]],
              config: dict[str, Any] | None = None, *,
              target: str = "desktop",
              stop_event: Any = None,
              progress_cb: Callable[[int, int, dict[str, Any]], None]
              | None = None,
              confirm_fn: Callable[[str], Any] | None = None,
              gui: Any = None,
              checkpoint_path: str | Path | None = None,
              report_path: str | Path | None = None,
              enter_fn: Callable[..., dict[str, Any]] | None = None) \
        -> dict[str, Any]:
    """Enter grouped records one at a time with progress + Stop.

    One-at-a-time (sharing the checkpoint file) is what makes Stop and
    the progress bar meaningful: stop is checked before each record,
    confirm prompts answer 'n' once stopped, and a wrapped gui refuses
    further clicks/keys. ``progress_cb(done, total, result)`` fires
    after each record. ``enter_fn`` is injectable for tests with the
    :func:`_default_enter` signature. Returns an aggregated summary
    ``{total, success, failed, skipped, stopped, results}`` and writes
    the combined CSV report when ``report_path`` is given.
    """
    name = normalize_module(module)
    base_config = copy.deepcopy(config or {})
    total = len(grouped)
    results: list[dict[str, Any]] = []
    stopped = False

    effective_gui = gui
    if target == "desktop" and effective_gui is None and enter_fn is None:
        try:
            import pyautogui

            pyautogui.FAILSAFE = True
            pyautogui.PAUSE = float(base_config.get("pause_seconds", 0.15))
            effective_gui = pyautogui
        except ImportError:
            effective_gui = None  # enter_* raises the clear error
    if effective_gui is not None:
        effective_gui = StopCheckingGui(effective_gui, stop_event)

    def guarded_confirm(prompt: str) -> str:
        if _stop_requested(stop_event):
            return "n"
        if confirm_fn is None:
            return "n"  # never auto-confirm a live-entry prompt
        return str(confirm_fn(prompt))

    enter = enter_fn or _default_enter
    for index, record in enumerate(grouped):
        if _stop_requested(stop_event):
            stopped = True
            break
        record_config = copy.deepcopy(base_config)
        if index > 0:
            # Countdown only before the first record; between records
            # the plan's pause_confirm already gates progress.
            record_config["start_delay_seconds"] = 0
        try:
            summary = enter(
                name, [record], record_config, target=target,
                confirm_fn=guarded_confirm, gui=effective_gui,
                checkpoint_path=checkpoint_path, report_path=None)
            batch = summary.get("results") or []
        except Exception as exc:  # e.g. uncalibrated config refusal
            batch = [{"index": index, "hash": "", "record": {},
                      "status": "failed", "message": str(exc)}]
            summary = {}
        for result in batch:
            result = dict(result)
            result["index"] = index
            results.append(result)
            if progress_cb is not None:
                progress_cb(len(results), total, result)
            if result.get("status") == "failed" and (
                    _stop_requested(stop_event)
                    or "emergency stop" in
                    str(result.get("message", "")).lower()):
                stopped = True
        if stopped:
            break
        if batch and batch[-1].get("status") == "failed" \
                and base_config.get("stop_on_error", True):
            break

    if report_path:
        from .entry import write_report

        write_report(report_path, results)
    return {
        "module": name,
        "total": total,
        "success": sum(1 for r in results if r["status"] == "success"),
        "failed": sum(1 for r in results if r["status"] == "failed"),
        "skipped": sum(1 for r in results if r["status"] == "skipped"),
        "stopped": stopped,
        "remaining": total - len(results),
        "results": results,
        "report_path": str(report_path) if report_path else None,
        "checkpoint_path": str(checkpoint_path) if checkpoint_path
        else None,
    }


# --------------------------------------------------------------------------
# Dashboard / reports / chat helpers
# --------------------------------------------------------------------------
def dashboard_status(settings: Settings | None = None,
                     profiles_dir: str | Path | None = None,
                     store: Any = None,
                     current_screen_size: Any = None) -> dict[str, Any]:
    """Status snapshot for the Dashboard tab (keys masked)."""
    from .calibrate import check_resolution
    from .setup_wizard import needs_setup

    current = settings or Settings.from_env()
    folder = profiles_dir or current.profiles_dir
    statuses = profile_status(folder)
    modules = []
    for name in MODULES:
        status = statuses[name]
        warning = ""
        if status.get("profile"):
            warning = check_resolution(
                status["profile"], current_screen_size)["warning"]
        modules.append({
            "module": name,
            "label_bn": MODULES[name].label_bn,
            "label_en": MODULES[name].label_en,
            "calibrated": bool(status["exists"]),
            "complete": bool(status["complete"]),
            "missing": status["missing"],
            "resolution_warning": warning,
            "error": status.get("error", ""),
        })
    audit: list[dict[str, Any]] = []
    if store is not None:
        try:
            audit = list(store.audit_entries(limit=10))
        except Exception:
            audit = []
    return {
        "version": __version__,
        "needs_setup": needs_setup(current),
        "gemini_key_set": current.has_gemini_key,
        "openrouter_key_set": current.has_openrouter_key,
        "gemini_key": current.masked(current.gemini_api_key),
        "openrouter_key": current.masked(current.openrouter_api_key),
        "gemini_model": current.gemini_model,
        "openrouter_model": current.openrouter_model,
        "provider": current.provider,
        "provider_order": list(current.provider_order),
        "language": current.language,
        "master_data_dir": current.master_data_dir,
        "profiles_dir": str(folder),
        "reports_dir": current.reports_dir,
        "modules": modules,
        "recent_audit": audit,
    }


def report_summary(path: str | Path) -> dict[str, Any]:
    """Status counts + preview rows from an entry report CSV."""
    target = Path(path)
    summary: dict[str, Any] = {"path": str(target), "name": target.name,
                               "total": 0, "statuses": {},
                               "preview": [], "error": ""}
    if not target.exists():
        summary["error"] = f"file not found: {target}"
        return summary
    try:
        with open(target, newline="", encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
    except (OSError, csv.Error) as exc:
        summary["error"] = str(exc)
        return summary
    summary["total"] = len(rows)
    for row in rows:
        status = str(row.get("status") or "unknown").strip() or "unknown"
        summary["statuses"][status] = summary["statuses"].get(status, 0) + 1
    summary["preview"] = rows[:10]
    return summary


def list_reports(reports_dir: str | Path,
                 limit: int = 50) -> list[dict[str, Any]]:
    """Report CSVs in a folder, newest first, with status counts."""
    folder = Path(reports_dir).expanduser()
    if not folder.is_dir():
        return []
    files = sorted(folder.glob("*.csv"),
                   key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
    reports = []
    for file in files:
        summary = report_summary(file)
        summary["modified"] = datetime.fromtimestamp(
            file.stat().st_mtime).isoformat(timespec="seconds")
        reports.append(summary)
    return reports


def open_report(path: str | Path,
                opener: Callable[[str], Any] | None = None) -> str:
    """Open a report with the OS default app (injectable for tests)."""
    target = str(Path(path).expanduser())
    if opener is not None:
        opener(target)
        return target
    if hasattr(os, "startfile"):  # Windows
        os.startfile(target)  # type: ignore[attr-defined]
    else:
        import subprocess
        import sys

        command = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([command, target])
    return target


def chat_prompt_with_memory(question: str,
                            memories: Iterable[dict[str, Any]] | None = None,
                            language: str = "bn") -> str:
    """Chat prompt carrying recent Store memory as context."""
    lang = normalize_language(language)
    lines = [
        "তুমি JARVIS, Jasmin-এর কম্পিউটার সহকারী। "
        + ("বাংলায় উত্তর দাও (technical শব্দ English-এ চলবে)।"
           if lang == "bn" else "Answer in English.")
    ]
    memory_lines = [str(m.get("text", "")).strip()
                    for m in (memories or []) if str(m.get("text", ""))
                    .strip()]
    if memory_lines:
        lines.append("\nমনে রাখা তথ্য / Remembered context:")
        lines.extend(f"- {text}" for text in memory_lines[:10])
    lines.append(f"\nপ্রশ্ন / Question: {question.strip()}")
    return "\n".join(lines)


def ask_chat(question: str,
             settings: Settings | None = None,
             router: Any = None,
             store: Any = None,
             use_memory: bool = True) -> str:
    """Ask the LLM router with Store memory context (injectable router).

    The provider order's head is passed explicitly; the router falls
    back to the other provider on failure.
    """
    if not str(question or "").strip():
        raise GuiError("প্রশ্ন খালি / question is empty")
    current = settings or Settings.from_env()
    memories: list[dict[str, Any]] = []
    if use_memory and store is not None:
        try:
            memories = list(store.recall(limit=10))
        except Exception:
            memories = []
    prompt = chat_prompt_with_memory(question, memories, current.language)
    if router is None:
        from .llm import LLMRouter

        router = LLMRouter(current)
    reply = router.ask(prompt, provider=current.primary_provider)
    if store is not None:
        try:
            store.audit("gui_chat", str(question)[:200])
        except Exception:
            pass
    return str(reply)


def run_connection_test(settings: Settings | None = None,
                        router: Any = None) -> dict[str, Any]:
    """Test Gemini/OpenRouter connections (Settings tab button).

    Delegates to ``LLMRouter.test_connection``: each provider is
    pinged in isolation, trying its fallback models (Gemini flash
    fallbacks on 404, OpenRouter free models on 402). Returns the
    router's result dict; messages are Bengali-first, keys never
    appear. ``router`` is injectable for tests.
    """
    current = settings or Settings.from_env()
    if router is None:
        import dataclasses

        from .llm import LLMRouter

        probe = dataclasses.replace(
            current, request_timeout=min(current.request_timeout, 30))
        router = LLMRouter(probe)
    return router.test_connection()


def format_connection_test(result: dict[str, Any] | None) -> str:
    """Bengali-first display lines for a connection-test result."""
    if not result:
        return "সংযোগ পরীক্ষা করা যায়নি / connection test failed"
    providers = result.get("providers") or {
        name: value for name, value in result.items()
        if isinstance(value, dict)}
    lines: list[str] = []
    for name in ("gemini", "openrouter"):
        outcome = providers.get(name)
        if not isinstance(outcome, dict):
            continue
        mark = "✓" if outcome.get("ok") else "✗"
        lines.append(f"{mark} {name}: {outcome.get('message', '')}")
        for warning in outcome.get("warnings") or []:
            lines.append(f"  ⚠ {warning}")
    if result.get("working_provider"):
        lines.append(
            f"কাজ করা provider: {result['working_provider']} "
            f"(মডেল: {result.get('working_model')}) / working "
            "provider+model")
    elif lines:
        lines.append(
            "কোনো provider-ই কাজ করেনি — উপরের বার্তা দেখে key/মডেল/"
            "ক্রেডিট ঠিক করুন। / No provider worked; fix key, model "
            "or credits as above.")
    return "\n".join(lines)



# --------------------------------------------------------------------------
# Tkinter interface (lazy: only constructed by run_gui)
# --------------------------------------------------------------------------
class JarvisGui:
    """The Tkinter application. Construct via :func:`run_gui`."""

    def __init__(self, root: Any, settings: Settings | None = None,
                 env_path: str | Path | None = None,
                 store_path: str | Path | None = None,
                 ui_state_path: str | Path | None = None):
        import tkinter as tk
        from tkinter import scrolledtext, ttk

        self.tk = tk
        self.ttk = ttk
        self.scrolledtext = scrolledtext
        self.root = root
        self.settings = settings or Settings.from_env()
        self.lang = self.settings.language
        self.env_path = env_path
        self.store_path = store_path
        self._store: Any = None
        self.log = LogBuffer()
        self.ui_queue: queue.Queue = queue.Queue()
        self.confirm_bridge = ConfirmBridge()
        self._log_shown = 0
        self.stop_event = threading.Event()
        self.entry_running = False
        # Data-entry state
        self.records: list[dict[str, Any]] = []
        self.columns: list[str] = []
        self.report: dict[str, Any] | None = None
        self.grouped: list[dict[str, Any]] = []
        self.source_meta: dict[str, Any] = {}
        self.source_path = ""
        self.master_vars: dict[str, Any] = {}
        # Responsive UI state: panel collapse, theme, font scale, window
        # geometry and sash positions persist in ~/.jarvis/ui_state.json
        # (next to the store DB when one is given, e.g. in tests).
        if ui_state_path is None and store_path is not None:
            ui_state_path = Path(store_path).parent / "ui_state.json"
        self.ui_state = UiStateStore(ui_state_path)
        self.theme_name = self.ui_state.theme
        self.font_scale = self.ui_state.font_scale
        self.reduced_motion = bool(
            self.settings.avatar_reduced_motion or reduced_motion_env())
        self.panels: dict[str, PanelGroup] = {}
        self._scrollables: list[ScrollableFrame] = []
        self._text_widgets: list[Any] = []
        self._wrap_labels: list[tuple[Any, int]] = []
        self._scaled_labels: list[tuple[Any, int, str]] = []
        self._avatar_base_sizes: dict[str, int] = {}
        self._layout_mode: str | None = None
        self._configure_after: str | None = None
        self.entry_log_text: Any = None
        self.entry_log_panel: CollapsiblePanel | None = None

        root.title(f"JARVIS v{__version__} — Troyee ডেটা এন্ট্রি সহকারী")
        root.geometry(self.ui_state.window_geometry or "1180x780")
        self.avatars: dict[str, Any] = {}
        self.floating_avatar: Any = None
        self.avatar_state = "waking"
        try:
            from .avatar import set_window_icon

            set_window_icon(root)
        except Exception:
            pass
        root.minsize(*MIN_WINDOW_SIZE)
        root.rowconfigure(1, weight=1)
        root.columnconfigure(0, weight=1)
        self._apply_style()
        self._build_header()
        paned = ttk.PanedWindow(root, orient="vertical")
        self.paned = paned
        paned.pack(fill="both", expand=True, padx=SPACING["md"],
                   pady=SPACING["sm"])
        self.notebook = ttk.Notebook(paned)
        paned.add(self.notebook, weight=4)
        log_panel = CollapsiblePanel(
            paned, label("log", self.lang), key="main.log",
            store=self.ui_state, theme=self.theme_name,
            font_scale=self.font_scale,
            animate=not self.reduced_motion,
            reduced_motion=self.reduced_motion, body_expand=True)
        self.panels.setdefault("main", PanelGroup("main")).add(log_panel)
        self.log_panel = log_panel
        paned.add(log_panel.frame, weight=1)
        self.log_text = self._make_text(log_panel.body, height=6,
                                        expand=True)
        paned.bind("<ButtonRelease-1>",
                   lambda _e: self._persist_sash())
        self.status_var = tk.StringVar(value=label("ready", self.lang))
        status_label = ttk.Label(root, textvariable=self.status_var,
                                 wraplength=1100, justify="left")
        status_label.pack(fill="x", padx=SPACING["md"],
                          pady=(0, SPACING["sm"]))
        self._wrap_labels.append((status_label, 32))

        self._build_dashboard_tab()
        self._build_chat_tab()
        self._build_data_entry_tab()
        self._build_calibration_tab()
        self._build_settings_tab()
        self._build_memory_tab()
        self._build_reminders_tab()
        self._build_reports_tab()
        self._build_help_tab()
        self.refresh_dashboard()
        self.refresh_memory()
        self.refresh_reminders()
        self.refresh_reports()
        self.load_calibration_form()
        self._sync_floating_avatar()
        self.set_avatar_state("waking")
        self._wake_after = root.after(
            2600, lambda: self.set_avatar_state("idle")
            if self.avatar_state == "waking" else None)
        self.log.append("JARVIS GUI চালু হয়েছে / GUI started")
        root.bind("<Configure>", self._on_root_configure)
        root.after_idle(self._restore_layout)
        self._poll_after = root.after(120, self._poll)
        root.protocol("WM_DELETE_WINDOW", self._on_close)

    # -- plumbing ---------------------------------------------------------
    # -- Responsive layout / theme -------------------------------------
    def _apply_style(self) -> None:
        """Apply the persisted theme + font scale to every widget."""
        style = self.ttk.Style(self.root)
        # clam honours explicit colours on every platform (vista does
        # not), which the dark theme needs.
        for theme in ("clam", "default"):
            if theme in style.theme_names():
                style.theme_use(theme)
                break
        colors = palette(self.theme_name)
        size = scaled_font_size(10, self.font_scale)
        # Segoe UI on Windows falls back to Nirmala UI for Bengali.
        font = ("Segoe UI", size)
        bold = ("Segoe UI", size, "bold")
        try:
            self.root.configure(background=colors["bg"])
        except Exception:
            pass
        self.root.option_add("*Font", font)
        try:
            from tkinter import font as tkfont

            for name, base in (("TkDefaultFont", 10), ("TkTextFont", 10),
                               ("TkHeadingFont", 10), ("TkMenuFont", 10)):
                tkfont.nametofont(name).configure(
                    family="Segoe UI",
                    size=scaled_font_size(base, self.font_scale))
        except Exception:
            pass
        style.configure(".", font=font, background=colors["bg"],
                        foreground=colors["text"])
        style.configure("TFrame", background=colors["bg"])
        style.configure("TLabel", background=colors["bg"],
                        foreground=colors["text"])
        style.configure("TButton", background=colors["surface_alt"],
                        foreground=colors["text"],
                        padding=(SPACING["md"], SPACING["sm"]))
        style.map("TButton",
                  background=[("active", colors["selection_bg"]),
                              ("disabled", colors["surface"])],
                  foreground=[("disabled", colors["muted"])])
        style.configure("TEntry", fieldbackground=colors["entry_bg"],
                        foreground=colors["text"],
                        insertcolor=colors["text"])
        style.configure("TCombobox", fieldbackground=colors["entry_bg"],
                        foreground=colors["text"])
        style.map("TCombobox",
                  fieldbackground=[("readonly", colors["entry_bg"])],
                  foreground=[("readonly", colors["text"])])
        style.configure("TCheckbutton", background=colors["bg"],
                        foreground=colors["text"])
        style.configure("TRadiobutton", background=colors["bg"],
                        foreground=colors["text"])
        style.configure("TLabelframe", background=colors["bg"],
                        bordercolor=colors["border"])
        style.configure("TLabelframe.Label", background=colors["bg"],
                        foreground=colors["text"], font=bold)
        style.configure("TNotebook", background=colors["bg"],
                        bordercolor=colors["border"])
        style.configure("TNotebook.Tab", background=colors["surface_alt"],
                        foreground=colors["text"],
                        padding=(SPACING["lg"], SPACING["sm"]))
        style.map("TNotebook.Tab",
                  background=[("selected", colors["surface"])],
                  foreground=[("selected", colors["text"])])
        style.configure("Treeview", background=colors["surface"],
                        fieldbackground=colors["surface"],
                        foreground=colors["text"],
                        rowheight=max(20, int(24 * self.font_scale)))
        style.map("Treeview",
                  background=[("selected", colors["selection_bg"])],
                  foreground=[("selected", colors["text"])])
        style.configure("Treeview.Heading",
                        background=colors["surface_alt"],
                        foreground=colors["text"], font=bold)
        style.configure("TScrollbar", background=colors["surface_alt"],
                        troughcolor=colors["bg"])
        style.configure("TProgressbar", background=colors["accent"],
                        troughcolor=colors["surface_alt"])
        style.configure("TScale", background=colors["bg"])
        style.configure("TSpinbox", fieldbackground=colors["entry_bg"],
                        foreground=colors["text"])
        style.configure("Header.TLabel",
                        font=("Segoe UI",
                              scaled_font_size(16, self.font_scale),
                              "bold"),
                        foreground=colors["header_text"],
                        background=colors["header_bg"])
        style.configure("HeaderSub.TLabel", font=font,
                        foreground=colors["header_sub"],
                        background=colors["header_bg"])
        style.configure("Warn.TLabel", foreground=colors["warn"],
                        background=colors["bg"])
        # Already-built widgets that ttk styles cannot reach.
        header = getattr(self, "header_frame", None)
        if header is not None:
            try:
                header.configure(background=colors["header_bg"])
                self.header_controls.configure(
                    background=colors["header_bg"])
                avatar = getattr(self, "avatars", {}).get("header")
                if avatar is not None:
                    avatar.canvas.configure(
                        background=colors["header_bg"])
            except Exception:
                pass
        for widget in list(getattr(self, "_text_widgets", [])):
            self._theme_text(widget, colors)
        for group in list(getattr(self, "panels", {}).values()):
            for panel in group.panels:
                panel.apply_theme(self.theme_name, self.font_scale)
        for scrollable in list(getattr(self, "_scrollables", [])):
            scrollable.apply_theme(self.theme_name)
        for widget, base, weight in list(
                getattr(self, "_scaled_labels", [])):
            try:
                widget.configure(font=(
                    "Segoe UI", scaled_font_size(base, self.font_scale),
                    weight) if weight else
                    ("Segoe UI", scaled_font_size(base, self.font_scale)))
            except Exception:
                pass
        button = getattr(self, "theme_btn", None)
        if button is not None:
            button.configure(text=self._theme_button_text())
        theme_var = getattr(self, "appearance_theme_var", None)
        if theme_var is not None:
            theme_var.set("Dark / ডার্ক" if self.theme_name == "dark"
                          else "Light / লাইট")
        font_var = getattr(self, "appearance_font_var", None)
        if font_var is not None:
            font_var.set(int(round(self.font_scale * 100)))

    def _theme_text(self, widget: Any,
                    colors: dict[str, str] | None = None) -> None:
        colors = colors or palette(self.theme_name)
        try:
            widget.configure(
                background=colors["surface"], foreground=colors["text"],
                insertbackground=colors["text"],
                selectbackground=colors["selection_bg"],
                selectforeground=colors["text"],
                font=("Segoe UI", scaled_font_size(10, self.font_scale)))
        except Exception:
            pass

    def _theme_button_text(self) -> str:
        return ("☀ লাইট / Light" if self.theme_name == "dark"
                else "🌙 ডার্ক / Dark")

    def set_theme(self, name: str) -> None:
        self.theme_name = self.ui_state.set_theme(name)
        self._apply_style()
        self.log.append(f"থিম / theme: {self.theme_name}")

    def toggle_theme(self) -> None:
        self.set_theme("light" if self.theme_name == "dark" else "dark")

    def set_font_scale(self, scale: Any) -> None:
        self.font_scale = self.ui_state.set_font_scale(scale)
        self._apply_style()

    def adjust_font(self, steps: int) -> None:
        self.set_font_scale(clamp_font_scale(
            self.font_scale + steps * 0.10))

    def _build_header(self) -> None:
        tk, ttk = self.tk, self.ttk
        colors = palette(self.theme_name)
        header = tk.Frame(self.root, background=colors["header_bg"])
        header.pack(fill="x")
        self.header_frame = header
        self._add_avatar(header, "header", 54,
                         background=colors["header_bg"],
                         side="left", padx=(SPACING["lg"], SPACING["xs"]),
                         pady=SPACING["sm"])
        ttk.Label(header, text="JARVIS", style="Header.TLabel").pack(
            side="left", padx=SPACING["md"], pady=SPACING["md"])
        controls = tk.Frame(header, background=colors["header_bg"])
        self.header_controls = controls
        controls.pack(side="right", padx=SPACING["md"],
                      pady=SPACING["sm"])
        # Header controls sit on the navy header in both themes.
        self.theme_btn = ttk.Button(controls,
                                    text=self._theme_button_text(),
                                    command=self.toggle_theme)
        self.theme_btn.pack(side="left", padx=SPACING["xs"])
        ttk.Button(controls, text="A−", width=3,
                   command=lambda: self.adjust_font(-1)).pack(
                       side="left", padx=SPACING["xs"])
        ttk.Button(controls, text="A+", width=3,
                   command=lambda: self.adjust_font(1)).pack(
                       side="left", padx=SPACING["xs"])
        self.header_status = ttk.Label(header, text="",
                                       style="HeaderSub.TLabel")
        self.header_status.pack(side="left", padx=SPACING["sm"])

    # -- shared responsive builders --------------------------------------
    def _panel(self, parent: Any, tab_key: str, panel_key: str,
               title: str, *, expanded: bool = True,
               expand: bool = False) -> CollapsiblePanel:
        panel = CollapsiblePanel(
            parent, title, key=f"{tab_key}.{panel_key}",
            expanded=expanded, store=self.ui_state,
            theme=self.theme_name, font_scale=self.font_scale,
            animate=not self.reduced_motion,
            reduced_motion=self.reduced_motion, body_expand=expand)
        panel.pack(fill="both", expand=expand, padx=SPACING["sm"],
                   pady=SPACING["sm"])
        self.panels.setdefault(tab_key, PanelGroup(tab_key)).add(panel)
        return panel

    def _panel_toolbar(self, parent: Any, tab_key: str) -> Any:
        group = self.panels.setdefault(tab_key, PanelGroup(tab_key))
        bar = group.toolbar(
            parent,
            expand_text=f"{label('expand_all', self.lang)} / Expand all",
            collapse_text=f"{label('collapse_all', self.lang)} / "
                          "Collapse all")
        bar.pack(fill="x", padx=SPACING["sm"],
                 pady=(SPACING["sm"], 0))
        return bar

    def _make_text(self, parent: Any, *, height: int = 10,
                   expand: bool = False,
                   state: str = "disabled") -> Any:
        widget = self.scrolledtext.ScrolledText(
            parent, height=height, wrap="word", state=state)
        widget.pack(fill="both", expand=expand, padx=SPACING["sm"],
                    pady=SPACING["sm"])
        self._text_widgets.append(widget)
        self._theme_text(widget)
        return widget

    def _make_tree(self, parent: Any,
                   columns: list[tuple[str, str, int, bool]], *,
                   height: int | None = None,
                   expand: bool = False) -> Any:
        holder = self.ttk.Frame(parent)
        holder.pack(fill="both", expand=expand, padx=SPACING["sm"],
                    pady=SPACING["sm"])
        tree = self.ttk.Treeview(
            holder, columns=[c[0] for c in columns], show="headings",
            height=height) if height else self.ttk.Treeview(
                holder, columns=[c[0] for c in columns], show="headings")
        add_tree_scrollbars(holder, tree, columns=columns)
        return tree

    def _wrap_label(self, parent: Any, text: str, *,
                    margin: int = 64, **kwargs: Any) -> Any:
        widget = self.ttk.Label(parent, text=text, wraplength=1100,
                                justify="left", **kwargs)
        self._wrap_labels.append((widget, margin))
        return widget

    def _scaled_label(self, parent: Any, text: str, base: int, *,
                      weight: str = "", **kwargs: Any) -> Any:
        widget = self.tk.Label(
            parent, text=text,
            font=("Segoe UI", scaled_font_size(base, self.font_scale),
                  weight) if weight else
            ("Segoe UI", scaled_font_size(base, self.font_scale)),
            **kwargs)
        self._scaled_labels.append((widget, base, weight))
        return widget

    # -- window geometry / sash / narrow-wide adaptation ------------------
    def _restore_layout(self) -> None:
        sash = self.ui_state.sash_position("main")
        try:
            if sash:
                self.paned.sashpos(0, sash)
            elif self.paned.winfo_height() > 200:
                # First run: tabs get ~72%, log panel the rest.
                self.paned.sashpos(
                    0, int(self.paned.winfo_height() * 0.72))
        except Exception:
            pass
        try:
            self._apply_layout_mode(self.root.winfo_width())
        except Exception:
            pass

    def _persist_sash(self) -> None:
        try:
            self.ui_state.set_sash_position("main",
                                            self.paned.sashpos(0))
        except Exception:
            pass

    def _on_root_configure(self, event: Any) -> None:
        if event.widget is not self.root:
            return
        width = int(getattr(event, "width", 0) or 0)
        if width > 1:
            for widget, margin in list(self._wrap_labels):
                try:
                    widget.configure(
                        wraplength=max(240, width - margin))
                except Exception:
                    pass
            if layout_mode(width) != self._layout_mode:
                self._apply_layout_mode(width)
        if self._configure_after:
            try:
                self.root.after_cancel(self._configure_after)
            except Exception:
                pass
        # Debounced persistence (UI thread only, via after()).
        self._configure_after = self.root.after(
            300, self._persist_window_state)

    def _persist_window_state(self) -> None:
        self._configure_after = None
        try:
            if self.root.state() == "normal":
                self.ui_state.set_window_geometry(self.root.geometry())
        except Exception:
            pass
        self._persist_sash()

    def _apply_layout_mode(self, width: int) -> None:
        """Narrow (<900px): stack/shrink. Wide: roomier avatar."""
        mode = layout_mode(width)
        self._layout_mode = mode
        narrow = mode == "narrow"
        status = getattr(self, "header_status", None)
        if status is not None:
            try:
                if narrow:
                    status.pack_forget()
                elif not status.winfo_ismapped():
                    status.pack(side="left", padx=SPACING["sm"])
            except Exception:
                pass
        for name, widget in list(getattr(self, "avatars", {}).items()):
            base = self._avatar_base_sizes.get(name)
            if not base:
                continue
            target = avatar_size_for_width(base, width)
            try:
                if int(getattr(widget, "size", target)) != target:
                    widget.size = target
                    widget.canvas.configure(width=target, height=target)
                    draw = getattr(widget, "_draw", None)
                    if callable(draw):
                        draw()
            except Exception:
                pass

    # -- Avatar -------------------------------------------------------------
    def _add_avatar(self, parent: Any, name: str, size: int,
                    background: str = "#0b1626", **pack_kw: Any) -> Any:
        try:
            from .avatar import AvatarWidget

            widget = AvatarWidget(
                parent, size=size,
                settings=self.settings.avatar_settings,
                background=background)
            widget.pack(**pack_kw)
            self._avatar_base_sizes[name] = int(size)
            widget.set_state(self.avatar_state)
            self.avatars[name] = widget
            return widget
        except Exception:
            return None

    def set_avatar_state(self, state: str,
                         progress: float | None = None) -> None:
        """Drive every avatar (header/dashboard/chat/entry/floating)."""
        self.avatar_state = state
        for widget in list(self.avatars.values()):
            try:
                widget.set_state(state)
                if progress is not None:
                    widget.set_progress(progress)
            except Exception:
                pass
        if self.floating_avatar is not None:
            try:
                self.floating_avatar.set_state(state)
            except Exception:
                pass
        label_widget = getattr(self, "avatar_state_label", None)
        if label_widget is not None:
            try:
                from .avatar import STATE_META

                meta = STATE_META[state]
                label_widget.configure(
                    text=f"JARVIS — {meta['bn']} / {meta['en']}")
            except Exception:
                pass

    def _sync_floating_avatar(self) -> None:
        want = bool(self.settings.avatar_floating)
        if want and self.floating_avatar is None:
            try:
                from .avatar import FloatingAvatar

                self.floating_avatar = FloatingAvatar(
                    self.root, settings=self.settings.avatar_settings,
                    on_open=self._floating_open,
                    on_voice=self._floating_voice,
                    on_reminders=self._floating_reminders,
                    on_exit=self._on_close)
                self.floating_avatar.set_state(self.avatar_state)
            except Exception:
                self.floating_avatar = None
        elif not want and self.floating_avatar is not None:
            self.floating_avatar.destroy()
            self.floating_avatar = None
        elif want and self.floating_avatar is not None:
            self.floating_avatar.show()

    def _floating_open(self) -> None:
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except Exception:
            pass

    def _floating_voice(self) -> None:
        self._floating_open()
        self.set_avatar_state("listening")
        self.status_var.set("ভয়েস নির্দেশের জন্য প্রস্তুত / "
                            "Ready for a voice command")
        self.root.after(4000, lambda: self.set_avatar_state("idle")
                        if self.avatar_state == "listening" else None)

    def _floating_reminders(self) -> None:
        self._floating_open()
        for index in range(self.notebook.index("end")):
            if "রিমাইন্ডার" in self.notebook.tab(index, "text") or \
                    "Reminders" in self.notebook.tab(index, "text"):
                self.notebook.select(index)
                break

    def _tab(self, key: str) -> Any:
        """Notebook tab whose content scrolls when it outgrows the
        window (collapsed/expanded panels, narrow widths, big fonts)."""
        frame = self.ttk.Frame(self.notebook)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.notebook.add(frame, text=label(key, self.lang))
        scrollable = ScrollableFrame(frame, theme=self.theme_name)
        scrollable.grid(row=0, column=0, sticky="nsew")
        scrollable.inner.configure(padding=SPACING["sm"])
        self._scrollables.append(scrollable)
        return scrollable.inner

    @property
    def store(self) -> Any:
        if self._store is None:
            from .store import Store

            self._store = Store(self.store_path) if self.store_path \
                else Store()
        return self._store

    def _on_close(self) -> None:
        self._persist_window_state()
        self.stop_event.set()
        for after_id in (getattr(self, "_poll_after", None),
                         getattr(self, "_wake_after", None),
                         getattr(self, "_configure_after", None)):
            if after_id:
                try:
                    self.root.after_cancel(after_id)
                except Exception:
                    pass
        for widget in list(getattr(self, "avatars", {}).values()):
            try:
                widget.destroy()
            except Exception:
                pass
        if getattr(self, "floating_avatar", None) is not None:
            try:
                self.floating_avatar.destroy()
            except Exception:
                pass
            self.floating_avatar = None
        if self._store is not None:
            try:
                self._store.close()
            except Exception:
                pass
        self.root.destroy()

    def _poll(self) -> None:
        # Worker-thread callbacks
        while True:
            try:
                callback = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                callback()
            except Exception as exc:  # keep the UI alive
                self.log.append(f"UI callback error: {exc}", "error")
        # Confirm prompts from the entry worker
        request = self.confirm_bridge.poll_request()
        if request is not None:
            from tkinter import messagebox

            answer = messagebox.askyesno(
                "JARVIS — নিশ্চিত করুন / Confirm", request["prompt"],
                parent=self.root)
            self.confirm_bridge.respond(request, answer)
            self.log.append(f"Confirm: {request['prompt'][:80]} -> "
                            f"{'yes' if answer else 'no'}")
        # Log panel
        lines = self.log.lines()
        if len(lines) != self._log_shown:
            self._log_shown = len(lines)
            text = "\n".join(lines)
            for widget in (self.log_text, self.entry_log_text):
                if widget is None:
                    continue
                widget.configure(state="normal")
                widget.delete("1.0", "end")
                widget.insert("end", text)
                widget.see("end")
                widget.configure(state="disabled")
        self._poll_after = self.root.after(120, self._poll)

    def _run_thread(self, work: Callable[[], Any],
                    on_done: Callable[[Any, Exception | None], None]) \
            -> None:
        def runner() -> None:
            try:
                result, error = work(), None
            except Exception as exc:
                result, error = None, exc
            self.ui_queue.put(lambda: on_done(result, error))

        threading.Thread(target=runner, daemon=True).start()

    def _error(self, exc: Exception) -> None:
        from tkinter import messagebox

        self.log.append(str(exc), "error")
        self.set_avatar_state("error")
        messagebox.showerror("JARVIS", str(exc), parent=self.root)

    # -- Dashboard ----------------------------------------------------------
    def _build_dashboard_tab(self) -> None:
        tk, ttk = self.tk, self.ttk
        tab = self._tab("dashboard")
        bar = self._panel_toolbar(tab, "dashboard")
        ttk.Button(bar, text=label("refresh", self.lang),
                   command=self.refresh_dashboard).pack(
                       side="right", padx=SPACING["xs"])
        colors = palette(self.theme_name)
        hero = tk.Frame(tab, background=colors["hero_bg"])
        hero.pack(fill="x", padx=SPACING["sm"], pady=SPACING["sm"])
        self._add_avatar(hero, "dashboard",
                         self.settings.avatar_size,
                         background=colors["hero_bg"], side="left",
                         padx=SPACING["xl"], pady=SPACING["md"])
        hero_text = tk.Frame(hero, background=colors["hero_bg"])
        hero_text.pack(side="left", fill="x", expand=True,
                       padx=SPACING["md"], pady=SPACING["md"], anchor="w")
        self._scaled_label(
            hero_text, "JARVIS", 26, weight="bold",
            foreground=colors["hero_text"],
            background=colors["hero_bg"]).pack(anchor="w")
        self.avatar_state_label = self._scaled_label(
            hero_text, "JARVIS — প্রস্তুত / Ready", 12,
            foreground=colors["hero_sub"],
            background=colors["hero_bg"])
        self.avatar_state_label.pack(anchor="w", pady=SPACING["xs"])
        subtitle = self._scaled_label(
            hero_text,
            "Troyee ডেটা এন্ট্রি সহকারী — Purchase, Sales, "
            "Payment, Receipt, Journal, Contra", 10,
            foreground=colors["hero_sub"],
            background=colors["hero_bg"], wraplength=640,
            justify="left")
        subtitle.pack(anchor="w", fill="x")
        self._wrap_labels.append((subtitle, 320))
        status_panel = self._panel(
            tab, "dashboard", "status",
            "অবস্থা / Status (version, keys, folders)")
        self.dashboard_text = self._make_text(status_panel.body,
                                              height=9)
        modules_panel = self._panel(
            tab, "dashboard", "modules",
            "মডিউল ক্যালিব্রেশন / Module calibration")
        self.dashboard_modules = self._make_tree(
            modules_panel.body,
            [("module", "মডিউল / Module", 210, False),
             ("status", "অবস্থা / Status", 170, False),
             ("missing", "বাকি / Missing", 640, True)], height=7)
        audit_panel = self._panel(
            tab, "dashboard", "recent",
            "সাম্প্রতিক কাজ / Recent activity", expand=True)
        self.dashboard_audit = self._make_text(audit_panel.body,
                                               height=8, expand=True)

    def refresh_dashboard(self) -> None:
        try:
            status = dashboard_status(self.settings, store=self.store)
        except Exception as exc:
            self.log.append(f"dashboard: {exc}", "error")
            return
        lang = self.lang
        lines = [
            f"JARVIS v{status['version']} | ভাষা/Language: "
            f"{status['language']} | Provider order: "
            f"{' → '.join(status['provider_order'])}",
            f"Gemini key: {status['gemini_key']} "
            f"(model {status['gemini_model']})",
            f"OpenRouter key: {status['openrouter_key']} "
            f"(model {status['openrouter_model']})",
            f"Master data: {status['master_data_dir']}",
            f"Calibration profiles: {status['profiles_dir']}",
            f"Reports: {status['reports_dir']}",
        ]
        if status["needs_setup"]:
            lines.append("⚠ API key বসানো নেই — Settings ট্যাব থেকে বসান। "
                         "ডেটা এন্ট্রি key ছাড়াও চলবে। / No API key yet; "
                         "add one in Settings (data entry works without).")
        self.dashboard_text.configure(state="normal")
        self.dashboard_text.delete("1.0", "end")
        self.dashboard_text.insert("end", "\n".join(lines))
        self.dashboard_text.configure(state="disabled")
        self.dashboard_modules.delete(
            *self.dashboard_modules.get_children())
        for module in status["modules"]:
            state = ("✓ সম্পূর্ণ / complete" if module["complete"]
                     else "… অসম্পূর্ণ / incomplete"
                     if module["calibrated"] else "✗ করা হয়নি / not done")
            missing = ", ".join(module["missing"])
            if module["resolution_warning"]:
                missing = (missing + " | " if missing else "") \
                    + module["resolution_warning"]
            self.dashboard_modules.insert(
                "", "end", values=(
                    module_label(module["module"], lang), state, missing))
        self.dashboard_audit.configure(state="normal")
        self.dashboard_audit.delete("1.0", "end")
        for entry in status["recent_audit"]:
            self.dashboard_audit.insert(
                "end", f"{entry.get('created_at', '')}  "
                       f"{entry.get('action', '')}  "
                       f"{entry.get('detail', '')}\n")
        self.dashboard_audit.configure(state="disabled")
        self.header_status.configure(
            text=f"v{status['version']} | "
                 f"{' → '.join(status['provider_order'])} | "
                 f"{status['language']}")

    # -- Chat ---------------------------------------------------------------
    def _build_chat_tab(self) -> None:
        tk, ttk = self.tk, self.ttk
        tab = self._tab("chat")
        self._panel_toolbar(tab, "chat")
        colors = palette(self.theme_name)
        chat_head = tk.Frame(tab, background=colors["hero_bg"])
        chat_head.pack(fill="x", padx=SPACING["sm"], pady=SPACING["sm"])
        self._add_avatar(chat_head, "chat", 64,
                         background=colors["hero_bg"],
                         side="left", padx=SPACING["md"],
                         pady=SPACING["sm"])
        self._scaled_label(
            chat_head, "JARVIS-এর সঙ্গে কথা বলুন / Talk to JARVIS", 13,
            weight="bold", foreground=colors["hero_text"],
            background=colors["hero_bg"], wraplength=640,
            justify="left").pack(side="left", fill="x", expand=True,
                                 padx=SPACING["md"])
        history_panel = self._panel(
            tab, "chat", "history", "কথোপকথন / Conversation history",
            expand=True)
        self.chat_out = self._make_text(history_panel.body, height=18,
                                        expand=True)
        self._chat_append("JARVIS প্রস্তুত। বাংলায় বা English-এ জিজ্ঞেস "
                          "করুন। / Ask in Bengali or English.\n")
        memory_panel = self._panel(
            tab, "chat", "memory", "মেমোরি প্রসঙ্গ / Memory context")
        self.chat_memory_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            memory_panel.body,
            text="মেমোরি ব্যবহার / Use memory (Memory ট্যাবের তথ্য "
                 "উত্তরে কাজে লাগবে)",
            variable=self.chat_memory_var).pack(
                anchor="w", padx=SPACING["md"], pady=SPACING["xs"])
        self._wrap_label(
            memory_panel.body,
            "চালু থাকলে সংরক্ষিত মেমোরি থেকে প্রাসঙ্গিক তথ্য উত্তরে "
            "যোগ হয়। বন্ধ করলে শুধু এই প্রশ্নের উত্তর আসবে। / When "
            "on, relevant saved memories are added to the prompt."
            ).pack(anchor="w", fill="x", padx=SPACING["md"],
                   pady=SPACING["xs"])
        ttk.Button(memory_panel.body,
                   text="কথোপকথন মুছুন / Clear conversation",
                   command=self._clear_chat).pack(
                       anchor="w", padx=SPACING["md"],
                       pady=SPACING["sm"])
        row = ttk.Frame(tab)
        row.pack(fill="x", padx=SPACING["sm"], pady=SPACING["sm"])
        row.columnconfigure(0, weight=1)
        self.chat_entry = ttk.Entry(row)
        self.chat_entry.grid(row=0, column=0, sticky="ew")
        self.chat_entry.bind("<Return>", lambda _e: self._send_chat())
        self.chat_send_btn = ttk.Button(
            row, text=label("send", self.lang), command=self._send_chat)
        self.chat_send_btn.grid(row=0, column=1,
                                padx=(SPACING["sm"], 0))

    def _clear_chat(self) -> None:
        self.chat_out.configure(state="normal")
        self.chat_out.delete("1.0", "end")
        self.chat_out.configure(state="disabled")
        self._chat_append("JARVIS প্রস্তুত। বাংলায় বা English-এ জিজ্ঞেস "
                          "করুন। / Ask in Bengali or English.\n")

    def _chat_append(self, text: str) -> None:
        self.chat_out.configure(state="normal")
        self.chat_out.insert("end", text)
        self.chat_out.see("end")
        self.chat_out.configure(state="disabled")

    def _send_chat(self) -> None:
        question = self.chat_entry.get().strip()
        if not question:
            return
        self.chat_entry.delete(0, "end")
        self._chat_append(f"\nআপনি: {question}\n")
        self.set_avatar_state("thinking")
        self.chat_send_btn.configure(state="disabled")
        settings, store = self.settings, self.store
        use_memory = bool(self.chat_memory_var.get())

        def work() -> str:
            return ask_chat(question, settings=settings, store=store,
                            use_memory=use_memory)

        def done(reply: Any, error: Exception | None) -> None:
            self.chat_send_btn.configure(state="normal")
            if error is not None:
                self._chat_append(f"JARVIS: ⚠ {error}\n")
                self.log.append(f"chat: {error}", "error")
                self.set_avatar_state("error")
            else:
                self._chat_append(f"JARVIS: {reply}\n")
                self.set_avatar_state("speaking")

        self._run_thread(work, done)

    # -- Data Entry -----------------------------------------------------------
    def _module_choices(self) -> tuple[list[str], dict[str, str]]:
        labels = [module_label(name, self.lang) for name in MODULES]
        return labels, {module_label(name, self.lang): name
                        for name in MODULES}

    def _selected_module(self, var: Any) -> str:
        _labels, mapping = self._module_choices()
        return mapping.get(var.get(), "purchase")

    def _build_data_entry_tab(self) -> None:
        tk, ttk = self.tk, self.ttk
        tab = self._tab("data_entry")
        self._panel_toolbar(tab, "data_entry")

        # -- file selection ---------------------------------------------
        file_panel = self._panel(
            tab, "data_entry", "file",
            "ফাইল ও মডিউল / Source file & module")
        controls = ttk.Frame(file_panel.body)
        controls.pack(fill="x", padx=SPACING["sm"], pady=SPACING["sm"])
        controls.columnconfigure(1, weight=1)
        controls.columnconfigure(3, weight=2)
        labels, _mapping = self._module_choices()
        ttk.Label(controls, text=label("module", self.lang)).grid(
            row=0, column=0, sticky="w", pady=SPACING["xs"])
        self.entry_module_var = tk.StringVar(value=labels[0])
        module_box = ttk.Combobox(controls,
                                  textvariable=self.entry_module_var,
                                  values=labels, state="readonly",
                                  width=24)
        module_box.grid(row=0, column=1, sticky="ew",
                        padx=SPACING["sm"], pady=SPACING["xs"])
        module_box.bind("<<ComboboxSelected>>",
                        lambda _e: self._entry_module_changed())
        ttk.Label(controls, text=label("source_file", self.lang)).grid(
            row=1, column=0, sticky="w", pady=SPACING["xs"])
        self.source_var = tk.StringVar()
        ttk.Entry(controls, textvariable=self.source_var).grid(
            row=1, column=1, columnspan=2, sticky="ew",
            padx=SPACING["sm"], pady=SPACING["xs"])
        ttk.Button(controls, text=label("browse", self.lang),
                   command=self._browse_source).grid(
                       row=1, column=3, sticky="ew",
                       padx=SPACING["xs"], pady=SPACING["xs"])
        ttk.Button(controls, text=label("load", self.lang),
                   command=self._load_source).grid(
                       row=1, column=4, sticky="ew",
                       padx=SPACING["xs"], pady=SPACING["xs"])
        self.register_warning = self._wrap_label(
            file_panel.body, "", style="Warn.TLabel")
        self.register_warning.pack(fill="x", padx=SPACING["sm"])

        # -- master lists (advanced, collapsed by default) ---------------
        master_panel = self._panel(
            tab, "data_entry", "master",
            "Master তালিকা (ঐচ্ছিক, অজানা নাম ধরতে) / "
            "Master lists (optional, advanced)", expanded=False)
        self.master_frame = master_panel.body
        self._rebuild_master_pickers()

        # -- run controls ---------------------------------------------------
        run_panel = self._panel(
            tab, "data_entry", "run",
            "যাচাই ও এন্ট্রি চালান / Validate & run entry")
        buttons = ttk.Frame(run_panel.body)
        buttons.pack(fill="x", padx=SPACING["sm"], pady=SPACING["xs"])
        ttk.Button(buttons, text=label("validate", self.lang),
                   command=self._validate).pack(
                       side="left", padx=SPACING["xs"],
                       pady=SPACING["xs"])
        ttk.Button(buttons, text=label("plan", self.lang),
                   command=self._show_plan).pack(
                       side="left", padx=SPACING["xs"],
                       pady=SPACING["xs"])
        ttk.Button(buttons, text=label("dry_run", self.lang),
                   command=self._dry_run).pack(
                       side="left", padx=SPACING["xs"],
                       pady=SPACING["xs"])
        self.live_btn = ttk.Button(buttons,
                                   text=label("live_entry", self.lang),
                                   command=self._live_entry)
        self.live_btn.pack(side="left", padx=SPACING["md"],
                           pady=SPACING["xs"])
        self.stop_btn = ttk.Button(buttons, text=label("stop", self.lang),
                                   command=self._stop_entry,
                                   state="disabled")
        self.stop_btn.pack(side="left", padx=SPACING["xs"],
                           pady=SPACING["xs"])
        self.entry_summary = self._wrap_label(run_panel.body, "")
        self.entry_summary.pack(fill="x", padx=SPACING["sm"],
                                pady=SPACING["xs"])
        colors = palette(self.theme_name)
        entry_head = tk.Frame(run_panel.body,
                              background=colors["hero_bg"])
        entry_head.pack(fill="x", padx=SPACING["sm"],
                        pady=SPACING["xs"])
        self._add_avatar(entry_head, "entry", 72,
                         background=colors["hero_bg"], side="left",
                         padx=SPACING["md"], pady=SPACING["sm"])
        head_label = self._scaled_label(
            entry_head,
            "ডেটা এন্ট্রি চলাকালে JARVIS এখানে অবস্থা দেখাবে / "
            "JARVIS shows entry progress here", 10,
            foreground=colors["hero_sub"],
            background=colors["hero_bg"], wraplength=640,
            justify="left")
        head_label.pack(side="left", fill="x", expand=True,
                        padx=SPACING["md"])
        self._wrap_labels.append((head_label, 220))
        self.progress = ttk.Progressbar(run_panel.body,
                                        mode="determinate")
        self.progress.pack(fill="x", padx=SPACING["sm"],
                           pady=SPACING["sm"])

        # -- preview / validation / plan / live log -------------------------
        self.preview_panel = self._panel(
            tab, "data_entry", "preview",
            "প্রিভিউ / Preview (double-click = edit)", expand=True)
        preview_holder = ttk.Frame(self.preview_panel.body)
        preview_holder.pack(fill="both", expand=True,
                            padx=SPACING["sm"], pady=SPACING["sm"])
        self.preview = ttk.Treeview(preview_holder, show="headings")
        add_tree_scrollbars(preview_holder, self.preview)
        self.preview.bind("<Double-1>", self._edit_cell)
        self.validation_panel = self._panel(
            tab, "data_entry", "validation", "যাচাই / Validation",
            expanded=False)
        self.validation_text = self._make_text(
            self.validation_panel.body, height=9)
        self.plan_panel = self._panel(
            tab, "data_entry", "plan", "পরিকল্পনা / Entry plan",
            expanded=False)
        self.plan_text = self._make_text(self.plan_panel.body, height=9)
        self.entry_log_panel = self._panel(
            tab, "data_entry", "live_log",
            "লাইভ লগ / Live log", expanded=False)
        self.entry_log_text = self._make_text(
            self.entry_log_panel.body, height=8)
        self._log_shown = -1  # force first _poll to fill both logs

    def _entry_module(self) -> str:
        return self._selected_module(self.entry_module_var)

    def _entry_module_changed(self) -> None:
        self.report = None
        self.grouped = []
        self.entry_summary.configure(text="")
        self._rebuild_master_pickers()
        self.log.append(f"মডিউল: {module_label(self._entry_module(), self.lang)}")

    def _rebuild_master_pickers(self) -> None:
        tk, ttk = self.tk, self.ttk
        for child in self.master_frame.winfo_children():
            child.destroy()
        self.master_vars = {}
        module = self._entry_module()
        for slot, kind, _is_map, label_bn, label_en in MASTER_SLOTS[module]:
            row = ttk.Frame(self.master_frame)
            row.pack(fill="x", padx=SPACING["sm"], pady=SPACING["xs"])
            row.columnconfigure(1, weight=1)
            ttk.Label(row,
                      text=label_bn if self.lang == "bn" else label_en,
                      wraplength=260, justify="left").grid(
                          row=0, column=0, sticky="w")
            var = tk.StringVar(
                value=default_master_path(self.settings, kind))
            self.master_vars[slot] = var
            ttk.Entry(row, textvariable=var).grid(
                row=0, column=1, sticky="ew", padx=SPACING["sm"])

            def browse(v: Any = var) -> None:
                from tkinter import filedialog

                chosen = filedialog.askopenfilename(
                    parent=self.root,
                    filetypes=[("Master lists", "*.txt *.csv *.xlsx *.xls"),
                               ("All files", "*.*")])
                if chosen:
                    v.set(chosen)

            ttk.Button(row, text=label("browse", self.lang),
                       command=browse).grid(row=0, column=2)

    def _browse_source(self) -> None:
        from tkinter import filedialog

        chosen = filedialog.askopenfilename(
            parent=self.root,
            filetypes=[("Documents", "*.xlsx *.xls *.csv *.pdf"),
                       ("All files", "*.*")])
        if chosen:
            self.source_var.set(chosen)
            self._load_source()

    def _load_source(self) -> None:
        path = self.source_var.get().strip()
        if not path:
            return
        try:
            loaded = load_source_file(path)
        except Exception as exc:
            self._error(exc)
            return
        self.records = [dict(r) for r in loaded["records"]]
        self.source_meta = loaded["meta"]
        self.source_path = path
        self.report = None
        self.grouped = []
        warning = loaded["warning"] if loaded["is_register"] else ""
        self.register_warning.configure(text=("⚠ " + warning) if warning
                                        else "")
        kind = loaded["register_kind"]
        if loaded["is_register"] and kind in MODULES \
                and kind != self._entry_module():
            from tkinter import messagebox

            if messagebox.askyesno(
                    "JARVIS",
                    f"এটি {module_label(kind, self.lang)} রেজিস্টার/তালিকা "
                    f"মনে হচ্ছে। মডিউল বদলে দেব? / This looks like a "
                    f"{kind} register. Switch module?", parent=self.root):
                self.entry_module_var.set(module_label(kind, self.lang))
                self._entry_module_changed()
        self._refresh_preview()
        self.preview_panel.expand()
        self.entry_summary.configure(
            text=f"{len(self.records)} সারি / row(s) লোড হয়েছে")
        self.log.append(f"লোড: {path} ({len(self.records)} rows)"
                        + (" [REGISTER — already entered?]" if warning
                           else ""))

    def _refresh_preview(self) -> None:
        self.columns, rows = build_preview_rows(self.records)
        self.preview.configure(columns=self.columns)
        for column in self.columns:
            self.preview.heading(column, text=column)
            # Resizable by dragging the heading divider; horizontal
            # scrollbar covers overflow at narrow widths.
            self.preview.column(column, width=130, minwidth=64,
                                stretch=False)
        self.preview.delete(*self.preview.get_children())
        for row in rows:
            self.preview.insert("", "end", values=row)

    def _edit_cell(self, event: Any) -> None:
        tk = self.tk
        item = self.preview.identify_row(event.y)
        column_id = self.preview.identify_column(event.x)
        if not item or not column_id:
            return
        index = self.preview.index(item)
        column_index = int(column_id.lstrip("#")) - 1
        if not 0 <= column_index < len(self.columns):
            return
        column = self.columns[column_index]
        bbox = self.preview.bbox(item, column_id)
        if not bbox:
            return
        x, y, width, height = bbox
        editor = tk.Entry(self.preview)
        editor.insert(0, str(self.records[index].get(column, "")))
        editor.place(x=x, y=y, width=width, height=height)
        editor.focus_set()
        editor.select_range(0, "end")

        def commit(_event: Any = None) -> None:
            value = editor.get()
            editor.destroy()
            self.records = apply_cell_edit(self.records, index, column,
                                           value)
            self.report = None
            self.grouped = []
            self._refresh_preview()
            self.entry_summary.configure(
                text="সেল বদলানো হয়েছে — আবার যাচাই করুন / "
                     "cell edited, re-validate")
            self.log.append(f"edit row {index + 1} {column} = {value!r}")

        editor.bind("<Return>", commit)
        editor.bind("<FocusOut>", commit)
        editor.bind("<Escape>", lambda _e: editor.destroy())

    def _validate(self) -> bool:
        if not self.records:
            self._error(GuiError("আগে ফাইল লোড করুন / load a file first"))
            return False
        module = self._entry_module()
        try:
            masters = load_master_lists(
                module, {slot: var.get()
                         for slot, var in self.master_vars.items()})
            self.report = validate_module(module, self.records, masters)
        except Exception as exc:
            self._error(exc)
            return False
        self.grouped = grouped_records(module, self.report)
        summary = summarize_report(self.report)
        text = format_module_report(module, self.report)
        self.validation_text.configure(state="normal")
        self.validation_text.delete("1.0", "end")
        self.validation_text.insert("end", text)
        self.validation_text.configure(state="disabled")
        self.validation_panel.expand()
        mark = "✓" if summary["ok"] else "✗"
        self.entry_summary.configure(
            text=f"{mark} {summary['total_grouped']}টি, মোট "
                 f"{summary['grand_total']} | ভুল {summary['errors']}, "
                 f"সতর্কতা {summary['warnings']}")
        self.log.append(
            f"validate {module}: ok={summary['ok']} "
            f"errors={summary['errors']} warnings={summary['warnings']} "
            f"total={summary['grand_total']}")
        return bool(summary["ok"])

    def _current_plan(self) -> tuple[dict[str, Any], dict[str, Any],
                                     list[str]] | None:
        if self.report is None and not self._validate():
            if not self.grouped:
                return None
        if not self.grouped:
            self._error(GuiError("যাচাইয়ে কোনো রেকর্ড নেই / "
                                 "no grouped records to plan"))
            return None
        module = self._entry_module()
        from .calibrate import screen_size as current_screen_size

        config, _profile, warnings = module_config(
            module, profiles_dir=self.settings.profiles_dir,
            current_screen_size=current_screen_size())
        plan = build_module_plan(module, self.grouped, config)
        return config, plan, warnings

    def _show_plan(self) -> None:
        current = self._current_plan()
        if current is None:
            return
        config, plan, warnings = current
        module = self._entry_module()
        text = format_module_plan(module, plan, self.grouped)
        if warnings:
            text = "\n".join("⚠ " + w for w in warnings) + "\n\n" + text
        self.plan_text.configure(state="normal")
        self.plan_text.delete("1.0", "end")
        self.plan_text.insert("end", text)
        self.plan_text.configure(state="disabled")
        self.plan_panel.expand()
        ready = plan.get("ready_for_live")
        self.entry_summary.configure(
            text="পরিকল্পনা লাইভের জন্য প্রস্তুত ✓" if ready else
            "পরিকল্পনায় ক্যালিব্রেশন বাকি: "
            + "; ".join(plan.get("placeholders_missing") or []))
        self.log.append(f"plan {module}: ready={ready}")

    def _dry_run(self) -> None:
        current = self._current_plan()
        if current is None:
            return
        _config, plan, warnings = current
        module = self._entry_module()
        folder = self.settings.reports_path
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = folder / f"{module}-plan-{stamp}.txt"
        text = format_module_plan(module, plan, self.grouped)
        if warnings:
            text = "\n".join("⚠ " + w for w in warnings) + "\n\n" + text
        path.write_text(text, encoding="utf-8")
        self._show_plan()
        self.log.append(f"dry-run plan saved: {path}")
        self.status_var.set(f"Dry-run পরিকল্পনা সেভ: {path}")

    def _stop_entry(self) -> None:
        self.stop_event.set()
        self.log.append("স্টপ চাপা হয়েছে — চলমান রেকর্ডের পর থামবে / "
                        "stop requested", "warn")
        self.status_var.set("স্টপ করা হচ্ছে… / stopping…")

    def _live_entry(self) -> None:
        from tkinter import messagebox

        if self.entry_running:
            return
        if self.report is None:
            self._validate()
        if self.report is None or not self.grouped:
            self._error(GuiError("আগে ফাইল লোড ও যাচাই করুন / "
                                 "load and validate a file first"))
            return
        summary = summarize_report(self.report)
        if summary["errors"]:
            self._error(GuiError(
                f"যাচাইয়ে {summary['errors']}টি ভুল আছে — আগে ঠিক করুন। "
                "Validation tab দেখুন। / Fix validation errors first."))
            return
        current = self._current_plan()
        if current is None:
            return
        config, plan, warnings = current
        module = self._entry_module()
        if not plan.get("ready_for_live"):
            self._show_plan()
            self._error(GuiError(
                "ক্যালিব্রেশন অসম্পূর্ণ, লাইভ এন্ট্রি চলবে না:\n"
                + "\n".join(plan.get("placeholders_missing") or [])
                + "\n\nCalibration ট্যাবে প্রোফাইল সম্পূর্ণ করুন।"))
            return
        if self.source_meta.get("is_register"):
            if not messagebox.askyesno(
                    "JARVIS — সতর্কতা",
                    "এটি Troyee রেজিস্টার/তালিকা এক্সপোর্ট — এই ডেটা "
                    "সম্ভবত আগেই এন্ট্রি করা আছে। আবার এন্ট্রি দিলে "
                    "ডুপ্লিকেট হবে। সত্যিই চালাবেন?\n\n"
                    + str(self.source_meta.get("warning", "")),
                    parent=self.root):
                return
        if summary["warnings"] and not messagebox.askyesno(
                "JARVIS",
                f"যাচাইয়ে {summary['warnings']}টি সতর্কতা আছে "
                "(Validation tab)। তবু এন্ট্রি চালাবেন?",
                parent=self.root):
            return
        if not messagebox.askyesno(
                "JARVIS — লাইভ এন্ট্রি",
                f"{module_label(module, self.lang)}: "
                f"{summary['total_grouped']}টি রেকর্ড, মোট "
                f"{summary['grand_total']} Troyee-তে এন্ট্রি হবে।\n\n"
                "Troyee খুলে লগইন করে সঠিক Add স্ক্রিন খুলুন। "
                "OK চাপলে ৫ সেকেন্ডে শুরু হবে; মাঝে JARVIS জিজ্ঞেস "
                "করলে Troyee দেখে উত্তর দিন। স্টপ বোতামে থামানো যাবে।",
                parent=self.root):
            return
        for warning in warnings:
            self.log.append(warning, "warn")
        config = dict(config)
        config["start_delay_seconds"] = 5
        folder = self.settings.reports_path
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        checkpoint = folder / f"{module}-checkpoint.json"
        report_path = folder / f"{module}-report-{stamp}.csv"
        grouped = list(self.grouped)
        self.stop_event = threading.Event()
        stop_event = self.stop_event
        self.entry_running = True
        self.set_avatar_state("working", progress=0.0)
        self.live_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.progress.configure(maximum=max(1, len(grouped)), value=0)
        if self.entry_log_panel is not None:
            self.entry_log_panel.expand()
        self.log.append(f"লাইভ এন্ট্রি শুরু: {module}, {len(grouped)}টি")

        def progress(done: int, total: int, result: dict[str, Any]) -> None:
            def update() -> None:
                self.progress.configure(maximum=max(1, total), value=done)
                self.set_avatar_state(
                    "working",
                    progress=(done / total) if total else None)
                self.status_var.set(
                    f"এন্ট্রি {done}/{total}: {result.get('status')} "
                    f"{result.get('message', '')[:80]}")
                self.log.append(
                    f"entry {done}/{total} {result.get('status')}: "
                    f"{result.get('message', '')}")
            self.ui_queue.put(update)

        def work() -> dict[str, Any]:
            return run_entry(
                module, grouped, config, target="desktop",
                stop_event=stop_event, progress_cb=progress,
                confirm_fn=self.confirm_bridge.ask,
                checkpoint_path=checkpoint, report_path=report_path)

        def done(result: Any, error: Exception | None) -> None:
            self.entry_running = False
            self.live_btn.configure(state="normal")
            self.stop_btn.configure(state="disabled")
            if error is not None:
                self._error(error)
                return
            self.set_avatar_state(
                "milestone" if not result["failed"]
                and not result["stopped"] else "success",
                progress=1.0)
            text = (f"সম্পন্ন: সফল {result['success']}, ব্যর্থ "
                    f"{result['failed']}, বাদ {result['skipped']}"
                    + (f", স্টপ করা হয়েছে (বাকি {result['remaining']})"
                       if result["stopped"] else "")
                    + f"\nরিপোর্ট: {result['report_path']}\n"
                      "Troyee-তে সেভ হয়েছে কিনা যাচাই করুন।")
            self.log.append(text.replace("\n", " | "))
            self.status_var.set(text.splitlines()[0])
            messagebox.showinfo("JARVIS — এন্ট্রি শেষ", text,
                                parent=self.root)
            self.refresh_dashboard()
            self.refresh_reports()
            try:
                self.store.audit(
                    "gui_live_entry",
                    f"{module}: success={result['success']} "
                    f"failed={result['failed']} "
                    f"stopped={result['stopped']}")
            except Exception:
                pass

        self._run_thread(work, done)

    # -- Calibration ----------------------------------------------------------
    def _build_calibration_tab(self) -> None:
        tk, ttk = self.tk, self.ttk
        from .calibrate import CLICK_POINTS

        tab = self._tab("calibration")
        self._panel_toolbar(tab, "calibration")

        # Step 1: instructions + module picker
        step1 = self._panel(
            tab, "calibration", "step1_module",
            "ধাপ ১: মডিউল বেছে নিন / Step 1: choose module")
        self._wrap_label(step1.body, (
            "Troyee-র সঠিক Add স্ক্রিন খুলে প্রতিটি বোতামের অবস্থান ধরুন। "
            "'ধরুন' চাপলে ৩ সেকেন্ড সময় পাবেন — এর মধ্যে Troyee-তে গিয়ে "
            "মাউস বোতামের ওপর রাখুন। অথবা নিজে x,y লিখে দিন। "
            "Save/Yes/Apply/next-cell + window rect সেভ হলেই লাইভ এন্ট্রি "
            "চলবে। / Capture each button on the real Troyee screen, or "
            "type x,y manually.")).pack(
                fill="x", padx=SPACING["sm"], pady=SPACING["sm"])
        row = ttk.Frame(step1.body)
        row.pack(fill="x", padx=SPACING["sm"], pady=SPACING["xs"])
        row.columnconfigure(3, weight=1)
        labels, _mapping = self._module_choices()
        ttk.Label(row, text=label("module", self.lang)).grid(
            row=0, column=0, sticky="w")
        self.cal_module_var = tk.StringVar(value=labels[0])
        box = ttk.Combobox(row, textvariable=self.cal_module_var,
                           values=labels, state="readonly", width=24)
        box.grid(row=0, column=1, sticky="ew", padx=SPACING["sm"])
        box.bind("<<ComboboxSelected>>",
                 lambda _e: self.load_calibration_form())
        ttk.Button(row, text=label("refresh", self.lang),
                   command=self.load_calibration_form).grid(
                       row=0, column=2)
        self.cal_status = self._wrap_label(row, "", margin=420)
        self.cal_status.grid(row=1, column=0, columnspan=4, sticky="ew",
                             pady=SPACING["xs"])

        # Step 2: click points
        step2 = self._panel(
            tab, "calibration", "step2_points",
            "ধাপ ২: ক্লিকের জায়গা ধরুন / Step 2: capture click points")
        form = ttk.Frame(step2.body)
        form.pack(fill="x", padx=SPACING["sm"], pady=SPACING["sm"])
        form.columnconfigure(0, weight=1)
        form.columnconfigure(1, weight=1)
        self.cal_vars: dict[str, Any] = {}
        point_labels = {
            "save": "Save বোতাম", "yes": "Yes বোতাম (Save-এর পর)",
            "apply": "Apply বোতাম (Add/Less popup)",
            "next_cell": "পরের খালি সেল (next cell)",
            "first_field": "প্রথম ফিল্ড (ঐচ্ছিক)",
        }
        grid_row = 0
        for point in CLICK_POINTS:
            ttk.Label(form, text=point_labels[point],
                      wraplength=300, justify="left").grid(
                          row=grid_row, column=0, sticky="w",
                          pady=SPACING["xs"])
            var = tk.StringVar()
            self.cal_vars[point] = var
            ttk.Entry(form, textvariable=var, width=18).grid(
                row=grid_row, column=1, sticky="ew",
                padx=SPACING["sm"], pady=SPACING["xs"])
            ttk.Button(
                form, text=label("capture", self.lang),
                command=lambda p=point: self._capture_point(p)).grid(
                    row=grid_row, column=2, padx=SPACING["xs"],
                    pady=SPACING["xs"])
            ttk.Button(
                form, text=label("test_move", self.lang),
                command=lambda p=point: self._test_point(p)).grid(
                    row=grid_row, column=3, padx=SPACING["xs"],
                    pady=SPACING["xs"])
            grid_row += 1

        # Step 2b: window rect + screen size (advanced)
        step2b = self._panel(
            tab, "calibration", "step2_window",
            "ধাপ ২খ: Troyee উইন্ডো ও স্ক্রিন / Step 2b: window & screen",
            expanded=False)
        form2 = ttk.Frame(step2b.body)
        form2.pack(fill="x", padx=SPACING["sm"], pady=SPACING["sm"])
        form2.columnconfigure(0, weight=1)
        form2.columnconfigure(1, weight=1)
        grid_row = 0
        for key, text in (("window_rect", "Troyee window rect (x,y,w,h)"),
                          ("screen_size", "স্ক্রিন রেজোলিউশন (w,h)")):
            ttk.Label(form2, text=text, wraplength=300,
                      justify="left").grid(
                          row=grid_row, column=0, sticky="w",
                          pady=SPACING["xs"])
            var = tk.StringVar()
            self.cal_vars[key] = var
            ttk.Entry(form2, textvariable=var, width=18).grid(
                row=grid_row, column=1, sticky="ew",
                padx=SPACING["sm"], pady=SPACING["xs"])
            if key == "window_rect":
                ttk.Button(form2, text=label("capture", self.lang),
                           command=self._capture_window_rect).grid(
                               row=grid_row, column=2,
                               padx=SPACING["xs"], pady=SPACING["xs"])
            grid_row += 1

        # Step 3: save / verify + output
        step3 = self._panel(
            tab, "calibration", "step3_save",
            "ধাপ ৩: সেভ ও যাচাই / Step 3: save & verify", expand=True)
        buttons = ttk.Frame(step3.body)
        buttons.pack(fill="x", padx=SPACING["sm"], pady=SPACING["sm"])
        ttk.Button(buttons, text=label("save_profile", self.lang),
                   command=self._save_calibration).pack(
                       side="left", padx=SPACING["xs"])
        ttk.Button(buttons, text="প্রয়োগ করে যাচাই / Apply & check",
                   command=self._apply_calibration_check).pack(
                       side="left", padx=SPACING["xs"])
        self.cal_output = self._make_text(step3.body, height=12,
                                          expand=True)

    def _cal_module(self) -> str:
        return self._selected_module(self.cal_module_var)

    def _cal_show(self, text: str) -> None:
        self.cal_output.configure(state="normal")
        self.cal_output.delete("1.0", "end")
        self.cal_output.insert("end", text)
        self.cal_output.configure(state="disabled")

    def load_calibration_form(self) -> None:
        from .calibrate import (
            check_resolution, format_point, format_rect, profile_missing,
            screen_size as current_screen_size,
        )

        module = self._cal_module()
        try:
            profile = load_profile(module, self.settings.profiles_dir)
        except CalibrateError as exc:
            self.cal_status.configure(text=str(exc))
            profile = None
        for point, var in self.cal_vars.items():
            var.set("")
        if profile:
            for point, value in profile["click_points"].items():
                if point in self.cal_vars:
                    self.cal_vars[point].set(format_point(value))
            self.cal_vars["window_rect"].set(
                format_rect(profile["window_rect"]))
            self.cal_vars["screen_size"].set(
                format_point(profile["screen_size"]))
            missing = profile_missing(profile)
            resolution = check_resolution(profile)
            status = "✓ সম্পূর্ণ প্রোফাইল" if not missing else \
                "অসম্পূর্ণ: " + ", ".join(missing)
            if resolution["warning"]:
                status += " | ⚠ " + resolution["warning"]
            self.cal_status.configure(text=status)
        else:
            current = current_screen_size()
            if current:
                self.cal_vars["screen_size"].set(format_point(current))
            self.cal_status.configure(
                text="এখনো ক্যালিব্রেট করা হয়নি / not calibrated yet")

    def _pyautogui_or_error(self) -> Any:
        try:
            import pyautogui

            return pyautogui
        except ImportError:
            self._error(GuiError(
                "pyautogui বসানো নেই — নিজে x,y লিখে দিন। / pyautogui "
                "is not installed; type x,y manually "
                "(pip install pyautogui)"))
            return None

    def _countdown_capture(self, message: str,
                           callback: Callable[[], None],
                           seconds: int = 3) -> None:
        if seconds > 0:
            self.cal_status.configure(text=f"{message} ({seconds}…)")
            self.root.after(
                1000, lambda: self._countdown_capture(
                    message, callback, seconds - 1))
        else:
            self.root.bell()
            callback()

    def _capture_point(self, point: str) -> None:
        gui = self._pyautogui_or_error()
        if gui is None:
            return

        def grab() -> None:
            from .calibrate import capture_click_point, format_point

            try:
                position = capture_click_point(
                    point, gui=gui, prompt=lambda _p: "")
            except Exception as exc:
                self._error(exc)
                return
            self.cal_vars[point].set(format_point(position))
            self.cal_status.configure(
                text=f"{point}: {format_point(position)} ধরা হয়েছে")
            self.log.append(f"calibration {self._cal_module()} "
                            f"{point}={position}")

        self._countdown_capture(
            f"Troyee-তে '{point}' বোতামের ওপর মাউস রাখুন", grab)

    def _capture_window_rect(self) -> None:
        gui = self._pyautogui_or_error()
        if gui is None:
            return
        corners: list[list[int]] = []

        def grab_corner() -> None:
            position = gui.position()
            corners.append([int(position[0]), int(position[1])])
            if len(corners) == 1:
                self._countdown_capture(
                    "এবার Troyee উইন্ডোর নিচের-ডান কোণে মাউস রাখুন",
                    grab_corner)
                return
            (x1, y1), (x2, y2) = corners
            rect = [min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)]
            if rect[2] <= 0 or rect[3] <= 0:
                self._error(GuiError(f"খালি window rect {rect}; "
                                     "দুটি বিপরীত কোণ ধরুন"))
                return
            from .calibrate import format_rect

            self.cal_vars["window_rect"].set(format_rect(rect))
            self.cal_status.configure(text=f"window_rect: {rect}")
            self.log.append(f"calibration window_rect={rect}")

        self._countdown_capture(
            "Troyee উইন্ডোর ওপরের-বাঁ কোণে মাউস রাখুন", grab_corner)

    def _test_point(self, point: str) -> None:
        from tkinter import messagebox

        from .calibrate import parse_point, test_click

        gui = self._pyautogui_or_error()
        if gui is None:
            return
        try:
            target = parse_point(self.cal_vars[point].get())
            result = test_click(
                target, gui=gui, name=point,
                confirm_fn=lambda prompt: messagebox.askyesno(
                    "JARVIS", prompt, parent=self.root))
        except Exception as exc:
            self._error(exc)
            return
        self.log.append(f"test-move {point} {result['point']}: "
                        f"confirmed={result['confirmed']}")
        self.cal_status.configure(
            text=f"{point} পরীক্ষা: "
                 f"{'✓ ঠিক আছে' if result['confirmed'] else '✗ ঠিক নয় — আবার ধরুন'}")

    def _profile_from_form(self) -> dict[str, Any]:
        from .calibrate import CLICK_POINTS, new_profile, screen_size

        points = {point: (self.cal_vars[point].get().strip() or None)
                  for point in CLICK_POINTS}
        size_text = self.cal_vars["screen_size"].get().strip()
        return new_profile(
            self._cal_module(),
            screen_size=size_text or screen_size(),
            window_rect=self.cal_vars["window_rect"].get().strip() or None,
            click_points=points)

    def _save_calibration(self) -> None:
        from .calibrate import profile_missing, save_profile

        try:
            profile = self._profile_from_form()
            existing = load_profile(profile["module"],
                                    self.settings.profiles_dir)
            if existing:
                profile["created_at"] = existing["created_at"]
            path = save_profile(profile, self.settings.profiles_dir)
        except Exception as exc:
            self._error(exc)
            return
        missing = profile_missing(profile)
        text = f"প্রোফাইল সেভ: {path}\n" + (
            "✓ সম্পূর্ণ — লাইভ এন্ট্রির জন্য প্রস্তুত (প্রথমে ১টি রেকর্ড "
            "দিয়ে পরীক্ষা করুন)।" if not missing else
            "অসম্পূর্ণ, বাকি: " + ", ".join(missing))
        self._cal_show(text)
        self.log.append(text.replace("\n", " | "))
        self.load_calibration_form()
        self.refresh_dashboard()

    def _apply_calibration_check(self) -> None:
        import json

        try:
            profile = self._profile_from_form()
            config = apply_profile(profile)
        except Exception as exc:
            self._error(exc)
            return
        keys = ("entry_type", "window_rect", "save_xy", "yes_xy",
                "apply_xy", "next_cell_xy", "first_field_xy",
                "exact_match_verification", "net_amount_verification",
                "add_less_popup", "save_yes_dialog", "_calibration")
        shown = {key: config.get(key) for key in keys}
        text = json.dumps(shown, ensure_ascii=False, indent=2)
        module = self._cal_module()
        if self.grouped and module == self._entry_module():
            plan = build_module_plan(module, self.grouped, config)
            text += ("\n\nপরিকল্পনা লাইভের জন্য প্রস্তুত: "
                     f"{plan.get('ready_for_live')}\nবাকি: "
                     + "; ".join(plan.get("placeholders_missing") or []))
        self._cal_show(text)

    # -- Settings ---------------------------------------------------------------
    def _build_settings_tab(self) -> None:
        tk, ttk = self.tk, self.ttk
        from .setup_wizard import create_setup_widgets, values_from_settings

        tab = self._tab("settings")
        self._panel_toolbar(tab, "settings")
        account = self._panel(
            tab, "settings", "account",
            "API key, মডেল, ভাষা ও ফোল্ডার / Account, models & folders")
        self._wrap_label(account.body, (
            "API key, মডেল, ভাষা ও ফোল্ডার এখানে বদলানো যায়। Key শুধু "
            ".env ফাইলে থাকে। ভাষা বদলালে GUI আবার চালু করুন। / Keys "
            "live only in .env; restart the GUI after changing language."
        )).pack(fill="x", padx=SPACING["sm"], pady=SPACING["sm"])
        widgets = create_setup_widgets(
            account.body, initial=values_from_settings(self.settings),
            language=self.lang, env_path=self.env_path,
            on_save=self._settings_saved)
        widgets["frame"].pack(fill="both", expand=True)
        # Explicit connection test (the setup form above has its own
        # save+test button; this one tests the saved settings without
        # re-saving, in a worker thread so the window stays alive).
        test_row = ttk.Frame(account.body)
        test_row.pack(fill="x", padx=SPACING["sm"], pady=SPACING["sm"])
        ttk.Button(
            test_row,
            text="সংযোগ পরীক্ষা করুন / Test connection",
            command=self._test_connection).pack(side="left")
        self.connection_status_var = tk.StringVar(value="")
        ttk.Label(account.body,
                  textvariable=self.connection_status_var,
                  wraplength=720, justify="left").pack(
                      fill="x", padx=SPACING["sm"],
                      pady=(0, SPACING["sm"]))

        appearance = self._panel(
            tab, "settings", "appearance",
            "চেহারা / Appearance (theme & font size)")
        body = appearance.body
        body.columnconfigure(1, weight=1)
        ttk.Label(body, text="থিম / Theme").grid(
            row=0, column=0, sticky="w", padx=SPACING["md"],
            pady=SPACING["sm"])
        self.appearance_theme_var = tk.StringVar(
            value="Dark / ডার্ক" if self.theme_name == "dark"
            else "Light / লাইট")
        theme_box = ttk.Combobox(
            body, textvariable=self.appearance_theme_var,
            values=["Light / লাইট", "Dark / ডার্ক"], state="readonly",
            width=18)
        theme_box.grid(row=0, column=1, sticky="w",
                       pady=SPACING["sm"])
        theme_box.bind(
            "<<ComboboxSelected>>",
            lambda _e: self.set_theme(
                "dark" if self.appearance_theme_var.get()
                .startswith("Dark") else "light"))
        ttk.Label(body, text="লেখার আকার / Font size (%)").grid(
            row=1, column=0, sticky="w", padx=SPACING["md"],
            pady=SPACING["sm"])
        self.appearance_font_var = tk.IntVar(
            value=int(round(self.font_scale * 100)))
        font_spin = ttk.Spinbox(
            body, from_=int(FONT_SCALE_MIN * 100),
            to=int(FONT_SCALE_MAX * 100), increment=10, width=8,
            textvariable=self.appearance_font_var,
            command=lambda: self.set_font_scale(
                self.appearance_font_var.get() / 100))
        font_spin.grid(row=1, column=1, sticky="w",
                       pady=SPACING["sm"])
        font_spin.bind(
            "<Return>",
            lambda _e: self.set_font_scale(
                self.appearance_font_var.get() / 100))
        font_spin.bind(
            "<FocusOut>",
            lambda _e: self.set_font_scale(
                self.appearance_font_var.get() / 100))
        self._wrap_label(body, (
            "থিম, লেখার আকার, উইন্ডোর আকার/অবস্থান ও কোন অংশ খোলা/"
            "বন্ধ — সব মনে রাখা হয় (~/.jarvis/ui_state.json)। / Theme, "
            "font size, window geometry and panel states are remembered."
        )).grid(row=2, column=0, columnspan=2, sticky="ew",
                padx=SPACING["md"], pady=SPACING["sm"])

        avatar_panel = self._panel(
            tab, "settings", "avatar",
            "JARVIS অ্যাভাটার অ্যানিমেশন / Avatar animation")
        self._build_avatar_settings(avatar_panel.body)
        wizard = self._panel(
            tab, "settings", "wizard",
            "সেটআপ উইজার্ড / Setup wizard", expanded=False)
        ttk.Button(wizard.body,
                   text="সেটআপ উইজার্ড খুলুন / Open setup wizard",
                   command=self._open_wizard).pack(
                       anchor="w", padx=SPACING["md"],
                       pady=SPACING["md"])

    def _build_avatar_settings(self, frame: Any) -> None:
        tk, ttk = self.tk, self.ttk
        current = self.settings
        self.avatar_anim_var = tk.BooleanVar(
            value=current.avatar_animation)
        self.avatar_float_var = tk.BooleanVar(
            value=current.avatar_floating)
        self.avatar_reduced_var = tk.BooleanVar(
            value=current.avatar_reduced_motion)
        self.avatar_speed_var = tk.DoubleVar(value=current.avatar_speed)
        self.avatar_size_var = tk.IntVar(value=current.avatar_size)
        ttk.Checkbutton(
            frame, text="অ্যানিমেশন চালু / Animation on",
            variable=self.avatar_anim_var).pack(
                anchor="w", padx=SPACING["md"], pady=SPACING["xs"])
        ttk.Checkbutton(
            frame, text="ভাসমান মিনি-উইজেট (সবসময় উপরে) / "
                        "Floating mini-widget (always on top)",
            variable=self.avatar_float_var).pack(
                anchor="w", padx=SPACING["md"], pady=SPACING["xs"])
        ttk.Checkbutton(
            frame, text="কম নড়াচড়া / Reduced motion",
            variable=self.avatar_reduced_var).pack(
                anchor="w", padx=SPACING["md"], pady=SPACING["xs"])
        row = ttk.Frame(frame)
        row.pack(fill="x", padx=SPACING["md"], pady=SPACING["xs"])
        row.columnconfigure(1, weight=1)
        ttk.Label(row, text="গতি / Speed").grid(row=0, column=0,
                                                sticky="w")
        ttk.Scale(row, from_=0.25, to=3.0,
                  variable=self.avatar_speed_var,
                  orient="horizontal").grid(
                      row=0, column=1, sticky="ew",
                      padx=SPACING["md"])
        ttk.Label(row, text="আকার (px) / Size").grid(row=0, column=2)
        ttk.Spinbox(row, from_=64, to=320, increment=16,
                    textvariable=self.avatar_size_var,
                    width=6).grid(row=0, column=3, padx=SPACING["md"])
        ttk.Button(frame, text="অ্যাভাটার সেটিংস সেভ করুন / "
                               "Save avatar settings",
                   command=self._save_avatar_settings).pack(
                       anchor="w", padx=SPACING["md"],
                       pady=SPACING["sm"])

    def _save_avatar_settings(self) -> None:
        import dataclasses

        from .avatar import AvatarSettings
        from .config import save_env

        avatar = AvatarSettings(
            enabled=bool(self.avatar_anim_var.get()),
            speed=float(self.avatar_speed_var.get()),
            size=int(self.avatar_size_var.get()),
            floating=bool(self.avatar_float_var.get()),
            reduced_motion=bool(self.avatar_reduced_var.get()))
        self.settings = dataclasses.replace(
            self.settings, avatar_animation=avatar.enabled,
            avatar_speed=avatar.speed, avatar_size=avatar.size,
            avatar_floating=avatar.floating,
            avatar_reduced_motion=avatar.reduced_motion)
        try:
            save_env(avatar.to_env_values(), self.env_path)
        except Exception as exc:
            self._error(exc)
            return
        self.reduced_motion = bool(avatar.reduced_motion
                                   or reduced_motion_env())
        self._avatar_base_sizes["dashboard"] = avatar.size
        for widget in list(self.avatars.values()):
            try:
                widget.apply_settings(avatar)
            except Exception:
                pass
        try:
            self._apply_layout_mode(self.root.winfo_width())
        except Exception:
            pass
        self._sync_floating_avatar()
        self.set_avatar_state("success")
        self.log.append("অ্যাভাটার সেটিংস সেভ হয়েছে / "
                        "avatar settings saved")

    def _test_connection(self) -> None:
        """Settings-tab test button: ping providers, show Bengali
        result, and save any auto-selected working model name."""
        self.connection_status_var.set(
            "সংযোগ পরীক্ষা চলছে… / testing connection…")
        settings = self.settings
        self._run_thread(
            lambda: run_connection_test(settings),
            self._connection_test_done)

    def _connection_test_done(self, result: Any,
                              error: Exception | None) -> None:
        if error is not None:
            text = (f"✗ সংযোগ পরীক্ষা ব্যর্থ / test failed: {error}")
            self.connection_status_var.set(text)
            self.log.append(text, "error")
            return
        text = format_connection_test(result)
        # Persist working model names only (never keys) when a
        # fallback model is what actually worked.
        selected: dict[str, str] = {}
        for name, env_key in (("gemini", "GEMINI_MODEL"),
                              ("openrouter", "OPENROUTER_MODEL")):
            outcome = (result.get("providers") or {}).get(name) or {}
            working = str(outcome.get("working_model") or "").strip()
            if outcome.get("ok") and working and working != getattr(
                    self.settings, f"{name}_model"):
                selected[env_key] = working
        if selected:
            import dataclasses

            from .config import save_env

            try:
                save_env(selected, self.env_path)
            except Exception as exc:
                text += (f"\n⚠ কাজ করা মডেল সেভ করা যায়নি: {exc}")
            else:
                changes = {f"{name}_model": model for name, model in
                           ((k.split("_")[0].lower(), v)
                            for k, v in selected.items())}
                self.settings = dataclasses.replace(
                    self.settings, **changes)
                text += ("\n✓ কাজ করা মডেল সেভ হয়েছে: "
                         + ", ".join(selected.values()))
        self.connection_status_var.set(text)
        self.log.append(text)

    def _settings_saved(self, result: dict[str, Any]) -> None:
        self.settings = result["settings"]
        self.log.append("সেটিংস সেভ হয়েছে / settings saved: "
                        + str(result["summary"]))
        self.refresh_dashboard()
        self._rebuild_master_pickers()
        self.load_calibration_form()

    def _open_wizard(self) -> None:
        from .setup_wizard import run_setup_wizard

        def done(result: dict[str, Any] | None) -> None:
            if result:
                self._settings_saved(result)

        run_setup_wizard(parent=self.root, env_path=self.env_path,
                         settings=self.settings, on_done=done)

    # -- Memory -----------------------------------------------------------------
    def _build_memory_tab(self) -> None:
        tk, ttk = self.tk, self.ttk
        tab = self._tab("memory")
        self._panel_toolbar(tab, "memory")
        search_panel = self._panel(
            tab, "memory", "search", "খুঁজুন / Search memories")
        row = ttk.Frame(search_panel.body)
        row.pack(fill="x", padx=SPACING["sm"], pady=SPACING["sm"])
        row.columnconfigure(0, weight=1)
        self.memory_search_var = tk.StringVar()
        ttk.Entry(row, textvariable=self.memory_search_var).grid(
            row=0, column=0, sticky="ew")
        ttk.Button(row, text=label("search", self.lang),
                   command=self.refresh_memory).grid(
                       row=0, column=1, padx=SPACING["sm"])
        ttk.Button(row, text=label("refresh", self.lang),
                   command=lambda: (self.memory_search_var.set(""),
                                    self.refresh_memory())).grid(
                                        row=0, column=2)
        list_panel = self._panel(
            tab, "memory", "list", "সংরক্ষিত মেমোরি / Saved memories",
            expand=True)
        self.memory_tree = self._make_tree(
            list_panel.body,
            [("id", "#", 50, False),
             ("created", "সময় / Created", 190, False),
             ("text", "মেমোরি / Memory", 760, True)], expand=True)
        add_panel = self._panel(
            tab, "memory", "add", "যোগ / মুছুন / Add or delete")
        row2 = ttk.Frame(add_panel.body)
        row2.pack(fill="x", padx=SPACING["sm"], pady=SPACING["sm"])
        row2.columnconfigure(0, weight=1)
        self.memory_entry_var = tk.StringVar()
        ttk.Entry(row2, textvariable=self.memory_entry_var).grid(
            row=0, column=0, sticky="ew")
        ttk.Button(row2, text="মনে রাখো / Remember",
                   command=self._add_memory).grid(
                       row=0, column=1, padx=SPACING["sm"])
        ttk.Button(row2, text=label("delete", self.lang),
                   command=self._delete_memory).grid(row=0, column=2)

    def refresh_memory(self) -> None:
        if not hasattr(self, "memory_tree"):
            return
        query = self.memory_search_var.get().strip() \
            if hasattr(self, "memory_search_var") else ""
        try:
            items = self.store.recall(query, limit=100)
        except Exception as exc:
            self.log.append(f"memory: {exc}", "error")
            return
        self.memory_tree.delete(*self.memory_tree.get_children())
        for item in items:
            self.memory_tree.insert(
                "", "end", iid=str(item["id"]),
                values=(item["id"], item["created_at"], item["text"]))

    def _add_memory(self) -> None:
        text = self.memory_entry_var.get().strip()
        if not text:
            return
        self.store.remember(text)
        self.memory_entry_var.set("")
        self.refresh_memory()
        self.log.append(f"মেমোরি যোগ: {text[:80]}")

    def _delete_memory(self) -> None:
        selected = self.memory_tree.selection()
        if not selected:
            return
        for iid in selected:
            self.store.forget(int(iid))
        self.refresh_memory()

    # -- Reminders ---------------------------------------------------------------
    def _build_reminders_tab(self) -> None:
        tk, ttk = self.tk, self.ttk
        tab = self._tab("reminders")
        self._panel_toolbar(tab, "reminders")
        list_panel = self._panel(
            tab, "reminders", "list", "রিমাইন্ডার তালিকা / Reminders",
            expand=True)
        self.reminder_tree = self._make_tree(
            list_panel.body,
            [("id", "#", 50, False), ("due", "সময় / Due", 210, False),
             ("status", "অবস্থা / Status", 130, False),
             ("text", "রিমাইন্ডার / Reminder", 620, True)], expand=True)
        add_panel = self._panel(
            tab, "reminders", "add", "নতুন রিমাইন্ডার / Add reminder")
        row = ttk.Frame(add_panel.body)
        row.pack(fill="x", padx=SPACING["sm"], pady=SPACING["sm"])
        row.columnconfigure(0, weight=1)
        self.reminder_text_var = tk.StringVar()
        ttk.Entry(row, textvariable=self.reminder_text_var).grid(
            row=0, column=0, sticky="ew")
        self.reminder_when_var = tk.StringVar(value="tomorrow 09:00")
        ttk.Entry(row, textvariable=self.reminder_when_var,
                  width=20).grid(row=0, column=1, padx=SPACING["sm"])
        ttk.Button(row, text=label("add", self.lang),
                   command=self._add_reminder).grid(
                       row=0, column=2, padx=SPACING["xs"])
        ttk.Button(row, text=label("complete", self.lang),
                   command=self._complete_reminder).grid(
                       row=0, column=3, padx=SPACING["xs"])
        ttk.Button(row, text=label("refresh", self.lang),
                   command=self.refresh_reminders).grid(
                       row=0, column=4, padx=SPACING["xs"])
        self._wrap_label(
            add_panel.body,
            "সময়ের উদাহরণ: 2026-12-24 09:00, 09:00, "
            "+30m, +2h, tomorrow 09:00").pack(
                anchor="w", fill="x", padx=SPACING["sm"],
                pady=SPACING["xs"])

    def refresh_reminders(self) -> None:
        if not hasattr(self, "reminder_tree"):
            return
        try:
            items = self.store.list_reminders(include_done=True)
        except Exception as exc:
            self.log.append(f"reminders: {exc}", "error")
            return
        self.reminder_tree.delete(*self.reminder_tree.get_children())
        for item in items:
            self.reminder_tree.insert(
                "", "end", iid=str(item["id"]),
                values=(item["id"], item["due_at"],
                        "✓ সম্পন্ন/done" if item["done"]
                        else "… বাকি/pending", item["text"]))

    def _add_reminder(self) -> None:
        from .store import parse_when

        try:
            due = parse_when(self.reminder_when_var.get())
            self.store.add_reminder(self.reminder_text_var.get(), due)
        except Exception as exc:
            self._error(exc)
            return
        self.reminder_text_var.set("")
        self.refresh_reminders()

    def _complete_reminder(self) -> None:
        for iid in self.reminder_tree.selection():
            self.store.complete_reminder(int(iid))
        self.refresh_reminders()

    # -- Reports -------------------------------------------------------------------
    def _build_reports_tab(self) -> None:
        tk, ttk = self.tk, self.ttk
        tab = self._tab("reports")
        self._panel_toolbar(tab, "reports")
        folder_panel = self._panel(
            tab, "reports", "folder",
            "রিপোর্ট ফোল্ডার / Reports folder")
        row = ttk.Frame(folder_panel.body)
        row.pack(fill="x", padx=SPACING["sm"], pady=SPACING["sm"])
        row.columnconfigure(1, weight=1)
        ttk.Label(row, text="রিপোর্ট ফোল্ডার / Reports folder").grid(
            row=0, column=0, sticky="w")
        self.reports_dir_var = tk.StringVar(
            value=self.settings.reports_dir)
        ttk.Entry(row, textvariable=self.reports_dir_var).grid(
            row=0, column=1, sticky="ew", padx=SPACING["sm"])
        ttk.Button(row, text=label("browse", self.lang),
                   command=self._browse_reports_dir).grid(row=0, column=2)
        ttk.Button(row, text=label("refresh", self.lang),
                   command=self.refresh_reports).grid(
                       row=0, column=3, padx=SPACING["sm"])
        ttk.Button(row, text=label("open", self.lang),
                   command=self._open_selected_report).grid(
                       row=0, column=4)
        list_panel = self._panel(
            tab, "reports", "list", "রিপোর্ট তালিকা / Report files")
        self.reports_tree = self._make_tree(
            list_panel.body,
            [("name", "ফাইল / File", 380, True),
             ("modified", "সময় / Modified", 200, False),
             ("total", "মোট / Total", 90, False),
             ("statuses", "অবস্থা / Statuses", 340, True)], height=8)
        self.reports_tree.bind("<<TreeviewSelect>>",
                               lambda _e: self._show_report_summary())
        summary_panel = self._panel(
            tab, "reports", "summary",
            "সারাংশ / Report summary", expand=True)
        self.report_text = self._make_text(summary_panel.body,
                                           height=12, expand=True)
        self._report_paths: dict[str, str] = {}

    def _browse_reports_dir(self) -> None:
        from tkinter import filedialog

        chosen = filedialog.askdirectory(parent=self.root)
        if chosen:
            self.reports_dir_var.set(chosen)
            self.refresh_reports()

    def refresh_reports(self) -> None:
        if not hasattr(self, "reports_tree"):
            return
        folder = self.reports_dir_var.get().strip() \
            or self.settings.reports_dir
        reports = list_reports(folder)
        self.reports_tree.delete(*self.reports_tree.get_children())
        self._report_paths = {}
        for index, report in enumerate(reports):
            iid = str(index)
            self._report_paths[iid] = report["path"]
            statuses = ", ".join(f"{k}={v}" for k, v in
                                 sorted(report["statuses"].items()))
            self.reports_tree.insert(
                "", "end", iid=iid,
                values=(report["name"], report.get("modified", ""),
                        report["total"], statuses))
        if not reports:
            self._report_show(f"{folder}-এ কোনো রিপোর্ট CSV নেই। "
                              "লাইভ/dry-run এন্ট্রির পর এখানে আসবে।")

    def _report_show(self, text: str) -> None:
        self.report_text.configure(state="normal")
        self.report_text.delete("1.0", "end")
        self.report_text.insert("end", text)
        self.report_text.configure(state="disabled")

    def _selected_report_path(self) -> str | None:
        selected = self.reports_tree.selection()
        return self._report_paths.get(selected[0]) if selected else None

    def _show_report_summary(self) -> None:
        path = self._selected_report_path()
        if not path:
            return
        summary = report_summary(path)
        lines = [path, f"মোট / total: {summary['total']}",
                 "অবস্থা / statuses: " + ", ".join(
                     f"{k}={v}" for k, v in
                     sorted(summary["statuses"].items()))]
        for row in summary["preview"]:
            lines.append(f"  #{row.get('index', '')} "
                         f"{row.get('status', '')}: "
                         f"{row.get('message', '')}")
        self._report_show("\n".join(lines))

    def _open_selected_report(self) -> None:
        path = self._selected_report_path()
        if not path:
            return
        try:
            open_report(path)
            self.log.append(f"রিপোর্ট খোলা হলো: {path}")
        except Exception as exc:
            self._error(exc)

    # -- Help -----------------------------------------------------------------------
    def _build_help_tab(self) -> None:
        tab = self._tab("help")
        self._panel_toolbar(tab, "help")
        for index, (title, body) in enumerate(help_sections()):
            panel = self._panel(tab, "help", f"topic_{index}", title)
            height = min(16, max(5, len(body.splitlines()) + 1))
            text = self._make_text(panel.body, height=height)
            text.configure(state="normal")
            text.insert("end", body)
            text.configure(state="disabled")
            if index == 0:
                self.help_text = text



_HELP_TEXT = """JARVIS সাহায্য / Help
====================

প্রথমবার সেটআপ
--------------
Settings ট্যাবে Gemini অথবা OpenRouter API key বসান (অন্তত একটি)।
Key শুধু আপনার কম্পিউটারের .env ফাইলে থাকে। AI চ্যাটের জন্য key
লাগবে; ডেটা এন্ট্রি key ছাড়াও চলে।

ডেটা এন্ট্রির ধাপ (Purchase / Sales / Payment / Receipt / Journal / Contra)
-------------------------------------------------------------------------
1. Calibration ট্যাবে প্রতিটি মডিউলের প্রোফাইল সম্পূর্ণ করুন
   (Troyee window rect + Save/Yes/Apply/next-cell ক্লিকের জায়গা)।
2. Data Entry ট্যাবে মডিউল বেছে Excel/CSV/PDF ফাইল লোড করুন।
   Troyee রেজিস্টার এক্সপোর্ট হলে সতর্কতা আসবে — সেগুলো আগেই
   এন্ট্রি করা ডেটা, আবার এন্ট্রি দিলে ডুপ্লিকেট হবে।
3. প্রিভিউতে double-click করে সেল ঠিক করা যায়।
4. Master তালিকা (supplier/item/ledger…) দিলে অজানা নাম ধরা পড়ে।
5. "যাচাই করুন" — হিসাব ও ভুল দেখুন। ভুল থাকলে লাইভ এন্ট্রি চলবে না।
6. "এন্ট্রি পরিকল্পনা" — JARVIS ঠিক কী কী ক্লিক/টাইপ করবে দেখুন।
7. Troyee খুলে লগইন করে সঠিক Add স্ক্রিন খুলুন, তারপর
   "Troyee-তে লাইভ এন্ট্রি"। প্রথমবার মাত্র ১টি রেকর্ড দিয়ে পরীক্ষা
   করুন। মাঝে JARVIS জিজ্ঞেস করলে Troyee দেখে উত্তর দিন।
   স্টপ বোতামে যেকোনো সময় থামানো যায়; checkpoint থাকায় একই
   রেকর্ড আবার এন্ট্রি হবে না।
8. শেষে Reports ট্যাবে রিপোর্ট দেখুন এবং Troyee-তে সেভ যাচাই করুন।

ক্যালিব্রেশন
------------
"ধরুন (৩ সেকেন্ড)" চাপলে ৩ সেকেন্ডের মধ্যে Troyee-তে গিয়ে মাউস
বোতামের ওপর রাখুন। "মাউস নিয়ে পরীক্ষা" দিয়ে জায়গা ঠিক আছে কিনা
দেখুন (এটি ক্লিক করে না, শুধু মাউস নেয়)। স্ক্রিন রেজোলিউশন বদলালে
আবার ক্যালিব্রেট করুন।

নিরাপত্তা
--------
- API key কখনো কারো সঙ্গে ভাগ করবেন না, কোথাও আপলোড করবেন না।
- লাইভ এন্ট্রির আগে সবসময় পরিকল্পনা ও যাচাই দেখুন।
- নাম মেলাতে JARVIS অনুমান করে না: ঠিক নাম না মিললে থেমে জিজ্ঞেস করে।
"""


def help_sections(text: str | None = None) -> list[tuple[str, str]]:
    """Split the help text into (topic title, body) collapsible topics.

    Topics are the heading lines underlined with ``---`` in
    ``_HELP_TEXT``; the document title block is dropped.
    """
    lines = (text if text is not None else _HELP_TEXT).splitlines()
    sections: list[tuple[str, list[str]]] = []
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        underline = lines[index + 1].strip() if index + 1 < len(lines) \
            else ""
        if line and underline and set(underline) == {"-"} \
                and len(underline) >= 3:
            sections.append((line, []))
            index += 2
            continue
        if sections:
            sections[-1][1].append(lines[index])
        index += 1
    return [(title, "\n".join(body).strip() + "\n")
            for title, body in sections]


def run_gui(settings: Settings | None = None,
            env_path: str | Path | None = None,
            profiles_dir: str | Path | None = None,
            store_path: str | Path | None = None,
            show_wizard: bool | None = None) -> int:
    """Launch the JARVIS GUI. Returns 0 after the window closes.

    On first run (no API key configured) the setup wizard opens first;
    it can be skipped — data entry works without a key. Pass
    ``show_wizard=False`` to suppress it.
    """
    try:
        import tkinter as tk
    except ImportError as exc:  # pragma: no cover - depends on system
        raise SystemExit(
            "Tkinter is not available on this system. Use the CLI "
            "instead: python -m jarvis --help") from exc

    enable_dpi_awareness()  # before Tk root: crisp text on Windows
    current = settings or Settings.from_env(env_path=env_path)
    if profiles_dir:
        import dataclasses

        current = dataclasses.replace(current,
                                      profiles_dir=str(profiles_dir))
    root = tk.Tk()
    try:
        from .avatar import show_splash

        show_splash(root, settings=current.avatar_settings,
                    version=__version__)
        root.update()
    except Exception:
        pass
    app = JarvisGui(root, settings=current, env_path=env_path,
                    store_path=store_path)
    from .setup_wizard import needs_setup

    if show_wizard is None:
        show_wizard = needs_setup(current, env_path)
    if show_wizard:
        root.after(300, app._open_wizard)
    root.mainloop()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(run_gui())
