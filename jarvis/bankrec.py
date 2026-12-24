"""Bank reconciliation: bank statement vs book (bank ledger) entries.

Imports a bank statement (CSV/Excel; English or Bengali headers,
Bengali digits) and book entries (a voucher list / register export or
a simple date/ledger/debit/credit file), auto-matches them by amount
+ date window + description similarity, and reports matched /
unmatched lines on both sides plus a balance reconciliation summary.

Sign convention (the classic trap, handled explicitly):
  * Statement: credit/deposit = money IN, debit/withdrawal = OUT.
  * Books (bank is an asset ledger): debit = money IN, credit = OUT.
Both sides are normalised to a signed amount from the bank account's
point of view: positive = money in, negative = money out.  A statement
deposit therefore matches a book debit of the same amount.

Matching is greedy by score (exact amount inside the date window is
required; reference/cheque equality and description similarity rank
candidates).  Every match carries a confidence flag; low-confidence
matches are reported, never hidden.  Nothing is posted anywhere —
this module only reads files and writes a report when asked.
"""
from __future__ import annotations

import csv
import re
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable

from .accounting import parse_amount, parse_date

_BENGALI_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


class BankRecError(Exception):
    pass


def _norm_header(name: Any) -> str:
    """Lowercase, drop punctuation, keep Bengali letters/digits."""
    text = str(name or "").translate(_BENGALI_DIGITS).lower()
    text = re.sub(r"[^\w\u0980-\u09FF]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


# canonical field -> recognised header spellings (normalised form)
_ALIASES: dict[str, set[str]] = {
    "date": {
        "date", "transaction date", "value date", "posting date",
        "trans date", "txn date", "voucher date", "entry date",
        "তারিখ", "লেনদেনের তারিখ", "মূল্য তারিখ", "পোস্টিং তারিখ",
    },
    "description": {
        "description", "narration", "particulars", "details",
        "transaction details", "transaction description", "remarks",
        "note", "notes", "line narration",
        "বিবরণ", "বর্ণনা", "বিবরণী", "লেনদেনের বিবরণ", "মন্তব্য",
    },
    "debit": {
        "debit", "debit amount", "dr", "dr amount", "withdrawal",
        "withdrawals", "withdraw", "money out", "paid out",
        "ডেবিট", "উত্তোলন", "টাকা উত্তোলন", "উত্তোলনের পরিমাণ",
    },
    "credit": {
        "credit", "credit amount", "cr", "cr amount", "deposit",
        "deposits", "money in", "paid in",
        "ক্রেডিট", "জমা", "টাকা জমা", "জমার পরিমাণ",
    },
    "balance": {
        "balance", "running balance", "closing balance",
        "available balance", "ledger balance",
        "ব্যালেন্স", "স্থিতি", "জের", "অবশিষ্ট", "চলতি ব্যালেন্স",
    },
    "reference": {
        "reference", "ref", "ref no", "reference no", "cheque no",
        "cheque number", "chq no", "check no", "transaction id",
        "txn id", "instrument no",
        "রেফারেন্স", "চেক নং", "চেক নম্বর",
    },
    "amount": {
        "amount", "transaction amount", "taka", "line amount",
        "voucher amount", "total amount",
        "পরিমাণ", "টাকার পরিমাণ", "অঙ্ক",
    },
    "dr_cr": {
        "dr cr", "debit credit", "side", "type", "transaction type",
        "entry type", "indicator",
        "ধরন", "লেনদেনের ধরন",
    },
    "ledger": {
        "ledger", "ledger name", "account", "account name",
        "account head", "head", "particulars ledger",
        "cash bank ledger", "bank ledger",
        "লেজার", "হিসাব", "হিসাবের নাম", "খাত",
    },
    "party": {
        "party", "party name", "customer", "customer name",
        "supplier", "supplier name", "payee", "payer",
        "পার্টি", "গ্রাহক", "সরবরাহকারী",
    },
    "voucher_no": {
        "voucher no", "voucher number", "vch no", "invoice no",
        "receipt no", "payment no",
        "ভাউচার নং", "ভাউচার নম্বর",
    },
}
_HEADER_TO_FIELD: dict[str, str] = {}
for _field, _names in _ALIASES.items():
    for _name in _names:
        _HEADER_TO_FIELD.setdefault(_norm_header(_name), _field)
for _field in _ALIASES:
    _HEADER_TO_FIELD.setdefault(_norm_header(_field), _field)


def _fmt(amount: Decimal | None) -> str:
    if amount is None:
        return ""
    if amount == amount.to_integral():
        return format(amount.normalize(), "f")
    return format(amount.quantize(Decimal("0.01")), "f")


def _canonical_row(row: dict[str, Any]) -> dict[str, Any]:
    """Map raw headers to canonical fields (first non-blank wins)."""
    out: dict[str, Any] = {}
    for key, value in row.items():
        field = _HEADER_TO_FIELD.get(_norm_header(key))
        if field is None:
            continue
        if field not in out or (str(out[field]).strip() == ""
                                and str(value or "").strip() != ""):
            out[field] = value
    return out


# --------------------------------------------------------------------------
# Raw file reading (header row may sit below a statement preamble)
# --------------------------------------------------------------------------

def _raw_rows(path: Path) -> list[list[Any]]:
    suffix = path.suffix.lower()
    if suffix == ".csv" or suffix in (".txt", ""):
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        return [row for row in csv.reader(text.splitlines(), dialect)]
    if suffix in (".xlsx", ".xlsm"):
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise BankRecError(
                "openpyxl ইনস্টল করা নেই: pip install openpyxl "
                "(openpyxl is not installed)") from exc
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            sheet = workbook.worksheets[0]
            return [list(row) for row in sheet.iter_rows(values_only=True)]
        finally:
            workbook.close()
    if suffix == ".xls":
        try:
            import xlrd
        except ImportError as exc:
            raise BankRecError(
                "xlrd ইনস্টল করা নেই: pip install xlrd "
                "(xlrd is not installed)") from exc
        book = xlrd.open_workbook(str(path))
        sheet = book.sheet_by_index(0)
        rows: list[list[Any]] = []
        for r in range(sheet.nrows):
            row = []
            for c in range(sheet.ncols):
                cell = sheet.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    row.append(xlrd.xldate_as_datetime(
                        cell.value, book.datemode).date())
                else:
                    row.append(cell.value)
            rows.append(row)
        return rows
    raise BankRecError(
        f"অসমর্থিত ফাইল ধরন '{suffix}' / unsupported file type; "
        "use .csv, .xlsx or .xls")


def _records_from_file(path: str | Path) -> list[dict[str, Any]]:
    """Records from CSV/Excel, skipping any preamble above the header.

    The header row is the first of the first 25 rows that contains a
    recognised date column plus a debit/credit/amount column.  Falls
    back to the document engine (Troyee register/voucher-list exports)
    when no such header row exists.
    """
    target = Path(path)
    if not target.exists():
        raise BankRecError(
            f"ফাইল পাওয়া যাচ্ছে না / file not found: {target}")
    rows = _raw_rows(target)
    header_at = None
    for index, row in enumerate(rows[:25]):
        fields = {_HEADER_TO_FIELD.get(_norm_header(cell))
                  for cell in row if str(cell or "").strip()}
        if "date" in fields and fields & {"debit", "credit", "amount"}:
            header_at = index
            break
    if header_at is None:
        # Troyee register / voucher-list export shape?
        try:
            from .documents import read_document_with_meta

            records, _meta = read_document_with_meta(target)
        except Exception:
            records = []
        if records and any("date" in _canonical_row(r) for r in records):
            return records
        found = [str(c) for row in rows[:5] for c in row
                 if str(c or "").strip()][:12]
        raise BankRecError(
            "হেডার সারি পাওয়া যায়নি — তারিখ (date) ও ডেবিট/ক্রেডিট "
            "(বা amount) কলাম দরকার। / No header row found: need a "
            "date column plus debit/credit (or amount). "
            f"First cells seen: {', '.join(found) or '(empty file)'}")
    headers = [str(h).strip() if h is not None else ""
               for h in rows[header_at]]
    records = []
    for row in rows[header_at + 1:]:
        if not any(str(c).strip() for c in row if c is not None):
            continue
        padded = list(row) + [None] * (len(headers) - len(row))
        records.append({h: v for h, v in zip(headers, padded) if h})
    return records


# --------------------------------------------------------------------------
# Entry parsing
# --------------------------------------------------------------------------

def _parse_entry(row: dict[str, Any], index: int, side: str,
                 errors: list[dict[str, Any]]) -> dict[str, Any] | None:
    """One statement/book row -> normalised entry, or None (+error)."""
    canon = _canonical_row(row)
    raw_date = canon.get("date", "")
    try:
        parsed_date = parse_date(raw_date)
    except ValueError:
        parsed_date = None
    if parsed_date is None:
        errors.append({
            "side": side, "row": index + 1, "kind": "bad_date",
            "message": f"{side} row {index + 1}: তারিখ বোঝা যায়নি "
                       f"({raw_date!r}) / unparseable date"})
        return None

    def money(field: str) -> Decimal | None:
        value = canon.get(field, "")
        if value is None or str(value).strip() in ("", "-", "--"):
            return None
        try:
            return parse_amount(value)
        except (ValueError, TypeError):
            errors.append({
                "side": side, "row": index + 1, "kind": "bad_amount",
                "message": f"{side} row {index + 1}: {field} সংখ্যা নয় "
                           f"({value!r}) / not a number"})
            return None

    debit, credit = money("debit"), money("credit")
    amount, balance = money("amount"), money("balance")
    if debit is None and credit is None and amount is not None:
        indicator = _norm_header(canon.get("dr_cr", ""))
        if indicator in ("dr", "debit", "d", "withdrawal", "ডেবিট",
                         "উত্তোলন"):
            debit = abs(amount)
        elif indicator in ("cr", "credit", "c", "deposit", "ক্রেডিট",
                           "জমা"):
            credit = abs(amount)
        elif side == "statement":
            # Signed statement amount: negative = withdrawal.
            if amount < 0:
                debit = -amount
            else:
                credit = amount
        else:
            # Book amount without Dr/Cr: treat as debit (money in)
            # only when signed positive is ambiguous — flag it.
            if amount < 0:
                credit = -amount
            else:
                debit = amount
            errors.append({
                "side": side, "row": index + 1,
                "kind": "assumed_direction",
                "message": f"{side} row {index + 1}: Dr/Cr ছাড়া amount "
                           "— দিক অনুমান করা হয়েছে, যাচাই করুন / "
                           "amount without Dr/Cr; direction assumed, "
                           "verify"})
    debit = debit or Decimal("0")
    credit = credit or Decimal("0")
    if debit == 0 and credit == 0:
        if balance is None:
            errors.append({
                "side": side, "row": index + 1, "kind": "zero_amount",
                "message": f"{side} row {index + 1}: ডেবিট/ক্রেডিট "
                           "দুটোই ফাঁকা/শূন্য, বাদ দেওয়া হলো / both "
                           "debit and credit blank/zero; row skipped"})
        # A balance-only row is an opening/closing balance line:
        # not a transaction, skipped quietly (see import_statement).
        return None
    if debit and credit:
        errors.append({
            "side": side, "row": index + 1, "kind": "both_sides",
            "message": f"{side} row {index + 1}: ডেবিট ও ক্রেডিট দুটোই "
                       "আছে — নেট অঙ্ক নেওয়া হলো, যাচাই করুন / both "
                       "debit and credit present; net taken, verify"})
    # Signed from the bank account's point of view (+ = money in).
    signed = (credit - debit) if side == "statement" else (debit - credit)
    description = str(canon.get("description", "") or "").strip()
    ledger = str(canon.get("ledger", "") or "").strip()
    party = str(canon.get("party", "") or "").strip()
    if side == "book" and not description:
        description = " ".join(p for p in (party, ledger) if p)
    return {
        "index": index,
        "row": index + 1,
        "date": parsed_date.isoformat(),
        "_date": parsed_date,
        "description": description,
        "ledger": ledger,
        "party": party,
        "voucher_no": str(canon.get("voucher_no", "") or "").strip(),
        "reference": str(canon.get("reference", "") or "").strip(),
        "debit": _fmt(debit),
        "credit": _fmt(credit),
        "signed_amount": _fmt(signed),
        "_signed": signed,
        "balance": _fmt(balance),
        "_balance": balance,
    }


def _public(entry: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in entry.items() if not k.startswith("_")}


def import_statement(path: str | Path) -> dict[str, Any]:
    """Read a bank statement file.

    Returns {entries, errors, duplicates, opening_balance}; a leading
    balance-only row (``Opening balance ... 100000``) supplies the
    opening balance instead of becoming a transaction.
    """
    records = _records_from_file(path)
    errors: list[dict[str, Any]] = []
    entries = [e for i, r in enumerate(records)
               if (e := _parse_entry(r, i, "statement", errors))]
    opening = None
    for record in records:
        canon = _canonical_row(record)
        try:
            balance = parse_amount(canon.get("balance", ""))
            debit = parse_amount(canon.get("debit", ""))
            credit = parse_amount(canon.get("credit", ""))
        except (ValueError, TypeError):
            continue
        if balance is not None and not debit and not credit:
            opening = balance
            break
        if debit or credit:
            break
    return {"entries": entries, "errors": errors,
            "duplicates": find_duplicates(entries),
            "opening_balance": opening}


def import_book_entries(path: str | Path,
                        bank_ledger: str | None = None
                        ) -> dict[str, Any]:
    """Read book entries (voucher list/register or simple ledger file).

    With ``bank_ledger``, only lines for that exact ledger (case/space
    insensitive) are kept — use this for a full voucher list.  Without
    it, if some lines name a ledger containing 'bank', only those are
    kept (a voucher list's other ledgers would double-count); a simple
    date/ledger/debit/credit bank-book file is taken as-is.
    """
    records = _records_from_file(path)
    errors: list[dict[str, Any]] = []
    entries = [e for i, r in enumerate(records)
               if (e := _parse_entry(r, i, "book", errors))]
    note = ""
    if bank_ledger:
        wanted = _norm_header(bank_ledger)
        kept = [e for e in entries
                if _norm_header(e["ledger"]) == wanted]
        note = (f"bank ledger '{bank_ledger}': {len(kept)} of "
                f"{len(entries)} book line(s) kept")
        entries = kept
    else:
        bank_lines = [e for e in entries
                      if "bank" in _norm_header(e["ledger"])]
        if bank_lines and len(bank_lines) < len(entries):
            note = ("no --bank-ledger given; kept only ledger lines "
                    f"naming a bank ({len(bank_lines)} of "
                    f"{len(entries)}) — pass --bank-ledger to choose "
                    "explicitly")
            entries = bank_lines
    return {"entries": entries, "errors": errors, "note": note,
            "duplicates": find_duplicates(entries)}


def find_duplicates(entries: Iterable[dict[str, Any]]
                    ) -> list[dict[str, Any]]:
    """Exact duplicate lines (same date/amount/description/reference)."""
    seen: dict[tuple, dict[str, Any]] = {}
    duplicates = []
    for entry in entries:
        key = (entry["date"], entry["signed_amount"],
               _norm_header(entry["description"]),
               _norm_header(entry["reference"]),
               entry.get("balance", ""))
        if key in seen:
            duplicates.append({
                "row": entry["row"],
                "duplicate_of_row": seen[key]["row"],
                "date": entry["date"],
                "signed_amount": entry["signed_amount"],
                "description": entry["description"],
            })
        else:
            seen[key] = entry
    return duplicates


# --------------------------------------------------------------------------
# Matching
# --------------------------------------------------------------------------

def _tokens(text: str) -> set[str]:
    return {t for t in _norm_header(text).split() if len(t) > 1}


def description_similarity(a: str, b: str) -> float:
    """0..1 similarity: token overlap blended with sequence ratio."""
    na, nb = _norm_header(a), _norm_header(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = _tokens(a), _tokens(b)
    jaccard = len(ta & tb) / len(ta | tb) if ta and tb else 0.0
    ratio = SequenceMatcher(None, na, nb).ratio()
    return round(max(jaccard, ratio * 0.9), 4)


def reconcile(statement_entries: list[dict[str, Any]],
              book_entries: list[dict[str, Any]],
              date_window_days: int = 3,
              tolerance: Decimal | str = "0.01",
              opening_balance: Decimal | str | None = None,
              book_opening_balance: Decimal | str | None = None,
              ) -> dict[str, Any]:
    """Match statement vs book entries; return the full report dict."""
    tol = Decimal(str(tolerance))
    window = max(0, int(date_window_days))
    candidates = []
    for s in statement_entries:
        for b in book_entries:
            amount_diff = abs(s["_signed"] - b["_signed"])
            if amount_diff > tol:
                continue
            day_diff = abs((s["_date"] - b["_date"]).days)
            if day_diff > window:
                continue
            similarity = description_similarity(
                s["description"],
                " ".join(x for x in (b["description"], b["party"],
                                     b["ledger"]) if x))
            ref_match = bool(s["reference"] and b["reference"]
                             and _norm_header(s["reference"])
                             == _norm_header(b["reference"]))
            score = (100.0 - day_diff * 5
                     - float(amount_diff) * 10
                     + similarity * 40
                     + (50.0 if ref_match else 0.0))
            candidates.append((score, s["index"], b["index"],
                               day_diff, similarity, ref_match))
    # Greedy best-first; deterministic tie-break on row order.
    candidates.sort(key=lambda c: (-c[0], c[1], c[2]))
    matched_s: dict[int, dict[str, Any]] = {}
    matched_b: set[int] = set()
    candidate_counts: dict[int, int] = {}
    for _score, si, _bi, *_rest in candidates:
        candidate_counts[si] = candidate_counts.get(si, 0) + 1
    by_s = {e["index"]: e for e in statement_entries}
    by_b = {e["index"]: e for e in book_entries}
    for score, si, bi, day_diff, similarity, ref_match in candidates:
        if si in matched_s or bi in matched_b:
            continue
        confidence = ("high" if ref_match or similarity >= 0.5
                      or candidate_counts.get(si, 0) == 1
                      else "low")
        matched_s[si] = {
            "statement": _public(by_s[si]),
            "book": _public(by_b[bi]),
            "date_diff_days": day_diff,
            "description_similarity": similarity,
            "reference_match": ref_match,
            "confidence": confidence,
            "score": round(score, 2),
        }
        matched_b.add(bi)

    matched = [matched_s[k] for k in sorted(matched_s)]
    unmatched_statement = [_public(e) for e in statement_entries
                           if e["index"] not in matched_s]
    unmatched_book = [_public(e) for e in book_entries
                      if e["index"] not in matched_b]

    def total(entries: list[dict[str, Any]]) -> Decimal:
        return sum((e["_signed"] for e in entries), Decimal("0"))

    stmt_total, book_total = total(statement_entries), total(book_entries)

    # Opening/closing balances.  Statement opening is derived from the
    # first running balance when not supplied; book opening defaults
    # to the statement opening (same account, same period start) and
    # the assumption is stated in the summary.
    assumptions: list[str] = []
    if opening_balance is not None:
        stmt_opening = Decimal(str(opening_balance))
    elif statement_entries and statement_entries[0]["_balance"] is not None:
        first = statement_entries[0]
        stmt_opening = first["_balance"] - first["_signed"]
        assumptions.append(
            "statement opening balance derived from the first "
            "running balance")
    else:
        stmt_opening = Decimal("0")
        assumptions.append(
            "statement opening balance assumed 0 (no balance column "
            "and no --opening-balance)")
    if statement_entries and statement_entries[-1]["_balance"] is not None:
        stmt_closing = statement_entries[-1]["_balance"]
    else:
        stmt_closing = stmt_opening + stmt_total
    if book_opening_balance is not None:
        book_opening = Decimal(str(book_opening_balance))
    else:
        book_opening = stmt_opening
        assumptions.append(
            "book opening balance assumed equal to statement opening "
            "(pass --book-opening-balance if different)")
    book_closing = book_opening + book_total

    deposits_in_transit = sum(
        (by_b[e["index"]]["_signed"] for e in unmatched_book
         if by_b[e["index"]]["_signed"] > 0), Decimal("0"))
    outstanding_payments = -sum(
        (by_b[e["index"]]["_signed"] for e in unmatched_book
         if by_b[e["index"]]["_signed"] < 0), Decimal("0"))
    bank_credits_not_in_book = sum(
        (by_s[e["index"]]["_signed"] for e in unmatched_statement
         if by_s[e["index"]]["_signed"] > 0), Decimal("0"))
    bank_debits_not_in_book = -sum(
        (by_s[e["index"]]["_signed"] for e in unmatched_statement
         if by_s[e["index"]]["_signed"] < 0), Decimal("0"))
    adjusted_statement = (stmt_closing + deposits_in_transit
                          - outstanding_payments)
    adjusted_book = (book_closing + bank_credits_not_in_book
                     - bank_debits_not_in_book)
    difference = adjusted_statement - adjusted_book

    summary = {
        "statement_lines": len(statement_entries),
        "book_lines": len(book_entries),
        "matched": len(matched),
        "unmatched_statement": len(unmatched_statement),
        "unmatched_book": len(unmatched_book),
        "low_confidence_matches": sum(
            1 for m in matched if m["confidence"] == "low"),
        "statement_opening_balance": _fmt(stmt_opening),
        "statement_closing_balance": _fmt(stmt_closing),
        "book_opening_balance": _fmt(book_opening),
        "book_closing_balance": _fmt(book_closing),
        "deposits_in_transit": _fmt(deposits_in_transit),
        "outstanding_payments": _fmt(outstanding_payments),
        "bank_credits_not_in_book": _fmt(bank_credits_not_in_book),
        "bank_debits_not_in_book": _fmt(bank_debits_not_in_book),
        "adjusted_statement_balance": _fmt(adjusted_statement),
        "adjusted_book_balance": _fmt(adjusted_book),
        "difference": _fmt(difference),
        "reconciled": (not unmatched_statement and not unmatched_book
                       and abs(difference) <= tol),
        "assumptions": assumptions,
    }
    return {
        "summary": summary,
        "matched": matched,
        "unmatched_statement": unmatched_statement,
        "unmatched_book": unmatched_book,
        "statement_duplicates": find_duplicates(statement_entries),
        "book_duplicates": find_duplicates(book_entries),
        "date_window_days": window,
        "tolerance": str(tol),
    }


def reconcile_files(statement_path: str | Path,
                    book_path: str | Path,
                    bank_ledger: str | None = None,
                    **kwargs: Any) -> dict[str, Any]:
    statement = import_statement(statement_path)
    book = import_book_entries(book_path, bank_ledger=bank_ledger)
    if kwargs.get("opening_balance") is None \
            and statement.get("opening_balance") is not None:
        kwargs["opening_balance"] = statement["opening_balance"]
    report = reconcile(statement["entries"], book["entries"], **kwargs)
    report["import_errors"] = statement["errors"] + book["errors"]
    report["book_note"] = book["note"]
    report["statement_file"] = str(statement_path)
    report["book_file"] = str(book_path)
    return report


# --------------------------------------------------------------------------
# Reporting
# --------------------------------------------------------------------------

def format_bankrec_report(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        "ব্যাংক মিলকরণ / Bank reconciliation",
        f"Statement lines: {s['statement_lines']} | "
        f"Book lines: {s['book_lines']} | Matched: {s['matched']} | "
        f"Unmatched statement: {s['unmatched_statement']} | "
        f"Unmatched book: {s['unmatched_book']}",
    ]
    if report.get("book_note"):
        lines.append(f"Note: {report['book_note']}")
    for err in report.get("import_errors", []):
        lines.append(f"  IMPORT: {err['message']}")
    for dup in report.get("statement_duplicates", []):
        lines.append(
            f"  DUPLICATE statement line: row {dup['row']} duplicates "
            f"row {dup['duplicate_of_row']} ({dup['date']} "
            f"{dup['signed_amount']} {dup['description']}) — "
            "ডুপ্লিকেট কিনা যাচাই করুন")
    if report["matched"]:
        lines.append("\nMatched / মিলেছে:")
        for m in report["matched"]:
            st, bk = m["statement"], m["book"]
            lines.append(
                f"  {st['date']} {st['signed_amount']:>12} "
                f"{st['description']}  <->  book {bk['date']} "
                f"{bk['description']}"
                + (f" [{m['confidence']} confidence]"
                   if m["confidence"] == "low" else ""))
    if report["unmatched_statement"]:
        lines.append("\nStatement-এ আছে, বইয়ে নেই / In statement, "
                     "not in books (bank charges, interest, direct "
                     "deposits...):")
        for e in report["unmatched_statement"]:
            lines.append(f"  {e['date']} {e['signed_amount']:>12} "
                         f"{e['description']}")
    if report["unmatched_book"]:
        lines.append("\nবইয়ে আছে, statement-এ নেই / In books, not in "
                     "statement (deposits in transit / outstanding "
                     "payments):")
        for e in report["unmatched_book"]:
            lines.append(f"  {e['date']} {e['signed_amount']:>12} "
                         f"{e['description']}")
    lines += [
        "\nBalance reconciliation / ব্যালেন্স মিলকরণ:",
        f"  Statement closing balance      : "
        f"{s['statement_closing_balance']}",
        f"  + Deposits in transit          : "
        f"{s['deposits_in_transit']}",
        f"  - Outstanding payments         : "
        f"{s['outstanding_payments']}",
        f"  = Adjusted statement balance   : "
        f"{s['adjusted_statement_balance']}",
        f"  Book closing balance           : "
        f"{s['book_closing_balance']}",
        f"  + Bank credits not in books    : "
        f"{s['bank_credits_not_in_book']}",
        f"  - Bank debits not in books     : "
        f"{s['bank_debits_not_in_book']}",
        f"  = Adjusted book balance        : "
        f"{s['adjusted_book_balance']}",
        f"  Difference                     : {s['difference']}",
    ]
    for assumption in s["assumptions"]:
        lines.append(f"  (assumption: {assumption})")
    lines.append(
        "✅ সম্পূর্ণ মিলেছে / Fully reconciled."
        if s["reconciled"] else
        "⚠️ এখনো পুরোপুরি মেলেনি — উপরের unmatched লাইনগুলো দেখুন / "
        "Not fully reconciled yet — see unmatched lines above.")
    return "\n".join(lines)


def write_bankrec_csv(report: dict[str, Any],
                      path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["status", "statement_date", "statement_amount",
                         "statement_description", "book_date",
                         "book_amount", "book_description",
                         "book_ledger", "voucher_no", "confidence",
                         "date_diff_days", "description_similarity"])
        for m in report["matched"]:
            st, bk = m["statement"], m["book"]
            writer.writerow(["matched", st["date"], st["signed_amount"],
                             st["description"], bk["date"],
                             bk["signed_amount"], bk["description"],
                             bk["ledger"], bk["voucher_no"],
                             m["confidence"], m["date_diff_days"],
                             m["description_similarity"]])
        for e in report["unmatched_statement"]:
            writer.writerow(["unmatched_statement", e["date"],
                             e["signed_amount"], e["description"],
                             "", "", "", "", "", "", "", ""])
        for e in report["unmatched_book"]:
            writer.writerow(["unmatched_book", "", "", "", e["date"],
                             e["signed_amount"], e["description"],
                             e["ledger"], e["voucher_no"], "", "", ""])
        writer.writerow([])
        writer.writerow(["summary_key", "summary_value"])
        for key, value in report["summary"].items():
            if key == "assumptions":
                value = "; ".join(value)
            writer.writerow([key, value])
    return target
