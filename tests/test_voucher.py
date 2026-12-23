"""Offline tests: Payment/Receipt/Journal/Contra vouchers
(grouping,
direction derivation, Dr=Cr, mode rules, duplicate, allocation,
balance hook, screen config/plan, Voucher List parsers + re-entry
guard, per-voucher checkpoint). Synthetic data only; live entry
stays blocked until calibrated on the user's PC (Contra screen
confirmed by screenshots, Cr From first; keyboard flow assumed).
"""
import json
import tempfile
import unittest
from pathlib import Path

from jarvis.accounting import format_accounting_report, validate_accounting
from jarvis.cli import main
from jarvis.documents import read_document, read_document_with_meta
from jarvis.troyee_register import (
    detect_register,
    parse_voucher_list_rows,
    read_spreadsheet_rows,
)
from jarvis.entry import EntryError
from jarvis.voucher import (
    build_voucher_plan,
    default_contra_desktop_config,
    default_journal_desktop_config,
    default_payment_desktop_config,
    default_receipt_desktop_config,
    enter_vouchers,
    format_voucher_plan,
    format_voucher_report,
    group_vouchers,
    validate_contra,
    validate_journal,
    validate_payment,
    validate_receipt,
    validate_vouchers,
)

ROOT = Path(__file__).resolve().parents[1]
VOUCHER_DIR = ROOT / "examples" / "troyee" / "voucher"

PAYMENT_SIMPLE = [
    {"Voucher No": "PV-101", "Date": "20/12/2026",
     "Party": "Sample Supplier A", "Cash/Bank Ledger": "Cash",
     "Payment Mode": "Cash", "Amount": "5000",
     "Narration": "Payment against purchase",
     "Against Invoice": "PI-101", "Allocated Amount": "5000"},
    {"Voucher No": "PV-102", "Date": "21/12/2026",
     "Party": "Office Rent", "Cash/Bank Ledger": "Bank - Sample",
     "Payment Mode": "Cheque", "Cheque No": "CHEQUE-001",
     "Cheque Date": "21/12/2026", "Bank Name": "Sample Bank",
     "Amount": "12000", "Narration": "December office rent"},
]
RECEIPT_SIMPLE = [
    {"Voucher No": "RV-101", "Date": "20/12/2026",
     "Party": "Sample Customer A", "Cash/Bank Ledger": "Cash",
     "Payment Mode": "Cash", "Amount": "6000",
     "Narration": "Received against sales",
     "Against Invoice": "SI-101", "Allocated Amount": "6000"},
]
PAYMENT_EXPLICIT = [
    {"Voucher No": "PV-201", "Date": "20/12/2026",
     "Ledger": "Sample Supplier A", "Debit": "5000",
     "Narration": "Payment against purchase"},
    {"Voucher No": "PV-201", "Date": "20/12/2026",
     "Ledger": "Cash", "Credit": "5000"},
    {"Voucher No": "PV-202", "Date": "21/12/2026",
     "Ledger": "Electricity Bill", "Debit": "1800"},
    {"Voucher No": "PV-202", "Date": "21/12/2026",
     "Ledger": "Office Rent", "Debit": "12000"},
    {"Voucher No": "PV-202", "Date": "21/12/2026",
     "Ledger": "Bank - Sample", "Credit": "13800"},
]


def kinds(issues):
    return [i["kind"] for i in issues]


class VoucherValidationTests(unittest.TestCase):
    def test_payment_simple_direction_derived(self):
        report = validate_payment(PAYMENT_SIMPLE)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["entry_type"], "payment")
        self.assertEqual(report["total_vouchers"], 2)
        first = report["vouchers"][0]
        self.assertEqual(first["style"], "simple")
        # Payment: Dr party, Cr cash/bank (contra line appended).
        self.assertEqual(
            [(l["ledger"], l["debit"], l["credit"])
             for l in first["lines"]],
            [("Sample Supplier A", "5000", ""), ("Cash", "", "5000")])
        self.assertEqual(first["expected_total"], "5000")
        self.assertEqual(first["allocated_total"], "5000")
        self.assertEqual(report["grand_total"], "17000")
        self.assertEqual(report["total_debit"], report["total_credit"])

    def test_receipt_simple_direction_derived(self):
        report = validate_receipt(RECEIPT_SIMPLE)
        self.assertTrue(report["ok"], report["errors"])
        first = report["vouchers"][0]
        # Receipt screen order: Cr party first, then Dr Cash.
        self.assertEqual(
            [(l["ledger"], l["debit"], l["credit"])
             for l in first["lines"]],
            [("Sample Customer A", "", "6000"), ("Cash", "6000", "")])

    def test_explicit_grouping_and_totals(self):
        report = validate_payment(PAYMENT_EXPLICIT)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["total_vouchers"], 2)
        self.assertEqual(report["total_records"], 5)
        second = report["vouchers"][1]
        self.assertEqual(second["style"], "explicit")
        self.assertEqual(second["cash_bank_ledger"], "Bank - Sample")
        self.assertEqual(second["party"], "Electricity Bill")
        self.assertEqual(second["expected_total"], "13800")
        grouped = group_vouchers(PAYMENT_EXPLICIT, voucher_type="payment")
        self.assertEqual([len(v["lines"]) for v in grouped], [2, 3])

    def test_multi_party_simple_one_contra(self):
        rows = [
            {"Voucher No": "PV-110", "Date": "20/12/2026",
             "Party": "Sample Supplier A", "Cash/Bank Ledger": "Cash",
             "Payment Mode": "Cash", "Amount": "3000"},
            {"Voucher No": "PV-110", "Date": "20/12/2026",
             "Party": "Sample Supplier B", "Cash/Bank Ledger": "Cash",
             "Payment Mode": "Cash", "Amount": "2000"},
        ]
        report = validate_payment(rows)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["total_vouchers"], 1)
        lines = report["vouchers"][0]["lines"]
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[-1]["ledger"], "Cash")
        self.assertEqual(lines[-1]["credit"], "5000")
        self.assertIn("conflicting_header", kinds(report["warnings"]))

    def test_unbalanced_and_both_sides(self):
        rows = [
            {"Voucher No": "PV-120", "Date": "20/12/2026",
             "Ledger": "Office Rent", "Debit": "1000", "Credit": "1000"},
            {"Voucher No": "PV-120", "Date": "20/12/2026",
             "Ledger": "Cash", "Credit": "900"},
        ]
        report = validate_payment(rows)
        self.assertFalse(report["ok"])
        self.assertIn("both_debit_credit", kinds(report["errors"]))
        self.assertIn("unbalanced_voucher", kinds(report["errors"]))

    def test_mode_rules(self):
        rows = [
            {"Voucher Type": "Payment", "Voucher No": "PV-301",
             "Date": "20/12/2026", "Party": "Sample Supplier A",
             "Cash/Bank Ledger": "Bank - Sample",
             "Payment Mode": "Cheque", "Amount": "5000"},
            {"Voucher Type": "Receipt", "Voucher No": "RV-301",
             "Date": "21/12/2026", "Party": "Sample Customer A",
             "Payment Mode": "Bank", "Amount": "7000"},
            {"Voucher Type": "Payment", "Voucher No": "PV-302",
             "Date": "22/12/2026", "Party": "Sample Supplier A",
             "Cash/Bank Ledger": "Cash", "Payment Mode": "Cash",
             "Cheque No": "CHEQUE-009", "Bank Name": "Sample Bank",
             "Amount": "1000"},
        ]
        report = validate_vouchers(rows)
        self.assertFalse(report["ok"])
        self.assertIn("missing_cheque_no", kinds(report["errors"]))
        self.assertIn("missing_bank_ledger", kinds(report["errors"]))
        self.assertIn("cash_mode_bank_fields", kinds(report["warnings"]))

    def test_duplicate_voucher_no_type(self):
        rows = PAYMENT_SIMPLE + [
            {"Voucher No": "PV-103", "Date": "22/12/2026",
             "Party": "Sample Supplier B",
             "Cash/Bank Ledger": "Cash", "Payment Mode": "Cash",
             "Amount": "100"},
            # PV-101 again in a separate block = duplicate.
            {"Voucher No": "PV-101", "Date": "23/12/2026",
             "Party": "Sample Supplier A",
             "Cash/Bank Ledger": "Cash", "Payment Mode": "Cash",
             "Amount": "5000"},
        ]
        report = validate_payment(rows)
        self.assertFalse(report["ok"])
        self.assertIn("duplicate_voucher", kinds(report["errors"]))
        # Same number under the other type is a different voucher.
        mixed = validate_vouchers([
            {"Voucher Type": "Payment", "Voucher No": "V-1",
             "Date": "20/12/2026", "Party": "Sample Supplier A",
             "Cash/Bank Ledger": "Cash", "Payment Mode": "Cash",
             "Amount": "100"},
            {"Voucher Type": "Receipt", "Voucher No": "V-1",
             "Date": "20/12/2026", "Party": "Sample Customer A",
             "Cash/Bank Ledger": "Cash", "Payment Mode": "Cash",
             "Amount": "100"},
        ])
        self.assertTrue(mixed["ok"], mixed["errors"])
        self.assertNotIn("duplicate_voucher", kinds(mixed["errors"]))

    def test_blank_ledger_zero_and_bad_date(self):
        rows = [{"Voucher No": "PV-130", "Date": "31/02/2026",
                 "Party": "", "Cash/Bank Ledger": "Cash",
                 "Payment Mode": "Cash", "Amount": "0"}]
        report = validate_payment(rows)
        self.assertFalse(report["ok"])
        for kind in ("bad_date", "missing_ledger", "zero_amount"):
            self.assertIn(kind, kinds(report["errors"]))

    def test_conflicting_header_and_type_mismatch(self):
        rows = [
            {"Voucher No": "PV-140", "Date": "20/12/2026",
             "Ledger": "Office Rent", "Debit": "1000"},
            {"Voucher No": "PV-140", "Date": "21/12/2026",
             "Ledger": "Cash", "Credit": "1000"},
        ]
        report = validate_payment(rows)
        self.assertIn("conflicting_date", kinds(report["errors"]))
        mismatch = validate_payment(RECEIPT_SIMPLE[:1] and [
            {"Voucher Type": "Receipt", "Voucher No": "RV-140",
             "Date": "20/12/2026", "Party": "Sample Customer A",
             "Cash/Bank Ledger": "Cash", "Payment Mode": "Cash",
             "Amount": "100"}])
        self.assertIn("voucher_type_mismatch", kinds(mismatch["errors"]))

    def test_unknown_ledger_party_and_balance_warnings(self):
        report = validate_payment(
            PAYMENT_SIMPLE,
            known_ledgers=["Cash"],
            known_parties=["Sample Supplier A"],
            known_party_balances={"Sample Supplier A": "4000"})
        self.assertTrue(report["ok"], report["errors"])
        self.assertIn("unknown_ledger", kinds(report["warnings"]))
        self.assertIn("unknown_party", kinds(report["warnings"]))
        self.assertIn("party_balance_exceeded", kinds(report["warnings"]))

    def test_allocation_exceeds_voucher_warning(self):
        rows = [dict(PAYMENT_SIMPLE[0], **{"Allocated Amount": "6000"})]
        report = validate_payment(rows)
        self.assertTrue(report["ok"], report["errors"])
        self.assertIn("allocation_exceeds_voucher",
                      kinds(report["warnings"]))
        self.assertIn("allocation_exceeds_line", kinds(report["warnings"]))

    def test_cash_ledger_assumed_and_missing_contra(self):
        rows = [{"Voucher No": "PV-150", "Date": "20/12/2026",
                 "Party": "Sample Supplier A", "Payment Mode": "Cash",
                 "Amount": "100"}]
        report = validate_payment(rows)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["vouchers"][0]["cash_bank_ledger"], "Cash")
        self.assertIn("cash_ledger_assumed", kinds(report["warnings"]))
        # Explicit payment with no cash/bank on the Cr side warns.
        rows = [
            {"Voucher No": "PV-151", "Date": "20/12/2026",
             "Ledger": "Office Rent", "Debit": "1000"},
            {"Voucher No": "PV-151", "Date": "20/12/2026",
             "Ledger": "Sample Supplier A", "Credit": "1000"},
        ]
        report = validate_payment(rows)
        self.assertIn("no_cash_bank_contra", kinds(report["warnings"]))

    def test_accounting_delegate_and_report(self):
        report = validate_accounting(PAYMENT_SIMPLE, entry_type="payment")
        self.assertEqual(report["entry_type"], "payment")
        self.assertIn("total_vouchers", report)
        text = format_accounting_report(report)
        self.assertIn("Payment voucher check", text)
        self.assertIn("Dr 5000", format_voucher_report(report))

    def test_examples_validate(self):
        for filename, validator in (
                ("payment-vouchers.example.csv", validate_payment),
                ("payment-vouchers-explicit.example.csv", validate_payment),
                ("receipt-vouchers.example.csv", validate_receipt),
                ("receipt-vouchers-explicit.example.csv", validate_receipt),
                ("journal-vouchers.example.csv", validate_journal),
                ("journal-vouchers-multiline.example.csv",
                 validate_journal),
                ("contra-vouchers.example.csv", validate_contra),
                ("contra-vouchers-explicit.example.csv",
                 validate_contra)):
            records = read_document(VOUCHER_DIR / filename)
            report = validator(records)
            self.assertTrue(report["ok"], (filename, report["errors"]))
        bad = read_document(VOUCHER_DIR / "vouchers-bad.example.csv")
        report = validate_vouchers(bad)
        self.assertFalse(report["ok"])
        self.assertIn("missing_cheque_no", kinds(report["errors"]))
        self.assertIn("missing_bank_ledger", kinds(report["errors"]))


