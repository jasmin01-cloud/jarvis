"""Provider fallback tests: Gemini 404 / ListModels, OpenRouter 402
free-model fallback, Bengali error classification, router cache and
test_connection. All HTTP is mocked; no real keys or network."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from jarvis.config import Settings, parse_model_list, read_env
from jarvis.llm import LLMError, LLMRouter, classify_provider_error

GEMINI_OK = {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}
OR_OK = {"choices": [{"message": {"content": "ok"}}]}


class FakeResponse:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = json.dumps(self._payload)

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


def err(message, status=""):
    return {"error": {"message": message, "status": status}}


def gemini_settings(**kw):
    kw.setdefault("gemini_api_key", "test-gemini-key")
    return Settings(**kw)


def openrouter_settings(**kw):
    kw.setdefault("openrouter_api_key", "test-openrouter-key")
    return Settings(**kw)


class GeminiFallbackTests(unittest.TestCase):
    def test_404_falls_back_to_flash_latest(self):
        router = LLMRouter(gemini_settings())
        calls = []

        def post(url, **kw):
            calls.append(url)
            if "gemini-2.5-flash" in url:
                return FakeResponse(404, err(
                    "models/gemini-2.5-flash is not found", "NOT_FOUND"))
            return FakeResponse(200, GEMINI_OK)

        with patch("jarvis.llm.requests.post", side_effect=post):
            self.assertEqual(router.ask("hi", provider="gemini"), "ok")
        self.assertIn("/v1beta/models/gemini-2.5-flash:generateContent",
                      calls[0])
        self.assertIn("gemini-flash-latest:generateContent", calls[1])
        self.assertEqual(router.working_models["gemini"],
                         "gemini-flash-latest")
        self.assertEqual(router.last_used,
                         {"provider": "gemini",
                          "model": "gemini-flash-latest"})
        self.assertTrue(any("কাজ করেছে" in w
                            for w in router.last_warnings))

    def test_all_candidates_404_uses_list_models_flash(self):
        router = LLMRouter(gemini_settings(
            gemini_models=["gemini-2.0-flash"]))
        listing = {"models": [
            {"name": "models/text-embedding-004",
             "supportedGenerationMethods": ["embedContent"]},
            {"name": "models/gemini-2.5-pro",
             "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-9-flash",
             "supportedGenerationMethods": ["generateContent",
                                            "countTokens"]},
        ]}
        urls = []

        def post(url, **kw):
            urls.append(url)
            if "gemini-9-flash" in url:
                return FakeResponse(200, GEMINI_OK)
            return FakeResponse(404, err("not found", "NOT_FOUND"))

        with patch("jarvis.llm.requests.post", side_effect=post), \
                patch("jarvis.llm.requests.get",
                      return_value=FakeResponse(200, listing)) as get:
            self.assertEqual(router.ask("hi", provider="gemini"), "ok")
        self.assertTrue(get.call_args[0][0].endswith("/v1beta/models"))
        self.assertIn("gemini-9-flash:generateContent", urls[-1])
        self.assertEqual(router.working_models["gemini"],
                         "gemini-9-flash")

    def test_list_models_failure_reports_model_unavailable_bn(self):
        router = LLMRouter(gemini_settings(gemini_models=[]))
        # Empty list -> defaults apply; make every model 404.
        with patch("jarvis.llm.requests.post",
                   return_value=FakeResponse(
                       404, err("not found", "NOT_FOUND"))), \
                patch("jarvis.llm.requests.get",
                      return_value=FakeResponse(
                          404, err("not found", "NOT_FOUND"))):
            with self.assertRaises(LLMError) as ctx:
                router.ask("hi", provider="gemini")
        self.assertIn("মডেল পাওয়া যায়নি", str(ctx.exception))
        self.assertNotIn("test-gemini-key", str(ctx.exception))

    def test_invalid_key_does_not_retry_models(self):
        router = LLMRouter(gemini_settings())
        bad = FakeResponse(400, err(
            "API key not valid. Please pass a valid API key.",
            "INVALID_ARGUMENT"))
        with patch("jarvis.llm.requests.post",
                   return_value=bad) as post:
            with self.assertRaises(LLMError) as ctx:
                router.ask("hi", provider="gemini")
        self.assertEqual(post.call_count, 1)
        self.assertIn("API key ঠিক নয়", str(ctx.exception))


class OpenRouterFallbackTests(unittest.TestCase):
    def test_402_falls_back_to_free_model_with_bn_warning(self):
        router = LLMRouter(openrouter_settings())
        models = []

        def post(url, **kw):
            models.append(kw["json"]["model"])
            if models[-1] == "openrouter/free":
                return FakeResponse(200, OR_OK)
            return FakeResponse(402, err("Insufficient credits"))

        with patch("jarvis.llm.requests.post", side_effect=post):
            self.assertEqual(router.ask("hi", provider="openrouter"),
                             "ok")
        self.assertEqual(models,
                         ["openai/gpt-4o-mini", "openrouter/free"])
        self.assertEqual(router.working_models["openrouter"],
                         "openrouter/free")
        self.assertTrue(any("ক্রেডিট" in w
                            for w in router.last_warnings))

    def test_402_then_free_429_tries_next_free_model(self):
        router = LLMRouter(openrouter_settings())
        replies = {
            "openai/gpt-4o-mini": FakeResponse(402, err("no credits")),
            "openrouter/free": FakeResponse(429, err("rate limit")),
        }
        models = []

        def post(url, **kw):
            model = kw["json"]["model"]
            models.append(model)
            return replies.get(model, FakeResponse(200, OR_OK))

        with patch("jarvis.llm.requests.post", side_effect=post):
            self.assertEqual(router.ask("hi", provider="openrouter"),
                             "ok")
        self.assertEqual(models[-1],
                         "meta-llama/llama-3.3-70b-instruct:free")

    def test_401_invalid_key_no_model_retry(self):
        router = LLMRouter(openrouter_settings())
        with patch("jarvis.llm.requests.post",
                   return_value=FakeResponse(
                       401, err("Invalid API key"))) as post:
            with self.assertRaises(LLMError) as ctx:
                router.ask("hi", provider="openrouter")
        self.assertEqual(post.call_count, 1)
        self.assertIn("API key ঠিক নয়", str(ctx.exception))


class ClassificationTests(unittest.TestCase):
    def test_classification_table(self):
        cases = [
            ("gemini", 400, "API_KEY_INVALID", "invalid_key"),
            ("gemini", 403, "permission denied", "invalid_key"),
            ("gemini", 404, "model not found", "model_unavailable"),
            ("gemini", 429, "RESOURCE_EXHAUSTED quota", "quota"),
            ("openrouter", 401, "unauthorized", "invalid_key"),
            ("openrouter", 402, "payment required",
             "payment_required"),
            ("openrouter", 429, "rate limit", "rate_limited"),
            ("openrouter", 404, "no endpoints found",
             "model_unavailable"),
        ]
        for provider, status, detail, kind in cases:
            with self.subTest(provider=provider, status=status):
                exc = classify_provider_error(provider, status, detail)
                self.assertEqual(exc.kind, kind)
                self.assertEqual(exc.status_code, status)
                # Bengali text present in every classified message.
                self.assertTrue(any("\u0980" <= ch <= "\u09ff"
                                    for ch in str(exc)))

    def test_network_error_classified_bn(self):
        router = LLMRouter(gemini_settings())
        with patch("jarvis.llm.requests.post",
                   side_effect=requests.ConnectionError("down")):
            with self.assertRaises(LLMError) as ctx:
                router.ask("hi", provider="gemini")
        self.assertIn("ইন্টারনেট সংযোগ", str(ctx.exception))
        self.assertNotIn("test-gemini-key", str(ctx.exception))


class RouterCacheTests(unittest.TestCase):
    def test_working_model_cached_for_next_ask(self):
        router = LLMRouter(gemini_settings())
        calls = []

        def post(url, **kw):
            calls.append(url)
            if "gemini-2.5-flash" in url:
                return FakeResponse(404, err("not found", "NOT_FOUND"))
            return FakeResponse(200, GEMINI_OK)

        with patch("jarvis.llm.requests.post", side_effect=post):
            router.ask("hi", provider="gemini")
            calls.clear()
            router.ask("again", provider="gemini")
        self.assertEqual(len(calls), 1)
        self.assertIn("gemini-flash-latest", calls[0])

    def test_working_provider_cached_in_auto_mode(self):
        router = LLMRouter(Settings(
            gemini_api_key="test-gemini-key",
            openrouter_api_key="test-openrouter-key"))
        urls = []

        def post(url, **kw):
            urls.append(url)
            if "generativelanguage" in url:
                return FakeResponse(403, err("permission denied"))
            return FakeResponse(200, OR_OK)

        with patch("jarvis.llm.requests.post", side_effect=post):
            self.assertEqual(router.ask("hi"), "ok")
            urls.clear()
            self.assertEqual(router.ask("again"), "ok")
        self.assertEqual(len(urls), 1)
        self.assertIn("openrouter.ai", urls[0])

    def test_model_cache_file_round_trip_without_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "model_cache.json"
            settings = gemini_settings()
            router = LLMRouter(settings, cache_path=cache)

            def post(url, **kw):
                if "gemini-2.5-flash" in url:
                    return FakeResponse(
                        404, err("not found", "NOT_FOUND"))
                return FakeResponse(200, GEMINI_OK)

            with patch("jarvis.llm.requests.post", side_effect=post):
                router.ask("hi", provider="gemini")
            text = cache.read_text(encoding="utf-8")
            self.assertIn("gemini-flash-latest", text)
            self.assertNotIn("test-gemini-key", text)
            fresh = LLMRouter(settings, cache_path=cache)
            self.assertEqual(fresh.model_candidates("gemini")[0],
                             "gemini-flash-latest")


class TestConnectionTests(unittest.TestCase):
    def test_per_provider_status_and_working_models(self):
        router = LLMRouter(Settings(
            gemini_api_key="test-gemini-key",
            openrouter_api_key="test-openrouter-key"))

        def post(url, **kw):
            if "generativelanguage" in url:
                if "gemini-2.5-flash" in url:
                    return FakeResponse(
                        404, err("not found", "NOT_FOUND"))
                return FakeResponse(200, GEMINI_OK)
            if kw["json"]["model"] == "openrouter/free":
                return FakeResponse(200, OR_OK)
            return FakeResponse(402, err("Insufficient credits"))

        with patch("jarvis.llm.requests.post", side_effect=post):
            result = router.test_connection()
        self.assertTrue(result["ok"])
        self.assertEqual(result["working_provider"], "gemini")
        self.assertEqual(result["working_model"],
                         "gemini-flash-latest")
        providers = result["providers"]
        self.assertTrue(providers["gemini"]["ok"])
        self.assertEqual(providers["gemini"]["working_model"],
                         "gemini-flash-latest")
        self.assertTrue(providers["openrouter"]["ok"])
        self.assertEqual(providers["openrouter"]["working_model"],
                         "openrouter/free")
        self.assertTrue(any("ক্রেডিট" in w for w in
                            providers["openrouter"]["warnings"]))

    def test_skipped_and_failed_providers(self):
        router = LLMRouter(openrouter_settings())
        with patch("jarvis.llm.requests.post",
                   return_value=FakeResponse(401, err("bad key"))):
            result = router.test_connection()
        self.assertFalse(result["ok"])
        self.assertIsNone(result["working_provider"])
        self.assertTrue(result["providers"]["gemini"]["skipped"])
        failed = result["providers"]["openrouter"]
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["error_kind"], "invalid_key")
        self.assertIn("API key ঠিক নয়", failed["message"])


class ConfigAndSetupTests(unittest.TestCase):
    def test_fallback_lists_from_env(self):
        settings = Settings.from_env(env={
            "JARVIS_GEMINI_MODELS": "gemini-flash-latest, gemini-x",
            "JARVIS_OPENROUTER_MODELS": "openrouter/free,foo:free",
        })
        self.assertEqual(settings.gemini_models,
                         ["gemini-flash-latest", "gemini-x"])
        self.assertEqual(settings.openrouter_models,
                         ["openrouter/free", "foo:free"])
        values = settings.to_env_values()
        self.assertEqual(values["JARVIS_GEMINI_MODELS"],
                         "gemini-flash-latest,gemini-x")
        self.assertEqual(parse_model_list("models/gemini-y"),
                         ["gemini-y"])
        defaults = Settings()
        self.assertEqual(defaults.gemini_models[0],
                         "gemini-flash-latest")
        self.assertEqual(defaults.openrouter_models[0],
                         "openrouter/free")

    def test_setup_auto_selects_working_model(self):
        from jarvis.setup_wizard import apply_setup

        def tester(settings):
            return {"gemini": {
                        "ok": True, "message": "connected",
                        "working_model": "gemini-flash-latest"},
                    "openrouter": {"ok": False, "skipped": True,
                                   "message": "no key"}}

        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            result = apply_setup(
                {"gemini_api_key": "test-gemini-key"}, env_path=env,
                tester=tester, test=True, update_environ=False)
            self.assertEqual(result["selected_models"],
                             {"gemini": "gemini-flash-latest"})
            self.assertEqual(result["settings"].gemini_model,
                             "gemini-flash-latest")
            self.assertEqual(read_env(env)["GEMINI_MODEL"],
                             "gemini-flash-latest")

    def test_default_tester_uses_fallback(self):
        from jarvis.setup_wizard import default_tester

        def post(url, **kw):
            if "gemini-2.5-flash" in url:
                return FakeResponse(404, err("not found", "NOT_FOUND"))
            return FakeResponse(200, GEMINI_OK)

        with patch("jarvis.llm.requests.post", side_effect=post):
            results = default_tester(gemini_settings())
        self.assertTrue(results["gemini"]["ok"])
        self.assertEqual(results["gemini"]["working_model"],
                         "gemini-flash-latest")
        self.assertTrue(results["openrouter"]["skipped"])

    def test_gui_format_and_run_connection_test(self):
        from jarvis.gui import (format_connection_test,
                                run_connection_test)

        class FakeRouter:
            def test_connection(self):
                return {"ok": True, "working_provider": "openrouter",
                        "working_model": "openrouter/free",
                        "providers": {
                            "gemini": {"ok": False,
                                       "message": "মডেল পাওয়া যায়নি"},
                            "openrouter": {
                                "ok": True, "message": "সংযোগ ঠিক আছে",
                                "warnings": ["ক্রেডিট নেই"]}}}

        result = run_connection_test(Settings(), router=FakeRouter())
        text = format_connection_test(result)
        self.assertIn("✓ openrouter", text)
        self.assertIn("✗ gemini", text)
        self.assertIn("openrouter/free", text)
        self.assertIn("ক্রেডিট নেই", text)


if __name__ == "__main__":
    unittest.main()
