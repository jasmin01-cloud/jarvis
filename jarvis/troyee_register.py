"""Troyee Purchase/Sales Register + Voucher List report parser
(.xls/.xlsx/.csv export).

Troyee's Purchase/Sales Register export is a *report of invoices that are
already entered in Troyee* — not a source file for new entry. This module
recognises that report layout (title row decides purchase vs sales)
and turns it into normalized purchase/sales records (compatible with
jarvis.purchase / jarvis.sales validation/plan) so the data can
be inspected, reconciled, or — only with an explicit override — re-entered
into another company/database. The CLI guards against accidental
re-entry (duplicate stock/ledger postings) by default.

Report layout handled (Troyee Enterprise 2.4 purchase + sales exports,
both verified against real exports; structure only, no real data here):
  report header rows (company / "Purchase Register" or "Sales Register"
  / date range)
  column header:
      purchase: Date | Ref. No | Particulars | Qty/Unit | Bonus Qty |
                Rate | Per | Other Additional Accounts | (blank) |
                Total Amount
      sales:    Date | Ref. No | Particulars | Qty/Unit | Bonus Qty |
                Rate | Per | Other Add. Accounts | VAT Amount |
                Total Amount
      ... with "(In Taka)" sub-labels under some columns (purchase)
  per invoice:
      header row: Excel date | PI#/SI#...... | party (in Particulars)
      item rows (shifted one column right):
          (blank) | item name | qty | unit | bonus qty | rate | per |
          other additional amount | [VAT amount] | line total
      Sales arithmetic (verified): line total =
      qty*rate - Other Add. Accounts + VAT Amount, i.e. the sales
      "Other Add." column is a per-line DEDUCTION (mapped to discount),
      and VAT may be blank/0.
      blank rows, then a "Sub Total :" row (zeros in the 2.4 export —
      totals are recomputed from the lines, never trusted from there)
  "Total Add :" / "Total Less :" / "Grand Net Total :" / printed-from rows

Voucher List exports (already-entered Payment/Receipt/Journal/
Contra vouchers, same re-entry guard) are handled too — see the voucher
section at the bottom: a flat CSV list (Voucher_No |
Transaction_Date | Voucher_Type | Particulars | Description |
Debit_Amount | Credit_Amount | Narration, paired Dr/Cr rows per
voucher) and the Troyee "Voucher List" report (.xls: title /
"Receipt", "Payment", "Journal" or "Contra" section (Contra
section layout ASSUMED identical - no Contra export seen yet) /
Transaction Date +
Vch. No. + Particulars header with Debit/Credit "(in BDT)" sub-row;
voucher header row = date + RV#/PV#..., then ledger rows with the
amount under Debit or Credit, "Grand Total :" footer whose Credit
cell may be 0 in the 2.4 export — totals are recomputed from the
lines). The "Voucher List With Narration" variant (verified against
a real Journal export, v0.6.1) has a 5-column header (Transaction
Date | Vch. Number | Particulars | Debit | Credit, "(in BDT)"
sub-row) but data shifted left into 3 columns (date | JV#...;
ledger | debit | credit), a "Narration :" row after each voucher's
lines (narration text in column 2, may be blank), and a Grand Total
with both Debit and Credit filled.

No real business data lives in this module; tests use synthetic replicas.
"""
from __future__ import annotations

import csv
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from .accounting import _norm_header, parse_amount, parse_date

REGISTER_FORMAT = "troyee_purchase_register"
SALES_REGISTER_FORMAT = "troyee_sales_register"
PAYMENT_VOUCHER_LIST_FORMAT = "troyee_payment_voucher_list"
RECEIPT_VOUCHER_LIST_FORMAT = "troyee_receipt_voucher_list"
JOURNAL_VOUCHER_LIST_FORMAT = "troyee_journal_voucher_list"
CONTRA_VOUCHER_LIST_FORMAT = "troyee_contra_voucher_list"
_VOUCHER_LIST_FORMATS = {
    "payment": PAYMENT_VOUCHER_LIST_FORMAT,
    "receipt": RECEIPT_VOUCHER_LIST_FORMAT,
    "journal": JOURNAL_VOUCHER_LIST_FORMAT,
    "contra": CONTRA_VOUCHER_LIST_FORMAT,
}