class VoucherPlanTests(unittest.TestCase):
    def test_config_from_screen(self):
        for config, prefix in ((default_payment_desktop_config(), "PV#"),
                               (default_receipt_desktop_config(), "RV#")):
            self.assertNotIn("_PLACEHOLDER", config)
            self.assertIn("v1.0.0", config["_about"])
            self.assertIn(prefix, config["header_fields"][0]["note"])
            self.assertTrue(config["_assumptions_to_verify"])
            self.assertTrue(config["append_metadata_to_narration"])
            self.assertIsNone(config["window_rect"])
            self.assertIsNone(config["save_xy"])
            self.assertIsNotNone(config["save_relative_xy"])
            self.assertIsNone(config["exact_match_verification"])
            self.assertIsNone(config["net_amount_verification"])
            self.assertFalse(config["auto_next_invoice"])
            header = [x["field"] for x in config["header_fields"]]
            self.assertEqual(header, ["voucher_no", "date", "branch"])
            # No mode/cheque/bank fields on the real screen.
            for absent in ("party", "cash_bank_ledger", "payment_mode",
                           "cheque_no", "bank_name", "ref_no"):
                self.assertNotIn(absent, header)
            line = [x["field"] for x in config["line_fields"]]
            self.assertEqual(line, ["ledger", "debit", "credit"])
            footer = [x["field"] for x in config["footer_fields"]]
            self.assertEqual(footer, ["narration", "total_debit",
                                      "total_credit"])
            for section in ("header_fields", "line_fields",
                            "footer_fields"):
                for spec in config[section]:
                    self.assertIn("relative_xy", spec)
        # Shipped JSON configs match the code configs.
        for filename, factory in (
                ("troyee-desktop-payment.config.json",
                 default_payment_desktop_config),
                ("troyee-desktop-receipt.config.json",
                 default_receipt_desktop_config)):
            shipped = json.loads(
                (VOUCHER_DIR / filename).read_text(encoding="utf-8"))
            self.assertEqual(shipped, factory())

    def test_plan_sequence_and_placeholders(self):
        report = validate_payment(PAYMENT_SIMPLE)
        plan = build_voucher_plan(report["vouchers"],
                                  voucher_type="payment")
        self.assertFalse(plan["ready_for_live"])
        self.assertEqual(plan["vouchers"], 2)
        actions = [x["action"] for x in plan["steps"]]
        self.assertIn("verify_exact_match", actions)
        self.assertIn("verify_net_amount", actions)
        self.assertIn("save_yes", actions)
        self.assertIn("pause_confirm", actions)
        self.assertTrue(any(x.get("placeholder")
                            for x in plan["steps"]))
        self.assertTrue(any("window_rect" in m
                            for m in plan["placeholders_missing"]))
        # Screen order: date, branch verify, Dr ledger+debit,
        # Cr Cash+credit, narration (metadata appended), totals
        # verified before Save.
        typed = [(x["field"], x["value"]) for x in plan["steps"]
                 if x["action"] == "type" and x["invoice_index"] == 0]
        self.assertEqual(typed[0], ("date", "20122026"))
        self.assertIn(("ledger", "Sample Supplier A"), typed)
        self.assertIn(("debit", "5000"), typed)
        self.assertIn(("ledger", "Cash"), typed)
        # Contra amount is auto-filled by Troyee: verify, not typed.
        self.assertNotIn(("credit", "5000"), typed)
        narration = next(v for f, v in typed if f == "narration")
        self.assertIn("Against: PI-101", narration)
        first = [x for x in plan["steps"] if x["invoice_index"] == 0]
        verify_at = next(i for i, x in enumerate(first)
                         if x["action"] == "verify_net_amount")
        save_at = next(i for i, x in enumerate(first)
                       if x.get("section") == "save"
                       and x["action"] == "click")
        self.assertLess(verify_at, save_at)
        totals = {x["field"]: x.get("expected") for x in first
                  if x["action"] == "verify"
                  and x["field"] in ("total_debit", "total_credit")}
        self.assertEqual(totals, {"total_debit": "5000",
                                  "total_credit": "5000"})
        text = format_voucher_plan(plan, report["vouchers"])
        self.assertIn("Voucher 1", text)
        self.assertIn("[CALIBRATION NEEDED]", text)

    def test_receipt_plan_screen_order(self):
        report = validate_receipt(RECEIPT_SIMPLE)
        plan = build_voucher_plan(report["vouchers"],
                                  voucher_type="receipt")
        typed = [(x["field"], x["value"]) for x in plan["steps"]
                 if x["action"] == "type"]
        ledgers = [v for f, v in typed if f == "ledger"]
        self.assertEqual(ledgers, ["Sample Customer A", "Cash"])
        amounts = [(f, v) for f, v in typed
                   if f in ("debit", "credit")]
        # First-line amount typed; contra auto-filled (verify only).
        self.assertEqual(amounts, [("credit", "6000")])


    def test_confirmed_keyboard_sequence_receipt(self):
        # Video-confirmed: date Enter -> ledger list, type+Enter
        # exact select, amount typed, Enter -> contra auto-filled,
        # contra ledger select, Enter -> narration, totals, Save.
        report = validate_receipt(RECEIPT_SIMPLE + [
            dict(RECEIPT_SIMPLE[0], **{"Voucher No": "RV-102"})])
        plan = build_voucher_plan(report["vouchers"],
                                  voucher_type="receipt")
        steps = [x for x in plan["steps"] if x["invoice_index"] == 0]
        seq = [(x["action"], x.get("field", "")) for x in steps
               if x["action"] in ("type", "press", "verify",
                                  "verify_exact_match",
                                  "verify_net_amount", "save_yes",
                                  "pause_confirm")
               and not (x["action"] == "verify"
                        and x.get("field") in ("voucher_no", "branch",
                                               "debit", "credit",
                                               "total_debit",
                                               "total_credit"))]
        self.assertEqual(seq, [
            ("type", "date"), ("press", "date"),
            ("type", "ledger"), ("press", "ledger"),
            ("verify_exact_match", "ledger"),
            ("type", "credit"), ("press", "credit"),
            ("type", "ledger"), ("press", "ledger"),
            ("verify_exact_match", "ledger"),
            ("press", "debit"),
            ("type", "narration"),
            ("verify_net_amount", "net_amount"),
            ("save_yes", ""),
            ("pause_confirm", ""),
        ])
        contra = next(x for x in steps if x["action"] == "verify"
                      and x.get("field") == "debit"
                      and x.get("expected") == "6000")
        self.assertIn("AUTO-FILLED", contra["note"])
        self.assertIn("pause_confirm",
                      [x["action"] for x in plan["steps"]])
        config = default_receipt_desktop_config()
        self.assertFalse(config["click_each_field"])
        self.assertTrue(config["press_next_only_marked"])
        self.assertIn("confirmed", config["workflow_status_note"])
        payment = default_payment_desktop_config()
        self.assertIn("ASSUMED", payment["workflow_status_note"])

    def test_payment_contra_credit_verify_auto(self):
        report = validate_payment(PAYMENT_SIMPLE[:1])
        plan = build_voucher_plan(report["vouchers"],
                                  voucher_type="payment")
        typed = [(x["field"], x["value"]) for x in plan["steps"]
                 if x["action"] == "type"]
        self.assertIn(("debit", "5000"), typed)
        self.assertNotIn(("credit", "5000"), typed)
        contra = next(x for x in plan["steps"]
                      if x["action"] == "verify"
                      and x.get("field") == "credit"
                      and x.get("expected") == "5000")
        self.assertIn("do NOT retype", contra["note"])

    def test_multi_line_voucher_warns_and_blocks_live(self):
        rows = [
            {"Voucher No": "RV-301", "Date": "20/12/2026",
             "Ledger": "Sample Customer A", "Credit": "4000"},
            {"Voucher No": "RV-301", "Date": "20/12/2026",
             "Ledger": "Sample Customer B", "Credit": "2000"},
            {"Voucher No": "RV-301", "Date": "20/12/2026",
             "Ledger": "Cash", "Debit": "6000"},
        ]
        report = validate_receipt(rows)
        self.assertTrue(report["ok"], report["errors"])
        plan = build_voucher_plan(report["vouchers"],
                                  voucher_type="receipt")
        warns = [x for x in plan["steps"] if x["action"] == "warn"]
        self.assertEqual(len(warns), 1)
        self.assertTrue(warns[0]["placeholder"])
        self.assertIn("more than 2", warns[0]["note"])
        self.assertFalse(plan["ready_for_live"])
        self.assertTrue(any("more than 2" in m
                            for m in plan["placeholders_missing"]))
        text = format_voucher_plan(plan, report["vouchers"])
        self.assertIn("WARNING", text)

    def test_live_blocked_without_yes_and_calibration(self):
        report = validate_receipt(RECEIPT_SIMPLE)
        with self.assertRaises(EntryError):
            enter_vouchers(report["vouchers"], target="desktop",
                           voucher_type="receipt", yes=False)
        with self.assertRaises(EntryError):
            enter_vouchers(report["vouchers"], target="desktop",
                           voucher_type="receipt", yes=True)

    def test_checkpoint_per_voucher(self):
        report = validate_payment(PAYMENT_SIMPLE)
        with tempfile.TemporaryDirectory() as tmp:
            checkpoint = Path(tmp) / "checkpoint.json"
            report_csv = Path(tmp) / "report.csv"
            plan_txt = Path(tmp) / "plan.txt"
            first = enter_vouchers(
                report["vouchers"], target="dry-run", output=plan_txt,
                checkpoint_path=checkpoint, report_path=report_csv,
                voucher_type="payment")
            self.assertEqual(first["success"], 2)
            self.assertTrue(plan_txt.read_text(encoding="utf-8"))
            self.assertTrue(report_csv.read_text(encoding="utf-8"))
            second = enter_vouchers(
                report["vouchers"], target="dry-run", output=plan_txt,
                checkpoint_path=checkpoint, report_path=report_csv,
                voucher_type="payment")
            self.assertEqual(second["skipped"], 2)
            self.assertEqual(second["success"], 0)

    def test_cli_payment_and_receipt_plan(self):
        self.assertEqual(main([
            "payment-plan",
            str(VOUCHER_DIR / "payment-vouchers.example.csv"),
            "--config",
            str(VOUCHER_DIR / "troyee-desktop-payment.config.json"),
            "--ledgers-file", str(VOUCHER_DIR / "ledgers.example.txt"),
            "--parties-file", str(VOUCHER_DIR / "parties.example.txt"),
        ]), 0)
        self.assertEqual(main([
            "voucher-plan", "--type", "receipt",
            str(VOUCHER_DIR / "receipt-vouchers.example.csv"),
        ]), 0)
        self.assertEqual(main([
            "validate",
            str(VOUCHER_DIR / "receipt-vouchers-explicit.example.csv"),
            "--entry-type", "receipt",
        ]), 0)

