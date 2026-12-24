"""JARVIS command line interface.

Examples:
  python -m jarvis doctor
  python -m jarvis ask "আজকের কাজের পরিকল্পনা বানাও"
  python -m jarvis preview samples/sample.xlsx
  python -m jarvis self-test
  python -m jarvis enter data.xlsx --target web --config examples/web-entry.example.json --mapping examples/mapping.example.json --yes
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .accounting import format_accounting_report, validate_accounting
from .calibrate import (
    CalibrateError,
    build_desktop_config,
    capture_coordinates_interactive,
    parse_coordinates,
    save_config,
)
from .computer import ComputerError, list_folder, open_target, safe_shell, system_info
from .config import Settings
from .demo_data import SAMPLE_MAPPING, make_samples
from .documents import (
    DocumentError,
    extract_pdf_text,
    read_document,
    read_document_with_meta,
)
from .entry import EntryError, enter_records
from .files import apply_organize, organize_plan, recent_files, search_files
from .llm import LLMError, LLMRouter
from .mapping import apply_mapping, load_mapping, suggest_mapping
from .normalize import validate_records
from .purchase import (
    build_purchase_plan,
    enter_purchase_invoices,
    format_purchase_plan,
    format_purchase_report,
    validate_purchase,
)
from .sales import (
    build_sales_plan,
    enter_sales_invoices,
    format_sales_plan,
    format_sales_report,
    validate_sales,
)
from .bankrec import BankRecError
from .maintenance import MaintenanceError
from .masterdata import MasterDataError
from .skills import list_skills, set_skill
from .voucher import (
    build_voucher_plan,
    enter_vouchers,
    format_voucher_plan,
    format_voucher_report,
    validate_vouchers,
)
from .store import Store, parse_when
from .vision import VisionError, ask_about_image, capture_screenshot, ocr_pdf
from .voice import VoiceError, listen_once, speak, voice_status


def print_records(records: list[dict[str, str]], limit: int = 20) -> None:
    if not records:
        print("(no records)")
        return
    fields = list(records[0].keys())
    print(" | ".join(fields))
    print("-+-".join("-" * max(3, len(f)) for f in fields))
    for record in records[:limit]:
        print(" | ".join(str(record.get(f, "")) for f in fields))
    if len(records) > limit:
        print(f"... and {len(records) - limit} more record(s)")



def _entry_stop_and_summary(args, summary):
    """Print Bengali summary + write summary file beside report."""
    from .entry import write_summary

    results = summary.get("results", [])
    summary_path = None
    if getattr(args, "report", None):
        summary_path = str(Path(args.report).with_suffix(".summary.txt"))
    info = write_summary(summary_path, results)
    print(info["summary_bn"])
    if summary_path:
        print(f"Summary: {summary_path}")
    return info


def _maybe_report_pdf(args) -> None:
    """--report-pdf: PDF summary beside the CSV entry report."""
    output = getattr(args, "report_pdf", None)
    if not output:
        return
    from .maintenance import entry_report_pdf

    report = getattr(args, "report", None)
    if not report or not Path(report).exists():
        print("PDF report skipped: no CSV entry report to summarise "
              "(--report).")
        return
    result = entry_report_pdf(report, output)
    print(f"PDF report: {result['path']} ({result['pages']} page(s))"
          + (" — Bengali text shown with English labels/placeholders "
             "in the PDF; CSV/TXT report has the full text"
             if result["bengali_fallback"] else ""))


def _load_module_config(args, module: str) -> dict:
    """--config file, else saved calibration profile, else defaults."""
    if getattr(args, "config", None):
        return json.loads(Path(args.config).read_text(encoding="utf-8"))
    try:
        from .calibrate import apply_profile, load_profile

        if load_profile(module) is not None:
            print(f"Calibration profile ব্যবহার হচ্ছে: {module}")
            return apply_profile(module)
    except Exception as exc:
        print(f"Calibration profile পড়া যায়নি ({exc}); "
              "default config ব্যবহার হচ্ছে।")
    return {}

def load_records_with_meta(args) -> tuple[list[dict[str, str]], dict]:
    """Read a document, optionally AI-extract PDF text, apply mapping.

    Returns (records, meta); meta flags Troyee Purchase/Sales Register report
    exports so callers can warn and guard against duplicate re-entry.
    The meta is also stashed on args._source_meta for convenience.
    """
    path = Path(args.file)
    meta: dict = {}
    if getattr(args, "ai_extract", False) and path.suffix.lower() == ".pdf":
        text = extract_pdf_text(path)
        fields = None
        if getattr(args, "mapping", None):
            fields = list(load_mapping(args.mapping).values())
        records = LLMRouter().extract_records_from_text(text, fields=fields)
    else:
        records, meta = read_document_with_meta(
            path, all_sheets=getattr(args, "all_sheets", False))
    args._source_meta = meta

    if getattr(args, "mapping", None):
        mapping = load_mapping(args.mapping)
        # If records already use target field names (AI extraction /
        # register parser), skip.
        if records and not any(source in records[0] for source in mapping):
            return records, meta
        records = apply_mapping(records, mapping)
    return records, meta


def load_records(args) -> list[dict[str, str]]:
    records, _meta = load_records_with_meta(args)
    return records


def note_register_source(args, meta: dict) -> bool:
    """Print the register warning; True if source is a Troyee register.

    The register title decides the entry type (purchase/sales); an
    explicit --entry-type that disagrees is overridden with a note,
    because the parsed records only make sense as that kind.
    """
    if not meta.get("is_register"):
        return False
    summary = meta.get("register_summary", {})
    kind0 = meta.get("register_kind", "purchase")
    unit = "voucher" if kind0 in ("payment", "receipt", "journal", "contra") \
        else "invoice"
    print("\n" + meta.get("warning", ""))
    print(f"Register parsed: {summary.get('total_invoices')} {unit}(s), "
          f"{summary.get('total_lines')} line(s), computed grand total="
          f"{summary.get('grand_total_computed')}"
          + (f", report Grand Total={summary['report_grand_total']}"
             if summary.get("report_grand_total") else ""))
    for warning in summary.get("warnings", []):
        print(f"  WARNING: {warning}")
    kind = meta.get("register_kind", "purchase")
    if getattr(args, "entry_type", None) not in (None, kind):
        label = (f"{kind.capitalize()} Voucher List"
                 if kind in ("payment", "receipt", "journal", "contra")
                 else f"{kind.capitalize()} Register")
        print(f"Note: --entry-type {args.entry_type} ignored; this is a "
              f"{label}, so entry type is {kind}.")
    args.entry_type = kind
    return True


def load_known_ledgers(args) -> list[str] | None:
    """--ledgers 'Cash,Bank' and/or --ledgers-file (one name per line, or
    comma-separated). Returns None when neither is given."""
    names: list[str] = []
    if getattr(args, "ledgers", None):
        names += [n.strip() for n in args.ledgers.split(",") if n.strip()]
    if getattr(args, "ledgers_file", None):
        text = Path(args.ledgers_file).read_text(encoding="utf-8-sig")
        names += [n.strip() for n in text.replace(",", "\n").splitlines()
                  if n.strip() and not n.strip().startswith("#")]
    return names or None


def load_name_list(path) -> list[str] | None:
    """One name per line (or comma-separated); # lines are comments."""
    if not path:
        return None
    text = Path(path).read_text(encoding="utf-8-sig")
    names = [n.strip() for n in text.replace(",", "\n").splitlines()
             if n.strip() and not n.strip().startswith("#")]
    return names or None


def run_purchase_check(args, records) -> dict:
    report = validate_purchase(
        records,
        known_suppliers=load_name_list(getattr(args, "suppliers_file", None)),
        known_items=load_name_list(getattr(args, "items_file", None)),
        known_ledgers=load_known_ledgers(args),
        tolerance=getattr(args, "tolerance", "1.00") or "1.00",
    )
    print("\n" + format_purchase_report(report))
    return report


def load_stock_file(path) -> dict[str, str] | None:
    """Stock list: one 'item = qty' / 'item,qty' / 'item<TAB>qty' per
    line; # comments and an item,quantity header row are skipped."""
    if not path:
        return None
    stock: dict[str, str] = {}
    for raw in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        for sep in ("=", "\t", ","):
            if sep in line:
                name, _, qty = line.rpartition(sep)
                break
        else:
            parts = line.rsplit(None, 1)
            if len(parts) != 2:
                continue
            name, qty = parts
        name, qty = name.strip().strip('"'), qty.strip().strip('"')
        if name.lower() in {"item", "item name", "name of item"}:
            continue  # header row
        if name and qty:
            stock[name] = qty
    return stock or None


def run_sales_check(args, records) -> dict:
    report = validate_sales(
        records,
        known_customers=load_name_list(
            getattr(args, "customers_file", None)),
        known_items=load_name_list(getattr(args, "items_file", None)),
        known_ledgers=load_known_ledgers(args),
        known_stock=load_stock_file(getattr(args, "stock_file", None)),
        tolerance=getattr(args, "tolerance", "1.00") or "1.00",
        vat_percent_base=getattr(args, "vat_percent_base", "gross")
        or "gross",
    )
    print("\n" + format_sales_report(report))
    return report


def run_voucher_check(args, records, voucher_type=None) -> dict:
    report = validate_vouchers(
        records,
        voucher_type=voucher_type or getattr(args, "entry_type", None),
        known_ledgers=load_known_ledgers(args),
        known_parties=load_name_list(getattr(args, "parties_file", None)),
        known_party_balances=load_stock_file(
            getattr(args, "party_balances_file", None)),
        known_ledger_types=load_stock_file(
            getattr(args, "ledger_types_file", None)),
        tolerance=getattr(args, "tolerance", "0.01") or "0.01",
    )
    print("\n" + format_voucher_report(report))
    return report


