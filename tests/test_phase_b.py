"""Offline tests: accounting validation + Phase B features.

Run:  python -m unittest discover -s tests -v
"""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from jarvis.accounting import parse_amount, validate_accounting
from jarvis.calibrate import (
    CalibrateError,
    build_desktop_config,
    capture_coordinates_interactive,
    parse_coordinates,
)
from jarvis.config import Settings
from jarvis.files import apply_organize, organize_plan, search_files, undo_moves
from jarvis.skills import is_enabled, list_skills, set_skill
from jarvis.store import Store, parse_when
from jarvis.vision import VisionError, ask_about_image, ocr_pdf
from jarvis.voice import VoiceError, listen_once, speak, voice_status

BALANCED = [
    {"Voucher No": "JV-001", "Date": "23/12/2026", "Ledger": "Office Rent",
     "Debit": "১৫,০০০", "Credit": "", "Narration": "Rent"},
    {"Voucher No": "JV-001", "Date": "23/12/2026", "Ledger": "Cash",
     "Debit": "", "Credit": "15000", "Narration": "Rent"},
]


class AccountingTests(unittest.TestCase):
    def test_balanced_voucher_passes(self):
        report = validate_accounting(BALANCED)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["total_debit"], "15000")
        self.assertTrue(report["vouchers"][0]["balanced"])

    def test_unbalanced_voucher_fails(self):
        records = [dict(r) for r in BALANCED]
        records[1]["Credit"] = "14000"
        report = validate_accounting(records)
        self.assertFalse(report["ok"])
        self.assertIn("unbalanced_voucher",
                      [e["kind"] for e in report["errors"]])

    def test_duplicate_voucher_line_and_conflicting_dates(self):
        records = BALANCED + [dict(BALANCED[0])]
        kinds = [e["kind"] for e in validate_accounting(records)["errors"]]
        self.assertIn("duplicate_voucher_line", kinds)

        conflict = BALANCED + [
            {"voucher_no": "JV-001", "date": "2026-12-24", "ledger": "Bank",
             "debit": "100", "credit": ""},
            {"voucher_no": "JV-001", "date": "2026-12-24", "ledger": "Cash",
             "debit": "", "credit": "100"},
        ]
        kinds = [e["kind"] for e in validate_accounting(conflict)["errors"]]
        self.assertIn("duplicate_voucher_no", kinds)

    def test_bad_date_amount_and_blank_ledger(self):
        records = [
            {"voucher_no": "JV-9", "date": "32/13/2026", "ledger": "",
             "debit": "abc", "credit": ""},
            {"voucher_no": "JV-9", "date": "2026-12-23", "ledger": "Cash",
             "debit": "500", "credit": "500"},
            {"voucher_no": "JV-9", "date": "2026-12-23", "ledger": "Bank",
             "debit": "-500", "credit": ""},
        ]
        kinds = [e["kind"] for e in validate_accounting(records)["errors"]]
        for expected in ("bad_date", "missing_ledger", "bad_amount",
                         "negative_amount", "both_debit_credit"):
            self.assertIn(expected, kinds)

    def test_unknown_ledger_flagged_as_warning(self):
        report = validate_accounting(
            BALANCED, known_ledgers=["Cash", "Bank"])
        self.assertTrue(report["ok"])  # warning, not error
        self.assertEqual([w["kind"] for w in report["warnings"]],
                         ["unknown_ledger"])

    def test_sales_qty_rate_amount(self):
        good = [{"voucher_no": "INV-1", "date": "2026-12-23",
                 "party": "XYZ", "item": "A", "quantity": "10",
                 "rate": "1250", "amount": "12500"}]
        self.assertTrue(validate_accounting(good)["ok"])
        bad = [dict(good[0], amount="12000")]
        kinds = [e["kind"] for e in validate_accounting(bad)["errors"]]
        self.assertIn("qty_rate_mismatch", kinds)

    def test_parse_amount_variants(self):
        self.assertEqual(str(parse_amount("(1,000)")), "-1000")
        self.assertEqual(str(parse_amount("500/-")), "500")
        self.assertIsNone(parse_amount(""))
        with self.assertRaises(ValueError):
            parse_amount("hello")


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "test.db")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_memory_remember_recall_forget(self):
        memory_id = self.store.remember("Troyee desktop version", tags="troyee")
        self.store.remember("Office rent due monthly")
        self.assertEqual(len(self.store.recall("troyee")), 1)
        self.assertEqual(len(self.store.recall()), 2)
        self.assertTrue(self.store.forget(memory_id))
        self.assertEqual(len(self.store.recall()), 1)
        self.assertFalse(self.store.forget(9999))

    def test_reminders_due_and_done(self):
        now = datetime.now(timezone.utc)
        self.store.add_reminder("Past task", now - timedelta(hours=1))
        future_id = self.store.add_reminder("Future task",
                                            now + timedelta(days=1))
        due = self.store.due_reminders(now=now)
        self.assertEqual([r["text"] for r in due], ["Past task"])
        self.assertTrue(self.store.complete_reminder(future_id))
        self.assertEqual(len(self.store.list_reminders()), 1)

    def test_audit_log(self):
        self.store.audit("file_move", "a -> b",
                         undo={"move_back": {"from": "b", "to": "a"}})
        entries = self.store.audit_entries()
        self.assertTrue(any(e["action"] == "file_move" for e in entries))

    def test_parse_when(self):
        now = datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)
        self.assertEqual(parse_when("+30m", now=now),
                         now + timedelta(minutes=30))
        self.assertEqual(parse_when("tomorrow 09:00", now=now).day, 24)
        self.assertEqual(parse_when("2026-12-25 10:30", now=now).hour, 10)
        with self.assertRaises(ValueError):
            parse_when("next week sometime", now=now)