class VoucherListParserTests(unittest.TestCase):
    def test_payment_voucher_list_csv(self):
        path = VOUCHER_DIR / "payment-voucher-list-synthetic.csv"
        result = detect_register(path)
        self.assertEqual(result["format"], "troyee_payment_voucher_list")
        self.assertEqual(result["register_kind"], "payment")
        self.assertTrue(result["is_register"])
        self.assertEqual(result["total_vouchers"], 2)
        self.assertEqual(result["total_lines"], 4)
        self.assertEqual(result["grand_total_computed"], "17000")
        report = validate_payment(result["records"])
        self.assertTrue(report["ok"], report["errors"])
        first = report["vouchers"][0]
        # Narration repeated per export row is deduped to the voucher.
        self.assertEqual(first["narration"],
                         "Payment against sample purchase")
        self.assertEqual(
            [(l["ledger"], l["debit"], l["credit"])
             for l in first["lines"]],
            [("Sample Supplier A", "5000", ""), ("Cash", "", "5000")])

    def test_receipt_voucher_list_report(self):
        path = VOUCHER_DIR / "receipt-voucher-list-synthetic.csv"
        result = parse_voucher_list_rows(read_spreadsheet_rows(path))
        self.assertEqual(result["format"], "troyee_receipt_voucher_list")
        self.assertEqual(result["register_kind"], "receipt")
        self.assertEqual(result["total_vouchers"], 2)
        self.assertEqual(result["grand_total_computed"], "13500")
        self.assertEqual(result["report_grand_total"], "13500")
        self.assertEqual(result["warnings"], [])
        report = validate_receipt(result["records"])
        self.assertTrue(report["ok"], report["errors"])
        first = report["vouchers"][0]
        self.assertEqual(first["narration"], "")  # export has none
        self.assertEqual(
            [(l["ledger"], l["debit"], l["credit"])
             for l in first["lines"]],
            [("Sample Customer A", "", "6000"), ("Cash", "6000", "")])

    def test_voucher_list_reentry_guard(self):
        for filename in ("payment-voucher-list-synthetic.csv",
                         "receipt-voucher-list-synthetic.csv"):
            _records, meta = read_document_with_meta(VOUCHER_DIR / filename)
            self.assertTrue(meta["is_register"], filename)
            self.assertIn(meta["register_kind"], ("payment", "receipt"))
            # Entry blocked without the explicit override flag.
            self.assertEqual(main([
                "enter", str(VOUCHER_DIR / filename),
                "--target", "dry-run", "--yes"]), 2, filename)
            # Plan-only inspection is allowed.
            self.assertEqual(main([
                "enter", str(VOUCHER_DIR / filename),
                "--target", "dry-run", "--plan-only"]), 0, filename)

    def test_csv_export_headers_aliases(self):
        # Raw export headers canonicalize without the register parser:
        # Particulars is the ledger, Transaction_Date the date.
        rows = [
            {"Voucher_No": "PV#000201", "Transaction_Date": "20/12/2026",
             "Voucher_Type": "Payment", "Particulars": "Office Rent",
             "Description": "", "Debit_Amount": "1000",
             "Credit_Amount": "0", "Narration": "Sample rent"},
            {"Voucher_No": "PV#000201", "Transaction_Date": "20/12/2026",
             "Voucher_Type": "Payment", "Particulars": "Cash",
             "Description": "", "Debit_Amount": "0",
             "Credit_Amount": "1000", "Narration": "Sample rent"},
        ]
        report = validate_payment(rows)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["vouchers"][0]["party"], "Office Rent")

    def test_metadata_appended_to_narration(self):
        rows = [{"Voucher No": "PV-401", "Date": "20/12/2026",
                 "Party": "Sample Supplier A",
                 "Cash/Bank Ledger": "Bank - Sample",
                 "Payment Mode": "Cheque", "Cheque No": "CHQ-001",
                 "Cheque Date": "20/12/2026", "Bank Name": "Sample Bank",
                 "Amount": "5000", "Narration": "Sample payment",
                 "Against Invoice": "PI-401",
                 "Allocated Amount": "5000"}]
        report = validate_payment(rows)
        self.assertTrue(report["ok"], report["errors"])
        voucher = report["vouchers"][0]
        self.assertEqual(voucher["narration"], "Sample payment")
        self.assertEqual(
            voucher["effective_narration"],
            "Sample payment | Cheque | Cheque No: CHQ-001 | "
            "Cheque Date: 2026-12-20 | Bank: Sample Bank | "
            "Against: PI-401")
        plan = build_voucher_plan(report["vouchers"],
                                  voucher_type="payment")
        typed = [x["value"] for x in plan["steps"]
                 if x["action"] == "type" and x["field"] == "narration"]
        self.assertEqual(typed, [voucher["effective_narration"]])
        # Config flag off: plain narration is typed instead.
        plan = build_voucher_plan(
            report["vouchers"],
            {"append_metadata_to_narration": False},
            voucher_type="payment")
        typed = [x["value"] for x in plan["steps"]
                 if x["action"] == "type" and x["field"] == "narration"]
        self.assertEqual(typed, ["Sample payment"])
        # Already-present metadata is not repeated.
        rows[0]["Narration"] = "Sample payment | Cheque No: CHQ-001"
        voucher = validate_payment(rows)["vouchers"][0]
        self.assertEqual(
            voucher["effective_narration"].count("CHQ-001"), 1)