REGISTER_WARNING = (
    "সতর্কতা: এটি Troyee Purchase Register রিপোর্ট — এই ক্রয়গুলো Troyee-তে "
    "আগেই এন্ট্রি করা আছে। এই ফাইল থেকে আবার এন্ট্রি দিলে ডুপ্লিকেট "
    "স্টক/লেজার পোস্টিং হবে। শুধু অন্য কোম্পানি/ডাটাবেসে তোলার উদ্দেশ্য "
    "থাকলে --allow-register-reentry দিয়ে স্পষ্টভাবে অনুমতি দিন। / "
    "WARNING: this is a Troyee Purchase Register report of purchases "
    "ALREADY entered in Troyee. Re-entering it would duplicate stock/"
    "ledger postings. Pass --allow-register-reentry only if you "
    "deliberately want to load it into another company/database."
)

SALES_REGISTER_WARNING = (
    "সতর্কতা: এটি Troyee Sales Register রিপোর্ট — এই বিক্রিগুলো Troyee-তে "
    "আগেই এন্ট্রি করা আছে। এই ফাইল থেকে আবার এন্ট্রি দিলে ডুপ্লিকেট "
    "স্টক/লেজার পোস্টিং হবে। শুধু অন্য কোম্পানি/ডাটাবেসে তোলার উদ্দেশ্য "
    "থাকলে --allow-register-reentry দিয়ে স্পষ্টভাবে অনুমতি দিন। / "
    "WARNING: this is a Troyee Sales Register report of sales ALREADY "
    "entered in Troyee. Re-entering it would duplicate stock/ledger "
    "postings. Pass --allow-register-reentry only if you deliberately "
    "want to load it into another company/database."
)


def _voucher_list_warning(kind: str) -> str:
    title = {"payment": "Payment", "receipt": "Receipt",
             "journal": "Journal",
             "contra": "Contra"}.get(kind, kind.capitalize())
    return (
        f"সতর্কতা: এটি Troyee {title} Voucher List export — এই ভাউচারগুলো "
        "Troyee-তে আগেই এন্ট্রি করা আছে। এই ফাইল থেকে আবার এন্ট্রি দিলে "
        "ডুপ্লিকেট লেজার পোস্টিং হবে। শুধু অন্য কোম্পানি/ডাটাবেসে তোলার "
        "উদ্দেশ্য থাকলে --allow-register-reentry দিয়ে স্পষ্টভাবে অনুমতি "
        f"দিন। / WARNING: this is a Troyee {title} Voucher List export of "
        f"{title.lower()} vouchers ALREADY entered in Troyee. Re-entering "
        "it would duplicate ledger postings. Pass "
        "--allow-register-reentry only if you deliberately want to load "
        "it into another company/database.")


PAYMENT_VOUCHER_LIST_WARNING = _voucher_list_warning("payment")
RECEIPT_VOUCHER_LIST_WARNING = _voucher_list_warning("receipt")
JOURNAL_VOUCHER_LIST_WARNING = _voucher_list_warning("journal")
CONTRA_VOUCHER_LIST_WARNING = _voucher_list_warning("contra")

_EXCEL_EPOCH = date(1899, 12, 30)  # Excel serial day 0 (1900 date system)
_REF_RE = re.compile(r"^[A-Za-z]{1,4}#\S+$")
_TOTAL_LABELS = ("sub total", "total add", "total less", "grand net total",
                 "grand total", "net total")


class RegisterError(Exception):
    pass


def excel_serial_to_date(value: float) -> date:
    """Excel serial (1900 system) -> date. 46200-ish values in exports."""
    return _EXCEL_EPOCH + timedelta(days=int(value))


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def read_xls_rows(path: str | Path) -> list[list[Any]]:
    """Raw rows from a legacy .xls file (xlrd). Date cells -> ISO strings,
    numbers stay numeric so the parser can tell qty from item names."""
    try:
        import xlrd
    except ImportError as exc:
        raise RegisterError(
            "xlrd is not installed (needed for .xls): pip install xlrd"
        ) from exc
    try:
        workbook = xlrd.open_workbook(str(path))
    except Exception as exc:
        raise RegisterError(f"Could not read .xls file {path}: {exc}") from exc
    sheet = workbook.sheet_by_index(0)
    rows: list[list[Any]] = []
    for r in range(sheet.nrows):
        row: list[Any] = []
        for c in range(sheet.ncols):
            cell = sheet.cell(r, c)
            if cell.ctype == xlrd.XL_CELL_DATE:
                try:
                    row.append(xlrd.xldate_as_datetime(
                        cell.value, workbook.datemode).date().isoformat())
                except Exception:
                    row.append(cell.value)
            elif cell.ctype == xlrd.XL_CELL_NUMBER:
                row.append(cell.value)
            else:
                row.append(_cell_text(cell.value))
        rows.append(row)
    return rows


