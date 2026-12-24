"""Sales-invoice model, validation and desktop entry planning.

Troyee Enterprise DESKTOP, Sales entry (v0.4.1). The Troyee Sales
Invoice screen (2.4) has been seen in Add + Edit screenshots and a
video of a full entry up to Narration, and a real Sales Register
(with VAT) export was verified structurally (see
jarvis.troyee_register). No real business data lives here.

Confirmed Sales screen / workflow:
- Header: Invoice No SI#...... auto, Date typed DDMMYYYY (displays
  DD-MM-YYYY), Curr Bal, Party Name (dropdown; typing first letters
  jumps/filters, arrow keys move, Enter selects the exact party),
  Billing + Shipping Address auto-fill the party name, Sales Ledger
  dropdown (Sales A/c selected; Sales Return Account also exists),
  Due Date auto = invoice date ("0 Day"), Branch/Location prefilled,
  Sales Rep. dropdown left "End of List", Customer PO#/PO Date/
  Payment Terms ("End of List")/Ship Via/Price Level skipped,
  Ref. Type dropdown left "End of List", Ref. No. grid unused.
- Grid: Name of Item (partial typing filters list with stock Qty,
  arrow + Enter selects exact item) | Description stays BLANK in
  the Add flow | Qty number only (pcs auto) | Rate(BDT) starts at 0
  and is NOT auto-filled — the source rate must be typed | per |
  Amt.(BDT) auto | Disc. typed as amount | VAT 0 (skip/verify) |
  Net.(BDT) auto | Batch blank | Bonus Qty 0 pcs.
- Enter in the last column opens a new empty row (Name cell
  focused, no popup after a non-final line). After the final line,
  Enter on the empty Name row opens the Add/Less popup (Ledger
  Name | +/- | Amount, Apply — empty Apply when no add/less);
  Apply focuses Narration. The video ends before Save, so
  Save -> Yes/No and any print dialog remain ASSUMED/TODO.
- Footer: Total Qty, Narration, Total Amount(BDT), Less(BDT),
  Add(BDT), Net Amount(BDT); Day Book/Config/Save/Close.

Invoice shape mirrors jarvis.purchase:

- flat rows (Excel/CSV/PDF, incl. Troyee Sales Register exports via
  jarvis.troyee_register) grouped into invoices by invoice no +
  customer; rows of one invoice are expected to be contiguous
- header fields (once per invoice): date, customer,
  billing/shipping address, sales_ledger, due_date, branch,
  location, sales_rep, customer_po, po_date, payment_terms,
  ship_via, price_level, ref_type, ref_no, narration
- line fields (repeat per item): item, description, unit, quantity,
  rate, per, total_amt, discount, vat, line_amount (net total),
  batch, bonus_qty
- invoice-level money: other_charges (footer Add), overall_discount
  (footer Less), invoice_total, plus Add/Less popup entries
  (add_ledger/add_amount, less_ledger/less_amount)

Validation (bilingual messages): quantity > 0, rate >= 0 with a
zero-rate warning (Troyee does not auto-fill Sales Rate),
line_amount ~= quantity*rate - discount + VAT, invoice_total ~=
sum(lines) + other_charges - overall_discount (configurable
tolerance), duplicate invoice (same customer + invoice no in separate
blocks), conflicting header values, blank customer/item, unknown
customer/item/ledger warnings against optional master lists, and an
optional stock check: cumulative quantity sold per item above the
known stock is a WARNING (never an error — stock may have moved since
the stock list was exported).

Desktop entry is planned before it is typed (build_sales_plan, reusing
the purchase plan engine), checkpointing is per invoice, and live
execution refuses to run without --yes or while calibration
placeholders remain (window_rect, Save/Yes/Apply coordinates,
verification modes, post-save/print behaviour).
"""
from __future__ import annotations

import json
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable, Mapping

from .accounting import _issue, _norm_header, canonicalize_record, parse_amount, parse_date
from .entry import EntryError, load_checkpoint, save_checkpoint, write_report
from .normalize import record_hash
from .purchase import (
    _execute_steps,
    _fmt,
    _parse_money_or_percent,
    build_purchase_plan,
    default_purchase_desktop_config,
    format_purchase_plan,
)

HEADER_FIELDS = ["invoice_no", "date", "customer", "billing_address",
                 "shipping_address", "sales_ledger", "due_date",
                 "branch", "location", "sales_rep", "customer_po",
                 "po_date", "payment_terms", "ship_via", "price_level",
                 "warehouse", "payment_type", "payment_ledger",
                 "ref_type", "ref_no", "narration", "add_ledger",
                 "add_amount", "less_ledger", "less_amount"]
LINE_FIELDS = ["item", "description", "unit", "quantity", "rate", "per",
               "total_amt", "discount", "vat", "vat_percent",
               "line_amount", "batch", "bonus_qty"]
DEFAULT_TOLERANCE = Decimal("1.00")

