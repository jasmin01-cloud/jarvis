"""Offline tests: config extension, setup wizard logic, calibration
profiles and GUI headless helpers. No display, no network, no real keys,
no live Troyee.

Run:  python -m unittest tests.test_gui_calibration -v
"""
import csv
import importlib.util
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jarvis import calibrate
from jarvis.calibrate import (
    CalibrateError,
    apply_profile,
    capture_click_point,
    capture_window_rect,
    check_resolution,
    list_profiles,
    load_profile,
    new_profile,
    parse_point,
    parse_rect,
    profile_missing,
    profile_status,
    rescale_profile,
    resolution_changed,
    save_profile,
    test_click,
)
from jarvis.config import (
    Settings,
    load_profiles,
    normalize_language,
    parse_provider_order,
    read_env,
    save_env,
)
from jarvis.gui import (
    MODULES,
    ConfirmBridge,
    LogBuffer,
    StopCheckingGui,
    apply_cell_edit,
    ask_chat,
    build_module_plan,
    build_preview_rows,
    chat_prompt_with_memory,
    dashboard_status,
    grouped_records,
    list_reports,
    load_master_lists,
    load_master_map,
    load_master_names,
    module_config,
    open_report,
    preview_columns,
    report_summary,
    run_entry,
    summarize_report,
    validate_module,
)
from jarvis.setup_wizard import (
    SetupError,
    apply_setup,
    needs_setup,
    setup_status,
    validate_key_format,
    values_from_settings,
)

PURCHASE = [{"Bill No": "PUR-1", "Date": "20/12/2026",
             "Supplier": "ABC Traders", "Item": "Widget", "Unit": "pcs",
             "Quantity": "2", "Rate": "100", "Line Amount": "200",
             "Invoice Total": "200"}]
SALES = [{"Invoice No": "SAL-1", "Date": "20/12/2026", "Customer": "Cash",
          "Sales Ledger": "Sales A/c", "Item": "Widget", "Unit": "pcs",
          "Quantity": "2", "Rate": "100", "Line Amount": "200",
          "Invoice Total": "200"}]
PAYMENT = [{"Voucher No": "PV-1", "Date": "20/12/2026",
            "Party": "Office Rent", "Cash/Bank Ledger": "Cash",
            "Payment Mode": "Cash", "Amount": "500"}]
FAKE_GEMINI_KEY = "AIza" + "x" * 35
FAKE_OPENROUTER_KEY = "sk-or-" + "y" * 32

CLEAN_ENV = {k: v for k, v in os.environ.items()
             if not k.startswith(("JARVIS_", "GEMINI_", "OPENROUTER_"))}


def complete_profile(module="purchase"):
    return new_profile(
        module, screen_size=[1920, 1080], window_rect=[0, 0, 1600, 900],
        click_points={"save": [800, 850], "yes": [700, 500],
                      "apply": [900, 550], "next_cell": [200, 400],
                      "first_field": [200, 100]})


class FakeGui:
    def __init__(self, position=(10, 20), size=(1920, 1080)):
        self.calls = []
        self._position = position
        self._size = size
        self.positions = []

    def position(self):
        if self.positions:
            return self.positions.pop(0)
        return self._position

    def size(self):
        return self._size

    def moveTo(self, x, y):
        self.calls.append(("moveTo", x, y))

    def click(self, x, y):
        self.calls.append(("click", x, y))

    def write(self, text, interval=0):
        self.calls.append(("write", text))

    def press(self, key):
        self.calls.append(("press", key))


