"""LLM router: Gemini API + OpenRouter API with provider selection/fallback.

- Gemini:     POST https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent
- OpenRouter: POST https://openrouter.ai/api/v1/chat/completions (OpenAI-compatible)

Keys come from GEMINI_API_KEY / OPENROUTER_API_KEY environment variables
(or a local .env file). They are never hardcoded.
"""
from __future__ import annotations

import json
import re
from typing import Any

import requests

from .config import Settings
from .normalize import normalize_record

GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

SYSTEM_PROMPT = (
    "You are JARVIS, a helpful computer assistant for Jasmin. "
    "Answer in the user's language (Bengali or English). Be concise and practical."
)


class LLMError(Exception):
    pass


class LLMRouter:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings.from_env()

    # -- provider calls -------------------------------------------------
    def _ask_gemini(self, prompt: str) -> str:
        if not self.settings.gemini_api_key:
            raise LLMError("GEMINI_API_KEY is not set")
        response = requests.post(
            GEMINI_URL.format(model=self.settings.gemini_model),
            headers={
                "x-goog-api-key": self.settings.gemini_api_key,
                "Content-Type": "application/json",
            },
            json={
                "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            },
            timeout=self.settings.request_timeout,
        )
        response.raise_for_status()
        data = response.json()
        try:
            parts = data["candidates"][0]["content"]["parts"]
            return "".join(part.get("text", "") for part in parts).strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"Unexpected Gemini response: {str(data)[:300]}") from exc

    def _ask_openrouter(self, prompt: str) -> str:
        if not self.settings.openrouter_api_key:
            raise LLMError("OPENROUTER_API_KEY is not set")
        response = requests.post(
            OPENROUTER_URL,
            headers={
                "Authorization": f"Bearer {self.settings.openrouter_api_key}",
                "Content-Type": "application/json",
                "X-Title": "JARVIS",
            },
            json={
                "model": self.settings.openrouter_model,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
            },
            timeout=self.settings.request_timeout,
        )
        response.raise_for_status()
        data = response.json()
        try:
            return data["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(
                f"Unexpected OpenRouter response: {str(data)[:300]}"
            ) from exc

    # -- public API -----------------------------------------------------
    def ask(self, prompt: str, provider: str | None = None) -> str:
        """Ask the selected provider; in auto mode fall back to the other."""
        choice = (provider or self.settings.provider or "auto").lower()
        if choice == "gemini":
            order = ["gemini", "openrouter"]
        elif choice == "openrouter":
            order = ["openrouter", "gemini"]
        elif choice == "auto":
            order = list(getattr(self.settings, "provider_order", [])
                         or ["gemini", "openrouter"])
        else:
            raise LLMError(
                f"Unknown provider '{choice}'. Use auto, gemini or openrouter."
            )

        available = [
            name
            for name in order
            if getattr(self.settings, f"{name}_api_key")
        ]
        if not available:
            raise LLMError(
                "No API key found. Set GEMINI_API_KEY and/or OPENROUTER_API_KEY "
                "in your environment or in a .env file (see .env.example)."
            )

        errors: list[str] = []
        for name in available:
            try:
                return getattr(self, f"_ask_{name}")(prompt)
            except Exception as exc:  # network, HTTP, parse -> try fallback
                errors.append(f"{name}: {exc}")
        raise LLMError("All providers failed -> " + " | ".join(errors))

    def extract_records_from_text(
        self, text: str, fields: list[str] | None = None
    ) -> list[dict[str, str]]:
        """Turn unstructured document text into structured records via LLM."""
        field_hint = (
            f"Use exactly these fields for every record: {', '.join(fields)}. "
            if fields
            else "Choose clear English field names. "
        )
        prompt = (
            "Extract all data records from the document text below. "
            + field_hint
            + "Reply with ONLY a JSON array of objects, no markdown, no explanation. "
            "Keep values exactly as written; use empty string for missing values.\n\n"
            f"--- DOCUMENT TEXT ---\n{text[:30000]}"
        )
        reply = self.ask(prompt)
        return parse_json_records(reply)


def parse_json_records(reply: str) -> list[dict[str, str]]:
    """Parse an LLM reply that should be a JSON array of objects."""
    cleaned = re.sub(r"^```(?:json)?|```$", "", reply.strip(), flags=re.MULTILINE)
    start, end = cleaned.find("["), cleaned.rfind("]")
    if start == -1 or end == -1:
        raise LLMError(f"LLM did not return a JSON array: {reply[:300]}")
    data: Any = json.loads(cleaned[start : end + 1])
    if not isinstance(data, list):
        raise LLMError("LLM JSON was not an array of records")
    return [normalize_record(item) for item in data if isinstance(item, dict)]