JOURNAL_EXPLICIT = [
    {"Voucher No": "JV-101", "Date": "20/12/2026",
     "Ledger": "Depreciation Expense", "Debit": "5000",
     "Narration": "Monthly depreciation adjustment"},
    {"Voucher No": "JV-101", "Date": "20/12/2026",
     "Ledger": "Accumulated Depreciation", "Credit": "5000"},
    # Cr line first in source: journal keeps source order.
    {"Voucher No": "JV-102", "Date": "21/12/2026",
     "Ledger": "Prepaid Rent", "Credit": "12000",
     "Narration": "Rent prepaid adjustment"},
    {"Voucher No": "JV-102", "Date": "21/12/2026",
     "Ledger": "Rent Expense", "Debit": "12000"},
]
JOURNAL_AMOUNT_DR_CR = [
    {"Voucher No": "JV-201", "Date": "22/12/2026",
     "Ledger": "Salary Expense", "Amount": "80000", "Dr/Cr": "Dr",
     "Narration": "Month-end accruals"},
    {"Voucher No": "JV-201", "Date": "22/12/2026",
     "Ledger": "Rent Expense", "Amount": "15000", "Dr/Cr": "Debit"},
    {"Voucher No": "JV-201", "Date": "22/12/2026",
     "Ledger": "Salary Payable", "Amount": "80000", "Dr/Cr": "Cr"},
    {"Voucher No": "JV-201", "Date": "22/12/2026",
     "Ledger": "Rent Payable", "Amount": "15000", "Dr/Cr": "Credit"},
]


class JournalValidationTests(unittest.TestCase):
    def test_explicit_grouping_source_order(self):
        report = validate_journal(JOURNAL_EXPLICIT)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["entry_type"], "journal")
        self.assertEqual(report["total_vouchers"], 2)
        self.assertEqual(report["grand_total"], "17000")
        self.assertEqual(report["total_debit"], report["total_credit"])
        second = report["vouchers"][1]
        # No Dr-first sorting for journal: Cr line stays first.
        self.assertEqual(
            [(l["ledger"], l["debit"], l["credit"], l["dr_cr"])
             for l in second["lines"]],
            [("Prepaid Rent", "", "12000", "Cr"),
             ("Rent Expense", "12000", "", "Dr")])
        grouped = group_vouchers(JOURNAL_EXPLICIT,
                                 voucher_type="journal")
        self.assertEqual([len(v["lines"]) for v in grouped], [2, 2])

    def test_amount_dr_cr_indicator_style(self):
        report = validate_journal(JOURNAL_AMOUNT_DR_CR)
        self.assertTrue(report["ok"], report["errors"])
        voucher = report["vouchers"][0]
        self.assertEqual(voucher["expected_total"], "95000")
        self.assertEqual(
            [(l["ledger"], l["debit"], l["credit"])
             for l in voucher["lines"]],
            [("Salary Expense", "80000", ""),
             ("Rent Expense", "15000", ""),
             ("Salary Payable", "", "80000"),
             ("Rent Payable", "", "15000")])
        # Type column in the file also selects journal.
        rows = [dict(r, **{"Voucher Type": "Journal Voucher"})
                for r in JOURNAL_EXPLICIT]
        report = validate_vouchers(rows)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["entry_type"], "journal")

    def test_unbalanced_missing_side_and_bad_indicator(self):
        rows = [
            {"Voucher No": "JV-901", "Date": "20/12/2026",
             "Ledger": "Depreciation Expense", "Debit": "5000"},
            {"Voucher No": "JV-901", "Date": "20/12/2026",
             "Ledger": "Accumulated Depreciation", "Credit": "4500"},
            {"Voucher No": "JV-902", "Date": "21/12/2026",
             "Ledger": "Rent Expense", "Debit": "12000"},
            {"Voucher No": "JV-903", "Date": "21/12/2026",
             "Ledger": "Rent Payable", "Amount": "1000",
             "Dr/Cr": "sideways"},
            {"Voucher No": "JV-904", "Date": "21/12/2026",
             "Ledger": "Rent Payable", "Amount": "1000"},
        ]
        report = validate_journal(rows)
        self.assertFalse(report["ok"])
        error_kinds = kinds(report["errors"])
        self.assertIn("unbalanced_voucher", error_kinds)
        self.assertIn("missing_credit_line", error_kinds)
        self.assertIn("bad_dr_cr", error_kinds)
        self.assertIn("missing_dr_cr", error_kinds)
        bad = read_document(VOUCHER_DIR / "journal-vouchers-bad.example.csv")
        report = validate_journal(bad)
        self.assertFalse(report["ok"])
        self.assertIn("unbalanced_voucher", kinds(report["errors"]))
        self.assertIn("missing_credit_line", kinds(report["errors"]))

    def test_duplicate_conflict_blank_and_unknown(self):
        rows = JOURNAL_EXPLICIT[:2] + [
            {"Voucher No": "JV-103", "Date": "22/12/2026",
             "Ledger": "Rent Expense", "Debit": "1000"},
            {"Voucher No": "JV-103", "Date": "23/12/2026",
             "Ledger": "Rent Payable", "Credit": "1000"},
        ] + JOURNAL_EXPLICIT[:2]
        report = validate_journal(
            rows, known_ledgers=["Depreciation Expense",
                                 "Accumulated Depreciation",
                                 "Rent Expense"])
        self.assertFalse(report["ok"])
        self.assertIn("duplicate_voucher", kinds(report["errors"]))
        self.assertIn("conflicting_date", kinds(report["errors"]))
        self.assertIn("unknown_ledger", kinds(report["warnings"]))
        rows = [{"Voucher No": "JV-104", "Date": "not-a-date",
                 "Ledger": "", "Debit": "100"},
                {"Voucher No": "JV-104", "Date": "not-a-date",
                 "Ledger": "Rent Payable", "Credit": "100"}]
        report = validate_journal(rows)
        self.assertIn("bad_date", kinds(report["errors"]))
        self.assertIn("missing_ledger", kinds(report["errors"]))

    def test_same_ledger_both_sides_and_cash_bank_warnings(self):
        rows = [
            {"Voucher No": "JV-105", "Date": "20/12/2026",
             "Ledger": "Office Rent", "Debit": "2000"},
            {"Voucher No": "JV-105", "Date": "20/12/2026",
             "Ledger": "Office Rent", "Credit": "500"},
            {"Voucher No": "JV-105", "Date": "20/12/2026",
             "Ledger": "Cash", "Credit": "1500"},
        ]
        report = validate_journal(rows)
        # Warnings only: the voucher itself balances.
        self.assertTrue(report["ok"], report["errors"])
        warning_kinds = kinds(report["warnings"])
        self.assertIn("same_ledger_both_sides", warning_kinds)
        self.assertIn("cash_bank_in_journal", warning_kinds)

    def test_accounting_delegate_journal(self):
        report = validate_accounting(JOURNAL_EXPLICIT,
                                     entry_type="journal")
        self.assertEqual(report["entry_type"], "journal")
        self.assertIn("total_vouchers", report)
        text = format_accounting_report(report)
        self.assertIn("Journal voucher check", text)