class ConfigTests(unittest.TestCase):
    def test_backward_compat_defaults(self):
        settings = Settings(gemini_api_key="abcd1234ef")
        self.assertEqual(settings.masked(settings.gemini_api_key),
                         "abcd...ef")
        self.assertEqual(settings.masked(""), "(not set)")
        self.assertEqual(settings.provider, "auto")
        self.assertEqual(settings.provider_order,
                         ["gemini", "openrouter"])
        self.assertEqual(settings.language, "bn")
        self.assertTrue(settings.has_gemini_key)
        self.assertFalse(settings.has_openrouter_key)

    def test_from_env_mapping_language_and_order(self):
        settings = Settings.from_env(env={
            "GEMINI_API_KEY": "k1", "JARVIS_LANGUAGE": "en-US",
            "JARVIS_PROVIDER_ORDER": "openrouter,gemini",
            "GEMINI_MODEL": "gemini-x", "JARVIS_TIMEOUT": "not-a-number",
            "JARVIS_MASTER_DIR": "/tmp/master-x",
            "JARVIS_PROFILES_DIR": "/tmp/profiles-x"})
        self.assertEqual(settings.language, "en")
        self.assertEqual(settings.provider_order,
                         ["openrouter", "gemini"])
        self.assertEqual(settings.primary_provider, "openrouter")
        self.assertEqual(settings.gemini_model, "gemini-x")
        self.assertEqual(settings.request_timeout, 60)
        self.assertEqual(settings.master_paths["supplier"],
                         Path("/tmp/master-x/suppliers.txt"))
        self.assertEqual(settings.profiles_path, Path("/tmp/profiles-x"))

    def test_normalize_language_and_provider_order(self):
        self.assertEqual(normalize_language("bn-BD"), "bn")
        self.assertEqual(normalize_language("বাংলা"), "bn")
        self.assertEqual(normalize_language("English"), "en")
        self.assertEqual(normalize_language("fr"), "bn")
        self.assertEqual(parse_provider_order("openrouter>gemini"),
                         ["openrouter", "gemini"])
        self.assertEqual(parse_provider_order(["gemini", "gemini", "bogus"]),
                         ["gemini", "openrouter"])
        self.assertEqual(parse_provider_order("", provider="openrouter"),
                         ["openrouter", "gemini"])

    def test_save_env_preserves_other_keys_and_quotes(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            env.write_text("# comment\nOTHER=keep me\n"
                           "GEMINI_API_KEY=old\nGEMINI_API_KEY=dup\n",
                           encoding="utf-8")
            tricky = 'a b#c$d"e\\f'
            save_env({"GEMINI_API_KEY": FAKE_GEMINI_KEY,
                      "JARVIS_MASTER_DIR": tricky}, env)
            text = env.read_text(encoding="utf-8")
            self.assertIn("# comment", text)
            self.assertIn("OTHER=keep me", text)
            self.assertEqual(text.count("GEMINI_API_KEY="), 1)
            values = read_env(env)
            self.assertEqual(values["GEMINI_API_KEY"], FAKE_GEMINI_KEY)
            self.assertEqual(values["JARVIS_MASTER_DIR"], tricky)
            self.assertEqual(values["OTHER"], "keep me")

    @unittest.skipUnless(importlib.util.find_spec("dotenv"),
                         "python-dotenv not installed here")
    def test_save_env_roundtrips_through_dotenv(self):
        from dotenv import dotenv_values

        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            save_env({"A_KEY": 'x y#z$w"v\\u', "B_KEY": "plain-1.2",
                      "C_KEY": "C:\\Users\\Test User\\master"}, env)
            values = dotenv_values(env)
            self.assertEqual(values["A_KEY"], 'x y#z$w"v\\u')
            self.assertEqual(values["B_KEY"], "plain-1.2")
            self.assertEqual(values["C_KEY"],
                             "C:\\Users\\Test User\\master")

    def test_save_env_remove_and_bad_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            env.write_text("A=1\nB=2\n", encoding="utf-8")
            save_env({"A": None}, env)
            self.assertEqual(read_env(env), {"B": "2"})
            with self.assertRaises(ValueError):
                save_env({"bad key": "x"}, env)

    def test_summary_and_to_env_values_hide_secrets(self):
        settings = Settings(gemini_api_key=FAKE_GEMINI_KEY, language="en")
        self.assertNotIn(FAKE_GEMINI_KEY, json.dumps(settings.summary()))
        plain = settings.to_env_values()
        self.assertNotIn("GEMINI_API_KEY", plain)
        self.assertEqual(plain["JARVIS_LANGUAGE"], "en-US")
        with_secrets = settings.to_env_values(include_secrets=True)
        self.assertEqual(with_secrets["GEMINI_API_KEY"], FAKE_GEMINI_KEY)

    def test_load_profiles_from_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            save_profile(complete_profile("sales"), tmp)
            Path(tmp, "broken.json").write_text("{nope", encoding="utf-8")
            profiles = load_profiles(tmp)
            self.assertEqual(sorted(profiles), ["sales"])
            self.assertEqual(profiles["sales"]["module"], "sales")
            settings = Settings(profiles_dir=tmp)
            self.assertIn("sales", settings.load_profiles())
        self.assertEqual(load_profiles("/nonexistent-dir-xyz"), {})


class SetupWizardTests(unittest.TestCase):
    def test_validate_key_format(self):
        self.assertEqual(validate_key_format("gemini", FAKE_GEMINI_KEY)
                         ["level"], "ok")
        self.assertEqual(validate_key_format("openrouter",
                                             FAKE_OPENROUTER_KEY)["level"],
                         "ok")
        self.assertEqual(validate_key_format("gemini", "")["level"],
                         "empty")
        odd = validate_key_format("gemini", "short")
        self.assertEqual(odd["level"], "warning")
        self.assertTrue(odd["ok"])  # unusual shape still saves
        self.assertNotIn("short", odd["message"])
        spaced = validate_key_format("gemini", "abc def")
        self.assertFalse(spaced["ok"])
        with self.assertRaises(SetupError):
            validate_key_format("bogus", "x")

    def test_needs_setup_and_status_masked(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, CLEAN_ENV, clear=True):
            env = Path(tmp) / ".env"
            self.assertTrue(needs_setup(env_path=env))
            env.write_text(f"GEMINI_API_KEY={FAKE_GEMINI_KEY}\n",
                           encoding="utf-8")
            self.assertFalse(needs_setup(env_path=env))
            status = setup_status(env_path=env)
            self.assertNotIn(FAKE_GEMINI_KEY, json.dumps(status))
            self.assertTrue(status["env_exists"])

    def test_apply_setup_saves_and_tests_with_fake_tester(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, CLEAN_ENV, clear=True):
            env = Path(tmp) / ".env"
            env.write_text("# keep\nOTHER=1\n", encoding="utf-8")
            seen = {}

            def fake_tester(settings):
                seen["key"] = settings.gemini_api_key
                return {"gemini": {"ok": True, "message": "fine"},
                        "openrouter": {"ok": False, "skipped": True,
                                       "message": "no key"}}

            result = apply_setup(
                {"gemini_api_key": FAKE_GEMINI_KEY, "language": "en",
                 "provider_order": "openrouter,gemini",
                 "gemini_model": "gemini-2.5-pro",
                 "master_data_dir": str(Path(tmp) / "master"),
                 "profiles_dir": str(Path(tmp) / "profiles"),
                 "reports_dir": str(Path(tmp) / "reports")},
                env_path=env, tester=fake_tester, test=True)
            self.assertTrue(result["saved"])
            self.assertFalse(result["needs_setup"])
            self.assertEqual(seen["key"], FAKE_GEMINI_KEY)
            self.assertTrue(result["test_results"]["gemini"]["ok"])
            values = read_env(env)
            self.assertEqual(values["OTHER"], "1")
            self.assertEqual(values["GEMINI_API_KEY"], FAKE_GEMINI_KEY)
            self.assertNotIn("OPENROUTER_API_KEY", values)
            self.assertEqual(values["JARVIS_LANGUAGE"], "en-US")
            self.assertEqual(values["JARVIS_PROVIDER_ORDER"],
                             "openrouter,gemini")
            self.assertEqual(os.environ["GEMINI_API_KEY"], FAKE_GEMINI_KEY)
            self.assertTrue(Path(tmp, "master").is_dir())

    def test_apply_setup_blank_key_keeps_existing(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, CLEAN_ENV, clear=True):
            env = Path(tmp) / ".env"
            apply_setup({"gemini_api_key": FAKE_GEMINI_KEY}, env_path=env,
                        update_environ=False)
            result = apply_setup({"gemini_api_key": "", "language": "bn"},
                                 env_path=env, update_environ=False)
            self.assertEqual(result["settings"].gemini_api_key,
                             FAKE_GEMINI_KEY)
            self.assertEqual(read_env(env)["JARVIS_LANGUAGE"], "bn-BD")

    def test_apply_setup_require_key_and_clear(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, CLEAN_ENV, clear=True):
            env = Path(tmp) / ".env"
            with self.assertRaises(SetupError):
                apply_setup({}, env_path=env, require_key=True,
                            update_environ=False)
            self.assertFalse(env.exists())
            apply_setup({"openrouter_api_key": FAKE_OPENROUTER_KEY},
                        env_path=env, update_environ=False)
            result = apply_setup({"clear_openrouter_key": True},
                                 env_path=env, update_environ=False)
            self.assertTrue(result["needs_setup"])
            self.assertNotIn("OPENROUTER_API_KEY", read_env(env))

    def test_apply_setup_failed_test_reported_not_raised(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, CLEAN_ENV, clear=True):
            env = Path(tmp) / ".env"

            def boom(_settings):
                raise RuntimeError("network down")

            result = apply_setup({"gemini_api_key": FAKE_GEMINI_KEY},
                                 env_path=env, tester=boom, test=True,
                                 update_environ=False)
            self.assertTrue(result["saved"])
            self.assertFalse(
                result["test_results"]["connection"]["ok"])

    def test_values_from_settings_hides_keys(self):
        values = values_from_settings(
            Settings(gemini_api_key=FAKE_GEMINI_KEY))
        self.assertEqual(values["gemini_api_key"], "")
        self.assertNotIn(FAKE_GEMINI_KEY, json.dumps(values))


class CalibrationProfileTests(unittest.TestCase):
    def test_profile_roundtrip_and_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = save_profile(complete_profile("purchase"), tmp)
            self.assertEqual(path.name, "purchase.json")
            loaded = load_profile("purchase", tmp)
            self.assertEqual(loaded["click_points"]["save"], [800, 850])
            self.assertEqual(profile_missing(loaded), [])
            self.assertIsNone(load_profile("sales", tmp))
            listed = list_profiles(tmp)
            self.assertEqual([p["module"] for p in listed], ["purchase"])
            self.assertTrue(listed[0]["complete"])
            status = profile_status(tmp)
            self.assertEqual(sorted(status), sorted(MODULES))
            self.assertTrue(status["purchase"]["complete"])
            self.assertFalse(status["contra"]["exists"])
            self.assertIn("click_points.save", status["contra"]["missing"])

    def test_profile_missing_per_module(self):
        voucher = new_profile("payment", screen_size=[1920, 1080],
                              window_rect=[0, 0, 800, 600],
                              click_points={"save": [1, 2], "yes": [3, 4]})
        self.assertEqual(profile_missing(voucher), [])
        purchase = new_profile("purchase")
        missing = profile_missing(purchase)
        self.assertIn("window_rect", missing)
        self.assertIn("click_points.apply", missing)
        self.assertIn("click_points.next_cell", missing)

    def test_invalid_profile_rejected(self):
        with self.assertRaises(CalibrateError):
            new_profile("bogus")
        with self.assertRaises(CalibrateError):
            new_profile("sales", click_points={"bogus": [1, 2]})
        with self.assertRaises(CalibrateError):
            new_profile("sales", window_rect=[0, 0, 0, 100])
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "sales.json").write_text("{broken", encoding="utf-8")
            with self.assertRaises(CalibrateError):
                load_profile("sales", tmp)
            status = profile_status(tmp)
            self.assertIn("error", status["sales"])

    def test_parse_point_and_rect_manual(self):
        self.assertEqual(parse_point("820, 640"), [820, 640])
        self.assertEqual(parse_point("820x640"), [820, 640])
        self.assertEqual(parse_rect("0,0,1600,900"), [0, 0, 1600, 900])
        with self.assertRaises(CalibrateError):
            parse_point("abc")
        with self.assertRaises(CalibrateError):
            parse_rect("0,0,1600")

    def test_capture_with_fake_gui_and_manual(self):
        gui = FakeGui(position=(111, 222))
        prompts = []
        point = capture_click_point(
            "save", gui=gui, prompt=lambda p: prompts.append(p) or "")
        self.assertEqual(point, [111, 222])
        self.assertTrue(prompts)
        self.assertEqual(capture_click_point("save", manual="5,6"), [5, 6])
        gui.positions = [(100, 100), (900, 700)]
        rect = capture_window_rect(gui=gui, prompt=lambda _p: "")
        self.assertEqual(rect, [100, 100, 800, 600])
        self.assertEqual(capture_window_rect(manual="0,0,800,600"),
                         [0, 0, 800, 600])

    def test_capture_active_window(self):
        class Window:
            left, top, width, height = 10, 20, 1000, 700

        class GuiWithWindow(FakeGui):
            def getActiveWindow(self):
                return Window()

        self.assertEqual(capture_window_rect(gui=GuiWithWindow()),
                         [10, 20, 1000, 700])

    def test_test_click_moves_and_confirms(self):
        gui = FakeGui()
        result = test_click([300, 400], gui=gui, name="save",
                            confirm_fn=lambda _p: "y")
        self.assertEqual(gui.calls, [("moveTo", 300, 400)])
        self.assertTrue(result["confirmed"])
        self.assertFalse(result["clicked"])  # move-only by default
        result = test_click([300, 400], gui=gui, name="save",
                            confirm_fn=lambda _p: True, do_click=True)
        self.assertTrue(result["clicked"])
        self.assertIn(("click", 300, 400), gui.calls)
        with self.assertRaises(CalibrateError):
            test_click(None, gui=gui)

    def test_resolution_change_detection(self):
        profile = complete_profile()
        self.assertFalse(resolution_changed(profile, [1920, 1080]))
        self.assertTrue(resolution_changed(profile, [1366, 768]))
        check = check_resolution(profile, [1366, 768])
        self.assertTrue(check["changed"])
        self.assertIn("1920x1080", check["warning"])
        self.assertIn("1366x768", check["warning"])
        same = check_resolution(profile, gui=FakeGui(size=(1920, 1080)))
        self.assertFalse(same["changed"])
        self.assertEqual(same["warning"], "")

    def test_rescale_profile(self):
        scaled = rescale_profile(complete_profile(), [960, 540])
        self.assertEqual(scaled["screen_size"], [960, 540])
        self.assertEqual(scaled["click_points"]["save"], [400, 425])
        self.assertEqual(scaled["window_rect"], [0, 0, 800, 450])

    def test_apply_profile_ready_config_purchase(self):
        config = apply_profile(complete_profile("purchase"),
                               current_screen_size=[1920, 1080])
        self.assertEqual(config["window_rect"], [0, 0, 1600, 900])
        self.assertEqual(config["save_xy"], [800, 850])
        self.assertEqual(config["yes_xy"], [700, 500])
        self.assertEqual(config["save_yes_dialog"]["yes_xy"], [700, 500])
        self.assertEqual(config["apply_xy"], [900, 550])
        self.assertEqual(config["add_less_popup"]["apply_xy"], [900, 550])
        self.assertEqual(config["add_less_popup"]["detection"],
                         "user_confirm")
        self.assertEqual(config["next_cell_xy"], [200, 400])
        self.assertEqual(config["exact_match_verification"], "user_confirm")
        self.assertEqual(config["net_amount_verification"], "user_confirm")
        self.assertFalse(config["_calibration"]["resolution_changed"])
        report = validate_module("purchase", PURCHASE)
        plan = build_module_plan("purchase",
                                 grouped_records("purchase", report), config)
        self.assertTrue(plan["ready_for_live"], plan["placeholders_missing"])

    def test_apply_profile_sales_and_voucher_ready(self):
        for module, records in (("sales", SALES), ("payment", PAYMENT)):
            config = apply_profile(complete_profile(module))
            report = validate_module(module, records)
            self.assertTrue(report["ok"], report["errors"])
            plan = build_module_plan(
                module, grouped_records(module, report), config)
            self.assertTrue(plan["ready_for_live"],
                            (module, plan["placeholders_missing"]))

    def test_apply_profile_by_name_and_strict_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            save_profile(complete_profile("journal"), tmp)
            config = apply_profile("journal", profiles_dir=tmp)
            self.assertEqual(config["entry_type"], "journal")
            with self.assertRaises(CalibrateError):
                apply_profile("contra", profiles_dir=tmp)
            with self.assertRaises(CalibrateError):
                apply_profile(complete_profile(),
                              current_screen_size=[800, 600],
                              strict_resolution=True)
            warned = apply_profile(complete_profile(),
                                   current_screen_size=[800, 600])
            self.assertTrue(warned["_calibration"]["resolution_changed"])

    def test_apply_profile_does_not_mutate_base(self):
        base = {"entry_type": "purchase", "save_yes_dialog": {},
                "add_less_popup": {}}
        config = apply_profile(complete_profile(), base_config=base)
        self.assertNotIn("save_xy", base)
        self.assertEqual(config["save_xy"], [800, 850])

    def test_legacy_calibrate_api_still_works(self):
        coords = calibrate.parse_coordinates("date=120,240; ledger=300,240")
        config = calibrate.build_desktop_config(["date", "ledger"], coords)
        self.assertEqual(config["first_field_xy"], [120, 240])
        with tempfile.TemporaryDirectory() as tmp:
            path = calibrate.save_config(config, Path(tmp) / "c.json")
            self.assertTrue(path.exists())


