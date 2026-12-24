"""v1.2 backend features: bank reconciliation, multi-line vouchers,
sales VAT percent, backup/restore, update check, PDF report,
optional-feature status and the master-data editor.

Synthetic data only.
"""
import csv
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

from jarvis.bankrec import (BankRecError, description_similarity,
                            import_book_entries, import_statement,
                            reconcile_files, write_bankrec_csv)
from jarvis.cli import main
from jarvis.entry import EntryError
from jarvis.maintenance import (MaintenanceError, check_for_update,
                                create_backup, entry_report_pdf,
                                format_features, master_add,
                                master_list, master_remove,
                                optional_features, restore_backup,
                                verify_backup, write_pdf_report)
from jarvis.sales import build_sales_plan, validate_sales
from jarvis.voucher import (build_voucher_plan, enter_vouchers,
                            validate_receipt)

STATEMENT = """Sample Bank statement (synthetic),,,,
Date,Description,Withdrawal,Deposit,Balance,Reference
01/12/2026,Opening balance,,,100000,
02/12/2026,Customer A payment,,50000,150000,
03/12/2026,Supplier B cheque,20000,,130000,CHQ-1001
05/12/2026,Bank charge,500,,129500,
05/12/2026,Bank charge,500,,129000,
"""

BOOK = """Date,Ledger,Debit,Credit,Narration,Reference
2026-12-02,Bank - Sample,50000,,Customer A payment received,
2026-12-04,Bank - Sample,,20000,Supplier B payment,CHQ-1001
2026-12-06,Bank - Sample,10000,,Cash deposit in transit,
"""


def write(path, text):
    Path(path).write_text(text, encoding="utf-8")
    return str(path)


class BankRecTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.statement = write(self.dir / "stmt.csv", STATEMENT)
        self.book = write(self.dir / "book.csv", BOOK)

    def tearDown(self):
        self.tmp.cleanup()

    def test_match_sign_convention_and_summary(self):
        report = reconcile_files(self.statement, self.book)
        summary = report["summary"]
        # Statement deposit matches book DEBIT; statement withdrawal
        # matches book CREDIT (opposite columns, same signed amount).
        self.assertEqual(summary["matched"], 2)
        self.assertEqual(summary["unmatched_statement"], 2)
        self.assertEqual(summary["unmatched_book"], 1)
        self.assertEqual(summary["statement_opening_balance"], "100000")
        self.assertEqual(summary["statement_closing_balance"], "129000")
        self.assertEqual(summary["deposits_in_transit"], "10000")
        self.assertEqual(summary["bank_debits_not_in_book"], "1000")
        self.assertEqual(summary["adjusted_statement_balance"], "139000")
        self.assertEqual(summary["adjusted_book_balance"], "139000")
        self.assertEqual(summary["difference"], "0")
        self.assertFalse(summary["reconciled"])  # unmatched remain
        matched = {(m["statement"]["signed_amount"],
                    m["book"]["debit"], m["book"]["credit"])
                   for m in report["matched"]}
        self.assertIn(("50000", "50000", "0"), matched)
        self.assertIn(("-20000", "0", "20000"), matched)
        # Cheque reference match is high confidence.
        cheque = [m for m in report["matched"]
                  if m["statement"]["reference"] == "CHQ-1001"][0]
        self.assertTrue(cheque["reference_match"])
        self.assertEqual(cheque["confidence"], "high")
        self.assertEqual(cheque["date_diff_days"], 1)

    def test_duplicate_statement_lines_detected(self):
        imported = import_statement(self.statement)
        self.assertEqual(len(imported["duplicates"]), 0)  # balances differ
        dup = write(self.dir / "dup.csv",
                    "Date,Description,Withdrawal,Deposit,Balance\n"
                    "05/12/2026,Bank charge,500,,129500\n"
                    "05/12/2026,Bank charge,500,,129500\n")
        imported = import_statement(dup)
        self.assertEqual(len(imported["duplicates"]), 1)
        self.assertEqual(imported["duplicates"][0]["row"], 2)
        self.assertEqual(imported["duplicates"][0]["duplicate_of_row"], 1)

    def test_bengali_headers_and_digits(self):
        stmt = write(self.dir / "bn.csv",
                     "তারিখ,বিবরণ,উত্তোলন,জমা,ব্যালেন্স\n"
                     '০২/১২/২০২৬,গ্রাহক ক-এর পেমেন্ট,,"৫০,০০০","১,৫০,০০০"\n'
                     "০৩/১২/২০২৬,চার্জ,৫০০,,১৪৯৫০০\n")
        imported = import_statement(stmt)
        self.assertEqual(len(imported["entries"]), 2)
        self.assertEqual(imported["entries"][0]["signed_amount"], "50000")
        self.assertEqual(imported["entries"][0]["date"], "2026-12-02")
        self.assertEqual(imported["entries"][1]["signed_amount"], "-500")

    def test_date_window_and_similarity_disambiguation(self):
        stmt = write(self.dir / "s.csv",
                     "Date,Description,Withdrawal,Deposit\n"
                     "02/12/2026,Customer A payment,,5000\n"
                     "02/12/2026,Customer B payment,,5000\n"
                     "20/12/2026,Late deposit,,7000\n")
        book = write(self.dir / "b.csv",
                     "Date,Ledger,Debit,Credit,Narration\n"
                     "2026-12-02,Bank - Sample,5000,,Customer B payment\n"
                     "2026-12-02,Bank - Sample,5000,,Customer A payment\n"
                     "2026-12-02,Bank - Sample,7000,,Late deposit\n")
        report = reconcile_files(stmt, book, date_window_days=3)
        pairs = {(m["statement"]["description"],
                  m["book"]["description"]) for m in report["matched"]}
        self.assertEqual(pairs, {("Customer A payment",
                                  "Customer A payment"),
                                 ("Customer B payment",
                                  "Customer B payment")})
        # 18 days apart: outside the window, stays unmatched.
        self.assertEqual(report["summary"]["unmatched_statement"], 1)
        self.assertGreater(
            description_similarity("Customer A payment",
                                   "Customer A payment received"), 0.5)
        self.assertEqual(description_similarity("", "x"), 0.0)

    def test_book_bank_ledger_filter_and_voucher_list(self):
        voucher_list = write(
            self.dir / "vouchers.csv",
            "Voucher No,Date,Ledger,Debit,Credit,Narration\n"
            "RV-1,2026-12-02,Bank - Sample,50000,,Customer A\n"
            "RV-1,2026-12-02,Sample Customer A,,50000,Customer A\n"
            "PV-1,2026-12-03,Supplier B,20000,,Supplier B\n"
            "PV-1,2026-12-03,Bank - Sample,,20000,Supplier B\n")
        auto = import_book_entries(voucher_list)
        self.assertEqual(len(auto["entries"]), 2)  # bank lines only
        self.assertIn("bank", auto["note"])
        explicit = import_book_entries(voucher_list,
                                       bank_ledger="bank - sample")
        self.assertEqual(len(explicit["entries"]), 2)
        none = import_book_entries(voucher_list,
                                   bank_ledger="Bank - Other")
        self.assertEqual(len(none["entries"]), 0)

    def test_amount_with_dr_cr_and_csv_export(self):
        stmt = write(self.dir / "s2.csv",
                     "Date,Description,Amount,Type\n"
                     "02/12/2026,Deposit,5000,Cr\n"
                     "03/12/2026,Withdrawal,2000,Dr\n")
        book = write(self.dir / "b2.csv",
                     "Date,Ledger,Amount,Dr/Cr\n"
                     "2026-12-02,Bank - Sample,5000,Debit\n"
                     "2026-12-03,Bank - Sample,2000,Credit\n")
        report = reconcile_files(stmt, book)
        self.assertTrue(report["summary"]["reconciled"])
        out = write_bankrec_csv(report, self.dir / "report.csv")
        with open(out, encoding="utf-8-sig") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[0][0], "status")
        self.assertEqual([r[0] for r in rows[1:3]],
                         ["matched", "matched"])

    def test_bad_file_and_cli(self):
        bad = write(self.dir / "bad.csv", "foo,bar\n1,2\n")
        with self.assertRaises(BankRecError):
            import_statement(bad)
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["bankrec", "report", self.statement, self.book,
                         "--report", str(self.dir / "cli.csv")])
        self.assertEqual(code, 2)  # unmatched lines remain
        self.assertIn("Bank reconciliation", out.getvalue())
        self.assertTrue((self.dir / "cli.csv").exists())