def read_spreadsheet_rows(path: str | Path) -> list[list[Any]]:
    """Raw cell rows for .xls/.xlsx/.csv (no header interpretation)."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".xls":
        return read_xls_rows(path)
    if suffix in {".xlsx", ".xlsm"}:
        try:
            from openpyxl import load_workbook
        except ImportError as exc:  # pragma: no cover
            raise RegisterError(
                "openpyxl is not installed: pip install openpyxl") from exc
        workbook = load_workbook(path, read_only=True, data_only=True)
        sheet = workbook.worksheets[0]
        rows = [[("" if v is None else v) for v in row]
                for row in sheet.iter_rows(values_only=True)]
        workbook.close()
        return rows
    if suffix == ".csv":
        with open(path, newline="", encoding="utf-8-sig") as handle:
            return [list(row) for row in csv.reader(handle)]
    raise RegisterError(f"Unsupported spreadsheet type '{suffix}'")


def _header_index(rows: list[list[Any]]) -> int | None:
    """Row index of the register column header, or None if not a register."""
    for index, row in enumerate(rows[:40]):
        labels = [_norm_header(_cell_text(c)) for c in row]
        if ("date" in labels and "ref no" in labels
                and "particulars" in labels
                and any(l.startswith("qty") for l in labels)
                and "bonus qty" in labels and "rate" in labels):
            title_above = any(
                ("purchase register" in _norm_header(_cell_text(c))
                 or "sales register" in _norm_header(_cell_text(c)))
                for above in rows[:index + 1] for c in above)
            # Header shape alone is distinctive enough; title confirms.
            if title_above or "per" in labels:
                return index
    return None


def _register_kind(rows: list[list[Any]], header_at: int) -> str:
    """'sales' if the report title says Sales Register, else 'purchase'.

    The column layout is identical, so the title row is the only
    distinguisher; a register-shaped file with no title keeps the
    historical purchase interpretation.
    """
    for above in rows[:header_at + 1]:
        for cell in above:
            text = _norm_header(_cell_text(cell))
            if "sales register" in text:
                return "sales"
            if "purchase register" in text:
                return "purchase"
    return "purchase"


def is_purchase_register(rows: list[list[Any]]) -> bool:
    header_at = _header_index(rows)
    return header_at is not None and _register_kind(rows, header_at) == "purchase"


def is_sales_register(rows: list[list[Any]]) -> bool:
    header_at = _header_index(rows)
    return header_at is not None and _register_kind(rows, header_at) == "sales"


def _num(value: Any) -> Decimal | None:
    try:
        return parse_amount(value)
    except (ValueError, TypeError):
        return None


def _fmt(value: Decimal | None) -> str:
    if value is None:
        return ""
    if value == value.to_integral():
        return str(int(value))
    return format(value.quantize(Decimal("0.01")), "f")


def _row_date(value: Any) -> date | None:
    """Invoice-header date cell: Excel serial, date object, or text date."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if 20000 < value < 80000:  # plausible Excel serial range
            return excel_serial_to_date(float(value))
        return None
    text = _cell_text(value)
    if not text:
        return None
    if re.fullmatch(r"\d+(\.\d+)?", text):
        serial = float(text)
        if 20000 < serial < 80000:
            return excel_serial_to_date(serial)
        return None
    try:
        return parse_date(text)
    except ValueError:
        return None


def parse_purchase_register_rows(rows: list[list[Any]]) -> dict[str, Any]:
    """Parse Purchase Register rows (see _parse_register_rows)."""
    return _parse_register_rows(rows, "purchase")


