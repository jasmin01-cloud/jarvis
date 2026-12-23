"""Production self-test: verifies every subsystem offline.

Run: python -m jarvis self-test
Checks imports, all six Troyee module validations + plans,
checkpoint/report, master data, brain planner, store, config,
optional-dependency status. No network, no live entry, no real
data — synthetic records only.
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any


def run_self_test() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name: str, fn) -> None:
        try:
            detail = fn() or "ok"
            checks.append({"name": name, "ok": True,
                           "detail": str(detail)})
        except Exception as exc:
            checks.append({"name": name, "ok": False,
                           "detail": str(exc)})

    def _version():
        from . import __version__

        return f"JARVIS v{__version__}"

    def _purchase():
        from .purchase import build_purchase_plan, validate_purchase

        report = validate_purchase([{
            "Invoice No": "PI-T1", "Date": "20/12/2026",
            "Supplier": "Sample Supplier A", "Item": "Sample Item",
            "Qty": "2", "Rate": "100"}])
        assert report["ok"], report["errors"]
        plan = build_purchase_plan(report["invoices"])
        assert plan["steps"]
        return "validate+plan"

    def _sales():
        from .sales import build_sales_plan, validate_sales

        report = validate_sales([{
            "Invoice No": "SI-T1", "Date": "20/12/2026",
            "Customer": "Sample Customer A", "Item": "Sample Item",
            "Qty": "1", "Rate": "150"}])
        assert report["ok"], report["errors"]
        assert build_sales_plan(report["invoices"])["steps"]
        return "validate+plan"

    def _voucher(vtype, rows):
        def run():
            from .voucher import build_voucher_plan, validate_vouchers

            report = validate_vouchers(rows, voucher_type=vtype)
            assert report["ok"], report["errors"]
            assert build_voucher_plan(
                report["vouchers"], voucher_type=vtype)["steps"]
            return "validate+plan"

        return run

    def _store():
        from .store import Store

        with tempfile.TemporaryDirectory() as tmp:
            with Store(Path(tmp) / "t.db") as store:
                store.remember("self-test memory")
                assert store.recall("self-test")
                store.add_chat("user", "hello")
                assert store.chat_history()
                store.audit("self-test", "ok")
                assert store.audit_entries()
        return "memory+chat+audit"

    def _master():
        from .masterdata import (append_master_names, dedupe_names,
                                 unknown_names)

        assert dedupe_names(["Cash", " cash ", "Bank - Sample"]) == \
            ["Cash", "Bank - Sample"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "banks.txt"
            result = append_master_names(path, ["Bank - Sample"])
            assert result["added"] == ["Bank - Sample"]
            assert append_master_names(path, ["Bank - Sample"])["added"] == []
        assert unknown_names([{"Ledger": "Other"}], "Ledger",
                             ["Cash"]) == ["Other"]
        return "import+dedupe+add-later"

    def _brain():
        from .brain import plan_command

        plan = plan_command("open calculator", use_llm=False)
        assert plan["actions"][0]["action"] == "open"
        risky = plan_command("run dir", use_llm=False)
        assert risky["needs_confirmation"]
        return "rule planner + risky flag"

    def _checkpoint_report():
        from .entry import (load_checkpoint, save_checkpoint,
                            summarize_results, write_report)

        with tempfile.TemporaryDirectory() as tmp:
            cp = Path(tmp) / "cp.json"
            save_checkpoint(cp, {"completed_hashes": ["x"],
                                 "results": []})
            assert load_checkpoint(cp)["completed_hashes"] == ["x"]
            results = [{"index": 0, "hash": "x", "status": "success",
                        "message": "ok", "record": {}}]
            write_report(Path(tmp) / "r.csv", results)
            assert summarize_results(results)["success"] == 1
        return "checkpoint+report+summary"

    def _configs():
        from .purchase import default_purchase_desktop_config
        from .sales import default_sales_desktop_config
        from .voucher import default_voucher_desktop_config

        for cfg in (default_purchase_desktop_config(),
                    default_sales_desktop_config(),
                    default_voucher_desktop_config("payment"),
                    default_voucher_desktop_config("receipt"),
                    default_voucher_desktop_config("journal"),
                    default_voucher_desktop_config("contra")):
            assert cfg["header_fields"] and cfg["line_fields"]
        return "6 module configs"

    def _avatar():
        from .avatar import (AvatarSettings, AvatarStateMachine,
                             assets_present)

        present = assets_present()
        assert all(present.values()), present
        machine = AvatarStateMachine()
        for state in ("waking", "listening", "thinking", "speaking",
                      "working", "success", "error", "idle"):
            assert machine.set_state(state) == state
        settings = AvatarSettings.from_env_values(
            {"JARVIS_AVATAR_SPEED": "2", "JARVIS_AVATAR_FLOATING": "1"})
        assert settings.speed == 2.0 and settings.floating
        return "assets+states+settings"

    def _optional():
        from .vision import vision_status
        from .voice import voice_status

        return f"vision={vision_status()} voice={voice_status()}"

    check("version", _version)
    check("purchase", _purchase)
    check("sales", _sales)
    check("payment", _voucher("payment", [{
        "Voucher No": "PV-T1", "Date": "20/12/2026",
        "Party": "Sample Supplier A", "Cash/Bank Ledger": "Cash",
        "Payment Mode": "Cash", "Amount": "1000"}]))
    check("receipt", _voucher("receipt", [{
        "Voucher No": "RV-T1", "Date": "20/12/2026",
        "Party": "Sample Customer A", "Cash/Bank Ledger": "Cash",
        "Payment Mode": "Cash", "Amount": "1000"}]))
    check("journal", _voucher("journal", [
        {"Voucher No": "JV-T1", "Date": "20/12/2026",
         "Ledger": "Office Rent", "Debit": "1000"},
        {"Voucher No": "JV-T1", "Date": "20/12/2026",
         "Ledger": "Cash", "Credit": "1000"}]))
    check("contra", _voucher("contra", [{
        "Voucher No": "CV-T1", "Date": "20/12/2026",
        "From Ledger": "Cash", "To Ledger": "Bank - Sample",
        "Amount": "1000"}]))
    check("store", _store)
    check("master-data", _master)
    check("brain", _brain)
    check("checkpoint-report", _checkpoint_report)
    check("module-configs", _configs)
    check("avatar", _avatar)
    check("optional-deps", _optional)

    passed = sum(1 for c in checks if c["ok"])
    return {"ok": passed == len(checks), "passed": passed,
            "total": len(checks), "checks": checks}


def format_self_test(result: dict[str, Any]) -> str:
    lines = [f"JARVIS self-test: {result['passed']}/{result['total']} "
             f"{'PASS — সব ঠিক আছে' if result['ok'] else 'FAIL'}"]
    for item in result["checks"]:
        mark = "✓" if item["ok"] else "✗"
        lines.append(f"  {mark} {item['name']}: {item['detail']}")
    return "\n".join(lines)