class JournalPlanTests(unittest.TestCase):
    def test_config_from_screen(self):
        config = default_journal_desktop_config()
        self.assertNotIn("_PLACEHOLDER", config)
        self.assertIn("v1.0.0", config["_about"])
        self.assertIn("Add/Edit", config["_about"])
        self.assertEqual(config["entry_type"], "journal")
        self.assertTrue(config["_confirmed_workflow"])
        self.assertTrue(any("preset" in w and "Dr" in w
                            for w in config["_confirmed_workflow"]))
        # 2-line keyboard flow is video-confirmed (v0.6.2): no
        # assumed-workflow block; only >2-line Dr/Cr choice and
        # Save/post-save remain assumptions.
        self.assertNotIn("_assumed_workflow", config)
        self.assertTrue(any("AUTO-FILLED" in w
                            for w in config["_confirmed_workflow"]))
        self.assertTrue(any("Dr/Cr" in a
                            for a in config["_assumptions_to_verify"]))
        self.assertFalse(any("keyboard flow itself" in a
                             for a in config["_assumptions_to_verify"]))
        self.assertIn("confirmed Journal video",
                      config["workflow_status_note"])
        self.assertIn("ASSUMED", config["workflow_status_note"])
        self.assertIsNone(config["window_rect"])
        self.assertIsNotNone(config["first_field_relative_xy"])
        self.assertIsNone(config["save_xy"])
        self.assertIsNotNone(config["save_relative_xy"])
        self.assertIsNotNone(
            config["save_yes_dialog"]["yes_relative_xy"])
        self.assertIsNone(config["exact_match_verification"])
        self.assertIsNone(config["net_amount_verification"])
        self.assertEqual(config["warn_if_lines_gt"], 2)
        header = [x["field"] for x in config["header_fields"]]
        self.assertEqual(header, ["voucher_no", "date", "branch"])
        self.assertIn("JV#", config["header_fields"][0]["note"])
        line = [x["field"] for x in config["line_fields"]]
        self.assertEqual(line, ["ledger", "debit", "credit"])
        for section in ("header_fields", "line_fields",
                        "footer_fields"):
            for spec in config[section]:
                # Dialog-layout estimates, marked approximate in
                # _about; calibration still TODO.
                self.assertIsNotNone(spec["relative_xy"], spec)
        shipped = json.loads(
            (VOUCHER_DIR / "troyee-desktop-journal.config.json")
            .read_text(encoding="utf-8"))
        self.assertEqual(shipped, config)

    def test_plan_two_line_contra_verify_placeholders(self):
        report = validate_journal(JOURNAL_EXPLICIT[:2] + [
            dict(JOURNAL_EXPLICIT[0], **{"Voucher No": "JV-106"}),
            dict(JOURNAL_EXPLICIT[1], **{"Voucher No": "JV-106"})])
        plan = build_voucher_plan(report["vouchers"],
                                  voucher_type="journal")
        self.assertFalse(plan["ready_for_live"])
        self.assertEqual(plan["vouchers"], 2)
        actions = [x["action"] for x in plan["steps"]]
        for expected in ("verify_exact_match", "verify_net_amount",
                         "save_yes", "pause_confirm"):
            self.assertIn(expected, actions)
        self.assertTrue(any(x.get("placeholder")
                            for x in plan["steps"]))
        typed = [(x["field"], x["value"]) for x in plan["steps"]
                 if x["action"] == "type" and x["invoice_index"] == 0]
        self.assertEqual(typed[0], ("date", "20122026"))
        # Dr amount typed; 2-line Cr contra amount auto-filled
        # (confirmed Journal video): verify only, not retyped.
        self.assertIn(("debit", "5000"), typed)
        self.assertNotIn(("credit", "5000"), typed)
        first = [x for x in plan["steps"] if x["invoice_index"] == 0]
        contra = [x for x in first if x["action"] == "verify"
                  and x["field"] == "credit"
                  and x.get("expected") == "5000"]
        self.assertEqual(len(contra), 1)
        self.assertIn("AUTO-FILLED", contra[0]["note"])
        verify_at = next(i for i, x in enumerate(first)
                         if x["action"] == "verify_net_amount")
        save_at = next(i for i, x in enumerate(first)
                       if x.get("section") == "save"
                       and x["action"] == "todo")
        self.assertLess(verify_at, save_at)
        text = format_voucher_plan(plan, report["vouchers"])
        self.assertIn("Voucher 1", text)
        self.assertIn("[CALIBRATION NEEDED]", text)
        self.assertIn("ASSUMED", text)

    def test_plan_reorders_interleaved_lines_dr_first(self):
        # Source Cr line first (JOURNAL_EXPLICIT voucher 2):
        # validation keeps source order, plan enters Dr first.
        report = validate_journal(JOURNAL_EXPLICIT[2:])
        self.assertEqual(report["vouchers"][0]["lines"][0]["ledger"],
                         "Prepaid Rent")
        plan = build_voucher_plan(report["vouchers"],
                                  voucher_type="journal")
        typed_ledgers = [x["value"] for x in plan["steps"]
                         if x["action"] == "type"
                         and x["field"] == "ledger"]
        self.assertEqual(typed_ledgers,
                         ["Rent Expense", "Prepaid Rent"])
        notes = " ".join(x.get("note", "") for x in plan["steps"])
        self.assertIn("reordered", notes)
        self.assertIn("Dr lines first", notes)

    def test_multi_line_journal_warns_and_blocks_live(self):
        report = validate_journal(JOURNAL_AMOUNT_DR_CR)
        plan = build_voucher_plan(report["vouchers"],
                                  voucher_type="journal")
        warns = [x for x in plan["steps"] if x["action"] == "warn"]
        self.assertEqual(len(warns), 1)
        self.assertTrue(warns[0]["placeholder"])
        self.assertIn("more than 2", warns[0]["note"])
        self.assertFalse(plan["ready_for_live"])
        self.assertTrue(any("more than 2" in m
                            for m in plan["placeholders_missing"]))

    def test_live_blocked_and_checkpoint(self):
        report = validate_journal(JOURNAL_EXPLICIT)
        with self.assertRaises(EntryError):
            enter_vouchers(report["vouchers"], target="desktop",
                           voucher_type="journal", yes=False)
        with self.assertRaises(EntryError):
            enter_vouchers(report["vouchers"], target="desktop",
                           voucher_type="journal", yes=True)
        with tempfile.TemporaryDirectory() as tmp:
            checkpoint = Path(tmp) / "checkpoint.json"
            report_csv = Path(tmp) / "report.csv"
            plan_txt = Path(tmp) / "plan.txt"
            first = enter_vouchers(
                report["vouchers"], target="dry-run", output=plan_txt,
                checkpoint_path=checkpoint, report_path=report_csv,
                voucher_type="journal")
            self.assertEqual(first["success"], 2)
            second = enter_vouchers(
                report["vouchers"], target="dry-run", output=plan_txt,
                checkpoint_path=checkpoint, report_path=report_csv,
                voucher_type="journal")
            self.assertEqual(second["skipped"], 2)
            self.assertEqual(second["success"], 0)

    def test_cli_journal_plan_and_validate(self):
        self.assertEqual(main([
            "journal-plan",
            str(VOUCHER_DIR / "journal-vouchers.example.csv"),
            "--config",
            str(VOUCHER_DIR / "troyee-desktop-journal.config.json"),
            "--ledgers-file", str(VOUCHER_DIR / "ledgers.example.txt"),
        ]), 0)
        self.assertEqual(main([
            "voucher-plan", "--type", "journal",
            str(VOUCHER_DIR / "journal-vouchers-multiline.example.csv"),
        ]), 0)
        self.assertEqual(main([
            "validate",
            str(VOUCHER_DIR / "journal-vouchers.example.csv"),
            "--entry-type", "journal",
        ]), 0)
        self.assertEqual(main([
            "enter", str(VOUCHER_DIR / "journal-vouchers.example.csv"),
            "--entry-type", "journal", "--target", "dry-run",
            "--plan-only",
            "--config",
            str(VOUCHER_DIR / "troyee-desktop-journal.config.json"),
        ]), 0)