def run_accounting_check(args, records) -> dict:
    if getattr(args, "entry_type", None) == "purchase":
        return run_purchase_check(args, records)
    if getattr(args, "entry_type", None) == "sales":
        return run_sales_check(args, records)
    if getattr(args, "entry_type", None) in ("payment", "receipt",
                                             "journal", "contra"):
        return run_voucher_check(args, records)
    report = validate_accounting(
        records,
        known_ledgers=load_known_ledgers(args),
        entry_type=getattr(args, "entry_type", None),
    )
    print("\n" + format_accounting_report(report))
    return report


def cmd_validate(args) -> int:
    """Accounting validation only (Troyee-ready): no entry is made."""
    records, meta = load_records_with_meta(args)
    print(f"{len(records)} record(s) from {args.file}\n")
    print_records(records, limit=args.limit)
    note_register_source(args, meta)  # register -> its own check
    report = run_accounting_check(args, records)
    return 0 if report["ok"] else 2


def cmd_doctor(_args) -> int:
    settings = Settings.from_env()
    print(f"JARVIS v{__version__} | Python {sys.version.split()[0]}")
    for package in ["requests", "openpyxl", "xlrd", "pypdf", "dotenv"]:
        found = importlib.util.find_spec(package) is not None
        print(f"  {package}: {'OK' if found else 'MISSING (pip install -r requirements.txt)'}")
    for package in ["playwright", "pyautogui", "PIL",
                    "speech_recognition", "pyttsx3", "pytesseract",
                    "caldav", "send2trash", "plyer"]:
        found = importlib.util.find_spec(package) is not None
        print(f"  {package} (optional): {'OK' if found else 'not installed'}")
    print(f"  GEMINI_API_KEY: {settings.masked(settings.gemini_api_key)}"
          f" | model: {settings.gemini_model}")
    print(f"  OPENROUTER_API_KEY: {settings.masked(settings.openrouter_api_key)}"
          f" | model: {settings.openrouter_model}")
    print(f"  Provider: {settings.provider}")
    try:
        from .mailcal import calendar_status, mail_status
        from .voice import voice_status

        mail = mail_status()
        cal = calendar_status()
        voice = voice_status()
        print(f"  Mail (IMAP/SMTP): "
              f"{'configured' if mail['imap_configured'] or mail['smtp_configured'] else 'not configured (.env)'}")
        print(f"  Calendar (CalDAV): "
              f"{'configured' if cal['configured'] else 'not configured (.env)'}")
        print(f"  Voice: {voice}")
    except Exception as exc:  # doctor must never crash
        print(f"  (extra status unavailable: {exc})")
    try:
        from .maintenance import format_features

        print()
        print(format_features())
    except Exception as exc:  # doctor must never crash
        print(f"  (optional-feature status unavailable: {exc})")
    return 0


def cmd_features(_args) -> int:
    """Optional-feature availability + exact install commands."""
    from .maintenance import format_features

    print(format_features())
    return 0


def cmd_ask(args) -> int:
    print(LLMRouter().ask(" ".join(args.prompt), provider=args.provider))
    return 0


def cmd_preview(args) -> int:
    records, meta = load_records_with_meta(args)
    print(f"{len(records)} record(s) from {args.file}\n")
    print_records(records, limit=args.limit)
    is_register = note_register_source(args, meta)

    required = [f.strip() for f in (args.required or "").split(",") if f.strip()]
    report = validate_records(records, required)
    if report["missing"]:
        print(f"\nWARNING missing required fields: {report['missing']}")
    if report["duplicates"]:
        print(f"WARNING duplicate records: {report['duplicates']}")
    if report["ok"]:
        print("\nValidation: OK (no missing required fields, no duplicates)")

    if args.suggest_targets and records:
        targets = [t.strip() for t in args.suggest_targets.split(",") if t.strip()]
        print("\nSuggested mapping (source -> target):")
        print(json.dumps(suggest_mapping(list(records[0].keys()), targets),
                         ensure_ascii=False, indent=2))

    if getattr(args, "accounting_check", False) or is_register:
        report = run_accounting_check(args, records)
        return 0 if report["ok"] else 2
    return 0


def cmd_enter(args) -> int:
    records, meta = load_records_with_meta(args)
    print(f"Preview: {len(records)} record(s) -> target '{args.target}'\n")
    print_records(records, limit=args.limit)
    is_register = note_register_source(args, meta)
    if (is_register and not getattr(args, "allow_register_reentry", False)
            and not getattr(args, "plan_only", False)):
        raw_kind = meta.get("register_kind", "purchase")
        kind = raw_kind.capitalize()
        label = (f"{kind} Voucher List"
                 if raw_kind in ("payment", "receipt", "journal", "contra")
                 else f"{kind} Register")
        print(f"\nSTOP: {label} থেকে এন্ট্রি বন্ধ করা হয়েছে — "
              "এই এন্ট্রিগুলো Troyee-তে আগেই আছে, আবার এন্ট্রি দিলে "
              "ডুপ্লিকেট হবে। অন্য কোম্পানি/ডাটাবেসে তোলার উদ্দেশ্য "
              "থাকলে --allow-register-reentry দিয়ে আবার চালান। / "
              f"Entry from a {label} is blocked to prevent "
              "duplicate postings; re-run with --allow-register-reentry "
              "only for a deliberate load into another company/database.")
        return 2

    if getattr(args, "entry_type", None) == "purchase":
        return cmd_enter_purchase(args, records)
    if getattr(args, "entry_type", None) == "sales":
        return cmd_enter_sales(args, records)
    if getattr(args, "entry_type", None) in ("payment", "receipt",
                                             "journal", "contra"):
        return cmd_enter_voucher(args, records)

    required = [f.strip() for f in (args.required or "").split(",") if f.strip()]
    report = validate_records(records, required)
    if report["missing"] and not args.allow_missing:
        print(f"\nSTOP: missing required fields {report['missing']}. "
              "Fix the file or re-run with --allow-missing.")
        return 2
    if report["duplicates"]:
        print(f"\nNote: duplicate records detected {report['duplicates']} "
              "(checkpoint will prevent double entry).")

    if getattr(args, "accounting_check", False):
        accounting = run_accounting_check(args, records)
        if not accounting["ok"] and not args.allow_accounting_errors:
            print("\nSTOP: accounting validation failed (see above). "
                  "Fix the file, or re-run with --allow-accounting-errors "
                  "only if you are sure.")
            return 2

    if not args.yes:
        if sys.stdin.isatty():
            answer = input("\nType YES to start entry: ").strip()
            if answer != "YES":
                print("Cancelled. Nothing was entered.")
                return 1
            args.yes = True
        else:
            print("\nPreview only. Re-run with --yes to actually enter the data.")
            return 1

    config = {}
    if args.config:
        config = json.loads(Path(args.config).read_text(encoding="utf-8"))

    from .entry import clear_stop, make_stop_fn
    clear_stop()
    summary = enter_records(
        records,
        target=args.target,
        output=args.output,
        checkpoint_path=args.checkpoint,
        report_path=args.report,
        config=config,
        yes=args.yes,
        stop_fn=make_stop_fn(),
    )
    try:
        with Store(getattr(args, "db", None)) as store:
            store.audit(
                "data_entry",
                f"{args.file} -> {args.target}: success={summary['success']} "
                f"failed={summary['failed']} skipped={summary['skipped']}")
    except Exception:
        pass  # audit must never break entry
    print(f"\nDone. success={summary['success']} failed={summary['failed']} "
          f"skipped={summary['skipped']} total={summary['total']}")
    _entry_stop_and_summary(args, summary)
    _maybe_report_pdf(args)
    if args.report:
        print(f"Report: {args.report}")
    if args.checkpoint:
        print(f"Checkpoint: {args.checkpoint} (re-run to resume safely)")
    return 0 if summary["failed"] == 0 else 2


def cmd_enter_purchase(args, records) -> int:
    """Purchase entry: invoice-level validation, plan, per-invoice entry."""
    report = run_purchase_check(args, records)
    if not report["ok"] and not args.allow_accounting_errors:
        print("\nSTOP: purchase validation failed (see above). "
              "Fix the file, or re-run with --allow-accounting-errors "
              "only if you are sure.")
        return 2
    config = _load_module_config(args, "purchase")
    invoices = report["invoices"]
    if getattr(args, "plan_only", False):
        plan = build_purchase_plan(invoices, config)
        print("\n" + format_purchase_plan(plan, invoices))
        return 0
    if not args.yes:
        if sys.stdin.isatty():
            answer = input("\nType YES to start purchase entry: ").strip()
            if answer != "YES":
                print("Cancelled. Nothing was entered.")
                return 1
            args.yes = True
        else:
            print("\nPreview only. Re-run with --yes to actually enter, "
                  "or --plan-only to see the exact keystroke plan.")
            return 1
    from .entry import clear_stop, make_stop_fn
    clear_stop()
    summary = enter_purchase_invoices(
        invoices,
        target=args.target,
        output=args.output,
        checkpoint_path=args.checkpoint,
        report_path=args.report,
        config=config,
        yes=args.yes,
        stop_fn=make_stop_fn(),
    )
    try:
        with Store(getattr(args, "db", None)) as store:
            store.audit(
                "purchase_entry",
                f"{args.file} -> {args.target}: invoices "
                f"success={summary['success']} failed={summary['failed']} "
                f"skipped={summary['skipped']}")
    except Exception:
        pass
    print(f"\nDone. invoices success={summary['success']} "
          f"failed={summary['failed']} skipped={summary['skipped']} "
          f"total={summary['total']}")
    _entry_stop_and_summary(args, summary)
    _maybe_report_pdf(args)
    if args.report:
        print(f"Report: {args.report}")
    if args.checkpoint:
        print(f"Checkpoint: {args.checkpoint} (per invoice; re-run to resume)")
    return 0 if summary["failed"] == 0 else 2


def cmd_purchase_plan(args) -> int:
    """Dry-run simulator: print the exact desktop sequence, type nothing."""
    records, meta = load_records_with_meta(args)
    note_register_source(args, meta)
    report = run_purchase_check(args, records)
    config = _load_module_config(args, "purchase")
    plan = build_purchase_plan(report["invoices"], config)
    print("\n" + format_purchase_plan(plan, report["invoices"]))
    return 0 if report["ok"] else 2