class FileToolTests(unittest.TestCase):
    def test_search_organize_dry_run_apply_undo(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "invoice.xlsx").write_text("x")
            (base / "photo.png").write_text("x")
            (base / "notes.txt").write_text("x")

            found = search_files(base, "*.xlsx")
            self.assertEqual([f["name"] for f in found], ["invoice.xlsx"])

            plan = organize_plan(base)
            self.assertEqual(len(plan), 3)
            # dry-run: nothing moved yet
            self.assertTrue((base / "invoice.xlsx").exists())

            with Store(base / "db.sqlite") as store:
                done = apply_organize(plan, store=store)
                self.assertEqual(len(done), 3)
                self.assertTrue(
                    (base / "Spreadsheets" / "invoice.xlsx").exists())
                self.assertTrue(
                    any(e["action"] == "file_move"
                        for e in store.audit_entries()))
            undone = undo_moves(done)
            self.assertEqual(len(undone), 3)
            self.assertTrue((base / "invoice.xlsx").exists())

    def test_organize_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "Documents").mkdir()
            (base / "Documents" / "a.txt").write_text("old")
            (base / "a.txt").write_text("new")
            done = apply_organize(organize_plan(base))
            self.assertEqual(Path(done[0]["destination"]).name, "a (1).txt")
            self.assertEqual((base / "Documents" / "a.txt").read_text(), "old")


class SkillsTests(unittest.TestCase):
    def test_list_enable_disable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "skills.json"
            names = [s["name"] for s in list_skills(path)]
            self.assertIn("accounting", names)
            self.assertTrue(is_enabled("voice", path))
            set_skill("voice", False, path)
            self.assertFalse(is_enabled("voice", path))
            set_skill("voice", True, path)
            self.assertTrue(is_enabled("voice", path))
            with self.assertRaises(ValueError):
                set_skill("no-such-skill", True, path)


class CalibrateTests(unittest.TestCase):
    def test_parse_and_build_config(self):
        coords = parse_coordinates("date=120,240; ledger=300,240")
        config = build_desktop_config(
            ["date", "ledger"], coordinates=coords, entry_type="journal")
        self.assertEqual(config["first_field_xy"], [120, 240])
        self.assertTrue(config["click_each_field"])
        self.assertIn("{index}", config["screenshot_after"])
        with self.assertRaises(CalibrateError):
            parse_coordinates("date-120")
        with self.assertRaises(CalibrateError):
            build_desktop_config(["date"], coordinates={"nope": [1, 2]})

    def test_interactive_capture_with_fake_position(self):
        positions = iter([(10, 20), (30, 40)])
        coords = capture_coordinates_interactive(
            ["date", "ledger"],
            prompt=lambda _msg: "",
            position_fn=lambda: next(positions))
        self.assertEqual(coords, {"date": [10, 20], "ledger": [30, 40]})


class OptionalDependencyTests(unittest.TestCase):
    def test_voice_graceful_errors(self):
        status = voice_status()
        self.assertIn("language", status)
        if not status["speech_recognition"]:
            with self.assertRaises(VoiceError):
                listen_once()
        if not status["pyttsx3"]:
            with self.assertRaises(VoiceError):
                speak("hello")

    def test_ocr_graceful_error_or_missing_file(self):
        with self.assertRaises(VisionError):
            ocr_pdf("/nonexistent/scanned.pdf")

    def test_vision_ask_mocked_gemini(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "screen.png"
            image.write_bytes(b"\x89PNG fake")
            response = MagicMock()
            response.json.return_value = {
                "candidates": [{"content": {"parts": [
                    {"text": "A voucher entry screen"}]}}]}
            settings = Settings(gemini_api_key="test-key")
            with patch("jarvis.vision.requests.post",
                       return_value=response) as post:
                answer = ask_about_image(image, "What is this?", settings)
            self.assertEqual(answer, "A voucher entry screen")
            payload = post.call_args.kwargs["json"]
            parts = payload["contents"][0]["parts"]
            self.assertIn("inline_data", parts[1])

    def test_vision_ask_needs_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "screen.png"
            image.write_bytes(b"x")
            with self.assertRaises(Exception):
                ask_about_image(image, "?", Settings(gemini_api_key=""))


if __name__ == "__main__":
    unittest.main()