# Extra header spellings beyond accounting.canonicalize_record.
_SALES_ALIASES: dict[str, set[str]] = {
    "invoice_no": {"invoice no", "invoice number", "sales invoice no",
                   "sales no", "bill no", "bill number", "memo no",
                   "voucher no", "challan no"},
    "customer": {"customer", "customer name", "party", "party name",
                 "buyer", "buyer name", "client", "client name"},
    "sales_ledger": {"sales ledger", "sales account", "sales a c",
                     "ledger", "account", "account name"},
    "sales_rep": {"sales rep", "sales representative", "salesman",
                  "sales man", "sales person", "sold by",
                  "sales executive"},
    "billing_address": {"billing address", "bill address",
                        "customer address"},
    "shipping_address": {"shipping address", "ship address",
                         "delivery address"},
    "customer_po": {"customer po", "customer po no", "po no",
                    "purchase order no"},
    "po_date": {"po date", "purchase order date"},
    "payment_terms": {"payment terms", "payment term"},
    "ship_via": {"ship via", "shipped via", "transport mode"},
    "price_level": {"price level", "price list"},
    "due_date": {"due date", "payment due date", "due"},
    "branch": {"branch", "branch name"},
    "location": {"location", "location name"},
    "warehouse": {"warehouse", "godown", "store",
                  "warehouse name", "godown name"},
    "payment_type": {"payment type", "sales type", "sale type", "terms",
                     "cash credit", "cash or credit"},
    "payment_ledger": {"payment ledger", "cash ledger", "bank ledger",
                       "received in", "receipt ledger", "cash bank ledger"},
    "ref_type": {"ref type", "reference type"},
    "ref_no": {"ref no", "reference no", "customer ref no",
               "order no", "sales order no"},
    "description": {"description", "item description", "desc"},
    "unit": {"unit", "uom", "unit name"},
    "per": {"per", "rate per", "price per"},
    "total_amt": {"total amt", "gross amount", "gross total"},
    "discount": {"discount", "line discount", "disc", "discount amount"},
    "vat": {"vat", "tax", "vat amount", "tax amount", "vat tax"},
    "vat_percent": {"vat percent", "vat percentage", "vat rate",
                    "vat pct", "tax percent", "tax percentage",
                    "tax rate", "tax pct"},
    "line_amount": {"line amount", "amount", "line total", "item amount",
                    "net total"},
    "batch": {"batch", "batch no", "lot", "lot no"},
    "bonus_qty": {"bonus qty", "bonus quantity", "bonus", "free qty"},
    "other_charges": {"other charges", "other charge", "transport",
                      "delivery charge", "carrying cost", "labour",
                      "labor", "additional charge", "add", "total add"},
    "overall_discount": {"overall discount", "total discount",
                         "invoice discount", "bill discount", "less",
                         "total less"},
    "invoice_total": {"invoice total", "grand total", "net amount",
                      "total amount", "receivable amount", "bill total",
                      "payable amount"},
    # Add/Less popup entries (assumed Troyee footer Add/Less source).
    "add_ledger": {"add ledger", "add ledger name", "additional ledger",
                   "other charges ledger", "add account"},
    "add_amount": {"add amount", "additional amount"},
    "less_ledger": {"less ledger", "less ledger name", "deduction ledger",
                    "discount ledger", "less account"},
    "less_amount": {"less amount", "deduction amount"},
}
_HEADER_TO_FIELD = {
    alias: field for field, aliases in _SALES_ALIASES.items()
    for alias in aliases
}
for _field in _SALES_ALIASES:
    _HEADER_TO_FIELD[_field.replace("_", " ")] = _field
# Canonical names produced by older mappings / accounting canonicalize.
_LEGACY_RENAME = {"voucher_no": "invoice_no", "party": "customer",
                  "amount": "line_amount", "ledger": "sales_ledger",
                  "salesman": "sales_rep"}


def canonicalize_sales_record(record: dict[str, Any]) -> dict[str, str]:
    """Rename recognised sales headers to canonical fields."""
    # Item Description is a line field; accounting.canonicalize_record
    # would fold Description into narration, so claim it first.
    # "VAT %" / "Tax %" must claim vat_percent before header
    # normalisation strips the % and it reads as a VAT amount.
    def _claim(key: Any) -> Any:
        norm = _norm_header(key)
        if norm in {"description", "desc", "item description"}:
            return "item_description"
        if "%" in str(key) and norm.split(" ")[0] in ("vat", "tax"):
            return "vat_percent"
        return key

    record = {_claim(k): v for k, v in record.items()}
    out: dict[str, str] = {}
    for key, value in canonicalize_record(record).items():
        field = _HEADER_TO_FIELD.get(_norm_header(key), key)
        field = _LEGACY_RENAME.get(field, field)
        # First non-blank wins if two source columns map to one field.
        if field not in out or (not out[field] and value):
            out[field] = value
    return out