def parse_sales_register_rows(rows: list[list[Any]]) -> dict[str, Any]:
    """Parse Sales Register rows (see _parse_register_rows).

    Verified against a real Troyee 2.4 Sales Register (with VAT)
    export: columns ... | Other Add. Accounts | VAT Amount |
    Total Amount, with line total = qty*rate - OtherAdd + VAT.
    Records carry ``customer`` instead of ``supplier``, the OtherAdd
    deduction as ``discount`` and the VAT column as ``vat``.
    """
    return _parse_register_rows(rows, "sales")


def _parse_register_rows(rows: list[list[Any]],
                         kind: str) -> dict[str, Any]:
    """Parse register rows -> invoices + flat normalized records.

    Raises RegisterError if the layout is not a Troyee register of the
    requested kind (title row decides; untitled = purchase). Invoice
    totals are recomputed from lines; the export's zero "Sub Total"
    rows are ignored. The report's Grand Net Total (when present) is
    returned for reconciliation only.
    """
    header_at = _header_index(rows)
    title = "Sales" if kind == "sales" else "Purchase"
    if header_at is None or _register_kind(rows, header_at) != kind:
        raise RegisterError(
            f"Not a Troyee {title} Register layout (column header "
            "Date | Ref. No | Particulars | Qty/Unit | Bonus Qty | Rate "
            f"with a {title} Register title not found).")
    party_field = "customer" if kind == "sales" else "supplier"

    labels = [_norm_header(_cell_text(c)) for c in rows[header_at]]

    def col(*names: str) -> int:
        for name in names:
            if name in labels:
                return labels.index(name)
        return -1

    date_c = col("date")
    ref_c = col("ref no")
    particulars_c = col("particulars")
    bonus_c = col("bonus qty")
    rate_c = col("rate")
    per_c = col("per")
    # Item rows are shifted: item name sits in the Ref. No column, qty in
    # the Particulars column, unit in Qty/Unit, then bonus/rate/per align
    # with the header, other-additional follows Per.
    item_c, qty_c, unit_c = ref_c, particulars_c, particulars_c + 1
    other_c = next((i for i, l in enumerate(labels)
                    if l.startswith("other")), -1)
    if other_c < 0:
        other_c = per_c + 1 if per_c >= 0 else rate_c + 2
    vat_c = next((i for i, l in enumerate(labels)
                  if l.startswith("vat")), -1)
    total_c = next((i for i, l in enumerate(labels)
                    if l.startswith("total amount")), -1)
    # Sales export has a real VAT column before Total Amount, and the
    # line total sits under the Total Amount header. Purchase export
    # has a blank spacer there and the line total sits in that spacer
    # column (other + 1) — keep that legacy position when no VAT column.
    line_total_c = total_c if vat_c >= 0 and total_c >= 0 else other_c + 1

    def cell(row: list[Any], index: int) -> Any:
        return row[index] if 0 <= index < len(row) else ""

    invoices: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    report_grand_total: Decimal | None = None
    warnings: list[str] = []

    for row_no, row in enumerate(rows[header_at + 1:], start=header_at + 2):
        texts = [_cell_text(c) for c in row]
        if not any(texts):
            continue
        first = _norm_header(texts[0]) if texts else ""
        joined = " ".join(t for t in texts if t)
        if all(re.fullmatch(r"\(.*\)", t) for t in texts if t):
            continue  # "(In Taka)" sub-header row
        if first.startswith("printed from"):
            continue
        if any(first.startswith(label) for label in _TOTAL_LABELS):
            if first.startswith("grand"):
                numbers = [n for n in (_num(c) for c in row) if n]
                if numbers:
                    # Grand row also carries total qty; money is the max.
                    report_grand_total = max(numbers, key=abs)
            if first.startswith("sub total"):
                current = None  # invoice block finished
            continue

        inv_date = _row_date(cell(row, date_c))
        ref = _cell_text(cell(row, ref_c))
        party = _cell_text(cell(row, particulars_c))
        if inv_date and ref and party and _num(party) is None:
            current = {
                "invoice_no": ref,
                "date": inv_date.isoformat(),
                "due_date": inv_date.isoformat(),
                party_field: party,
                "lines": [],
                "source_row": row_no,
            }
            invoices.append(current)
            continue

        item = _cell_text(cell(row, item_c))
        qty = _num(cell(row, qty_c))
        if current is not None and item and qty is not None:
            rate = _num(cell(row, rate_c))
            line_total = _num(cell(row, line_total_c))
            bonus = _num(cell(row, bonus_c))
            other = _num(cell(row, other_c))
            vat = _num(cell(row, vat_c)) if vat_c >= 0 else None
            unit = _cell_text(cell(row, unit_c))
            per = _cell_text(cell(row, per_c)) or unit
            # Sales: "Other Add. Accounts" is a per-line deduction
            # (verified: total = qty*rate - other + VAT), so it maps
            # to discount, never to an addition. Purchase keeps the
            # raw other_additional amount with discount 0.
            discount = other if kind == "sales" else None
            line = {
                "item": item,
                "description": item,
                "quantity": _fmt(qty),
                "unit": unit,
                "bonus_qty": _fmt(bonus) or "0",
                "rate": _fmt(rate),
                "per": per,
                "discount": _fmt(discount) or "0",
                "vat": _fmt(vat) or "0",
                "other_additional": _fmt(other) or "0",
                "line_amount": _fmt(line_total),
                "source_row": row_no,
            }
            if rate is not None and line_total is not None:
                expected = qty * rate
                if kind == "sales":
                    expected -= other or Decimal("0")
                    expected += vat or Decimal("0")
                if abs(expected - line_total) > Decimal("1.00"):
                    warnings.append(
                        f"Row {row_no}: qty x rate"
                        + (" - other add. + VAT" if kind == "sales"
                           else "")
                        + f" != line total for item '{item}' (register "
                        "line kept as-is; validation will flag it).")
            current["lines"].append(line)
            continue

        if joined:
            warnings.append(
                f"Row {row_no}: unrecognised register row skipped: "
                f"{joined[:80]!r}")

    records: list[dict[str, str]] = []
    grand_total = Decimal("0")
    for invoice in invoices:
        computed = sum((_num(l["line_amount"]) or Decimal("0"))
                       for l in invoice["lines"])
        other_total = sum((_num(l["other_additional"]) or Decimal("0"))
                          for l in invoice["lines"])
        invoice["computed_total"] = _fmt(computed)
        invoice["other_additional_total"] = _fmt(other_total)
        invoice["discount_total"] = _fmt(sum(
            (_num(l["discount"]) or Decimal("0"))
            for l in invoice["lines"]))
        invoice["vat_total"] = _fmt(sum(
            (_num(l["vat"]) or Decimal("0")) for l in invoice["lines"]))
        invoice["total_qty"] = _fmt(sum(
            (_num(l["quantity"]) or Decimal("0")) for l in invoice["lines"]))
        grand_total += computed
        for line in invoice["lines"]:
            records.append({
                "invoice_no": invoice["invoice_no"],
                "date": invoice["date"],
                "due_date": invoice["due_date"],
                party_field: invoice[party_field],
                "item": line["item"],
                "description": line["description"],
                "quantity": line["quantity"],
                "unit": line["unit"],
                "bonus_qty": line["bonus_qty"],
                "rate": line["rate"],
                "per": line["per"],
                "discount": line["discount"],
                "vat": line["vat"],
                "other_additional": line["other_additional"],
                "line_amount": line["line_amount"],
                "invoice_total": _fmt(computed),
                "_source_format": (SALES_REGISTER_FORMAT
                                   if kind == "sales" else REGISTER_FORMAT),
            })

    if report_grand_total is not None and invoices:
        if abs(report_grand_total - grand_total) > Decimal("1.00"):
            warnings.append(
                "Report Grand Net Total does not match the sum of parsed "
                "lines (difference may be Total Add/Less adjustments); "
                "reconcile before trusting either figure.")

    return {
        "format": (SALES_REGISTER_FORMAT if kind == "sales"
                   else REGISTER_FORMAT),
        "register_kind": kind,
        "entry_type": kind,
        "is_register": True,
        "warning": (SALES_REGISTER_WARNING if kind == "sales"
                    else REGISTER_WARNING),
        "invoices": invoices,
        "records": records,
        "total_invoices": len(invoices),
        "total_lines": len(records),
        "grand_total_computed": _fmt(grand_total),
        "report_grand_total": _fmt(report_grand_total),
        "warnings": warnings,
    }


