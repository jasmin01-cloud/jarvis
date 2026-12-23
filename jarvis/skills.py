"""Skills/plugin registry: what JARVIS can do, enable/disable per skill.

State lives in a small JSON file (default ~/.jarvis/skills.json, override
with JARVIS_SKILLS_FILE). Disabling a skill only records the preference;
the CLI checks it before running the matching commands.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

BUILTIN_SKILLS: dict[str, dict[str, str]] = {
    "llm-chat": {"description": "Ask Gemini/OpenRouter (ask)", "status": "ready"},
    "data-entry": {"description": "Excel/CSV/PDF -> software entry, preview, "
                                  "mapping, checkpoint (preview/enter)",
                   "status": "ready"},
    "accounting": {"description": "Voucher + purchase/sales-invoice validation: "
                                  "debit=credit, invoice totals, duplicates "
                                  "(validate / purchase-plan / sales-plan)",
                   "status": "ready"},
    "troyee": {"description": "Troyee templates + screen configs in "
                              "examples/troyee (live config needs user input)",
               "status": "needs-user-input"},
    "memory": {"description": "Long-term notes in SQLite (remember/recall)",
               "status": "ready"},
    "reminders": {"description": "Reminders + due check (remind/reminders)",
                  "status": "ready"},
    "files": {"description": "Search/recent/organize files (files/organize)",
              "status": "ready"},
    "computer": {"description": "Open apps/URLs, list folders, sysinfo, "
                                "safe shell (open/ls/sysinfo/shell)",
                 "status": "ready"},
    "voice": {"description": "Speech in/out hooks (optional deps)",
              "status": "optional-deps"},
    "vision": {"description": "Screenshot + Gemini vision ask (optional)",
               "status": "optional-deps"},
    "ocr": {"description": "Scanned PDF OCR hook (optional deps)",
            "status": "optional-deps"},
    "email-calendar": {"description": "Email/calendar integration",
                       "status": "needs-user-input"},
    "wake-word": {"description": "Always-listening 'Jarvis' wake word",
                  "status": "planned"},
    "home-control": {"description": "Smart-home control", "status": "planned"},
}


def skills_file() -> Path:
    env = os.environ.get("JARVIS_SKILLS_FILE")
    return Path(env).expanduser() if env else Path.home() / ".jarvis" / "skills.json"


def _load_state(path: Path | None = None) -> dict[str, bool]:
    target = path or skills_file()
    if not target.exists():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return {str(k): bool(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def list_skills(path: Path | None = None) -> list[dict[str, Any]]:
    state = _load_state(path)
    return [
        {"name": name, "enabled": state.get(name, True), **info}
        for name, info in BUILTIN_SKILLS.items()
    ]


def set_skill(name: str, enabled: bool, path: Path | None = None) -> dict[str, Any]:
    if name not in BUILTIN_SKILLS:
        raise ValueError(
            f"Unknown skill '{name}'. Known: {', '.join(BUILTIN_SKILLS)}")
    target = path or skills_file()
    state = _load_state(target)
    state[name] = enabled
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(state, ensure_ascii=False, indent=2),
                      encoding="utf-8")
    return {"name": name, "enabled": enabled, **BUILTIN_SKILLS[name]}


def is_enabled(name: str, path: Path | None = None) -> bool:
    return _load_state(path).get(name, True)