class JournalVoucherListParserTests(unittest.TestCase):
    def test_journal_voucher_list_report(self):
        path = VOUCHER_DIR / "journal-voucher-list-synthetic.csv"
        result = detect_register(path)
        self.assertEqual(result["format"],
                         "troyee_journal_voucher_list")
        self.assertEqual(result["register_kind"], "journal")
        self.assertTrue(result["is_register"])
        self.assertEqual(result["total_vouchers"], 2)
        self.assertEqual(result["total_lines"], 6)
        self.assertEqual(result["grand_total_computed"], "100000")
        self.assertEqual(result["report_grand_total"], "100000")
        report = validate_journal(result["records"])
        self.assertTrue(report["ok"], report["errors"])
        second = report["vouchers"][1]
        self.assertEqual(len(second["lines"]), 4)
        self.assertEqual(second["expected_total"], "95000")

    def test_journal_voucher_list_with_narration(self):
        # "Voucher List With Narration" variant: 5-column header,
        # data shifted left into 3 columns, "Narration :" row per
        # voucher (text in column 2, may be blank), Grand Total
        # with both Debit and Credit filled.
        path = (VOUCHER_DIR
                / "journal-voucher-list-narration-synthetic.csv")
        result = detect_register(path)
        self.assertEqual(result["format"],
                         "troyee_journal_voucher_list")
        self.assertEqual(result["register_kind"], "journal")
        self.assertTrue(result["is_register"])
        self.assertEqual(result["total_vouchers"], 2)
        self.assertEqual(result["total_lines"], 6)
        self.assertEqual(result["grand_total_computed"], "100000")
        self.assertEqual(result["report_grand_total"], "100000")
        self.assertEqual(result["warnings"], [])
        first, second = result["vouchers"]
        self.assertEqual(first["narration"],
                         "Monthly depreciation adjustment")
        self.assertEqual(first["total_debit"], "5000")
        self.assertEqual(first["total_credit"], "5000")
        self.assertEqual(second["narration"], "")
        self.assertEqual(second["total_debit"], "95000")
        self.assertEqual(second["total_credit"], "95000")
        report = validate_journal(result["records"])
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["vouchers"][0]["narration"],
                         "Monthly depreciation adjustment")
        # Re-entry guard applies to the narration variant too.
        _records, meta = read_document_with_meta(path)
        self.assertTrue(meta["is_register"])
        self.assertEqual(main([
            "enter", str(path), "--target", "dry-run", "--yes"]), 2)
        self.assertEqual(main([
            "enter", str(path), "--target", "dry-run",
            "--plan-only"]), 0)

    def test_journal_voucher_list_csv_and_guard(self):
        rows = [
            ["Voucher_No", "Transaction_Date", "Voucher_Type",
             "Particulars", "Description", "Debit_Amount",
             "Credit_Amount", "Narration"],
            ["JV#900201", "20/12/2026", "Journal",
             "Depreciation Expense", "", "5000", "0",
             "Monthly depreciation"],
            ["JV#900201", "20/12/2026", "Journal",
             "Accumulated Depreciation", "", "0", "5000",
             "Monthly depreciation"],
        ]
        result = parse_voucher_list_rows(rows)
        self.assertEqual(result["format"],
                         "troyee_journal_voucher_list")
        self.assertEqual(result["register_kind"], "journal")
        report = validate_journal(result["records"])
        self.assertTrue(report["ok"], report["errors"])
        # Re-entry guard on the report fixture.
        path = VOUCHER_DIR / "journal-voucher-list-synthetic.csv"
        _records, meta = read_document_with_meta(path)
        self.assertTrue(meta["is_register"])
        self.assertEqual(meta["register_kind"], "journal")
        self.assertEqual(main([
            "enter", str(path), "--target", "dry-run", "--yes"]), 2)
        self.assertEqual(main([
            "enter", str(path), "--target", "dry-run",
            "--plan-only"]), 0)


CONTRA_SIMPLE = [
    {"Voucher No": "CV-101", "Date": "20/12/2026",
     "From Ledger": "Cash", "To Ledger": "Bank - Sample",
     "Amount": "50000", "Transfer Type": "Deposit",
     "Narration": "Cash deposited to bank"},
    {"Voucher No": "CV-102", "Date": "21/12/2026",
     "From Ledger": "Bank - Sample", "To Ledger": "Cash",
     "Amount": "20000", "Transfer Type": "Withdrawal"},
    {"Voucher No": "CV-103", "Date": "22/12/2026",
     "From Ledger": "Bank - Sample", "To Ledger": "Bank - Sample B",
     "Amount": "30000", "Transfer Type": "Bank Transfer",
     "Payment Mode": "Cheque", "Cheque No": "CHEQUE-101",
     "Narration": "Transfer between bank accounts"},
]
CONTRA_TYPES = {"Cash": "cash", "Bank - Sample": "bank",
                "Bank - Sample B": "bank", "Office Rent": "expense"}


