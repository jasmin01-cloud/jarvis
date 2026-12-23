"""Offline tests: Troyee Purchase Register parser + Troyee 2.4 Purchase
Invoice desktop config/plan. All data is SYNTHETIC (same structure as a
real register export, invented parties/items/amounts).

Run:  python -m unittest discover -s tests -v
"""
import importlib.util
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from jarvis.cli import main
from jarvis.documents import read_document, read_document_with_meta
from jarvis.purchase import build_purchase_plan, validate_purchase
from jarvis.troyee_register import (
    RegisterError,
    excel_serial_to_date,
    is_purchase_register,
    parse_purchase_register_file,
    parse_purchase_register_rows,
    read_spreadsheet_rows,
)

EXAMPLES = (Path(__file__).resolve().parent.parent
            / "examples" / "troyee" / "purchase")
REGISTER_CSV = EXAMPLES / "purchase-register-synthetic.csv"
REGISTER_XLS = EXAMPLES / "purchase-register-synthetic.xls"
TROYEE_CONFIG = EXAMPLES / "troyee-desktop-purchase.config.json"
HAS_XLRD = importlib.util.find_spec("xlrd") is not None


def synthetic_rows(serial_dates=True):
    """In-memory register replica; dates as Excel serials or ISO text."""
    def d(iso):
        if not serial_dates:
            return iso
        y, m, day = (int(p) for p in iso.split("-"))
        return float((date(y, m, day) - date(1899, 12, 30)).days)

    return [
        [None, None, "Synthetic Company Ltd"],
        [None, None, "Purchase Register"],
        [None, None, "10-12-2026 to 11-12-2026"],
        [None] * 7 + ["Other Additional Accounts", None, "Total Amount"],
        ["Date", "Ref. No", "Particulars", "Qty/Unit", "Bonus Qty",
         "Rate", "Per", None, None, None],
        [None] * 9 + ["(In Taka)"],
        [None] * 6 + ["(In Taka)", "(In Taka)"],
        [d("2026-12-10"), "PI#900001", "Synthetic Supplier One"],
        [None, "ITEM-A1", 10, "pcs", 1, 100, "pcs", "0", 1000],
        [],
        [None, "ITEM-B2", 5, "pcs", 0, 200, "pcs", "0", 1000],
        ["Sub Total :", None, 0, None, 0, None, None, None, 0],
        [d("2026-12-11"), "PI#900002", "Synthetic Supplier Two"],
        [None, "ITEM-C3", 2, "box", 0, 750, "box", "0", 1500],
        ["Sub Total :", None, 0, None, 0, None, None, None, 0],
        ["Total Add :", None, None, None, None, None, None, None, 0],
        ["Total Less :", None, None, None, None, None, None, 0],
        ["Grand Net Total :", 17, None, None, 1, None, None, 3500],
        ["Printed From  Troyee Enterprise Version - 2.4"],
    ]


class RegisterParserTests(unittest.TestCase):
    def test_excel_serial_dates(self):
        serial = (date(2026, 12, 10) - date(1899, 12, 30)).days
        self.assertEqual(excel_serial_to_date(serial), date(2026, 12, 10))
        parsed = parse_purchase_register_rows(synthetic_rows())
        self.assertEqual(parsed["invoices"][0]["date"], "2026-12-10")
        self.assertEqual(parsed["invoices"][1]["date"], "2026-12-11")

    def test_grouping_totals_and_zero_subtotals_ignored(self):
        parsed = parse_purchase_register_rows(synthetic_rows())
        self.assertTrue(parsed["is_register"])
        self.assertEqual(parsed["total_invoices"], 2)
        self.assertEqual(parsed["total_lines"], 3)
        first, second = parsed["invoices"]
        self.assertEqual(first["supplier"], "Synthetic Supplier One")
        self.assertEqual(len(first["lines"]), 2)
        # Totals recomputed from lines, not the zero Sub Total rows.
        self.assertEqual(first["computed_total"], "2000")
        self.assertEqual(second["computed_total"], "1500")
        self.assertEqual(parsed["grand_total_computed"], "3500")
        self.assertEqual(parsed["report_grand_total"], "3500")
        line = first["lines"][0]
        self.assertEqual(
            (line["item"], line["quantity"], line["unit"],
             line["bonus_qty"], line["rate"], line["per"],
             line["line_amount"]),
            ("ITEM-A1", "10", "pcs", "1", "100", "pcs", "1000"))
        self.assertIn("already", parsed["warning"].lower())
        self.assertIn("--allow-register-reentry", parsed["warning"])

    def test_records_pass_purchase_validation(self):
        parsed = parse_purchase_register_rows(synthetic_rows())
        report = validate_purchase(parsed["records"])
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["grand_total"], "3500")
        # Description stays a line field (not folded into narration).
        self.assertEqual(report["invoices"][0]["lines"][0]["description"],
                         "ITEM-A1")

    def test_csv_replica_file(self):
        parsed = parse_purchase_register_file(REGISTER_CSV)
        self.assertEqual((parsed["total_invoices"], parsed["total_lines"]),
                         (2, 3))
        records, meta = read_document_with_meta(REGISTER_CSV)
        self.assertEqual(meta["source_format"], "troyee_purchase_register")
        self.assertTrue(meta["is_register"])
        self.assertEqual(len(records), 3)
        self.assertEqual(records[0]["supplier"], "Synthetic Supplier One")

    @unittest.skipUnless(HAS_XLRD, "xlrd not installed")
    def test_xls_fixture_and_generic_xls_reading(self):
        parsed = parse_purchase_register_file(REGISTER_XLS)
        self.assertEqual((parsed["total_invoices"], parsed["total_lines"]),
                         (2, 3))
        self.assertEqual(parsed["invoices"][0]["date"], "2026-12-10")
        self.assertEqual(parsed["grand_total_computed"], "3500")
        records, meta = read_document_with_meta(REGISTER_XLS)
        self.assertTrue(meta["is_register"])
        self.assertEqual(len(records), 3)

    def test_non_register_not_detected(self):
        rows = [["Name", "Phone"], ["Rahim", "01700000000"]]
        self.assertFalse(is_purchase_register(rows))
        with self.assertRaises(RegisterError):
            parse_purchase_register_rows(rows)
        records, meta = read_document_with_meta(
            EXAMPLES / "purchase-invoices.example.csv")
        self.assertEqual(meta, {})
        self.assertTrue(records)

    def test_line_total_mismatch_warns_and_fails_validation(self):
        rows = synthetic_rows()
        rows[8][8] = 999  # qty x rate = 1000, register says 999... within tol
        rows[8][8] = 900
        parsed = parse_purchase_register_rows(rows)
        self.assertTrue(any("qty x rate" in w for w in parsed["warnings"]))
        report = validate_purchase(parsed["records"])
        self.assertIn("line_amount_mismatch",
                      [e["kind"] for e in report["errors"]])


class RegisterGuardCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _enter_args(self, *extra):
        return ["enter", str(REGISTER_CSV), "--entry-type", "purchase",
                "--yes", "--output", str(self.dir / "plan.txt"),
                "--checkpoint", str(self.dir / "checkpoint.json"),
                "--report", str(self.dir / "report.csv"),
                "--db", str(self.dir / "jarvis.db"), *extra]

    def test_enter_blocked_without_allow_flag(self):
        self.assertEqual(main(self._enter_args()), 2)
        self.assertFalse((self.dir / "plan.txt").exists())

    def test_enter_allowed_with_explicit_flag(self):
        self.assertEqual(
            main(self._enter_args("--allow-register-reentry")), 0)
        self.assertTrue((self.dir / "plan.txt").exists())

    def test_plan_only_allowed_without_flag(self):
        self.assertEqual(main(self._enter_args("--plan-only")), 0)

    def test_preview_and_validate_autodetect_register(self):
        self.assertEqual(main(["preview", str(REGISTER_CSV)]), 0)
        self.assertEqual(main(["validate", str(REGISTER_CSV)]), 0)


class TroyeeConfigPlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = json.loads(TROYEE_CONFIG.read_text(encoding="utf-8"))
        parsed = parse_purchase_register_file(REGISTER_CSV)
        cls.invoices = validate_purchase(parsed["records"])["invoices"]

    def test_config_shape_from_screenshot(self):
        header = [f["field"] for f in self.config["header_fields"]]
        self.assertEqual(header, ["invoice_no", "date", "supplier",
                                  "purchase_ledger", "due_date", "branch",
                                  "location", "buyer", "ref_type"])
        line = [f["field"] for f in self.config["line_fields"]]
        self.assertEqual(line, ["item", "description", "quantity", "rate",
                                "per", "total_amt", "discount", "net_total",
                                "batch", "bonus_qty"])
        self.assertEqual(self.config["date_format"], "%d%m%Y")
        invoice_spec = self.config["header_fields"][0]
        self.assertEqual(invoice_spec["action"], "auto")
        for spec in (self.config["header_fields"]
                     + self.config["line_fields"]
                     + self.config["footer_fields"]):
            x, y = spec["relative_xy"]
            self.assertTrue(0 <= x <= 1 and 0 <= y <= 1, spec)
        self.assertTrue(self.config["_todo_calibration"])
        self.assertTrue(self.config["_confirmed_workflow"])
        self.assertEqual(self.config["selection_method"],
                         "type_exact_enter")
        self.assertTrue(self.config["exact_match_required"])
        self.assertFalse(self.config["auto_next_invoice"])
        self.assertTrue(self.config["add_less_popup"]["enabled"])
        self.assertTrue(self.config["save_yes_dialog"]["enabled"])

    def test_plan_realistic_sequence_with_todos(self):
        plan = build_purchase_plan(self.invoices, self.config)
        self.assertFalse(plan["ready_for_live"])
        steps = plan["steps"]
        typed = {(s["invoice_index"], s["field"]): s["value"]
                 for s in steps if s["action"] == "type"}
        # Date typed DDMMYYYY, due date defaults to invoice date.
        self.assertEqual(typed[(0, "date")], "10122026")
        # Due Date defaults to invoice date: verified, not typed.
        self.assertNotIn((0, "due_date"), typed)
        self.assertTrue(any(s["action"] == "verify"
                            and s["field"] == "due_date"
                            and s["expected"] == "10122026" for s in steps))
        self.assertEqual(typed[(0, "supplier")], "Synthetic Supplier One")
        # Purchase Ledger auto-fills after party: verified, not typed.
        self.assertNotIn((0, "purchase_ledger"), typed)
        self.assertTrue(any(s["action"] == "verify"
                            and s["field"] == "purchase_ledger"
                            and s["expected"] == "Purchase A/c"
                            for s in steps))
        # Description and Batch are left blank (confirmed workflow).
        self.assertFalse([s for s in steps if s["action"] == "type"
                          and s["field"] in ("description", "batch")])
        # Exact-name selection: Enter + verify_exact_match per party/item.
        exact = [s for s in steps if s["action"] == "verify_exact_match"]
        self.assertEqual({s["field"] for s in exact}, {"supplier", "item"})
        self.assertTrue(all(s.get("placeholder") for s in exact))
        # Add/Less popup checked at every line end (3 lines total).
        popups = [s for s in steps if s["action"] == "popup_check"]
        self.assertEqual(len(popups), 3)
        self.assertTrue(all(s["entries"] == [] for s in popups))
        # Enter in last item column before each popup check.
        line_end = [s for s in steps if s["section"] == "line_end"]
        self.assertEqual(len(line_end), 3)
        self.assertTrue(all(s["key"] == "enter" for s in line_end))
        # Net Amount verified before Save; Save -> Yes; pause between.
        self.assertEqual(len([s for s in steps
                              if s["action"] == "verify_net_amount"]), 2)
        self.assertEqual(len([s for s in steps
                              if s["action"] == "save_yes"]), 2)
        self.assertEqual(len([s for s in steps
                              if s["action"] == "pause_confirm"]), 1)
        # Invoice No is auto: verified, never typed.
        self.assertNotIn((0, "invoice_no"), typed)
        self.assertTrue(any(s["action"] == "verify"
                            and s["field"] == "invoice_no" for s in steps))
        # Grid + footer values (per line, in order).
        quantities = [s["value"] for s in steps if s["action"] == "type"
                      and s["field"] == "quantity"
                      and s["invoice_index"] == 0]
        bonuses = [s["value"] for s in steps if s["action"] == "type"
                   and s["field"] == "bonus_qty"
                   and s["invoice_index"] == 0]
        self.assertEqual(quantities, ["10", "5"])
        self.assertEqual(bonuses, ["1", "0"])
        verify_fields = {s["field"] for s in steps if s["action"] == "verify"}
        self.assertTrue({"per", "total_amt", "net_total", "total_amount",
                         "net_amount", "branch", "location"}
                        <= verify_fields)
        # Save is a (relative) click; TODOs flagged for open questions.
        save = [s for s in steps if s["section"] == "save"
                and s["action"] == "click"]
        self.assertEqual(len(save), 2)
        self.assertTrue(all(s.get("placeholder") for s in save))
        missing = " ".join(plan["placeholders_missing"])
        for fragment in ("calibration", "exact_match_verification",
                         "add_less_popup detection",
                         "net_amount_verification"):
            self.assertIn(fragment, missing)
        # Resolved by the confirmed workflow: no longer placeholders.
        for fragment in ("selection confirmation", "add_line",
                         "post-save", "new_record"):
            self.assertNotIn(fragment, missing)

    def test_plan_ready_after_calibration_and_todo_resolution(self):
        config = json.loads(json.dumps(self.config))
        config.update({
            "window_rect": [0, 0, 1000, 600],
            "exact_match_verification": "user_confirm",
            "net_amount_verification": "user_confirm",
        })
        config["add_less_popup"]["detection"] = "user_confirm"
        plan = build_purchase_plan(self.invoices, config)
        self.assertTrue(plan["ready_for_live"], plan["placeholders_missing"])
        clicks = [s for s in plan["steps"] if s["action"] == "click"]
        self.assertTrue(all(s["xy"] for s in clicks))
        date_click = next(s for s in clicks if s["field"] == "date")
        self.assertEqual(date_click["xy"], [160, 66])  # 0.16*1000, 0.11*600

    def test_bonus_and_total_amt_validation(self):
        rows = [{"invoice_no": "P-1", "date": "2026-12-10",
                 "supplier": "Synthetic Supplier One", "item": "ITEM-A1",
                 "quantity": "10", "rate": "100", "total_amt": "900",
                 "bonus_qty": "-1", "line_amount": "1000"}]
        kinds = [e["kind"] for e in validate_purchase(rows)["errors"]]
        self.assertIn("total_amt_mismatch", kinds)
        self.assertIn("bad_bonus_qty", kinds)


if __name__ == "__main__":
    unittest.main()
