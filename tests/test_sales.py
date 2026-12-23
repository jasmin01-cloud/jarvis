"""Offline tests: Troyee Desktop sales invoices (grouping, validation,
stock warning, Sales Register parser + re-entry guard, entry plan from
the confirmed Sales Invoice screen/video, per-invoice checkpoint).
Synthetic data only; live entry stays blocked until calibration."""
import csv
import json
import tempfile
import unittest
from pathlib import Path

from jarvis.accounting import format_accounting_report, validate_accounting
from jarvis.cli import load_stock_file, main
from jarvis.documents import read_document_with_meta
from jarvis.entry import EntryError
from jarvis.sales import (
    build_sales_plan,
    default_sales_desktop_config,
    enter_sales_invoices,
    format_sales_plan,
    group_sales_invoices,
    validate_sales,
)
from jarvis.troyee_register import (
    RegisterError,
    detect_register,
    is_purchase_register,
    is_sales_register,
    parse_sales_register_file,
    parse_sales_register_rows,
    read_spreadsheet_rows,
)

ROOT = Path(__file__).resolve().parents[1]
SALES_DIR = ROOT / "examples" / "troyee" / "sales"

GOOD = [
    {"Invoice No": "SAL-101", "Date": "20/12/2026",
     "Customer": "Sample Customer A", "Sales Ledger": "Sales A/c",
     "Due Date": "27/12/2026", "Salesman": "Sample Salesman",
     "Item": "Sample Product A", "Unit": "pcs", "Quantity": "10",
     "Rate": "1250", "Discount": "500", "VAT": "0",
     "Line Amount": "12000", "Invoice Total": "16500",
     "Narration": "December sales",
     "Add Ledger": "Delivery Charge", "Add Amount": "300"},
    {"Invoice No": "SAL-101", "Date": "20/12/2026",
     "Customer": "Sample Customer A", "Item": "Sample Product B",
     "Unit": "pcs", "Quantity": "5", "Rate": "800", "Discount": "0",
     "VAT": "200", "Line Amount": "4200", "Bonus Qty": "1"},
    {"Invoice No": "SAL-102", "Date": "21/12/2026", "Customer": "Cash",
     "Sales Ledger": "Sales A/c", "Item": "Sample Product C",
     "Unit": "box", "Quantity": "2", "Rate": "3000", "Discount": "0",
     "VAT": "0", "Line Amount": "6000", "Invoice Total": "6000"},
]


def kinds(issues):
    return [i["kind"] for i in issues]