def group_sales_invoices(
    records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Group flat rows into invoice dicts (contiguous blocks)."""
    rows = [canonicalize_sales_record(r) for r in records]
    invoices: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    current_key: tuple[str, str] | None = None

    for index, row in enumerate(rows):
        if not any(v.strip() for v in row.values()):
            continue  # skip fully blank rows
        key = (_norm_header(row.get("customer", "")),
               _norm_header(row.get("invoice_no", "")))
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
                current.setdefault("_conflicts", {}).setdefault(
                    field, set()).update({current[field], value})
        line = {field: row.get(field, "").strip() for field in LINE_FIELDS}
        line["row"] = index + 1
        current["lines"].append(line)
        current["rows"].append(index + 1)
    return invoices


def _stock_map(
    known_stock: Mapping[str, Any] | Iterable[tuple[str, Any]] | None,
) -> dict[str, Decimal]:
    stock: dict[str, Decimal] = {}
    if not known_stock:
        return stock
    pairs = known_stock.items() if isinstance(known_stock, Mapping) \
        else known_stock
    for name, qty in pairs:
        try:
            amount = parse_amount(qty)
        except (ValueError, TypeError):
            continue
        if amount is not None and str(name).strip():
            stock[_norm_header(name)] = amount
    return stock


def validate_sales(
    records: list[dict[str, Any]],
    known_customers: Iterable[str] | None = None,
    known_items: Iterable[str] | None = None,
    known_ledgers: Iterable[str] | None = None,
    known_stock: Mapping[str, Any] | Iterable[tuple[str, Any]] | None = None,
    tolerance: Decimal | str | float = DEFAULT_TOLERANCE,
    vat_percent_base: str = "gross",
) -> dict[str, Any]:
    """Validate sales rows invoice-by-invoice. See module docstring.

    VAT may be given as an amount (``VAT``), as a percent string in
    the VAT column (``5%``), or in a separate ``VAT %`` column.
    ``vat_percent_base`` chooses what a percent applies to:
    ``"gross"`` (quantity x rate, the historical behaviour) or
    ``"net"`` (gross minus discount).  When both an amount and a
    percent are given they must agree within tolerance.
    """
    if vat_percent_base not in ("gross", "net", "net_after_discount"):
        raise ValueError(
            "vat_percent_base must be 'gross' or 'net', got "
            f"{vat_percent_base!r}")
    tol = Decimal(str(tolerance))
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    customers = {_norm_header(c) for c in (known_customers or [])
                 if str(c).strip()}
    items = {_norm_header(s) for s in (known_items or []) if str(s).strip()}
    ledgers = {_norm_header(s) for s in (known_ledgers or [])
               if str(s).strip()}
    stock = _stock_map(known_stock)
    sold_so_far: dict[str, Decimal] = {}
    invoices = group_sales_invoices(records)

    if not invoices:
        errors.append(_issue("no_records", "কোনো রেকর্ড পাওয়া যায়নি",
                             "No records found"))

    # Duplicate / conflicting invoice detection across blocks.
    seen_blocks: dict[tuple[str, str], int] = {}
    customers_by_invoice_no: dict[str, set[str]] = {}
    for pos, inv in enumerate(invoices):
        key = (_norm_header(inv["customer"]),
               _norm_header(inv["invoice_no"]))
        if inv["invoice_no"]:
            customers_by_invoice_no.setdefault(
                _norm_header(inv["invoice_no"]), set()).add(inv["customer"])
            if key in seen_blocks:
                errors.append(_issue(
                    "duplicate_invoice",
                    f"ডুপ্লিকেট ইনভয়েস: কাস্টমার '{inv['customer']}'-এর "
                    f"ইনভয়েস নম্বর {inv['invoice_no']} আগেও এসেছে "
                    f"(সারি {invoices[seen_blocks[key]]['rows']}) — "
                    "একই বিক্রি দুইবার এন্ট্রি হবে কিনা যাচাই করুন",
                    f"Duplicate invoice: customer '{inv['customer']}' "
                    f"invoice no {inv['invoice_no']} already appeared "
                    f"(rows {invoices[seen_blocks[key]]['rows']})",
                    invoice_no=inv["invoice_no"], customer=inv["customer"]))
            else:
                seen_blocks[key] = pos
    for invoice_no, names in customers_by_invoice_no.items():
        real = {n for n in names if n.strip()}
        if len(real) > 1:
            warnings.append(_issue(
                "conflicting_customer",
                f"ইনভয়েস নম্বর {invoice_no} একাধিক কাস্টমারের নামে এসেছে "
                f"({', '.join(sorted(real))}) — যাচাই করুন",
                f"Invoice no {invoice_no} appears under multiple "
                f"customers ({', '.join(sorted(real))}) — verify this "
                "is intended",
                invoice_no=invoice_no))

    grand_total = Decimal("0")
    for inv in invoices:
        label = inv["invoice_no"] or "(ইনভয়েস নম্বর নেই / no invoice no)"
        rows_label = ",".join(str(r) for r in inv["rows"])

        # --- header -----------------------------------------------------
        if not inv["customer"]:
            errors.append(_issue(
                "missing_customer",
                f"সারি {rows_label}: কাস্টমারের নাম নেই (নগদ বিক্রি হলে "
                "Cash জাতীয় পার্টির নাম দিন)",
                f"Rows {rows_label}: customer name is blank (use the "
                "cash-sale party name for cash sales)",
                invoice_no=inv["invoice_no"]))
        elif customers and _norm_header(inv["customer"]) not in customers:
            warnings.append(_issue(
                "unknown_customer",
                f"কাস্টমার '{inv['customer']}' পরিচিত কাস্টমারের তালিকায় "
                "নেই — Troyee-তে ঠিক এই নামে কাস্টমার আছে তো?",
                f"Customer '{inv['customer']}' is not in the "
                "known-customer list — does it exist in Troyee with "
                "exactly this name?",
                customer=inv["customer"]))
        if not inv["invoice_no"]:
            warnings.append(_issue(
                "missing_invoice_no",
                f"সারি {rows_label}: ইনভয়েস নম্বর নেই — ডুপ্লিকেট ধরা "
                "কঠিন হবে",
                f"Rows {rows_label}: invoice no is blank — duplicate "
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
            kind = "conflicting_date" if field == "date" \
                else "conflicting_header"
            errors.append(_issue(
                kind,
                f"ইনভয়েস {label}: {field}-এর একাধিক মান এসেছে "
                f"({', '.join(sorted(values))}) — এক ইনভয়েসে একটাই মান থাকবে",
                f"Invoice {label}: conflicting {field} values "
                f"({', '.join(sorted(values))})",
                invoice_no=inv["invoice_no"], field=field))
        for field, bn_label, en_label in (
                ("sales_ledger", "Sales Ledger", "sales ledger"),
                ("payment_ledger", "পেমেন্ট/রিসিভ লেজার",
                 "payment/receipt ledger")):
            if (ledgers and inv.get(field)
                    and _norm_header(inv[field]) not in ledgers):
                warnings.append(_issue(
                    "unknown_ledger",
                    f"ইনভয়েস {label}: {bn_label} '{inv[field]}' পরিচিত "
                    "লেজারের তালিকায় নেই",
                    f"Invoice {label}: {en_label} '{inv[field]}' is not "
                    "in the known-ledger list",
                    invoice_no=inv["invoice_no"], field=field))
        if inv.get("due_date"):
            try:
                due = parse_date(inv["due_date"])
                inv["due_date"] = due.isoformat()
                if parsed_date and due < parsed_date:
                    warnings.append(_issue(
                        "due_before_invoice",
                        f"ইনভয়েস {label}: Due Date ({inv['due_date']}) "
                        f"ইনভয়েসের তারিখের ({inv['date']}) আগের — ঠিক আছে তো?",
                        f"Invoice {label}: due date {inv['due_date']} is "
                        f"before the invoice date {inv['date']}",
                        invoice_no=inv["invoice_no"], field="due_date"))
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
            elif rate == 0:
                # Troyee Sales grid Rate starts at 0 (not auto-filled,
                # confirmed by video) — the source must supply it.
                warnings.append(_issue(
                    "zero_rate",
                    f"সারি {row_no}: দর (rate) 0 — Troyee Sales গ্রিডে "
                    "Rate নিজে থেকে বসে না, সোর্স ফাইল থেকে দর দিতে হবে; "
                    "ইচ্ছাকৃত ফ্রি আইটেম কিনা যাচাই করুন",
                    f"Row {row_no}: rate is 0 — Troyee's Sales grid does "
                    "not auto-fill Rate, so the source must supply it; "
                    "verify this is really a free item",
                    index=row_no - 1))
            bonus = numbers.get("bonus_qty")
            if bonus is not None and bonus < 0:
                errors.append(_issue(
                    "bad_bonus_qty",
                    f"সারি {row_no}: Bonus Qty ঋণাত্মক হতে পারবে না ({bonus})",
                    f"Row {row_no}: bonus qty must be >= 0 ({bonus})",
                    index=row_no - 1))
            # Optional stock check (warning only): cumulative quantity
            # sold in this file vs the exported stock figure.
            if stock and line["item"] and qty is not None and qty > 0:
                key = _norm_header(line["item"])
                if key in stock:
                    sold_so_far[key] = sold_so_far.get(
                        key, Decimal("0")) + qty + (bonus or Decimal("0"))
                    if sold_so_far[key] > stock[key]:
                        warnings.append(_issue(
                            "insufficient_stock",
                            f"সারি {row_no}: আইটেম '{line['item']}'-এর মোট "
                            f"বিক্রির পরিমাণ {_fmt(sold_so_far[key])} স্টকের "
                            f"({_fmt(stock[key])}) চেয়ে বেশি — স্টক কম থাকলে "
                            "Troyee এন্ট্রি আটকে দিতে পারে, যাচাই করুন",
                            f"Row {row_no}: cumulative quantity sold of "
                            f"'{line['item']}' ({_fmt(sold_so_far[key])}) "
                            f"exceeds known stock ({_fmt(stock[key])}) — "
                            "Troyee may block the entry; verify stock",
                            index=row_no - 1))
            base = (qty * rate) if qty is not None and rate is not None \
                else None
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
            # VAT percent: separate "VAT %" column, or "5%" in the
            # VAT column itself.  The plan types the computed AMOUNT
            # (Troyee's VAT cell is an amount in the confirmed
            # workflow), so validation resolves percent -> amount.
            vat_percent = None
            if str(line.get("vat", "")).strip().endswith("%"):
                # Percent string: recompute on the chosen base below
                # instead of the gross-base amount parsed above.
                vat = None
            raw_percent = str(line.get("vat_percent", "") or "").strip()
            if not raw_percent and str(line.get("vat", "")).strip() \
                    .endswith("%"):
                raw_percent = str(line["vat"]).strip()
            if raw_percent:
                try:
                    vat_percent = parse_amount(
                        raw_percent.rstrip("%").strip())
                except ValueError:
                    errors.append(_issue(
                        "bad_amount",
                        f"সারি {row_no}: VAT % সংখ্যা নয় "
                        f"({raw_percent!r})",
                        f"Row {row_no}: VAT percent is not a number "
                        f"({raw_percent!r})",
                        index=row_no - 1, field="vat_percent"))
                if vat_percent is not None and vat_percent < 0:
                    errors.append(_issue(
                        "negative_amount",
                        f"সারি {row_no}: VAT % ঋণাত্মক হতে পারবে না "
                        f"({vat_percent})",
                        f"Row {row_no}: VAT percent must not be "
                        f"negative ({vat_percent})",
                        index=row_no - 1, field="vat_percent"))
                    vat_percent = None
                elif vat_percent is not None and vat_percent > 100:
                    warnings.append(_issue(
                        "vat_percent_high",
                        f"সারি {row_no}: VAT {vat_percent}% — ১০০%-এর "
                        "বেশি, ঠিক আছে তো?",
                        f"Row {row_no}: VAT is {vat_percent}% (over "
                        "100%); verify",
                        index=row_no - 1, field="vat_percent"))
            if vat_percent is not None and base is not None:
                vat_base = base if vat_percent_base == "gross" \
                    else base - (discount or Decimal("0"))
                computed_vat = vat_base * vat_percent / Decimal("100")
                if vat is None:
                    vat = computed_vat
                elif abs(vat - computed_vat) > tol:
                    errors.append(_issue(
                        "vat_percent_mismatch",
                        f"সারি {row_no}: VAT অঙ্ক {_fmt(vat)}, কিন্তু "
                        f"VAT {vat_percent}% হিসাবে হয় "
                        f"{_fmt(computed_vat)} — দুটো মিলছে না",
                        f"Row {row_no}: VAT amount is {_fmt(vat)} "
                        f"but VAT {vat_percent}% computes to "
                        f"{_fmt(computed_vat)}; they must agree",
                        index=row_no - 1, field="vat_percent"))
            line["vat_percent"] = _fmt(vat_percent)
            line["vat_percent_base"] = vat_percent_base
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
                extras[field] = parse_amount(inv.get(field, "")) \
                    or Decimal("0")
            except ValueError:
                extras[field] = Decimal("0")
                errors.append(_issue(
                    "bad_amount",
                    f"ইনভয়েস {label}: {field}-এর অঙ্ক সংখ্যা নয় "
                    f"({inv.get(field)!r})",
                    f"Invoice {label}: {field} is not a number "
                    f"({inv.get(field)!r})",
                    invoice_no=inv["invoice_no"], field=field))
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
        stated_total = extras["invoice_total"] if inv["invoice_total"] \
            else None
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
        "entry_type": "sales",
        "total_records": sum(len(i["lines"]) for i in invoices),
        "total_invoices": len(invoices),
        "errors": errors,
        "warnings": warnings,
        "invoices": invoices,
        "grand_total": _fmt(grand_total),
        "tolerance": str(tol),
        "vat_percent_base": vat_percent_base,
    }


def format_sales_report(report: dict[str, Any]) -> str:
    lines = [
        f"Sales check / বিক্রয় যাচাই: {report['total_invoices']} invoice(s), "
        f"{report['total_records']} line(s), grand total="
        f"{report['grand_total']} (tolerance {report['tolerance']})"
    ]
    for inv in report["invoices"]:
        lines.append(
            f"  invoice {inv['invoice_no'] or '(no invoice no)'} | "
            f"{inv['date']} | {inv['customer']} | "
            f"{len(inv['lines'])} line(s) rows={inv['rows']} | "
            f"expected total={inv['expected_total']}"
            + (f" stated={inv['stated_total']}" if inv["stated_total"]
               else ""))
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
        "Sales validation: OK — হিসাব মিলেছে, এন্ট্রির জন্য প্রস্তুত"
        if report["ok"] else
        f"Sales validation: FAILED — {len(report['errors'])} error(s). "
        "আগে ভুলগুলো ঠিক করুন, তারপর এন্ট্রি দিন।")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Desktop entry plan (dry-run simulator) + execution
# --------------------------------------------------------------------------
def default_sales_desktop_config() -> dict[str, Any]:
    """Troyee 2.4 Sales Invoice config from screenshots + video.

    Field order/labels/defaults are confirmed from the Add/Edit
    screenshots and the entry video (see module docstring). Relative
    coordinates are screenshot estimates (fractions of the Sales
    Invoice window) and MUST be calibrated on the user's PC together
    with window_rect and the Save/Yes/Apply click targets; until then
    the plan carries [PLACEHOLDER] steps and live entry refuses.
    Save -> Yes/No and any print dialog are still ASSUMED (the video
    ends before Save).
    """
    config = default_purchase_desktop_config()
    config.update({
        "_about": "Troyee Enterprise 2.4 Desktop - Sales Invoice "
                  "screen config (v0.4.1), filled from Add/Edit "
                  "screenshots + entry video. Relative coordinates "
                  "are screenshot estimates - calibrate window_rect "
                  "and Save/Yes/Apply coords on your PC. Save -> "
                  "Yes/No and print dialog are ASSUMED (video ends "
                  "before Save). See README-SALES.md.",
        "_todo_calibration": [
            "window_rect: Sales Invoice window [x, y, width, height] "
            "on your PC (relative coordinates are estimates)",
            "exact_match_verification: 'user_confirm' first",
            "add_less_popup detection + Apply coords/key (popup opens "
            "on Enter in the empty Name row after the final line)",
            "net_amount_verification: 'user_confirm' first",
            "save click coords; save_yes_dialog Yes coords/key "
            "(ASSUMED Yes/No dialog - confirm at first test)",
            "post_save_behavior incl. any print dialog (unknown - "
            "video ends before Save)",
        ],
        "_remaining_questions": [
            "Print dialog after Save? Fresh Add screen after Save?",
            "Cash-sale party handling (which Party Name for cash)?",
            "VAT ever non-zero? If so, typed as amount or percent?",
        ],
        "screen": "Troyee Enterprise 2.4 - Sales Invoice (Desktop)",
        "entry_type": "sales",
        "mode": "multi_line_invoice",
        "header_fields": [
            {"field": "invoice_no", "label": "Invoice No",
             "action": "auto", "relative_xy": [0.22, 0.07],
             "note": "auto-generated by Troyee (SI#......); verify "
                     "Add mode, do not type"},
            {"field": "date", "label": "Date", "action": "type",
             "format": "%d%m%Y", "select_all_before_type": True,
             "relative_xy": [0.14, 0.11],
             "note": "type DDMMYYYY overwriting selected text "
                     "(confirmed); displays DD-MM-YYYY; Enter opens "
                     "Party dropdown"},
            {"field": "customer", "label": "Party Name",
             "action": "type", "selection_method": "type_exact_enter",
             "exact_match_required": True,
             "relative_xy": [0.26, 0.15],
             "note": "dropdown list; typing first letters "
                     "jumps/filters, arrow keys move, Enter selects "
                     "the EXACT party (confirmed); Billing/Shipping "
                     "auto-fill, Curr Bal shows"},
            {"field": "billing_address", "label": "Billing Address",
             "action": "verify", "default_from": "customer",
             "relative_xy": [0.26, 0.24],
             "note": "auto-fills party name (confirmed); verify "
                     "only unless source address differs"},
            {"field": "shipping_address", "label": "Shipping Address",
             "action": "verify", "default_from": "customer",
             "relative_xy": [0.57, 0.24],
             "note": "auto-fills party name (confirmed); verify only"},
            {"field": "sales_ledger", "label": "Sales Ledger",
             "action": "verify", "default_value": "Sales A/c",
             "relative_xy": [0.26, 0.31],
             "note": "dropdown (Sales A/c / Sales Return Account); "
                     "select Sales A/c + Enter if not already shown "
                     "(confirmed); verify, stop/report if different"},
            {"field": "due_date", "label": "Due Date",
             "action": "verify_or_type", "default_from": "date",
             "format": "%d%m%Y", "relative_xy": [0.16, 0.34],
             "note": "auto = invoice date with '0 Day' (confirmed); "
                     "type only if source due date differs"},
            {"field": "branch", "label": "Branch", "action": "verify",
             "relative_xy": [0.26, 0.38],
             "note": "pre-filled by Troyee; verify only"},
            {"field": "location", "label": "Location",
             "action": "verify", "default_value": "Main Location",
             "relative_xy": [0.26, 0.41],
             "note": "pre-filled (Main Location); verify only"},
            {"field": "sales_rep", "label": "Sales Rep.",
             "action": "type_if_provided",
             "selection_method": "type_exact_enter",
             "exact_match_required": True,
             "default_value": "End of List",
             "relative_xy": [0.26, 0.44],
             "note": "dropdown left 'End of List' (confirmed) "
                     "unless source names a sales rep"},
            {"field": "customer_po", "label": "Customer PO#",
             "action": "type_if_provided",
             "relative_xy": [0.57, 0.34],
             "note": "skipped in confirmed workflow; type only if "
                     "source provides it"},
            {"field": "po_date", "label": "PO Date",
             "action": "type_if_provided", "format": "%d%m%Y",
             "relative_xy": [0.57, 0.37],
             "note": "skipped unless source provides it"},
            {"field": "payment_terms", "label": "Payment Terms",
             "action": "type_if_provided",
             "default_value": "End of List",
             "relative_xy": [0.57, 0.40],
             "note": "left 'End of List' (confirmed) unless source "
                     "provides terms"},
            {"field": "ship_via", "label": "Ship Via",
             "action": "type_if_provided",
             "relative_xy": [0.57, 0.43],
             "note": "skipped unless source provides it"},
            {"field": "price_level", "label": "Price Level",
             "action": "type_if_provided",
             "relative_xy": [0.80, 0.43],
             "note": "skipped unless source provides it"},
            {"field": "ref_type", "label": "Ref. Type",
             "action": "skip", "default_value": "End of List",
             "relative_xy": [0.87, 0.13],
             "note": "dropdown left 'End of List' (confirmed; "
                     "Sales Order/Delivery Order/Sales Challan not "
                     "used); Ref. No. grid left blank"},
        ],
        "line_fields": [
            {"field": "item", "label": "Name of Item",
             "action": "type", "selection_method": "type_exact_enter",
             "exact_match_required": True,
             "relative_xy": [0.14, 0.55],
             "note": "partial typing filters list (Item Name + "
                     "stock Qty), arrow keys move, Enter selects "
                     "the EXACT item (confirmed)"},
            {"field": "description", "label": "Description",
             "action": "skip", "relative_xy": [0.28, 0.55],
             "note": "stays BLANK in the Add flow (confirmed by "
                     "video; Edit mode may show item description)"},
            {"field": "quantity", "label": "Qty", "action": "type",
             "relative_xy": [0.35, 0.55], "type_note": True,
             "note": "type number only; unit suffix (pcs) "
                     "auto-fills (confirmed)"},
            {"field": "rate", "label": "Rate(BDT)", "action": "type",
             "select_all_before_type": True,
             "relative_xy": [0.41, 0.55],
             "note": "starts at 0, NOT auto-filled (confirmed) — "
                     "source rate is required; validation warns "
                     "on rate 0"},
            {"field": "per", "label": "per", "action": "verify",
             "relative_xy": [0.46, 0.55],
             "note": "unit (pcs) from item; verify"},
            {"field": "total_amt", "label": "Amt.(BDT)",
             "action": "verify", "relative_xy": [0.53, 0.55],
             "note": "auto qty x rate; verify only"},
            {"field": "discount", "label": "Disc.", "action": "type",
             "relative_xy": [0.60, 0.55],
             "note": "Disc. typed as amount (confirmed); register "
                     "'Other Add. Accounts' maps here (deduction)"},
            {"field": "vat", "label": "VAT",
             "action": "type_if_nonzero",
             "relative_xy": [0.67, 0.55],
             "note": "0 in confirmed workflow/register sample; "
                     "skip/verify when 0, type amount if source "
                     "VAT is non-zero"},
            {"field": "net_total", "label": "Net.(BDT)",
             "action": "verify", "relative_xy": [0.75, 0.55],
             "note": "auto Amt - Disc + VAT; verify equals source "
                     "line amount"},
            {"field": "batch", "label": "Batch", "action": "skip",
             "relative_xy": [0.82, 0.55],
             "note": "left blank (confirmed workflow)"},
            {"field": "bonus_qty", "label": "Bonus Qty",
             "action": "type", "default_value": "0",
             "relative_xy": [0.92, 0.55],
             "note": "default 0 pcs; type number only if source "
                     "has bonus qty"},
        ],
        "footer_fields": [
            {"field": "narration", "label": "Narration",
             "action": "type", "relative_xy": [0.36, 0.86],
             "note": "focus lands here after Add/Less Apply "
                     "(confirmed); type source narration"},
            {"field": "total_amount", "label": "Total Amount(BDT)",
             "action": "verify", "relative_xy": [0.91, 0.79],
             "note": "auto sum of Net.(BDT); verify before Save"},
            {"field": "less", "label": "Less(BDT)", "action": "verify",
             "relative_xy": [0.91, 0.83],
             "note": "footer Less results from Add/Less popup; "
                     "verify, do not type"},
            {"field": "add", "label": "Add(BDT)", "action": "verify",
             "relative_xy": [0.91, 0.87],
             "note": "footer Add results from Add/Less popup; "
                     "verify, do not type"},
            {"field": "net_amount", "label": "Net Amount(BDT)",
             "action": "verify", "relative_xy": [0.91, 0.91],
             "note": "auto Total - Less + Add; MUST equal source "
                     "invoice total before Save or Save is aborted"},
        ],
        "field_coordinates": {},
        "click_each_field": True,
        "coordinate_mode": "relative",
        "calibration_required": True,
        "window_rect": None,
        "first_field_xy": None,
        "first_field_relative_xy": [0.14, 0.11],
        "next_key": "tab",
        "date_format": "%d%m%Y",
        "selection_confirm_key": "enter",
        "selection_method": "type_exact_enter",
        "workflow_status_note": "confirmed Sales workflow (video); "
                                "Save/print still assumed",
        "exact_match_required": True,
        "exact_match_verification": None,
        "add_line_method": "enter_last_column_new_row",
        "add_line_key": None,
        "add_line_xy": None,
        "add_line_relative_xy": None,
        "line_row_height_relative": 0.04,
        "save_key": None,
        "save_xy": None,
        "save_relative_xy": [0.49, 0.95],
        "require_post_save_confirmation": True,
        "post_save_behavior": None,
        "add_less_popup": {
            "enabled": True,
            "trigger": "empty_row_enter_after_last_line",
            "check_each_line_end": False,
            "detection": None,
            "apply_key": None,
            "apply_xy": None,
            "apply_relative_xy": [0.62, 0.62],
            "ledger_relative_xy": [0.38, 0.52],
            "sign_relative_xy": [0.55, 0.52],
            "amount_relative_xy": [0.66, 0.52],
            "row_height_relative": 0.045,
            "_coords_note": "Popup cell/button relative coords are "
                            "rough estimates - calibrate on the real "
                            "Add/Less popup.",
            "_detection_note": "Set 'user_confirm' for the first "
                               "test, or 'screenshot_region' once "
                               "calibrated. Popup opens on Enter in "
                               "the empty Name row after the final "
                               "line (confirmed); still safety-"
                               "checked there.",
        },
        "save_yes_dialog": {
            "enabled": True,
            "yes_key": None,
            "yes_xy": None,
            "yes_relative_xy": [0.46, 0.55],
            "_coords_note": "ASSUMED Yes/No dialog after Save (video "
                            "ends before Save); Yes coord is an "
                            "estimate - calibrate/confirm at first "
                            "test, incl. any print dialog.",
        },
        "auto_next_invoice": False,
        "require_net_amount_verification": True,
        "net_amount_verification": None,
        "net_amount_tolerance": "1.00",
        "new_record_key": None,
        "new_record_xy": None,
        "new_record_relative_xy": None,
        "screenshot_before": "entry_screenshots/sales-before-{index}.png",
        "screenshot_after": "entry_screenshots/sales-after-{index}.png",
    })
    # Skeleton-era keys from the purchase base that no longer apply.
    config.pop("_PLACEHOLDER", None)
    config.pop("_assumed_patterns_to_verify", None)
    return config


def _plan_sales_invoice(invoice: dict[str, Any],
                        config: dict[str, Any]) -> dict[str, Any]:
    """Copy an invoice with discount/VAT resolved to typed amounts.

    Troyee's Disc./VAT cells take amounts (confirmed workflow), so a
    source percent (``Discount 10%``, ``VAT 5%`` or a ``VAT %``
    column) must be typed as the computed amount — never as the raw
    percent string.  Validated invoices already carry
    ``discount_amount``/``vat_amount``; unvalidated ones are computed
    here from quantity x rate.  Config ``vat_entry_mode="percent"``
    types the percent number instead (only if the user confirms
    Troyee's VAT cell takes a percent); ``vat_percent_base`` mirrors
    validate_sales.
    """
    adapted = dict(invoice)
    lines = []
    for raw_line in invoice.get("lines", []):
        line = dict(raw_line)
        try:
            qty = parse_amount(line.get("quantity", ""))
            rate = parse_amount(line.get("rate", ""))
        except ValueError:
            qty = rate = None
        base = qty * rate if qty is not None and rate is not None \
            else None

        def resolved(field: str, amount_field: str) -> Decimal | None:
            stated = str(line.get(amount_field, "") or "").strip()
            if stated:
                try:
                    return parse_amount(stated)
                except ValueError:
                    return None
            raw = str(line.get(field, "") or "").strip()
            if raw.endswith("%") and base is not None:
                try:
                    pct = parse_amount(raw.rstrip("%").strip())
                except ValueError:
                    return None
                return base * pct / Decimal("100") \
                    if pct is not None else None
            try:
                return parse_amount(raw)
            except ValueError:
                return None

        discount = resolved("discount", "discount_amount")
        if discount is not None:
            line["discount"] = _fmt(discount)
        vat_percent = None
        raw_percent = str(line.get("vat_percent", "") or "").strip()
        if not raw_percent and str(line.get("vat", "")).strip() \
                .endswith("%"):
            raw_percent = str(line["vat"]).strip()
        if raw_percent:
            try:
                vat_percent = parse_amount(
                    raw_percent.rstrip("%").strip())
            except ValueError:
                vat_percent = None
        vat = resolved("vat", "vat_amount")
        if vat is None and vat_percent is not None and base is not None:
            vat_base = base if config.get(
                "vat_percent_base", "gross") == "gross" \
                else base - (discount or Decimal("0"))
            vat = vat_base * vat_percent / Decimal("100")
        line["vat_percent"] = _fmt(vat_percent)
        if config.get("vat_entry_mode") == "percent" \
                and vat_percent is not None:
            line["vat"] = _fmt(vat_percent)
            line["_vat_typed_as"] = "percent"
        elif vat is not None:
            line["vat"] = _fmt(vat)
            line["_vat_typed_as"] = "amount"
        lines.append(line)
    adapted["lines"] = lines
    return adapted


def build_sales_plan(
    invoices: list[dict[str, Any]],
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Exact click/type/key sequence per sales invoice, for review.

    Reuses the purchase plan engine; with the shipped config the
    plan carries calibration [PLACEHOLDER] steps and
    ready_for_live is False until calibrated on the user PC.
    Non-zero VAT is typed as an amount (percent sources are resolved
    first — see :func:`_plan_sales_invoice`); zero/blank VAT stays
    verify-only, matching the confirmed workflow.
    """
    merged = {**default_sales_desktop_config(), **(config or {})}
    merged.setdefault("vat_entry_mode", "amount")
    merged.setdefault("vat_percent_base", "gross")
    adapted = [_plan_sales_invoice(inv, merged) for inv in invoices]
    plan = build_purchase_plan(adapted, merged, entry_type="sales")
    plan["vat_entry_mode"] = merged["vat_entry_mode"]
    # Annotate typed VAT steps so the dry-run plan shows exactly what
    # will be typed and where it came from.
    vat_lines: dict[int, list[dict[str, Any]]] = {}
    for index, invoice in enumerate(adapted):
        vat_lines[index] = [line for line in invoice["lines"]
                            if str(line.get("vat", "")).strip()
                            not in ("", "0", "0.00")]
    counters: dict[int, int] = {}
    for step in plan["steps"]:
        if step["action"] == "type" and step.get("field") == "vat":
            index = step["invoice_index"]
            position = counters.get(index, 0)
            counters[index] = position + 1
            lines = vat_lines.get(index, [])
            line = lines[position] if position < len(lines) else {}
            percent = line.get("vat_percent", "")
            if line.get("_vat_typed_as") == "percent":
                step["note"] = (
                    f"type VAT percent {step['value']} "
                    "(vat_entry_mode=percent; UNVERIFIED that "
                    "Troyee's VAT cell takes a percent — confirm "
                    "at the first supervised test)")
            elif percent:
                step["note"] = (
                    f"type VAT amount {step['value']} (source VAT "
                    f"{percent}% resolved to an amount; Troyee VAT "
                    "cell takes an amount)")
            else:
                step["note"] = (
                    f"type VAT amount {step['value']} from source "
                    "(non-zero VAT; zero/blank would be skipped)")
    return plan


def format_sales_plan(plan: dict[str, Any],
                      invoices: list[dict[str, Any]] | None = None) -> str:
    return format_purchase_plan(plan, invoices)


def sales_invoice_hash(invoice: dict[str, Any]) -> str:
    """Stable per-invoice hash for checkpointing (header + all lines)."""
    payload = {field: invoice.get(field, "") for field in HEADER_FIELDS}
    payload["lines"] = [
        {field: line.get(field, "") for field in LINE_FIELDS}
        for line in invoice.get("lines", [])
    ]
    payload["expected_total"] = invoice.get("expected_total", "")
    return record_hash(payload)  # type: ignore[arg-type]


def enter_sales_invoices(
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
    """Enter whole sales invoices; checkpoint/report per invoice.

    target dry-run/file: write the sequence plan to ``output``.
    target desktop: execute the plan with pyautogui (``gui``
    injectable for tests); refuses while placeholders are unfilled —
    which, until calibrated on the user's PC, is always.
    """
    target = target.lower()
    config = config or {}
    plan = build_sales_plan(invoices, config)
    if target == "desktop":
        if not yes:
            raise EntryError(
                "Real desktop sales entry needs explicit confirmation "
                "(--yes). Review the plan first: "
                "python -m jarvis sales-plan <file> --config <config>")
        if not plan["ready_for_live"]:
            raise EntryError(
                "Desktop sales config needs calibration first — "
                "still missing: "
                + "; ".join(plan["placeholders_missing"])
                + ". Fill them from your Troyee Sales Invoice "
                "screenshot/video and calibration.")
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
            print(f"Sales entry starts in {delay:.0f}s. Open Troyee, log "
                  "in yourself, open a fresh Sales entry screen. Move "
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
                path.write_text(format_sales_plan(plan, invoices),
                                encoding="utf-8")
    else:
        raise EntryError(
            f"Unknown sales target '{target}'. Use dry-run or desktop.")

    checkpoint = load_checkpoint(checkpoint_path)
    completed = set(checkpoint["completed_hashes"])
    results: list[dict[str, Any]] = []
    steps_by_invoice: dict[int, list[dict[str, Any]]] = {}
    for step in plan["steps"]:
        steps_by_invoice.setdefault(step["invoice_index"], []).append(step)

    for index, invoice in enumerate(invoices):
        digest = sales_invoice_hash(invoice)
        record = {
            "invoice_no": invoice.get("invoice_no", ""),
            "date": invoice.get("date", ""),
            "customer": invoice.get("customer", ""),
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
                message = ("typed into Troyee desktop sales screen; "
                           "verify saved invoice + stock decrease + "
                           "customer ledger effect")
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
