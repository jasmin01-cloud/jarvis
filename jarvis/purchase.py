"""Purchase-invoice model, validation and desktop entry planning.

First confirmed live use case: Troyee Enterprise DESKTOP, Purchase entry.
Since v0.3.0 the Troyee Enterprise 2.4 Purchase Invoice screen layout is
known from the user's screenshots (see
examples/troyee/purchase/troyee-desktop-purchase.config.json): header
Invoice No (auto) / Date (DDMMYYYY) / Party Name / Purchase Ledger /
Due Date / Branch / Location / Buyer / Ref. Type / Ref. No., item grid
Name of Item | Description | Qty | Rate | per | Total Amt | Disc. |
Net Total | Batch | Bonus Qty, footer Narration / Total Amount / Less /
Add / Net Amount with Day Book / Config / Save / Close buttons.
Confirmed from the user's video + answers (v0.3.1): Party Name and
Name of Item show a dropdown list, and typing the EXACT name + Enter
selects it; Purchase Ledger then auto-fills, Due Date defaults to the
invoice date, Branch/Location are pre-filled, Buyer/Ref. Type stay
"End of List". Description is left blank, Qty is typed as number only
(unit suffix auto), Rate auto-fills but is overtyped, Disc. is typed,
Batch blank, Bonus Qty defaults to 0. Enter in the last item column
moves on and an Add/Less popup (Ledger Name | +/- | Amount, Apply)
can appear after a line / before the footer -- its exact timing is
uncertain, so the plan checks for it at every line end; afterwards
focus may go to Narration, so the next line starts by clicking the
next empty Name of Item cell. Narration is typed in the footer;
Less/Add footer amounts come from the Add/Less popup. Save button
click opens a Yes/No confirmation -> Yes. Whether a fresh Add screen
then opens automatically is still unknown, so by default the plan
pauses for user confirmation before the next invoice
(auto_next_invoice=false). Coordinates in the shipped config are
relative estimates and must be calibrated on the user's PC; exact-name
selection and the Net Amount must be verified (screenshot/OCR hook or
user confirmation) before Save, otherwise entry stops instead of
guessing a similar name or saving a mismatched total.

Invoice shape:

- flat rows (Excel/CSV/PDF, incl. Troyee Purchase Register exports via
  jarvis.troyee_register) are grouped into invoices by invoice/bill no
  + supplier; rows of one invoice are expected to be contiguous
- header fields (once per invoice): date, supplier (party), invoice_no,
  purchase_ledger, due_date, branch, location, buyer, ref_type, ref_no,
  warehouse/godown, payment_type, payment_ledger, narration
- line fields (repeat per item): item, description, unit, quantity, rate,
  per, total_amt, discount, vat, line_amount (net total), batch, bonus_qty
- invoice-level money: other_charges (footer Add), overall_discount
  (footer Less), invoice_total

Validation (bilingual messages): quantity > 0, rate >= 0,
line_amount ~= quantity*rate - discount + VAT, invoice_total ~=
sum(lines) + other_charges - overall_discount (configurable tolerance),
duplicate invoice (same supplier + invoice no in separate blocks),
conflicting supplier/date for one invoice no, blank supplier/item, and
unknown supplier/item warnings against optional master lists.

Desktop entry is planned before it is typed: ``build_purchase_plan``
emits the exact click/type/key sequence for review (dry-run simulator),
and live execution refuses to run while required placeholders
(add-line / save / new-invoice keys or clicks) are still unfilled.
Checkpointing is per invoice, never per line, so a half-entered invoice
is never silently marked done.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable

from .accounting import _issue, _norm_header, canonicalize_record, parse_amount, parse_date
from .entry import EntryError, load_checkpoint, save_checkpoint, write_report
from .normalize import record_hash

HEADER_FIELDS = ["invoice_no", "date", "supplier", "purchase_ledger",
                 "due_date", "branch", "location", "buyer", "ref_type",
                 "ref_no", "warehouse", "payment_type", "payment_ledger",
                 "narration", "add_ledger", "add_amount",
                 "less_ledger", "less_amount"]
LINE_FIELDS = ["item", "description", "unit", "quantity", "rate", "per",
               "total_amt", "discount", "vat", "line_amount", "batch",
               "bonus_qty"]
DEFAULT_TOLERANCE = Decimal("1.00")

# Extra header spellings beyond accounting.canonicalize_record.
_PURCHASE_ALIASES: dict[str, set[str]] = {
    "invoice_no": {"invoice no", "invoice number", "bill no", "bill number",
                   "purchase no", "purchase invoice no", "memo no",
                   "voucher no", "supplier invoice no", "challan no"},
    "supplier": {"supplier", "supplier name", "vendor", "vendor name",
                 "party", "party name", "seller"},
    "purchase_ledger": {"purchase ledger", "purchase account",
                        "purchase a c"},
    "due_date": {"due date", "payment due date", "due"},
    "branch": {"branch", "branch name"},
    "location": {"location", "location name"},
    "buyer": {"buyer", "buyer name", "purchaser"},
    "ref_type": {"ref type", "reference type"},
    "ref_no": {"ref no", "reference no", "supplier ref no",
               "supplier bill no"},
    "warehouse": {"warehouse", "godown", "store",
                  "warehouse name", "godown name"},
    "payment_type": {"payment type", "purchase type", "terms", "paid by"},
    "payment_ledger": {"payment ledger", "paid from", "cash bank ledger",
                       "ledger", "account", "account name"},
    "description": {"description", "item description", "desc"},
    "unit": {"unit", "uom", "unit name"},
    "per": {"per", "rate per", "price per"},
    "total_amt": {"total amt", "gross amount", "gross total"},
    "discount": {"discount", "line discount", "disc", "discount amount"},
    "vat": {"vat", "tax", "vat amount", "tax amount", "vat tax"},
    "line_amount": {"line amount", "amount", "line total", "item amount",
                    "net total", "net amount"},
    "batch": {"batch", "batch no", "lot", "lot no"},
    "bonus_qty": {"bonus qty", "bonus quantity", "bonus", "free qty"},
    "other_charges": {"other charges", "other charge", "transport",
                      "carrying cost", "labour", "labor",
                      "additional charge", "add", "total add"},
    "overall_discount": {"overall discount", "total discount",
                         "invoice discount", "bill discount", "less",
                         "total less"},
    "invoice_total": {"invoice total", "grand total",
                      "total payable", "bill total", "total amount",
                      "payable amount"},
    # Add/Less popup entries (Troyee footer Add/Less come from these).
    "add_ledger": {"add ledger", "add ledger name", "additional ledger",
                   "other charges ledger", "add account"},
    "add_amount": {"add amount", "additional amount"},
    "less_ledger": {"less ledger", "less ledger name", "deduction ledger",
                    "discount ledger", "less account"},
    "less_amount": {"less amount", "deduction amount"},
}
_HEADER_TO_FIELD = {
    alias: field for field, aliases in _PURCHASE_ALIASES.items()
    for alias in aliases
}
for _field in _PURCHASE_ALIASES:
    _HEADER_TO_FIELD[_field.replace("_", " ")] = _field
# Canonical names produced by older mappings / accounting canonicalize.
_LEGACY_RENAME = {"voucher_no": "invoice_no", "party": "supplier",
                  "amount": "line_amount", "ledger": "payment_ledger"}


def canonicalize_purchase_record(record: dict[str, Any]) -> dict[str, str]:
    """Rename recognised purchase headers to canonical fields."""
    # Troyee grid has both Description (per item) and Narration (footer);
    # accounting.canonicalize_record would fold Description into narration,
    # so claim it for the line field first.
    record = {
        ("item_description" if _norm_header(k) in {"description", "desc",
                                                   "item description"}
         else k): v
        for k, v in record.items()
    }
    out: dict[str, str] = {}
    for key, value in canonicalize_record(record).items():
        field = _HEADER_TO_FIELD.get(_norm_header(key), key)
        field = _LEGACY_RENAME.get(field, field)
        # First non-blank wins if two source columns map to one field.
        if field not in out or (not out[field] and value):
            out[field] = value
    return out


def _parse_money_or_percent(
    value: Any, base: Decimal | None
) -> Decimal | None:
    """Parse '500', '5%' (percent of base) etc. Blank -> None."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("%"):
        pct = parse_amount(text[:-1])
        if pct is None:
            return None
        return (base or Decimal("0")) * pct / Decimal("100")
    return parse_amount(text)


def _fmt(amount: Decimal | None) -> str:
    if amount is None:
        return ""
    text = format(amount.normalize(), "f") if amount == amount.to_integral() \
        else format(amount.quantize(Decimal("0.01")), "f")
    return text


