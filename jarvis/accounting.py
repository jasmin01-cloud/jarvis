"""Accounting (voucher) validation before data entry into ERP software.

Built for Troyee Enterprise Accounting Software entry, but deliberately
generic: it knows nothing about Troyee screens, selectors or schema. It only
checks that voucher-style records (from Excel/CSV/PDF, after optional field
mapping) are internally consistent *before* JARVIS types them anywhere:

- required fields present (date, ledger/account, debit/credit or amount)
- date parses and is a real calendar date
- amounts are numbers > 0; a line has debit XOR credit, not both/neither
- per voucher (grouped by voucher no, else date): total debit == total credit
- duplicate voucher lines / same voucher no with conflicting dates
- blank ledger = error; ledger not in a user-supplied known list = warning
- sales/purchase lines: quantity x rate == amount (when all three present)

Canonical field names (use a mapping JSON to convert your columns to these):
  voucher_no, voucher_type, date, ledger, debit, credit, amount,
  party, item, quantity, rate, narration
Common source headers ("Voucher No", "Ledger Name", "Dr", "Cr", ...) are
also recognised directly, case-insensitively.

Messages are bilingual: Bengali first, then English.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

_BENGALI_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d.%m.%Y",
                 "%d %b %Y", "%d %B %Y", "%d%m%Y")

# canonical field -> recognised header spellings (normalised: lower, no punct)
_ALIASES: dict[str, set[str]] = {
    "voucher_no": {"voucher no", "voucher number", "voucher", "vch no",
                   "voucherno", "invoice no", "invoice number", "bill no",
                   "memo no", "ref no", "reference no"},
    "voucher_type": {"voucher type", "type", "entry type", "vch type"},
    "date": {"date", "voucher date", "entry date", "invoice date", "tarikh"},
    "ledger": {"ledger", "ledger name", "account", "account name", "head",
               "account head", "ledger head"},
    "debit": {"debit", "debit amount", "dr", "dr amount"},
    "credit": {"credit", "credit amount", "cr", "cr amount"},
    "amount": {"amount", "total", "total amount", "net amount", "taka"},
    "party": {"party", "party name", "customer", "customer name", "supplier",
              "supplier name", "vendor"},
    "item": {"item", "item name", "product", "product name", "goods"},
    "quantity": {"quantity", "qty", "poriman"},
    "rate": {"rate", "unit price", "price", "unit rate"},
    "narration": {"narration", "note", "notes", "remarks", "description",
                  "particulars"},
}
_HEADER_TO_CANONICAL = {
    alias: canonical for canonical, aliases in _ALIASES.items() for alias in aliases
}
# canonical names themselves (voucher_no -> "voucher no" after normalising)
for _canonical in _ALIASES:
    _HEADER_TO_CANONICAL[_canonical.replace("_", " ")] = _canonical


def _norm_header(name: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(name).lower()).strip()


def canonicalize_record(record: dict[str, Any]) -> dict[str, str]:
    """Rename recognised headers to canonical fields; keep the rest as-is."""
    out: dict[str, str] = {}
    for key, value in record.items():
        canonical = _HEADER_TO_CANONICAL.get(_norm_header(key))
        out[canonical or str(key)] = "" if value is None else str(value).strip()
    return out


def parse_amount(value: Any) -> Decimal | None:
    """Parse an amount to Decimal. Blank -> None. Raises ValueError if junk.

    Handles Bengali digits, thousand separators, currency symbols/words and
    accounting-style negatives: (1,000) -> -1000, 500/- -> 500.
    """
    if value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    text = str(value).translate(_BENGALI_DIGITS).strip()
    if not text or text in {"-", "--"}:
        return None
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1].strip()
    text = re.sub(r"(?i)\b(tk|bdt|taka)\b\.?", "", text)
    text = text.replace("৳", "").replace(",", "").replace(" ", "")
    text = re.sub(r"/-$", "", text)
    if text.endswith("-"):
        negative, text = True, text[:-1]
    try:
        amount = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"not a number: {value!r}") from exc
    return -amount if negative else amount


def parse_date(value: Any) -> date | None:
    """Parse a date; blank -> None, unparseable/impossible -> ValueError."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).translate(_BENGALI_DIGITS).strip()
    if not text:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"not a valid date: {value!r}")