def cmd_enter_sales(args, records) -> int:
    """Sales entry: invoice-level validation, plan, per-invoice entry."""
    report = run_sales_check(args, records)
    if not report["ok"] and not args.allow_accounting_errors:
        print("\nSTOP: sales validation failed (see above). "
              "Fix the file, or re-run with --allow-accounting-errors "
              "only if you are sure.")
        return 2
    config = _load_module_config(args, "sales")
    invoices = report["invoices"]
    if getattr(args, "plan_only", False):
        plan = build_sales_plan(invoices, config)
        print("\n" + format_sales_plan(plan, invoices))
        return 0
    if not args.yes:
        if sys.stdin.isatty():
            answer = input("\nType YES to start sales entry: ").strip()
            if answer != "YES":
                print("Cancelled. Nothing was entered.")
                return 1
            args.yes = True
        else:
            print("\nPreview only. Re-run with --yes to actually enter, "
                  "or --plan-only to see the exact keystroke plan.")
            return 1
    from .entry import clear_stop, make_stop_fn
    clear_stop()
    summary = enter_sales_invoices(
        invoices,
        target=args.target,
        output=args.output,
        checkpoint_path=args.checkpoint,
        report_path=args.report,
        config=config,
        yes=args.yes,
        stop_fn=make_stop_fn(),
    )
    try:
        with Store(getattr(args, "db", None)) as store:
            store.audit(
                "sales_entry",
                f"{args.file} -> {args.target}: invoices "
                f"success={summary['success']} failed={summary['failed']} "
                f"skipped={summary['skipped']}")
    except Exception:
        pass
    print(f"\nDone. invoices success={summary['success']} "
          f"failed={summary['failed']} skipped={summary['skipped']} "
          f"total={summary['total']}")
    _entry_stop_and_summary(args, summary)
    _maybe_report_pdf(args)
    if args.report:
        print(f"Report: {args.report}")
    if args.checkpoint:
        print(f"Checkpoint: {args.checkpoint} (per invoice; re-run to resume)")
    return 0 if summary["failed"] == 0 else 2


def cmd_sales_plan(args) -> int:
    """Dry-run simulator: print the exact desktop sequence, type nothing."""
    records, meta = load_records_with_meta(args)
    note_register_source(args, meta)
    report = run_sales_check(args, records)
    config = _load_module_config(args, "sales")
    plan = build_sales_plan(report["invoices"], config)
    print("\n" + format_sales_plan(plan, report["invoices"]))
    return 0 if report["ok"] else 2


def cmd_enter_voucher(args, records) -> int:
    """Voucher entry: validation, plan, per-voucher entry."""
    voucher_type = args.entry_type
    report = run_voucher_check(args, records, voucher_type=voucher_type)
    if not report["ok"] and not args.allow_accounting_errors:
        print(f"\nSTOP: {voucher_type} voucher validation failed "
              "(see above). Fix the file, or re-run with "
              "--allow-accounting-errors only if you are sure.")
        return 2
    config = _load_module_config(args, voucher_type)
    vouchers = report["vouchers"]
    if getattr(args, "plan_only", False):
        plan = build_voucher_plan(
            vouchers, config, voucher_type=voucher_type,
            confirm_multi_line=getattr(args, "confirm_multi_line",
                                       False))
        print("\n" + format_voucher_plan(plan, vouchers))
        return 0
    if not args.yes:
        if sys.stdin.isatty():
            answer = input(
                f"\nType YES to start {voucher_type} voucher entry: "
            ).strip()
            if answer != "YES":
                print("Cancelled. Nothing was entered.")
                return 1
            args.yes = True
        else:
            print("\nPreview only. Re-run with --yes to actually enter, "
                  f"or --plan-only / {voucher_type}-plan to see the "
                  "exact keystroke plan.")
            return 1
    from .entry import clear_stop, make_stop_fn
    clear_stop()
    summary = enter_vouchers(
        vouchers,
        target=args.target,
        output=args.output,
        checkpoint_path=args.checkpoint,
        report_path=args.report,
        config=config,
        voucher_type=voucher_type,
        yes=args.yes,
        stop_fn=make_stop_fn(),
        confirm_multi_line=getattr(args, "confirm_multi_line", False),
    )
    try:
        with Store(getattr(args, "db", None)) as store:
            store.audit(
                f"{voucher_type}_voucher_entry",
                f"{args.file} -> {args.target}: vouchers "
                f"success={summary['success']} failed={summary['failed']} "
                f"skipped={summary['skipped']}")
    except Exception:
        pass
    print(f"\nDone. vouchers success={summary['success']} "
          f"failed={summary['failed']} skipped={summary['skipped']} "
          f"total={summary['total']}")
    _entry_stop_and_summary(args, summary)
    _maybe_report_pdf(args)
    if args.report:
        print(f"Report: {args.report}")
    if args.checkpoint:
        print(f"Checkpoint: {args.checkpoint} (per voucher; re-run to resume)")
    return 0 if summary["failed"] == 0 else 2


def cmd_voucher_plan(args) -> int:
    """Dry-run simulator: print the exact desktop sequence, type nothing."""
    records, meta = load_records_with_meta(args)
    note_register_source(args, meta)
    voucher_type = args.entry_type
    report = run_voucher_check(args, records, voucher_type=voucher_type)
    config = _load_module_config(args, voucher_type)
    plan = build_voucher_plan(
        report["vouchers"], config, voucher_type=voucher_type,
        confirm_multi_line=getattr(args, "confirm_multi_line", False))
    print("\n" + format_voucher_plan(plan, report["vouchers"]))
    return 0 if report["ok"] else 2


def cmd_self_test(_args) -> int:
    from .selftest import format_self_test, run_self_test

    result = run_self_test()
    print(format_self_test(result))
    return 0 if result["ok"] else 2


def cmd_chat(args) -> int:
    from .brain import chat

    message = " ".join(args.text)
    with Store(args.db) as store:
        print(chat(message, store=store,
                   provider=getattr(args, "provider", None)))
    return 0


def cmd_plan_command(args) -> int:
    from .brain import execute_plan, plan_command

    plan = plan_command(" ".join(args.text),
                        use_llm=not args.no_llm)
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    if args.execute:
        with Store(args.db) as store:
            results = execute_plan(plan, confirmed=args.yes,
                                   store=store)
        for result in results:
            print(f"[{result['status']}] {result['action']}: "
                  f"{result['message']}")
        return 0 if all(r["status"] == "success" for r in results) else 2
    return 0


def cmd_doc_extract(args) -> int:
    from .brain import extract_entry_records

    result = extract_entry_records(args.file, module=args.module)
    if result.get("is_register"):
        print("⚠️ এটি Register/Voucher List export — আগেই এন্ট্রি করা "
              "তথ্য, আবার এন্ট্রি দিলে ডুপ্লিকেট হবে।")
    print(f"Source: {result['source']} | "
          f"{len(result['records'])} record(s) — preview:")
    print_records(result["records"], limit=args.limit)
    if args.output:
        Path(args.output).write_text(
            json.dumps(result["records"], ensure_ascii=False,
                       indent=2), encoding="utf-8")
        print(f"Saved: {args.output}")
    return 0


def cmd_master_import(args) -> int:
    from .masterdata import (append_master_names, import_master_list,
                             master_path)

    names = import_master_list(args.file, column=args.column)
    target = Path(args.output) if args.output else master_path(args.kind)
    result = append_master_names(target, names)
    print(f"Master {args.kind}: {len(names)} name(s) read, "
          f"{len(result['added'])} added, "
          f"{len(result['skipped'])} already known, "
          f"total {result['total']} -> {result['path']}")
    try:
        with Store(args.db) as store:
            store.audit("master_import",
                        f"{args.kind} from {args.file}: "
                        f"+{len(result['added'])}")
    except Exception:
        pass
    return 0


def cmd_bankrec(args) -> int:
    """Bank reconciliation: statement vs book entries."""
    from .bankrec import (format_bankrec_report, reconcile_files,
                          write_bankrec_csv)

    report = reconcile_files(
        args.statement, args.book,
        bank_ledger=getattr(args, "bank_ledger", None),
        date_window_days=args.date_window,
        tolerance=args.tolerance,
        opening_balance=getattr(args, "opening_balance", None),
        book_opening_balance=getattr(args, "book_opening_balance",
                                     None))
    print(format_bankrec_report(report))
    output = getattr(args, "report", None)
    if getattr(args, "bankrec_action", None) == "report" and not output:
        output = "bankrec-report.csv"
    if output:
        write_bankrec_csv(report, output)
        print(f"\nCSV report: {output}")
    if getattr(args, "pdf", None):
        from .maintenance import write_pdf_report

        result = write_pdf_report(
            args.pdf, "JARVIS bank reconciliation",
            format_bankrec_report(report).splitlines(),
            subtitle=f"{args.statement} vs {args.book}")
        print(f"PDF report: {result['path']} "
              f"({result['pages']} page(s))")
    if getattr(args, "json", False):
        print(json.dumps(report, ensure_ascii=False, indent=2,
                         default=str))
    return 0 if report["summary"]["reconciled"] else 2


def _load_env_file() -> None:
    """Load .env into the environment (JARVIS_UPDATE_*, data dirs)."""
    try:
        Settings.from_env()
    except Exception:
        pass


def _maintenance_sources(args) -> dict:
    sources = {}
    for attr, key in (("env_file", "env_file"), ("db", "db_file"),
                      ("master_dir", "master_dir"),
                      ("profiles_dir", "profiles_dir"),
                      ("reports_dir", "reports_dir")):
        value = getattr(args, attr, None)
        if value:
            sources[key] = value
    return sources


