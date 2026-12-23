"""Offline tests: Troyee Desktop purchase invoices (grouping, validation,
desktop sequence plan, per-invoice checkpoint). No live Troyee involved.

Run:  python -m unittest discover -s tests -v
"""
import csv
import json
import tempfile
import unittest
from pathlib import Path

from jarvis.accounting import validate_accounting
from jarvis.calibrate import build_desktop_config
from jarvis.documents import read_document
from jarvis.entry import EntryError
from jarvis.mapping import apply_mapping, load_mapping
from jarvis.purchase import (
    build_purchase_plan,
    enter_purchase_invoices,
    format_purchase_plan,
    group_purchase_invoices,
    validate_purchase,
)

EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "troyee" / "purchase"

GOOD = [
    {"Bill No": "PUR-101", "Date": "20/12/2026", "Supplier": "ABC Traders",
     "Warehouse": "Main Godown", "Payment Type": "Credit",
     "Item": "Sample Raw Material", "Unit": "kg", "Quantity": "100",
     "Rate": "450", "Discount": "500", "VAT": "0", "Line Amount": "44500",
     "Other Charges": "250", "Overall Discount": "0",
     "Invoice Total": "50000", "Narration": "December purchase"},
    {"Bill No": "PUR-101", "Date": "20/12/2026", "Supplier": "ABC Traders",
     "Item": "Packaging Material", "Unit": "pcs", "Quantity": "200",
     "Rate": "25", "Discount": "0", "VAT": "250", "Line Amount": "5250"},
    {"Bill No": "PUR-102", "Date": "21/12/2026", "Supplier": "XYZ Supplier",
     "Payment Type": "Cash", "Payment Ledger": "Cash",
     "Item": "Office Stationery", "Unit": "box", "Quantity": "10",
     "Rate": "1200", "Line Amount": "12000", "Invoice Total": "12000"},
]

FULL_CONFIG = {
    "header_fields": ["invoice_no", "date", "supplier"],
    "line_fields": ["item", "quantity", "rate", "line_amount"],
    "first_field_xy": [100, 200],
    "add_line_key": "f2",          # test-only values, not Troyee facts
    "save_key": "f10",
    "new_record_key": "ctrl+n",
    "start_delay_seconds": 0,
    "wait_seconds": 0,
}


class FakeGui:
    def __init__(self):
        self.calls = []
        self.FAILSAFE = False
        self.PAUSE = 0

    def click(self, x, y):
        self.calls.append(("click", x, y))

    def write(self, text, interval=0):
        self.calls.append(("write", text))

    def press(self, key):
        self.calls.append(("press", key))

    def hotkey(self, *keys):
        self.calls.append(("hotkey", keys))

    def screenshot(self, path):
        self.calls.append(("screenshot", path))
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(b"fake-png")


class GroupingTests(unittest.TestCase):
    def test_groups_multi_line_invoices(self):
        invoices = group_purchase_invoices(GOOD)
        self.assertEqual(len(invoices), 2)
        self.assertEqual(invoices[0]["supplier"], "ABC Traders")
        self.assertEqual(len(invoices[0]["lines"]), 2)
        self.assertEqual(invoices[0]["rows"], [1, 2])
        self.assertEqual(invoices[1]["invoice_no"], "PUR-102")
        self.assertEqual(len(invoices[1]["lines"]), 1)

    def test_legacy_canonical_fields_accepted(self):
        rows = [{"voucher_no": "P-1", "date": "2026-12-20", "party": "ABC",
                 "item": "X", "quantity": "2", "rate": "50", "amount": "100"}]
        invoices = group_purchase_invoices(rows)
        self.assertEqual(invoices[0]["invoice_no"], "P-1")
        self.assertEqual(invoices[0]["supplier"], "ABC")
        self.assertEqual(invoices[0]["lines"][0]["line_amount"], "100")