def _issue(kind: str, bn: str, en: str, **extra: Any) -> dict[str, Any]:
    return {"kind": kind, "message_bn": bn, "message_en": en,
            "message": f"{bn} / {en}", **extra}


def validate_accounting(
    records: list[dict[str, Any]],
    known_ledgers: Iterable[str] | None = None,
    entry_type: str | None = None,
) -> dict[str, Any]:
    """Validate voucher-style records. Returns a report dict:

    {ok, errors[], warnings[], vouchers[{key, debit, credit, balanced}],
     total_debit, total_credit, total_records}
    Amounts in the report are strings (Decimal-safe for JSON/printing).
    ``ok`` is True only when there are no errors (warnings may still exist).
    Purchase entry delegates to jarvis.purchase, sales entry to
    jarvis.sales, and payment/receipt/journal/contra entry to jarvis.voucher
    (grouping, direction derivation, mode rules) — see
    validate_purchase / validate_sales / validate_vouchers.
    """
    if (entry_type or "").lower() == "purchase":
        from .purchase import validate_purchase

        return validate_purchase(records, known_ledgers=known_ledgers)
    if (entry_type or "").lower() == "sales":
        from .sales import validate_sales

        return validate_sales(records, known_ledgers=known_ledgers)
    if (entry_type or "").lower() in ("payment", "receipt", "journal",
                                      "contra", "voucher"):
        from .voucher import validate_vouchers

        return validate_vouchers(
            records,
            voucher_type=None if (entry_type or "").lower() == "voucher"
            else (entry_type or "").lower(),
            known_ledgers=known_ledgers)
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    known = {_norm_header(x) for x in (known_ledgers or []) if str(x).strip()}
    rows = [canonicalize_record(r) for r in records]
    has_dr_cr = any(r.get("debit") or r.get("credit") for r in rows)

    groups: dict[str, dict[str, Any]] = {}
    seen_lines: dict[tuple, int] = {}
    voucher_dates: dict[str, set[str]] = {}
    total_debit = total_credit = Decimal("0")

    for index, row in enumerate(rows):
        line = index + 1  # human row number (excluding header)
        voucher_no = row.get("voucher_no", "").strip()
        ledger = row.get("ledger", "").strip()
        party = row.get("party", "").strip()
        item = row.get("item", "").strip()

        # --- date -------------------------------------------------------
        parsed_date = None
        if not row.get("date", "").strip():
            errors.append(_issue(
                "missing_date",
                f"সারি {line}: তারিখ নেই",
                f"Row {line}: date is missing", index=index))
        else:
            try:
                parsed_date = parse_date(row["date"])
            except ValueError:
                errors.append(_issue(
                    "bad_date",
                    f"সারি {line}: তারিখ ঠিক নয় ({row['date']!r}) — "
                    "dd/mm/yyyy বা yyyy-mm-dd ফরম্যাটে দিন",
                    f"Row {line}: invalid date {row['date']!r} "
                    "(use dd/mm/yyyy or yyyy-mm-dd)", index=index))
        if parsed_date and parsed_date > date.today():
            warnings.append(_issue(
                "future_date",
                f"সারি {line}: তারিখ ভবিষ্যতের ({parsed_date.isoformat()}) — ঠিক আছে তো?",
                f"Row {line}: date is in the future ({parsed_date.isoformat()})",
                index=index))

        # --- ledger / party / item -------------------------------------
        # Journal/payment/receipt lines need a ledger; sales/purchase lines
        # may identify the line by party or item instead.
        if not ledger and not party and not item:
            errors.append(_issue(
                "missing_ledger",
                f"সারি {line}: লেজার/অ্যাকাউন্টের নাম নেই",
                f"Row {line}: ledger/account name is blank", index=index))
        elif known and ledger and _norm_header(ledger) not in known:
            warnings.append(_issue(
                "unknown_ledger",
                f"সারি {line}: লেজার '{ledger}' পরিচিত লেজারের তালিকায় নেই — "
                "Troyee-তে এই নামে লেজার আছে তো?",
                f"Row {line}: ledger '{ledger}' is not in the known-ledger "
                "list — does it exist in Troyee with exactly this name?",
                index=index))

        # --- amounts ----------------------------------------------------
        amounts: dict[str, Decimal | None] = {}
        for field in ("debit", "credit", "amount", "quantity", "rate"):
            try:
                amounts[field] = parse_amount(row.get(field, ""))
            except ValueError:
                amounts[field] = None
                errors.append(_issue(
                    "bad_amount",
                    f"সারি {line}: {field}-এর অঙ্ক সংখ্যা নয় ({row.get(field)!r})",
                    f"Row {line}: {field} is not a number ({row.get(field)!r})",
                    index=index, field=field))
        debit = amounts["debit"] or Decimal("0")
        credit = amounts["credit"] or Decimal("0")
        amount = amounts["amount"]

        for field, value in (("debit", amounts["debit"]),
                             ("credit", amounts["credit"]),
                             ("amount", amount)):
            if value is not None and value < 0:
                errors.append(_issue(
                    "negative_amount",
                    f"সারি {line}: {field} ঋণাত্মক ({value}) হতে পারবে না",
                    f"Row {line}: {field} must not be negative ({value})",
                    index=index, field=field))
            elif value is not None and value == 0 and field == "amount":
                errors.append(_issue(
                    "zero_amount",
                    f"সারি {line}: amount শূন্য (0) হতে পারবে না",
                    f"Row {line}: amount must be greater than 0",
                    index=index, field=field))

        if has_dr_cr:
            if debit > 0 and credit > 0:
                errors.append(_issue(
                    "both_debit_credit",
                    f"সারি {line}: একই সারিতে Debit ও Credit দুটোই আছে — "
                    "একটি সারিতে শুধু একদিকে অঙ্ক থাকবে",
                    f"Row {line}: both debit and credit on one line — "
                    "a line carries only one side", index=index))
            elif debit == 0 and credit == 0 and amount is None:
                errors.append(_issue(
                    "missing_amount",
                    f"সারি {line}: Debit/Credit কোনোটিতেই অঙ্ক নেই",
                    f"Row {line}: neither debit nor credit has an amount",
                    index=index))
        elif amount is None:
            errors.append(_issue(
                "missing_amount",
                f"সারি {line}: amount নেই",
                f"Row {line}: amount is missing", index=index))

        # quantity x rate == amount (sales/purchase lines)
        qty, rate = amounts["quantity"], amounts["rate"]
        if qty is not None and rate is not None and amount is not None:
            expected = (qty * rate).quantize(Decimal("0.01"))
            if abs(expected - amount) > Decimal("0.01"):
                errors.append(_issue(
                    "qty_rate_mismatch",
                    f"সারি {line}: quantity × rate = {expected}, "
                    f"কিন্তু amount = {amount}",
                    f"Row {line}: quantity x rate = {expected} "
                    f"but amount = {amount}", index=index))

        # --- grouping / duplicates -------------------------------------
        group_key = voucher_no or (
            parsed_date.isoformat() if parsed_date else row.get("date", ""))
        group = groups.setdefault(group_key, {
            "key": group_key, "debit": Decimal("0"), "credit": Decimal("0"),
            "rows": [],
        })
        group["debit"] += debit
        group["credit"] += credit
        group["rows"].append(line)
        total_debit += debit
        total_credit += credit

        if voucher_no and parsed_date:
            voucher_dates.setdefault(voucher_no, set()).add(
                parsed_date.isoformat())

        line_key = (voucher_no, row.get("date", ""), _norm_header(ledger),
                    str(debit), str(credit), str(amount or ""))
        if voucher_no and line_key in seen_lines:
            errors.append(_issue(
                "duplicate_voucher_line",
                f"সারি {line}: ভাউচার {voucher_no}-এর এই লাইনটি "
                f"সারি {seen_lines[line_key]}-এর হুবহু ডুপ্লিকেট",
                f"Row {line}: exact duplicate of row "
                f"{seen_lines[line_key]} in voucher {voucher_no}",
                index=index, voucher_no=voucher_no))
        else:
            seen_lines[line_key] = line

    for voucher_no, dates in voucher_dates.items():
        if len(dates) > 1:
            errors.append(_issue(
                "duplicate_voucher_no",
                f"ভাউচার নম্বর {voucher_no} একাধিক তারিখে ব্যবহৃত হয়েছে "
                f"({', '.join(sorted(dates))}) — ডুপ্লিকেট ভাউচার কিনা যাচাই করুন",
                f"Voucher no {voucher_no} appears with multiple dates "
                f"({', '.join(sorted(dates))}) — possible duplicate voucher",
                voucher_no=voucher_no))

    vouchers = []
    for group in groups.values():
        balanced = group["debit"] == group["credit"]
        vouchers.append({
            "key": group["key"], "rows": group["rows"],
            "debit": str(group["debit"]), "credit": str(group["credit"]),
            "balanced": balanced,
        })
        if has_dr_cr and not balanced:
            diff = group["debit"] - group["credit"]
            label = group["key"] or "(no voucher no)"
            errors.append(_issue(
                "unbalanced_voucher",
                f"ভাউচার {label}: মোট Debit {group['debit']} ≠ মোট Credit "
                f"{group['credit']} (পার্থক্য {diff}) — Debit ও Credit সমান হতে হবে",
                f"Voucher {label}: total debit {group['debit']} != total "
                f"credit {group['credit']} (difference {diff})",
                voucher_no=group["key"]))

    if not rows:
        errors.append(_issue(
            "no_records", "কোনো রেকর্ড পাওয়া যায়নি",
            "No records found"))

    return {
        "ok": not errors,
        "entry_type": entry_type,
        "total_records": len(rows),
        "errors": errors,
        "warnings": warnings,
        "vouchers": vouchers,
        "total_debit": str(total_debit),
        "total_credit": str(total_credit),
    }


