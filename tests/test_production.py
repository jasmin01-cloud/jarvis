"""Production v1.0 tests: brain, master data, stop, summary, self-test."""
import tempfile
import unittest
from pathlib import Path

from jarvis.brain import (MODULE_FIELDS, chat, execute_plan,
                          extract_entry_records, plan_command)
from jarvis.entry import (clear_stop, make_stop_fn, request_stop,
                          stop_requested, summarize_results,
                          write_summary)
from jarvis.masterdata import (MasterDataError, append_master_names,
                               dedupe_names, import_master_list,
                               load_master_list, names_from_records,
                               save_master_list, unknown_names)
from jarvis.purchase import EmergencyStop, _execute_steps
from jarvis.selftest import format_self_test, run_self_test
from jarvis.store import Store

ROOT = Path(__file__).resolve().parents[1]
VOUCHER_DIR = ROOT / "examples" / "troyee" / "voucher"


class FakeRouter:
    def __init__(self, reply="ঠিক আছে"):
        self.reply = reply
        self.prompts = []

    def ask(self, prompt, provider=None):
        self.prompts.append(prompt)
        return self.reply


class MasterDataTests(unittest.TestCase):
    def test_dedupe_exact_spelling(self):
        self.assertEqual(
            dedupe_names(["Cash", " cash", "Bank - Sample", "# note",
                          "", "Bank  -  Sample"]),
            ["Cash", "Bank - Sample"])

    def test_import_txt_and_ledger_types(self):
        names = import_master_list(VOUCHER_DIR / "bank-ledgers.example.txt")
        self.assertEqual(names, ["Cash"])
        types = import_master_list(VOUCHER_DIR / "ledger-types.example.txt")
        self.assertIn("Cash", types)
        self.assertIn("Bank - Sample", types)

    def test_import_csv_header_and_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "items.csv"
            path.write_text("Item Name,Qty\nSample Item,3\nOther Item,1\n",
                            encoding="utf-8")
            self.assertEqual(import_master_list(path),
                             ["Sample Item", "Other Item"])
            with self.assertRaises(MasterDataError):
                import_master_list(path, column="Missing")

    def test_names_from_records(self):
        records = [{"Party Name": "Sample A"}, {"Party Name": "Sample B"}]
        self.assertEqual(names_from_records(records),
                         ["Sample A", "Sample B"])

    def test_save_load_append_add_later(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "banks.txt"
            save_master_list(["Cash"], path)
            result = append_master_names(
                path, ["Bank - Sample", "Cash", "Bank - Sample B"])
            self.assertEqual(result["added"],
                             ["Bank - Sample", "Bank - Sample B"])
            self.assertEqual(result["skipped"], ["Cash"])
            self.assertEqual(load_master_list(path),
                             ["Cash", "Bank - Sample", "Bank - Sample B"])

    def test_unknown_names(self):
        records = [{"Ledger": "Cash"}, {"Ledger": "Mystery"},
                   {"Ledger": "Mystery"}, {"Ledger": ""}]
        self.assertEqual(unknown_names(records, "Ledger", ["Cash"]),
                         ["Mystery"])

    def test_missing_file_error_bengali(self):
        with self.assertRaises(MasterDataError):
            import_master_list("/no/such/file.txt")


class BrainTests(unittest.TestCase):
    def test_chat_memory_and_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            with Store(Path(tmp) / "t.db") as store:
                store.remember("User prefers Bengali replies")
                router = FakeRouter("হ্যাঁ, মনে আছে")
                reply = chat("আমার পছন্দ মনে আছে?", router=router,
                             store=store)
                self.assertEqual(reply, "হ্যাঁ, মনে আছে")
                self.assertIn("Bengali", router.prompts[0])
                history = store.chat_history()
                self.assertEqual([h["role"] for h in history],
                                 ["user", "assistant"])

    def test_plan_rules_bengali_english(self):
        self.assertEqual(
            plan_command("open calculator", use_llm=False)
            ["actions"][0]["action"], "open")
        self.assertEqual(
            plan_command("স্ক্রিনশট নাও", use_llm=False)
            ["actions"][0]["action"], "screenshot")
        plan = plan_command("run dir", use_llm=False)
        self.assertTrue(plan["needs_confirmation"])
        self.assertTrue(plan["actions"][0]["risky"])

    def test_plan_chat_fallback(self):
        plan = plan_command("আজ আবহাওয়া কেমন", use_llm=False)
        self.assertEqual(plan["actions"][0]["action"], "chat")

    def test_execute_risky_held_without_confirmation(self):
        plan = plan_command("run dir", use_llm=False)
        with tempfile.TemporaryDirectory() as tmp:
            with Store(Path(tmp) / "t.db") as store:
                results = execute_plan(plan, confirmed=False, store=store)
        self.assertEqual(results[0]["status"], "needs_confirmation")

    def test_execute_remember_and_audit(self):
        plan = plan_command("remember test fact", use_llm=False)
        with tempfile.TemporaryDirectory() as tmp:
            with Store(Path(tmp) / "t.db") as store:
                results = execute_plan(plan, store=store)
                self.assertEqual(results[0]["status"], "success")
                self.assertTrue(store.recall("test fact"))
                self.assertTrue(store.audit_entries())

    def test_extract_records_csv(self):
        result = extract_entry_records(
            VOUCHER_DIR / "contra-vouchers.example.csv", module="contra")
        self.assertEqual(result["source"], "document")
        self.assertEqual(len(result["records"]), 4)
        self.assertFalse(result["is_register"])

    def test_extract_register_flagged(self):
        result = extract_entry_records(
            VOUCHER_DIR / "contra-voucher-list-synthetic.csv",
            module="contra")
        self.assertTrue(result["is_register"])

    def test_module_fields_all_modules(self):
        self.assertEqual(set(MODULE_FIELDS),
                         {"purchase", "sales", "payment", "receipt",
                          "journal", "contra"})


class StopAndSummaryTests(unittest.TestCase):
    def test_stop_file_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "STOP"
            self.assertFalse(stop_requested(path))
            request_stop(path)
            self.assertTrue(stop_requested(path))
            self.assertTrue(make_stop_fn(path)())
            clear_stop(path)
            self.assertFalse(stop_requested(path))

    def test_executor_emergency_stop(self):
        class Gui:
            def __init__(self):
                self.clicks = []

            def click(self, x, y):
                self.clicks.append((x, y))

        gui = Gui()
        steps = [{"action": "click", "xy": [1, 2]},
                 {"action": "click", "xy": [3, 4]}]
        calls = {"n": 0}

        def stop_after_first():
            calls["n"] += 1
            return calls["n"] > 1

        with self.assertRaises(EmergencyStop):
            _execute_steps(steps, gui, stop_fn=stop_after_first)
        self.assertEqual(gui.clicks, [(1, 2)])

    def test_summary_counts_and_file(self):
        results = [
            {"index": 0, "status": "success", "message": "ok",
             "record": {}},
            {"index": 1, "status": "failed", "message": "bad",
             "record": {"voucher_no": "CV-T"}},
            {"index": 2, "status": "skipped", "message": "dup",
             "record": {}},
        ]
        summary = summarize_results(results)
        self.assertEqual((summary["success"], summary["failed"],
                          summary["skipped"]), (1, 1, 1))
        self.assertIn("সফল 1", summary["summary_bn"])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "summary.txt"
            write_summary(path, results)
            self.assertIn("FAILED #1", path.read_text(encoding="utf-8"))


class SelfTestTests(unittest.TestCase):
    def test_self_test_all_pass(self):
        result = run_self_test()
        self.assertTrue(result["ok"], format_self_test(result))
        self.assertGreaterEqual(result["total"], 13)


if __name__ == "__main__":
    unittest.main()
