"""Payment / Receipt / Journal / Contra voucher model + planning.

Troyee Enterprise DESKTOP, Payment + Receipt Voucher entry (v1.0.0),
filled in from the real Troyee 2.4 voucher dialog screenshots
(Add + Edit, both types) and two already-entered exports (a flat
Payment Voucher List CSV and the "Voucher List" Receipt report .xls;
parsers + re-entry guard in jarvis.troyee_register).

Confirmed screen (small dialog, same for both types):
  Voucher No (PV#....../RV#...... auto) | Date (DD-MM-YYYY display,
  DDMMYYYY typing) | Branch (prefilled)
  grid: Particulars | Debit | Credit — each ledger line carries a
  preset Dr/Cr prefix and a "Curr Bal:" line under it. Payment:
  Dr party/expense first, then Cr Cash. Receipt: Cr party first,
  then Dr Cash. The cash ledger is literally named "Cash"; a bank
  payment/receipt is just a bank ledger line instead.
  footer: Narration + Debit total + Credit total; Day Book/Save/Close.
There are NO payment-mode / cheque / bank fields on the screen:
mode/cheque/bank source metadata is appended to the Narration
(config flag append_metadata_to_narration, default on) when provided
and not already present. Relative coordinates are dialog-layout
estimates; calibration TODOs remain (window_rect, Save/Yes coords,
exact-match + total verification modes) and live entry stays blocked
until calibrated + 1-voucher tested on the user's PC. Assumed (flagged
in the config): ledger partial/exact name + Enter selection, amount
typed then Enter to the next line, Save -> Yes/No (print dialog and
post-save behaviour unknown).

Journal Voucher extends the same module with type "journal".
Add/Edit screenshots (v0.6.1) confirm the same dialog: title
Journal, Voucher No JV#...... auto, Date (DD-MM-YYYY display,
DDMMYYYY typing), Branch prefilled, Particulars | Debit | Credit
grid, first line preset "Dr" with Curr Bal under it, Edit shows Dr
ledger (Debit) then Cr ledger (Credit) with Curr Bal under each,
Narration footer + equal Debit/Credit totals, Day Book/Save/Close.
So the plan enters Dr lines first, then Cr lines (stable reordering
of interleaved source lines, noted in the plan). The 2-line
keyboard flow is now VIDEO-CONFIRMED (v0.6.2) and exactly mirrors
Receipt with Dr first: Accounts -> Transactions -> Journal opens
Add (JV# auto, Date today, Branch prefilled); select-all + type
Date DDMMYYYY, Enter opens the first line Dr ledger dropdown (all
ledgers alphabetical), typing jumps, arrows navigate, Enter
selects, Curr Bal shows, focus moves to the Debit amount cell;
type amount, Enter: Cr line appears with the amount AUTO-FILLED
equal in Credit + footer totals, ledger dropdown opens; select
ledger, Enter, amount selected; Enter -> Narration; type
narration. Video ends with Close (no Save/Yes/Print shown), and
how Dr/Cr is chosen for extra lines and how extra lines open are
still UNVERIFIED — live entry stays blocked without calibration
and for vouchers with more than 2 lines. Validation
keeps source order and each line is ledger + debit XOR credit,
either as explicit Debit/Credit columns or as Amount + a Dr/Cr
indicator column; no cash/bank contra derivation.

Contra Voucher extends the same module with type "contra"
(screen confirmed by screenshots in v1.0.0). Add + filled screenshots confirm the
same dialog: title Contra, Voucher No CV#...... auto, Date
(DD-MM-YYYY display, DDMMYYYY typing), Branch prefilled,
Particulars | Debit | Credit grid, FIRST line preset "Cr" (the
From ledger, Credit amount, Curr Bal with Dr/Cr under it), SECOND
line "Dr" (the To ledger, Debit amount), Narration footer +
equal Debit/Credit totals, Day Book/Save/Close. So the plan
enters Cr (From) lines first, then Dr (To) lines — like Receipt,
NOT Dr-first. The keyboard flow is ASSUMED to mirror the
Receipt/Journal videos (date Enter -> ledger dropdown type-jump +
Enter exact verify -> amount typed on the Cr line -> Dr contra
line amount auto-filled verify-only -> ledger select -> Enter ->
Narration -> totals verify -> Save -> Yes assumed -> pause);
no Contra video yet, and >2-line vouchers stay blocked live.
Relative coordinates are dialog-layout estimates; calibration
TODOs remain. The config also carries future-proofing slots
(bank_ledgers_to_add, narration_patterns, _add_later) so bank
ledger names / a register export / a video can be dropped in
later without restructuring. Contra
semantics: transfers between Cash and Bank ledgers only —
deposit Dr Bank / Cr Cash, withdrawal Dr Cash / Cr Bank,
bank-to-bank Dr Bank2 / Cr Bank1. Source styles: explicit Dr/Cr
lines (or Amount + Dr/Cr), or simple From Ledger / To Ledger /
Amount rows (Dr To, Cr From), with an optional transfer_type hint
(deposit/withdrawal/bank_transfer) that derives the missing side
with "Cash" as the default. Every ledger must be cash/bank type:
a master list with ledger types (known_ledger_types) makes a
non-cash/bank ledger an error; without types, name heuristics
only warn when cash/bank cannot be confirmed. Same ledger on both
sides is an error. Cheque/bank metadata rides in the Narration,
as with payment/receipt.

Voucher shape mirrors jarvis.purchase / jarvis.sales:

- flat rows (Excel/CSV/PDF) grouped into vouchers by voucher type +
  voucher no (rows of one voucher are expected to be contiguous);
  rows without a voucher no are one voucher each
- header fields (once per voucher): voucher_type, voucher_no, date,
  party, cash_bank_ledger, payment_mode, cheque_no, cheque_date,
  bank_name, branch, ref_no, narration, voucher_amount (stated total)
- line fields (repeat per ledger line): ledger, debit, credit,
  amount, dr_cr, from_ledger, to_ledger, transfer_type (contra
  simple rows), line_narration, against_invoice, allocated_amount
- lines are ordered as on screen: Payment Dr lines then Cr lines;
  Receipt Cr lines then Dr lines; Journal/Contra keep source
  order in validation, plan enters Journal Dr lines first and
  Contra Cr (From) lines first (stable reordering, noted).

Two source styles are supported:

1. Explicit debit/credit rows — typed as given. Direction rule:
   Payment = Dr party/expense lines, Cr cash/bank total;
   Receipt = Dr cash/bank, Cr party/income lines.
2. Simple amount + party + mode rows (payment/receipt only) —
   direction is derived from the voucher type. Several simple rows
   sharing a voucher no become several party lines against one
   cash/bank line. Journal rows are always explicit (style 1, or
   Amount + Dr/Cr indicator); there is no derived contra line.
3. Simple contra rows — From Ledger / To Ledger / Amount (Dr To,
   Cr From), or Amount + transfer_type hint + bank ledger with
   Cash as the default other side.

Validation (bilingual messages): date required/valid, amounts > 0,
debit XOR credit per line, total Dr == total Cr per voucher, mode
metadata rules (payment/receipt: cheque mode requires a cheque no for
the narration; bank mode requires a bank ledger line; cash mode warns
if bank/cheque fields are filled), duplicate voucher no + type,
conflicting header values, blank ledger, unknown ledger/party
warnings against optional master lists, allocation (against-invoice)
sum above the voucher amount is a warning, and an optional
party-balance hook (warning only). Journal adds: at least one Dr and
one Cr line, same ledger on both sides warning, and cash/bank ledger
in a journal warning (usually a payment/receipt instead). Contra
adds: at least one Dr and one Cr line, every ledger cash/bank type
(master type = error, heuristic miss = warning), and same ledger
on both sides as an error.

Desktop entry is planned before it is typed (build_voucher_plan,
reusing the purchase plan engine), checkpointing is per voucher, and
live execution refuses to run without --yes or while calibration
placeholders remain.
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
    build_purchase_plan,
    default_purchase_desktop_config,
    format_purchase_plan,
)

HEADER_FIELDS = ["voucher_type", "voucher_no", "date", "party",
                 "cash_bank_ledger", "payment_mode", "cheque_no",
                 "cheque_date", "bank_name", "branch", "ref_no",
                 "narration", "voucher_amount"]
LINE_FIELDS = ["ledger", "party", "debit", "credit", "amount", "dr_cr",
               "from_ledger", "to_ledger", "transfer_type",
               "line_narration", "against_invoice", "allocated_amount"]
DEFAULT_TOLERANCE = Decimal("0.01")
VOUCHER_TYPES = ("payment", "receipt", "journal", "contra")

_TYPE_SYNONYMS = {
    "payment": "payment", "pay": "payment", "pv": "payment",
    "payment voucher": "payment", "paid": "payment",
    "receipt": "receipt", "receive": "receipt", "received": "receipt",
    "rv": "receipt", "receipt voucher": "receipt",
    "collection": "receipt", "money receipt": "receipt",
    "journal": "journal", "jv": "journal",
    "journal voucher": "journal", "journal entry": "journal",
    "contra": "contra", "cv": "contra",
    "contra voucher": "contra", "contra entry": "contra",
}
_TRANSFER_SYNONYMS = {
    "deposit": "deposit", "cash deposit": "deposit",
    "bank deposit": "deposit", "deposited": "deposit",
    "withdrawal": "withdrawal", "cash withdrawal": "withdrawal",
    "withdraw": "withdrawal", "withdrawn": "withdrawal",
    "cash withdraw": "withdrawal",
    "bank transfer": "bank_transfer", "bank to bank": "bank_transfer",
    "bank transfer voucher": "bank_transfer",
    "transfer": "bank_transfer", "fund transfer": "bank_transfer",
}
# Ledger master types that may appear in a contra voucher.
_CASH_BANK_TYPES = {"cash", "bank", "mobile banking", "mobile bank",
                    "mfs", "cash in hand", "bank account",
                    "current account", "savings account"}
_DR_CR_SYNONYMS = {
    "dr": "debit", "debit": "debit", "d": "debit",
    "cr": "credit", "credit": "credit", "c": "credit",
}
_MODE_SYNONYMS = {
    "cash": "cash", "nogod": "cash",
    "bank": "bank", "bank transfer": "bank", "transfer": "bank",
    "online": "bank", "online transfer": "bank", "rtgs": "bank",
    "eft": "bank", "beftn": "bank",
    "cheque": "cheque", "check": "cheque", "cheque payment": "cheque",
    "mobile banking": "mobile_banking", "mobile bank": "mobile_banking",
    "mobile": "mobile_banking", "mfs": "mobile_banking",
}

# Extra header spellings beyond accounting.canonicalize_record.
_VOUCHER_ALIASES: dict[str, set[str]] = {
    "voucher_no": {"voucher no", "voucher number", "vch no",
                   "payment voucher no", "receipt voucher no",
                   "money receipt no", "receipt no", "payment no",
                   "journal voucher no", "journal no",
                   "contra voucher no", "contra no"},
    "voucher_type": {"voucher type", "vch type", "entry type"},
    "party": {"party", "party name", "customer", "customer name",
              "supplier", "supplier name", "vendor", "paid to",
              "received from", "payee", "payer"},
    "cash_bank_ledger": {"cash bank ledger", "cash or bank ledger",
                         "paid from", "received in", "received into",
                         "bank ledger", "cash ledger", "account ledger",
                         "cash bank", "cash bank account", "paid through",
                         "received through"},
    "payment_mode": {"payment mode", "mode", "payment method",
                     "mode of payment", "received by", "paid by",
                     "instrument type", "payment type", "receipt mode",
                     "transaction mode"},
    "cheque_no": {"cheque no", "cheque number", "check no",
                  "check number", "instrument no", "instrument number"},
    "cheque_date": {"cheque date", "check date", "instrument date"},
    "bank_name": {"bank name", "bank", "drawee bank"},
    "branch": {"branch", "branch name"},
    "ref_no": {"ref no", "reference no", "reference", "ref"},
    "narration": {"narration", "voucher narration", "note", "notes",
                  "remarks"},
    "voucher_amount": {"voucher amount", "total amount", "voucher total",
                       "grand total", "net amount", "total"},
    "date": {"date", "voucher date", "transaction date", "entry date"},
    "ledger": {"ledger", "ledger name", "account", "account name",
               "head", "account head", "ledger head",
               "expense ledger", "income ledger", "particulars"},
    "debit": {"debit", "debit amount", "dr", "dr amount"},
    "credit": {"credit", "credit amount", "cr", "cr amount"},
    "amount": {"amount", "taka", "line amount"},
    "dr_cr": {"dr cr", "debit credit", "side", "dr cr indicator",
              "debit credit indicator", "entry side"},
    "from_ledger": {"from ledger", "from account", "from",
                    "source ledger", "source account",
                    "transfer from", "paid from ledger"},
    "to_ledger": {"to ledger", "to account", "to",
                  "destination ledger", "destination account",
                  "transfer to", "deposited to", "deposited in"},
    "transfer_type": {"transfer type", "contra type",
                      "transfer kind", "contra kind"},
    "line_narration": {"line narration", "line particulars",
                       "description", "line description"},
    "against_invoice": {"against invoice", "against bill",
                        "against invoice no", "against bill no",
                        "invoice ref", "bill ref", "against ref",
                        "adjusted invoice", "against"},
    "allocated_amount": {"allocated amount", "allocation amount",
                         "adjusted amount", "allocation",
                         "against amount"},
}
_HEADER_TO_FIELD = {
    alias: field for field, aliases in _VOUCHER_ALIASES.items()
    for alias in aliases
}
for _field in _VOUCHER_ALIASES:
    _HEADER_TO_FIELD[_field.replace("_", " ")] = _field

# Headers accounting.canonicalize_record would claim for another field
# (ref no -> voucher_no, particulars/description -> narration,
# total amount -> amount, bank -> nothing): claim them first.
_PRE_CLAIM = {
    "ref no": "ref_no", "reference no": "ref_no", "reference": "ref_no",
    # Troyee voucher grid/export: Particulars IS the ledger name.
    "particulars": "ledger", "description": "line_narration",
    "transaction date": "date",
    "total amount": "voucher_amount", "voucher amount": "voucher_amount",
    "grand total": "voucher_amount", "net amount": "voucher_amount",
    "bank": "bank_name", "bank name": "bank_name",
    "against": "against_invoice", "against invoice": "against_invoice",
    "against bill": "against_invoice",
    "dr cr": "dr_cr", "debit credit": "dr_cr", "side": "dr_cr",
    "from": "from_ledger", "to": "to_ledger",
    "transfer type": "transfer_type", "contra type": "transfer_type",
    "paid to": "party", "received from": "party",
    "paid from": "cash_bank_ledger", "received in": "cash_bank_ledger",
    "payment type": "payment_mode",
}


def normalize_voucher_type(value: Any) -> str:
    """'Payment Voucher'/'PV' -> 'payment'; unknown -> '' (lowercased)."""
    return _TYPE_SYNONYMS.get(_norm_header(value), "")


def normalize_dr_cr(value: Any) -> str:
    """'Dr'/'Debit' -> 'debit', 'Cr'/'Credit' -> 'credit', else ''."""
    return _DR_CR_SYNONYMS.get(_norm_header(value), "")


def normalize_payment_mode(value: Any) -> str:
    """'Cheque' -> 'cheque', 'Mobile Banking' -> 'mobile_banking'."""
    return _MODE_SYNONYMS.get(_norm_header(value), "")


def normalize_transfer_type(value: Any) -> str:
    """Contra hint: 'Cash Deposit' -> 'deposit', 'Bank to Bank' ->
    'bank_transfer'; unknown -> ''."""
    return _TRANSFER_SYNONYMS.get(_norm_header(value), "")


def canonicalize_voucher_record(record: dict[str, Any]) -> dict[str, str]:
    """Rename recognised voucher headers to canonical fields."""
    claimed = {
        (_PRE_CLAIM.get(_norm_header(k), k)): v for k, v in record.items()
    }
    out: dict[str, str] = {}
    for key, value in canonicalize_record(claimed).items():
        field = _HEADER_TO_FIELD.get(_norm_header(key), key)
        # First non-blank wins if two source columns map to one field.
        if field not in out or (not out[field] and value):
            out[field] = value
    return out


def group_vouchers(
    records: list[dict[str, Any]],
    voucher_type: str | None = None,
) -> list[dict[str, Any]]:
    """Group flat rows into voucher dicts (contiguous blocks).

    A block is consecutive rows with the same voucher type + voucher
    no. Rows without a voucher no are one voucher each (simple
    amount+party rows); explicit Dr/Cr rows therefore need a voucher
    no to stay together.
    """
    default_type = normalize_voucher_type(voucher_type) or ""
    rows = [canonicalize_voucher_record(r) for r in records]
    vouchers: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    current_key: tuple[str, str] | None = None

    for index, row in enumerate(rows):
        if not any(v.strip() for v in row.values()):
            continue  # skip fully blank rows
        row_type = normalize_voucher_type(row.get("voucher_type", "")) \
            or default_type
        voucher_no = row.get("voucher_no", "").strip()
        key = (row_type, _norm_header(voucher_no)) if voucher_no else None
        if current is None or key is None or key != current_key:
            current = {field: "" for field in HEADER_FIELDS}
            current.update({"lines": [], "rows": []})
            vouchers.append(current)
            current_key = key
        assert current is not None
        for field in HEADER_FIELDS:
            if field == "voucher_type":
                value = row_type
            else:
                value = row.get(field, "").strip()
            if value and not current[field]:
                current[field] = value
            elif value and current[field] and value != current[field]:
                current.setdefault("_conflicts", {}).setdefault(
                    field, set()).update({current[field], value})
        line = {field: row.get(field, "").strip() for field in LINE_FIELDS}
        if not line["line_narration"]:
            line["line_narration"] = row.get("narration", "").strip()
        # A row's own party is its line party (simple multi-party
        # vouchers); the header keeps the first party seen.
        line["row"] = index + 1
        current["lines"].append(line)
        current["rows"].append(index + 1)
    return vouchers


def _balance_map(
    known_party_balances: Mapping[str, Any]
    | Iterable[tuple[str, Any]] | None,
) -> dict[str, Decimal]:
    balances: dict[str, Decimal] = {}
    if not known_party_balances:
        return balances
    pairs = known_party_balances.items() \
        if isinstance(known_party_balances, Mapping) \
        else known_party_balances
    for name, amount in pairs:
        try:
            value = parse_amount(amount)
        except (ValueError, TypeError):
            continue
        if value is not None and str(name).strip():
            balances[_norm_header(name)] = value
    return balances


def _is_cash_bank_name(name: str, cash_bank_ledger: str = "") -> bool:
    norm = _norm_header(name)
    if cash_bank_ledger and norm == _norm_header(cash_bank_ledger):
        return True
    return any(word in norm.split() for word in
               ("cash", "bank", "mobile")) or "cash in hand" in norm


def cash_bank_kind(name: str) -> str:
    """Name heuristic: 'cash', 'bank', or '' (cannot confirm).

    Only a heuristic for contra validation when no ledger master
    type is known — a miss warns, it never hard-errors.
    """
    norm = _norm_header(name)
    words = norm.split()
    if "cash" in words:
        return "cash"
    if any(word in words for word in ("bank", "mobile")) \
            or norm.endswith(" account"):
        return "bank"
    return ""


def _ledger_type_map(
    known_ledger_types: Mapping[str, Any]
    | Iterable[tuple[str, Any]] | None,
) -> dict[str, str]:
    """Normalised ledger name -> normalised master type."""
    types: dict[str, str] = {}
    if not known_ledger_types:
        return types
    pairs = known_ledger_types.items() \
        if isinstance(known_ledger_types, Mapping) \
        else known_ledger_types
    for name, ledger_type in pairs:
        if str(name).strip() and str(ledger_type).strip():
            types[_norm_header(name)] = _norm_header(ledger_type)
    return types


def append_metadata_to_narration(narration: str,
                                 metadata: list[str]) -> str:
    """Append mode/cheque/bank/against metadata to the narration.

    The Troyee voucher dialog has no fields for these, so they ride
    in the Narration text. Parts already present (case-insensitive)
    are not repeated.
    """
    text = (narration or "").strip()
    for part in metadata:
        if part and part.lower() not in text.lower():
            text = f"{text} | {part}" if text else part
    return text


def validate_vouchers(
    records: list[dict[str, Any]],
    voucher_type: str | None = None,
    known_ledgers: Iterable[str] | None = None,
    known_parties: Iterable[str] | None = None,
    known_party_balances: Mapping[str, Any]
    | Iterable[tuple[str, Any]] | None = None,
    tolerance: Decimal | str | float = DEFAULT_TOLERANCE,
    known_ledger_types: Mapping[str, Any]
    | Iterable[tuple[str, Any]] | None = None,
) -> dict[str, Any]:
    """Validate payment/receipt/journal/contra voucher rows.

    known_ledger_types maps ledger name -> master type (e.g.
    {"Cash": "cash", "Bank - Sample": "bank", "Office Rent":
    "expense"}); for contra vouchers a ledger whose master type is
    not cash/bank is an error, while a ledger with no known type
    only warns when the name heuristic cannot confirm cash/bank.
    """
    tol = Decimal(str(tolerance))
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    ledger_types = _ledger_type_map(known_ledger_types)
    ledgers = {_norm_header(s) for s in (known_ledgers or [])
               if str(s).strip()} | set(ledger_types)
    parties = {_norm_header(s) for s in (known_parties or [])
               if str(s).strip()}
    balances = _balance_map(known_party_balances)
    default_type = normalize_voucher_type(voucher_type)
    vouchers = group_vouchers(records, voucher_type=voucher_type)

    if not vouchers:
        errors.append(_issue("no_records", "কোনো রেকর্ড পাওয়া যায়নি",
                             "No records found"))

    # Duplicate voucher no + type across separate blocks.
    seen_blocks: dict[tuple[str, str], int] = {}
    for pos, vch in enumerate(vouchers):
        if not vch["voucher_no"]:
            continue
        key = (vch["voucher_type"], _norm_header(vch["voucher_no"]))
        if key in seen_blocks:
            errors.append(_issue(
                "duplicate_voucher",
                f"ডুপ্লিকেট ভাউচার: {vch['voucher_type']} ভাউচার নম্বর "
                f"{vch['voucher_no']} আগেও এসেছে "
                f"(সারি {vouchers[seen_blocks[key]]['rows']}) — একই "
                "ভাউচার দুইবার এন্ট্রি হবে কিনা যাচাই করুন",
                f"Duplicate voucher: {vch['voucher_type']} voucher no "
                f"{vch['voucher_no']} already appeared "
                f"(rows {vouchers[seen_blocks[key]]['rows']})",
                voucher_no=vch["voucher_no"],
                voucher_type=vch["voucher_type"]))
        else:
            seen_blocks[key] = pos

    grand_total = Decimal("0")
    total_debit_all = Decimal("0")
    total_credit_all = Decimal("0")
    seen_simple: dict[tuple, int] = {}

    for vch in vouchers:
        vtype = vch["voucher_type"]
        label = vch["voucher_no"] or "(ভাউচার নম্বর নেই / no voucher no)"
        rows_label = ",".join(str(r) for r in vch["rows"])
        type_bn = "Payment" if vtype == "payment" else \
            "Receipt" if vtype == "receipt" else \
            "Journal" if vtype == "journal" else \
            "Contra" if vtype == "contra" else "Voucher"

        # --- type -------------------------------------------------------
        if not vtype:
            errors.append(_issue(
                "missing_voucher_type",
                f"সারি {rows_label}: ভাউচারের ধরন "
                "(Payment/Receipt/Journal/Contra) বোঝা যাচ্ছে না — "
                "Voucher Type কলাম দিন বা --entry-type "
                "payment/receipt/journal/contra দিয়ে চালান",
                f"Rows {rows_label}: voucher type "
                "(payment/receipt/journal/contra) is unknown — add a "
                "Voucher Type column or run with --entry-type "
                "payment/receipt/journal/contra",
                voucher_no=vch["voucher_no"]))
        elif default_type and vtype != default_type:
            errors.append(_issue(
                "voucher_type_mismatch",
                f"ভাউচার {label}: ধরন {vtype}, কিন্তু {default_type} "
                "এন্ট্রি চালানো হচ্ছে — আলাদা ফাইলে ভাগ করুন",
                f"Voucher {label}: type is {vtype} but this run is "
                f"{default_type} — split into separate files",
                voucher_no=vch["voucher_no"], voucher_type=vtype))

        # --- header conflicts ------------------------------------------
        for field, values in (vch.get("_conflicts") or {}).items():
            # Party may legitimately differ per line in a multi-line
            # voucher: warn, do not block. Narration differing per
            # line is normal (it becomes line narration): ignore.
            if field == "narration":
                continue
            if field == "party":
                warnings.append(_issue(
                    "conflicting_header",
                    f"ভাউচার {label}: {field}-এর একাধিক মান এসেছে "
                    f"({', '.join(sorted(values))}) — লাইন অনুযায়ী "
                    "আলাদা হলে ঠিক আছে, নাহলে যাচাই করুন",
                    f"Voucher {label}: multiple {field} values "
                    f"({', '.join(sorted(values))}) — fine if they "
                    "differ per line, otherwise verify",
                    voucher_no=vch["voucher_no"], field=field))
                continue
            kind = "conflicting_date" if field == "date" \
                else "conflicting_header"
            errors.append(_issue(
                kind,
                f"ভাউচার {label}: {field}-এর একাধিক মান এসেছে "
                f"({', '.join(sorted(values))}) — এক ভাউচারে একটাই "
                "মান থাকবে",
                f"Voucher {label}: conflicting {field} values "
                f"({', '.join(sorted(values))})",
                voucher_no=vch["voucher_no"], field=field))

        # --- date -------------------------------------------------------
        parsed_date = None
        if not vch["date"]:
            errors.append(_issue(
                "missing_date", f"ভাউচার {label}: তারিখ নেই",
                f"Voucher {label}: date is missing",
                voucher_no=vch["voucher_no"]))
        else:
            try:
                parsed_date = parse_date(vch["date"])
                vch["date"] = parsed_date.isoformat() if parsed_date \
                    else vch["date"]
            except ValueError:
                errors.append(_issue(
                    "bad_date",
                    f"ভাউচার {label}: তারিখ ঠিক নয় ({vch['date']!r})",
                    f"Voucher {label}: invalid date {vch['date']!r}",
                    voucher_no=vch["voucher_no"]))
        if parsed_date and parsed_date > date.today():
            warnings.append(_issue(
                "future_date",
                f"ভাউচার {label}: তারিখ ভবিষ্যতের ({vch['date']})",
                f"Voucher {label}: date is in the future ({vch['date']})",
                voucher_no=vch["voucher_no"]))
        if not vch["voucher_no"]:
            warnings.append(_issue(
                "missing_voucher_no",
                f"সারি {rows_label}: ভাউচার নম্বর নেই — ডুপ্লিকেট ধরা "
                "কঠিন হবে (Troyee-তে নম্বর অটো হলে ঠিক আছে)",
                f"Rows {rows_label}: voucher no is blank — duplicate "
                "detection will be weaker (fine if Troyee auto-numbers)",
                voucher_no=""))
        if vch["cheque_date"]:
            try:
                cheque_day = parse_date(vch["cheque_date"])
                vch["cheque_date"] = cheque_day.isoformat() \
                    if cheque_day else vch["cheque_date"]
                if parsed_date and cheque_day and cheque_day > parsed_date:
                    warnings.append(_issue(
                        "postdated_cheque",
                        f"ভাউচার {label}: চেকের তারিখ "
                        f"({vch['cheque_date']}) ভাউচারের তারিখের "
                        f"({vch['date']}) পরের — পোস্ট-ডেটেড চেক তো?",
                        f"Voucher {label}: cheque date "
                        f"{vch['cheque_date']} is after the voucher "
                        f"date {vch['date']} — post-dated cheque?",
                        voucher_no=vch["voucher_no"], field="cheque_date"))
            except ValueError:
                errors.append(_issue(
                    "bad_date",
                    f"ভাউচার {label}: চেকের তারিখ ঠিক নয় "
                    f"({vch['cheque_date']!r})",
                    f"Voucher {label}: invalid cheque date "
                    f"{vch['cheque_date']!r}",
                    voucher_no=vch["voucher_no"], field="cheque_date"))

        # --- payment mode (payment/receipt only; journal has none) -----
        if vtype == "journal" and (vch["payment_mode"]
                                   or vch["cash_bank_ledger"]
                                   or vch["cheque_no"]):
            warnings.append(_issue(
                "journal_mode_fields_ignored",
                f"ভাউচার {label}: Journal ভাউচারে payment mode / "
                "cash-bank contra / cheque ফিল্ড লাগে না — প্রতিটি "
                "লাইনেই ledger + Debit/Credit দিতে হয়; ওই ফিল্ডগুলো "
                "উপেক্ষা করা হচ্ছে",
                f"Voucher {label}: journal vouchers have no payment "
                "mode / cash-bank contra / cheque fields — every line "
                "carries its own ledger + debit/credit; those fields "
                "are ignored",
                voucher_no=vch["voucher_no"], field="payment_mode"))
            vch["payment_mode"] = ""
            vch["cash_bank_ledger"] = ""
        raw_mode = vch["payment_mode"] if vtype != "journal" else ""
        mode = normalize_payment_mode(raw_mode)
        if raw_mode and not mode:
            warnings.append(_issue(
                "unknown_payment_mode",
                f"ভাউচার {label}: payment mode '{raw_mode}' চেনা "
                "যাচ্ছে না (cash/bank/cheque/mobile banking হবে)",
                f"Voucher {label}: payment mode '{raw_mode}' is not "
                "recognised (use cash/bank/cheque/mobile banking)",
                voucher_no=vch["voucher_no"], field="payment_mode"))
        if not mode:
            if vch["cheque_no"]:
                mode = "cheque"
            elif _is_cash_bank_name(vch["cash_bank_ledger"]) and \
                    "bank" in _norm_header(vch["cash_bank_ledger"]):
                mode = "bank"
            elif _norm_header(vch["cash_bank_ledger"]) == "cash":
                mode = "cash"
        vch["payment_mode"] = mode or raw_mode
        if mode == "cheque" and not vch["cheque_no"]:
            errors.append(_issue(
                "missing_cheque_no",
                f"ভাউচার {label}: cheque mode, কিন্তু চেক নম্বর নেই "
                "(স্ক্রিনে আলাদা ফিল্ড নেই — নম্বরটা Narration-এ যাবে)",
                f"Voucher {label}: cheque mode but no cheque number "
                "(no screen field — it goes into the Narration)",
                voucher_no=vch["voucher_no"], field="cheque_no"))
        if mode == "bank" and not vch["cash_bank_ledger"] \
                and vtype != "contra":
            errors.append(_issue(
                "missing_bank_ledger",
                f"ভাউচার {label}: bank mode, কিন্তু কোন ব্যাংক লেজার "
                "থেকে/তে যাবে তা দেওয়া নেই (Cash/Bank Ledger কলাম দিন; "
                "স্ক্রিনে contra লাইনেই ব্যাংক লেজার বসবে)",
                f"Voucher {label}: bank mode but no bank ledger given "
                "(add a Cash/Bank Ledger column; on screen the bank "
                "ledger is the contra line)",
                voucher_no=vch["voucher_no"], field="cash_bank_ledger"))
        if mode == "mobile_banking" and not vch["cash_bank_ledger"] \
                and vtype != "contra":
            warnings.append(_issue(
                "missing_mobile_ledger",
                f"ভাউচার {label}: mobile banking mode, কিন্তু কোন "
                "অ্যাকাউন্ট লেজার ব্যবহার হবে তা দেওয়া নেই",
                f"Voucher {label}: mobile banking mode but no account "
                "ledger given",
                voucher_no=vch["voucher_no"], field="cash_bank_ledger"))
        if mode == "cash" and (vch["cheque_no"] or vch["bank_name"]
                               or vch["cheque_date"]):
            warnings.append(_issue(
                "cash_mode_bank_fields",
                f"ভাউচার {label}: cash mode, অথচ চেক/ব্যাংকের তথ্য "
                "দেওয়া আছে — mode ঠিক আছে তো?",
                f"Voucher {label}: cash mode but cheque/bank fields "
                "are filled — is the mode right?",
                voucher_no=vch["voucher_no"], field="payment_mode"))
        if mode == "cheque" and not vch["bank_name"] \
                and not vch["cash_bank_ledger"] and vtype != "contra":
            warnings.append(_issue(
                "missing_bank_name",
                f"ভাউচার {label}: চেকের ব্যাংকের নাম/লেজার দেওয়া নেই",
                f"Voucher {label}: cheque bank name/ledger is missing",
                voucher_no=vch["voucher_no"], field="bank_name"))

        # --- lines: parse amounts --------------------------------------
        def amount_of(line: dict[str, Any], field: str) -> Decimal | None:
            try:
                return parse_amount(line.get(field, ""))
            except ValueError:
                errors.append(_issue(
                    "bad_amount",
                    f"সারি {line['row']}: {field}-এর অঙ্ক সংখ্যা নয় "
                    f"({line.get(field)!r})",
                    f"Row {line['row']}: {field} is not a number "
                    f"({line.get(field)!r})",
                    voucher_no=vch["voucher_no"], field=field))
                return None

        explicit = vtype == "journal" or any(
            line["debit"] or line["credit"] or line.get("dr_cr")
            for line in vch["lines"])
        vch["style"] = "explicit" if explicit else "simple"
        derived_lines: list[dict[str, Any]] = []
        allocated_total = Decimal("0")

        if explicit:
            for line in vch["lines"]:
                debit = amount_of(line, "debit") or Decimal("0")
                credit = amount_of(line, "credit") or Decimal("0")
                amount = amount_of(line, "amount") \
                    if line.get("amount") else None
                raw_side = line.get("dr_cr", "")
                side = normalize_dr_cr(raw_side)
                if raw_side and not side:
                    errors.append(_issue(
                        "bad_dr_cr",
                        f"সারি {line['row']}: Dr/Cr চিহ্ন '{raw_side}' "
                        "বোঝা যাচ্ছে না — Dr/Debit বা Cr/Credit লিখুন",
                        f"Row {line['row']}: Dr/Cr indicator "
                        f"'{raw_side}' is not recognised — use "
                        "Dr/Debit or Cr/Credit",
                        voucher_no=vch["voucher_no"], field="dr_cr"))
                if amount is not None and amount <= 0:
                    errors.append(_issue(
                        "zero_amount",
                        f"সারি {line['row']}: amount শূন্য/ঋণাত্মক "
                        f"({amount}) হতে পারবে না",
                        f"Row {line['row']}: amount must be greater "
                        f"than 0 (got {amount})",
                        voucher_no=vch["voucher_no"], field="amount"))
                elif amount is not None and side:
                    # Amount + Dr/Cr indicator style (journal).
                    if side == "debit" and not debit and not credit:
                        debit = amount
                    elif side == "credit" and not debit and not credit:
                        credit = amount
                    elif (debit if side == "debit" else credit) != amount:
                        errors.append(_issue(
                            "amount_dr_cr_mismatch",
                            f"সারি {line['row']}: Amount {_fmt(amount)} "
                            f"ও Dr/Cr '{raw_side}'-এর সঙ্গে "
                            f"Debit {_fmt(debit)} / Credit "
                            f"{_fmt(credit)} মিলছে না",
                            f"Row {line['row']}: amount {_fmt(amount)} "
                            f"with Dr/Cr '{raw_side}' disagrees with "
                            f"debit {_fmt(debit)} / credit "
                            f"{_fmt(credit)}",
                            voucher_no=vch["voucher_no"], field="dr_cr"))
                elif amount is not None and not debit and not credit:
                    errors.append(_issue(
                        "missing_dr_cr",
                        f"সারি {line['row']}: Amount আছে, কিন্তু Dr না "
                        "Cr তা দেওয়া নেই — Dr/Cr কলাম দিন, অথবা "
                        "Debit/Credit কলামে অঙ্ক বসান",
                        f"Row {line['row']}: amount given but no Dr/Cr "
                        "indicator — add a Dr/Cr column or put the "
                        "amount under Debit/Credit",
                        voucher_no=vch["voucher_no"], field="dr_cr"))
                elif amount is not None and \
                        amount != debit + credit:
                    errors.append(_issue(
                        "amount_mismatch",
                        f"সারি {line['row']}: Amount {_fmt(amount)} "
                        f"Debit+Credit {_fmt(debit + credit)}-এর সমান নয়",
                        f"Row {line['row']}: amount {_fmt(amount)} != "
                        f"debit+credit {_fmt(debit + credit)}",
                        voucher_no=vch["voucher_no"], field="amount"))
                if side and ((side == "debit" and credit > 0)
                             or (side == "credit" and debit > 0)):
                    errors.append(_issue(
                        "dr_cr_mismatch",
                        f"সারি {line['row']}: Dr/Cr '{raw_side}', অথচ "
                        "অঙ্ক উল্টো দিকে বসেছে — দিক যাচাই করুন",
                        f"Row {line['row']}: Dr/Cr is '{raw_side}' but "
                        "the amount sits on the opposite side",
                        voucher_no=vch["voucher_no"], field="dr_cr"))
                line["dr_cr"] = ("Dr" if debit > 0 else
                                 "Cr" if credit > 0 else
                                 "Dr" if side == "debit" else
                                 "Cr" if side == "credit" else "")
                ledger = line["ledger"] or line["party"]
                line["ledger"] = ledger
                if not ledger:
                    errors.append(_issue(
                        "missing_ledger",
                        f"সারি {line['row']}: লেজারের নাম নেই",
                        f"Row {line['row']}: ledger name is blank",
                        voucher_no=vch["voucher_no"]))
                if debit < 0 or credit < 0:
                    errors.append(_issue(
                        "negative_amount",
                        f"সারি {line['row']}: Debit/Credit ঋণাত্মক হতে "
                        "পারবে না",
                        f"Row {line['row']}: debit/credit must not be "
                        "negative",
                        voucher_no=vch["voucher_no"]))
                if debit > 0 and credit > 0:
                    errors.append(_issue(
                        "both_debit_credit",
                        f"সারি {line['row']}: একই লাইনে Debit ও Credit "
                        "দুটোই আছে — এক লাইনে শুধু একদিকে অঙ্ক থাকবে",
                        f"Row {line['row']}: both debit and credit on "
                        "one line — a line carries only one side",
                        voucher_no=vch["voucher_no"]))
                elif debit == 0 and credit == 0:
                    errors.append(_issue(
                        "missing_amount",
                        f"সারি {line['row']}: Debit/Credit কোনোটিতেই "
                        "অঙ্ক নেই"
                        + (f" — {type_bn} লাইনে Debit/Credit অথবা "
                           "Amount + Dr/Cr দিতে হবে"
                           if vtype in ("journal", "contra") else
                           " (amount কলাম থাকলে simple স্টাইলে "
                           "সব লাইনই amount দিয়ে দিন)"),
                        f"Row {line['row']}: neither debit nor credit "
                        "has an amount"
                        + (f" — a {vtype} line needs Debit/Credit or "
                           "Amount + Dr/Cr"
                           if vtype in ("journal", "contra") else ""),
                        voucher_no=vch["voucher_no"]))
                line["debit"] = _fmt(debit) if debit else ""
                line["credit"] = _fmt(credit) if credit else ""
                derived_lines.append(line)
            # Direction check: cash/bank must sit on the contra side.
            contra_side = "credit" if vtype == "payment" else "debit"
            party_side = "debit" if vtype == "payment" else "credit"
            if vtype in ("payment", "receipt") and derived_lines:
                contra = [l for l in derived_lines if l[contra_side]
                          and _is_cash_bank_name(
                              l["ledger"], vch["cash_bank_ledger"])]
                if not contra:
                    warnings.append(_issue(
                        "no_cash_bank_contra",
                        f"ভাউচার {label}: {type_bn}-এ cash/bank লেজার "
                        f"{'Credit' if vtype == 'payment' else 'Debit'} "
                        "দিকে পাওয়া যাচ্ছে না — দিক ঠিক আছে তো? "
                        "(Payment: Dr party/expense, Cr cash/bank; "
                        "Receipt: Dr cash/bank, Cr party/income)",
                        f"Voucher {label}: no cash/bank ledger on the "
                        f"{contra_side} side of this {vtype} — check "
                        "the direction (payment: Dr party/expense, "
                        "Cr cash/bank; receipt: Dr cash/bank, "
                        "Cr party/income)",
                        voucher_no=vch["voucher_no"]))
                elif not vch["cash_bank_ledger"]:
                    vch["cash_bank_ledger"] = contra[0]["ledger"]
                if not vch["party"]:
                    party_lines = [l for l in derived_lines
                                   if l[party_side] and not
                                   _is_cash_bank_name(
                                       l["ledger"],
                                       vch["cash_bank_ledger"])]
                    if party_lines:
                        vch["party"] = party_lines[0]["ledger"]
        elif vtype == "contra":
            # Simple contra style: From Ledger / To Ledger / Amount
            # rows derive Dr To + Cr From. A transfer_type hint
            # (deposit/withdrawal/bank_transfer) derives the missing
            # side with "Cash" as the default other side.
            for line in vch["lines"]:
                amount = amount_of(line, "amount")
                if amount is None:
                    errors.append(_issue(
                        "missing_amount",
                        f"সারি {line['row']}: amount নেই",
                        f"Row {line['row']}: amount is missing",
                        voucher_no=vch["voucher_no"]))
                    amount = Decimal("0")
                elif amount <= 0:
                    errors.append(_issue(
                        "zero_amount",
                        f"সারি {line['row']}: amount শূন্য/ঋণাত্মক "
                        f"({amount}) হতে পারবে না",
                        f"Row {line['row']}: amount must be greater "
                        f"than 0 (got {amount})",
                        voucher_no=vch["voucher_no"]))
                raw_transfer = line.get("transfer_type", "")
                transfer = normalize_transfer_type(raw_transfer)
                if raw_transfer and not transfer:
                    warnings.append(_issue(
                        "unknown_transfer_type",
                        f"সারি {line['row']}: transfer type "
                        f"'{raw_transfer}' চেনা যাচ্ছে না "
                        "(deposit/withdrawal/bank transfer হবে)",
                        f"Row {line['row']}: transfer type "
                        f"'{raw_transfer}' is not recognised (use "
                        "deposit/withdrawal/bank transfer)",
                        voucher_no=vch["voucher_no"],
                        field="transfer_type"))
                from_ledger = line.get("from_ledger", "")
                to_ledger = line.get("to_ledger", "")
                bank_hint = (vch["cash_bank_ledger"] or vch["bank_name"]
                             or line["ledger"] or line["party"])
                cash_assumed = False
                if transfer == "deposit":
                    to_ledger = to_ledger or bank_hint
                    if not from_ledger:
                        from_ledger, cash_assumed = "Cash", True
                elif transfer == "withdrawal":
                    from_ledger = from_ledger or bank_hint
                    if not to_ledger:
                        to_ledger, cash_assumed = "Cash", True
                if cash_assumed:
                    warnings.append(_issue(
                        "cash_ledger_assumed",
                        f"সারি {line['row']}: {transfer}-এর অন্য দিক "
                        "'Cash' ধরে নেওয়া হয়েছে — Troyee-তে ঠিক এই "
                        "নামে লেজার আছে তো?",
                        f"Row {line['row']}: the other side of this "
                        f"{transfer} is assumed to be 'Cash' — does "
                        "Troyee use exactly this ledger name?",
                        voucher_no=vch["voucher_no"],
                        field="from_ledger" if transfer == "deposit"
                        else "to_ledger"))
                if not from_ledger or not to_ledger:
                    errors.append(_issue(
                        "missing_from_to_ledger",
                        f"সারি {line['row']}: Contra এন্ট্রিতে From "
                        "Ledger ও To Ledger দুটোই লাগবে (অথবা "
                        "Transfer Type deposit/withdrawal + bank "
                        "ledger দিন, অন্য দিক Cash ধরা হবে; "
                        "bank-to-bank হলে দুটো bank ledger-ই দিতে "
                        "হবে)",
                        f"Row {line['row']}: a contra row needs both "
                        "From Ledger and To Ledger (or Transfer Type "
                        "deposit/withdrawal plus the bank ledger, "
                        "with Cash assumed on the other side; "
                        "bank-to-bank needs both bank ledgers)",
                        voucher_no=vch["voucher_no"],
                        field="from_ledger" if not from_ledger
                        else "to_ledger"))
                    continue
                from_kind = cash_bank_kind(from_ledger)
                to_kind = cash_bank_kind(to_ledger)
                mismatch = (
                    (transfer == "deposit"
                     and (to_kind == "cash" or from_kind == "bank"))
                    or (transfer == "withdrawal"
                        and (from_kind == "cash" or to_kind == "bank"))
                    or (transfer == "bank_transfer"
                        and "cash" in (from_kind, to_kind)))
                if mismatch:
                    warnings.append(_issue(
                        "transfer_type_mismatch",
                        f"সারি {line['row']}: transfer type "
                        f"'{transfer}', অথচ From '{from_ledger}' → "
                        f"To '{to_ledger}' সেই অনুযায়ী মনে হচ্ছে "
                        "না — দিক যাচাই করুন (deposit: Dr Bank, "
                        "Cr Cash; withdrawal: Dr Cash, Cr Bank)",
                        f"Row {line['row']}: transfer type "
                        f"'{transfer}' does not match From "
                        f"'{from_ledger}' -> To '{to_ledger}' — "
                        "check the direction (deposit: Dr Bank, "
                        "Cr Cash; withdrawal: Dr Cash, Cr Bank)",
                        voucher_no=vch["voucher_no"],
                        field="transfer_type"))
                line["from_ledger"], line["to_ledger"] = \
                    from_ledger, to_ledger
                line["transfer_type"] = transfer
                if transfer and not vch.get("transfer_type"):
                    vch["transfer_type"] = transfer
                debit_line = dict(line)
                debit_line.update({
                    "ledger": to_ledger, "party": "",
                    "debit": _fmt(amount), "credit": "",
                    "dr_cr": "Dr", "derived_contra": False,
                })
                credit_line = dict(line)
                credit_line.update({
                    "ledger": from_ledger, "party": "",
                    "debit": "", "credit": _fmt(amount),
                    "dr_cr": "Cr", "derived_contra": False,
                    "against_invoice": "", "allocated_amount": "",
                })
                derived_lines.extend([debit_line, credit_line])
        else:
            # Simple style: derive Dr/Cr from the voucher type.
            party_total = Decimal("0")
            for line in vch["lines"]:
                amount = amount_of(line, "amount")
                ledger = line["ledger"] or line["party"] or vch["party"]
                line["ledger"] = ledger
                if not ledger:
                    errors.append(_issue(
                        "missing_ledger",
                        f"সারি {line['row']}: party/লেজারের নাম নেই",
                        f"Row {line['row']}: party/ledger name is blank",
                        voucher_no=vch["voucher_no"]))
                if amount is None:
                    errors.append(_issue(
                        "missing_amount",
                        f"সারি {line['row']}: amount নেই",
                        f"Row {line['row']}: amount is missing",
                        voucher_no=vch["voucher_no"]))
                    amount = Decimal("0")
                elif amount <= 0:
                    errors.append(_issue(
                        "zero_amount",
                        f"সারি {line['row']}: amount শূন্য/ঋণাত্মক "
                        f"({amount}) হতে পারবে না",
                        f"Row {line['row']}: amount must be greater "
                        f"than 0 (got {amount})",
                        voucher_no=vch["voucher_no"]))
                party_total += amount if amount > 0 else Decimal("0")
                if vtype == "payment":
                    line["debit"], line["credit"] = _fmt(amount), ""
                elif vtype == "receipt":
                    line["debit"], line["credit"] = "", _fmt(amount)
                derived_lines.append(line)
            cash_bank = vch["cash_bank_ledger"]
            if not cash_bank and mode == "cash":
                cash_bank = "Cash"
                vch["cash_bank_ledger"] = cash_bank
                warnings.append(_issue(
                    "cash_ledger_assumed",
                    f"ভাউচার {label}: cash mode বলে cash/bank লেজার "
                    "'Cash' ধরে নেওয়া হয়েছে — Troyee-তে ঠিক এই নামে "
                    "লেজার আছে তো?",
                    f"Voucher {label}: cash/bank ledger assumed to be "
                    "'Cash' for cash mode — does Troyee use exactly "
                    "this ledger name?",
                    voucher_no=vch["voucher_no"],
                    field="cash_bank_ledger"))
            if party_total > 0 and vtype in ("payment", "receipt"):
                contra = {field: "" for field in LINE_FIELDS}
                contra.update({
                    "ledger": cash_bank,
                    "party": "",
                    "debit": _fmt(party_total) if vtype == "receipt"
                    else "",
                    "credit": _fmt(party_total) if vtype == "payment"
                    else "",
                    "amount": _fmt(party_total),
                    "line_narration": "",
                    "against_invoice": "",
                    "allocated_amount": "",
                    "row": vch["rows"][-1] if vch["rows"] else 0,
                    "derived_contra": True,
                })
                if not cash_bank:
                    errors.append(_issue(
                        "missing_cash_bank_ledger",
                        f"ভাউচার {label}: cash/bank লেজার দেওয়া নেই — "
                        f"{type_bn} কোন cash/bank অ্যাকাউন্টে যাবে তা "
                        "জানা ছাড়া এন্ট্রি হবে না",
                        f"Voucher {label}: cash/bank ledger is missing "
                        f"— cannot enter a {vtype} without knowing "
                        "which cash/bank account it hits",
                        voucher_no=vch["voucher_no"],
                        field="cash_bank_ledger"))
                # Contra line last for both types — screen order:
                # Payment Dr party/expense then Cr Cash; Receipt
                # Cr party then Dr Cash (confirmed screenshots).
                derived_lines.append(contra)
            if not vch["party"] and derived_lines:
                first_party = next(
                    (l["ledger"] for l in derived_lines
                     if not l.get("derived_contra")), "")
                vch["party"] = first_party

        # Screen order (confirmed dialog): Payment Dr lines first,
        # then Cr; Receipt Cr lines first, then Dr. Stable sort keeps
        # the source order within each side. Journal/Contra lines
        # keep the source order exactly in validation (plan enters
        # Journal Dr lines first, Contra Cr/From lines first).
        if vtype in ("payment", "receipt"):
            first_side = "debit" if vtype == "payment" else "credit"
            derived_lines.sort(key=lambda l: 0 if l[first_side] else 1)
        vch["lines"] = derived_lines

        if vtype in ("journal", "contra"):
            debit_lines = [l for l in derived_lines if l["debit"]]
            credit_lines = [l for l in derived_lines if l["credit"]]
            if derived_lines and not debit_lines:
                errors.append(_issue(
                    "missing_debit_line",
                    f"ভাউচার {label}: কোনো Debit লাইন নেই — {type_bn} "
                    "ভাউচারে অন্তত একটি Dr ও একটি Cr লাইন লাগবে",
                    f"Voucher {label}: no debit line — a {vtype} "
                    "voucher needs at least one Dr and one Cr line",
                    voucher_no=vch["voucher_no"]))
            if derived_lines and not credit_lines:
                errors.append(_issue(
                    "missing_credit_line",
                    f"ভাউচার {label}: কোনো Credit লাইন নেই — {type_bn} "
                    "ভাউচারে অন্তত একটি Dr ও একটি Cr লাইন লাগবে",
                    f"Voucher {label}: no credit line — a {vtype} "
                    "voucher needs at least one Dr and one Cr line",
                    voucher_no=vch["voucher_no"]))
            debit_names = {_norm_header(l["ledger"])
                           for l in debit_lines if l["ledger"]}
            both_sides = sorted(
                {l["ledger"] for l in credit_lines
                 if _norm_header(l["ledger"]) in debit_names})
            for name in both_sides:
                if vtype == "contra":
                    # Moving money from an account to itself is
                    # never a contra transfer: hard error.
                    errors.append(_issue(
                        "same_ledger_both_sides",
                        f"ভাউচার {label}: লেজার '{name}' Debit ও "
                        "Credit দুই দিকেই আছে — একই অ্যাকাউন্ট থেকে "
                        "একই অ্যাকাউন্টে Contra হয় না; From ও To "
                        "আলাদা cash/bank লেজার হতে হবে",
                        f"Voucher {label}: ledger '{name}' appears "
                        "on both the debit and credit sides — a "
                        "contra transfer cannot move money from an "
                        "account to itself; From and To must be "
                        "different cash/bank ledgers",
                        voucher_no=vch["voucher_no"], field="ledger"))
                else:
                    warnings.append(_issue(
                        "same_ledger_both_sides",
                        f"ভাউচার {label}: লেজার '{name}' Debit ও Credit "
                        "দুই দিকেই আছে — ইচ্ছাকৃত তো? নেট করে এক লাইনে "
                        "দিলে পরিষ্কার হয়",
                        f"Voucher {label}: ledger '{name}' appears on "
                        "both the debit and credit sides — intentional? "
                        "Netting it to one line is usually clearer",
                        voucher_no=vch["voucher_no"], field="ledger"))
            if vtype == "journal":
                for name in sorted({l["ledger"] for l in derived_lines
                                    if l["ledger"]
                                    and _is_cash_bank_name(l["ledger"])}):
                    warnings.append(_issue(
                        "cash_bank_in_journal",
                        f"ভাউচার {label}: Journal ভাউচারে cash/bank "
                        f"লেজার '{name}' আছে — নগদ/ব্যাংক লেনদেন সাধারণত "
                        "Payment/Receipt ভাউচারে হয়; Journal-ই ঠিক তো?",
                        f"Voucher {label}: cash/bank ledger '{name}' in a "
                        "journal voucher — cash/bank movements usually go "
                        "through Payment/Receipt vouchers; is Journal "
                        "really intended?",
                        voucher_no=vch["voucher_no"], field="ledger"))
            if vtype == "contra":
                # Every ledger must be cash/bank type. Master type
                # known + not cash/bank = error; type unknown +
                # name heuristic cannot confirm = warning only.
                for name in sorted({l["ledger"] for l in derived_lines
                                    if l["ledger"]}):
                    master = ledger_types.get(_norm_header(name), "")
                    if master and master not in _CASH_BANK_TYPES:
                        errors.append(_issue(
                            "non_cash_bank_ledger",
                            f"ভাউচার {label}: লেজার '{name}'-এর ধরন "
                            f"'{master}' — Contra ভাউচারে শুধু "
                            "cash/bank লেজার চলবে (deposit: Dr Bank, "
                            "Cr Cash; withdrawal: Dr Cash, Cr Bank; "
                            "bank-to-bank: Dr Bank2, Cr Bank1)। এটি "
                            "Payment/Receipt/Journal ভাউচার কিনা "
                            "যাচাই করুন",
                            f"Voucher {label}: ledger '{name}' has "
                            f"master type '{master}' — a contra "
                            "voucher may only use cash/bank ledgers "
                            "(deposit: Dr Bank, Cr Cash; withdrawal: "
                            "Dr Cash, Cr Bank; bank-to-bank: "
                            "Dr Bank2, Cr Bank1). Check whether this "
                            "is really a payment/receipt/journal "
                            "voucher",
                            voucher_no=vch["voucher_no"],
                            field="ledger"))
                    elif not master and not cash_bank_kind(name):
                        warnings.append(_issue(
                            "unconfirmed_cash_bank_ledger",
                            f"ভাউচার {label}: লেজার '{name}' cash/bank "
                            "লেজার কিনা নাম দেখে নিশ্চিত হওয়া "
                            "যাচ্ছে না — Contra-তে শুধু cash/bank "
                            "চলবে। নিশ্চিত হতে --ledger-types-file "
                            "দিয়ে লেজারের ধরন জানিয়ে দিন",
                            f"Voucher {label}: cannot confirm from "
                            f"the name that ledger '{name}' is a "
                            "cash/bank ledger — contra vouchers may "
                            "only use cash/bank ledgers. Pass "
                            "--ledger-types-file to state ledger "
                            "types",
                            voucher_no=vch["voucher_no"],
                            field="ledger"))
                if not vch.get("transfer_type") \
                        and len(debit_lines) == 1 \
                        and len(credit_lines) == 1:
                    def _kind(name: str) -> str:
                        master = ledger_types.get(_norm_header(name), "")
                        if master in ("cash", "cash in hand"):
                            return "cash"
                        if master in _CASH_BANK_TYPES:
                            return "bank"
                        return cash_bank_kind(name)
                    pair = (_kind(debit_lines[0]["ledger"]),
                            _kind(credit_lines[0]["ledger"]))
                    vch["transfer_type"] = {
                        ("bank", "cash"): "deposit",
                        ("cash", "bank"): "withdrawal",
                        ("bank", "bank"): "bank_transfer",
                    }.get(pair, "")
            if not vch["party"] and derived_lines:
                # Report label only; journal/contra have no party.
                vch["party"] = (debit_lines[0]["ledger"]
                                if debit_lines
                                else derived_lines[0]["ledger"])

        # --- narration metadata (no mode/cheque fields on screen) ------
        metadata: list[str] = []
        if vtype == "contra" and vch.get("transfer_type"):
            metadata.append(vch["transfer_type"]
                            .replace("_", " ").title())
        if mode and mode != "cash":
            metadata.append(mode.replace("_", " ").title())
        if vtype != "journal" and vch["cheque_no"]:
            metadata.append(f"Cheque No: {vch['cheque_no']}")
        if vtype != "journal" and vch["cheque_date"]:
            metadata.append(f"Cheque Date: {vch['cheque_date']}")
        if vtype != "journal" and vch["bank_name"]:
            metadata.append(f"Bank: {vch['bank_name']}")
        refs = sorted({l["against_invoice"] for l in derived_lines
                       if l.get("against_invoice")})
        if refs:
            metadata.append("Against: " + ", ".join(refs))
        vch["narration_metadata"] = metadata
        vch["effective_narration"] = append_metadata_to_narration(
            vch["narration"], metadata)

        # --- totals -----------------------------------------------------
        total_debit = sum((parse_amount(l["debit"]) or Decimal("0"))
                          for l in derived_lines) or Decimal("0")
        total_credit = sum((parse_amount(l["credit"]) or Decimal("0"))
                           for l in derived_lines) or Decimal("0")
        if derived_lines and abs(total_debit - total_credit) > tol:
            errors.append(_issue(
                "unbalanced_voucher",
                f"ভাউচার {label}: মোট Debit {_fmt(total_debit)} ≠ মোট "
                f"Credit {_fmt(total_credit)} (পার্থক্য "
                f"{_fmt(total_debit - total_credit)}) — Debit ও Credit "
                "সমান হতে হবে",
                f"Voucher {label}: total debit {_fmt(total_debit)} != "
                f"total credit {_fmt(total_credit)} (difference "
                f"{_fmt(total_debit - total_credit)})",
                voucher_no=vch["voucher_no"]))
        voucher_total = max(total_debit, total_credit)
        if derived_lines and voucher_total <= 0:
            errors.append(_issue(
                "zero_amount",
                f"ভাউচার {label}: মোট অঙ্ক শূন্য — amount > 0 হতে হবে",
                f"Voucher {label}: voucher total is zero — amount "
                "must be greater than 0",
                voucher_no=vch["voucher_no"]))
        stated = None
        if vch["voucher_amount"]:
            try:
                stated = parse_amount(vch["voucher_amount"])
            except ValueError:
                errors.append(_issue(
                    "bad_amount",
                    f"ভাউচার {label}: voucher amount সংখ্যা নয় "
                    f"({vch['voucher_amount']!r})",
                    f"Voucher {label}: voucher amount is not a number "
                    f"({vch['voucher_amount']!r})",
                    voucher_no=vch["voucher_no"], field="voucher_amount"))
            if stated is not None and abs(stated - voucher_total) > tol:
                errors.append(_issue(
                    "voucher_total_mismatch",
                    f"ভাউচার {label}: লাইনগুলোর মোট "
                    f"{_fmt(voucher_total)}, কিন্তু voucher amount = "
                    f"{_fmt(stated)} (পার্থক্য "
                    f"{_fmt(voucher_total - stated)})",
                    f"Voucher {label}: lines total "
                    f"{_fmt(voucher_total)} but stated voucher amount "
                    f"= {_fmt(stated)}",
                    voucher_no=vch["voucher_no"], field="voucher_amount"))
        vch["total_debit"] = _fmt(total_debit)
        vch["total_credit"] = _fmt(total_credit)
        vch["expected_total"] = _fmt(voucher_total)
        vch["stated_total"] = _fmt(stated)
        grand_total += voucher_total
        total_debit_all += total_debit
        total_credit_all += total_credit

        # --- allocation (against invoice) ------------------------------
        for line in derived_lines:
            if line.get("derived_contra"):
                continue
            allocated = amount_of(line, "allocated_amount") \
                if line.get("allocated_amount") else None
            if allocated is not None:
                if allocated < 0:
                    errors.append(_issue(
                        "negative_amount",
                        f"সারি {line['row']}: allocated amount ঋণাত্মক "
                        "হতে পারবে না",
                        f"Row {line['row']}: allocated amount must not "
                        "be negative",
                        voucher_no=vch["voucher_no"],
                        field="allocated_amount"))
                else:
                    allocated_total += allocated
                    line_amount = parse_amount(line["debit"]) \
                        or parse_amount(line["credit"]) or Decimal("0")
                    if allocated - line_amount > tol:
                        warnings.append(_issue(
                            "allocation_exceeds_line",
                            f"সারি {line['row']}: allocated amount "
                            f"{_fmt(allocated)} লাইনের অঙ্ক "
                            f"{_fmt(line_amount)}-এর বেশি",
                            f"Row {line['row']}: allocated amount "
                            f"{_fmt(allocated)} exceeds the line amount "
                            f"{_fmt(line_amount)}",
                            voucher_no=vch["voucher_no"],
                            field="allocated_amount"))
                if not line.get("against_invoice"):
                    warnings.append(_issue(
                        "allocation_without_ref",
                        f"সারি {line['row']}: allocated amount আছে, "
                        "কিন্তু কোন ইনভয়েসের বিপরীতে তা দেওয়া নেই",
                        f"Row {line['row']}: allocated amount without "
                        "an against-invoice reference",
                        voucher_no=vch["voucher_no"],
                        field="against_invoice"))
            elif line.get("against_invoice"):
                warnings.append(_issue(
                    "ref_without_allocation",
                    f"সারি {line['row']}: against invoice "
                    f"'{line['against_invoice']}' আছে, কিন্তু allocated "
                    "amount দেওয়া নেই",
                    f"Row {line['row']}: against invoice "
                    f"'{line['against_invoice']}' without an allocated "
                    "amount",
                    voucher_no=vch["voucher_no"],
                    field="allocated_amount"))
        vch["allocated_total"] = _fmt(allocated_total)
        if allocated_total - voucher_total > tol:
            warnings.append(_issue(
                "allocation_exceeds_voucher",
                f"ভাউচার {label}: মোট allocated amount "
                f"{_fmt(allocated_total)} ভাউচারের মোট "
                f"{_fmt(voucher_total)}-এর বেশি — যাচাই করুন",
                f"Voucher {label}: total allocated amount "
                f"{_fmt(allocated_total)} exceeds the voucher amount "
                f"{_fmt(voucher_total)} — verify",
                voucher_no=vch["voucher_no"], field="allocated_amount"))

        # --- master-list warnings --------------------------------------
        if vtype in ("payment", "receipt") and parties and vch["party"] \
                and _norm_header(vch["party"]) not in parties:
            warnings.append(_issue(
                "unknown_party",
                f"ভাউচার {label}: party '{vch['party']}' পরিচিত "
                "party তালিকায় নেই — Troyee-তে ঠিক এই নামে আছে তো?",
                f"Voucher {label}: party '{vch['party']}' is not in "
                "the known-party list — does it exist in Troyee with "
                "exactly this name?",
                voucher_no=vch["voucher_no"], field="party"))
        if ledgers:
            names = {vch["cash_bank_ledger"]}
            names.update(l["ledger"] for l in derived_lines)
            for name in sorted(n for n in names if n):
                if _norm_header(name) not in ledgers:
                    warnings.append(_issue(
                        "unknown_ledger",
                        f"ভাউচার {label}: লেজার '{name}' পরিচিত লেজারের "
                        "তালিকায় নেই — Troyee-তে ঠিক এই নামে লেজার "
                        "আছে তো?",
                        f"Voucher {label}: ledger '{name}' is not in "
                        "the known-ledger list — does it exist in "
                        "Troyee with exactly this name?",
                        voucher_no=vch["voucher_no"], field="ledger"))

        # --- party balance hook (warning only) --------------------------
        if vtype in ("payment", "receipt") and balances and vch["party"]:
            balance = balances.get(_norm_header(vch["party"]))
            if balance is not None and voucher_total - balance > tol:
                kind_bn = "দেনা (payable)" if vtype == "payment" \
                    else "পাওনা (receivable)"
                warnings.append(_issue(
                    "party_balance_exceeded",
                    f"ভাউচার {label}: অঙ্ক {_fmt(voucher_total)} "
                    f"'{vch['party']}'-এর জানা {kind_bn} ব্যালেন্স "
                    f"{_fmt(balance)}-এর বেশি — ব্যালেন্স বদলে থাকতে "
                    "পারে, যাচাই করুন",
                    f"Voucher {label}: amount {_fmt(voucher_total)} "
                    f"exceeds the known balance {_fmt(balance)} for "
                    f"'{vch['party']}' — the balance may have moved; "
                    "verify",
                    voucher_no=vch["voucher_no"], field="party"))

        # --- possible duplicate simple voucher --------------------------
        if not vch["voucher_no"] and vtype in ("payment", "receipt",
                                               "contra"):
            dup_key = (vtype, vch["date"], _norm_header(vch["party"]),
                       vch["expected_total"], mode)
            if dup_key in seen_simple:
                warnings.append(_issue(
                    "possible_duplicate_voucher",
                    f"সারি {rows_label}: একই তারিখ/party/অঙ্কের "
                    f"{type_bn} ভাউচার আগেও এসেছে "
                    f"(সারি {seen_simple[dup_key]}) — ডুপ্লিকেট কিনা "
                    "যাচাই করুন",
                    f"Rows {rows_label}: an identical {vtype} voucher "
                    f"(same date/party/amount) already appeared "
                    f"(row {seen_simple[dup_key]}) — possible duplicate",
                    voucher_no=""))
            else:
                seen_simple[dup_key] = vch["rows"][0] if vch["rows"] else 0

        vch.pop("_conflicts", None)

    entry_type = default_type or (
        vouchers[0]["voucher_type"]
        if vouchers and len({v["voucher_type"] for v in vouchers}) == 1
        else "voucher")
    return {
        "ok": not errors,
        "entry_type": entry_type,
        "total_records": sum(len(v["rows"]) for v in vouchers),
        "total_vouchers": len(vouchers),
        "errors": errors,
        "warnings": warnings,
        "vouchers": vouchers,
        "grand_total": _fmt(grand_total),
        "total_debit": _fmt(total_debit_all),
        "total_credit": _fmt(total_credit_all),
        "tolerance": str(tol),
    }


def validate_payment(records: list[dict[str, Any]], **kwargs: Any) \
        -> dict[str, Any]:
    return validate_vouchers(records, voucher_type="payment", **kwargs)


def validate_receipt(records: list[dict[str, Any]], **kwargs: Any) \
        -> dict[str, Any]:
    return validate_vouchers(records, voucher_type="receipt", **kwargs)


def validate_journal(records: list[dict[str, Any]], **kwargs: Any) \
        -> dict[str, Any]:
    return validate_vouchers(records, voucher_type="journal", **kwargs)


def validate_contra(records: list[dict[str, Any]], **kwargs: Any) \
        -> dict[str, Any]:
    return validate_vouchers(records, voucher_type="contra", **kwargs)


def format_voucher_report(report: dict[str, Any]) -> str:
    kind = str(report.get("entry_type", "voucher")).capitalize()
    lines = [
        f"{kind} voucher check / ভাউচার যাচাই: "
        f"{report['total_vouchers']} voucher(s), "
        f"{report['total_records']} row(s), grand total="
        f"{report['grand_total']} (Dr {report['total_debit']} = "
        f"Cr {report['total_credit']})"
    ]
    for vch in report["vouchers"]:
        mode_part = ("" if vch["voucher_type"] == "journal" else
                     f"transfer={vch.get('transfer_type') or '-'} | "
                     if vch["voucher_type"] == "contra" else
                     f"mode={vch['payment_mode'] or '-'} "
                     f"cash/bank={vch['cash_bank_ledger'] or '-'} | ")
        lines.append(
            f"  {vch['voucher_type']} voucher "
            f"{vch['voucher_no'] or '(no voucher no)'} | {vch['date']} | "
            f"{vch['party']} | {mode_part}"
            f"{len(vch['lines'])} line(s) rows={vch['rows']} | "
            f"total={vch['expected_total']}"
            + (f" stated={vch['stated_total']}" if vch["stated_total"]
               else ""))
        for line in vch["lines"]:
            side = f"Dr {line['debit']}" if line["debit"] \
                else f"Cr {line['credit']}"
            extra = ""
            if line.get("against_invoice"):
                extra = (f" against {line['against_invoice']}"
                         f" allocated {line['allocated_amount'] or '-'}")
            lines.append(f"    row {line['row']}: {line['ledger']} {side}"
                         f"{extra}")
    for warning in report["warnings"]:
        lines.append(f"  WARNING: {warning['message']}")
    for error in report["errors"]:
        lines.append(f"  ERROR: {error['message']}")
    lines.append(
        f"{kind} voucher validation: OK — হিসাব মিলেছে, এন্ট্রির জন্য প্রস্তুত"
        if report["ok"] else
        f"{kind} voucher validation: FAILED — "
        f"{len(report['errors'])} error(s). আগে ভুলগুলো ঠিক করুন, "
        "তারপর এন্ট্রি দিন।")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Desktop entry plan (dry-run simulator) + execution
# --------------------------------------------------------------------------
def _with_multi_line_defaults(config: dict[str, Any]) -> dict[str, Any]:
    """Multi-line (>2 ledger lines) safety defaults for every voucher
    config.  Default is SAFE: ``block`` keeps live entry refused for
    >2-line vouchers (the extra-line Dr/Cr flow is unverified on the
    Troyee screen).  Setting ``multi_line_confirm_mode`` to
    ``"user_confirm"`` (or passing ``--confirm-multi-line``) enables
    the supervised path: the plan emits per-extra-line steps (ledger
    dropdown type + Enter + exact-match verify, Dr/Cr handling,
    amount with select-all overwrite) and execution pauses for user
    confirmation before the extra lines and at each Dr/Cr prefix.
    ``"allow"`` skips the initial pause but keeps the Dr/Cr checks.
    ``multi_line_dr_cr_method``: ``verify_preset_prefix`` (default;
    user confirms the preset Dr/Cr), ``type_prefix`` (type Dr/Cr
    before the ledger name) or ``press_key`` (press
    ``multi_line_dr_cr_key``)."""
    config.setdefault("multi_line_confirm_mode", "block")
    config.setdefault("multi_line_dr_cr_method",
                      "verify_preset_prefix")
    config.setdefault("multi_line_dr_cr_key", None)
    config.setdefault("extra_line_amount_select_all", True)
    return config


def default_voucher_desktop_config(voucher_type: str = "payment") \
        -> dict[str, Any]:
    """Troyee 2.4 voucher dialog config from screenshots + videos.

    Confirmed (Receipt video; Payment symmetric ASSUMED — no Payment
    video seen): Accounts -> Transactions -> Receipt opens Add with
    Voucher No RV# auto, Date today, Branch prefilled. Select-all +
    type DDMMYYYY, Enter opens the first line's ledger dropdown
    (all ledgers alphabetical); typing jumps in the list, arrows
    navigate, Enter selects the exact ledger, Curr Bal (Dr/Cr)
    shows under it, focus moves to the amount cell. Type amount,
    Enter: contra line appears with the amount AUTO-FILLED equal,
    ledger list opens; select Cash/bank, Enter, amount cell
    selected; Enter -> Narration; type narration. Footer totals
    Debit = Credit. Video ends before Save: Save -> Yes/No, any
    print dialog and post-save behaviour remain ASSUMED/TODO.
    NO mode/cheque/bank fields — that metadata is appended to the
    Narration (append_metadata_to_narration flag).
    Relative coordinates are dialog-layout estimates; window_rect +
    Save/Yes calibration and verification modes remain TODO, so
    live entry stays blocked until calibrated on the user's PC.
    """
    vtype = normalize_voucher_type(voucher_type) or "payment"
    if vtype == "journal":
        return default_journal_desktop_config()
    if vtype == "contra":
        return default_contra_desktop_config()
    title = "Payment" if vtype == "payment" else "Receipt"
    prefix = "PV#" if vtype == "payment" else "RV#"
    order_note = ("Dr party/expense line(s) first, then Cr Cash/bank "
                  "line" if vtype == "payment" else
                  "Cr party/income line(s) first, then Dr Cash/bank "
                  "line")
    config = default_purchase_desktop_config()
    config.update({
        "_about": f"Troyee Enterprise 2.4 Desktop - {title} Voucher "
                  "dialog config (v1.0.0), filled from Add/Edit "
                  "screenshots + entry video"
                  + (" (Receipt workflow confirmed by video)."
                     if vtype == "receipt" else
                     "s (Receipt confirmed by video; Payment "
                     "symmetric ASSUMED, no Payment video seen).")
                  + " Relative coordinates are dialog-layout "
                  "estimates - calibrate window_rect and Save/Yes "
                  "coords on your PC. Save -> Yes/No and any print "
                  "dialog are ASSUMED (video ends before Save). "
                  "See README-VOUCHER.md.",
        "_confirmed_workflow": [
            "Accounts -> Transactions -> " + title + " opens Add: "
            f"Voucher No {prefix} auto, Date today, Branch prefilled",
            "select-all, type Date DDMMYYYY, Enter opens first "
            "line ledger dropdown (all ledgers alphabetical)",
            "typing jumps in the list, arrow keys navigate, Enter "
            "selects the exact ledger; Curr Bal (Dr/Cr) shows "
            "under the line; focus moves to the amount cell",
            "type amount on first line, Enter: contra line appears "
            "with amount AUTO-FILLED equal (verify, do not retype; "
            "STOP on mismatch), ledger list opens",
            "select contra ledger (Cash/bank), Enter, amount cell "
            "selected; Enter -> Narration; type narration",
            "footer Debit total = Credit total throughout",
        ] if vtype == "receipt" else [
            "Receipt workflow confirmed by video; Payment assumed "
            "symmetric (Dr line first, amount typed, Cr contra "
            "amount auto-filled) - confirm at first Payment test",
        ],
        "_assumptions_to_verify": [
            "Save shows a Yes/No confirmation; any print dialog and "
            "post-save screen behaviour unknown (video ends before "
            "Save)",
            "vouchers with more than 2 lines: how extra lines open "
            "is unverified (amount Enter after contra may open "
            "another line); plan warns and live entry is blocked "
            "for such vouchers until confirmed",
            "pause for user confirmation before the next voucher",
        ] + ([] if vtype == "receipt" else [
            "Payment entry flow symmetric to Receipt (unseen)",
        ]),
        "_todo_calibration": [
            "window_rect: voucher dialog [x, y, width, height] on "
            "your PC (relative coordinates are estimates)",
            "exact_match_verification: 'user_confirm' first",
            "net_amount_verification: 'user_confirm' first (footer "
            "Debit total = Credit total = source voucher total)",
            "save click coords; save_yes_dialog Yes coords/key "
            "(ASSUMED Yes/No dialog - confirm at first test)",
            "post_save_behavior incl. any print dialog (unknown)",
        ],
        "screen": f"Troyee Enterprise 2.4 - {title} Voucher (Desktop)",
        "entry_type": vtype,
        "mode": "multi_line_voucher",
        "append_metadata_to_narration": True,
        "header_fields": [
            {"field": "voucher_no", "label": "Voucher No",
             "action": "auto", "relative_xy": [0.42, 0.13],
             "note": f"auto-generated by Troyee ({prefix}......); "
                     "verify Add mode, do not type"},
            {"field": "date", "label": "Date", "action": "type",
             "format": "%d%m%Y", "select_all_before_type": True,
             "enter_after": True,
             "enter_after_note": "Enter after Date opens the first "
                                 "line ledger dropdown (confirmed "
                                 "Receipt video)",
             "relative_xy": [0.42, 0.18],
             "note": "select-all, type DDMMYYYY overwriting today; "
                     "displays DD-MM-YYYY"},
            {"field": "branch", "label": "Branch", "action": "verify",
             "relative_xy": [0.48, 0.23],
             "note": "prefilled by Troyee; verify only, do not type"},
        ],
        "line_fields": [
            {"field": "ledger", "label": "Particulars",
             "action": "type", "selection_method": "type_exact_enter",
             "exact_match_required": True, "relative_xy": [0.30, 0.40],
             "note": f"preset Dr/Cr prefix per line ({order_note}); "
                     "dropdown lists all ledgers alphabetical; "
                     "typing the name jumps in the list, arrow keys "
                     "navigate, Enter selects the EXACT ledger "
                     "(confirmed Receipt video); Curr Bal (Dr/Cr) "
                     "shows under it, focus moves to amount cell; "
                     "never accept the nearest/similar ledger"},
            {"field": "debit", "label": "Debit",
             "action": "type_if_nonzero", "relative_xy": [0.72, 0.40],
             "note": "amount: typed on the first line; on the "
                     "contra line Troyee AUTO-FILLS it equal - "
                     "verify only, do not retype, STOP on mismatch; "
                     "Enter after amount opens contra line / "
                     "Narration"},
            {"field": "credit", "label": "Credit",
             "action": "type_if_nonzero", "relative_xy": [0.88, 0.40],
             "note": "amount: typed on the first line; on the "
                     "contra line Troyee AUTO-FILLS it equal - "
                     "verify only, do not retype, STOP on mismatch; "
                     "Enter after amount opens contra line / "
                     "Narration"},
        ],
        "footer_fields": [
            {"field": "narration", "label": "Narration",
             "action": "type", "relative_xy": [0.35, 0.80],
             "note": "type source narration; mode/cheque/bank/"
                     "against metadata appended when "
                     "append_metadata_to_narration is on (no screen "
                     "fields for them)"},
            {"field": "total_debit", "label": "Debit total",
             "action": "verify", "relative_xy": [0.72, 0.80],
             "note": "footer Debit total; must equal Credit total "
                     "and the source voucher total before Save"},
            {"field": "total_credit", "label": "Credit total",
             "action": "verify", "relative_xy": [0.88, 0.80],
             "note": "footer Credit total; must equal Debit total "
                     "and the source voucher total before Save"},
        ],
        "field_coordinates": {},
        # Keyboard flow confirmed by video: click Date once, then
        # Enter moves date -> ledger list -> amount -> contra
        # ledger -> amount -> narration. No per-field clicks (they
        # would close the ledger dropdown).
        "click_each_field": False,
        "press_next_only_marked": True,
        "warn_if_lines_gt": 2,
        "multi_line_warning": "voucher has more than 2 ledger "
                              "lines: how extra lines open is "
                              "unverified (amount Enter after the "
                              "contra line may open another line) "
                              "- confirm on the Troyee screen "
                              "before live entry of multi-line "
                              "vouchers",
        "coordinate_mode": "relative",
        "calibration_required": True,
        "window_rect": None,
        "first_field_xy": None,
        "first_field_relative_xy": [0.42, 0.18],
        "first_field_name": "date",
        "next_key": "enter",
        "date_format": "%d%m%Y",
        "selection_confirm_key": "enter",
        "selection_method": "type_exact_enter",
        "workflow_status_note": (
            "confirmed Receipt video workflow"
            if vtype == "receipt" else
            "Payment symmetric to confirmed Receipt video "
            "(ASSUMED, no Payment video seen)"),
        "exact_match_required": True,
        "exact_match_verification": None,
        "add_line_method": "enter_amount_opens_next_line",
        "add_line_key": None,
        "add_line_xy": None,
        "add_line_relative_xy": None,
        # Each ledger occupies two dialog rows (name + Curr Bal).
        "line_row_height_relative": 0.09,
        "save_key": None,
        "save_xy": None,
        "save_relative_xy": [0.50, 0.88],
        "require_post_save_confirmation": True,
        "post_save_behavior": None,
        "add_less_popup": {"enabled": False,
                           "check_each_line_end": False,
                           "detection": None, "apply_key": None,
                           "apply_xy": None, "apply_relative_xy": None},
        "save_yes_dialog": {
            "enabled": True,
            "yes_key": None,
            "yes_xy": None,
            "yes_relative_xy": [0.55, 0.55],
            "_coords_note": "ASSUMED Yes/No dialog after Save "
                            "(Purchase pattern; voucher Save not "
                            "seen) - calibrate/confirm at first test, "
                            "incl. any print dialog.",
        },
        "auto_next_invoice": False,
        "require_net_amount_verification": True,
        "net_amount_verification": None,
        "net_amount_tolerance": "0.01",
        "new_record_key": None,
        "new_record_xy": None,
        "new_record_relative_xy": None,
        "screenshot_before": f"entry_screenshots/{vtype}-before-"
                             "{index}.png",
        "screenshot_after": f"entry_screenshots/{vtype}-after-"
                            "{index}.png",
    })
    config.pop("_PLACEHOLDER", None)  # screen seen; calibration TODOs only
    return config


def default_payment_desktop_config() -> dict[str, Any]:
    return default_voucher_desktop_config("payment")


def default_receipt_desktop_config() -> dict[str, Any]:
    return default_voucher_desktop_config("receipt")


def default_journal_desktop_config() -> dict[str, Any]:
    """Journal Voucher config: screenshots + entry video (v0.6.2).

    Confirmed screen (same dialog as Payment/Receipt): title
    Journal, Voucher No JV#...... auto, Date (DD-MM-YYYY display,
    DDMMYYYY typing), Branch prefilled, Particulars | Debit |
    Credit grid; Add mode first line preset "Dr" with "Curr Bal:"
    under it; Edit shows Dr ledger with Debit amount, then Cr
    ledger with Credit amount, Curr Bal under each; footer
    Narration + equal Debit/Credit totals; Day Book/Save/Close.
    Screen order is therefore Dr lines first, then Cr lines.

    Confirmed by Journal entry video (v0.6.2), mirroring Receipt
    with Dr first: Accounts -> Transactions -> Journal opens Add
    (JV# auto, Date today, Branch prefilled); select-all + type
    Date DDMMYYYY, Enter opens the first line Dr ledger dropdown
    (all ledgers alphabetical), typing jumps, arrows navigate,
    Enter selects the exact ledger, Curr Bal shows, focus moves
    to the Debit amount cell; type amount, Enter: Cr line appears
    with the amount AUTO-FILLED equal in Credit + footer totals,
    ledger dropdown opens; select ledger, Enter, amount selected;
    Enter -> Narration; type narration. Totals verify; pause.
    Still assumed/unknown (flagged): Save -> Yes/No, any print
    dialog and post-save behaviour (video ends with Close), and
    how Dr/Cr is chosen for extra lines / how extra lines open,
    so warn_if_lines_gt=2 blocks live entry for >2-line
    vouchers. Relative coordinates are dialog-layout estimates;
    window_rect + Save/Yes calibration and verification modes
    remain TODO, so live entry stays blocked until calibrated and
    1-voucher tested on the user's PC.
    """
    config = default_voucher_desktop_config("receipt")
    config.update({
        "_about": "Troyee Enterprise 2.4 Desktop - Journal Voucher "
                  "dialog config (v1.0.0), filled from Add/Edit "
                  "screenshots + entry video (same dialog as "
                  "Payment/Receipt; first line preset Dr, then "
                  "Cr). 2-line keyboard flow confirmed by video "
                  "(mirrors Receipt, Dr first; Cr contra amount "
                  "auto-filled, verify only). Dr/Cr choice for "
                  "extra lines and extra-line opening UNVERIFIED, "
                  "so >2-line vouchers are blocked for live "
                  "entry. Relative coordinates are dialog-layout "
                  "estimates - calibrate window_rect and Save/Yes "
                  "coords on your PC. Save -> Yes/No and any "
                  "print dialog are ASSUMED (video ends with "
                  "Close). See README-JOURNAL.md.",
        "_confirmed_workflow": [
            "Accounts -> Transactions -> Journal opens Add: "
            "Voucher No JV#...... auto, Date today, Branch "
            "prefilled (video)",
            "grid Particulars | Debit | Credit; first line preset "
            "\"Dr\" with Curr Bal under it",
            "select-all, type Date DDMMYYYY, Enter opens first "
            "line Dr ledger dropdown (all ledgers alphabetical) "
            "(video)",
            "typing jumps in the ledger list, arrow keys navigate, "
            "Enter selects the EXACT ledger; Curr Bal shows; "
            "focus moves to the Debit amount cell (video)",
            "type Dr amount, Enter: Cr line appears with amount "
            "AUTO-FILLED equal in Credit + footer totals, ledger "
            "dropdown opens (video); verify contra amount, do "
            "NOT retype, STOP on mismatch",
            "select Cr ledger, Enter, amount cell selected; "
            "Enter -> Narration; type narration (video)",
            "Edit shows Dr ledger (Debit amount) then Cr ledger "
            "(Credit amount), Curr Bal under each line",
            "footer Narration + Debit total = Credit total; "
            "Day Book / Save / Close buttons",
            "plan order: Dr lines first, then Cr lines (stable "
            "reordering of interleaved source lines, noted in "
            "the plan)",
        ],
        "_assumptions_to_verify": [
            "how Dr/Cr is chosen for extra lines beyond the "
            "preset Dr-then-Cr order, and how extra lines open; "
            "plan warns and live entry is blocked for >2-line "
            "vouchers until confirmed",
            "Save shows a Yes/No confirmation; any print dialog "
            "and post-save screen behaviour unknown (video ends "
            "with Close, before Save)",
            "pause for user confirmation before the next voucher",
        ],
        "_todo_calibration": [
            "window_rect: journal dialog [x, y, width, height] on "
            "your PC (relative coordinates are estimates)",
            "exact_match_verification: 'user_confirm' first",
            "net_amount_verification: 'user_confirm' first (footer "
            "Debit total = Credit total = source voucher total)",
            "save click coords; save_yes_dialog Yes coords/key "
            "(ASSUMED Yes/No dialog - confirm at first test, "
            "incl. any print dialog)",
            "post_save_behavior incl. any print dialog (unknown)",
            "confirm Dr/Cr per extra line + extra-line opening "
            "(multi-line video or supervised test) before "
            "entering >2-line vouchers live",
        ],
        "screen": "Troyee Enterprise 2.4 - Journal Voucher (Desktop)",
        "entry_type": "journal",
        "mode": "multi_line_voucher",
        "append_metadata_to_narration": True,
        "header_fields": [
            {"field": "voucher_no", "label": "Voucher No",
             "action": "auto", "relative_xy": [0.42, 0.13],
             "note": "auto-generated by Troyee (JV#......); "
                     "verify Add mode, do not type"},
            {"field": "date", "label": "Date", "action": "type",
             "format": "%d%m%Y", "select_all_before_type": True,
             "enter_after": True,
             "enter_after_note": "Enter after Date opens the "
                                 "first line Dr ledger dropdown "
                                 "(confirmed Journal video)",
             "relative_xy": [0.42, 0.18],
             "note": "select-all, type DDMMYYYY overwriting today; "
                     "displays DD-MM-YYYY"},
            {"field": "branch", "label": "Branch", "action": "verify",
             "relative_xy": [0.48, 0.23],
             "note": "prefilled by Troyee; verify only, do not type"},
        ],
        "line_fields": [
            {"field": "ledger", "label": "Particulars",
             "action": "type", "selection_method": "type_exact_enter",
             "exact_match_required": True, "relative_xy": [0.30, 0.40],
             "note": "preset Dr/Cr prefix per line (Dr lines "
                     "first, then Cr lines); dropdown lists all "
                     "ledgers alphabetical - typing jumps in the "
                     "list, arrow keys navigate, Enter selects "
                     "the EXACT ledger (confirmed Journal video); "
                     "Curr Bal shows under it, focus moves to "
                     "amount cell; never accept the "
                     "nearest/similar ledger; how Dr/Cr is chosen "
                     "for extra lines is UNVERIFIED"},
            {"field": "debit", "label": "Debit",
             "action": "type_if_nonzero", "relative_xy": [0.72, 0.40],
             "note": "amount typed on the Dr line; Enter after "
                     "amount opens the Cr line with amount "
                     "auto-filled + ledger list (confirmed "
                     "Journal video)"},
            {"field": "credit", "label": "Credit",
             "action": "type_if_nonzero", "relative_xy": [0.88, 0.40],
             "note": "amount on Cr lines; in a 2-line voucher "
                     "the Cr contra amount is AUTO-FILLED equal "
                     "by Troyee (confirmed Journal video) - "
                     "verify only, do not retype, STOP on "
                     "mismatch; Enter after amount -> Narration"},
        ],
        "footer_fields": [
            {"field": "narration", "label": "Narration",
             "action": "type", "relative_xy": [0.35, 0.80],
             "note": "type source narration (against-invoice refs "
                     "appended when append_metadata_to_narration "
                     "is on)"},
            {"field": "total_debit", "label": "Debit total",
             "action": "verify", "relative_xy": [0.72, 0.80],
             "note": "footer Debit total; must equal Credit total "
                     "and the source voucher total before Save"},
            {"field": "total_credit", "label": "Credit total",
             "action": "verify", "relative_xy": [0.88, 0.80],
             "note": "footer Credit total; must equal Debit total "
                     "and the source voucher total before Save"},
        ],
        "click_each_field": False,
        "press_next_only_marked": True,
        "warn_if_lines_gt": 2,
        "multi_line_warning": "journal voucher has more than 2 "
                              "ledger lines: the 2-line flow is "
                              "video-confirmed, but how extra "
                              "lines open and how Dr/Cr is chosen "
                              "per extra line are unverified - "
                              "confirm on the Troyee screen "
                              "before live entry of multi-line "
                              "journal vouchers",
        "coordinate_mode": "relative",
        "calibration_required": True,
        "window_rect": None,
        "first_field_xy": None,
        "first_field_relative_xy": [0.42, 0.18],
        "first_field_name": "date",
        "next_key": "enter",
        "date_format": "%d%m%Y",
        "selection_confirm_key": "enter",
        "selection_method": "type_exact_enter",
        "workflow_status_note": "confirmed Journal video "
                                "workflow (2-line, Dr first); "
                                ">2-line Dr/Cr + Save/print "
                                "still ASSUMED",
        "exact_match_required": True,
        "exact_match_verification": None,
        "add_line_method": "enter_amount_opens_next_line",
        "add_line_key": None,
        "add_line_xy": None,
        "add_line_relative_xy": None,
        # Each ledger occupies two dialog rows (name + Curr Bal).
        "line_row_height_relative": 0.09,
        "save_key": None,
        "save_xy": None,
        "save_relative_xy": [0.50, 0.88],
        "require_post_save_confirmation": True,
        "post_save_behavior": None,
        "add_less_popup": {"enabled": False,
                           "check_each_line_end": False,
                           "detection": None, "apply_key": None,
                           "apply_xy": None, "apply_relative_xy": None},
        "save_yes_dialog": {
            "enabled": True,
            "yes_key": None,
            "yes_xy": None,
            "yes_relative_xy": [0.55, 0.55],
            "_coords_note": "ASSUMED Yes/No dialog after Save "
                            "(Purchase/voucher pattern; Journal "
                            "Save not seen) - calibrate/confirm at "
                            "first test, incl. any print dialog.",
        },
        "auto_next_invoice": False,
        "require_net_amount_verification": True,
        "net_amount_verification": None,
        "net_amount_tolerance": "0.01",
        "new_record_key": None,
        "new_record_xy": None,
        "new_record_relative_xy": None,
        "screenshot_before": "entry_screenshots/journal-before-"
                             "{index}.png",
        "screenshot_after": "entry_screenshots/journal-after-"
                            "{index}.png",
    })
    config.pop("_PLACEHOLDER", None)  # screen seen; calibration TODOs only
    return config


def default_contra_desktop_config() -> dict[str, Any]:
    """Contra Voucher config from screenshots (v1.0.0).

    Confirmed screen (Add + filled screenshots, same dialog as
    Payment/Receipt/Journal): title Contra, Voucher No CV#......
    auto, Date (DD-MM-YYYY display, DDMMYYYY typing), Branch
    prefilled, Particulars | Debit | Credit grid; FIRST line
    preset "Cr" (From ledger, Credit amount, Curr Bal with Dr/Cr
    under it), SECOND line "Dr" (To ledger, Debit amount), Curr
    Bal under each; footer Narration + equal Debit/Credit totals;
    Day Book/Save/Close. Screen order is therefore Cr (From)
    lines first, then Dr (To) lines — like Receipt, not Dr-first
    as the earlier skeleton assumed.

    Keyboard flow ASSUMED to mirror the Receipt/Journal videos
    (no Contra video yet): Accounts -> Transactions -> Contra
    opens Add; select-all + type Date DDMMYYYY, Enter opens the
    first line Cr ledger dropdown (all ledgers alphabetical),
    typing jumps, arrows navigate, Enter selects the exact
    cash/bank ledger, Curr Bal shows, focus moves to the Credit
    amount cell; type amount, Enter: Dr line appears with the
    amount AUTO-FILLED equal in Debit + footer totals, ledger
    dropdown opens; select To ledger, Enter, amount selected;
    Enter -> Narration; type narration; totals verify; Save ->
    Yes ASSUMED; pause. Still unknown (flagged): Save -> Yes/No,
    any print dialog and post-save behaviour, and how Dr/Cr is
    chosen for extra lines / how extra lines open, so
    warn_if_lines_gt=2 blocks live entry for >2-line vouchers.
    Relative coordinates are dialog-layout estimates; window_rect
    + Save/Yes calibration and verification modes remain TODO, so
    live entry stays blocked until calibrated and 1-voucher
    tested on the user's PC.

    Future-proofing (user has no more info yet): bank_ledgers_to_add
    and narration_patterns are documented slots to fill in later,
    and _add_later lists exactly what to drop in (bank ledger
    names, a register export, an entry video) without changing
    the config shape. See README-CONTRA.md.
    """
    config = default_voucher_desktop_config("receipt")
    config.update({
        "_about": "Troyee Enterprise 2.4 Desktop - Contra Voucher "
                  "dialog config (v1.0.0), filled from Add + "
                  "filled screenshots (same dialog as "
                  "Payment/Receipt/Journal; first line preset "
                  "Cr = From ledger, then Dr = To ledger). "
                  "Keyboard flow ASSUMED to mirror the "
                  "Receipt/Journal videos (Cr amount typed, Dr "
                  "contra amount auto-filled, verify only); no "
                  "Contra video yet. Extra-line Dr/Cr choice "
                  "and extra-line opening UNVERIFIED, so "
                  ">2-line vouchers are blocked for live "
                  "entry. Relative coordinates are dialog-layout "
                  "estimates - calibrate window_rect and Save/Yes "
                  "coords on your PC. Save -> Yes/No and any "
                  "print dialog are ASSUMED. Add bank ledger "
                  "names later in bank_ledgers_to_add + the "
                  "ledger-types file (see _add_later). "
                  "See README-CONTRA.md.",
        "_confirmed_workflow": [
            "screen (screenshots): title Contra, Voucher No "
            "CV#...... auto, Date DD-MM-YYYY display / DDMMYYYY "
            "typing, Branch prefilled",
            "grid Particulars | Debit | Credit; FIRST line "
            "preset \"Cr\" (From ledger) with Curr Bal (Dr/Cr) "
            "under it, SECOND line \"Dr\" (To ledger) with Curr "
            "Bal under it",
            "filled example order: Cr Cash/bank (From, Credit "
            "amount) then Dr bank/Cash (To, Debit amount) - "
            "deposit, withdrawal and bank-to-bank all enter "
            "From first",
            "footer Narration + Debit total = Credit total; "
            "Day Book / Save / Close buttons",
            "plan order: Cr (From) lines first, then Dr (To) "
            "lines (stable reordering of source lines, noted "
            "in the plan); simple From/To rows derive Dr To / "
            "Cr From but are ENTERED From first",
        ],
        "_assumed_workflow": [
            "keyboard flow mirrors the Receipt/Journal videos "
            "(no Contra video yet): Accounts -> Transactions "
            "-> Contra opens Add, select-all + type Date "
            "DDMMYYYY, Enter opens first line Cr ledger "
            "dropdown (all ledgers alphabetical)",
            "typing jumps in the ledger list, arrow keys "
            "navigate, Enter selects the EXACT cash/bank "
            "ledger; Curr Bal shows; focus moves to the Credit "
            "amount cell",
            "type Cr amount, Enter: Dr line appears with amount "
            "AUTO-FILLED equal in Debit + footer totals, "
            "ledger dropdown opens; verify contra amount, do "
            "NOT retype, STOP on mismatch",
            "select Dr (To) ledger, Enter, amount cell "
            "selected; Enter -> Narration; type narration "
            "(transfer/cheque/bank metadata appended)",
            "footer totals verify before Save; Save -> Yes "
            "(ASSUMED); pause before the next voucher",
        ],
        "_assumptions_to_verify": [
            "keyboard flow (Receipt/Journal pattern assumed; "
            "no Contra video yet): ledger dropdown, amount "
            "Enter, Dr contra amount auto-fill, Enter -> "
            "Narration",
            "how Dr/Cr is chosen for extra lines beyond the "
            "preset Cr-then-Dr order, and how extra lines "
            "open; plan warns and live entry is blocked for "
            ">2-line vouchers until confirmed",
            "Save shows a Yes/No confirmation; any print "
            "dialog and post-save screen behaviour unknown",
            "pause for user confirmation before the next "
            "voucher",
        ],
        "_add_later": [
            "bank ledger names: add each exact Troyee bank "
            "ledger name (one per entry) to bank_ledgers_to_add "
            "below AND as '<exact name> = bank' lines in your "
            "ledger-types file (--ledger-types-file); Cash is "
            "already known ('Cash = cash'). Until then, "
            "cash/bank checking falls back to name heuristics "
            "(warning only).",
            "narration wording: adjust narration_patterns "
            "below to the wording you actually write (deposit / "
            "withdrawal / bank transfer); source-file narration "
            "always wins when provided.",
            "Contra Voucher List/Register export: send one "
            "when available so the parser layout (currently "
            "assumed like Receipt/Journal) can be confirmed; "
            "never use it as entry source (already entered, "
            "re-entry guard blocks it).",
            "entry video (start to Save): confirms keyboard "
            "flow, extra-line handling and Save/Print/post-save "
            "behaviour; then the ASSUMED flags above can be "
            "dropped.",
        ],
        "_todo_calibration": [
            "window_rect: contra dialog [x, y, width, height] "
            "on your PC (relative coordinates are estimates)",
            "exact_match_verification: 'user_confirm' first",
            "net_amount_verification: 'user_confirm' first "
            "(footer Debit total = Credit total = source "
            "voucher total)",
            "save click coords; save_yes_dialog Yes coords/key "
            "(ASSUMED Yes/No dialog - confirm at first test, "
            "incl. any print dialog)",
            "post_save_behavior incl. any print dialog "
            "(unknown)",
            "bank ledger names + types for "
            "--ledger-types-file (contra allows cash/bank "
            "ledgers only; see bank_ledgers_to_add)",
            "confirm extra-line Dr/Cr + extra-line opening "
            "(video or supervised test) before entering "
            ">2-line vouchers live",
        ],
        # --- Future-proofing slots: fill in later, no code change.
        "bank_ledgers_to_add": [],
        "_bank_ledgers_note": "Add each exact Troyee bank ledger "
                              "name here later, one string per "
                              "ledger, e.g. [\"Bank - Sample\", "
                              "\"Bank - Sample B\"], and mirror "
                              "them as '<name> = bank' lines in "
                              "your ledger-types file. Empty for "
                              "now: no bank names are known yet, "
                              "so validation warns by name "
                              "heuristic instead of erroring.",
        "narration_patterns": {
            "deposit": "Cash deposit to {bank}",
            "withdrawal": "Cash withdrawal from {bank}",
            "bank_transfer": "Transfer from {from_ledger} to "
                             "{to_ledger}",
        },
        "_narration_patterns_note": "Suggested narration wording "
                                    "per transfer kind; edit to "
                                    "your own wording later. "
                                    "Source narration, when "
                                    "provided, is used as-is "
                                    "(metadata appended).",
        "screen": "Troyee Enterprise 2.4 - Contra Voucher "
                  "(Desktop)",
        "entry_type": "contra",
        "mode": "multi_line_voucher",
        "append_metadata_to_narration": True,
        "header_fields": [
            {"field": "voucher_no", "label": "Voucher No",
             "action": "auto", "relative_xy": [0.42, 0.13],
             "note": "auto-generated by Troyee (CV#......); "
                     "verify Add mode, do not type"},
            {"field": "date", "label": "Date", "action": "type",
             "format": "%d%m%Y", "select_all_before_type": True,
             "enter_after": True,
             "enter_after_note": "ASSUMED (Receipt/Journal "
                                 "pattern): Enter after Date "
                                 "opens the first line Cr "
                                 "ledger dropdown",
             "relative_xy": [0.42, 0.18],
             "note": "select-all, type DDMMYYYY overwriting "
                     "today; displays DD-MM-YYYY"},
            {"field": "branch", "label": "Branch",
             "action": "verify", "relative_xy": [0.48, 0.23],
             "note": "prefilled by Troyee; verify only, do "
                     "not type"},
        ],
        "line_fields": [
            {"field": "ledger", "label": "Particulars",
             "action": "type",
             "selection_method": "type_exact_enter",
             "exact_match_required": True,
             "relative_xy": [0.30, 0.40],
             "note": "preset Cr/Dr prefix per line (Cr From "
                     "lines first, then Dr To lines - "
                     "confirmed screenshots); dropdown lists "
                     "all ledgers alphabetical (ASSUMED "
                     "Receipt/Journal pattern) - typing jumps, "
                     "arrow keys navigate, Enter selects the "
                     "EXACT cash/bank ledger; Curr Bal (Dr/Cr) "
                     "shows under it, focus moves to amount "
                     "cell; never accept the nearest/similar "
                     "ledger; only cash/bank ledgers are valid "
                     "in a contra voucher; how Dr/Cr is chosen "
                     "for extra lines is UNVERIFIED"},
            {"field": "debit", "label": "Debit",
             "action": "type_if_nonzero",
             "relative_xy": [0.72, 0.40],
             "note": "amount on Dr (To) lines; in a 2-line "
                     "voucher the Dr contra amount is "
                     "AUTO-FILLED equal by Troyee (ASSUMED "
                     "Receipt/Journal pattern) - verify only, "
                     "do not retype, STOP on mismatch; Enter "
                     "after amount -> Narration"},
            {"field": "credit", "label": "Credit",
             "action": "type_if_nonzero",
             "relative_xy": [0.88, 0.40],
             "note": "amount typed on the Cr (From) line; "
                     "Enter after amount opens the Dr line "
                     "with amount auto-filled + ledger list "
                     "(ASSUMED Receipt/Journal pattern)"},
        ],
        "footer_fields": [
            {"field": "narration", "label": "Narration",
             "action": "type", "relative_xy": [0.35, 0.80],
             "note": "type source narration (transfer type / "
                     "cheque / bank metadata appended when "
                     "append_metadata_to_narration is on; no "
                     "screen fields for them; see "
                     "narration_patterns for suggested "
                     "wording)"},
            {"field": "total_debit", "label": "Debit total",
             "action": "verify", "relative_xy": [0.72, 0.80],
             "note": "footer Debit total; must equal Credit "
                     "total and the source voucher total "
                     "before Save"},
            {"field": "total_credit", "label": "Credit total",
             "action": "verify", "relative_xy": [0.88, 0.80],
             "note": "footer Credit total; must equal Debit "
                     "total and the source voucher total "
                     "before Save"},
        ],
        "click_each_field": False,
        "press_next_only_marked": True,
        "warn_if_lines_gt": 2,
        "multi_line_warning": "contra voucher has more than 2 "
                              "ledger lines: the 2-line Cr->Dr "
                              "screen order is confirmed, but "
                              "how extra lines open and how "
                              "Dr/Cr is chosen per extra line "
                              "are unverified - confirm on the "
                              "Troyee screen before live entry "
                              "of multi-line contra vouchers",
        "coordinate_mode": "relative",
        "calibration_required": True,
        "window_rect": None,
        "first_field_xy": None,
        "first_field_relative_xy": [0.42, 0.18],
        "first_field_name": "date",
        "next_key": "enter",
        "date_format": "%d%m%Y",
        "selection_confirm_key": "enter",
        "selection_method": "type_exact_enter",
        "workflow_status_note": "Contra screen confirmed by "
                                "screenshots (Cr From first, "
                                "then Dr To); keyboard flow "
                                "ASSUMED from Receipt/Journal "
                                "videos, no Contra video yet",
        "exact_match_required": True,
        "exact_match_verification": None,
        "add_line_method": "enter_amount_opens_next_line",
        "add_line_key": None,
        "add_line_xy": None,
        "add_line_relative_xy": None,
        # Each ledger occupies two dialog rows (name + Curr Bal).
        "line_row_height_relative": 0.09,
        "save_key": None,
        "save_xy": None,
        "save_relative_xy": [0.50, 0.88],
        "require_post_save_confirmation": True,
        "post_save_behavior": None,
        "add_less_popup": {"enabled": False,
                           "check_each_line_end": False,
                           "detection": None, "apply_key": None,
                           "apply_xy": None,
                           "apply_relative_xy": None},
        "save_yes_dialog": {
            "enabled": True,
            "yes_key": None,
            "yes_xy": None,
            "yes_relative_xy": [0.55, 0.55],
            "_coords_note": "ASSUMED Yes/No dialog after Save "
                            "(voucher pattern; Contra Save "
                            "not seen) - calibrate/confirm at "
                            "first test, incl. any print "
                            "dialog.",
        },
        "auto_next_invoice": False,
        "require_net_amount_verification": True,
        "net_amount_verification": None,
        "net_amount_tolerance": "0.01",
        "new_record_key": None,
        "new_record_xy": None,
        "new_record_relative_xy": None,
        "screenshot_before": "entry_screenshots/contra-before-"
                             "{index}.png",
        "screenshot_after": "entry_screenshots/contra-after-"
                            "{index}.png",
    })
    config.pop("_PLACEHOLDER", None)  # screen seen; calibration TODOs only
    return config

def _plan_voucher(voucher: dict[str, Any],
                  config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Adapt a voucher dict to the purchase plan engine's shape.

    Narration typed on screen is the effective narration (mode/
    cheque/bank metadata appended) unless the config flag
    append_metadata_to_narration is explicitly off.
    """
    adapted = dict(voucher)
    adapted["invoice_no"] = voucher.get("voucher_no", "")
    adapted["customer"] = voucher.get("party", "")
    adapted["supplier"] = voucher.get("party", "")
    vtype = voucher.get("voucher_type")
    # Journal screen (screenshots + video): Dr lines first, then
    # Cr lines. Contra screen (screenshots): Cr (From) lines
    # first, then Dr (To) lines — like Receipt. Validation keeps
    # source order; the plan stable-sorts to screen order.
    screen_ordered = vtype in ("journal", "contra")
    first_is_dr = vtype == "journal"
    first_label = "Dr" if first_is_dr else "Cr"
    second_label = "Cr" if first_is_dr else "Dr"
    flow_label = ("confirmed Journal video" if vtype == "journal"
                  else "ASSUMED Contra flow from Receipt/Journal "
                       "videos; Contra screen confirmed by "
                       "screenshots, Cr From first")
    lines = [dict(line) for line in voucher.get("lines", [])]
    reordered = False
    if screen_ordered:
        def _is_first(line: dict[str, Any]) -> bool:
            is_dr = str(line.get("debit", "")).strip() \
                not in ("", "0", "0.00")
            return is_dr if first_is_dr else not is_dr
        ordered = sorted(lines, key=lambda l: 0 if _is_first(l) else 1)
        reordered = [l.get("ledger") for l in ordered] != \
            [l.get("ledger") for l in lines]
        lines = ordered
    for position, line in enumerate(lines):
        amount_field = ("debit" if str(line.get("debit", "")).strip()
                        not in ("", "0", "0.00") else "credit")
        line["_enter_after_fields"] = [amount_field]
        if screen_ordered:
            # 2-line flow (Journal video-confirmed Dr first;
            # Contra ASSUMED same keyboard flow, Cr From first):
            # first-line amount typed, second-line contra amount
            # auto-filled equal: verify only. Extra-line Dr/Cr
            # choice unverified (>2 lines blocked live by config
            # warning), so notes beyond the 2-line flow flag it.
            side = "Debit" if amount_field == "debit" else "Credit"
            if len(lines) == 2 and position == 1:
                line["_field_actions"] = {amount_field: "verify"}
                line["_field_notes"] = {amount_field:
                    "contra amount AUTO-FILLED by Troyee equal to "
                    f"the {first_label} line (" + flow_label + "); "
                    "verify only, do NOT retype; STOP on mismatch"}
            elif position == 0:
                line["_field_notes"] = {amount_field:
                    f"type amount in the {side} column "
                    f"({flow_label})"}
            else:
                line["_field_notes"] = {amount_field:
                    f"type amount in the {side} column "
                    "(extra line beyond the 2-line flow: "
                    "Dr/Cr choice UNVERIFIED)"}
            if len(lines) == 2:
                note = (f"Enter after {first_label} amount: "
                        f"{second_label} line appears with amount "
                        "auto-filled, ledger list opens ("
                        + flow_label + ")"
                        if position == 0 else
                        f"Enter on {second_label} contra amount "
                        "-> Narration field (" + flow_label + ")")
            else:
                note = ("Enter after amount opens the next line "
                        "ledger list (extra-line opening "
                        "UNVERIFIED)"
                        if position < len(lines) - 1 else
                        "Enter after last-line amount -> "
                        "Narration (extra-line flow UNVERIFIED)")
            if position == 0 and reordered:
                note += ("; NOTE: source lines were not in screen "
                         "order - plan reordered them "
                         f"{first_label} lines first, then "
                         f"{second_label} lines, to match the "
                         f"{vtype} screen ({first_label} first)")
            line["_enter_after_notes"] = {amount_field: note}
        elif len(lines) == 2 and position == 1:
            # Contra amount is AUTO-FILLED by Troyee equal to the
            # first line (confirmed Receipt video): verify only.
            line["_field_actions"] = {amount_field: "verify"}
            line["_field_notes"] = {amount_field:
                "contra amount AUTO-FILLED by Troyee equal to the "
                "first line; verify only, do NOT retype; STOP on "
                "mismatch"}
            line["_enter_after_notes"] = {amount_field:
                "Enter on contra amount -> Narration field "
                "(confirmed Receipt video)"}
        elif position == 0:
            line["_enter_after_notes"] = {amount_field:
                "Enter after first-line amount: contra line "
                "appears with amount auto-filled, ledger list "
                "opens (confirmed Receipt video)"
                + ("; multi-line voucher: the next line is an "
                   "extra line, not the final contra — its Dr/Cr "
                   "prefix and amount are user-confirmed"
                   if len(lines) > 2 else "")}
        elif len(lines) > 2:
            # Extra line beyond the confirmed 2-line flow: amount is
            # typed (select-all first, in the plan steps) because the
            # auto-filled contra amount will not match this line.
            side = "Debit" if amount_field == "debit" else "Credit"
            line["_field_notes"] = {amount_field:
                f"type amount in the {side} column (extra line "
                f"{position + 1} of {len(lines)}: select-all "
                "overwrites any auto-filled amount; Dr/Cr prefix "
                "user-confirmed before this line)"}
            line["_enter_after_notes"] = {amount_field:
                "Enter after extra-line amount opens the next line "
                "ledger list (extra-line opening UNVERIFIED; "
                "user_confirm pause covers it)"
                if position < len(lines) - 1 else
                "Enter after last-line amount -> Narration "
                "(extra-line flow UNVERIFIED; user_confirm)"}
    adapted["lines"] = lines
    if (config or {}).get("append_metadata_to_narration", True):
        adapted["narration"] = voucher.get(
            "effective_narration", voucher.get("narration", ""))
    return adapted

def _multi_line_mode(config: dict[str, Any]) -> str:
    mode = str(config.get("multi_line_confirm_mode")
               or "block").strip().lower()
    return mode if mode in ("block", "user_confirm", "allow") \
        else "block"


def _apply_multi_line_plan(plan: dict[str, Any],
                           adapted: list[dict[str, Any]],
                           config: dict[str, Any]) -> dict[str, Any]:
    """Per-extra-line steps + user_confirm safety for >2-line vouchers.

    The purchase engine already types every ledger line (dropdown
    type + Enter + exact-match verify, then the amount).  This adds,
    for each line after the first in a >2-line voucher: a Dr/Cr step
    (per ``multi_line_dr_cr_method``) before the ledger name, and a
    select-all before the amount so an auto-filled contra amount is
    overwritten, never appended to.  In the default ``block`` mode
    the engine's warn placeholder stays, so live entry is refused.
    In ``user_confirm``/``allow`` mode the warn step becomes
    non-blocking and (user_confirm) a pause step is inserted; live
    entry then still needs the explicit confirm flag/mode — see
    :func:`enter_vouchers`.
    """
    mode = _multi_line_mode(config)
    method = str(config.get("multi_line_dr_cr_method")
                 or "verify_preset_prefix").strip().lower()
    extra_vouchers = [i for i, v in enumerate(adapted)
                      if len(v.get("lines", [])) > 2]
    plan["multi_line"] = {
        "confirm_mode": mode,
        "dr_cr_method": method,
        "vouchers_with_extra_lines": extra_vouchers,
        "requires_confirm": bool(extra_vouchers) and mode == "block",
    }
    if not extra_vouchers:
        return plan
    warning_text = config.get("multi_line_warning", "")
    if mode != "block":
        plan["placeholders_missing"] = [
            item for item in plan["placeholders_missing"]
            if item != warning_text]
    new_steps: list[dict[str, Any]] = []
    line_counter: dict[int, int] = {}
    for step in plan["steps"]:
        index = step["invoice_index"]
        total_lines = len(adapted[index].get("lines", [])) \
            if index < len(adapted) else 0
        is_extra_voucher = total_lines > 2
        if step["action"] == "warn" and is_extra_voucher:
            step = {**step, "multi_line": True,
                    "line_count": total_lines}
            if mode != "block":
                step["placeholder"] = False
                step["note"] = step.get("note", "") + (
                    " — multi_line_confirm_mode="
                    f"{mode}: per-extra-line steps follow; "
                    "execution pauses for user confirmation "
                    "before the extra lines and at each Dr/Cr "
                    "prefix (supervised entry)")
            new_steps.append(step)
            if mode == "user_confirm":
                new_steps.append({
                    "invoice_index": index,
                    "action": "pause_confirm",
                    "section": "line",
                    "multi_line": True,
                    "verification": "user_confirm",
                    "note": f"PAUSE: voucher has {total_lines} "
                            "ledger lines (more than 2). Extra-line "
                            "Dr/Cr + opening are unverified on "
                            "Troyee — watch the screen and confirm "
                            "before JARVIS types the extra lines; "
                            "answer No to stop this voucher.",
                })
            continue
        if is_extra_voucher and step.get("section") == "line" \
                and step["action"] == "type" \
                and step.get("field") == "ledger":
            line_no = line_counter.get(index, 0)
            line_counter[index] = line_no + 1
            step = {**step, "line_no": line_no + 1,
                    "extra_line": line_no >= 1}
            if line_no >= 1:
                line = adapted[index]["lines"][line_no]
                side = "Dr" if str(line.get("debit", "")).strip() \
                    not in ("", "0", "0.00") else "Cr"
                ledger = line.get("ledger", "")
                if method == "type_prefix":
                    new_steps.append({
                        "invoice_index": index, "action": "type",
                        "section": "line", "field": "dr_cr",
                        "value": side, "line_no": line_no + 1,
                        "extra_line": True, "multi_line": True,
                        "note": f"type Dr/Cr prefix '{side}' before "
                                f"extra line {line_no + 1} ledger "
                                f"{ledger!r} "
                                "(multi_line_dr_cr_method="
                                "type_prefix; UNVERIFIED on Troyee — "
                                "confirm at first supervised test)",
                    })
                elif method == "press_key":
                    key = config.get("multi_line_dr_cr_key")
                    new_steps.append({
                        "invoice_index": index, "action": "press",
                        "section": "line", "field": "dr_cr",
                        "key": key, "line_no": line_no + 1,
                        "extra_line": True, "multi_line": True,
                        "placeholder": not key,
                        "note": f"press Dr/Cr key for '{side}' "
                                f"before extra line {line_no + 1} "
                                f"ledger {ledger!r} "
                                "(multi_line_dr_cr_method=press_key"
                                + ("" if key else
                                   "; set multi_line_dr_cr_key")
                                + ")",
                    })
                    if not key and mode != "block":
                        missing = ("multi_line_dr_cr_key (key that "
                                   "sets Dr/Cr on an extra voucher "
                                   "line)")
                        if missing not in plan["placeholders_missing"]:
                            plan["placeholders_missing"].append(missing)
                else:  # verify_preset_prefix (default, safest)
                    new_steps.append({
                        "invoice_index": index,
                        "action": "verify_dr_cr",
                        "section": "line", "field": "dr_cr",
                        "expected": side, "ledger": ledger,
                        "line_no": line_no + 1,
                        "extra_line": True, "multi_line": True,
                        "verification": "user_confirm",
                        "note": f"verify Dr/Cr prefix is '{side}' "
                                f"for extra line {line_no + 1} "
                                f"({ledger!r}) — user_confirm; if "
                                "the preset prefix differs, fix it "
                                "on the Troyee screen yourself or "
                                "answer No to stop this voucher",
                    })
            new_steps.append(step)
            continue
        if is_extra_voucher and step.get("section") == "line" \
                and step["action"] == "type" \
                and step.get("field") in ("debit", "credit"):
            line_no = line_counter.get(index, 1) - 1
            step = {**step, "line_no": line_no + 1,
                    "extra_line": line_no >= 1}
            if line_no >= 1 and config.get(
                    "extra_line_amount_select_all", True):
                new_steps.append({
                    "invoice_index": index, "action": "hotkey",
                    "section": "line", "field": step["field"],
                    "key": "ctrl+a", "line_no": line_no + 1,
                    "extra_line": True, "multi_line": True,
                    "note": "select-all in the amount cell before "
                            "typing the extra-line amount (overwrite "
                            "any auto-filled contra amount; never "
                            "append to it)",
                })
            new_steps.append(step)
            continue
        new_steps.append(step)
    for seq, step in enumerate(new_steps, start=1):
        step["seq"] = seq
    plan["steps"] = new_steps
    plan["placeholders_missing"] = sorted(
        set(plan["placeholders_missing"]))
    plan["ready_for_live"] = not plan["placeholders_missing"] \
        and not any(s.get("placeholder") for s in new_steps)
    return plan


def build_voucher_plan(
    vouchers: list[dict[str, Any]],
    config: dict[str, Any] | None = None,
    voucher_type: str | None = None,
    confirm_multi_line: bool = False,
) -> dict[str, Any]:
    """Exact click/type/key sequence per voucher, for review.

    Reuses the purchase plan engine; with the shipped config the
    plan carries calibration [PLACEHOLDER] steps (window_rect,
    verification modes, Yes coords) and ready_for_live is False
    until calibrated on the user PC.  ``confirm_multi_line=True``
    (CLI ``--confirm-multi-line``) switches >2-line vouchers from
    the default hard block to the supervised user_confirm path.
    """
    vtype = normalize_voucher_type(voucher_type) or (
        vouchers[0]["voucher_type"] if vouchers else "payment")
    # Multi-line defaults are applied here (not baked into the
    # shipped screen configs, which mirror the example JSON files);
    # a user config/calibration profile may override every key.
    merged = _with_multi_line_defaults(
        {**default_voucher_desktop_config(vtype), **(config or {})})
    if confirm_multi_line and _multi_line_mode(merged) == "block":
        merged["multi_line_confirm_mode"] = "user_confirm"
    adapted = [_plan_voucher(v, merged) for v in vouchers]
    plan = build_purchase_plan(adapted, merged, entry_type=vtype)
    plan = _apply_multi_line_plan(plan, adapted, merged)
    plan["vouchers"] = plan.pop("invoices")
    return plan


def _ask_confirm(confirm_fn: Any, prompt: str) -> bool:
    answer = confirm_fn(prompt) if confirm_fn else input(prompt)
    if isinstance(answer, bool):
        return answer
    return str(answer).strip().lower() in ("y", "yes", "হ্যাঁ", "true")


def _execute_voucher_steps(steps: list[dict[str, Any]], gui: Any,
                           type_interval: float = 0.01,
                           confirm_fn: Any = None,
                           stop_fn: Any = None) -> None:
    """Execute plan steps; multi-line pauses/Dr-Cr checks are handled
    here with specific prompts, everything else delegates to the
    purchase executor."""
    chunk: list[dict[str, Any]] = []

    def flush() -> None:
        if chunk:
            _execute_steps(chunk, gui, type_interval=type_interval,
                           confirm_fn=confirm_fn, stop_fn=stop_fn)
            chunk.clear()

    for step in steps:
        if step["action"] == "verify_dr_cr" or (
                step["action"] == "pause_confirm"
                and step.get("multi_line")):
            flush()
            if stop_fn is not None and stop_fn():
                raise EntryError(
                    "Emergency stop pressed / জরুরি স্টপ — multi-line "
                    "voucher entry halted. Check Troyee before "
                    "resuming.")
            if step["action"] == "verify_dr_cr":
                prompt = (
                    f"অতিরিক্ত লাইন {step.get('line_no')}: Troyee-তে "
                    f"Dr/Cr প্রিফিক্স কি '{step.get('expected')}' "
                    f"({step.get('ledger')!r})? না হলে স্ক্রিনে ঠিক "
                    "করে তারপর হ্যাঁ বলুন, অথবা No দিয়ে থামুন। "
                    f"(Extra line {step.get('line_no')}: is the "
                    f"Dr/Cr prefix '{step.get('expected')}' for "
                    f"{step.get('ledger')!r}? Fix it on screen "
                    "first if not, or answer No to stop.) (y/n) ")
            else:
                prompt = (
                    "এই ভাউচারে ২-এর বেশি লাইন আছে। অতিরিক্ত লাইন "
                    "টাইপ শুরু করব? স্ক্রিনে নজর রাখুন। / This "
                    "voucher has more than 2 lines; start typing "
                    "the extra lines under your supervision? (y/n) ")
            if not _ask_confirm(confirm_fn, prompt):
                raise EntryError(
                    "Multi-line voucher stopped by user at the "
                    "user_confirm pause; nothing was saved for this "
                    "voucher. / ব্যবহারকারী থামিয়েছেন — এই ভাউচার "
                    "সেভ হয়নি, Troyee-তে যাচাই করুন।")
        else:
            chunk.append(step)
    flush()


def format_voucher_plan(plan: dict[str, Any],
                        vouchers: list[dict[str, Any]] | None = None) \
        -> str:
    engine_plan = {**plan, "invoices": plan.get("vouchers", 0)}
    adapted = [_plan_voucher(v) for v in vouchers] if vouchers else None
    text = format_purchase_plan(engine_plan, adapted)
    return (text.replace("against_invoice", "against@@@")
            .replace("Invoice", "Voucher")
            .replace("invoice", "voucher")
            .replace("against@@@", "against_invoice")
            .replace("an voucher", "a voucher")
            .replace("item line", "ledger line")
            .replace("Tab past Bonus Qty? ", "Tab past the last column? ")
            .replace("Name of Item", "Ledger Name"))


def voucher_hash(voucher: dict[str, Any]) -> str:
    """Stable per-voucher hash for checkpointing (header + all lines)."""
    payload = {field: voucher.get(field, "") for field in HEADER_FIELDS}
    payload["lines"] = [
        {field: line.get(field, "") for field in LINE_FIELDS}
        for line in voucher.get("lines", [])
    ]
    payload["expected_total"] = voucher.get("expected_total", "")
    return record_hash(payload)  # type: ignore[arg-type]


def enter_vouchers(
    vouchers: list[dict[str, Any]],
    target: str = "dry-run",
    output: str | Path | None = None,
    checkpoint_path: str | Path | None = None,
    report_path: str | Path | None = None,
    config: dict[str, Any] | None = None,
    voucher_type: str | None = None,
    yes: bool = False,
    gui: Any = None,
    confirm_fn: Any = None,
    stop_fn: Any = None,
    confirm_multi_line: bool = False,
) -> dict[str, Any]:
    """Enter whole vouchers; checkpoint/report per voucher.

    target dry-run/file: write the sequence plan to ``output``.
    target desktop: execute the plan with pyautogui (``gui``
    injectable for tests); refuses while placeholders are unfilled —
    which, until the voucher screen is calibrated, is always.
    Vouchers with more than 2 lines additionally need
    ``confirm_multi_line=True`` (CLI ``--confirm-multi-line``) or a
    config ``multi_line_confirm_mode`` of ``user_confirm``/``allow``;
    the default stays blocked.
    """
    target = target.lower()
    config = config or {}
    vtype = normalize_voucher_type(voucher_type) or (
        vouchers[0]["voucher_type"] if vouchers else "payment")
    plan = build_voucher_plan(vouchers, config, voucher_type=vtype,
                              confirm_multi_line=confirm_multi_line)
    if target == "desktop":
        if not yes:
            raise EntryError(
                f"Real desktop {vtype} voucher entry needs explicit "
                f"confirmation (--yes). Review the plan first: "
                f"python -m jarvis {vtype}-plan <file> "
                "--config <config>")
        if plan.get("multi_line", {}).get("requires_confirm"):
            raise EntryError(
                f"{vtype.capitalize()} voucher(s) with more than 2 "
                "ledger lines are blocked by default (extra-line "
                "Dr/Cr flow unverified on Troyee). Review the plan, "
                "then re-run with --confirm-multi-line for "
                "supervised user_confirm entry, or set config "
                "multi_line_confirm_mode='user_confirm'. / "
                "২-এর বেশি লাইনের ভাউচার ডিফল্টে বন্ধ — "
                "--confirm-multi-line দিয়ে তত্ত্বাবধানে এন্ট্রি করুন।")
        if not plan["ready_for_live"]:
            raise EntryError(
                f"Desktop {vtype} voucher config is incomplete — "
                "calibration still missing: "
                + "; ".join(plan["placeholders_missing"])
                + f". Calibrate the Troyee {vtype} voucher dialog "
                "on your PC first (window_rect, Save/Yes coords, "
                "user_confirm verification modes).")
        if gui is None:
            try:
                import pyautogui as gui  # type: ignore
            except ImportError as exc:
                raise EntryError(
                    "pyautogui is not installed. Run: pip install "
                    "pyautogui") from exc
            gui.FAILSAFE = True
            gui.PAUSE = float(config.get("pause_seconds", 0.15))
            delay = float(config.get("start_delay_seconds", 10))
            print(f"{vtype.capitalize()} voucher entry starts in "
                  f"{delay:.0f}s. Open Troyee, log in yourself, open "
                  f"a fresh {vtype} voucher (Add) screen. Move mouse "
                  "to top-left corner to abort.")
            time.sleep(delay)
    elif target in {"dry-run", "file", "plan"}:
        if output:
            path = Path(output)
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.suffix.lower() == ".json":
                path.write_text(json.dumps(
                    {"plan": plan, "vouchers": vouchers},
                    ensure_ascii=False, indent=2), encoding="utf-8")
            else:
                path.write_text(format_voucher_plan(plan, vouchers),
                                encoding="utf-8")
    else:
        raise EntryError(
            f"Unknown voucher target '{target}'. Use dry-run or desktop.")

    checkpoint = load_checkpoint(checkpoint_path)
    completed = set(checkpoint["completed_hashes"])
    results: list[dict[str, Any]] = []
    steps_by_voucher: dict[int, list[dict[str, Any]]] = {}
    for step in plan["steps"]:
        steps_by_voucher.setdefault(step["invoice_index"], []).append(step)

    for index, voucher in enumerate(vouchers):
        digest = voucher_hash(voucher)
        record = {
            "voucher_no": voucher.get("voucher_no", ""),
            "voucher_type": voucher.get("voucher_type", vtype),
            "date": voucher.get("date", ""),
            "party": voucher.get("party", ""),
            "lines": len(voucher.get("lines", [])),
            "expected_total": voucher.get("expected_total", ""),
        }
        if digest in completed:
            results.append({"index": index, "hash": digest,
                            "record": record, "status": "skipped",
                            "message": "voucher already entered "
                                       "(checkpoint)"})
            continue
        try:
            if target == "desktop":
                _execute_voucher_steps(
                    steps_by_voucher.get(index, []), gui,
                    type_interval=float(
                        config.get("type_interval", 0.01)),
                    confirm_fn=confirm_fn,
                    stop_fn=stop_fn)
                effects = ("ledger effects" if vtype == "journal"
                           else "cash/bank ledger effects"
                           if vtype == "contra"
                           else "party/cash-bank ledger effects")
                message = (f"typed into Troyee desktop {vtype} voucher "
                           f"screen; verify saved voucher + {effects}")
            else:
                message = f"dry-run plan written to {output}"
            completed.add(digest)
            checkpoint["completed_hashes"] = sorted(completed)
            save_checkpoint(checkpoint_path, checkpoint)
            results.append({"index": index, "hash": digest,
                            "record": record, "status": "success",
                            "message": message})
        except Exception as exc:
            results.append({
                "index": index, "hash": digest, "record": record,
                "status": "failed",
                "message": f"{exc} | ভাউচারটি আংশিক এন্ট্রি হয়ে থাকতে "
                           "পারে — আবার চালানোর আগে Troyee-তে যাচাই "
                           "করুন / voucher may be partially entered; "
                           "check Troyee before re-running"})
            if config.get("stop_on_error", True):
                break

    checkpoint["results"] = results
    save_checkpoint(checkpoint_path, checkpoint)
    write_report(report_path, results)
    return {
        "total": len(vouchers),
        "success": sum(1 for r in results if r["status"] == "success"),
        "failed": sum(1 for r in results if r["status"] == "failed"),
        "skipped": sum(1 for r in results if r["status"] == "skipped"),
        "results": results,
        "plan": plan,
    }