class SalesValidationTests(unittest.TestCase):
    def test_grouping_and_totals_ok(self):
        report = validate_sales(GOOD)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["entry_type"], "sales")
        self.assertEqual(report["total_invoices"], 2)
        self.assertEqual(report["total_records"], 3)
        first = report["invoices"][0]
        self.assertEqual(first["customer"], "Sample Customer A")
        self.assertEqual(first["sales_ledger"], "Sales A/c")
        self.assertEqual(first["sales_rep"], "Sample Salesman")
        self.assertEqual(len(first["lines"]), 2)
        # 12000 + 4200 + 300 add = 16500
        self.assertEqual(first["expected_total"], "16500")
        self.assertEqual(first["add_less_entries"],
                         [{"ledger": "Delivery Charge", "sign": "+",
                           "amount": "300"}])
        self.assertEqual(report["grand_total"], "22500")

    def test_group_sales_invoices_contiguous(self):
        invoices = group_sales_invoices(GOOD)
        self.assertEqual([i["invoice_no"] for i in invoices],
                         ["SAL-101", "SAL-102"])
        self.assertEqual(invoices[0]["rows"], [1, 2])

    def test_duplicate_invoice_and_total_mismatch(self):
        bad = GOOD + [dict(GOOD[2], **{"Invoice No": "SAL-101",
                                       "Customer": "Sample Customer A",
                                       "Invoice Total": "1"})]
        report = validate_sales(bad)
        self.assertFalse(report["ok"])
        self.assertIn("duplicate_invoice", kinds(report["errors"]))
        self.assertIn("invoice_total_mismatch", kinds(report["errors"]))

    def test_line_mismatch_blank_and_bad_values(self):
        rows = [{"Invoice No": "SAL-9", "Date": "32/13/2026",
                 "Customer": "", "Item": "", "Quantity": "0",
                 "Rate": "-5", "Line Amount": "100"}]
        report = validate_sales(rows)
        for kind in ("missing_customer", "missing_item", "bad_quantity",
                     "bad_rate", "bad_date"):
            self.assertIn(kind, kinds(report["errors"]))

    def test_conflicting_header(self):
        rows = [dict(GOOD[0]), dict(GOOD[1], **{"Date": "22/12/2026"})]
        report = validate_sales(rows)
        self.assertIn("conflicting_date", kinds(report["errors"]))

    def test_unknown_masters_are_warnings(self):
        report = validate_sales(
            GOOD, known_customers=["Cash"], known_items=["Sample Product C"],
            known_ledgers=["Cash"])
        self.assertTrue(report["ok"], report["errors"])
        for kind in ("unknown_customer", "unknown_item", "unknown_ledger"):
            self.assertIn(kind, kinds(report["warnings"]))

    def test_stock_warning_is_not_error_and_cumulative(self):
        report = validate_sales(
            GOOD, known_stock={"Sample Product A": "8",
                               "Sample Product B": "100",
                               "Sample Product C": "2"})
        self.assertTrue(report["ok"], report["errors"])
        stock_warnings = [w for w in report["warnings"]
                          if w["kind"] == "insufficient_stock"]
        # Product A: 10 sold > 8 stock. Product C: 2 sold == 2 stock, ok.
        self.assertEqual(len(stock_warnings), 1)
        # Bonus qty counts toward stock too (5 + 1 bonus > 5 stock).
        report2 = validate_sales(
            GOOD, known_stock={"Sample Product B": "5"})
        self.assertIn("insufficient_stock", kinds(report2["warnings"]))

    def test_add_less_mismatch_and_missing_ledger(self):
        rows = [dict(GOOD[2], **{"Add Amount": "100", "Add Ledger": "",
                                 "Invoice Total": "6100"})]
        report = validate_sales(rows)
        self.assertIn("missing_add_less_ledger", kinds(report["errors"]))
        rows = [dict(GOOD[0], **{"Other Charges": "999"})]
        report = validate_sales(rows)
        self.assertIn("add_less_mismatch", kinds(report["errors"]))

    def test_percent_discount_and_vat(self):
        rows = [{"Invoice No": "SAL-7", "Date": "20/12/2026",
                 "Customer": "Cash", "Item": "Sample Product A",
                 "Quantity": "10", "Rate": "1000", "Discount": "10%",
                 "VAT": "5%", "Line Amount": "9500",
                 "Invoice Total": "9500"}]
        self.assertTrue(validate_sales(rows)["ok"])

    def test_accounting_entry_type_sales_delegates(self):
        report = validate_accounting(GOOD, entry_type="sales")
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["total_invoices"], 2)
        self.assertIn("Sales check", format_accounting_report(report))
        # Journal path unchanged.
        journal = [{"voucher_no": "JV-1", "date": "2026-12-20",
                    "ledger": "Rent", "debit": "100", "credit": ""},
                   {"voucher_no": "JV-1", "date": "2026-12-20",
                    "ledger": "Cash", "debit": "", "credit": "100"}]
        self.assertTrue(validate_accounting(journal, entry_type="journal")["ok"])

    def test_example_files(self):
        good = read_document_with_meta(
            SALES_DIR / "sales-invoices.example.csv")[0]
        self.assertTrue(validate_sales(good)["ok"])
        bad = read_document_with_meta(
            SALES_DIR / "sales-invoices-bad.example.csv")[0]
        report = validate_sales(bad)
        self.assertFalse(report["ok"])
        self.assertIn("duplicate_invoice", kinds(report["errors"]))
        template = read_document_with_meta(
            SALES_DIR / "sales-template.xlsx")[0]
        self.assertTrue(validate_sales(template)["ok"])