class ContraValidationTests(unittest.TestCase):
    def test_simple_from_to_directions(self):
        report = validate_contra(CONTRA_SIMPLE,
                                 known_ledger_types=CONTRA_TYPES)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["entry_type"], "contra")
        self.assertEqual(report["total_vouchers"], 3)
        self.assertEqual(report["grand_total"], "100000")
        self.assertEqual(report["total_debit"], report["total_credit"])
        deposit, withdrawal, transfer = report["vouchers"]
        # Deposit Dr Bank / Cr Cash; withdrawal Dr Cash / Cr Bank;
        # bank-to-bank Dr Bank2 / Cr Bank1.
        self.assertEqual(
            [(l["ledger"], l["debit"], l["credit"])
             for l in deposit["lines"]],
            [("Bank - Sample", "50000", ""), ("Cash", "", "50000")])
        self.assertEqual(deposit["transfer_type"], "deposit")
        self.assertEqual(
            [(l["ledger"], l["debit"], l["credit"])
             for l in withdrawal["lines"]],
            [("Cash", "20000", ""), ("Bank - Sample", "", "20000")])
        self.assertEqual(withdrawal["transfer_type"], "withdrawal")
        self.assertEqual(
            [(l["ledger"], l["debit"], l["credit"])
             for l in transfer["lines"]],
            [("Bank - Sample B", "30000", ""),
             ("Bank - Sample", "", "30000")])
        self.assertEqual(transfer["transfer_type"], "bank_transfer")
        # Cheque metadata rides in the narration (no screen field).
        self.assertIn("Cheque No: CHEQUE-101",
                      transfer["effective_narration"])

    def test_transfer_type_derivation_cash_default(self):
        rows = [
            {"Voucher No": "CV-104", "Date": "22/12/2026",
             "Transfer Type": "Deposit",
             "Cash/Bank Ledger": "Bank - Sample", "Amount": "15000"},
            {"Voucher No": "CV-105", "Date": "22/12/2026",
             "Transfer Type": "Withdrawal", "Ledger": "Bank - Sample",
             "Amount": "7000"},
        ]
        report = validate_contra(rows, known_ledger_types=CONTRA_TYPES)
        self.assertTrue(report["ok"], report["errors"])
        self.assertIn("cash_ledger_assumed", kinds(report["warnings"]))
        deposit, withdrawal = report["vouchers"]
        self.assertEqual(
            [(l["ledger"], l["debit"], l["credit"])
             for l in deposit["lines"]],
            [("Bank - Sample", "15000", ""), ("Cash", "", "15000")])
        self.assertEqual(
            [(l["ledger"], l["debit"], l["credit"])
             for l in withdrawal["lines"]],
            [("Cash", "7000", ""), ("Bank - Sample", "", "7000")])

    def test_explicit_and_amount_dr_cr_styles(self):
        rows = [
            {"Voucher No": "CV-201", "Date": "20/12/2026",
             "Ledger": "Bank - Sample", "Debit": "50000"},
            {"Voucher No": "CV-201", "Date": "20/12/2026",
             "Ledger": "Cash", "Credit": "50000"},
            {"Voucher No": "CV-202", "Date": "21/12/2026",
             "Ledger": "Cash", "Amount": "20000", "Dr/Cr": "Dr"},
            {"Voucher No": "CV-202", "Date": "21/12/2026",
             "Ledger": "Bank - Sample", "Amount": "20000",
             "Dr/Cr": "Cr"},
        ]
        report = validate_contra(rows, known_ledger_types=CONTRA_TYPES)
        self.assertTrue(report["ok"], report["errors"])
        # Transfer kind derived from the Dr/Cr cash/bank pair.
        self.assertEqual(report["vouchers"][0]["transfer_type"],
                         "deposit")
        self.assertEqual(report["vouchers"][1]["transfer_type"],
                         "withdrawal")
        # Type column in the file also selects contra.
        typed = [dict(r, **{"Voucher Type": "Contra Voucher"})
                 for r in CONTRA_SIMPLE]
        report = validate_vouchers(typed,
                                   known_ledger_types=CONTRA_TYPES)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["entry_type"], "contra")

    def test_cash_bank_type_rules(self):
        rows = [
            {"Voucher No": "CV-301", "Date": "20/12/2026",
             "From Ledger": "Cash", "To Ledger": "Office Rent",
             "Amount": "3000"},
            {"Voucher No": "CV-302", "Date": "20/12/2026",
             "From Ledger": "Cash", "To Ledger": "Sample Account",
             "Amount": "3000"},
        ]
        # Master type says expense -> hard error; unknown type with
        # an unconfirmable name -> warning only ("Sample Account"
        # passes the heuristic via the trailing "account").
        report = validate_contra(rows, known_ledger_types=CONTRA_TYPES)
        self.assertFalse(report["ok"])
        self.assertIn("non_cash_bank_ledger", kinds(report["errors"]))
        rows[1]["To Ledger"] = "Sample Wallet"
        report = validate_contra(rows[1:],
                                 known_ledger_types=CONTRA_TYPES)
        self.assertTrue(report["ok"], report["errors"])
        self.assertIn("unconfirmed_cash_bank_ledger",
                      kinds(report["warnings"]))
        # Without master types the expense ledger only warns.
        report = validate_contra(rows[:1])
        self.assertTrue(report["ok"], report["errors"])
        self.assertIn("unconfirmed_cash_bank_ledger",
                      kinds(report["warnings"]))

    def test_errors_duplicate_and_missing(self):
        rows = [
            {"Voucher No": "CV-901", "Date": "20/12/2026",
             "From Ledger": "Cash", "To Ledger": "Cash",
             "Amount": "5000"},
            {"Voucher No": "CV-902", "Date": "21/12/2026",
             "Ledger": "Bank - Sample", "Debit": "5000"},
            {"Voucher No": "CV-902", "Date": "21/12/2026",
             "Ledger": "Cash", "Credit": "4500"},
            {"Voucher No": "CV-903", "Date": "21/12/2026",
             "Amount": "1000", "Transfer Type": "sideways"},
            {"Voucher No": "CV-904", "Date": "21/12/2026",
             "Ledger": "Cash", "Debit": "1000"},
        ] + CONTRA_SIMPLE[:1] + [
            {"Voucher No": "CV-905", "Date": "22/12/2026",
             "From Ledger": "Cash", "To Ledger": "Bank - Sample",
             "Amount": "1000"},
        ] + CONTRA_SIMPLE[:1]
        report = validate_contra(rows, known_ledger_types=CONTRA_TYPES)
        self.assertFalse(report["ok"])
        error_kinds = kinds(report["errors"])
        # Same ledger both sides is an ERROR for contra (journal
        # only warns).
        self.assertIn("same_ledger_both_sides", error_kinds)
        self.assertIn("unbalanced_voucher", error_kinds)
        self.assertIn("missing_from_to_ledger", error_kinds)
        self.assertIn("missing_credit_line", error_kinds)
        self.assertIn("duplicate_voucher", error_kinds)
        self.assertIn("unknown_transfer_type",
                      kinds(report["warnings"]))
        bad = read_document(VOUCHER_DIR / "contra-vouchers-bad.example.csv")
        report = validate_contra(bad, known_ledger_types=CONTRA_TYPES)
        self.assertFalse(report["ok"])
        self.assertIn("same_ledger_both_sides", kinds(report["errors"]))
        self.assertIn("non_cash_bank_ledger", kinds(report["errors"]))

    def test_accounting_delegate_contra(self):
        report = validate_accounting(CONTRA_SIMPLE, entry_type="contra")
        self.assertEqual(report["entry_type"], "contra")
        self.assertIn("total_vouchers", report)
        text = format_accounting_report(report)
        self.assertIn("Contra voucher check", text)
        self.assertIn("transfer=deposit", text)