def parse_purchase_register_file(path: str | Path) -> dict[str, Any]:
    return parse_purchase_register_rows(read_spreadsheet_rows(path))


def parse_sales_register_file(path: str | Path) -> dict[str, Any]:
    return parse_sales_register_rows(read_spreadsheet_rows(path))


# --------------------------------------------------------------------------
# Payment / Receipt / Journal / Contra Voucher List exports
# (already-entered; Contra section layout assumed identical)
# --------------------------------------------------------------------------
_VOUCHER_CSV_HEADERS = {"voucher no", "transaction date", "voucher type",
                        "particulars", "debit amount", "credit amount"}


def _voucher_list_result(kind: str, vouchers: list[dict[str, Any]],
                         records: list[dict[str, str]],
                         report_grand_total: Decimal | None,
                         warnings: list[str]) -> dict[str, Any]:
    grand_total = sum((_num(v["computed_total"]) or Decimal("0"))
                      for v in vouchers)
    return {
        "format": _VOUCHER_LIST_FORMATS[kind],
        "register_kind": kind,
        "entry_type": kind,
        "is_register": True,
        "warning": _voucher_list_warning(kind),
        "vouchers": vouchers,
        # documents/cli summary compatibility (invoice wording there).
        "invoices": vouchers,
        "records": records,
        "total_vouchers": len(vouchers),
        "total_invoices": len(vouchers),
        "total_lines": len(records),
        "grand_total_computed": _fmt(grand_total),
        "report_grand_total": _fmt(report_grand_total),
        "warnings": warnings,
    }