class SalesRegisterTests(unittest.TestCase):
    def setUp(self):
        self.path = SALES_DIR / "sales-register-synthetic.csv"

    def test_detect_and_parse_sales_register(self):
        rows = read_spreadsheet_rows(self.path)
        self.assertTrue(is_sales_register(rows))
        self.assertFalse(is_purchase_register(rows))
        parsed = parse_sales_register_file(self.path)
        self.assertEqual(parsed["format"], "troyee_sales_register")
        self.assertEqual(parsed["register_kind"], "sales")
        self.assertIn("--allow-register-reentry", parsed["warning"])
        self.assertEqual(parsed["total_invoices"], 2)
        self.assertEqual(parsed["total_lines"], 3)
        self.assertEqual(parsed["grand_total_computed"], "3425")
        self.assertEqual(parsed["report_grand_total"], "3425")
        records = parsed["records"]
        self.assertEqual(records[0]["customer"], "Synthetic Customer One")
        self.assertNotIn("supplier", records[0])
        self.assertEqual(records[0]["_source_format"],
                         "troyee_sales_register")
        # Verified register arithmetic: Other Add. Accounts is a
        # per-line DEDUCTION (mapped to discount), VAT adds:
        # 10x100 - 50 + 25 = 975; blank VAT reads as 0.
        self.assertEqual(records[0]["discount"], "50")
        self.assertEqual(records[0]["vat"], "25")
        self.assertEqual(records[0]["line_amount"], "975")
        self.assertEqual(records[1]["discount"], "0")
        self.assertEqual(records[1]["vat"], "0")
        self.assertEqual(records[2]["discount"], "100")
        self.assertEqual(records[2]["vat"], "50")
        # Parsed records validate as sales invoices.
        report = validate_sales(records)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["grand_total"], "3425")

    def test_purchase_register_still_purchase(self):
        purchase = (ROOT / "examples" / "troyee" / "purchase"
                    / "purchase-register-synthetic.csv")
        parsed = detect_register(purchase)
        self.assertEqual(parsed["register_kind"], "purchase")
        self.assertEqual(parsed["records"][0]["supplier"],
                         "Synthetic Supplier One")
        with self.assertRaises(RegisterError):
            parse_sales_register_rows(read_spreadsheet_rows(purchase))

    def test_documents_meta_and_cli_guard(self):
        records, meta = read_document_with_meta(self.path)
        self.assertTrue(meta["is_register"])
        self.assertEqual(meta["register_kind"], "sales")
        self.assertEqual(len(records), 3)
        with tempfile.TemporaryDirectory() as tmp:
            base = ["enter", str(self.path), "--target", "dry-run",
                    "--yes", "--output", f"{tmp}/out.csv",
                    "--checkpoint", f"{tmp}/cp.json",
                    "--report", f"{tmp}/report.csv"]
            # Blocked without the explicit override...
            self.assertEqual(main(base), 2)
            # ...plan-only allowed...
            self.assertEqual(main(base + ["--plan-only"]), 0)
            # ...and deliberate re-entry allowed with the flag.
            self.assertEqual(main(base + ["--allow-register-reentry"]), 0)

    def test_validate_and_sales_plan_autodetect(self):
        self.assertEqual(main(["validate", str(self.path)]), 0)
        self.assertEqual(main(["sales-plan", str(self.path)]), 0)
        self.assertEqual(main(["preview", str(self.path)]), 0)


