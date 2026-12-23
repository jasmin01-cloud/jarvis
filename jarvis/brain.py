"""JARVIS brain: chat with memory, document understanding, planner.

- chat(): Gemini/OpenRouter router (fallback) with SQLite chat
  history + long-term memory context; Bengali/English.
- extract_entry_records(): Excel/CSV/PDF(text) directly; scanned
  PDF via OCR and images via Gemini vision when keys/deps are
  present; LLM structuring into module fields; always returns
  records for PREVIEW before any entry.
- plan_command() / execute_plan(): natural language (Bengali or
  English) -> structured computer actions. A deterministic
  rule-based planner works offline for common commands; the LLM
  planner is used when keys are present. Risky actions (shell,
  delete, send, live entry) are flagged and need confirmation.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

from .llm import LLMError, LLMRouter
from .store import Store

MODULE_FIELDS: dict[str, list[str]] = {
    "purchase": ["Invoice No", "Date", "Supplier", "Item", "Qty",
                 "Rate", "Disc", "VAT", "Narration"],
    "sales": ["Invoice No", "Date", "Customer", "Item", "Qty",
              "Rate", "Disc", "VAT", "Narration"],
    "payment": ["Voucher No", "Date", "Party", "Cash/Bank Ledger",
                "Payment Mode", "Amount", "Narration"],
    "receipt": ["Voucher No", "Date", "Party", "Cash/Bank Ledger",
                "Payment Mode", "Amount", "Narration"],
    "journal": ["Voucher No", "Date", "Ledger", "Debit", "Credit",
                "Narration"],
    "contra": ["Voucher No", "Date", "From Ledger", "To Ledger",
               "Amount", "Transfer Type", "Narration"],
}

RISKY_ACTIONS = {"shell", "delete", "send_email", "live_entry",
                 "close_app", "organize_apply"}


class BrainError(Exception):
    pass


# --------------------------------------------------------------------------
# Chat with memory
# --------------------------------------------------------------------------
def chat(message: str, router: LLMRouter | None = None,
         store: Store | None = None, provider: str | None = None,
         history_limit: int = 12) -> str:
    """One chat turn: history + memories in, reply out, both saved."""
    if not message.strip():
        raise BrainError("খালি বার্তা / empty message")
    own_store = store is None
    store = store or Store()
    try:
        history = store.chat_history(limit=history_limit)
        memories = store.recall("", limit=10)
        context_lines = []
        if memories:
            context_lines.append(
                "Known facts about the user (long-term memory):")
            context_lines += [f"- {m['text']}" for m in memories]
        if history:
            context_lines.append("Recent conversation:")
            context_lines += [
                f"{h['role']}: {h['text']}" for h in history]
        prompt = ("\n".join(context_lines) + "\n\n" if context_lines
                  else "") + f"user: {message}"
        reply = (router or LLMRouter()).ask(prompt, provider=provider)
        store.add_chat("user", message)
        store.add_chat("assistant", reply)
        store.audit("chat", message[:200])
        return reply
    finally:
        if own_store:
            store.close()


# --------------------------------------------------------------------------
# Document understanding -> structured entry records (preview first)
# --------------------------------------------------------------------------
def extract_entry_records(path: str | Path, module: str = "purchase",
                          router: LLMRouter | None = None) -> dict[str, Any]:
    """Read a source file into entry records for the given module.

    Excel/CSV/text-PDF parse directly. Scanned PDF falls back to
    OCR; images go through Gemini vision. Unstructured text is
    structured by the LLM into the module fields. The result is
    for preview/edit/validation — never entered blindly.
    """
    from .documents import read_document_with_meta

    target = Path(path).expanduser()
    if not target.is_file():
        raise BrainError(f"ফাইল পাওয়া যাচ্ছে না / file not found: {target}")
    fields = MODULE_FIELDS.get(module)
    suffix = target.suffix.lower()
    router = router or LLMRouter()

    if suffix in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        from .vision import ask_about_image

        question = (
            "Extract every data record from this document image. "
            + (f"Use exactly these fields: {', '.join(fields)}. "
               if fields else "")
            + "Reply with ONLY a JSON array of objects, values "
              "exactly as written, empty string for missing.")
        reply = ask_about_image(target, question)
        from .llm import parse_json_records

        return {"records": parse_json_records(reply),
                "source": "image-vision", "module": module,
                "is_register": False}

    records, meta = read_document_with_meta(target)
    if records:
        return {"records": records, "source": "document",
                "module": module,
                "is_register": bool(meta.get("is_register")),
                "register_kind": meta.get("register_kind")}

    # No structured rows: try text -> LLM, then OCR -> LLM.
    text = ""
    if suffix == ".pdf":
        from .documents import extract_pdf_text

        text = extract_pdf_text(target)
        if len(text.strip()) < 40:
            from .vision import ocr_pdf

            text = ocr_pdf(target)
    elif suffix in (".txt", ".md"):
        text = target.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        raise BrainError(
            "ফাইল থেকে কোনো তথ্য পড়া যায়নি / no readable data in "
            f"{target.name}; Excel/CSV/text-PDF দিন, অথবা স্ক্যান "
            "হলে OCR (Tesseract+Poppler) ইনস্টল করুন।")
    structured = router.extract_records_from_text(text, fields=fields)
    return {"records": structured, "source": "llm-structured",
            "module": module, "is_register": False}


# --------------------------------------------------------------------------
# Command planner (natural language -> computer actions)
# --------------------------------------------------------------------------
def _action(kind: str, **params: Any) -> dict[str, Any]:
    return {"action": kind, "params": params,
            "risky": kind in RISKY_ACTIONS}


_RULES: list[tuple[re.Pattern[str], Callable[[re.Match[str]], dict]]] = [
    (re.compile(r"(?:open|খোলো|খুলুন|চালু করো)\s+(.+)", re.I),
     lambda m: _action("open", target=m.group(1).strip())),
    (re.compile(r"(?:close|বন্ধ করো)\s+(.+)", re.I),
     lambda m: _action("close_app", name=m.group(1).strip())),
    (re.compile(r"(?:search|খুঁজো|খোঁজো)\s+(?:for\s+)?(.+)", re.I),
     lambda m: _action("search_web", query=m.group(1).strip())),
    (re.compile(r"(?:remind me|মনে করিয়ে দাও|রিমাইন্ডার)\s*(?:to\s+)?(.+)",
                re.I),
     lambda m: _action("remind", text=m.group(1).strip())),
    (re.compile(r"(?:remember|মনে রাখো)\s+(.+)", re.I),
     lambda m: _action("remember", text=m.group(1).strip())),
    (re.compile(r"(?:screenshot|স্ক্রিনশট)", re.I),
     lambda m: _action("screenshot")),
    (re.compile(r"(?:volume|ভলিউম|শব্দ)\s+(\d{1,3})", re.I),
     lambda m: _action("volume", level=int(m.group(1)))),
    (re.compile(r"(?:system info|সিস্টেম তথ্য|কম্পিউটারের তথ্য)", re.I),
     lambda m: _action("system_info")),
    (re.compile(r"(?:run|shell|কমান্ড চালাও)\s+(.+)", re.I),
     lambda m: _action("shell", command=m.group(1).strip())),
    # Bengali word order: object first, verb last ("chrome খোলো")
    (re.compile(r"^(.+?)\s+(?:খোলো|খুলুন|চালু করো|ওপেন করো)$", re.I),
     lambda m: _action("open", target=m.group(1).strip())),
    (re.compile(r"^(.+?)\s+(?:বন্ধ করো|বন্ধ করুন|ক্লোজ করো)$", re.I),
     lambda m: _action("close_app", name=m.group(1).strip())),
    (re.compile(r"^(.+?)\s+(?:খুঁজো|খোঁজো|সার্চ করো)$", re.I),
     lambda m: _action("search_web", query=m.group(1).strip())),
    (re.compile(r"^(.+?)\s+(?:মনে রাখো|মনে রাখুন)$", re.I),
     lambda m: _action("remember", text=m.group(1).strip())),
]


def plan_command(text: str, router: LLMRouter | None = None,
                 use_llm: bool = True) -> dict[str, Any]:
    """Plan actions for a natural-language command.

    Rule-based first (offline, deterministic); LLM JSON planner
    when no rule matches and keys are available.
    """
    cleaned = text.strip()
    if not cleaned:
        raise BrainError("খালি নির্দেশ / empty command")
    for pattern, build in _RULES:
        match = pattern.search(cleaned)
        if match:
            action = build(match)
            return {"command": cleaned, "actions": [action],
                    "planner": "rules",
                    "needs_confirmation": action["risky"]}
    if use_llm:
        router = router or LLMRouter()
        prompt = (
            "Plan computer actions for this command. Reply ONLY a "
            "JSON array of objects {\"action\": one of "
            "[open, close_app, search_web, remind, remember, "
            "screenshot, volume, system_info, shell, chat], "
            "\"params\": {...}}. Command: " + cleaned)
        try:
            reply = router.ask(prompt)
        except LLMError:
            reply = ""
        if reply:
            actions = _parse_plan_json(reply)
            if actions:
                return {"command": cleaned, "actions": actions,
                        "planner": "llm",
                        "needs_confirmation":
                            any(a["risky"] for a in actions)}
    return {"command": cleaned,
            "actions": [_action("chat", message=cleaned)],
            "planner": "chat-fallback", "needs_confirmation": False}


def _parse_plan_json(reply: str) -> list[dict[str, Any]]:
    cleaned = re.sub(r"^```(?:json)?|```$", "", reply.strip(),
                     flags=re.MULTILINE)
    start, end = cleaned.find("["), cleaned.rfind("]")
    if start == -1 or end == -1:
        return []
    try:
        data = json.loads(cleaned[start:end + 1])
    except ValueError:
        return []
    actions = []
    for item in data if isinstance(data, list) else []:
        if isinstance(item, dict) and item.get("action"):
            actions.append(_action(str(item["action"]),
                                   **(item.get("params") or {})))
    return actions


def execute_plan(plan: dict[str, Any], confirmed: bool = False,
                 store: Store | None = None,
                 router: LLMRouter | None = None) -> list[dict[str, Any]]:
    """Execute planned actions; risky ones need confirmed=True."""
    from . import computer

    own_store = store is None
    store = store or Store()
    results: list[dict[str, Any]] = []
    try:
        for action in plan.get("actions", []):
            kind, params = action["action"], action.get("params", {})
            if action.get("risky") and not confirmed:
                results.append({
                    "action": kind, "status": "needs_confirmation",
                    "message": "ঝুঁকিপূর্ণ কাজ — নিশ্চিতকরণ ছাড়া "
                               "চালানো হয়নি / risky action held "
                               "for confirmation"})
                continue
            try:
                if kind == "open":
                    message = computer.open_target(params["target"])
                elif kind == "close_app":
                    message = computer.close_app(
                        params["name"], confirmed=True)
                elif kind == "search_web":
                    message = computer.search_web(params["query"])
                elif kind == "screenshot":
                    message = str(computer.screenshot(
                        params.get("path", "screenshot.png")))
                elif kind == "volume":
                    message = computer.set_volume(int(params["level"]))
                elif kind == "system_info":
                    message = json.dumps(computer.system_info(),
                                         ensure_ascii=False)
                elif kind == "shell":
                    message = computer.safe_shell(
                        params["command"], confirmed=True)
                elif kind == "remember":
                    store.remember(params["text"])
                    message = "মনে রাখা হয়েছে / remembered"
                elif kind == "remind":
                    from .store import parse_when

                    when_text = params.get("when", "tomorrow 9am")
                    store.add_reminder(
                        params["text"], parse_when(when_text))
                    message = f"রিমাইন্ডার সেট: {when_text}"
                elif kind == "chat":
                    message = chat(params.get("message", ""),
                                   router=router, store=store)
                else:
                    raise BrainError(f"অজানা action '{kind}'")
                store.audit(f"command:{kind}",
                            json.dumps(params, ensure_ascii=False)[:200])
                results.append({"action": kind, "status": "success",
                                "message": str(message)})
            except Exception as exc:
                results.append({"action": kind, "status": "failed",
                                "message": str(exc)})
        return results
    finally:
        if own_store:
            store.close()