RECEIPT_3_LINE = [
    {"Voucher No": "RV-1", "Date": "20/12/2026",
     "Ledger": "Sample Customer A", "Credit": "4000"},
    {"Voucher No": "RV-1", "Date": "20/12/2026",
     "Ledger": "Sample Customer B", "Credit": "2000"},
    {"Voucher No": "RV-1", "Date": "20/12/2026",
     "Ledger": "Cash", "Debit": "6000"},
]

CALIBRATED = {
    "window_rect": [0, 0, 1000, 800],
    "exact_match_verification": "user_confirm",
    "net_amount_verification": "user_confirm",
    "save_yes_dialog": {"enabled": True, "yes_key": "enter"},
    "post_save_behavior": "fresh Add screen (synthetic test)",
}


class FakeGui:
    def __init__(self):
        self.calls = []

    def click(self, x, y):
        self.calls.append(("click", x, y))

    def write(self, value, interval=0):
        self.calls.append(("write", value))

    def press(self, key):
        self.calls.append(("press", key))

    def hotkey(self, *keys):
        self.calls.append(("hotkey", keys))

    def screenshot(self, path):
        self.calls.append(("screenshot", path))


class MultiLineVoucherTests(unittest.TestCase):
    def setUp(self):
        report = validate_receipt(RECEIPT_3_LINE)
        self.assertTrue(report["ok"], report["errors"])
        self.vouchers = report["vouchers"]

    def test_default_blocks_live_but_plan_shows_extra_steps(self):
        plan = build_voucher_plan(self.vouchers, voucher_type="receipt")
        self.assertFalse(plan["ready_for_live"])
        self.assertTrue(plan["multi_line"]["requires_confirm"])
        warns = [s for s in plan["steps"] if s["action"] == "warn"]
        self.assertTrue(warns[0]["placeholder"])
        # Per-extra-line steps are still emitted for review.
        dr_cr = [s for s in plan["steps"]
                 if s["action"] == "verify_dr_cr"]
        self.assertEqual([s["expected"] for s in dr_cr], ["Cr", "Dr"])
        self.assertFalse([s for s in plan["steps"]
                          if s["action"] == "pause_confirm"
                          and s.get("multi_line")])

    def test_confirm_plan_steps(self):
        plan = build_voucher_plan(self.vouchers, voucher_type="receipt",
                                  confirm_multi_line=True)
        self.assertEqual(plan["multi_line"]["confirm_mode"],
                         "user_confirm")
        self.assertFalse(plan["multi_line"]["requires_confirm"])
        self.assertFalse(any("more than 2" in m
                             for m in plan["placeholders_missing"]))
        actions = [s["action"] for s in plan["steps"]]
        self.assertIn("pause_confirm", actions)
        # Each extra line: Dr/Cr verify -> ledger type -> Enter ->
        # exact-match verify -> select-all -> amount type.
        steps = plan["steps"]
        for ledger in ("Sample Customer B", "Cash"):
            type_at = next(i for i, s in enumerate(steps)
                           if s["action"] == "type"
                           and s.get("field") == "ledger"
                           and s.get("value") == ledger)
            self.assertEqual(steps[type_at - 1]["action"],
                             "verify_dr_cr")
            self.assertEqual(steps[type_at + 1]["action"], "press")
            self.assertEqual(steps[type_at + 1]["key"], "enter")
            self.assertEqual(steps[type_at + 2]["action"],
                             "verify_exact_match")
            self.assertEqual(steps[type_at + 2]["expected"], ledger)
        select_alls = [s for s in steps if s["action"] == "hotkey"
                       and s.get("multi_line")]
        self.assertEqual(len(select_alls), 2)
        typed_amounts = [(s["field"], s["value"]) for s in steps
                         if s["action"] == "type"
                         and s.get("field") in ("debit", "credit")]
        self.assertEqual(typed_amounts, [("credit", "4000"),
                                         ("credit", "2000"),
                                         ("debit", "6000")])

    def test_config_mode_and_dr_cr_methods(self):
        plan = build_voucher_plan(
            self.vouchers,
            {**CALIBRATED, "multi_line_confirm_mode": "user_confirm"},
            voucher_type="receipt")
        self.assertTrue(plan["ready_for_live"], plan["placeholders_missing"])
        typed = build_voucher_plan(
            self.vouchers,
            {"multi_line_confirm_mode": "allow",
             "multi_line_dr_cr_method": "type_prefix"},
            voucher_type="receipt")
        prefixes = [s["value"] for s in typed["steps"]
                    if s["action"] == "type"
                    and s.get("field") == "dr_cr"]
        self.assertEqual(prefixes, ["Cr", "Dr"])
        keyed = build_voucher_plan(
            self.vouchers,
            {"multi_line_confirm_mode": "user_confirm",
             "multi_line_dr_cr_method": "press_key"},
            voucher_type="receipt")
        self.assertTrue(any("multi_line_dr_cr_key" in m
                            for m in keyed["placeholders_missing"]))

    def test_live_requires_confirm_flag(self):
        with self.assertRaises(EntryError) as ctx:
            enter_vouchers(self.vouchers, target="desktop",
                           config=CALIBRATED, voucher_type="receipt",
                           yes=True, gui=FakeGui(),
                           confirm_fn=lambda prompt: "y")
        self.assertIn("--confirm-multi-line", str(ctx.exception))

    def test_live_supervised_execution(self):
        gui = FakeGui()
        prompts = []
        with tempfile.TemporaryDirectory() as tmp:
            summary = enter_vouchers(
                self.vouchers, target="desktop", config=CALIBRATED,
                voucher_type="receipt", yes=True, gui=gui,
                confirm_fn=lambda prompt: prompts.append(prompt) or "y",
                confirm_multi_line=True,
                checkpoint_path=str(Path(tmp) / "cp.json"),
                report_path=str(Path(tmp) / "report.csv"))
        self.assertEqual(summary["success"], 1, summary["results"])
        self.assertTrue(any("more than 2 lines" in p for p in prompts))
        self.assertTrue(any("Dr/Cr" in p for p in prompts))
        writes = [c[1] for c in gui.calls if c[0] == "write"]
        self.assertIn("Sample Customer B", writes)
        self.assertIn("6000", writes)

    def test_live_user_says_no_stops_before_save(self):
        gui = FakeGui()
        answers = iter(["n"])
        with tempfile.TemporaryDirectory() as tmp:
            summary = enter_vouchers(
                self.vouchers, target="desktop", config=CALIBRATED,
                voucher_type="receipt", yes=True, gui=gui,
                confirm_fn=lambda prompt: next(answers, "y"),
                confirm_multi_line=True,
                checkpoint_path=str(Path(tmp) / "cp.json"))
        self.assertEqual(summary["failed"], 1)
        writes = [c[1] for c in gui.calls if c[0] == "write"]
        self.assertNotIn("Sample Customer A", writes)  # paused first


