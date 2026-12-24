"""LLM router: Gemini API + OpenRouter API with provider/model fallback.

- Gemini:     POST https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent
              GET  https://generativelanguage.googleapis.com/v1beta/models (ListModels)
- OpenRouter: POST https://openrouter.ai/api/v1/chat/completions (OpenAI-compatible)

Keys come from GEMINI_API_KEY / OPENROUTER_API_KEY environment variables
(or a local .env file). They are never hardcoded, logged, or included
in error messages.

Fallback behaviour (the failures this guards against are real:
``gemini-2.5-flash`` returning 404 on some keys/regions, and
OpenRouter returning 402 when the account has no credits):

- Gemini: try the configured model, then the fallback list
  (``JARVIS_GEMINI_MODELS``, default ``gemini-flash-latest``,
  ``gemini-2.0-flash``, ``gemini-1.5-flash``) on 404/model-not-found.
  If every candidate 404s, ListModels is queried and the first
  generateContent-capable flash model it reports is tried.
- OpenRouter: on 402 (payment required) / 404 / 429, fall back to
  the free-model list (``JARVIS_OPENROUTER_MODELS``, default
  ``openrouter/free`` then specific ``:free`` models) and warn in
  Bengali that paid models need credits.
- Router: retries the next model, then the next provider; caches the
  working provider+model in memory (and, when
  ``JARVIS_MODEL_CACHE_FILE`` / ``cache_path`` is set, in a small
  JSON file holding model names only — never keys).
- Errors are classified (invalid key / model unavailable / quota /
  payment / network) with Bengali-first messages.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import requests

from .config import Settings, parse_model_list
from .normalize import normalize_record

GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)
GEMINI_MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

SYSTEM_PROMPT = (
    "You are JARVIS, a helpful computer assistant for Jasmin. "
    "Answer in the user's language (Bengali or English). Be concise and practical."
)

# Error kinds for which trying the next model (same provider/key)
# can plausibly succeed. Invalid-key and network errors cannot be
# fixed by a different model, so they fail the provider at once.
_RETRY_NEXT_MODEL = ("model_unavailable", "payment_required",
                     "rate_limited", "quota")

_PROVIDER_LABEL = {"gemini": "Gemini", "openrouter": "OpenRouter"}


class LLMError(Exception):
    pass


class ProviderError(LLMError):
    """One provider/model attempt failed, classified for display.

    ``kind`` is one of ``invalid_key``, ``model_unavailable``,
    ``payment_required``, ``rate_limited``, ``quota``, ``network``,
    ``no_key``, ``bad_response``, ``http``. The message is
    Bengali-first and never contains the API key.
    """

    def __init__(self, provider: str, kind: str, message: str,
                 model: str = "", status_code: int | None = None):
        super().__init__(message)
        self.provider = provider
        self.kind = kind
        self.model = model
        self.status_code = status_code

    @property
    def retry_next_model(self) -> bool:
        return self.kind in _RETRY_NEXT_MODEL


def classify_provider_error(provider: str, status_code: int | None,
                            detail: str = "", model: str = "") \
        -> ProviderError:
    """Turn an HTTP status (+ provider error text) into a classified,
    Bengali-first :class:`ProviderError`. ``detail`` is used only to
    classify; it is never echoed into the message."""
    label = _PROVIDER_LABEL.get(provider, provider)
    text = str(detail or "").lower()
    status = status_code if isinstance(status_code, int) else None
    model_hint = f" (মডেল: {model})" if model else ""

    if status == 402 or "insufficient" in text and "credit" in text:
        return ProviderError(
            provider, "payment_required",
            f"{label}-এ ক্রেডিট নেই (402 Payment Required){model_hint} — "
            "paid মডেল চলবে না। openrouter.ai-তে ক্রেডিট যোগ করুন, "
            "অথবা free মডেল ব্যবহার করুন। / No credits: add credits "
            "or use a free model.",
            model=model, status_code=status)
    if (status in (401, 403)
            or "api_key_invalid" in text or "api key not valid" in text
            or "invalid api key" in text or "invalid_api_key" in text
            or "unauthorized" in text):
        return ProviderError(
            provider, "invalid_key",
            f"{label} API key ঠিক নয় বা অনুমতি নেই "
            f"({status or 'invalid key'}) — Settings-এ key আবার বসিয়ে "
            "সংযোগ পরীক্ষা করুন। / Invalid API key; re-enter it in "
            "Settings and test the connection.",
            model=model, status_code=status)
    if (status == 404 or "not_found" in text or "not found" in text
            or "no endpoints" in text):
        return ProviderError(
            provider, "model_unavailable",
            f"{label} মডেল পাওয়া যায়নি (404){model_hint} — এই key/অঞ্চলে "
            "মডেলটি নেই; অন্য মডেল চেষ্টা করা হচ্ছে। / Model not "
            "available for this key/region; trying another model.",
            model=model, status_code=status)
    if status == 429 or "resource_exhausted" in text \
            or "rate limit" in text or "quota" in text:
        kind = "quota" if provider == "gemini" else "rate_limited"
        return ProviderError(
            provider, kind,
            f"{label}-এর quota/rate limit শেষ (429){model_hint} — "
            "কিছুক্ষণ পরে আবার চেষ্টা করুন। / Quota or rate limit "
            "reached; try again later.",
            model=model, status_code=status)
    if status is not None and status >= 500:
        return ProviderError(
            provider, "http",
            f"{label} সার্ভারে সমস্যা ({status}){model_hint} — পরে আবার "
            "চেষ্টা করুন। / Provider server error; try again later.",
            model=model, status_code=status)
    return ProviderError(
        provider, "http",
        f"{label} অনুরোধ ব্যর্থ হয়েছে ({status or 'error'}){model_hint}। "
        "/ Provider request failed.",
        model=model, status_code=status)


class LLMRouter:
    def __init__(self, settings: Settings | None = None,
                 cache_path: str | Path | None = None):
        self.settings = settings or Settings.from_env()
        # Working provider/model cache (memory; optionally persisted
        # as model names only). ``_working_for`` remembers which
        # configured model a cached fallback was discovered for, so
        # changing the model in Settings invalidates the cache.
        self.working_models: dict[str, str] = {}
        self._working_for: dict[str, str] = {}
        self.working_provider: str | None = None
        self.last_used: dict[str, str] | None = None
        self.last_warnings: list[str] = []
        self._cache_path = Path(cache_path).expanduser() if cache_path \
            else (Path(self.settings.model_cache_file).expanduser()
                  if getattr(self.settings, "model_cache_file", "")
                  else None)
        self._load_model_cache()

    # -- model cache ------------------------------------------------------
    def _load_model_cache(self) -> None:
        if not self._cache_path:
            return
        try:
            data = json.loads(
                self._cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        for name in ("gemini", "openrouter"):
            entry = data.get(name)
            if isinstance(entry, dict) and entry.get("model"):
                self.working_models[name] = str(entry["model"])
                self._working_for[name] = str(entry.get("for", ""))
        provider = data.get("working_provider")
        if provider in ("gemini", "openrouter"):
            self.working_provider = provider

    def _save_model_cache(self) -> None:
        if not self._cache_path:
            return
        data: dict[str, Any] = {
            name: {"model": model, "for": self._working_for.get(name, "")}
            for name, model in self.working_models.items()}
        if self.working_provider:
            data["working_provider"] = self.working_provider
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            self._cache_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8")
        except OSError:
            pass  # cache is best-effort; never fail a chat over it

    def _remember(self, provider: str, model: str) -> None:
        configured = getattr(self.settings, f"{provider}_model", "")
        self.working_models[provider] = model
        self._working_for[provider] = configured
        self.working_provider = provider
        self.last_used = {"provider": provider, "model": model}
        self._save_model_cache()

    def model_candidates(self, provider: str) -> list[str]:
        """Ordered models to try: cached working model first (when it
        was found for the current configured model), then the
        configured model, then the configured fallback list."""
        configured = getattr(self.settings, f"{provider}_model", "")
        fallbacks = parse_model_list(
            getattr(self.settings, f"{provider}_models", []))
        ordered: list[str] = []
        cached = self.working_models.get(provider)
        if cached and self._working_for.get(provider, configured) \
                == configured:
            ordered.append(cached)
        for name in [configured, *fallbacks]:
            if name and name not in ordered:
                ordered.append(name)
        return ordered

    # -- low-level provider calls (single model) ---------------------------
    def _scrub(self, text: str) -> str:
        out = str(text)
        for key in (self.settings.gemini_api_key,
                    self.settings.openrouter_api_key):
            if key:
                out = out.replace(key, "***")
        return out

    @staticmethod
    def _status_of(response: Any) -> int | None:
        status = getattr(response, "status_code", None)
        return status if isinstance(status, int) else None

    def _raise_for_status(self, provider: str, model: str,
                          response: Any) -> None:
        status = self._status_of(response)
        if status is None:
            # Mocks / unusual clients: let raise_for_status decide.
            try:
                response.raise_for_status()
            except Exception as exc:
                raise classify_provider_error(
                    provider, getattr(
                        getattr(exc, "response", None),
                        "status_code", None),
                    str(exc), model=model) from exc
            return
        if status < 400:
            return
        detail = ""
        try:
            data = response.json()
            error = data.get("error") if isinstance(data, dict) else None
            if isinstance(error, dict):
                detail = " ".join(str(error.get(part, "")) for part in
                                  ("message", "code", "status", "type"))
            elif error:
                detail = str(error)
        except Exception:
            detail = str(getattr(response, "text", "") or "")
        raise classify_provider_error(provider, status,
                                      self._scrub(detail), model=model)

    def _post(self, provider: str, model: str, url: str,
              headers: dict[str, str], payload: dict[str, Any]) -> Any:
        try:
            response = requests.post(
                url, headers=headers, json=payload,
                timeout=self.settings.request_timeout)
        except requests.RequestException as exc:
            raise ProviderError(
                provider, "network",
                f"{_PROVIDER_LABEL[provider]}-এর সঙ্গে সংযোগ করা যায়নি — "
                "ইন্টারনেট সংযোগ পরীক্ষা করুন। / Network error; check "
                f"the internet connection. ({type(exc).__name__})",
                model=model) from exc
        self._raise_for_status(provider, model, response)
        return response

    def _ask_gemini_model(self, prompt: str, model: str) -> str:
        response = self._post(
            "gemini", model, GEMINI_URL.format(model=model),
            headers={
                "x-goog-api-key": self.settings.gemini_api_key,
                "Content-Type": "application/json",
            },
            payload={
                "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            })
        data = response.json()
        try:
            parts = data["candidates"][0]["content"]["parts"]
            return "".join(part.get("text", "") for part in parts).strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(
                "gemini", "bad_response",
                "Gemini-র উত্তর বোঝা যায়নি। / Unexpected Gemini "
                f"response: {self._scrub(str(data)[:300])}",
                model=model) from exc

    def _ask_openrouter_model(self, prompt: str, model: str) -> str:
        response = self._post(
            "openrouter", model, OPENROUTER_URL,
            headers={
                "Authorization": f"Bearer {self.settings.openrouter_api_key}",
                "Content-Type": "application/json",
                "X-Title": "JARVIS",
            },
            payload={
                "model": model,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
            })
        data = response.json()
        try:
            content = data["choices"][0]["message"]["content"]
            return str(content).strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(
                "openrouter", "bad_response",
                "OpenRouter-এর উত্তর বোঝা যায়নি। / Unexpected "
                f"OpenRouter response: {self._scrub(str(data)[:300])}",
                model=model) from exc

    # -- Gemini ListModels discovery ---------------------------------------
    def list_gemini_models(self) -> list[str]:
        """GenerateContent-capable models from ListModels, flash first.

        Raises ProviderError (classified) on HTTP/network failure.
        """
        if not self.settings.gemini_api_key:
            raise ProviderError(
                "gemini", "no_key",
                "Gemini API key বসানো নেই (GEMINI_API_KEY is not set)। "
                "Settings থেকে key বসান।")
        try:
            response = requests.get(
                GEMINI_MODELS_URL,
                headers={"x-goog-api-key": self.settings.gemini_api_key},
                timeout=self.settings.request_timeout)
        except requests.RequestException as exc:
            raise ProviderError(
                "gemini", "network",
                "Gemini-র সঙ্গে সংযোগ করা যায়নি — ইন্টারনেট সংযোগ "
                "পরীক্ষা করুন। / Network error; check the internet "
                f"connection. ({type(exc).__name__})") from exc
        self._raise_for_status("gemini", "", response)
        data = response.json()
        entries = data.get("models") if isinstance(data, dict) else None
        flash: list[str] = []
        others: list[str] = []
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            methods = entry.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            name = str(entry.get("name", "")).strip()
            if name.startswith("models/"):
                name = name[len("models/"):]
            if not name:
                continue
            (flash if "flash" in name.lower() else others).append(name)
        return flash + others

    # -- provider call with model fallback ----------------------------------
    def _ask_provider(self, provider: str, prompt: str) -> str:
        label = _PROVIDER_LABEL[provider]
        if not getattr(self.settings, f"{provider}_api_key"):
            env_name = "GEMINI_API_KEY" if provider == "gemini" \
                else "OPENROUTER_API_KEY"
            raise ProviderError(
                provider, "no_key",
                f"{label} API key বসানো নেই ({env_name} is not set)। "
                "Settings থেকে key বসান। / No key set; add one in "
                "Settings.")
        candidates = self.model_candidates(provider)
        tried: list[str] = []
        errors: list[ProviderError] = []

        def attempt(models: list[str]) -> str | None:
            for model in models:
                if model in tried:
                    continue
                tried.append(model)
                try:
                    reply = getattr(
                        self, f"_ask_{provider}_model")(prompt, model)
                except ProviderError as exc:
                    errors.append(exc)
                    if exc.kind == "payment_required":
                        warning = (
                            "OpenRouter-এ ক্রেডিট নেই — paid মডেলের "
                            "জন্য openrouter.ai-তে ক্রেডিট যোগ করতে "
                            "হবে; free মডেল চেষ্টা করা হচ্ছে।")
                        if warning not in self.last_warnings:
                            self.last_warnings.append(warning)
                    if not exc.retry_next_model:
                        raise
                    continue
                if model != candidates[0] or errors:
                    self.last_warnings.append(
                        f"{label}: '{model}' মডেলটি কাজ করেছে "
                        "(আগের মডেল ব্যর্থ হয়েছিল)।")
                self._remember(provider, model)
                return reply
            return None

        reply = attempt(candidates)
        if reply is not None:
            return reply

        # Gemini: every candidate 404'd -> ask ListModels what this
        # key can actually use, then try the first flash models.
        if provider == "gemini" and errors and all(
                e.kind == "model_unavailable" for e in errors):
            try:
                discovered = self.list_gemini_models()
            except ProviderError as exc:
                errors.append(exc)
                discovered = []
            fresh = [m for m in discovered if m not in tried][:3]
            if fresh:
                self.last_warnings.append(
                    "Gemini মডেল তালিকা (ListModels) থেকে "
                    f"'{fresh[0]}' বেছে নেওয়া হয়েছে।")
                reply = attempt(fresh)
                if reply is not None:
                    return reply

        if errors:
            # Prefer the most informative error: a payment/invalid-key
            # error explains more than a trailing free-model 429.
            for kind in ("invalid_key", "payment_required", "quota",
                         "rate_limited", "model_unavailable"):
                for exc in errors:
                    if exc.kind == kind:
                        raise exc
            raise errors[-1]
        raise ProviderError(  # pragma: no cover - candidates never empty
            provider, "http", f"{label} অনুরোধ ব্যর্থ হয়েছে।")

    # Backwards-compatible single-provider entry points.
    def _ask_gemini(self, prompt: str) -> str:
        return self._ask_provider("gemini", prompt)

    def _ask_openrouter(self, prompt: str) -> str:
        return self._ask_provider("openrouter", prompt)

    # -- public API -----------------------------------------------------
    def ask(self, prompt: str, provider: str | None = None) -> str:
        """Ask the selected provider; retry next model, then provider.

        In auto mode the last working provider is tried first.
        """
        choice = (provider or self.settings.provider or "auto").lower()
        if choice == "gemini":
            order = ["gemini", "openrouter"]
        elif choice == "openrouter":
            order = ["openrouter", "gemini"]
        elif choice == "auto":
            order = list(getattr(self.settings, "provider_order", [])
                         or ["gemini", "openrouter"])
            if self.working_provider in order:
                order.remove(self.working_provider)
                order.insert(0, self.working_provider)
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
                "কোনো API key পাওয়া যায়নি। Settings থেকে Gemini / "
                "OpenRouter key বসান। / No API key found. Set "
                "GEMINI_API_KEY and/or OPENROUTER_API_KEY in your "
                "environment or in a .env file (see .env.example)."
            )

        self.last_warnings = []
        errors: list[str] = []
        for name in available:
            try:
                return self._ask_provider(name, prompt)
            except Exception as exc:  # classified or unexpected -> fallback
                errors.append(f"{name}: {self._scrub(str(exc))}")
        raise LLMError(
            "সব provider ব্যর্থ হয়েছে / All providers failed -> "
            + " | ".join(errors))

    def test_connection(
            self, prompt: str = "Reply with the single word: ok") \
            -> dict[str, Any]:
        """Ping each provider in isolation (no cross-provider masking).

        Returns ``{ok, working_provider, working_model, providers}``
        where each provider entry is ``{ok, skipped, provider,
        configured_model, model, working_model, message, error_kind,
        status_code, warnings}``. Messages are Bengali-first and
        never contain a key. A provider that succeeds via a fallback
        model reports that model as ``working_model`` so callers
        (setup wizard / GUI Settings) can save it as the chosen model.
        """
        providers: dict[str, dict[str, Any]] = {}
        for name in ("gemini", "openrouter"):
            label = _PROVIDER_LABEL[name]
            configured = getattr(self.settings, f"{name}_model", "")
            entry: dict[str, Any] = {
                "ok": False, "skipped": False, "provider": name,
                "configured_model": configured, "model": None,
                "working_model": None, "message": "",
                "error_kind": None, "status_code": None,
                "warnings": [],
            }
            if not getattr(self.settings, f"{name}_api_key"):
                entry.update(
                    skipped=True, error_kind="no_key",
                    message=f"{label} key বসানো নেই / no key set")
                providers[name] = entry
                continue
            self.last_warnings = []
            try:
                reply = self._ask_provider(name, prompt)
            except ProviderError as exc:
                entry.update(message=str(exc), error_kind=exc.kind,
                             status_code=exc.status_code,
                             model=exc.model or None,
                             warnings=list(self.last_warnings))
            except Exception as exc:  # pragma: no cover - defensive
                entry.update(
                    message=f"{label} সংযোগ ব্যর্থ / failed: "
                            f"{self._scrub(str(exc))}",
                    error_kind="http",
                    warnings=list(self.last_warnings))
            else:
                model = self.working_models.get(name, configured)
                entry.update(
                    ok=True, model=model, working_model=model,
                    message=f"{label} সংযোগ ঠিক আছে — মডেল: {model} "
                            f"/ connected (reply: {reply[:40]!r})",
                    warnings=list(self.last_warnings))
            providers[name] = entry

        order = list(getattr(self.settings, "provider_order", [])
                     or ["gemini", "openrouter"])
        working_provider = next(
            (name for name in order
             if providers.get(name, {}).get("ok")), None)
        return {
            "ok": working_provider is not None,
            "working_provider": working_provider,
            "working_model": (providers[working_provider]["working_model"]
                              if working_provider else None),
            "providers": providers,
        }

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