def _amt(value: Any) -> str:
    """Amount cell -> text, blank for blank/zero (one side per line)."""
    number = _num(value)
    return _fmt(number) if number else ""


def _finish_voucher(kind: str, voucher: dict[str, Any],
                    records: list[dict[str, str]],
                    warnings: list[str]) -> None:
    debit = sum((_num(l["debit"]) or Decimal("0"))
                for l in voucher["lines"])
    credit = sum((_num(l["credit"]) or Decimal("0"))
                 for l in voucher["lines"])
    voucher["total_debit"] = _fmt(debit)
    voucher["total_credit"] = _fmt(credit)
    voucher["computed_total"] = _fmt(max(debit, credit))
    if abs(debit - credit) > Decimal("0.01"):
        warnings.append(
            f"Voucher {voucher['voucher_no']}: total Debit != total "
            "Credit in the export (kept as-is; validation will flag it).")
    for line in voucher["lines"]:
        records.append({
            "voucher_no": voucher["voucher_no"],
            "voucher_type": kind,
            "date": voucher["date"],
            "ledger": line["ledger"],
            "debit": line["debit"],
            "credit": line["credit"],
            "line_narration": line.get("line_narration", ""),
            # Narration is a voucher-level field: emit it on the first
            # record only so grouping dedupes it instead of treating
            # the repeated export value as per-line narration.
            "narration": voucher.get("narration", "")
            if line is voucher["lines"][0] else "",
            "_source_format": _VOUCHER_LIST_FORMATS[kind],
        })