def cmd_backup(args) -> int:
    _load_env_file()
    from .maintenance import create_backup

    if args.include_secrets:
        print("⚠️ --include-secrets: ব্যাকআপে আসল .env সিক্রেট "
              "(API key/password) থাকবে — শেয়ার করবেন না! / "
              "WARNING: this backup will contain real .env secrets. "
              "Do not share it.")
    output = args.output or (
        "jarvis-backup-"
        + __import__("datetime").datetime.now().strftime(
            "%Y%m%d-%H%M%S") + ".zip")
    result = create_backup(
        output, include_secrets=args.include_secrets,
        overwrite=args.force, sources=_maintenance_sources(args) or None)
    print(f"ব্যাকআপ তৈরি / Backup created: {result['path']} "
          f"({result['files']} file(s), manifest + checksums inside)")
    for note in result["notes"]:
        print(f"  note: {note}")
    if result.get("warning"):
        print(result["warning"])
    else:
        print("সিক্রেট ছাড়া ব্যাকআপ (.env-এর গোপন মান বাদ) / "
              "Secret-safe backup (no .env secret values inside).")
    return 0


def cmd_restore(args) -> int:
    _load_env_file()
    from .maintenance import restore_backup, verify_backup

    if getattr(args, "verify_only", False):
        check = verify_backup(args.backup)
        manifest = check["manifest"]
        print(f"Backup: {check['path']} | JARVIS "
              f"{manifest.get('jarvis_version')} | created "
              f"{manifest.get('created_at')} | "
              f"{len(manifest.get('files', []))} file(s) | "
              f"secrets included: {manifest.get('include_secrets')}")
        if check["ok"]:
            print("✅ যাচাই ঠিক আছে (manifest + checksum) / "
                  "Verification OK.")
            return 0
        for problem in check["problems"]:
            print(f"  PROBLEM: {problem}")
        return 2
    result = restore_backup(
        args.backup, confirmed=args.yes,
        destinations=_maintenance_sources(args) or None)
    print(f"Restore সম্পন্ন / Restored from {result['path']}:")
    for path in result["restored"]:
        print(f"  {path}")
    for path in result["backed_up_existing"]:
        print(f"  (previous file kept as {path})")
    return 0


def cmd_update_check(args) -> int:
    _load_env_file()
    from .maintenance import check_for_update

    result = check_for_update(source=getattr(args, "source", None))
    print(result["message_bn"])
    print(result["message_en"])
    if result.get("notes"):
        print(result["notes"])
    # Offline / not configured is not a failure of JARVIS itself.
    return 0


def cmd_report_pdf(args) -> int:
    from .maintenance import entry_report_pdf

    result = entry_report_pdf(args.report, args.output,
                              title=args.title)
    print(f"PDF report: {result['path']} ({result['pages']} page(s))"
          + (" — Bengali text shown with English labels/placeholders "
             "in the PDF (no Bengali font embedded); the CSV/TXT "
             "report has the full text"
             if result["bengali_fallback"] else ""))
    return 0


def cmd_master(args) -> int:
    _load_env_file()
    """Master-data editor: list/add/remove party/item/ledger/bank."""
    from .maintenance import master_add, master_list, master_remove

    if args.master_action == "list":
        result = master_list(args.kind, master_dir=args.master_dir,
                             file=args.file)
        print(f"Master {args.kind} ({result['total']}) — "
              f"{result['path']}")
        for name in result["names"]:
            print(f"  {name}")
        return 0
    if args.master_action == "add":
        result = master_add(args.kind, args.names,
                            master_dir=args.master_dir, file=args.file)
        print(f"Master {args.kind}: added {result['added']}, "
              f"already known {result['skipped']}, "
              f"total {result['total']} -> {result['path']}")
        return 0
    result = master_remove(args.kind, args.names,
                           master_dir=args.master_dir, file=args.file)
    print(f"Master {args.kind}: removed {result['removed']}, "
          f"total {result['total']} -> {result['path']}")
    return 0


def cmd_stop(_args) -> int:
    from .entry import request_stop

    path = request_stop()
    print(f"জরুরি স্টপ সেট করা হয়েছে / emergency stop requested: {path}")
    return 0

def cmd_mail(args) -> int:
    from .mailcal import (MailCalError, list_recent_mail, mail_status,
                          search_mail, send_mail)

    try:
        if args.mail_action == "status":
            print(json.dumps(mail_status(), ensure_ascii=False, indent=2))
        elif args.mail_action == "list":
            for msg in list_recent_mail(limit=args.limit):
                print(f"{msg.get('date', '')} | {msg.get('from', '')} | "
                      f"{msg.get('subject', '')}")
        elif args.mail_action == "search":
            for msg in search_mail(" ".join(args.query), limit=args.limit):
                print(f"{msg.get('date', '')} | {msg.get('from', '')} | "
                      f"{msg.get('subject', '')}")
        elif args.mail_action == "send":
            print(send_mail(args.to, args.subject, " ".join(args.body),
                            confirmed=args.yes))
            with Store(args.db) as store:
                store.audit("mail_send", f"to={args.to} "
                                         f"subject={args.subject}")
    except MailCalError as exc:
        print(f"Mail error: {exc}", file=sys.stderr)
        return 2
    return 0


def cmd_calendar(args) -> int:
    from .mailcal import (MailCalError, add_event, calendar_status,
                          list_events)

    try:
        if args.cal_action == "status":
            print(json.dumps(calendar_status(), ensure_ascii=False,
                             indent=2))
        elif args.cal_action == "list":
            for event in list_events(days=args.days):
                print(f"{event.get('start')} -> {event.get('end')} | "
                      f"{event.get('title', '')}")
        elif args.cal_action == "add":
            event = add_event(" ".join(args.title), args.start, args.end,
                              confirmed=args.yes,
                              description=args.description or "",
                              location=args.location or "")
            print(f"Event added: {event}")
            with Store(args.db) as store:
                store.audit("calendar_add", str(event))
    except MailCalError as exc:
        print(f"Calendar error: {exc}", file=sys.stderr)
        return 2
    return 0


def cmd_schedule(args) -> int:
    from .scheduler import Scheduler, SchedulerError

    try:
        with Scheduler(args.db) as sched:
            if args.sched_action == "add":
                task_id = sched.add_task(args.name, args.action,
                                         " ".join(args.payload),
                                         args.spec,
                                         confirmed=args.yes)
                print(f"Scheduled task #{task_id}: {args.name} "
                      f"({args.spec})")
            elif args.sched_action == "list":
                for task in sched.list_tasks():
                    state = "on" if task["enabled"] else "off"
                    print(f"#{task['id']} [{state}] {task['name']} | "
                          f"{task['action']}: {task['payload']} | "
                          f"{task['spec']} | next: {task['next_run']}")
            elif args.sched_action == "remove":
                print("Removed." if sched.remove_task(args.task_id)
                      else "Task not found.")
            elif args.sched_action == "enable":
                print("Enabled." if sched.set_enabled(args.task_id, True)
                      else "Task not found.")
            elif args.sched_action == "disable":
                print("Disabled."
                      if sched.set_enabled(args.task_id, False)
                      else "Task not found.")
    except SchedulerError as exc:
        print(f"Schedule error: {exc}", file=sys.stderr)
        return 2
    return 0


def cmd_daemon(args) -> int:
    from .scheduler import run_daemon

    print("JARVIS daemon চলছে (reminder + scheduled task)। "
          "বন্ধ করতে Ctrl+C।")
    iterations = run_daemon(poll_seconds=args.poll)
    print(f"Daemon stopped after {iterations} cycle(s).")
    return 0


def cmd_computer(args) -> int:
    from . import computer

    try:
        if args.comp_action == "close":
            print(computer.close_app(args.name, confirmed=args.yes))
        elif args.comp_action == "search":
            print(computer.search_web(" ".join(args.query)))
        elif args.comp_action == "clipboard-get":
            print(computer.get_clipboard())
        elif args.comp_action == "clipboard-set":
            print(computer.set_clipboard(" ".join(args.text)))
        elif args.comp_action == "volume":
            if args.level is None:
                print(json.dumps(computer.get_volume(),
                                 ensure_ascii=False))
            else:
                print(computer.set_volume(args.level))
        elif args.comp_action == "brightness":
            if args.level is None:
                print(json.dumps(computer.get_brightness(),
                                 ensure_ascii=False))
            else:
                print(computer.set_brightness(args.level))
        elif args.comp_action == "processes":
            for proc in computer.list_processes(limit=args.limit):
                print(f"{proc.get('pid', ''):>8}  {proc.get('name', '')}")
        elif args.comp_action == "status":
            print(json.dumps(computer.computer_status(),
                             ensure_ascii=False, indent=2))
    except computer.ComputerError as exc:
        print(f"Computer error: {exc}", file=sys.stderr)
        return 2
    return 0


def cmd_setup(args) -> int:
    from .setup_wizard import (SetupError, apply_setup, run_setup_wizard,
                               setup_status)

    if args.gui:
        return 0 if run_setup_wizard() else 1
    values: dict[str, Any] = {}
    if args.language:
        values["language"] = args.language
    if args.provider_order:
        values["provider_order"] = args.provider_order
    if args.gemini_model:
        values["gemini_model"] = args.gemini_model
    if args.openrouter_model:
        values["openrouter_model"] = args.openrouter_model
    if args.ask_keys:
        import getpass

        print("API key টাইপ করুন (দেখা যাবে না; খালি রাখলে আগেরটাই "
              "থাকবে)। Key কখনো চ্যাটে পাঠাবেন না।")
        gemini_key = getpass.getpass("Gemini API key: ").strip()
        openrouter_key = getpass.getpass(
            "OpenRouter API key: ").strip()
        if gemini_key:
            values["gemini_api_key"] = gemini_key
        if openrouter_key:
            values["openrouter_api_key"] = openrouter_key
    if values:
        try:
            result = apply_setup(values, test=args.test)
        except SetupError as exc:
            print(f"Setup error: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(result, ensure_ascii=False, indent=2,
                         default=str))
    print(json.dumps(setup_status(), ensure_ascii=False, indent=2))
    return 0