class SalesVatTests(unittest.TestCase):
    def _plan_vat(self, rows, config=None, **validate_kwargs):
        report = validate_sales(rows, **validate_kwargs)
        plan = build_sales_plan(report["invoices"], config)
        typed = [(s["field"], s["value"]) for s in plan["steps"]
                 if s["action"] == "type"
                 and s.get("field") in ("vat", "discount")]
        return report, plan, typed

    def test_vat_amount_typed_nonzero_skipped_zero(self):
        rows = [
            {"Invoice No": "S1", "Date": "20/12/2026",
             "Customer": "Cash", "Item": "Sample A", "Quantity": "2",
             "Rate": "1000", "VAT": "300", "Line Amount": "2300",
             "Invoice Total": "2300"},
            {"Invoice No": "S2", "Date": "20/12/2026",
             "Customer": "Cash", "Item": "Sample A", "Quantity": "1",
             "Rate": "1000", "VAT": "0", "Line Amount": "1000",
             "Invoice Total": "1000"},
        ]
        report, _plan, typed = self._plan_vat(rows)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(typed, [("vat", "300")])

    def test_vat_percent_column_resolved_to_amount(self):
        rows = [{"Invoice No": "S2", "Date": "20/12/2026",
                 "Customer": "Cash", "Item": "Sample A",
                 "Quantity": "2", "Rate": "1000", "VAT %": "15",
                 "Line Amount": "2300", "Invoice Total": "2300"}]
        report, _plan, typed = self._plan_vat(rows)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["invoices"][0]["lines"][0]["vat_amount"],
                         "300")
        self.assertEqual(typed, [("vat", "300")])  # amount, not "15"

    def test_vat_percent_string_and_discount_percent(self):
        rows = [{"Invoice No": "S1", "Date": "20/12/2026",
                 "Customer": "Cash", "Item": "Sample A",
                 "Quantity": "10", "Rate": "1000", "Discount": "10%",
                 "VAT": "5%", "Line Amount": "9500",
                 "Invoice Total": "9500"}]
        report, _plan, typed = self._plan_vat(rows)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(typed, [("discount", "1000"), ("vat", "500")])

    def test_vat_percent_net_base_and_mismatch(self):
        rows = [{"Invoice No": "S3", "Date": "20/12/2026",
                 "Customer": "Cash", "Item": "Sample A",
                 "Quantity": "10", "Rate": "1000", "Discount": "1000",
                 "VAT %": "10", "Line Amount": "9900",
                 "Invoice Total": "9900"}]
        report, _plan, typed = self._plan_vat(
            rows, vat_percent_base="net")
        self.assertTrue(report["ok"], report["errors"])
        self.assertIn(("vat", "900"), typed)
        bad = [{"Invoice No": "S4", "Date": "20/12/2026",
                "Customer": "Cash", "Item": "Sample A", "Quantity": "1",
                "Rate": "1000", "VAT": "200", "VAT %": "15",
                "Line Amount": "1200", "Invoice Total": "1200"}]
        report = validate_sales(bad)
        self.assertIn("vat_percent_mismatch",
                      [e["kind"] for e in report["errors"]])

    def test_vat_entry_mode_percent_opt_in(self):
        rows = [{"Invoice No": "S2", "Date": "20/12/2026",
                 "Customer": "Cash", "Item": "Sample A",
                 "Quantity": "2", "Rate": "1000", "VAT %": "15",
                 "Line Amount": "2300", "Invoice Total": "2300"}]
        _report, plan, typed = self._plan_vat(
            rows, config={"vat_entry_mode": "percent"})
        self.assertEqual(typed, [("vat", "15")])
        note = next(s["note"] for s in plan["steps"]
                    if s["action"] == "type"
                    and s.get("field") == "vat")
        self.assertIn("UNVERIFIED", note)


class BackupRestoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "master").mkdir()
        (self.dir / "master" / "ledgers.txt").write_text(
            "Cash\nBank - Sample\n", encoding="utf-8")
        (self.dir / "profiles").mkdir()
        (self.dir / "profiles" / "sales.json").write_text(
            "{}", encoding="utf-8")
        (self.dir / "reports").mkdir()
        (self.dir / "reports" / "r.csv").write_text(
            "index,status\n0,success\n", encoding="utf-8")
        self.env = self.dir / ".env"
        self.env.write_text(
            "GEMINI_API_KEY=synthetic-secret-value\n"
            "JARVIS_LANGUAGE=bn-BD\n", encoding="utf-8")
        self.sources = {
            "env_file": self.env, "env_example": self.dir / "nope",
            "db_file": self.dir / "no.db",
            "master_dir": self.dir / "master",
            "profiles_dir": self.dir / "profiles",
            "reports_dir": self.dir / "reports",
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_backup_is_secret_safe_by_default(self):
        out = self.dir / "backup.zip"
        result = create_backup(out, sources=self.sources)
        self.assertFalse(result["include_secrets"])
        with zipfile.ZipFile(out) as archive:
            names = archive.namelist()
            self.assertIn("settings/settings.env", names)
            self.assertNotIn("settings/.env", names)
            self.assertIn("master/ledgers.txt", names)
            self.assertIn("profiles/sales.json", names)
            self.assertIn("reports/r.csv", names)
            for name in names:
                self.assertNotIn(b"synthetic-secret-value",
                                 archive.read(name), name)
            manifest = json.loads(archive.read("manifest.json"))
        self.assertFalse(manifest["include_secrets"])
        self.assertTrue(verify_backup(out)["ok"])
        with self.assertRaises(MaintenanceError):
            create_backup(out, sources=self.sources)  # exists, no force

    def test_include_secrets_warns_and_stores_env(self):
        out = self.dir / "secret.zip"
        result = create_backup(out, include_secrets=True,
                               sources=self.sources)
        self.assertIn("warning", result)
        with zipfile.ZipFile(out) as archive:
            self.assertIn(b"synthetic-secret-value",
                          archive.read("settings/.env"))

    def test_restore_requires_confirm_and_merges_settings(self):
        out = self.dir / "backup.zip"
        create_backup(out, sources=self.sources)
        with self.assertRaises(MaintenanceError):
            restore_backup(out)  # not confirmed
        dest_root = self.dir / "restored"
        dest_root.mkdir()
        live_env = dest_root / ".env"
        live_env.write_text("GEMINI_API_KEY=live-secret-keep-me\n",
                            encoding="utf-8")
        destinations = {
            "env_file": live_env, "env_example": dest_root / ".env.example",
            "db_file": dest_root / "jarvis.db",
            "master_dir": dest_root / "master",
            "profiles_dir": dest_root / "profiles",
            "reports_dir": dest_root / "reports",
        }
        result = restore_backup(out, confirmed=True,
                                destinations=destinations)
        self.assertTrue(result["restored"])
        env_text = live_env.read_text(encoding="utf-8")
        self.assertIn("live-secret-keep-me", env_text)  # secret kept
        self.assertIn("JARVIS_LANGUAGE=bn-BD", env_text)  # merged
        self.assertEqual(
            (dest_root / "master" / "ledgers.txt").read_text(
                encoding="utf-8"),
            "Cash\nBank - Sample\n")
        self.assertTrue(result["backed_up_existing"])

    def test_tampered_and_zip_slip_backups_rejected(self):
        out = self.dir / "backup.zip"
        create_backup(out, sources=self.sources)
        tampered = self.dir / "tampered.zip"
        with zipfile.ZipFile(out) as src, \
                zipfile.ZipFile(tampered, "w") as dst:
            for name in src.namelist():
                data = src.read(name)
                if name == "master/ledgers.txt":
                    data = b"Forged\n"
                dst.writestr(name, data)
        self.assertFalse(verify_backup(tampered)["ok"])
        with self.assertRaises(MaintenanceError):
            restore_backup(tampered, confirmed=True,
                           destinations=self.sources)
        evil_data = b"evil"
        manifest = {"format": "jarvis-backup", "files": [
            {"arcname": "../evil.txt", "kind": "extra",
             "size": len(evil_data),
             "sha256": hashlib.sha256(evil_data).hexdigest()}]}
        evil = self.dir / "evil.zip"
        with zipfile.ZipFile(evil, "w") as archive:
            archive.writestr("../evil.txt", evil_data)
            archive.writestr("manifest.json", json.dumps(manifest))
        with self.assertRaises(MaintenanceError):
            restore_backup(evil, confirmed=True,
                           destinations=self.sources)
        self.assertFalse((self.dir.parent / "evil.txt").exists())


class UpdatePdfFeaturesMasterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_update_check_states(self):
        self.assertEqual(check_for_update(env={})["status"],
                         "not_configured")
        version_file = write(self.dir / "version.txt", "9.9.9\n")
        result = check_for_update(source=version_file)
        self.assertEqual(result["status"], "update_available")
        self.assertIn("ডাউনলোড", result["message_bn"])
        same = write(self.dir / "same.json",
                     json.dumps({"version": "1.1.1"}))
        self.assertEqual(
            check_for_update(source=same,
                             current_version="1.1.1")["status"],
            "up_to_date")
        offline = check_for_update(
            source="https://example.invalid/version.txt",
            fetcher=lambda url: (_ for _ in ()).throw(OSError("down")))
        self.assertEqual(offline["status"], "offline")
        self.assertIn("ইন্টারনেট", offline["message_bn"])
        env_result = check_for_update(
            env={"JARVIS_UPDATE_FILE": version_file})
        self.assertEqual(env_result["status"], "update_available")

    def test_pdf_writer_and_bengali_fallback(self):
        out = self.dir / "report.pdf"
        result = write_pdf_report(
            out, "JARVIS entry report",
            ["সফল: 3", "ব্যর্থ: 1", "Voucher RV-1 total 6000"]
            + [f"line {i}" for i in range(60)])
        data = out.read_bytes()
        self.assertTrue(data.startswith(b"%PDF-1.4"))
        self.assertTrue(data.rstrip().endswith(b"%%EOF"))
        self.assertGreaterEqual(result["pages"], 2)
        self.assertTrue(result["bengali_fallback"])
        self.assertIn(b"successful", data)
        self.assertIn(b"no Bengali font", data)
        report_csv = write(
            self.dir / "rep.csv",
            "index,record_hash,status,message,record_json\n"
            '0,abc,success,ok,"{""voucher_no"": ""RV-1""}"\n'
            "1,def,failed,boom,{}\n")
        pdf = entry_report_pdf(report_csv, self.dir / "rep.pdf")
        self.assertEqual(pdf["pages"], 1)
        self.assertIn(b"RV-1", (self.dir / "rep.pdf").read_bytes())

    def test_optional_features_install_commands(self):
        features = {f["name"]: f for f in optional_features()}
        for name in ("web_entry", "caldav", "voice", "ocr"):
            self.assertIn(name, features)
            self.assertIn("pip install", features[name]["install"])
        self.assertIn("playwright install chromium",
                      features["web_entry"]["extra"])
        text = format_features()
        self.assertIn("pip install caldav", text)
        self.assertIn("SpeechRecognition", text)
        from jarvis.mailcal import caldav_available, calendar_status

        self.assertIsInstance(caldav_available(), bool)
        self.assertIn("caldav_installed", calendar_status(env={}))

    def test_master_editor(self):
        master_dir = self.dir / "master"
        added = master_add("party", ["Sample Party A", "Sample Party B"],
                           master_dir=master_dir)
        self.assertEqual(added["total"], 2)
        again = master_add("party", ["sample party a"],
                           master_dir=master_dir)
        self.assertEqual(again["added"], [])
        self.assertEqual(again["skipped"], ["sample party a"])
        listed = master_list("party", master_dir=master_dir)
        self.assertEqual(listed["names"],
                         ["Sample Party A", "Sample Party B"])
        removed = master_remove("party", ["SAMPLE PARTY B"],
                                master_dir=master_dir)
        self.assertEqual(removed["total"], 1)
        with self.assertRaises(MaintenanceError):
            master_remove("party", ["No Such Party"],
                          master_dir=master_dir)
        with self.assertRaises(MaintenanceError):
            master_add("party", ["  "], master_dir=master_dir)
        with self.assertRaises(MaintenanceError):
            master_add("party", ["Bad = Name"], master_dir=master_dir)
        with self.assertRaises(MaintenanceError):
            master_list("unknown-kind", master_dir=master_dir)
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["master", "add", "--kind", "bank",
                         "--master-dir", str(master_dir),
                         "Bank - Sample"])
            code2 = main(["master", "list", "--kind", "bank",
                          "--master-dir", str(master_dir)])
        self.assertEqual((code, code2), (0, 0))
        self.assertIn("Bank - Sample", out.getvalue())

    def test_cli_doctor_features_update_and_report_pdf(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["features"]), 0)
            self.assertEqual(main(["doctor"]), 0)
        self.assertIn("pip install playwright", out.getvalue())
        version_file = write(self.dir / "version.txt", "9.9.9")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(
                main(["update-check", "--source", version_file]), 0)
        self.assertIn("9.9.9", out.getvalue())

    def test_cli_enter_report_pdf_and_voucher_plan_flag(self):
        sales = write(self.dir / "sales.csv",
                      "Invoice No,Date,Customer,Item,Quantity,Rate,"
                      "VAT %,Line Amount,Invoice Total\n"
                      "S1,20/12/2026,Cash,Sample A,2,1000,15,2300,2300\n")
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["enter", sales, "--entry-type", "sales",
                         "--target", "dry-run", "--yes",
                         "--output", str(self.dir / "entered.csv"),
                         "--checkpoint", str(self.dir / "cp.json"),
                         "--report", str(self.dir / "report.csv"),
                         "--report-pdf", str(self.dir / "report.pdf")])
        self.assertEqual(code, 0, out.getvalue())
        self.assertTrue((self.dir / "report.pdf").exists())
        receipt = write(self.dir / "receipt.csv",
                        "Voucher No,Date,Ledger,Credit,Debit\n"
                        "RV-1,20/12/2026,Sample Customer A,4000,\n"
                        "RV-1,20/12/2026,Sample Customer B,2000,\n"
                        "RV-1,20/12/2026,Cash,,6000\n")
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["receipt-plan", receipt,
                         "--confirm-multi-line"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("PAUSE", out.getvalue())
        self.assertIn("verify Dr/Cr prefix is 'Cr'", out.getvalue())


if __name__ == "__main__":
    unittest.main()