def parse_voucher_list_csv_rows(rows: list[list[Any]]) \
        -> dict[str, Any] | None:
    """Flat Voucher List CSV export -> voucher records, or None.

    Headers: Voucher_No | Transaction_Date (DD/MM/YYYY) | Voucher_Type |
    Particulars (= ledger name) | Description | Debit_Amount |
    Credit_Amount | Narration. Paired rows per voucher (Dr ledger,
    Cr Cash for payment); narration repeats on every row and is
    deduped to the voucher. All rows must share one voucher type.
    """
    if not rows:
        return None
    labels = [_norm_header(_cell_text(c)) for c in rows[0]]
    if not _VOUCHER_CSV_HEADERS.issubset(set(labels)):
        return None
    col = {name: labels.index(name) for name in labels if name}

    def cell(row: list[Any], name: str) -> str:
        index = col.get(name, -1)
        return _cell_text(row[index]) if 0 <= index < len(row) else ""

    vouchers: list[dict[str, Any]] = []
    by_no: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    kind = ""
    for row_no, row in enumerate(rows[1:], start=2):
        if not any(_cell_text(c) for c in row):
            continue
        row_kind = _norm_header(cell(row, "voucher type"))
        row_kind = ("payment" if row_kind.startswith("payment")
                    else "receipt" if row_kind.startswith("receipt")
                    else "journal" if row_kind.startswith("journal")
                    else "contra" if row_kind.startswith("contra")
                    else "")
        if not row_kind:
            warnings.append(f"Row {row_no}: unknown Voucher_Type "
                            "skipped.")
            continue
        if kind and row_kind != kind:
            raise RegisterError(
                "Voucher List export mixes voucher types "
                "(Payment/Receipt/Journal/Contra); split it into "
                "separate files.")
        kind = row_kind
        voucher_no = cell(row, "voucher no")
        parsed = _row_date(cell(row, "transaction date"))
        if parsed is None:
            try:
                parsed = parse_date(cell(row, "transaction date"))
            except ValueError:
                parsed = None
        voucher = by_no.get(voucher_no)
        if voucher is None:
            voucher = {
                "voucher_no": voucher_no,
                "voucher_type": kind,
                "date": parsed.isoformat() if parsed else
                cell(row, "transaction date"),
                "narration": cell(row, "narration"),
                "lines": [],
                "source_row": row_no,
            }
            by_no[voucher_no] = voucher
            vouchers.append(voucher)
        elif not voucher["narration"]:
            voucher["narration"] = cell(row, "narration")
        voucher["lines"].append({
            "ledger": cell(row, "particulars"),
            "debit": _amt(cell(row, "debit amount")),
            "credit": _amt(cell(row, "credit amount")),
            "line_narration": cell(row, "description"),
            "source_row": row_no,
        })
    if not vouchers:
        return None
    records: list[dict[str, str]] = []
    for voucher in vouchers:
        _finish_voucher(kind, voucher, records, warnings)
    return _voucher_list_result(kind, vouchers, records, None, warnings)