class GuiLogicTests(unittest.TestCase):
    def test_module_registry_six_modules(self):
        self.assertEqual(tuple(MODULES),
                         ("purchase", "sales", "payment", "receipt",
                          "journal", "contra"))
        self.assertEqual(MODULES["payment"].grouped_key, "vouchers")

    def test_preview_columns_and_rows(self):
        records = [{"item": "Widget", "invoice_no": "1", "extra": "x"},
                   {"item": "Gadget", "quantity": "3"}]
        columns = preview_columns(records)
        self.assertEqual(columns[:2], ["invoice_no", "item"])
        cols, rows = build_preview_rows(records)
        self.assertEqual(cols, columns)
        self.assertEqual(rows[1][cols.index("quantity")], "3")
        self.assertEqual(rows[0][cols.index("quantity")], "")

    def test_apply_cell_edit_copies(self):
        records = [{"item": "Widget", "quantity": "2"}]
        edited = apply_cell_edit(records, 0, "quantity", "5")
        self.assertEqual(edited[0]["quantity"], "5")
        self.assertEqual(records[0]["quantity"], "2")
        with self.assertRaises(Exception):
            apply_cell_edit(records, 5, "quantity", "5")

    def test_validate_module_dispatch_and_summary(self):
        for module, records in (("purchase", PURCHASE), ("sales", SALES),
                                ("payment", PAYMENT)):
            report = validate_module(module, records)
            self.assertTrue(report["ok"], (module, report["errors"]))
            summary = summarize_report(report)
            self.assertEqual(summary["errors"], 0)
            self.assertEqual(summary["total_grouped"], 1)
            self.assertEqual(len(grouped_records(module, report)), 1)

    def test_validate_with_master_lists(self):
        report = validate_module(
            "purchase", PURCHASE,
            master_lists={"suppliers": ["Someone Else"],
                          "items": ["Widget"], "ledgers": None})
        kinds = [w["kind"] for w in report["warnings"]]
        self.assertIn("unknown_supplier", kinds)

    def test_master_list_loaders(self):
        with tempfile.TemporaryDirectory() as tmp:
            names_file = Path(tmp) / "suppliers.txt"
            names_file.write_text("ABC Traders\nXYZ Supplier\n",
                                  encoding="utf-8")
            self.assertEqual(load_master_names(names_file),
                             ["ABC Traders", "XYZ Supplier"])
            self.assertIsNone(load_master_names(""))
            map_file = Path(tmp) / "stock.txt"
            map_file.write_text("# comment\nWidget = 10\nGadget,3\n",
                                encoding="utf-8")
            self.assertEqual(load_master_map(map_file),
                             {"Widget": "10", "Gadget": "3"})
            lists = load_master_lists(
                "sales", {"party": names_file, "stock": map_file})
            self.assertEqual(lists["customers"],
                             ["ABC Traders", "XYZ Supplier"])
            self.assertEqual(lists["stock"]["Widget"], "10")

    def test_module_config_without_and_with_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            config, profile, warnings = module_config("purchase", tmp)
            self.assertIsNone(profile)
            self.assertTrue(warnings)
            save_profile(complete_profile("purchase"), tmp)
            config, profile, warnings = module_config(
                "purchase", tmp, current_screen_size=[1920, 1080])
            self.assertIsNotNone(profile)
            self.assertEqual(config["save_xy"], [800, 850])
            self.assertEqual(warnings, [])

    def test_run_entry_progress_and_report(self):
        calls = []

        def fake_enter(module, grouped, config, **kwargs):
            calls.append((module, len(grouped),
                          config.get("start_delay_seconds")))
            return {"results": [{"index": 0, "hash": "h",
                                 "record": {}, "status": "success",
                                 "message": "ok"}]}

        progress = []
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "report.csv"
            summary = run_entry(
                "payment", [{"a": 1}, {"b": 2}, {"c": 3}],
                {"start_delay_seconds": 5}, enter_fn=fake_enter,
                progress_cb=lambda d, t, r: progress.append((d, t)),
                report_path=report_path)
            self.assertEqual(summary["success"], 3)
            self.assertFalse(summary["stopped"])
            self.assertEqual(progress, [(1, 3), (2, 3), (3, 3)])
            # Countdown only before the first record.
            self.assertEqual([c[2] for c in calls], [5, 0, 0])
            with open(report_path, encoding="utf-8-sig") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 3)

    def test_run_entry_stop_between_records(self):
        stop = threading.Event()

        def fake_enter(module, grouped, config, **kwargs):
            stop.set()  # user presses Stop during first record
            return {"results": [{"index": 0, "hash": "h", "record": {},
                                 "status": "success", "message": "ok"}]}

        summary = run_entry("purchase", [{"a": 1}, {"b": 2}], {},
                            enter_fn=fake_enter, stop_event=stop)
        self.assertTrue(summary["stopped"])
        self.assertEqual(summary["success"], 1)
        self.assertEqual(summary["remaining"], 1)

    def test_run_entry_confirm_answers_no_when_stopped(self):
        stop = threading.Event()
        stop.set()
        seen = {}

        def fake_enter(module, grouped, config, **kwargs):
            seen["answer"] = kwargs["confirm_fn"]("proceed?")
            return {"results": []}

        # Stop is checked before each record, so use a stop that flips
        # only after the runner's first check via progress of record 1.
        stop.clear()
        answers = []

        def enter2(module, grouped, config, **kwargs):
            answers.append(kwargs["confirm_fn"]("proceed?"))
            stop.set()
            answers.append(kwargs["confirm_fn"]("again?"))
            return {"results": [{"index": 0, "hash": "h", "record": {},
                                 "status": "failed",
                                 "message": "paused by user"}]}

        summary = run_entry("sales", [{"a": 1}], {}, enter_fn=enter2,
                            stop_event=stop,
                            confirm_fn=lambda _p: "y")
        self.assertEqual(answers, ["y", "n"])
        self.assertTrue(summary["stopped"])

    def test_stop_checking_gui_blocks_actions(self):
        gui = FakeGui()
        stop = threading.Event()
        wrapped = StopCheckingGui(gui, stop)
        wrapped.click(1, 2)
        self.assertEqual(gui.calls, [("click", 1, 2)])
        stop.set()
        with self.assertRaises(Exception):
            wrapped.write("hello")
        self.assertEqual(gui.calls, [("click", 1, 2)])

    def test_confirm_bridge_handler_and_queue(self):
        bridge = ConfirmBridge(handler=lambda _p: True)
        self.assertEqual(bridge.ask("ok?"), "y")
        bridge = ConfirmBridge(handler=lambda _p: "n")
        self.assertEqual(bridge.ask("ok?"), "n")
        queued = ConfirmBridge()
        answers = []
        thread = threading.Thread(
            target=lambda: answers.append(queued.ask("proceed?")))
        thread.start()
        request = None
        for _ in range(100):
            request = queued.poll_request()
            if request:
                break
            thread.join(timeout=0.01)
        self.assertIsNotNone(request)
        queued.respond(request, True)
        thread.join(timeout=2)
        self.assertEqual(answers, ["y"])

    def test_dashboard_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            save_profile(complete_profile("purchase"), tmp)
            settings = Settings(gemini_api_key=FAKE_GEMINI_KEY,
                                profiles_dir=tmp, language="bn")

            class FakeStore:
                def audit_entries(self, limit=20):
                    return [{"action": "gui_chat", "detail": "hi",
                             "created_at": "2026-12-23"}]

            status = dashboard_status(settings, store=FakeStore(),
                                      current_screen_size=[1920, 1080])
            self.assertFalse(status["needs_setup"])
            self.assertTrue(status["gemini_key_set"])
            self.assertFalse(status["openrouter_key_set"])
            modules = {m["module"]: m for m in status["modules"]}
            self.assertTrue(modules["purchase"]["complete"])
            self.assertFalse(modules["sales"]["calibrated"])
            self.assertEqual(status["recent_audit"][0]["action"],
                             "gui_chat")
            self.assertNotIn(FAKE_GEMINI_KEY, json.dumps(status))

    def test_reports_listing_and_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "purchase-report.csv"
            with open(report, "w", newline="", encoding="utf-8-sig") as fh:
                writer = csv.writer(fh)
                writer.writerow(["index", "record_hash", "status",
                                 "message", "record_json"])
                writer.writerow([0, "h1", "success", "ok", "{}"])
                writer.writerow([1, "h2", "failed", "bad", "{}"])
            summary = report_summary(report)
            self.assertEqual(summary["total"], 2)
            self.assertEqual(summary["statuses"],
                             {"success": 1, "failed": 1})
            listed = list_reports(tmp)
            self.assertEqual(len(listed), 1)
            opened = []
            open_report(report, opener=opened.append)
            self.assertEqual(opened, [str(report)])
            self.assertEqual(list_reports(Path(tmp) / "missing"), [])

    def test_chat_with_memory_and_fake_router(self):
        prompt = chat_prompt_with_memory(
            "আজ কী কাজ?", [{"text": "Troyee এন্ট্রি বাকি"}], "bn")
        self.assertIn("Troyee এন্ট্রি বাকি", prompt)
        self.assertIn("বাংলায়", prompt)

        class FakeRouter:
            def __init__(self):
                self.seen = None

            def ask(self, prompt, provider=None):
                self.seen = (prompt, provider)
                return "ঠিক আছে"

        class FakeStore:
            def recall(self, query="", limit=20):
                return [{"text": "মনে রাখা তথ্য"}]

            def audit(self, action, detail=""):
                self.audited = (action, detail)

        router = FakeRouter()
        store = FakeStore()
        reply = ask_chat("হ্যালো", settings=Settings(
            provider_order=["openrouter", "gemini"]),
            router=router, store=store)
        self.assertEqual(reply, "ঠিক আছে")
        self.assertEqual(router.seen[1], "openrouter")
        self.assertIn("মনে রাখা তথ্য", router.seen[0])
        self.assertEqual(store.audited[0], "gui_chat")

    def test_log_buffer(self):
        log = LogBuffer(max_lines=2)
        log.append("one")
        log.append("two", "warn")
        log.append("three")
        self.assertEqual(len(log.lines()), 2)
        self.assertIn("three", log.text())

    def test_gui_import_headless_no_tkinter(self):
        # Importing jarvis.gui must not import tkinter (headless-safe).
        import subprocess
        import sys

        code = ("import sys; import jarvis.gui; "
                "assert 'tkinter' not in sys.modules, 'tkinter imported'; "
                "print('ok')")
        result = subprocess.run([sys.executable, "-c", code],
                                capture_output=True, text=True,
                                cwd=str(Path(__file__).resolve().parent.parent))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ok", result.stdout)


if __name__ == "__main__":
    unittest.main()