def group_purchase_invoices(
    records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Group flat rows into invoice dicts (contiguous blocks).

    Each invoice: header fields + ``lines`` (canonical row dicts with
    ``row`` = 1-based source row number) + ``rows`` list. Money fields are
    kept as raw strings here; validation computes the numbers.
    """
    rows = [canonicalize_purchase_record(r) for r in records]
    invoices: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    current_key: tuple[str, str] | None = None

    for index, row in enumerate(rows):
        if not any(v.strip() for v in row.values()):
            continue  # skip fully blank rows
        key = (_norm_header(row.get("supplier", "")),
               _norm_header(row.get("invoice_no", "")))
        # Rows without invoice no group with the previous invoice only if
        # supplier matches; otherwise they start their own invoice.
        same = current is not None and key == current_key and (
            key[1] or key[0] == current_key[0])
        if not same:
            current = {field: "" for field in HEADER_FIELDS}
            current.update({
                "other_charges": "", "overall_discount": "",
                "invoice_total": "", "lines": [], "rows": [],
            })
            invoices.append(current)
            current_key = key
        assert current is not None
        for field in HEADER_FIELDS + ["other_charges", "overall_discount",
                                      "invoice_total"]:
            value = row.get(field, "").strip()
            if value and not current[field]:
                current[field] = value
            elif value and current[field] and value != current[field]:
                # Remember conflicts for validation instead of overwriting.
                current.setdefault("_conflicts", {}).setdefault(
                    field, set()).update({current[field], value})
        line = {field: row.get(field, "").strip() for field in LINE_FIELDS}
        line["row"] = index + 1
        current["lines"].append(line)
        current["rows"].append(index + 1)
    return invoices


def validate_purchase(
    records: list[dict[str, Any]],
    known_suppliers: Iterable[str] | None = None,
    known_items: Iterable[str] | None = None,
    known_ledgers: Iterable[str] | None = None,
    tolerance: Decimal | str | float = DEFAULT_TOLERANCE,
) -> dict[str, Any]:
    """Validate purchase rows invoice-by-invoice. See module docstring."""
    tol = Decimal(str(tolerance))
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    suppliers = {_norm_header(s) for s in (known_suppliers or [])
                 if str(s).strip()}
    items = {_norm_header(s) for s in (known_items or []) if str(s).strip()}
    ledgers = {_norm_header(s) for s in (known_ledgers or [])
               if str(s).strip()}
    invoices = group_purchase_invoices(records)

    if not invoices:
        errors.append(_issue("no_records", "কোনো রেকর্ড পাওয়া যায়নি",
                             "No records found"))

    # Duplicate / conflicting invoice detection across blocks.
    seen_blocks: dict[tuple[str, str], int] = {}
    suppliers_by_invoice_no: dict[str, set[str]] = {}
    for pos, inv in enumerate(invoices):
        key = (_norm_header(inv["supplier"]), _norm_header(inv["invoice_no"]))
        if inv["invoice_no"]:
            suppliers_by_invoice_no.setdefault(
                _norm_header(inv["invoice_no"]), set()).add(inv["supplier"])
            if key in seen_blocks:
                errors.append(_issue(
                    "duplicate_invoice",
                    f"ডুপ্লিকেট ইনভয়েস: সাপ্লায়ার '{inv['supplier']}'-এর "
                    f"বিল/ইনভয়েস নম্বর {inv['invoice_no']} আগেও এসেছে "
                    f"(সারি {invoices[seen_blocks[key]]['rows']}) — "
                    "একই বিল দুইবার এন্ট্রি হবে কিনা যাচাই করুন",
                    f"Duplicate invoice: supplier '{inv['supplier']}' "
                    f"invoice/bill no {inv['invoice_no']} already appeared "
                    f"(rows {invoices[seen_blocks[key]]['rows']})",
                    invoice_no=inv["invoice_no"], supplier=inv["supplier"]))
            else:
                seen_blocks[key] = pos
    for invoice_no, names in suppliers_by_invoice_no.items():
        real = {n for n in names if n.strip()}
        if len(real) > 1:
            warnings.append(_issue(
                "conflicting_supplier",
                f"ইনভয়েস নম্বর {invoice_no} একাধিক সাপ্লায়ারের নামে এসেছে "
                f"({', '.join(sorted(real))}) — আলাদা সাপ্লায়ারের একই বিল "
                "নম্বর হতে পারে, তবু যাচাই করুন",
                f"Invoice no {invoice_no} appears under multiple suppliers "
                f"({', '.join(sorted(real))}) — verify this is intended",
                invoice_no=invoice_no))

    grand_total = Decimal("0")
    for inv in invoices:
        label = inv["invoice_no"] or "(বিল নম্বর নেই / no invoice no)"
        rows_label = ",".join(str(r) for r in inv["rows"])

        # --- header -----------------------------------------------------
        if not inv["supplier"]:
            errors.append(_issue(
                "missing_supplier",
                f"সারি {rows_label}: সাপ্লায়ারের নাম নেই",
                f"Rows {rows_label}: supplier name is blank",
                invoice_no=inv["invoice_no"]))
        elif suppliers and _norm_header(inv["supplier"]) not in suppliers:
            warnings.append(_issue(
                "unknown_supplier",
                f"সাপ্লায়ার '{inv['supplier']}' পরিচিত সাপ্লায়ারের তালিকায় "
                "নেই — Troyee-তে ঠিক এই নামে সাপ্লায়ার আছে তো?",
                f"Supplier '{inv['supplier']}' is not in the known-supplier "
                "list — does it exist in Troyee with exactly this name?",
                supplier=inv["supplier"]))
        if not inv["invoice_no"]:
            warnings.append(_issue(
                "missing_invoice_no",
                f"সারি {rows_label}: বিল/ইনভয়েস নম্বর নেই — ডুপ্লিকেট ধরা "
                "কঠিন হবে",
                f"Rows {rows_label}: invoice/bill no is blank — duplicate "
                "detection will be weaker"))
        parsed_date = None
        if not inv["date"]:
            errors.append(_issue(
                "missing_date", f"ইনভয়েস {label}: তারিখ নেই",
                f"Invoice {label}: date is missing",
                invoice_no=inv["invoice_no"]))
        else:
            try:
                parsed_date = parse_date(inv["date"])
                inv["date"] = parsed_date.isoformat()
            except ValueError:
                errors.append(_issue(
                    "bad_date",
                    f"ইনভয়েস {label}: তারিখ ঠিক নয় ({inv['date']!r})",
                    f"Invoice {label}: invalid date {inv['date']!r}",
                    invoice_no=inv["invoice_no"]))
        if parsed_date and parsed_date > date.today():
            warnings.append(_issue(
                "future_date",
                f"ইনভয়েস {label}: তারিখ ভবিষ্যতের ({inv['date']})",
                f"Invoice {label}: date is in the future ({inv['date']})",
                invoice_no=inv["invoice_no"]))
        for field, values in (inv.get("_conflicts") or {}).items():
            kind = "conflicting_date" if field == "date" else "conflicting_header"
            errors.append(_issue(
                kind,
                f"ইনভয়েস {label}: {field}-এর একাধিক মান এসেছে "
                f"({', '.join(sorted(values))}) — এক ইনভয়েসে একটাই মান থাকবে",
                f"Invoice {label}: conflicting {field} values "
                f"({', '.join(sorted(values))})",
                invoice_no=inv["invoice_no"], field=field))
        if (ledgers and inv["payment_ledger"]
                and _norm_header(inv["payment_ledger"]) not in ledgers):
            warnings.append(_issue(
                "unknown_ledger",
                f"ইনভয়েস {label}: পেমেন্ট লেজার '{inv['payment_ledger']}' "
                "পরিচিত লেজারের তালিকায় নেই",
                f"Invoice {label}: payment ledger "
                f"'{inv['payment_ledger']}' is not in the known-ledger list",
                invoice_no=inv["invoice_no"]))
        if (ledgers and inv.get("purchase_ledger")
                and _norm_header(inv["purchase_ledger"]) not in ledgers):
            warnings.append(_issue(
                "unknown_ledger",
                f"ইনভয়েস {label}: Purchase Ledger "
                f"'{inv['purchase_ledger']}' পরিচিত লেজারের তালিকায় নেই",
                f"Invoice {label}: purchase ledger "
                f"'{inv['purchase_ledger']}' is not in the known-ledger "
                "list",
                invoice_no=inv["invoice_no"]))
        if inv.get("due_date"):
            try:
                inv["due_date"] = parse_date(inv["due_date"]).isoformat()
            except ValueError:
                errors.append(_issue(
                    "bad_date",
                    f"ইনভয়েস {label}: Due Date ঠিক নয় "
                    f"({inv['due_date']!r})",
                    f"Invoice {label}: invalid due date "
                    f"{inv['due_date']!r}",
                    invoice_no=inv["invoice_no"], field="due_date"))

        # --- lines --------------------------------------------------------
        line_total = Decimal("0")
        seen_lines: dict[tuple, int] = {}
        for line in inv["lines"]:
            row_no = line["row"]
            if not line["item"]:
                errors.append(_issue(
                    "missing_item",
                    f"সারি {row_no}: আইটেমের নাম নেই",
                    f"Row {row_no}: item name is blank", index=row_no - 1))
            elif items and _norm_header(line["item"]) not in items:
                warnings.append(_issue(
                    "unknown_item",
                    f"সারি {row_no}: আইটেম '{line['item']}' পরিচিত আইটেমের "
                    "তালিকায় নেই — Troyee-তে ঠিক এই নামে আইটেম আছে তো?",
                    f"Row {row_no}: item '{line['item']}' is not in the "
                    "known-item list", index=row_no - 1))
            numbers: dict[str, Decimal | None] = {}
            for field in ("quantity", "rate", "line_amount", "bonus_qty",
                          "total_amt"):
                try:
                    numbers[field] = parse_amount(line.get(field, ""))
                except ValueError:
                    numbers[field] = None
                    errors.append(_issue(
                        "bad_amount",
                        f"সারি {row_no}: {field}-এর অঙ্ক সংখ্যা নয় "
                        f"({line.get(field)!r})",
                        f"Row {row_no}: {field} is not a number "
                        f"({line.get(field)!r})",
                        index=row_no - 1, field=field))
            qty, rate, stated = (numbers["quantity"], numbers["rate"],
                                 numbers["line_amount"])
            if qty is None:
                errors.append(_issue(
                    "missing_quantity",
                    f"সারি {row_no}: পরিমাণ (quantity) নেই",
                    f"Row {row_no}: quantity is missing", index=row_no - 1))
            elif qty <= 0:
                errors.append(_issue(
                    "bad_quantity",
                    f"সারি {row_no}: পরিমাণ 0-এর বেশি হতে হবে ({qty})",
                    f"Row {row_no}: quantity must be > 0 ({qty})",
                    index=row_no - 1))
            if rate is None:
                errors.append(_issue(
                    "missing_rate",
                    f"সারি {row_no}: দর (rate) নেই",
                    f"Row {row_no}: rate is missing", index=row_no - 1))
            elif rate < 0:
                errors.append(_issue(
                    "bad_rate",
                    f"সারি {row_no}: দর ঋণাত্মক হতে পারবে না ({rate})",
                    f"Row {row_no}: rate must be >= 0 ({rate})",
                    index=row_no - 1))
            bonus = numbers.get("bonus_qty")
            if bonus is not None and bonus < 0:
                errors.append(_issue(
                    "bad_bonus_qty",
                    f"সারি {row_no}: Bonus Qty ঋণাত্মক হতে পারবে না ({bonus})",
                    f"Row {row_no}: bonus qty must be >= 0 ({bonus})",
                    index=row_no - 1))
            base = (qty * rate) if qty is not None and rate is not None else None
            stated_gross = numbers.get("total_amt")
            if (base is not None and stated_gross is not None
                    and abs(base - stated_gross) > tol):
                errors.append(_issue(
                    "total_amt_mismatch",
                    f"সারি {row_no}: quantity × rate = {_fmt(base)}, "
                    f"কিন্তু Total Amt = {_fmt(stated_gross)}",
                    f"Row {row_no}: quantity x rate = {_fmt(base)} but "
                    f"Total Amt = {_fmt(stated_gross)}",
                    index=row_no - 1))
            discount = vat = None
            for field in ("discount", "vat"):
                try:
                    value = _parse_money_or_percent(line.get(field, ""), base)
                except ValueError:
                    value = None
                    errors.append(_issue(
                        "bad_amount",
                        f"সারি {row_no}: {field}-এর অঙ্ক সংখ্যা নয় "
                        f"({line.get(field)!r})",
                        f"Row {row_no}: {field} is not a number "
                        f"({line.get(field)!r})",
                        index=row_no - 1, field=field))
                if field == "discount":
                    discount = value
                else:
                    vat = value
                if value is not None and value < 0:
                    errors.append(_issue(
                        "negative_amount",
                        f"সারি {row_no}: {field} ঋণাত্মক হতে পারবে না ({value})",
                        f"Row {row_no}: {field} must not be negative ({value})",
                        index=row_no - 1, field=field))
            expected = None
            if base is not None:
                expected = base - (discount or Decimal("0")) \
                    + (vat or Decimal("0"))
                if stated is not None and abs(expected - stated) > tol:
                    errors.append(_issue(
                        "line_amount_mismatch",
                        f"সারি {row_no}: quantity × rate − discount + VAT = "
                        f"{_fmt(expected)}, কিন্তু line amount = {_fmt(stated)}",
                        f"Row {row_no}: quantity x rate - discount + VAT = "
                        f"{_fmt(expected)} but line amount = {_fmt(stated)}",
                        index=row_no - 1))
            line["computed_amount"] = _fmt(
                expected if expected is not None else stated)
            line["discount_amount"] = _fmt(discount)
            line["vat_amount"] = _fmt(vat)
            line_total += expected if expected is not None \
                else (stated or Decimal("0"))

            line_key = (_norm_header(line["item"]), line["quantity"],
                        line["rate"], line["line_amount"])
            if line["item"] and line_key in seen_lines:
                warnings.append(_issue(
                    "duplicate_line",
                    f"সারি {row_no}: এই লাইনটি সারি {seen_lines[line_key]}-এর "
                    "হুবহু একই — ডুপ্লিকেট কিনা যাচাই করুন",
                    f"Row {row_no}: identical to row "
                    f"{seen_lines[line_key]} in the same invoice — verify",
                    index=row_no - 1))
            else:
                seen_lines[line_key] = row_no

        # --- Add/Less popup entries --------------------------------------
        # Source columns add_ledger/add_amount/less_ledger/less_amount
        # become the Troyee Add/Less popup rows; footer Add/Less are the
        # result. They must agree with other_charges/overall_discount
        # when both are given.
        add_less: dict[str, Decimal | None] = {}
        for field in ("add_amount", "less_amount"):
            try:
                add_less[field] = parse_amount(inv.get(field, ""))
            except ValueError:
                add_less[field] = None
                errors.append(_issue(
                    "bad_amount",
                    f"ইনভয়েস {label}: {field}-এর অঙ্ক সংখ্যা নয় "
                    f"({inv.get(field)!r})",
                    f"Invoice {label}: {field} is not a number "
                    f"({inv.get(field)!r})",
                    invoice_no=inv["invoice_no"], field=field))
            if add_less[field] is not None and add_less[field] < 0:
                errors.append(_issue(
                    "negative_amount",
                    f"ইনভয়েস {label}: {field} ঋণাত্মক হতে পারবে না "
                    f"({add_less[field]}) — চিহ্ন Add/Less দিয়েই বোঝানো হয়",
                    f"Invoice {label}: {field} must not be negative "
                    f"({add_less[field]}); the sign comes from Add vs Less",
                    invoice_no=inv["invoice_no"], field=field))
        entries: list[dict[str, str]] = []
        for sign, ledger_field, amount_field in (
                ("+", "add_ledger", "add_amount"),
                ("-", "less_ledger", "less_amount")):
            amount = add_less[amount_field]
            ledger = str(inv.get(ledger_field, "") or "").strip()
            if amount:
                if not ledger:
                    errors.append(_issue(
                        "missing_add_less_ledger",
                        f"ইনভয়েস {label}: {amount_field} আছে কিন্তু "
                        f"{ledger_field} নেই — Add/Less পপআপে Ledger Name "
                        "লাগবে",
                        f"Invoice {label}: {amount_field} is given but "
                        f"{ledger_field} is blank — the Add/Less popup "
                        "needs a Ledger Name",
                        invoice_no=inv["invoice_no"], field=ledger_field))
                elif ledgers and _norm_header(ledger) not in ledgers:
                    warnings.append(_issue(
                        "unknown_ledger",
                        f"ইনভয়েস {label}: Add/Less লেজার '{ledger}' "
                        "পরিচিত লেজারের তালিকায় নেই — Troyee-তে ঠিক এই "
                        "নামে আছে তো?",
                        f"Invoice {label}: Add/Less ledger '{ledger}' is "
                        "not in the known-ledger list",
                        invoice_no=inv["invoice_no"]))
                entries.append({"ledger": ledger, "sign": sign,
                                "amount": _fmt(amount)})
            elif ledger:
                warnings.append(_issue(
                    "add_less_ledger_without_amount",
                    f"ইনভয়েস {label}: {ledger_field} আছে কিন্তু "
                    f"{amount_field} ফাঁকা/শূন্য — এই এন্ট্রি বাদ যাবে",
                    f"Invoice {label}: {ledger_field} given but "
                    f"{amount_field} is blank/zero — entry will be skipped",
                    invoice_no=inv["invoice_no"], field=amount_field))
        inv["add_less_entries"] = entries
        inv["add_amount_total"] = _fmt(add_less["add_amount"])
        inv["less_amount_total"] = _fmt(add_less["less_amount"])

        # --- invoice total ------------------------------------------------
        extras: dict[str, Decimal] = {}
        for field in ("other_charges", "overall_discount", "invoice_total"):
            try:
                extras[field] = parse_amount(inv.get(field, "")) or Decimal("0")
            except ValueError:
                extras[field] = Decimal("0")
                errors.append(_issue(
                    "bad_amount",
                    f"ইনভয়েস {label}: {field}-এর অঙ্ক সংখ্যা নয় "
                    f"({inv.get(field)!r})",
                    f"Invoice {label}: {field} is not a number "
                    f"({inv.get(field)!r})",
                    invoice_no=inv["invoice_no"], field=field))
        # Add/Less amounts and other_charges/overall_discount describe
        # the same footer Add/Less; both given must agree.
        for amount_field, extra_field in (
                ("add_amount", "other_charges"),
                ("less_amount", "overall_discount")):
            popup_amount = add_less[amount_field]
            if popup_amount is None:
                continue
            if inv.get(extra_field) and abs(
                    popup_amount - extras[extra_field]) > tol:
                errors.append(_issue(
                    "add_less_mismatch",
                    f"ইনভয়েস {label}: {amount_field} = "
                    f"{_fmt(popup_amount)}, কিন্তু {extra_field} = "
                    f"{_fmt(extras[extra_field])} — দুটোই footer-এর একই "
                    "Add/Less, মিলতে হবে",
                    f"Invoice {label}: {amount_field} = "
                    f"{_fmt(popup_amount)} but {extra_field} = "
                    f"{_fmt(extras[extra_field])}; both are the same "
                    "footer Add/Less and must agree",
                    invoice_no=inv["invoice_no"], field=amount_field))
            elif not inv.get(extra_field):
                extras[extra_field] = popup_amount
                inv[extra_field] = _fmt(popup_amount)
        expected_total = line_total + extras["other_charges"] \
            - extras["overall_discount"]
        stated_total = extras["invoice_total"] if inv["invoice_total"] else None
        if stated_total is not None and abs(expected_total - stated_total) > tol:
            errors.append(_issue(
                "invoice_total_mismatch",
                f"ইনভয়েস {label}: লাইনগুলোর যোগফল + অন্যান্য খরচ − ছাড় = "
                f"{_fmt(expected_total)}, কিন্তু invoice total = "
                f"{_fmt(stated_total)} (পার্থক্য "
                f"{_fmt(expected_total - stated_total)})",
                f"Invoice {label}: sum(lines) + other charges - overall "
                f"discount = {_fmt(expected_total)} but invoice total = "
                f"{_fmt(stated_total)}",
                invoice_no=inv["invoice_no"]))
        inv["line_total"] = _fmt(line_total)
        inv["expected_total"] = _fmt(expected_total)
        inv["stated_total"] = _fmt(stated_total)
        grand_total += expected_total
        inv.pop("_conflicts", None)

    return {
        "ok": not errors,
        "entry_type": "purchase",
        "total_records": sum(len(i["lines"]) for i in invoices),
        "total_invoices": len(invoices),
        "errors": errors,
        "warnings": warnings,
        "invoices": invoices,
        "grand_total": _fmt(grand_total),
        "tolerance": str(tol),
    }


def format_purchase_report(report: dict[str, Any]) -> str:
    lines = [
        f"Purchase check / ক্রয় যাচাই: {report['total_invoices']} invoice(s), "
        f"{report['total_records']} line(s), grand total="
        f"{report['grand_total']} (tolerance {report['tolerance']})"
    ]
    for inv in report["invoices"]:
        lines.append(
            f"  invoice {inv['invoice_no'] or '(no bill no)'} | "
            f"{inv['date']} | {inv['supplier']} | "
            f"{len(inv['lines'])} line(s) rows={inv['rows']} | "
            f"expected total={inv['expected_total']}"
            + (f" stated={inv['stated_total']}" if inv["stated_total"] else ""))
        for line in inv["lines"]:
            lines.append(
                f"    row {line['row']}: {line['item']} "
                f"{line['quantity']} {line['unit']} x {line['rate']} "
                f"= {line['computed_amount']}")
    for warning in report["warnings"]:
        lines.append(f"  WARNING: {warning['message']}")
    for error in report["errors"]:
        lines.append(f"  ERROR: {error['message']}")
    lines.append(
        "Purchase validation: OK — হিসাব মিলেছে, এন্ট্রির জন্য প্রস্তুত"
        if report["ok"] else
        f"Purchase validation: FAILED — {len(report['errors'])} error(s). "
        "আগে ভুলগুলো ঠিক করুন, তারপর এন্ট্রি দিন।")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Desktop entry plan (dry-run simulator) + execution
# --------------------------------------------------------------------------
def default_troyee_purchase_config() -> dict[str, Any] | None:
    """Shipped Troyee 2.4 Purchase Invoice config (screenshots+video).

    Loaded from examples/troyee/purchase/ when present (source tree
    or installed bundle); None when the file is unavailable.
    """
    import json as _json

    here = Path(__file__).resolve()
    candidates = [
        here.parent.parent / "examples" / "troyee" / "purchase"
        / "troyee-desktop-purchase.config.json",
        Path.cwd() / "examples" / "troyee" / "purchase"
        / "troyee-desktop-purchase.config.json",
    ]
    for candidate in candidates:
        try:
            if candidate.is_file():
                return _json.loads(
                    candidate.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    return None


def default_purchase_desktop_config() -> dict[str, Any]:
    """Generic desktop-entry base config (engine defaults).

    Module configs (Sales/Voucher) derive from this base and
    override every screen-specific field. The Troyee Purchase
    screen config itself is default_troyee_purchase_config().
    """
    return {
        "_base_config": "Generic engine defaults; module configs "
                        "override screen fields. Calibration on the "
                        "user PC fills window_rect/verification modes.",
        "entry_type": "purchase",
        "mode": "multi_line_invoice",
        "header_fields": list(HEADER_FIELDS),
        "line_fields": list(LINE_FIELDS),
        "footer_fields": [],
        "field_coordinates": {},
        "click_each_field": False,
        "coordinate_mode": "absolute",
        "window_rect": None,
        "first_field_xy": None,
        "first_field_relative_xy": None,
        "next_key": "tab",
        "date_format": None,
        "selection_confirm_key": None,
        "selection_method": None,  # e.g. "type_exact_enter" (Troyee)
        # Wording for plan notes: Purchase patterns are confirmed;
        # Sales reuses them as assumptions and overrides this note.
        "workflow_status_note": "confirmed workflow",
        "exact_match_required": False,
        # How an exact-name dropdown selection is verified before going
        # on: "user_confirm" (pause and ask), "screenshot_ocr" (hook),
        # or None = not calibrated, live entry blocked.
        "exact_match_verification": None,
        "add_line_method": None,  # e.g. "enter_last_column_click_next_row"
        "add_line_key": None,
        "add_line_xy": None,
        "add_line_relative_xy": None,
        "line_row_height_relative": None,
        "save_key": None,
        "save_xy": None,
        "save_relative_xy": None,
        "require_post_save_confirmation": False,
        "post_save_behavior": None,
        # Add/Less popup (Troyee): check at every line end; timing is
        # uncertain (after a line / before footer), so detection must
        # be calibrated: "user_confirm" or "screenshot_region".
        "add_less_popup": {"enabled": False, "check_each_line_end": True,
                           "detection": None, "apply_key": None,
                           "apply_xy": None, "apply_relative_xy": None},
        # Save -> Yes/No confirmation dialog (Troyee, confirmed).
        "save_yes_dialog": {"enabled": False, "yes_key": None,
                            "yes_xy": None, "yes_relative_xy": None},
        # After Save, fresh Add screen unknown: pause before next
        # invoice unless the user confirms auto behaviour.
        "auto_next_invoice": True,
        # Net Amount must be verified against the source total before
        # Save: "user_confirm" / "screenshot_ocr" / None (blocked).
        "net_amount_verification": None,
        "net_amount_tolerance": None,
        "new_record_key": None,
        "new_record_xy": None,
        "new_record_relative_xy": None,
        "screenshot_before": "entry_screenshots/purchase-before-{index}.png",
        "screenshot_after": "entry_screenshots/purchase-after-{index}.png",
        "start_delay_seconds": 10,
        "wait_seconds": 1.0,
        "type_interval": 0.01,
        "stop_on_error": True,
    }


# Field-spec aliases: config field name -> invoice/line dict key.
_VALUE_ALIASES = {
    "party_name": "supplier",
    "disc": "discount",
    "net_total": "line_amount",
    "less": "overall_discount",
    "add": "other_charges",
    "total_amount": "expected_total",
    "net_amount": "expected_total",
}


def _num_or_none(value: Any) -> Decimal | None:
    try:
        return parse_amount(value)
    except (ValueError, TypeError):
        return None


def _specs(fields: Any) -> list[dict[str, Any]]:
    """Normalize header/line/footer field lists to spec dicts.

    Entries may be plain field-name strings (typed, Tab order) or dicts:
    {field, label, action: type|skip|verify|auto|verify_or_type|
     type_if_provided|type_if_nonzero, default_value, default_from,
     format, relative_xy: [x, y], selection_todo, note}.
    """
    specs = []
    for entry in fields or []:
        if isinstance(entry, dict):
            specs.append({"action": "type", **entry})
        else:
            specs.append({"field": str(entry), "action": "type"})
    return specs


def _field_value(source: dict[str, Any], spec: dict[str, Any],
                 invoice: dict[str, Any],
                 config: dict[str, Any]) -> str:
    field = spec["field"]
    key = _VALUE_ALIASES.get(field, field)
    value = str(source.get(key, "") or "").strip()
    if not value and field == "description":
        value = str(source.get("item", "") or "").strip()
    if not value and field == "per":
        value = str(source.get("unit", "") or "").strip()
    if not value and field == "net_total":
        value = str(source.get("computed_amount", "") or "").strip()
    if not value and field == "total_amt":
        try:
            qty = parse_amount(source.get("quantity", ""))
            rate = parse_amount(source.get("rate", ""))
        except ValueError:
            qty = rate = None
        if qty is not None and rate is not None:
            value = _fmt(qty * rate)
    if not value and spec.get("default_from"):
        value = str(invoice.get(str(spec["default_from"]), "") or "").strip()
    if not value and spec.get("default_value") is not None:
        value = str(spec["default_value"]).strip()
    fmt = spec.get("format") or (
        config.get("date_format") if field in ("date", "due_date",
                                                   "cheque_date") else None)
    if value and fmt and field in ("date", "due_date", "cheque_date"):
        parsed = parse_date(value)
        if parsed:
            return parsed.strftime(str(fmt))
    return value


def _invoice_value(invoice: dict[str, Any], field: str,
                   config: dict[str, Any]) -> str:
    return _field_value(invoice, {"field": field}, invoice, config)


def build_purchase_plan(
    invoices: list[dict[str, Any]],
    config: dict[str, Any] | None = None,
    entry_type: str = "purchase",
) -> dict[str, Any]:
    """Exact click/type/key sequence per invoice, for review before live.

    Steps with ``placeholder: True`` depend on calibration still needed
    on the user's PC (window_rect / click coordinates, Add/Less popup
    detection, exact-match + Net Amount verification method). The
    Troyee workflow itself is confirmed (v0.3.1): exact name + Enter
    selection, Enter in last item column, Add/Less popup check at every
    line end, click next empty item cell, Narration, Save -> Yes,
    screenshot verify, pause before the next invoice.
    Relative coordinates (fractions of the Troyee window, estimated from
    the screenshot) become absolute clicks only when ``window_rect``
    [x, y, width, height] is calibrated; until then they are flagged.
    """
    if config:
        config = {**default_purchase_desktop_config(), **config}
    elif entry_type == "purchase":
        # No config supplied: use the shipped Troyee Purchase
        # screen config (calibration still required for live).
        config = default_troyee_purchase_config() or \
            default_purchase_desktop_config()
    else:
        config = default_purchase_desktop_config()
    header_specs = _specs(config.get("header_fields"))
    line_specs = _specs(config.get("line_fields") or config.get("fields"))
    footer_specs = _specs(config.get("footer_fields"))
    coordinates = config.get("field_coordinates") or {}
    next_key = config.get("next_key", "tab")
    window_rect = config.get("window_rect")
    steps: list[dict[str, Any]] = []
    missing: list[str] = []

    def add(invoice_index: int, action: str, **extra: Any) -> None:
        steps.append({"seq": len(steps) + 1, "invoice_index": invoice_index,
                      "action": action, **extra})

    def click_step(invoice_index: int, section: str, field: str = "",
                   xy: Any = None, relative_xy: Any = None,
                   note: str = "") -> None:
        if xy:
            add(invoice_index, "click", field=field, section=section,
                xy=list(xy), note=note)
        elif relative_xy:
            if window_rect:
                wx, wy, ww, wh = (float(v) for v in window_rect)
                add(invoice_index, "click", field=field, section=section,
                    xy=[round(wx + float(relative_xy[0]) * ww),
                        round(wy + float(relative_xy[1]) * wh)],
                    relative_xy=list(relative_xy), note=note)
            else:
                missing.append(
                    "calibration: window_rect (Troyee window position/size "
                    "on your PC) or absolute coordinates — relative "
                    "coordinates in the config are screenshot estimates")
                add(invoice_index, "click", field=field, section=section,
                    xy=None, relative_xy=list(relative_xy),
                    placeholder=True,
                    note=(note + " " if note else "")
                    + "[relative coordinate, calibration required]")
        else:
            missing.append(f"click target for {field or section}")
            add(invoice_index, "click", field=field, section=section,
                xy=None, placeholder=True, note=note)

    def selection_step(invoice_index: int, spec: dict[str, Any],
                       section: str, value: str = "") -> None:
        field = spec["field"]
        method = (spec.get("selection_method")
                  or config.get("selection_method"))
        if method == "type_exact_enter":
            add(invoice_index, "press", key="enter", field=field,
                section=section,
                note=f"select {spec.get('label', field)}: typing "
                     "filters/jumps in the dropdown list (arrow keys "
                     "move if needed); Enter selects the EXACT name "
                     f"({config.get('workflow_status_note', 'confirmed workflow')})")
            if spec.get("exact_match_required",
                        config.get("exact_match_required")):
                verification = config.get("exact_match_verification")
                if not verification:
                    missing.append(
                        "exact_match_verification for "
                        f"{field} (screenshot_ocr or user_confirm — the "
                        "selected name must be verified exactly; never "
                        "guess a similar name)")
                add(invoice_index, "verify_exact_match", field=field,
                    section=section, expected=value,
                    verification=verification,
                    placeholder=not verification,
                    note="verify the selected name matches the source "
                         "EXACTLY; if it cannot be verified or differs, "
                         "STOP this invoice and report — do not pick a "
                         "similar name")
            return
        key = (config.get(f"{field}_selection_key")
               or config.get("selection_confirm_key"))
        if key:
            add(invoice_index, "press", key=key, field=field,
                section=section,
                note=f"confirm {spec.get('label', field)} selection")
        else:
            missing.append(
                f"selection confirmation for {field} (type + Enter? "
                "dropdown/list key? exact-name match? — confirm on the "
                "Troyee screen and set selection_confirm_key)")
            add(invoice_index, "todo", field=field, section=section,
                placeholder=True,
                note=f"TODO: confirm {spec.get('label', field)} selection "
                     "method on Troyee screen")

    def abs_xy(xy: Any, relative_xy: Any) -> list[int] | None:
        if xy:
            return [int(xy[0]), int(xy[1])]
        if relative_xy and window_rect:
            wx, wy, ww, wh = (float(v) for v in window_rect)
            return [round(wx + float(relative_xy[0]) * ww),
                    round(wy + float(relative_xy[1]) * wh)]
        return None

    def field_steps(invoice_index: int, source: dict[str, Any],
                    specs: list[dict[str, Any]], section: str,
                    invoice: dict[str, Any], line_no: int = 0,
                    tab_after_last: bool = False) -> None:
        for position, spec in enumerate(specs):
            field = spec["field"]
            action = str(spec.get("action", "type")).lower()
            # Per-record overrides (e.g. voucher contra amount is
            # auto-filled by Troyee: verify, do not retype).
            overrides = source.get("_field_actions") or {}
            if field in overrides:
                action = str(overrides[field]).lower()
            value = _field_value(source, spec, invoice, config)
            if action == "verify_or_type":
                # e.g. Due Date: Troyee defaults it to the invoice date;
                # only type when the source value differs from default.
                default = _field_value(
                    invoice,
                    {"field": spec.get("default_from", field),
                     "format": spec.get("format")},
                    invoice, config)
                if value and default and value == default:
                    action = "verify"
                elif not value:
                    action = "verify"
                    value = default
                else:
                    action = "type"
            if action == "type_if_provided":
                # Optional screen field (e.g. Customer PO#, Ship Via):
                # leave Troyee's default untouched unless the source
                # actually provides a value (default_value alone does
                # not count as provided).
                provided = str(source.get(
                    _VALUE_ALIASES.get(field, field), "") or "").strip()
                action = "type" if provided else "skip"
            if action == "type_if_nonzero":
                # e.g. Sales VAT: blank/0 stays as Troyee shows it;
                # a real amount is typed.
                amount = _num_or_none(value)
                action = "type" if amount else "verify"
            if action in ("skip", "verify", "auto"):
                add(invoice_index,
                    "verify" if action in ("verify", "auto") else "skip_field",
                    field=field, section=section,
                    # Auto fields (e.g. Troyee Invoice No) get a fresh
                    # value from Troyee; the source value must NOT match.
                    expected="" if action == "auto" else (
                        value or str(spec.get("default_value", "") or "")),
                    note=(source.get("_field_notes") or {}).get(field)
                    or spec.get("note", "")
                    or ("auto-generated by Troyee; do not type"
                        if action == "auto" else "verify only; do not type"))
            else:
                if config.get("click_each_field"):
                    relative = spec.get("relative_xy")
                    if relative and section == "line" and line_no:
                        row_h = config.get("line_row_height_relative")
                        if row_h:
                            relative = [relative[0],
                                        float(relative[1])
                                        + line_no * float(row_h)]
                    click_step(invoice_index, section, field,
                               xy=coordinates.get(field),
                               relative_xy=relative,
                               note=f"focus {spec.get('label', field)}")
                if value:
                    if spec.get("select_all_before_type"):
                        add(invoice_index, "hotkey", key="ctrl+a",
                            field=field, section=section,
                            note="select auto-filled value before "
                                 "overtyping (e.g. Rate)")
                    add(invoice_index, "type", field=field, section=section,
                        value=value,
                        note=spec.get("note", "") if spec.get(
                            "type_note") else "")
                else:
                    add(invoice_index, "skip_blank", field=field,
                        section=section,
                        note="blank in source; leave as-is / Tab past it")
                if value and (spec.get("selection_todo")
                              or spec.get("selection_method")
                              or (config.get("selection_method")
                                  and spec.get("exact_match_required"))):
                    selection_step(invoice_index, spec, section, value)
            # Confirmed keyboard flows (voucher dialog): Enter after
            # marked fields only — date Enter opens the ledger list,
            # amount Enter opens the contra line / Narration.
            enter_after = spec.get("enter_after") or field in (
                source.get("_enter_after_fields") or [])
            if enter_after:
                add(invoice_index, "press", key="enter", field=field,
                    section=section,
                    note=spec.get("enter_after_note", "")
                    or (source.get("_enter_after_notes") or {}).get(
                        field, ""))
            elif not config.get("click_each_field") and not config.get(
                    "press_next_only_marked") and (
                    position < len(specs) - 1 or tab_after_last):
                add(invoice_index, "press", key=next_key, field=field,
                    section=section)

    for index, invoice in enumerate(invoices):
        label = invoice.get("invoice_no") or f"#{index + 1}"
        if config.get("screenshot_before"):
            add(index, "screenshot", section="verify",
                path=str(config["screenshot_before"]).format(index=index + 1),
                note=f"before invoice {label}; verify Add mode + auto "
                     "Invoice No")
        if not config.get("click_each_field"):
            if config.get("first_field_xy") or config.get(
                    "first_field_relative_xy"):
                click_step(
                    index, "header",
                    config.get("first_field_name")
                    or (header_specs[0]["field"] if header_specs else ""),
                    xy=config.get("first_field_xy"),
                    relative_xy=config.get("first_field_relative_xy"),
                    note="focus first header field")
            elif header_specs:
                missing.append("first_field_xy (or click the first header "
                               "field yourself during the countdown)")
                add(index, "manual", placeholder=True,
                    note="CALIBRATION: click/focus the first header field "
                         "(first_field_xy not calibrated)")
        field_steps(index, invoice, header_specs, "header", invoice,
                    tab_after_last=bool(line_specs))

        popup_cfg = config.get("add_less_popup") or {}
        popup_enabled = bool(popup_cfg.get("enabled"))
        invoice_lines = invoice.get("lines", [])
        warn_gt = config.get("warn_if_lines_gt")
        if warn_gt and len(invoice_lines) > int(warn_gt):
            warning = config.get(
                "multi_line_warning",
                f"{len(invoice_lines)} lines: how extra lines open "
                "is unverified — confirm before live entry")
            missing.append(warning)
            add(index, "warn", section="line", placeholder=True,
                note="WARNING: " + warning)
        for line_no, line in enumerate(invoice_lines):
            last_line = line_no == len(invoice_lines) - 1
            if line_no > 0 and not popup_enabled:
                if config.get("add_line_xy") or config.get(
                        "add_line_relative_xy"):
                    click_step(index, "line", "",
                               xy=config.get("add_line_xy"),
                               relative_xy=config.get("add_line_relative_xy"),
                               note="add new grid line (calibrated click)")
                elif config.get("add_line_key"):
                    add(index, "press", section="line",
                        key=config["add_line_key"],
                        note="add new grid line (calibrated key)")
                elif config.get("add_line_method") not in (
                        "enter_last_column_click_next_row",
                        "enter_amount_opens_next_line"):
                    missing.append(
                        "add_line_key or add_line_xy (how a new item line "
                        f"opens on your Troyee {entry_type} screen)")
                    add(index, "todo", section="line", placeholder=True,
                        note="TODO: new grid line method unknown (Tab past "
                             "Bonus Qty? Enter? down arrow?) — confirm on "
                             "Troyee screen")
            field_steps(index, line, line_specs, "line", invoice,
                        line_no=line_no, tab_after_last=False)
            if popup_enabled:
                # Add/Less popup trigger differs by screen (both
                # confirmed by video):
                # - Purchase ("each_line_end"): Enter in the last item
                #   column moves on and a popup can appear (timing
                #   uncertain) — check at EVERY line end; entries are
                #   filled on the last line's check.
                # - Sales ("empty_row_enter_after_last_line"): Enter in
                #   the last column opens a new empty row with the Name
                #   cell focused and NO popup; after the final line,
                #   Enter on that empty Name row opens the Add/Less
                #   popup, Apply then focuses Narration. The popup is
                #   still safety-checked at that point.
                trigger = popup_cfg.get("trigger", "each_line_end")
                add(index, "press", key="enter", section="line_end",
                    field=line_specs[-1]["field"] if line_specs else "",
                    note="Enter in last item column ("
                         f"{config.get('workflow_status_note', 'confirmed workflow')}"
                         + (": new empty row, Name of Item cell focused, "
                            "no popup after a non-final line)"
                            if trigger ==
                            "empty_row_enter_after_last_line"
                            else ": moves on / may open Add/Less popup)"))
                if trigger == "empty_row_enter_after_last_line" \
                        and not last_line:
                    if config.get("screenshot_before"):
                        add(index, "screenshot", section="verify",
                            path=str(config["screenshot_before"]).format(
                                index=index + 1).replace(
                                    "before", f"line{line_no + 2}"),
                            note="verify new empty item row is focused "
                                 "before typing the next line")
                    continue
                if trigger == "empty_row_enter_after_last_line":
                    add(index, "press", key="enter", section="add_less",
                        field=line_specs[0]["field"] if line_specs
                        else "item",
                        note="Enter on the empty Name of Item row after "
                             "the final line — opens Add/Less popup "
                             "(confirmed Sales workflow); Apply then "
                             "focuses Narration")
                detection = popup_cfg.get("detection")
                if not detection:
                    missing.append(
                        "add_less_popup detection calibration "
                        "(screenshot_region or user_confirm — the "
                        "popup must be checked for at its trigger "
                        "point)")
                entries = (invoice.get("add_less_entries") or []
                           ) if last_line else []
                apply_xy = abs_xy(popup_cfg.get("apply_xy"),
                                  popup_cfg.get("apply_relative_xy"))
                if not apply_xy and not popup_cfg.get("apply_key"):
                    missing.append(
                        "calibration: Add/Less popup Apply click "
                        "(apply_xy / apply_relative_xy + window_rect) "
                        "or apply_key")
                entry_cells = []
                for row_no, entry in enumerate(entries):
                    cells = {}
                    for cell in ("ledger", "sign", "amount"):
                        rel = popup_cfg.get(f"{cell}_relative_xy")
                        if rel:
                            row_h = float(popup_cfg.get(
                                "row_height_relative", 0.05))
                            rel = [rel[0], float(rel[1]) + row_no * row_h]
                        cells[cell] = abs_xy(
                            popup_cfg.get(f"{cell}_xy"), rel)
                    entry_cells.append(cells)
                add(index, "popup_check", section="add_less",
                    detection=detection,
                    entries=[dict(e) for e in entries],
                    entry_cells=entry_cells,
                    apply_xy=apply_xy,
                    apply_key=popup_cfg.get("apply_key"),
                    placeholder=not detection or (
                        not apply_xy and not popup_cfg.get("apply_key")),
                    note="check for Add/Less popup (Ledger Name | +/- | "
                         "Amount); if present: "
                         + ("fill add/less entries then Apply"
                            if entries else
                            "no add/less entries — confirm Apply")
                         + "; if absent, continue")
                if not last_line and trigger != \
                        "empty_row_enter_after_last_line":
                    # Focus may go to Narration after the popup; click
                    # the next empty Name of Item cell explicitly.
                    item_spec = line_specs[0] if line_specs else {}
                    relative = item_spec.get("relative_xy")
                    if relative:
                        row_h = config.get("line_row_height_relative")
                        if row_h:
                            relative = [relative[0],
                                        float(relative[1])
                                        + (line_no + 1) * float(row_h)]
                    if config.get("screenshot_before"):
                        add(index, "screenshot", section="verify",
                            path=str(config["screenshot_before"]).format(
                                index=index + 1).replace(
                                    "before", f"line{line_no + 2}"),
                            note="verify focus / next empty item row "
                                 "before typing the next line")
                    click_step(index, "line", item_spec.get("field", "item"),
                               xy=coordinates.get(
                                   item_spec.get("field", "item")),
                               relative_xy=relative,
                               note="click next empty Name of Item cell "
                                    "(focus may be in Narration after "
                                    "Add/Less popup)")

        if footer_specs:
            field_steps(index, invoice, footer_specs, "footer", invoice,
                        tab_after_last=False)

        # Net Amount verification BEFORE Save: abort Save on mismatch.
        net_verification = config.get("net_amount_verification")
        if config.get("require_net_amount_verification") or \
                net_verification or popup_enabled:
            if not net_verification:
                missing.append(
                    "net_amount_verification calibration "
                    "(screenshot_ocr or user_confirm — Net Amount must "
                    "be checked against the source total before Save)")
            tolerance = config.get("net_amount_tolerance")
            add(index, "verify_net_amount", section="footer",
                field="net_amount",
                expected=invoice.get("expected_total", ""),
                tolerance=str(tolerance) if tolerance is not None
                else str(DEFAULT_TOLERANCE),
                verification=net_verification,
                placeholder=not net_verification,
                note="verify Troyee Net Amount equals source invoice "
                     "total within tolerance; ABORT Save on mismatch")

        if config.get("save_xy") or config.get("save_relative_xy"):
            click_step(index, "save", "save", xy=config.get("save_xy"),
                       relative_xy=config.get("save_relative_xy"),
                       note="click Save button")
        elif config.get("save_key") or config.get("submit_key"):
            add(index, "press", section="save",
                key=config.get("save_key") or config.get("submit_key"),
                note="save invoice (calibrated key)")
        else:
            missing.append(f"save_key or save_xy (how the {entry_type} "
                           "invoice is saved on your Troyee screen)")
            add(index, "todo", section="save", placeholder=True,
                note="TODO: save key/click unknown — confirm on Troyee "
                     "screen")
        add(index, "wait", section="save",
            seconds=float(config.get("wait_seconds", 1.0)),
            note="wait for Troyee to save / show any message")
        yes_cfg = config.get("save_yes_dialog") or {}
        if yes_cfg.get("enabled"):
            yes_xy = abs_xy(yes_cfg.get("yes_xy"),
                            yes_cfg.get("yes_relative_xy"))
            if not yes_xy and not yes_cfg.get("yes_key"):
                missing.append(
                    "calibration: Save Yes/No dialog Yes click "
                    "(yes_xy / yes_relative_xy + window_rect) or yes_key")
            add(index, "save_yes", section="save",
                xy=yes_xy, key=yes_cfg.get("yes_key"),
                relative_xy=yes_cfg.get("yes_relative_xy"),
                placeholder=not yes_xy and not yes_cfg.get("yes_key"),
                note="Save confirmation dialog: click/press Yes "
                     "(see save_yes_dialog notes - ASSUMED where "
                     "the Save step was not seen)")
            add(index, "wait", section="save",
                seconds=float(config.get("wait_seconds", 1.0)),
                note="wait after Yes for Troyee to finish saving")
        if config.get("post_save_behavior"):
            add(index, "verify", section="save",
                note=f"post-save: {config['post_save_behavior']}")
        elif config.get("require_post_save_confirmation"):
            missing.append(
                "post-save behaviour (confirmation dialog? fresh Add "
                "screen? error popup handling? — confirm with the first "
                "test invoice and set post_save_behavior)")
            add(index, "todo", section="save", placeholder=True,
                note="TODO: check post-save dialog/screen behaviour")
        if config.get("screenshot_after"):
            add(index, "screenshot", section="verify",
                path=str(config["screenshot_after"]).format(index=index + 1),
                note=f"verify invoice {label} saved; check Net Amount + "
                     "error popup")
        if index < len(invoices) - 1:
            if not config.get("auto_next_invoice", True):
                add(index, "pause_confirm", section="new",
                    note="after-save behaviour unknown (fresh Add screen "
                         "not confirmed): PAUSE — user verifies the "
                         f"saved invoice, opens a fresh {entry_type} "
                         "invoice (Add) screen if needed, then confirms "
                         "before the next invoice")
            elif config.get("new_record_xy") or config.get(
                    "new_record_relative_xy"):
                click_step(index, "new", "",
                           xy=config.get("new_record_xy"),
                           relative_xy=config.get("new_record_relative_xy"),
                           note=f"open next {entry_type} invoice (calibrated "
                                "click)")
            elif config.get("new_record_key"):
                add(index, "hotkey", section="new",
                    key=config["new_record_key"],
                    note=f"open next {entry_type} invoice (calibrated shortcut)")
            else:
                missing.append(
                    f"new_record_key or new_record_xy (how a fresh "
                    f"{entry_type} invoice screen opens after saving)")
                add(index, "todo", section="new", placeholder=True,
                    note="TODO: new-invoice key/click unknown — confirm "
                         "on Troyee screen")

    placeholders = sorted(set(missing))
    return {
        "entry_type": entry_type,
        "invoices": len(invoices),
        "steps": steps,
        "placeholders_missing": placeholders,
        "ready_for_live": not placeholders
        and not any(s.get("placeholder") for s in steps),
    }


def format_purchase_plan(plan: dict[str, Any],
                         invoices: list[dict[str, Any]] | None = None) -> str:
    lines = [
        f"{str(plan.get('entry_type', 'purchase')).capitalize()} "
        "desktop entry plan / এন্ট্রি পরিকল্পনা: "
        f"{plan['invoices']} invoice(s), {len(plan['steps'])} step(s)",
        "এটি dry-run simulator — কিছুই টাইপ করা হয়নি। "
        "Live entry-র আগে প্রতিটি ধাপ মিলিয়ে দেখুন।",
    ]
    current = None
    for step in plan["steps"]:
        if step["invoice_index"] != current:
            current = step["invoice_index"]
            label = ""
            if invoices and current < len(invoices):
                inv = invoices[current]
                label = (f" — {inv.get('supplier') or inv.get('customer', '')} / "
                         f"{inv.get('invoice_no', '')} / "
                         f"total {inv.get('expected_total', '')}")
            lines.append(f"Invoice {current + 1}{label}:")
        action = step["action"]
        if action == "type":
            detail = f"type [{step['field']}] = {step['value']!r}"
        elif action == "click":
            where = step.get("xy") or (
                f"relative{step.get('relative_xy')}"
                if step.get("relative_xy") else "???")
            detail = (f"click {where} "
                      f"({step.get('field') or step.get('section', '')})")
            if step.get("note"):
                detail += f"  # {step['note']}"
        elif action in ("press", "hotkey"):
            detail = f"{action} {step.get('key') or '???'}"
            if step.get("note"):
                detail += f"  # {step['note']}"
        elif action == "verify":
            detail = f"verify [{step.get('field', '')}]"
            if step.get("expected"):
                detail += f" = {step['expected']!r}"
            if step.get("note"):
                detail += f"  # {step['note']}"
        elif action == "skip_field":
            detail = f"skip [{step.get('field', '')}]"
            if step.get("note"):
                detail += f"  # {step['note']}"
        elif action == "verify_exact_match":
            detail = (f"verify EXACT match [{step.get('field', '')}] = "
                      f"{step.get('expected', '')!r} "
                      f"({step.get('verification') or 'not calibrated'})"
                      " — stop invoice if unverified/different")
        elif action == "popup_check":
            entries = step.get("entries") or []
            detail = ("check Add/Less popup"
                      + (f"; fill {entries} then Apply" if entries
                         else "; if present, Apply (no add/less entries)")
                      + f"  # {step.get('note', '')}")
        elif action == "verify_net_amount":
            detail = (f"verify Net Amount = {step.get('expected', '')!r} "
                      f"(tolerance {step.get('tolerance', '')}, "
                      f"{step.get('verification') or 'not calibrated'})"
                      " — ABORT Save on mismatch")
        elif action == "save_yes":
            where = step.get("xy") or step.get("key") or (
                f"relative{step.get('relative_xy')}"
                if step.get("relative_xy") else "???")
            detail = f"Save dialog: Yes via {where}  # {step.get('note', '')}"
        elif action == "pause_confirm":
            detail = f"PAUSE for user confirmation  # {step.get('note', '')}"
        elif action == "todo":
            detail = step.get("note", "TODO")
        elif action == "skip_blank":
            detail = f"skip blank [{step['field']}] (leave as-is / Tab past)"
        elif action == "screenshot":
            detail = f"screenshot -> {step['path']}  # {step.get('note', '')}"
        elif action == "wait":
            detail = f"wait {step['seconds']}s  # {step.get('note', '')}"
        else:
            detail = step.get("note", action)
        mark = " [CALIBRATION NEEDED]" if step.get("placeholder") else ""
        lines.append(f"  {step['seq']:>3}. {detail}{mark}")
    if plan["placeholders_missing"]:
        lines.append("\nLive entry-র আগে config-এ বসাতে/নিশ্চিত করতে হবে "
                     "(আপনার Troyee স্ক্রিনে calibration করে):")
        for item in plan["placeholders_missing"]:
            lines.append(f"  - {item}")
    else:
        lines.append("\nConfig সম্পূর্ণ — ১টি ইনভয়েস দিয়ে টেস্ট করে তারপর "
                     "বাকিগুলো চালান।")
    return "\n".join(lines)


def invoice_hash(invoice: dict[str, Any]) -> str:
    """Stable per-invoice hash for checkpointing (header + all lines)."""
    payload = {field: invoice.get(field, "") for field in HEADER_FIELDS}
    payload["lines"] = [
        {field: line.get(field, "") for field in LINE_FIELDS}
        for line in invoice.get("lines", [])
    ]
    payload["expected_total"] = invoice.get("expected_total", "")
    return record_hash(payload)  # type: ignore[arg-type]


def _confirm(confirm_fn: Any, prompt: str) -> bool:
    answer = confirm_fn(prompt) if confirm_fn else input(prompt)
    return str(answer).strip().lower() in ("y", "yes", "হ্যাঁ")


class EmergencyStop(EntryError):
    """Raised when the user hits emergency stop during entry."""


def _execute_steps(steps: list[dict[str, Any]], gui: Any,
                   type_interval: float = 0.01,
                   confirm_fn: Any = None,
                   stop_fn: Any = None) -> None:
    for step in steps:
        if stop_fn is not None and stop_fn():
            raise EmergencyStop(
                "Emergency stop pressed / জরুরি স্টপ চাপা হয়েছে — "
                "entry halted before the next step. Check Troyee "
                "before resuming; checkpoint prevents duplicates.")
        action = step["action"]
        if action == "click":
            if not step.get("xy"):
                raise EntryError(
                    "Entry plan has an uncalibrated click (relative "
                    "coordinate without window_rect); calibrate the "
                    "desktop config on your Troyee screen first.")
            gui.click(int(step["xy"][0]), int(step["xy"][1]))
        elif action == "type":
            gui.write(step["value"], interval=type_interval)
        elif action == "press":
            if not step.get("key"):
                raise EntryError(
                    "Entry plan has an uncalibrated key; fill the "
                    "desktop config from your Troyee screenshot first.")
            gui.press(step["key"])
        elif action == "hotkey":
            if not step.get("key"):
                raise EntryError(
                    "Entry plan has an uncalibrated shortcut; fill "
                    "the desktop config from your Troyee screenshot first.")
            gui.hotkey(*str(step["key"]).split("+"))
        elif action == "wait":
            time.sleep(float(step.get("seconds", 0)))
        elif action == "screenshot":
            try:
                path = Path(step["path"])
                path.parent.mkdir(parents=True, exist_ok=True)
                gui.screenshot(str(path))
            except Exception:
                pass  # verification screenshot must never break entry
        elif action == "verify_exact_match":
            expected = step.get("expected", "")
            checker = getattr(gui, "verify_exact_match", None)
            if callable(checker):
                ok = bool(checker(step.get("field", ""), expected))
            elif step.get("verification") == "user_confirm":
                ok = _confirm(
                    confirm_fn,
                    f"[{step.get('field', '')}] Troyee-তে ঠিক "
                    f"{expected!r} সিলেক্ট হয়েছে তো? (y/n) ")
            else:
                raise EntryError(
                    "Exact-name selection cannot be verified "
                    f"({step.get('field', '')}={expected!r}); calibrate "
                    "exact_match_verification (screenshot_ocr or "
                    "user_confirm). Stopping instead of guessing a "
                    "similar name.")
            if not ok:
                raise EntryError(
                    "Exact-match verification failed for "
                    f"{step.get('field', '')}={expected!r}; invoice "
                    "stopped, nothing saved. Check the name in Troyee "
                    "master data and the source file.")
        elif action == "popup_check":
            detector = getattr(gui, "detect_add_less_popup", None)
            if callable(detector):
                present = bool(detector())
            elif step.get("detection") == "user_confirm":
                present = _confirm(
                    confirm_fn,
                    "Add/Less পপআপ দেখা যাচ্ছে কি? (y/n) ")
            else:
                raise EntryError(
                    "Add/Less popup detection is not calibrated; set "
                    "add_less_popup.detection (screenshot_region or "
                    "user_confirm) after calibrating on the Troyee "
                    "screen.")
            if present:
                for entry, cells in zip(step.get("entries") or [],
                                        step.get("entry_cells") or []):
                    for cell, value in (("ledger", entry["ledger"]),
                                        ("sign", entry["sign"]),
                                        ("amount", entry["amount"])):
                        xy = (cells or {}).get(cell)
                        if xy:
                            gui.click(int(xy[0]), int(xy[1]))
                        gui.write(str(value), interval=type_interval)
                        gui.press("tab")
                if step.get("apply_xy"):
                    gui.click(int(step["apply_xy"][0]),
                              int(step["apply_xy"][1]))
                elif step.get("apply_key"):
                    gui.press(step["apply_key"])
                else:
                    raise EntryError(
                        "Add/Less popup is open but Apply click/key is "
                        "not calibrated.")
            elif step.get("entries"):
                raise EntryError(
                    "Source data has Add/Less entries but no Add/Less "
                    "popup was detected; stopping so footer Add/Less "
                    "are not silently lost. Check popup timing/"
                    "detection calibration.")
        elif action == "verify_net_amount":
            checker = getattr(gui, "verify_net_amount", None)
            if callable(checker):
                ok = bool(checker(step.get("expected", ""),
                                  step.get("tolerance", "")))
            elif step.get("verification") == "user_confirm":
                ok = _confirm(
                    confirm_fn,
                    "Troyee Net Amount কি "
                    f"{step.get('expected', '')} (সহনশীলতা "
                    f"{step.get('tolerance', '')})-এর সঙ্গে মিলেছে? "
                    "(y/n) ")
            else:
                raise EntryError(
                    "Net Amount verification is not calibrated; set "
                    "net_amount_verification (screenshot_ocr or "
                    "user_confirm). Save aborted.")
            if not ok:
                raise EntryError(
                    "Net Amount mismatch vs source total "
                    f"{step.get('expected', '')!r}; Save ABORTED. "
                    "Check qty/rate/disc and Add/Less entries.")
        elif action == "save_yes":
            if step.get("xy"):
                gui.click(int(step["xy"][0]), int(step["xy"][1]))
            elif step.get("key"):
                gui.press(step["key"])
            else:
                raise EntryError(
                    "Save Yes/No dialog: Yes click/key not calibrated.")
        elif action == "pause_confirm":
            if not _confirm(
                    confirm_fn,
                    "ইনভয়েস সেভ যাচাই করে নতুন ইনভয়েস (Add) "
                    "স্ক্রিন খুলেছেন তো? পরের ইনভয়েস শুরু করব? (y/n) "):
                raise EntryError(
                    "Paused by user before next invoice "
                    "(auto_next_invoice=false).")
        elif action in ("skip_blank", "manual", "verify", "skip_field",
                        "warn"):
            continue
        elif action == "todo":
            raise EntryError(
                "Entry plan has an unresolved TODO step: "
                + step.get("note", "confirm on Troyee screen"))
        else:
            raise EntryError(f"Unknown plan action: {action}")


def enter_purchase_invoices(
    invoices: list[dict[str, Any]],
    target: str = "dry-run",
    output: str | Path | None = None,
    checkpoint_path: str | Path | None = None,
    report_path: str | Path | None = None,
    config: dict[str, Any] | None = None,
    yes: bool = False,
    gui: Any = None,
    confirm_fn: Any = None,
    stop_fn: Any = None,
) -> dict[str, Any]:
    """Enter whole purchase invoices; checkpoint/report per invoice.

    target dry-run/file: write the sequence plan to ``output``.
    target desktop: execute the plan with pyautogui (``gui`` injectable
    for tests); refuses while placeholders are unfilled.
    """
    target = target.lower()
    config = config or {}
    plan = build_purchase_plan(invoices, config)
    if target == "desktop":
        if not yes:
            raise EntryError(
                "Real desktop purchase entry needs explicit confirmation "
                "(--yes). Review the plan first: "
                "python -m jarvis purchase-plan <file> --config <config>")
        if not plan["ready_for_live"]:
            raise EntryError(
                "Desktop config needs calibration first — still missing: "
                + "; ".join(plan["placeholders_missing"])
                + ". Fill them from your Troyee purchase screen screenshot.")
        if gui is None:
            try:
                import pyautogui as gui  # type: ignore
            except ImportError as exc:
                raise EntryError(
                    "pyautogui is not installed. Run: pip install pyautogui"
                ) from exc
            gui.FAILSAFE = True
            gui.PAUSE = float(config.get("pause_seconds", 0.15))
            delay = float(config.get("start_delay_seconds", 10))
            print(f"Purchase entry starts in {delay:.0f}s. Open Troyee, log "
                  "in yourself, open a fresh Purchase entry screen. Move "
                  "mouse to top-left corner to abort.")
            time.sleep(delay)
    elif target in {"dry-run", "file", "plan"}:
        if output:
            path = Path(output)
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.suffix.lower() == ".json":
                path.write_text(json.dumps(
                    {"plan": plan, "invoices": invoices},
                    ensure_ascii=False, indent=2), encoding="utf-8")
            else:
                path.write_text(format_purchase_plan(plan, invoices),
                                encoding="utf-8")
    else:
        raise EntryError(
            f"Unknown purchase target '{target}'. Use dry-run or desktop.")

    checkpoint = load_checkpoint(checkpoint_path)
    completed = set(checkpoint["completed_hashes"])
    results: list[dict[str, Any]] = []
    steps_by_invoice: dict[int, list[dict[str, Any]]] = {}
    for step in plan["steps"]:
        steps_by_invoice.setdefault(step["invoice_index"], []).append(step)

    for index, invoice in enumerate(invoices):
        digest = invoice_hash(invoice)
        record = {
            "invoice_no": invoice.get("invoice_no", ""),
            "date": invoice.get("date", ""),
            "supplier": invoice.get("supplier", ""),
            "lines": len(invoice.get("lines", [])),
            "expected_total": invoice.get("expected_total", ""),
        }
        if digest in completed:
            results.append({"index": index, "hash": digest, "record": record,
                            "status": "skipped",
                            "message": "invoice already entered (checkpoint)"})
            continue
        try:
            if target == "desktop":
                _execute_steps(steps_by_invoice.get(index, []), gui,
                               type_interval=float(
                                   config.get("type_interval", 0.01)),
                               confirm_fn=confirm_fn,
                               stop_fn=stop_fn)
                message = ("typed into Troyee desktop purchase screen; "
                           "verify saved invoice + stock/ledger effect")
            else:
                message = f"dry-run plan written to {output}"
            completed.add(digest)
            checkpoint["completed_hashes"] = sorted(completed)
            save_checkpoint(checkpoint_path, checkpoint)
            results.append({"index": index, "hash": digest, "record": record,
                            "status": "success", "message": message})
        except Exception as exc:
            results.append({
                "index": index, "hash": digest, "record": record,
                "status": "failed",
                "message": f"{exc} | ইনভয়েসটি আংশিক এন্ট্রি হয়ে থাকতে পারে — "
                           "আবার চালানোর আগে Troyee-তে যাচাই করুন / invoice "
                           "may be partially entered; check Troyee before "
                           "re-running"})
            if config.get("stop_on_error", True):
                break

    checkpoint["results"] = results
    save_checkpoint(checkpoint_path, checkpoint)
    write_report(report_path, results)
    return {
        "total": len(invoices),
        "success": sum(1 for r in results if r["status"] == "success"),
        "failed": sum(1 for r in results if r["status"] == "failed"),
        "skipped": sum(1 for r in results if r["status"] == "skipped"),
        "results": results,
        "plan": plan,
    }