def parse_voucher_list_report_rows(rows: list[list[Any]]) \
        -> dict[str, Any] | None:
    """Troyee "Voucher List" report (.xls) -> voucher records, or None.

    Layout (verified against real 2.4 Receipt and Journal exports;
    structure only): report header rows, "Voucher List" title,
    date range, "Receipt"/"Payment"/"Journal"/"Contra" section
    row (Contra assumed identical layout), then a
    column header spread over rows ("Transaction"/"Date",
    "Vch. No.", "Particulars", with "Debit"/"Credit" and
    "(in BDT)" sub-labels). Per voucher: header row = date (Excel
    serial / date cell) | RV#.../PV#.../JV#... | blank; ledger
    rows = ledger name | debit amount | credit amount (party Cr +
    Cash Dr for receipt, party/expense Dr + Cash Cr for payment,
    journal Dr/Cr lines as exported); blank rows between. Footer:
    "Grand Total :" with the Debit total (Credit cell may be 0 —
    recomputed from lines), prepared/checked/authorized rows,
    printed-from row.

    "Voucher List With Narration" variant (Journal, verified
    v0.6.1): title says so, header is 5 columns (Transaction Date |
    Vch. Number | Particulars | Debit | Credit) but the data is
    shifted left into the same 3 columns as above, and each
    voucher's lines are followed by a "Narration :" row with the
    narration text in column 2 (may be blank). Its Grand Total
    carries both Debit and Credit.
    """
    title_at = section_at = None
    kind = ""
    for index, row in enumerate(rows[:40]):
        for cell_value in row:
            text = _norm_header(_cell_text(cell_value))
            if text.startswith("voucher list"):
                title_at = index
            if text in ("receipt", "payment", "journal",
                        "journal voucher", "contra",
                        "contra voucher") and title_at is not None:
                section_at = index
                kind = ("journal" if text.startswith("journal")
                        else "contra" if text.startswith("contra")
                        else text)
    if title_at is None or section_at is None:
        return None
    # Column header must mention Vch. No. + Particulars + Debit/Credit.
    header_text = " ".join(
        _norm_header(_cell_text(c))
        for row in rows[section_at:section_at + 8] for c in row)
    if not (("vch no" in header_text or "vch number" in header_text)
            and all(word in header_text
                    for word in ("particulars", "debit", "credit"))):
        return None

    vouchers: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    report_grand_total: Decimal | None = None
    warnings: list[str] = []
    for row_no, row in enumerate(rows[section_at + 1:],
                                 start=section_at + 2):
        cells = [_cell_text(c) for c in (list(row) + ["", "", ""])[:3]]
        if not any(cells):
            continue
        first = _norm_header(cells[0])
        if first.startswith("printed from") or first in (
                "prepared by", "checked recommended by",
                "authorized by"):
            continue
        if first.startswith("narration"):
            # "Voucher List With Narration" variant: narration text
            # sits in column 2 (may be blank) after the lines.
            if current is not None:
                text = " ".join(c for c in cells[1:] if c).strip()
                if text and not current["narration"]:
                    current["narration"] = text
            continue
        if first.startswith("grand total"):
            # Debit total is the money figure; the Credit cell is 0
            # in the plain 2.4 export (both filled in the narration
            # variant), so reconcile against Debit, recomputed from
            # the lines, and only cross-check a filled Credit cell.
            report_grand_total = _num(cells[1])
            credit_total = _num(cells[2])
            if (report_grand_total is not None and credit_total
                    and abs(report_grand_total - credit_total)
                    > Decimal("0.01")):
                warnings.append(
                    "Report Grand Total Debit != Credit in the "
                    "export; reconcile before trusting either figure.")
            current = None
            continue
        if first.startswith(("total", "sub total")):
            current = None
            continue
        ref = cells[1]
        if _REF_RE.match(ref) and _row_date(row[0] if row else ""):
            current = {
                "voucher_no": ref,
                "voucher_type": kind,
                "date": _row_date(row[0]).isoformat(),  # type: ignore
                "narration": "",
                "lines": [],
                "source_row": row_no,
            }
            vouchers.append(current)
            continue
        if current is not None and cells[0] and (cells[1] or cells[2]):
            current["lines"].append({
                "ledger": cells[0],
                "debit": _amt(cells[1]),
                "credit": _amt(cells[2]),
                "line_narration": "",
                "source_row": row_no,
            })
            continue
        # Header/sub-header rows above the first voucher are expected.
        if vouchers:
            warnings.append(
                f"Row {row_no}: unrecognised voucher-list row skipped.")
    if not vouchers:
        return None
    records: list[dict[str, str]] = []
    for voucher in vouchers:
        _finish_voucher(kind, voucher, records, warnings)
    result = _voucher_list_result(kind, vouchers, records,
                                  report_grand_total, warnings)
    if report_grand_total is not None and abs(
            report_grand_total
            - Decimal(result["grand_total_computed"] or "0")) \
            > Decimal("1.00"):
        warnings.append(
            "Report Grand Total (Debit) does not match the sum of "
            "parsed vouchers; reconcile before trusting either figure.")
    return result


def parse_voucher_list_rows(rows: list[list[Any]]) \
        -> dict[str, Any] | None:
    """Either voucher-list layout (flat CSV or Voucher List report)."""
    return parse_voucher_list_csv_rows(rows) \
        or parse_voucher_list_report_rows(rows)


def is_voucher_list(rows: list[list[Any]]) -> bool:
    return parse_voucher_list_rows(rows) is not None


def parse_voucher_list_file(path: str | Path) -> dict[str, Any]:
    result = parse_voucher_list_rows(read_spreadsheet_rows(path))
    if result is None:
        raise RegisterError(
            "Not a Troyee Payment/Receipt/Journal/Contra Voucher "
            "List layout.")
    return result


def detect_register(path: str | Path) -> dict[str, Any] | None:
    """Parsed register dict if the file is a Troyee Purchase/Sales
    Register or Payment/Receipt/Journal/Contra Voucher List export
    (title/header
    decides; result carries register_kind), else None. Only
    spreadsheet formats are inspected."""
    if Path(path).suffix.lower() not in {".xls", ".xlsx", ".xlsm", ".csv"}:
        return None
    rows = read_spreadsheet_rows(path)
    header_at = _header_index(rows)
    if header_at is not None:
        return _parse_register_rows(rows, _register_kind(rows, header_at))
    return parse_voucher_list_rows(rows)