def format_accounting_report(report: dict[str, Any]) -> str:
    """Human-readable bilingual summary for CLI output."""
    if report.get("entry_type") in ("payment", "receipt", "journal",
                                    "contra", "voucher") \
            and "vouchers" in report and "total_vouchers" in report:
        from .voucher import format_voucher_report

        return format_voucher_report(report)
    if "invoices" in report:  # purchase/sales report shape
        if report.get("entry_type") == "sales":
            from .sales import format_sales_report

            return format_sales_report(report)
        from .purchase import format_purchase_report

        return format_purchase_report(report)
    lines = [
        f"Accounting check / হিসাব যাচাই: {report['total_records']} row(s), "
        f"total debit={report['total_debit']} credit={report['total_credit']}"
    ]
    for voucher in report["vouchers"]:
        mark = "OK " if voucher["balanced"] else "BAD"
        lines.append(
            f"  [{mark}] voucher {voucher['key'] or '(no voucher no)'} "
            f"rows={voucher['rows']} debit={voucher['debit']} "
            f"credit={voucher['credit']}")
    for warning in report["warnings"]:
        lines.append(f"  WARNING: {warning['message']}")
    for error in report["errors"]:
        lines.append(f"  ERROR: {error['message']}")
    amount_based = report["total_debit"] == "0" and report["total_credit"] == "0"
    ok_text = ("Accounting validation: OK — amount যাচাই ঠিক আছে, "
               "এন্ট্রির জন্য প্রস্তুত" if amount_based else
               "Accounting validation: OK — Debit = Credit, এন্ট্রির জন্য প্রস্তুত")
    lines.append(
        ok_text
        if report["ok"] else
        f"Accounting validation: FAILED — {len(report['errors'])} error(s). "
        "আগে ভুলগুলো ঠিক করুন, তারপর এন্ট্রি দিন।")
    return "\n".join(lines)