class SalesPlanTests(unittest.TestCase):
    def setUp(self):
        self.invoices = validate_sales(GOOD)["invoices"]
        self.config = json.loads(
            (SALES_DIR / "troyee-desktop-sales.config.json")
            .read_text(encoding="utf-8"))

    def test_config_from_confirmed_screen_blocks_until_calibration(self):
        plan = build_sales_plan(self.invoices, self.config)
        self.assertEqual(plan["entry_type"], "sales")
        self.assertFalse(plan["ready_for_live"])
        missing = " ".join(plan["placeholders_missing"])
        for fragment in ("exact_match_verification", "add_less_popup",
                         "net_amount_verification", "window_rect",
                         "post-save"):
            self.assertIn(fragment, missing)
        self.assertTrue(any(s.get("placeholder") for s in plan["steps"]))
        # Screen seen: real field order + estimated relative coords,
        # but window_rect/calibration still outstanding.
        self.assertIsNone(self.config["window_rect"])
        self.assertEqual(
            [f["field"] for f in self.config["header_fields"]],
            ["invoice_no", "date", "customer", "billing_address",
             "shipping_address", "sales_ledger", "due_date", "branch",
             "location", "sales_rep", "customer_po", "po_date",
             "payment_terms", "ship_via", "price_level", "ref_type"])
        self.assertEqual(
            [f["field"] for f in self.config["line_fields"]],
            ["item", "description", "quantity", "rate", "per",
             "total_amt", "discount", "vat", "net_total", "batch",
             "bonus_qty"])
        for spec in (self.config["header_fields"]
                     + self.config["line_fields"]
                     + self.config["footer_fields"]):
            self.assertIn("relative_xy", spec)
        self.assertEqual(
            self.config["add_less_popup"]["trigger"],
            "empty_row_enter_after_last_line")

    def test_plan_sequence_confirmed_workflow(self):
        plan = build_sales_plan(self.invoices, self.config)
        actions = [s["action"] for s in plan["steps"]]
        for action in ("verify_exact_match", "popup_check",
                       "verify_net_amount", "save_yes", "pause_confirm"):
            self.assertIn(action, actions)
        typed = [(s["invoice_index"], s["field"], s["value"])
                 for s in plan["steps"] if s["action"] == "type"]
        self.assertEqual([t for t in typed if t[1] == "customer"],
                         [(0, "customer", "Sample Customer A"),
                          (1, "customer", "Cash")])
        # Billing/Shipping auto-fill party name: verified, not typed.
        self.assertFalse([t for t in typed
                          if t[1] in ("billing_address",
                                      "shipping_address")])
        self.assertTrue(any(
            s["action"] == "verify" and s["field"] == "billing_address"
            and s["expected"] == "Sample Customer A"
            for s in plan["steps"]))
        # Optional header fields typed only when source provides them:
        # sales_rep on invoice 1 only; PO/terms/ship never.
        self.assertEqual([t for t in typed if t[1] == "sales_rep"],
                         [(0, "sales_rep", "Sample Salesman")])
        self.assertFalse([t for t in typed if t[1] in (
            "customer_po", "po_date", "payment_terms", "ship_via",
            "price_level", "ref_type")])
        # Description/Batch stay blank; Rate always typed from source
        # (Troyee starts it at 0); VAT typed only when non-zero.
        self.assertFalse([t for t in typed
                          if t[1] in ("description", "batch")])
        self.assertEqual([t[2] for t in typed if t[1] == "rate"],
                         ["1250", "800", "3000"])
        self.assertEqual([t for t in typed if t[1] == "vat"],
                         [(0, "vat", "200")])
        # Add/Less popup: once per invoice, triggered by Enter on the
        # empty Name row after the final line — NOT after every line.
        popups = [s for s in plan["steps"]
                  if s["action"] == "popup_check"]
        self.assertEqual(len(popups), 2)
        self.assertEqual(len(popups[0]["entries"]), 1)
        line_end = [s for s in plan["steps"]
                    if s["section"] == "line_end"]
        self.assertEqual(len(line_end), 3)
        empty_row = [s for s in plan["steps"]
                     if s["section"] == "add_less"
                     and s["action"] == "press"]
        self.assertEqual(len(empty_row), 2)
        self.assertTrue(all(s["field"] == "item" and s["key"] == "enter"
                            for s in empty_row))
        # Popup check immediately follows the empty-row Enter, and
        # Narration typing comes after the popup (Apply -> Narration).
        seq = [(s["action"], s.get("field")) for s in plan["steps"]]
        popup_at = seq.index(("popup_check", None))
        self.assertEqual(plan["steps"][popup_at - 1]["section"],
                         "add_less")
        narration_at = seq.index(("type", "narration"))
        self.assertLess(popup_at, narration_at)
        text = format_sales_plan(plan, self.invoices)
        self.assertIn("Sales desktop entry plan", text)
        self.assertIn("confirmed Sales workflow", text)
        self.assertNotIn("ASSUMED from Purchase", text)
        self.assertIn("[CALIBRATION NEEDED]", text)

    def test_zero_rate_warning(self):
        rows = [{"Invoice No": "SAL-8", "Date": "20/12/2026",
                 "Customer": "Cash", "Item": "Sample Product A",
                 "Quantity": "1", "Rate": "0", "Line Amount": "0",
                 "Invoice Total": "0"}]
        report = validate_sales(rows)
        self.assertTrue(report["ok"], report["errors"])
        self.assertIn("zero_rate", kinds(report["warnings"]))

    def test_default_config_also_blocks(self):
        plan = build_sales_plan(self.invoices, {})
        self.assertFalse(plan["ready_for_live"])
        self.assertEqual(default_sales_desktop_config()["entry_type"],
                         "sales")


class SalesEntryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.invoices = validate_sales(GOOD)["invoices"]
        self.config = json.loads(
            (SALES_DIR / "troyee-desktop-sales.config.json")
            .read_text(encoding="utf-8"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_dry_run_checkpoint_per_invoice_and_report(self):
        kwargs = dict(target="dry-run", output=self.dir / "plan.txt",
                      checkpoint_path=self.dir / "checkpoint.json",
                      report_path=self.dir / "report.csv",
                      config=self.config, yes=True)
        first = enter_sales_invoices(self.invoices, **kwargs)
        self.assertEqual((first["success"], first["skipped"]), (2, 0))
        self.assertIn("Sales desktop entry plan",
                      (self.dir / "plan.txt").read_text(encoding="utf-8"))
        second = enter_sales_invoices(self.invoices, **kwargs)
        self.assertEqual((second["success"], second["skipped"]), (0, 2))
        with open(self.dir / "report.csv", encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 2)  # per invoice, not per line
        self.assertIn("SAL-101", rows[0]["record_json"])
        self.assertIn("Sample Customer A", rows[0]["record_json"])

    def test_desktop_refuses_placeholders_and_no_yes(self):
        with self.assertRaises(EntryError):
            enter_sales_invoices(self.invoices, target="desktop",
                                 config=self.config, yes=True, gui=object())
        with self.assertRaises(EntryError):
            enter_sales_invoices(self.invoices, target="desktop",
                                 config=self.config, yes=False, gui=object())

    def test_cli_enter_sales_plan_only_and_validation_block(self):
        good = str(SALES_DIR / "sales-invoices.example.csv")
        bad = str(SALES_DIR / "sales-invoices-bad.example.csv")
        config = str(SALES_DIR / "troyee-desktop-sales.config.json")
        self.assertEqual(
            main(["enter", good, "--entry-type", "sales", "--plan-only",
                  "--config", config]), 0)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(
                main(["enter", bad, "--entry-type", "sales", "--yes",
                      "--output", f"{tmp}/o.csv",
                      "--checkpoint", f"{tmp}/c.json",
                      "--report", f"{tmp}/r.csv"]), 2)
            self.assertEqual(
                main(["enter", good, "--entry-type", "sales", "--yes",
                      "--customers-file",
                      str(SALES_DIR / "customers.example.txt"),
                      "--stock-file", str(SALES_DIR / "stock.example.txt"),
                      "--output", f"{tmp}/o.csv",
                      "--checkpoint", f"{tmp}/c.json",
                      "--report", f"{tmp}/r.csv"]), 0)

    def test_load_stock_file(self):
        stock = load_stock_file(SALES_DIR / "stock.example.txt")
        self.assertEqual(stock["Sample Product A"], "100")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stock.csv"
            path.write_text("Item,Quantity\nWidget,7\nGadget\t3\n",
                            encoding="utf-8")
            self.assertEqual(load_stock_file(path),
                             {"Widget": "7", "Gadget": "3"})


if __name__ == "__main__":
    unittest.main()