class ContraPlanTests(unittest.TestCase):
    def test_config_from_screen(self):
        # Screen confirmed by Add + filled screenshots (v1.0.0):
        # title Contra, CV# auto, first line preset Cr (From),
        # second Dr (To). Keyboard flow still ASSUMED from the
        # Receipt/Journal videos (no Contra video yet).
        config = default_contra_desktop_config()
        self.assertNotIn("_PLACEHOLDER", config)
        self.assertIn("v1.0.0", config["_about"])
        self.assertIn("screenshots", config["_about"])
        self.assertEqual(config["entry_type"], "contra")
        self.assertTrue(config["_confirmed_workflow"])
        self.assertTrue(any("preset" in w and "Cr" in w
                            for w in config["_confirmed_workflow"]))
        self.assertTrue(any("CV#" in w
                            for w in config["_confirmed_workflow"]))
        self.assertTrue(config["_assumed_workflow"])
        self.assertTrue(any("keyboard flow" in a
                            for a in config["_assumptions_to_verify"]))
        self.assertFalse(any("CV#?" in a
                             for a in config["_assumptions_to_verify"]))
        self.assertIn("confirmed by screenshots",
                      config["workflow_status_note"])
        self.assertIn("ASSUMED", config["workflow_status_note"])
        self.assertIsNone(config["window_rect"])
        self.assertIsNotNone(config["first_field_relative_xy"])
        self.assertIsNone(config["save_xy"])
        self.assertIsNotNone(config["save_relative_xy"])
        self.assertIsNotNone(
            config["save_yes_dialog"]["yes_relative_xy"])
        self.assertIsNone(config["exact_match_verification"])
        self.assertIsNone(config["net_amount_verification"])
        self.assertEqual(config["warn_if_lines_gt"], 2)
        header = [x["field"] for x in config["header_fields"]]
        self.assertEqual(header, ["voucher_no", "date", "branch"])
        self.assertIn("CV#", config["header_fields"][0]["note"])
        line = [x["field"] for x in config["line_fields"]]
        self.assertEqual(line, ["ledger", "debit", "credit"])
        for section in ("header_fields", "line_fields",
                        "footer_fields"):
            for spec in config[section]:
                # Dialog-layout estimates, marked approximate in
                # _about; calibration still TODO.
                self.assertIsNotNone(spec["relative_xy"], spec)
        # Future-proofing slots: fill in later, no code change.
        self.assertEqual(config["bank_ledgers_to_add"], [])
        self.assertIn("bank", config["_bank_ledgers_note"])
        self.assertEqual(set(config["narration_patterns"]),
                         {"deposit", "withdrawal", "bank_transfer"})
        self.assertTrue(any("bank ledger" in a
                            for a in config["_add_later"]))
        self.assertTrue(any("export" in a
                            for a in config["_add_later"]))
        self.assertTrue(any("video" in a
                            for a in config["_add_later"]))
        shipped = json.loads(
            (VOUCHER_DIR / "troyee-desktop-contra.config.json")
            .read_text(encoding="utf-8"))
        self.assertEqual(shipped, config)

    def test_plan_two_line_cr_first_contra_verify_placeholders(self):
        report = validate_contra(CONTRA_SIMPLE[:2],
                                 known_ledger_types=CONTRA_TYPES)
        plan = build_voucher_plan(report["vouchers"],
                                  voucher_type="contra")
        self.assertFalse(plan["ready_for_live"])
        self.assertEqual(plan["vouchers"], 2)
        actions = [x["action"] for x in plan["steps"]]
        for expected in ("verify_exact_match", "verify_net_amount",
                         "save_yes", "pause_confirm"):
            self.assertIn(expected, actions)
        self.assertTrue(any(x.get("placeholder")
                            for x in plan["steps"]))
        # Deposit: plan enters Cr From (Cash) FIRST with the
        # amount typed in Credit; Dr To (bank) contra amount is
        # assumed auto-filled: verify only, not retyped.
        typed = [(x["field"], x["value"]) for x in plan["steps"]
                 if x["action"] == "type" and x["invoice_index"] == 0]
        self.assertEqual(typed[0], ("date", "20122026"))
        ledgers = [v for f, v in typed if f == "ledger"]
        self.assertEqual(ledgers, ["Cash", "Bank - Sample"])
        self.assertIn(("credit", "50000"), typed)
        self.assertNotIn(("debit", "50000"), typed)
        first = [x for x in plan["steps"] if x["invoice_index"] == 0]
        contra = [x for x in first if x["action"] == "verify"
                  and x["field"] == "debit"
                  and x.get("expected") == "50000"]
        self.assertEqual(len(contra), 1)
        self.assertIn("AUTO-FILLED", contra[0]["note"])
        self.assertIn("ASSUMED", contra[0]["note"])
        self.assertIn("Cr line", contra[0]["note"])
        # Derived lines were Dr-then-Cr; plan notes the reorder.
        self.assertTrue(any("reordered them Cr lines first"
                            in (x.get("note") or "") for x in first))
        # Withdrawal: Cr From is the bank, Dr To is Cash.
        typed2 = [(x["field"], x["value"]) for x in plan["steps"]
                  if x["action"] == "type" and x["invoice_index"] == 1]
        self.assertEqual([v for f, v in typed2 if f == "ledger"],
                         ["Bank - Sample", "Cash"])
        self.assertIn(("credit", "20000"), typed2)
        self.assertNotIn(("debit", "20000"), typed2)
        verify_at = next(i for i, x in enumerate(first)
                         if x["action"] == "verify_net_amount")
        save_at = next(i for i, x in enumerate(first)
                       if x.get("section") == "save"
                       and x["action"] == "todo")
        self.assertLess(verify_at, save_at)
        text = format_voucher_plan(plan, report["vouchers"])
        self.assertIn("Voucher 1", text)
        self.assertIn("[CALIBRATION NEEDED]", text)
        self.assertIn("ASSUMED", text)

    def test_plan_explicit_lines_reordered_cr_first(self):
        # Explicit source Dr line first: validation keeps source
        # order, plan enters Cr (From) first to match the screen.
        rows = [
            {"Voucher No": "CV-201", "Date": "20/12/2026",
             "Ledger": "Bank - Sample", "Debit": "50000"},
            {"Voucher No": "CV-201", "Date": "20/12/2026",
             "Ledger": "Cash", "Credit": "50000"},
        ]
        report = validate_contra(rows, known_ledger_types=CONTRA_TYPES)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["vouchers"][0]["lines"][0]["ledger"],
                         "Bank - Sample")
        plan = build_voucher_plan(report["vouchers"],
                                  voucher_type="contra")
        typed = [(x["field"], x["value"]) for x in plan["steps"]
                 if x["action"] == "type"]
        self.assertEqual([v for f, v in typed if f == "ledger"],
                         ["Cash", "Bank - Sample"])
        self.assertIn(("credit", "50000"), typed)
        self.assertNotIn(("debit", "50000"), typed)

    def test_multi_line_contra_warns_and_blocks_live(self):
        rows = CONTRA_SIMPLE[:1] + [
            {"Voucher No": "CV-101", "Date": "20/12/2026",
             "From Ledger": "Cash", "To Ledger": "Bank - Sample B",
             "Amount": "10000"}]
        report = validate_contra(rows, known_ledger_types=CONTRA_TYPES)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(len(report["vouchers"][0]["lines"]), 4)
        plan = build_voucher_plan(report["vouchers"],
                                  voucher_type="contra")
        warns = [x for x in plan["steps"] if x["action"] == "warn"]
        self.assertEqual(len(warns), 1)
        self.assertTrue(warns[0]["placeholder"])
        self.assertIn("more than 2", warns[0]["note"])
        self.assertFalse(plan["ready_for_live"])

    def test_live_blocked_and_checkpoint(self):
        report = validate_contra(CONTRA_SIMPLE,
                                 known_ledger_types=CONTRA_TYPES)
        with self.assertRaises(EntryError):
            enter_vouchers(report["vouchers"], target="desktop",
                           voucher_type="contra", yes=False)
        with self.assertRaises(EntryError):
            enter_vouchers(report["vouchers"], target="desktop",
                           voucher_type="contra", yes=True)
        with tempfile.TemporaryDirectory() as tmp:
            checkpoint = Path(tmp) / "checkpoint.json"
            report_csv = Path(tmp) / "report.csv"
            plan_txt = Path(tmp) / "plan.txt"
            first = enter_vouchers(
                report["vouchers"], target="dry-run", output=plan_txt,
                checkpoint_path=checkpoint, report_path=report_csv,
                voucher_type="contra")
            self.assertEqual(first["success"], 3)
            second = enter_vouchers(
                report["vouchers"], target="dry-run", output=plan_txt,
                checkpoint_path=checkpoint, report_path=report_csv,
                voucher_type="contra")
            self.assertEqual(second["skipped"], 3)
            self.assertEqual(second["success"], 0)

    def test_cli_contra_plan_and_validate(self):
        self.assertEqual(main([
            "contra-plan",
            str(VOUCHER_DIR / "contra-vouchers.example.csv"),
            "--config",
            str(VOUCHER_DIR / "troyee-desktop-contra.config.json"),
            "--ledger-types-file",
            str(VOUCHER_DIR / "ledger-types.example.txt"),
        ]), 0)
        self.assertEqual(main([
            "voucher-plan", "--type", "contra",
            str(VOUCHER_DIR / "contra-vouchers-explicit.example.csv"),
        ]), 0)
        self.assertEqual(main([
            "validate",
            str(VOUCHER_DIR / "contra-vouchers.example.csv"),
            "--entry-type", "contra",
            "--ledger-types-file",
            str(VOUCHER_DIR / "ledger-types.example.txt"),
        ]), 0)
        self.assertEqual(main([
            "enter", str(VOUCHER_DIR / "contra-vouchers.example.csv"),
            "--entry-type", "contra", "--target", "dry-run",
            "--plan-only",
            "--config",
            str(VOUCHER_DIR / "troyee-desktop-contra.config.json"),
        ]), 0)


class ContraVoucherListParserTests(unittest.TestCase):
    def test_contra_voucher_list_report_and_guard(self):
        path = VOUCHER_DIR / "contra-voucher-list-synthetic.csv"
        result = detect_register(path)
        self.assertEqual(result["format"],
                         "troyee_contra_voucher_list")
        self.assertEqual(result["register_kind"], "contra")
        self.assertTrue(result["is_register"])
        self.assertEqual(result["total_vouchers"], 2)
        self.assertEqual(result["total_lines"], 4)
        self.assertEqual(result["grand_total_computed"], "70000")
        self.assertEqual(result["report_grand_total"], "70000")
        report = validate_contra(result["records"],
                                 known_ledger_types=CONTRA_TYPES)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["vouchers"][0]["transfer_type"],
                         "deposit")
        self.assertEqual(report["vouchers"][1]["transfer_type"],
                         "withdrawal")
        # Re-entry guard applies to the Contra section too.
        _records, meta = read_document_with_meta(path)
        self.assertTrue(meta["is_register"])
        self.assertEqual(meta["register_kind"], "contra")
        self.assertEqual(main([
            "enter", str(path), "--target", "dry-run", "--yes"]), 2)
        self.assertEqual(main([
            "enter", str(path), "--target", "dry-run",
            "--plan-only"]), 0)

    def test_contra_voucher_list_csv(self):
        rows = [
            ["Voucher_No", "Transaction_Date", "Voucher_Type",
             "Particulars", "Description", "Debit_Amount",
             "Credit_Amount", "Narration"],
            ["CV#900201", "20/12/2026", "Contra",
             "Bank - Sample", "", "50000", "0",
             "Cash deposited"],
            ["CV#900201", "20/12/2026", "Contra",
             "Cash", "", "0", "50000", "Cash deposited"],
        ]
        result = parse_voucher_list_rows(rows)
        self.assertEqual(result["format"],
                         "troyee_contra_voucher_list")
        self.assertEqual(result["register_kind"], "contra")
        report = validate_contra(result["records"],
                                 known_ledger_types=CONTRA_TYPES)
        self.assertTrue(report["ok"], report["errors"])


if __name__ == "__main__":
    unittest.main()