def cmd_calibrate_wizard(args) -> int:
    from .calibrate import (CalibrateError, apply_profile,
                            capture_click_point, capture_window_rect,
                            load_profile, new_profile, parse_point,
                            parse_rect, profile_missing, profile_status,
                            save_profile, screen_size, test_click)

    try:
        if not args.module:
            for module, info in profile_status().items():
                state = ("complete" if info["complete"]
                         else "missing: " + ", ".join(info["missing"]))
                print(f"{module:10} {state}")
            print("\nCalibrate: python -m jarvis calibrate-wizard "
                  "<module> --capture  (or --window-rect/--save/--yes)")
            return 0
        profile = load_profile(args.module) or new_profile(args.module)
        if args.capture:
            print("Troyee window-এর উপরের-বাম কোণে মাউস রেখে Enter, "
                  "তারপর নিচের-ডান কোণে রেখে Enter চাপুন।")
            profile["window_rect"] = capture_window_rect()
            for point in ("save", "yes", "apply", "first_field",
                          "next_cell"):
                profile["click_points"][point] = capture_click_point(
                    point)
            profile["screen_size"] = screen_size()
        if args.window_rect:
            profile["window_rect"] = parse_rect(args.window_rect)
        for point in ("save", "yes", "apply", "first_field",
                      "next_cell"):
            value = getattr(args, point)
            if value:
                profile["click_points"][point] = parse_point(value)
        if args.screen_size:
            profile["screen_size"] = parse_point(args.screen_size)
        elif profile.get("screen_size") is None:
            profile["screen_size"] = screen_size()
        if args.verification:
            for key in profile["verification"]:
                profile["verification"][key] = args.verification
        if args.test_click:
            point = profile["click_points"].get(args.test_click)
            if not point:
                print(f"No {args.test_click} point calibrated yet.",
                      file=sys.stderr)
                return 2
            print(test_click(point))
            return 0
        path = save_profile(profile)
        missing = profile_missing(profile)
        print(f"Calibration profile saved: {path}")
        print("Complete — live entry ready after 1-entry test."
              if not missing
              else "Still missing: " + ", ".join(missing))
        if args.export_config:
            config = apply_profile(profile)
            Path(args.export_config).write_text(
                json.dumps(config, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8")
            print(f"Entry config exported: {args.export_config} "
                  f"(use with enter --config)")
    except CalibrateError as exc:
        print(f"Calibration error: {exc}", file=sys.stderr)
        return 2
    return 0


def cmd_demo(args) -> int:
    out_dir = Path(args.out_dir)
    samples = make_samples(out_dir / "samples")
    mapping_path = out_dir / "mapping.json"
    mapping_path.parent.mkdir(parents=True, exist_ok=True)
    mapping_path.write_text(
        json.dumps(SAMPLE_MAPPING, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Sample Excel: {samples['xlsx']}")
    print(f"Sample CSV:   {samples['csv']}\n")

    records = apply_mapping(read_document(samples["xlsx"]), SAMPLE_MAPPING)
    print(f"Preview ({len(records)} records, after mapping + normalization):")
    print_records(records)

    output = out_dir / "entered.csv"
    summary = enter_records(
        records,
        target="dry-run",
        output=output,
        checkpoint_path=out_dir / "checkpoint.json",
        report_path=out_dir / "report.csv",
        yes=True,
    )
    print(f"\nSample entry done. success={summary['success']} "
          f"failed={summary['failed']} skipped={summary['skipped']}")
    print(f"Entered data: {output}")
    print(f"Report:       {out_dir / 'report.csv'}")
    print("Run again: records are skipped via checkpoint (no duplicates).")
    return 0


def cmd_make_samples(args) -> int:
    paths = make_samples(args.out_dir)
    print(f"Created {paths['xlsx']} and {paths['csv']}")
    return 0


def cmd_remember(args) -> int:
    with Store(args.db) as store:
        memory_id = store.remember(" ".join(args.text), tags=args.tags or "")
    print(f"Remembered (id={memory_id}). / মনে রাখলাম।")
    return 0


def cmd_recall(args) -> int:
    with Store(args.db) as store:
        rows = store.recall(" ".join(args.query), limit=args.limit)
    if not rows:
        print("Nothing remembered yet. / এখনো কিছু মনে রাখা হয়নি।")
    for row in rows:
        tags = f" [{row['tags']}]" if row["tags"] else ""
        print(f"#{row['id']} {row['created_at']}{tags}  {row['text']}")
    return 0


def cmd_forget(args) -> int:
    with Store(args.db) as store:
        removed = store.forget(args.id)
    print("Forgotten." if removed else f"No memory with id={args.id}.")
    return 0 if removed else 2


def cmd_remind(args) -> int:
    due = parse_when(args.when)
    with Store(args.db) as store:
        reminder_id = store.add_reminder(" ".join(args.text), due)
    print(f"Reminder #{reminder_id} set for {due.isoformat(timespec='minutes')}.")
    return 0


def cmd_reminders(args) -> int:
    with Store(args.db) as store:
        if args.done is not None:
            ok = store.complete_reminder(args.done)
            print("Done." if ok else f"No pending reminder id={args.done}.")
            return 0 if ok else 2
        rows = store.due_reminders() if args.due else store.list_reminders(
            include_done=args.all)
    if not rows:
        print("No due reminders. / কোনো রিমাইন্ডার বাকি নেই।" if args.due
              else "No reminders. / কোনো রিমাইন্ডার নেই।")
    for row in rows:
        mark = "done" if row["done"] else "pending"
        print(f"#{row['id']} {row['due_at']} [{mark}]  {row['text']}")
    return 0


def cmd_files(args) -> int:
    rows = (recent_files(args.path, limit=args.limit) if args.recent
            else search_files(args.path, args.pattern, limit=args.limit))
    for row in rows:
        print(f"{row['modified']}  {row['size']:>10}  [{row['category']}]  "
              f"{row['path']}")
    print(f"{len(rows)} file(s).")
    return 0


def cmd_organize(args) -> int:
    plan = organize_plan(args.path)
    if not plan:
        print("Nothing to organize. / গোছানোর মতো ফাইল নেই।")
        return 0
    for move in plan:
        print(f"{move['source']}  ->  {move['destination']}")
    if not args.apply:
        print(f"\nDry-run: {len(plan)} file(s) would move. "
              "Re-run with --apply --yes to actually move them.")
        return 0
    if not args.yes:
        print("\nRefusing to move files without --yes. Nothing was moved.")
        return 1
    with Store(args.db) as store:
        done = apply_organize(plan, store=store)
    print(f"\nMoved {len(done)} file(s). Audit log has undo information "
          "(python -m jarvis audit).")
    return 0


def cmd_audit(args) -> int:
    with Store(args.db) as store:
        rows = store.audit_entries(limit=args.limit)
    for row in rows:
        undo = f"  undo={row['undo_json']}" if row["undo_json"] else ""
        print(f"#{row['id']} {row['created_at']} {row['action']}: "
              f"{row['detail']}{undo}")
    if not rows:
        print("Audit log is empty.")
    return 0


def cmd_skills(args) -> int:
    if args.enable or args.disable:
        skill = set_skill(args.enable or args.disable, bool(args.enable))
        print(f"{skill['name']}: {'enabled' if skill['enabled'] else 'disabled'}")
        return 0
    for skill in list_skills():
        state = "on " if skill["enabled"] else "off"
        print(f"[{state}] {skill['name']:<16} ({skill['status']})  "
              f"{skill['description']}")
    return 0


def cmd_voice(args) -> int:
    if args.speak:
        speak(" ".join(args.speak))
        return 0
    if args.listen:
        text = listen_once()
        print(f"Heard: {text}")
        if args.ask:
            print("JARVIS: " + LLMRouter().ask(text))
        return 0
    status = voice_status()
    print(f"SpeechRecognition: {'OK' if status['speech_recognition'] else 'not installed'}")
    print(f"pyttsx3 (TTS):     {'OK' if status['pyttsx3'] else 'not installed'}")
    print(f"Language: {status['language']} (set JARVIS_LANGUAGE=bn-BD or en-US)")
    print("Use: python -m jarvis voice --listen --ask | "
          "python -m jarvis voice --speak \"আসসালামু আলাইকুম\"")
    return 0


def cmd_screenshot(args) -> int:
    path = capture_screenshot(args.output)
    print(f"Screenshot saved: {path}")
    return 0


def cmd_vision_ask(args) -> int:
    print(ask_about_image(args.image, " ".join(args.question)))
    return 0


def cmd_ocr(args) -> int:
    text = ocr_pdf(args.file, lang=args.lang)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(f"OCR text written to {args.output} ({len(text)} chars).")
    else:
        print(text)
    return 0


def cmd_calibrate(args) -> int:
    """Build a desktop-entry config from the user's real entry screen."""
    header_fields = [f.strip() for f in
                     (getattr(args, "header_fields", "") or "").split(",")
                     if f.strip()]
    line_fields = [f.strip() for f in
                   (getattr(args, "line_fields", "") or "").split(",")
                   if f.strip()]
    fields = [f.strip() for f in (args.fields or "").split(",") if f.strip()]
    if header_fields or line_fields:
        fields = header_fields + [f for f in line_fields
                                  if f not in header_fields]
    if args.coords:
        coordinates = parse_coordinates(args.coords)
    elif args.interactive:
        print("Open Troyee, log in yourself, and open the entry screen. "
              "Keep its window in the same position/size during entry.")
        coordinates = capture_coordinates_interactive(fields)
    else:
        coordinates = {}
        print("No coordinates: config will rely on Tab order only. "
              "Use --interactive to record mouse positions, or "
              "--coords field=x,y;...")
    config = build_desktop_config(
        fields, coordinates=coordinates, entry_type=args.entry_type,
        submit_key=args.submit_key, new_record_key=args.new_record_key,
        header_fields=header_fields or None,
        line_fields=line_fields or None,
        add_line_key=getattr(args, "add_line_key", None),
        save_key=getattr(args, "save_key", None),
        screenshot_dir=None if args.no_screenshots else args.screenshot_dir)
    path = save_config(config, args.output)
    print(f"Desktop config saved: {path}")
    print("Next: test with 2-3 records first, e.g.")
    print(f"  python -m jarvis enter your-file.xlsx --target desktop "
          f"--config {args.output} --accounting-check --yes")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jarvis", description="JARVIS")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="Check installation and API keys").set_defaults(
        func=cmd_doctor)

    ask = sub.add_parser("ask", help="Ask Gemini/OpenRouter")
    ask.add_argument("prompt", nargs="+")
    ask.add_argument("--provider", choices=["auto", "gemini", "openrouter"])
    ask.set_defaults(func=cmd_ask)

    def add_document_args(p):
        p.add_argument("file", help=".xlsx / .xls / .csv / .pdf file "
                                    "(Troyee Purchase/Sales Register "
                                    "exports are auto-detected)")
        p.add_argument("--mapping", help="Mapping JSON (source column -> target field)")
        p.add_argument("--required", help="Comma-separated required fields")
        p.add_argument("--all-sheets", action="store_true", help="Read all Excel sheets")
        p.add_argument("--ai-extract", action="store_true",
                       help="PDF only: use LLM to structure unstructured text")
        p.add_argument("--limit", type=int, default=20, help="Preview row limit")
        p.add_argument("--accounting-check", action="store_true",
                       help="Validate voucher records (debit=credit, dates, "
                            "amounts, duplicate vouchers) before entry")
        p.add_argument("--entry-type",
                       choices=["journal", "payment", "receipt", "contra",
                                "sales", "purchase"],
                       help="Entry type label for accounting check")
        p.add_argument("--ledgers",
                       help="Comma-separated known ledger names; others are "
                            "flagged as unknown")
        p.add_argument("--ledgers-file",
                       help="File with known ledger names (one per line)")
        p.add_argument("--suppliers-file",
                       help="Purchase: file with known supplier names "
                            "(one per line); others are flagged")
        p.add_argument("--customers-file",
                       help="Sales: file with known customer names "
                            "(one per line); others are flagged")
        p.add_argument("--items-file",
                       help="Purchase/Sales: file with known item names "
                            "(one per line); others are flagged")
        p.add_argument("--stock-file",
                       help="Sales: stock list 'item = qty' per line; "
                            "selling more than stock is a warning")
        p.add_argument("--parties-file",
                       help="Payment/Receipt: file with known party "
                            "names (one per line); others are flagged")
        p.add_argument("--party-balances-file",
                       help="Payment/Receipt: party balances "
                            "'party = balance' per line; paying/"
                            "receiving more than the balance warns")
        p.add_argument("--ledger-types-file",
                       help="Contra: ledger master types "
                            "'ledger = type' per line (cash/bank/"
                            "expense/...); a contra ledger whose "
                            "type is not cash/bank is an error")
        p.add_argument("--tolerance", default="1.00",
                       help="Purchase/Sales/Voucher: allowed money "
                            "difference when checking line/invoice/"
                            "voucher totals (default 1.00)")
        p.add_argument("--allow-register-reentry", action="store_true",
                       help="Allow entering a Troyee Purchase/Sales "
                            "Register or Payment/Receipt/Journal/Contra "
                            "Voucher List export (already-entered "
                            "data) — only for loading into another "
                            "company/database")
        p.add_argument("--vat-percent-base", default="gross",
                       choices=["gross", "net"],
                       help="Sales: a VAT percent applies to gross "
                            "(qty x rate, default) or net (gross "
                            "minus discount); the plan types the "
                            "computed VAT amount")
        p.add_argument("--confirm-multi-line", action="store_true",
                       help="Voucher: allow >2-line vouchers via "
                            "supervised user_confirm entry (pause + "
                            "Dr/Cr check per extra line); blocked "
                            "by default")

    preview = sub.add_parser("preview", help="Preview records before entry")
    add_document_args(preview)
    preview.add_argument("--suggest-targets",
                         help="Comma-separated target fields for mapping suggestion")
    preview.set_defaults(func=cmd_preview)

    validate = sub.add_parser(
        "validate",
        help="Accounting validation only (debit=credit etc.), no entry")
    add_document_args(validate)
    validate.set_defaults(func=cmd_validate, accounting_check=True)

    purchase_plan = sub.add_parser(
        "purchase-plan",
        help="Purchase dry-run: validate invoices and print the exact "
             "desktop entry sequence (types nothing)")
    add_document_args(purchase_plan)
    purchase_plan.add_argument(
        "--config", help="Desktop purchase config JSON (header/line fields, "
                         "add-line/save/new-invoice keys or clicks)")
    purchase_plan.set_defaults(func=cmd_purchase_plan, entry_type="purchase")

    sales_plan = sub.add_parser(
        "sales-plan",
        help="Sales dry-run: validate invoices and print the exact "
             "desktop entry sequence (types nothing; Sales screen "
             "live entry blocked until calibrated)")
    add_document_args(sales_plan)
    sales_plan.add_argument(
        "--config", help="Desktop sales config JSON (header/line fields, "
                         "add-line/save/new-invoice keys or clicks)")
    sales_plan.set_defaults(func=cmd_sales_plan, entry_type="sales")

    for _vtype in ("payment", "receipt", "journal", "contra"):
        voucher_plan = sub.add_parser(
            f"{_vtype}-plan",
            help=f"{_vtype.capitalize()} voucher dry-run: validate "
                 "vouchers and print the exact desktop entry sequence "
                 "(types nothing"
                 + ("; Contra screen confirmed by screenshots, "
                    "Cr From first, keyboard flow assumed; live "
                    "entry blocked until calibrated)"
                    if _vtype == "contra" else
                    "; live entry blocked until calibrated)"))
        add_document_args(voucher_plan)
        voucher_plan.add_argument(
            "--config",
            help=f"Desktop {_vtype} voucher config JSON (header/line "
                 "fields, add-line/save/new-voucher keys or clicks)")
        voucher_plan.set_defaults(func=cmd_voucher_plan,
                                  entry_type=_vtype)

    generic_voucher_plan = sub.add_parser(
        "voucher-plan",
        help="Payment/Receipt/Journal/Contra voucher dry-run "
             "(choose with "
             "--type; types nothing)")
    add_document_args(generic_voucher_plan)
    generic_voucher_plan.add_argument(
        "--type", dest="entry_type", required=True,
        choices=["payment", "receipt", "journal", "contra"],
        help="Voucher type: payment, receipt, journal or contra")
    generic_voucher_plan.add_argument(
        "--config", help="Desktop voucher config JSON")
    generic_voucher_plan.set_defaults(func=cmd_voucher_plan)

    enter = sub.add_parser("enter", help="Enter records into target software")
    add_document_args(enter)
    enter.add_argument("--target", default="dry-run",
                       choices=["dry-run", "file", "web", "desktop"])
    enter.add_argument("--output", default="entered.csv",
                       help="Output CSV/Excel for dry-run/file target")
    enter.add_argument("--config", help="Web/desktop entry config JSON")
    enter.add_argument("--checkpoint", default="jarvis-checkpoint.json")
    enter.add_argument("--report", default="jarvis-report.csv")
    enter.add_argument("--allow-missing", action="store_true")
    enter.add_argument("--allow-accounting-errors", action="store_true",
                       help="Enter even if --accounting-check fails (not "
                            "recommended)")
    enter.add_argument("--yes", action="store_true",
                       help="Confirm real entry (required for web/desktop)")
    enter.add_argument("--plan-only", action="store_true",
                       help="Purchase/Sales/Payment/Receipt/Journal/Contra "
                            "only: print the keystroke/click plan "
                            "and enter nothing")
    enter.add_argument("--db", help="SQLite DB path for audit log "
                                    "(default ~/.jarvis/jarvis.db)")
    enter.add_argument("--report-pdf",
                       help="Also write a PDF summary of the entry "
                            "report to this path")
    enter.set_defaults(func=cmd_enter)

    demo = sub.add_parser("sample-run", aliases=["demo"],
                          help="Offline sample run (checkpoint/report check)")
    demo.add_argument("--out-dir", default="demo_output")
    demo.set_defaults(func=cmd_demo)

    samples = sub.add_parser("make-samples", help="Generate sample Excel/CSV")
    samples.add_argument("--out-dir", default="samples")
    samples.set_defaults(func=cmd_make_samples)

    open_cmd = sub.add_parser("open", help="Open a URL, file, folder or app")
    open_cmd.add_argument("target")
    open_cmd.set_defaults(func=lambda a: print(open_target(a.target)) or 0)

    ls = sub.add_parser("ls", help="List a folder")
    ls.add_argument("path", nargs="?", default=".")
    ls.set_defaults(
        func=lambda a: [print(f"{e['type']:6} {e['size']:>10}  {e['name']}")
                        for e in list_folder(a.path)] and 0)

    sub.add_parser("sysinfo", help="System information").set_defaults(
        func=lambda a: print(json.dumps(system_info(), indent=2)) or 0)

    shell = sub.add_parser("shell", help="Run a shell command (needs --yes)")
    shell.add_argument("command_text", nargs="+")
    shell.add_argument("--yes", action="store_true")
    shell.set_defaults(
        func=lambda a: print(safe_shell(" ".join(a.command_text), confirmed=a.yes)) or 0)

    def add_db(p):
        p.add_argument("--db", help="SQLite DB path (default ~/.jarvis/jarvis.db)")

    remember = sub.add_parser("remember", help="Save a long-term memory note")
    remember.add_argument("text", nargs="+")
    remember.add_argument("--tags", help="Comma-separated tags")
    add_db(remember)
    remember.set_defaults(func=cmd_remember)

    recall = sub.add_parser("recall", help="Search/list memory notes")
    recall.add_argument("query", nargs="*")
    recall.add_argument("--limit", type=int, default=20)
    add_db(recall)
    recall.set_defaults(func=cmd_recall)

    forget = sub.add_parser("forget", help="Delete a memory note by id")
    forget.add_argument("id", type=int)
    add_db(forget)
    forget.set_defaults(func=cmd_forget)

    remind = sub.add_parser(
        "remind", help="Add a reminder: remind \"text\" --when \"tomorrow 09:00\"")
    remind.add_argument("text", nargs="+")
    remind.add_argument("--when", required=True,
                        help="'2026-12-24 09:00', '09:00', '+30m', '+2h', "
                             "'tomorrow 09:00'")
    add_db(remind)
    remind.set_defaults(func=cmd_remind)

    reminders = sub.add_parser("reminders", help="List reminders / due check")
    reminders.add_argument("--due", action="store_true",
                           help="Only reminders due now or earlier")
    reminders.add_argument("--all", action="store_true",
                           help="Include completed reminders")
    reminders.add_argument("--done", type=int, metavar="ID",
                           help="Mark reminder ID as done")
    add_db(reminders)
    reminders.set_defaults(func=cmd_reminders)

    files_cmd = sub.add_parser("files", help="Search files by pattern")
    files_cmd.add_argument("path", nargs="?", default=".")
    files_cmd.add_argument("--pattern", default="*",
                           help="Glob pattern, e.g. '*.xlsx' or '*invoice*'")
    files_cmd.add_argument("--recent", action="store_true",
                           help="Most recently modified first")
    files_cmd.add_argument("--limit", type=int, default=50)
    files_cmd.set_defaults(func=cmd_files)

    organize = sub.add_parser(
        "organize", help="Organize a folder by file type (dry-run default)")
    organize.add_argument("path", nargs="?", default=".")
    organize.add_argument("--apply", action="store_true",
                          help="Actually move files (also needs --yes)")
    organize.add_argument("--yes", action="store_true")
    add_db(organize)
    organize.set_defaults(func=cmd_organize)

    audit = sub.add_parser("audit", help="Show audit log of JARVIS actions")
    audit.add_argument("--limit", type=int, default=20)
    add_db(audit)
    audit.set_defaults(func=cmd_audit)

    skills = sub.add_parser("skills", help="List/enable/disable skills")
    skills.add_argument("--enable", metavar="NAME")
    skills.add_argument("--disable", metavar="NAME")
    skills.set_defaults(func=cmd_skills)

    voice = sub.add_parser("voice", help="Voice status / listen / speak (optional)")
    voice.add_argument("--listen", action="store_true")
    voice.add_argument("--ask", action="store_true",
                       help="With --listen: send heard text to Gemini/OpenRouter")
    voice.add_argument("--speak", nargs="+", metavar="TEXT")
    voice.set_defaults(func=cmd_voice)

    shot = sub.add_parser("screenshot", help="Capture screenshot (optional deps)")
    shot.add_argument("--output", default="screenshot.png")
    shot.set_defaults(func=cmd_screenshot)

    vision = sub.add_parser("vision-ask",
                            help="Ask Gemini about an image/screenshot")
    vision.add_argument("image")
    vision.add_argument("question", nargs="+")
    vision.set_defaults(func=cmd_vision_ask)

    ocr = sub.add_parser("ocr", help="OCR a scanned PDF (optional deps)")
    ocr.add_argument("file")
    ocr.add_argument("--lang", default="ben+eng")
    ocr.add_argument("--output", help="Write text to this file instead of stdout")
    ocr.set_defaults(func=cmd_ocr)

    calibrate = sub.add_parser(
        "calibrate",
        help="Record Troyee desktop field order/coordinates into a config")
    calibrate.add_argument(
        "--fields", default="",
        help="Comma-separated fields in Tab order, e.g. "
             "voucher_no,date,ledger,debit,credit,narration")
    calibrate.add_argument("--output", default="troyee-desktop-config.json")
    calibrate.add_argument("--entry-type",
                           choices=["journal", "payment", "receipt",
                                    "contra", "sales", "purchase"])
    calibrate.add_argument("--interactive", action="store_true",
                           help="Hover mouse over each field, press Enter "
                                "(needs pyautogui)")
    calibrate.add_argument("--coords",
                           help="Manual coordinates: 'date=120,240;ledger=300,240'")
    calibrate.add_argument("--submit-key",
                           help="Key that saves the voucher, e.g. enter or f10 "
                                "(from YOUR Troyee screen; omit if unsure)")
    calibrate.add_argument("--new-record-key",
                           help="Shortcut for a new voucher, e.g. ctrl+n "
                                "(from YOUR Troyee screen; omit if unsure)")
    calibrate.add_argument(
        "--header-fields",
        help="Purchase/Sales: header fields typed once per invoice, in "
             "Tab order, "
             "e.g. invoice_no,date,supplier,warehouse,payment_type")
    calibrate.add_argument(
        "--line-fields",
        help="Purchase/Sales: repeating item-line fields, in Tab order, "
             "e.g. "
             "item,unit,quantity,rate,discount,vat,line_amount")
    calibrate.add_argument(
        "--add-line-key",
        help="Purchase/Sales: key that opens a new item line on YOUR "
             "Troyee "
             "screen (omit if unsure / it is a click)")
    calibrate.add_argument(
        "--save-key",
        help="Purchase/Sales: key that saves the invoice on YOUR Troyee "
             "screen "
             "(omit if unsure)")
    calibrate.add_argument("--screenshot-dir", default="entry_screenshots",
                           help="Before/after verification screenshots folder")
    calibrate.add_argument("--no-screenshots", action="store_true")
    calibrate.set_defaults(func=cmd_calibrate)

    self_test = sub.add_parser(
        "self-test", help="Offline production self-test (all modules)")
    self_test.set_defaults(func=cmd_self_test)

    chat_cmd = sub.add_parser(
        "chat", help="Chat with JARVIS (memory + history)")
    chat_cmd.add_argument("text", nargs="+")
    chat_cmd.add_argument("--provider",
                          choices=["auto", "gemini", "openrouter"])
    add_db(chat_cmd)
    chat_cmd.set_defaults(func=cmd_chat)

    plan_cmd = sub.add_parser(
        "plan-command",
        help="Natural-language command -> action plan (Bengali/English)")
    plan_cmd.add_argument("text", nargs="+")
    plan_cmd.add_argument("--execute", action="store_true",
                          help="Execute the plan (risky actions need --yes)")
    plan_cmd.add_argument("--yes", action="store_true",
                          help="Confirm risky actions")
    plan_cmd.add_argument("--no-llm", action="store_true",
                          help="Rule-based planner only (offline)")
    add_db(plan_cmd)
    plan_cmd.set_defaults(func=cmd_plan_command)

    doc_extract = sub.add_parser(
        "doc-extract",
        help="Document/image -> structured entry records (preview)")
    doc_extract.add_argument("file")
    doc_extract.add_argument(
        "--module", default="purchase",
        choices=["purchase", "sales", "payment", "receipt",
                 "journal", "contra"])
    doc_extract.add_argument("--output", help="Save records JSON here")
    doc_extract.add_argument("--limit", type=int, default=20)
    doc_extract.set_defaults(func=cmd_doc_extract)

    master_import = sub.add_parser(
        "master-import",
        help="Import party/item/ledger/bank master names (add-later)")
    master_import.add_argument("file")
    master_import.add_argument(
        "--kind", default="ledger",
        choices=["party", "customer", "supplier", "item", "ledger",
                 "bank", "sales_ledger", "stock"])
    master_import.add_argument("--column", help="Name column header")
    master_import.add_argument("--output",
                               help="Master list file (default "
                                    "~/.jarvis/master/<kind>s.txt)")
    add_db(master_import)
    master_import.set_defaults(func=cmd_master_import)

    sub.add_parser(
        "stop", help="Emergency stop for live entry").set_defaults(
        func=cmd_stop)

    mail_cmd = sub.add_parser(
        "mail", help="Email via IMAP/SMTP (.env config)")
    mail_sub = mail_cmd.add_subparsers(dest="mail_action", required=True)
    mail_sub.add_parser("status", help="Mail config status (masked)")
    mail_list = mail_sub.add_parser("list", help="Recent mail")
    mail_list.add_argument("--limit", type=int, default=10)
    mail_search = mail_sub.add_parser("search", help="Search mail")
    mail_search.add_argument("query", nargs="+")
    mail_search.add_argument("--limit", type=int, default=20)
    mail_send = mail_sub.add_parser("send", help="Send mail (needs --yes)")
    mail_send.add_argument("--to", required=True)
    mail_send.add_argument("--subject", required=True)
    mail_send.add_argument("body", nargs="+")
    mail_send.add_argument("--yes", action="store_true",
                           help="Confirm sending")
    add_db(mail_cmd)
    mail_cmd.set_defaults(func=cmd_mail)

    cal_cmd = sub.add_parser(
        "calendar", help="Calendar via CalDAV (.env config)")
    cal_sub = cal_cmd.add_subparsers(dest="cal_action", required=True)
    cal_sub.add_parser("status", help="Calendar config status (masked)")
    cal_list = cal_sub.add_parser("list", help="Upcoming events")
    cal_list.add_argument("--days", type=int, default=7)
    cal_add = cal_sub.add_parser("add", help="Add event (needs --yes)")
    cal_add.add_argument("title", nargs="+")
    cal_add.add_argument("--start", required=True,
                         help="ISO time, e.g. 2026-12-24T09:00")
    cal_add.add_argument("--end", required=True)
    cal_add.add_argument("--description")
    cal_add.add_argument("--location")
    cal_add.add_argument("--yes", action="store_true",
                         help="Confirm adding")
    add_db(cal_cmd)
    cal_cmd.set_defaults(func=cmd_calendar)

    sched_cmd = sub.add_parser(
        "schedule", help="Scheduled tasks (daily/weekly/every/once)")
    sched_sub = sched_cmd.add_subparsers(dest="sched_action",
                                         required=True)
    sched_add = sched_sub.add_parser("add", help="Add scheduled task")
    sched_add.add_argument("--name", required=True)
    sched_add.add_argument(
        "--action", required=True,
        choices=["reminder", "open", "shell", "speak"])
    sched_add.add_argument("--spec", required=True,
                           help="'daily 09:00' / 'weekly mon 09:00' / "
                                "'every 30 minutes' / ISO datetime")
    sched_add.add_argument("--yes", action="store_true",
                           help="Confirm (required for shell tasks)")
    sched_add.add_argument("payload", nargs="+")
    sched_sub.add_parser("list", help="List scheduled tasks")
    for _act in ("remove", "enable", "disable"):
        _p = sched_sub.add_parser(_act, help=f"{_act} a scheduled task")
        _p.add_argument("task_id", type=int)
    sched_cmd.add_argument("--db", help="Scheduler DB path")
    sched_cmd.set_defaults(func=cmd_schedule)

    daemon_cmd = sub.add_parser(
        "daemon", help="Reminder + scheduled-task daemon")
    daemon_cmd.add_argument("--poll", type=float, default=30,
                            help="Poll interval seconds")
    daemon_cmd.set_defaults(func=cmd_daemon)

    comp_cmd = sub.add_parser(
        "computer", help="Computer control (close/search/clipboard/"
                         "volume/brightness/processes)")
    comp_sub = comp_cmd.add_subparsers(dest="comp_action", required=True)
    comp_close = comp_sub.add_parser("close", help="Close an app")
    comp_close.add_argument("name")
    comp_close.add_argument("--yes", action="store_true",
                            help="Confirm closing")
    comp_search = comp_sub.add_parser("search", help="Web search")
    comp_search.add_argument("query", nargs="+")
    comp_sub.add_parser("clipboard-get", help="Read clipboard")
    comp_set = comp_sub.add_parser("clipboard-set",
                                   help="Set clipboard")
    comp_set.add_argument("text", nargs="+")
    for _act in ("volume", "brightness"):
        _p = comp_sub.add_parser(_act, help=f"Get/set {_act}")
        _p.add_argument("level", nargs="?", type=int)
    comp_proc = comp_sub.add_parser("processes", help="List processes")
    comp_proc.add_argument("--limit", type=int, default=50)
    comp_sub.add_parser("status", help="Computer capability status")
    comp_cmd.set_defaults(func=cmd_computer)

    setup_cmd = sub.add_parser(
        "setup", help="First-run setup: API keys/models/language")
    setup_cmd.add_argument("--gui", action="store_true",
                           help="Open the setup wizard window")
    setup_cmd.add_argument("--ask-keys", action="store_true",
                           help="Type API keys (hidden input, saved "
                                "to .env)")
    setup_cmd.add_argument("--language", choices=["bn", "en"])
    setup_cmd.add_argument("--provider-order",
                           help="e.g. gemini,openrouter")
    setup_cmd.add_argument("--gemini-model")
    setup_cmd.add_argument("--openrouter-model")
    setup_cmd.add_argument("--test", action="store_true",
                           help="Test API connection after saving")
    setup_cmd.set_defaults(func=cmd_setup)

    calib_wiz = sub.add_parser(
        "calibrate-wizard",
        help="Per-module calibration profile (window/click points)")
    calib_wiz.add_argument(
        "module", nargs="?",
        choices=["purchase", "sales", "payment", "receipt",
                 "journal", "contra"],
        help="Module to calibrate (omit for status of all)")
    calib_wiz.add_argument("--capture", action="store_true",
                           help="Interactive mouse capture")
    calib_wiz.add_argument("--window-rect", help="x,y,width,height")
    calib_wiz.add_argument("--screen-size", help="width,height")
    calib_wiz.add_argument("--save", help="Save button x,y")
    calib_wiz.add_argument("--yes", help="Yes button x,y")
    calib_wiz.add_argument("--apply", help="Add/Less Apply x,y")
    calib_wiz.add_argument("--first-field", dest="first_field",
                           help="First field x,y")
    calib_wiz.add_argument("--next-cell", dest="next_cell",
                           help="Next grid cell x,y")
    calib_wiz.add_argument(
        "--verification",
        choices=["user_confirm", "screenshot_ocr"],
        help="Verification mode (default user_confirm)")
    calib_wiz.add_argument(
        "--test-click", choices=["save", "yes", "apply",
                                 "first_field", "next_cell"],
        help="Move mouse to a calibrated point to verify")
    calib_wiz.add_argument("--export-config",
                           help="Export ready entry config JSON")
    calib_wiz.set_defaults(func=cmd_calibrate_wizard)

    sub.add_parser(
        "features",
        help="Optional features (Playwright/CalDAV/voice/OCR...) "
             "status + install commands").set_defaults(
        func=cmd_features)

    bankrec_cmd = sub.add_parser(
        "bankrec",
        help="Bank reconciliation: match a bank statement against "
             "book entries")
    bankrec_sub = bankrec_cmd.add_subparsers(
        dest="bankrec_action", required=True)
    for _action, _help in (
            ("match", "Match statement vs book, print summary"),
            ("report", "Match and write a CSV report "
                       "(default bankrec-report.csv)")):
        _p = bankrec_sub.add_parser(_action, help=_help)
        _p.add_argument("statement",
                        help="Bank statement .csv/.xlsx/.xls "
                             "(date, description, debit/withdrawal, "
                             "credit/deposit, balance; Bengali "
                             "headers/digits OK)")
        _p.add_argument("book",
                        help="Book entries: voucher list/register "
                             "export or simple date/ledger/debit/"
                             "credit file")
        _p.add_argument("--bank-ledger",
                        help="Only book lines for this exact bank "
                             "ledger (for a full voucher list)")
        _p.add_argument("--date-window", type=int, default=3,
                        help="Match dates within this many days "
                             "(default 3)")
        _p.add_argument("--tolerance", default="0.01",
                        help="Amount match tolerance (default 0.01)")
        _p.add_argument("--opening-balance",
                        help="Statement opening balance (default: "
                             "derived from the balance column)")
        _p.add_argument("--book-opening-balance",
                        help="Book opening balance (default: same "
                             "as statement opening)")
        _p.add_argument("--report",
                        help="Write the reconciliation CSV report "
                             "to this path")
        _p.add_argument("--pdf",
                        help="Also write a PDF reconciliation "
                             "summary to this path")
        _p.add_argument("--json", action="store_true",
                        help="Also print the full report as JSON")
    bankrec_cmd.set_defaults(func=cmd_bankrec)

    def add_maintenance_paths(p):
        p.add_argument("--env-file", help=".env file path")
        p.add_argument("--db", help="Memory DB path")
        p.add_argument("--master-dir", help="Master-data folder")
        p.add_argument("--profiles-dir",
                       help="Calibration profiles folder")
        p.add_argument("--reports-dir", help="Reports folder")

    backup_cmd = sub.add_parser(
        "backup",
        help="Back up settings (secret-safe), memory DB, master "
             "data, calibration profiles and reports to a zip")
    backup_cmd.add_argument("--output",
                            help="Backup zip path (default "
                                 "jarvis-backup-<timestamp>.zip)")
    backup_cmd.add_argument(
        "--include-secrets", action="store_true",
        help="Include the real .env WITH secrets (API keys/"
             "passwords) — never share such a backup")
    backup_cmd.add_argument("--force", action="store_true",
                            help="Overwrite an existing backup file")
    add_maintenance_paths(backup_cmd)
    backup_cmd.set_defaults(func=cmd_backup)

    restore_cmd = sub.add_parser(
        "restore",
        help="Restore a JARVIS backup zip (checksum-verified; "
             "needs --yes)")
    restore_cmd.add_argument("backup", help="Backup zip path")
    restore_cmd.add_argument("--yes", action="store_true",
                             help="Confirm restore (existing files "
                                  "are kept as .bak-<timestamp>)")
    restore_cmd.add_argument("--verify-only", action="store_true",
                             help="Only verify manifest + checksums, "
                                  "write nothing")
    add_maintenance_paths(restore_cmd)
    restore_cmd.set_defaults(func=cmd_restore)

    update_cmd = sub.add_parser(
        "update-check",
        help="Check for a newer JARVIS version (read-only; never "
             "downloads anything)")
    update_cmd.add_argument(
        "--source",
        help="Version file URL or local path (default: "
             "JARVIS_UPDATE_URL / JARVIS_UPDATE_FILE from .env)")
    update_cmd.set_defaults(func=cmd_update_check)

    report_pdf_cmd = sub.add_parser(
        "report-pdf",
        help="Write a PDF summary from an entry report CSV")
    report_pdf_cmd.add_argument("report", help="Entry report CSV")
    report_pdf_cmd.add_argument("--output", required=True,
                                help="PDF output path")
    report_pdf_cmd.add_argument("--title",
                                default="JARVIS entry report")
    report_pdf_cmd.set_defaults(func=cmd_report_pdf)

    master_cmd = sub.add_parser(
        "master",
        help="Master-data editor: list/add/remove party/item/"
             "ledger/bank names")
    master_sub = master_cmd.add_subparsers(dest="master_action",
                                           required=True)
    for _action in ("list", "add", "remove"):
        _p = master_sub.add_parser(_action, help=f"{_action} names")
        _p.add_argument(
            "--kind", default="ledger",
            choices=["party", "customer", "supplier", "item",
                     "ledger", "bank", "sales_ledger", "stock"])
        _p.add_argument("--master-dir",
                        help="Master-data folder (default from "
                             "settings)")
        _p.add_argument("--file",
                        help="Master list file (overrides "
                             "--kind/--master-dir)")
        if _action != "list":
            _p.add_argument("names", nargs="+",
                            help="Name(s); quote names with spaces")
    master_cmd.set_defaults(func=cmd_master)

    gui = sub.add_parser("gui", help="Open the JARVIS desktop app (Tkinter GUI)")
    gui.set_defaults(func=lambda a: __import__("jarvis.gui", fromlist=["run_gui"]).run_gui() or 0)
    return parser


def main(argv: list[str] | None = None) -> int:
    # Bengali output must survive a legacy Windows console codepage.
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None:
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    # No arguments (double-clicking JARVIS.exe) opens the GUI.
    effective = list(sys.argv[1:] if argv is None else argv)
    if not effective:
        effective = ["gui"]
    args = build_parser().parse_args(effective)
    try:
        return args.func(args)
    except (DocumentError, EntryError, LLMError, ComputerError, ValueError,
            VoiceError, VisionError, CalibrateError, BankRecError,
            MaintenanceError, MasterDataError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