class ValidationTests(unittest.TestCase):
    def test_good_invoices_pass_with_totals(self):
        report = validate_purchase(
            GOOD, known_suppliers=["ABC Traders", "XYZ Supplier"],
            known_items=["Sample Raw Material", "Packaging Material",
                         "Office Stationery"])
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["warnings"], [])
        self.assertEqual(report["total_invoices"], 2)
        self.assertEqual(report["invoices"][0]["expected_total"], "50000")
        self.assertEqual(report["grand_total"], "62000")

    def test_example_files(self):
        mapping = load_mapping(EXAMPLES / "mapping-purchase.json")
        good = apply_mapping(
            read_document(EXAMPLES / "purchase-invoices.example.csv"), mapping)
        self.assertTrue(validate_purchase(good)["ok"])
        bad = apply_mapping(
            read_document(EXAMPLES / "purchase-invoices-bad.example.csv"),
            mapping)
        report = validate_purchase(bad)
        kinds = [e["kind"] for e in report["errors"]]
        self.assertFalse(report["ok"])
        self.assertIn("invoice_total_mismatch", kinds)
        self.assertIn("duplicate_invoice", kinds)

    def test_line_mismatch_and_percent_discount_vat(self):
        rows = [dict(GOOD[2], Discount="10%", VAT="5%",
                     **{"Line Amount": "11400",
                        "Invoice Total": "11400"})]  # 12000-1200+600
        self.assertTrue(validate_purchase(rows)["ok"], )
        bad = [dict(rows[0], **{"Line Amount": "11000"})]
        kinds = [e["kind"] for e in validate_purchase(bad)["errors"]]
        self.assertIn("line_amount_mismatch", kinds)

    def test_tolerance_configurable(self):
        rows = [dict(GOOD[2], **{"Invoice Total": "12000.50"})]
        self.assertTrue(validate_purchase(rows)["ok"])  # within 1.00
        strict = validate_purchase(rows, tolerance="0.01")
        self.assertIn("invoice_total_mismatch",
                      [e["kind"] for e in strict["errors"]])

    def test_duplicate_conflict_and_blank_fields(self):
        rows = GOOD + [dict(GOOD[0])]  # same supplier+bill, separate block
        kinds = [e["kind"] for e in validate_purchase(rows)["errors"]]
        self.assertIn("duplicate_invoice", kinds)

        conflict = [dict(GOOD[0]), dict(GOOD[1], Date="22/12/2026")]
        kinds = [e["kind"] for e in validate_purchase(conflict)["errors"]]
        self.assertIn("conflicting_date", kinds)

        blank = [dict(GOOD[2], Supplier="", Item="", Quantity="0",
                      Rate="-5")]
        kinds = [e["kind"] for e in validate_purchase(blank)["errors"]]
        for expected in ("missing_supplier", "missing_item", "bad_quantity",
                         "bad_rate"):
            self.assertIn(expected, kinds)

    def test_unknown_supplier_item_are_warnings(self):
        report = validate_purchase(
            GOOD, known_suppliers=["Someone Else"], known_items=["Other"])
        self.assertTrue(report["ok"])  # warnings do not block
        kinds = [w["kind"] for w in report["warnings"]]
        self.assertIn("unknown_supplier", kinds)
        self.assertIn("unknown_item", kinds)

    def test_accounting_entry_type_purchase_delegates(self):
        report = validate_accounting(GOOD, entry_type="purchase")
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["total_invoices"], 2)
        # Other entry types unchanged (journal debit=credit path).
        journal = [{"voucher_no": "JV-1", "date": "2026-12-20",
                    "ledger": "Rent", "debit": "100", "credit": ""},
                   {"voucher_no": "JV-1", "date": "2026-12-20",
                    "ledger": "Cash", "debit": "", "credit": "100"}]
        self.assertTrue(validate_accounting(journal, entry_type="journal")["ok"])


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.invoices = validate_purchase(GOOD)["invoices"]

    def test_plan_sequence_header_once_lines_repeat(self):
        plan = build_purchase_plan(self.invoices, FULL_CONFIG)
        self.assertTrue(plan["ready_for_live"])
        self.assertEqual(plan["placeholders_missing"], [])
        typed = [(s["invoice_index"], s["field"], s["value"])
                 for s in plan["steps"] if s["action"] == "type"]
        # Supplier typed once per invoice, items per line.
        self.assertEqual([t for t in typed if t[1] == "supplier"],
                         [(0, "supplier", "ABC Traders"),
                          (1, "supplier", "XYZ Supplier")])
        self.assertEqual([t[2] for t in typed if t[1] == "item"],
                         ["Sample Raw Material", "Packaging Material",
                          "Office Stationery"])
        presses = [s["key"] for s in plan["steps"] if s["action"] == "press"]
        self.assertEqual(presses.count("f2"), 1)    # add-line before line 2
        self.assertEqual(presses.count("f10"), 2)   # save per invoice
        hotkeys = [s["key"] for s in plan["steps"] if s["action"] == "hotkey"]
        self.assertEqual(hotkeys, ["ctrl+n"])       # only between invoices
        text = format_purchase_plan(plan, self.invoices)
        self.assertIn("ABC Traders", text)
        self.assertIn("dry-run", text)

    def test_plan_placeholders_when_config_incomplete(self):
        plan = build_purchase_plan(self.invoices, {})
        self.assertFalse(plan["ready_for_live"])
        missing = " ".join(plan["placeholders_missing"])
        for fragment in ("window_rect", "exact_match_verification",
                         "net_amount_verification", "add_less_popup"):
            self.assertIn(fragment, missing)
        self.assertTrue(any(s.get("placeholder") for s in plan["steps"]))


class EntryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.invoices = validate_purchase(GOOD)["invoices"]

    def tearDown(self):
        self.tmp.cleanup()

    def test_dry_run_checkpoint_per_invoice_and_report(self):
        kwargs = dict(target="dry-run", output=self.dir / "plan.txt",
                      checkpoint_path=self.dir / "checkpoint.json",
                      report_path=self.dir / "report.csv",
                      config=FULL_CONFIG, yes=True)
        first = enter_purchase_invoices(self.invoices, **kwargs)
        self.assertEqual((first["success"], first["skipped"]), (2, 0))
        self.assertIn("Purchase desktop entry plan",
                      (self.dir / "plan.txt").read_text(encoding="utf-8"))
        second = enter_purchase_invoices(self.invoices, **kwargs)
        self.assertEqual((second["success"], second["skipped"]), (0, 2))
        with open(self.dir / "report.csv", encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 2)  # per invoice, not per line
        self.assertIn("PUR-101", rows[0]["record_json"])

    def test_desktop_refuses_placeholders_and_no_yes(self):
        with self.assertRaises(EntryError):
            enter_purchase_invoices(self.invoices, target="desktop",
                                    config={}, yes=True, gui=FakeGui())
        with self.assertRaises(EntryError):
            enter_purchase_invoices(self.invoices, target="desktop",
                                    config=FULL_CONFIG, yes=False,
                                    gui=FakeGui())

    def test_desktop_executes_plan_with_fake_gui(self):
        gui = FakeGui()
        config = dict(FULL_CONFIG,
                      screenshot_before=str(self.dir / "before-{index}.png"),
                      screenshot_after=str(self.dir / "after-{index}.png"))
        summary = enter_purchase_invoices(
            self.invoices, target="desktop", config=config, yes=True,
            checkpoint_path=self.dir / "checkpoint.json",
            report_path=self.dir / "report.csv", gui=gui)
        self.assertEqual(summary["success"], 2)
        writes = [c[1] for c in gui.calls if c[0] == "write"]
        self.assertIn("ABC Traders", writes)
        self.assertIn("Packaging Material", writes)
        self.assertTrue((self.dir / "after-1.png").exists())
        checkpoint = json.loads(
            (self.dir / "checkpoint.json").read_text(encoding="utf-8"))
        self.assertEqual(len(checkpoint["completed_hashes"]), 2)

    def test_calibrate_builds_multi_line_config(self):
        config = build_desktop_config(
            ["invoice_no", "date", "supplier", "item", "quantity"],
            coordinates={"invoice_no": [10, 20]},
            entry_type="purchase",
            header_fields=["invoice_no", "date", "supplier"],
            line_fields=["item", "quantity"],
            add_line_key="f2", save_key="f10", new_record_key="ctrl+n")
        self.assertEqual(config["mode"], "multi_line_invoice")
        self.assertEqual(config["header_fields"],
                         ["invoice_no", "date", "supplier"])
        self.assertEqual(config["add_line_key"], "f2")
        self.assertIn("purchase-before", config["screenshot_before"])


if __name__ == "__main__":
    unittest.main()


class AddLessTests(unittest.TestCase):
    ROWS = [
        {"Bill No": "PUR-201", "Date": "20/12/2026",
         "Supplier": "ABC Traders", "Item": "Sample Item", "Unit": "pcs",
         "Quantity": "10", "Rate": "100", "Line Amount": "1000",
         "Add Ledger": "Transport Charges", "Add Amount": "50",
         "Less Ledger": "Purchase Discount", "Less Amount": "20",
         "Invoice Total": "1030"},
    ]

    def test_add_less_entries_validated_into_net_amount(self):
        report = validate_purchase(self.ROWS)
        self.assertTrue(report["ok"], report["errors"])
        inv = report["invoices"][0]
        self.assertEqual(inv["expected_total"], "1030")
        self.assertEqual(inv["add_less_entries"], [
            {"ledger": "Transport Charges", "sign": "+", "amount": "50"},
            {"ledger": "Purchase Discount", "sign": "-", "amount": "20"}])
        self.assertEqual(inv["other_charges"], "50")
        self.assertEqual(inv["overall_discount"], "20")

    def test_add_less_missing_ledger_and_mismatch(self):
        rows = [dict(self.ROWS[0], **{"Add Ledger": ""})]
        kinds = [e["kind"] for e in validate_purchase(rows)["errors"]]
        self.assertIn("missing_add_less_ledger", kinds)
        rows = [dict(self.ROWS[0], **{"Other Charges": "999"})]
        kinds = [e["kind"] for e in validate_purchase(rows)["errors"]]
        self.assertIn("add_less_mismatch", kinds)
        rows = [dict(self.ROWS[0], **{"Less Amount": "-20"})]
        kinds = [e["kind"] for e in validate_purchase(rows)["errors"]]
        self.assertIn("negative_amount", kinds)


class WorkflowGui(FakeGui):
    """Fake GUI with Troyee popup / verification hooks."""

    def __init__(self, popup=True, exact=True, net=True):
        super().__init__()
        self.popup = popup
        self.exact = exact
        self.net = net

    def detect_add_less_popup(self):
        self.calls.append(("detect_popup",))
        return self.popup

    def verify_exact_match(self, field, expected):
        self.calls.append(("verify_exact", field, expected))
        return self.exact

    def verify_net_amount(self, expected, tolerance):
        self.calls.append(("verify_net", expected, tolerance))
        return self.net


class ConfirmedWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        config = json.loads(
            (EXAMPLES / "troyee-desktop-purchase.config.json")
            .read_text(encoding="utf-8"))
        config.update({
            "window_rect": [0, 0, 1000, 600],
            "exact_match_verification": "user_confirm",
            "net_amount_verification": "user_confirm",
            "screenshot_before": str(self.dir / "before-{index}.png"),
            "screenshot_after": str(self.dir / "after-{index}.png"),
            "start_delay_seconds": 0,
            "wait_seconds": 0,
        })
        config["add_less_popup"]["detection"] = "user_confirm"
        self.config = config
        rows = AddLessTests.ROWS + [
            {"Bill No": "PUR-202", "Date": "21/12/2026",
             "Supplier": "XYZ Supplier", "Item": "Other Item",
             "Unit": "pcs", "Quantity": "2", "Rate": "100",
             "Line Amount": "200", "Invoice Total": "200"}]
        report = validate_purchase(rows)
        self.assertTrue(report["ok"], report["errors"])
        self.invoices = report["invoices"]

    def tearDown(self):
        self.tmp.cleanup()

    def test_plan_confirmed_sequence(self):
        plan = build_purchase_plan(self.invoices, self.config)
        self.assertTrue(plan["ready_for_live"], plan["placeholders_missing"])
        actions = [s["action"] for s in plan["steps"]]
        for expected in ("verify_exact_match", "popup_check",
                         "verify_net_amount", "save_yes", "pause_confirm"):
            self.assertIn(expected, actions)
        # Add/less entries ride on the (only) line's popup check of
        # invoice 1; invoice 2 popup check has no entries.
        popups = [s for s in plan["steps"] if s["action"] == "popup_check"]
        self.assertEqual(len(popups), 2)
        self.assertEqual(len(popups[0]["entries"]), 2)
        self.assertEqual(popups[1]["entries"], [])
        # Rate overtyped: select-all before typing rate.
        seq = [(s["action"], s.get("field")) for s in plan["steps"]]
        rate_at = seq.index(("type", "rate"))
        self.assertEqual(plan["steps"][rate_at - 1]["action"], "hotkey")
        # Net verification comes before Save click and Yes.
        net_at = actions.index("verify_net_amount")
        save_at = next(i for i, s in enumerate(plan["steps"])
                       if s["section"] == "save" and s["action"] == "click")
        self.assertLess(net_at, save_at)
        self.assertLess(save_at, actions.index("save_yes"))
        text = format_purchase_plan(plan, self.invoices)
        self.assertIn("Add/Less popup", text)
        self.assertIn("PAUSE", text)

    def test_desktop_executes_popup_yes_and_pause(self):
        gui = WorkflowGui()
        prompts = []
        summary = enter_purchase_invoices(
            self.invoices, target="desktop", config=self.config, yes=True,
            checkpoint_path=self.dir / "checkpoint.json",
            report_path=self.dir / "report.csv", gui=gui,
            confirm_fn=lambda prompt: prompts.append(prompt) or "y")
        self.assertEqual(summary["success"], 2)
        writes = [c[1] for c in gui.calls if c[0] == "write"]
        self.assertIn("Transport Charges", writes)
        self.assertIn("Purchase Discount", writes)
        self.assertTrue(any(c[0] == "detect_popup" for c in gui.calls))
        self.assertTrue(any(c[0] == "verify_exact" for c in gui.calls))
        self.assertTrue(any(c[0] == "verify_net" for c in gui.calls))
        self.assertEqual(len(prompts), 1)  # pause before invoice 2

    def test_exact_mismatch_stops_invoice(self):
        gui = WorkflowGui(exact=False)
        summary = enter_purchase_invoices(
            self.invoices[:1], target="desktop", config=self.config,
            yes=True, checkpoint_path=self.dir / "c.json",
            report_path=self.dir / "r.csv", gui=gui,
            confirm_fn=lambda prompt: "y")
        self.assertEqual(summary["failed"], 1)
        self.assertIn("Exact-match", summary["results"][0]["message"])

    def test_net_mismatch_aborts_before_save(self):
        gui = WorkflowGui(net=False)
        summary = enter_purchase_invoices(
            self.invoices[:1], target="desktop", config=self.config,
            yes=True, checkpoint_path=self.dir / "c.json",
            report_path=self.dir / "r.csv", gui=gui,
            confirm_fn=lambda prompt: "y")
        self.assertEqual(summary["failed"], 1)
        self.assertIn("Save ABORTED", summary["results"][0]["message"])
        # Save click (relative 0.54,0.96 of 1000x600) never happened.
        self.assertNotIn(("click", 540, 576), gui.calls)

    def test_popup_absent_with_entries_stops(self):
        gui = WorkflowGui(popup=False)
        summary = enter_purchase_invoices(
            self.invoices[:1], target="desktop", config=self.config,
            yes=True, checkpoint_path=self.dir / "c.json",
            report_path=self.dir / "r.csv", gui=gui,
            confirm_fn=lambda prompt: "y")
        self.assertEqual(summary["failed"], 1)
        self.assertIn("no Add/Less popup", summary["results"][0]["message"])
