"""First-run setup: API keys, models, provider order, language, folders.

Headless logic (fully testable, no Tk, no network in tests):

- :func:`needs_setup` / :func:`setup_status` — is a key configured yet?
- :func:`validate_key_format` — shape check only; never echoes the key.
- :func:`apply_setup` — validate + save to ``.env`` via
  :func:`jarvis.config.save_env`, optionally test the connection through
  the LLM router (injectable ``tester`` for tests).
- :func:`default_tester` — real per-provider ping through LLMRouter.

Tkinter UI (lazy import): :func:`run_setup_wizard` shows a Bengali-first
wizard window; :func:`create_setup_widgets` builds the same form inside
any parent frame so the GUI Settings tab reuses it. Key entries are
masked (``show="*"``) and existing keys are never displayed — leaving a
key field blank keeps the saved key.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable, Mapping

from .config import (
    DEFAULT_GEMINI_FALLBACK_MODELS,
    DEFAULT_GEMINI_MODEL,
    DEFAULT_OPENROUTER_FREE_MODELS,
    DEFAULT_OPENROUTER_MODEL,
    Settings,
    parse_model_list,
    default_env_path,
    normalize_language,
    parse_provider_order,
    read_env,
    save_env,
)

GEMINI_MODELS = ("gemini-2.5-flash", "gemini-flash-latest",
                 "gemini-2.5-pro", "gemini-2.0-flash",
                 "gemini-1.5-flash")
OPENROUTER_MODELS = ("openai/gpt-4o-mini", "openrouter/free",
                     "meta-llama/llama-3.3-70b-instruct:free",
                     "google/gemini-2.0-flash-exp:free",
                     "deepseek/deepseek-chat-v3-0324:free",
                     "openai/gpt-4o", "google/gemini-2.5-flash",
                     "anthropic/claude-3.5-haiku")
PROVIDER_ORDER_CHOICES = (
    ("gemini,openrouter", "Gemini আগে, OpenRouter fallback"),
    ("openrouter,gemini", "OpenRouter আগে, Gemini fallback"),
)
LANGUAGE_CHOICES = (("bn", "বাংলা (Bengali)"), ("en", "English"))

LABELS = {
    "title": {"bn": "JARVIS সেটআপ", "en": "JARVIS Setup"},
    "welcome": {
        "bn": "স্বাগতম! প্রথমে AI API key বসান (অন্তত একটি)। "
              "Key শুধু আপনার কম্পিউটারের .env ফাইলে থাকে, কোথাও পাঠানো হয় না।",
        "en": "Welcome! Add at least one AI API key. Keys stay in the "
              "local .env file on this computer only.",
    },
    "gemini_key": {"bn": "Gemini API Key", "en": "Gemini API Key"},
    "openrouter_key": {"bn": "OpenRouter API Key",
                       "en": "OpenRouter API Key"},
    "key_hint": {
        "bn": "আগে থেকে বসানো থাকলে খালি রাখলেই চলবে (আগের key-ই থাকবে)।",
        "en": "Leave blank to keep the already-saved key.",
    },
    "gemini_model": {"bn": "Gemini মডেল", "en": "Gemini model"},
    "openrouter_model": {"bn": "OpenRouter মডেল",
                         "en": "OpenRouter model"},
    "gemini_models": {
        "bn": "Gemini fallback মডেল (কমা দিয়ে; 404 হলে এগুলো চেষ্টা হবে)",
        "en": "Gemini fallback models (comma-separated, tried on 404)"},
    "openrouter_models": {
        "bn": "OpenRouter free/fallback মডেল (কমা দিয়ে; ক্রেডিট না থাকলে)",
        "en": "OpenRouter free/fallback models (comma-separated)"},
    "provider_order": {"bn": "কোন AI আগে চেষ্টা করবে",
                       "en": "Provider order (first, then fallback)"},
    "language": {"bn": "ভাষা / Language", "en": "Language / ভাষা"},
    "master_dir": {"bn": "Master data ফোল্ডার (supplier/item/ledger তালিকা)",
                   "en": "Master data folder (supplier/item/ledger lists)"},
    "profiles_dir": {"bn": "Calibration profile ফোল্ডার",
                     "en": "Calibration profiles folder"},
    "browse": {"bn": "বেছে নিন…", "en": "Browse…"},
    "test": {"bn": "সংযোগ পরীক্ষা করুন", "en": "Test connection"},
    "save": {"bn": "সেভ করুন", "en": "Save"},
    "skip": {"bn": "এখন নয় (পরে Settings থেকে)", "en": "Skip for now"},
    "saved": {"bn": "সেটিংস সেভ হয়েছে।", "en": "Settings saved."},
    "no_key": {
        "bn": "অন্তত একটি API key বসান — নইলে AI চ্যাট চলবে না "
              "(ডেটা এন্ট্রি key ছাড়াও চলবে)।",
        "en": "Add at least one API key, otherwise AI chat will not "
              "work (data entry works without a key).",
    },
}


def label(key: str, language: str = "bn") -> str:
    entry = LABELS.get(key, {})
    return entry.get(normalize_language(language)) or entry.get("en") or key


class SetupError(Exception):
    pass


# --------------------------------------------------------------------------
# Headless logic
# --------------------------------------------------------------------------
def validate_key_format(provider: str, key: str) -> dict[str, Any]:
    """Shape-check an API key without ever echoing it back.

    Returns ``{provider, ok, level, message}`` where level is
    ``ok`` / ``warning`` (unusual shape, may still work — providers do
    change key formats) / ``empty``. Only emptiness is a hard failure.
    """
    name = str(provider or "").strip().lower()
    value = str(key or "").strip()
    if name not in ("gemini", "openrouter"):
        raise SetupError(f"Unknown provider {provider!r}")
    if not value:
        return {"provider": name, "ok": False, "level": "empty",
                "message": f"{name} key খালি / {name} key is empty"}
    if any(ch.isspace() for ch in value):
        return {"provider": name, "ok": False, "level": "warning",
                "message": f"{name} key-তে ফাঁক (space) আছে — কপি করার "
                           "সময় বাড়তি অংশ এসেছে কিনা দেখুন / key "
                           "contains spaces; check the paste"}
    if name == "gemini":
        looks_right = value.startswith("AIza") and len(value) >= 30
        hint = "Gemini key সাধারণত 'AIza' দিয়ে শুরু হয়"
    else:
        looks_right = value.startswith("sk-or-") and len(value) >= 20
        hint = "OpenRouter key সাধারণত 'sk-or-' দিয়ে শুরু হয়"
    if looks_right:
        return {"provider": name, "ok": True, "level": "ok",
                "message": f"{name} key-র আকার ঠিক আছে / "
                           f"{name} key format looks right"}
    return {"provider": name, "ok": True, "level": "warning",
            "message": f"{hint} — এই key-টি অন্যরকম দেখাচ্ছে, তবু সেভ "
                       "করা যাবে; সংযোগ পরীক্ষা করে নিশ্চিত হোন / "
                       "unusual key format; it will still be saved — "
                       "use Test connection to verify"}


def _settings_for(env_path: str | Path | None,
                  settings: Settings | None) -> Settings:
    if settings is not None:
        return settings
    path = Path(env_path).expanduser() if env_path else default_env_path()
    merged = dict(read_env(path))
    # Real environment wins over the file, matching Settings.from_env().
    merged.update({k: v for k, v in os.environ.items() if v.strip()})
    return Settings.from_env(env=merged)


def setup_status(settings: Settings | None = None,
                 env_path: str | Path | None = None) -> dict[str, Any]:
    """What is configured already (keys masked, never raw)."""
    current = _settings_for(env_path, settings)
    path = Path(env_path).expanduser() if env_path else default_env_path()
    return {
        "needs_setup": not current.has_any_key,
        "env_path": str(path),
        "env_exists": path.exists(),
        "gemini_key": current.masked(current.gemini_api_key),
        "openrouter_key": current.masked(current.openrouter_api_key),
        "gemini_model": current.gemini_model,
        "openrouter_model": current.openrouter_model,
        "gemini_models": list(current.gemini_models),
        "openrouter_models": list(current.openrouter_models),
        "provider": current.provider,
        "provider_order": list(current.provider_order),
        "language": current.language,
        "master_data_dir": current.master_data_dir,
        "profiles_dir": current.profiles_dir,
        "reports_dir": current.reports_dir,
    }


def needs_setup(settings: Settings | None = None,
                env_path: str | Path | None = None) -> bool:
    """True on first run: no Gemini and no OpenRouter key configured."""
    return bool(setup_status(settings, env_path)["needs_setup"])


def values_from_settings(settings: Settings) -> dict[str, Any]:
    """Form values for the wizard/Settings tab (keys left blank).

    Existing keys are represented only by their masked hint, so a
    screenshot of the form can never leak a key.
    """
    return {
        "gemini_api_key": "",
        "openrouter_api_key": "",
        "gemini_key_hint": settings.masked(settings.gemini_api_key),
        "openrouter_key_hint": settings.masked(settings.openrouter_api_key),
        "gemini_model": settings.gemini_model,
        "openrouter_model": settings.openrouter_model,
        "gemini_models": ",".join(settings.gemini_models),
        "openrouter_models": ",".join(settings.openrouter_models),
        "provider": settings.provider,
        "provider_order": ",".join(settings.provider_order),
        "language": settings.language,
        "master_data_dir": settings.master_data_dir,
        "profiles_dir": settings.profiles_dir,
        "reports_dir": settings.reports_dir,
        "request_timeout": settings.request_timeout,
    }


def default_tester(settings: Settings) -> dict[str, dict[str, Any]]:
    """Ping each configured provider through the LLM router.

    Uses :meth:`jarvis.llm.LLMRouter.test_connection`, which tests
    each provider in isolation (the other provider cannot mask a
    broken key) but does try that provider's fallback models — so a
    Gemini 404 falls back to a working flash model and an OpenRouter
    402 falls back to a free model. Returns ``{provider: {ok,
    skipped, message, model, working_model, error_kind, warnings}}``;
    messages are Bengali-first and never contain the key.
    :func:`apply_setup` saves a reported ``working_model`` as the
    chosen model.
    """
    from .llm import LLMRouter

    probe = Settings(
        gemini_api_key=settings.gemini_api_key,
        openrouter_api_key=settings.openrouter_api_key,
        gemini_model=settings.gemini_model,
        openrouter_model=settings.openrouter_model,
        gemini_models=list(settings.gemini_models),
        openrouter_models=list(settings.openrouter_models),
        model_cache_file=settings.model_cache_file,
        provider=settings.provider,
        provider_order=list(settings.provider_order),
        request_timeout=min(settings.request_timeout, 30),
        language=settings.language)
    return LLMRouter(probe).test_connection()["providers"]


def _normalise_test_results(raw: Any) -> dict[str, dict[str, Any]]:
    """Accept tester returns: dict per provider, bool, or string."""
    if isinstance(raw, dict):
        results: dict[str, dict[str, Any]] = {}
        for name, value in raw.items():
            if isinstance(value, dict):
                results[str(name)] = {
                    "ok": bool(value.get("ok")),
                    "skipped": bool(value.get("skipped")),
                    "message": str(value.get("message", "")),
                    "model": value.get("working_model")
                    or value.get("model"),
                    "working_model": value.get("working_model")
                    or value.get("model"),
                    "configured_model": value.get("configured_model"),
                    "error_kind": value.get("error_kind"),
                    "status_code": value.get("status_code"),
                    "warnings": list(value.get("warnings") or [])}
            else:
                results[str(name)] = {"ok": bool(value), "skipped": False,
                                      "message": str(value)}
        return results
    if isinstance(raw, bool):
        return {"connection": {"ok": raw, "skipped": False, "message": ""}}
    return {"connection": {"ok": bool(raw), "skipped": False,
                           "message": str(raw or "")}}


def apply_setup(values: Mapping[str, Any],
                env_path: str | Path | None = None,
                tester: Callable[[Settings], Any] | None = None,
                test: bool = False,
                require_key: bool = False,
                update_environ: bool = True) -> dict[str, Any]:
    """Validate setup values, save them to .env, optionally test.

    ``values`` keys: ``gemini_api_key``, ``openrouter_api_key`` (blank =
    keep the saved key; ``clear_gemini_key``/``clear_openrouter_key``
    true = remove it), ``gemini_model``, ``openrouter_model``,
    ``gemini_models``/``openrouter_models`` (fallback lists),
    ``provider_order`` (or legacy ``provider``), ``language``
    (bn/en or bn-BD/en-US), ``master_data_dir``, ``profiles_dir``,
    ``reports_dir``, ``request_timeout``.

    With ``test=True`` the connection is checked after saving via
    ``tester(settings)`` (default :func:`default_tester`); a failed test
    is reported, not raised, and never undoes the save. With
    ``require_key=True`` a setup with no key at all raises SetupError
    before anything is written. The current process environment is
    updated so the running GUI picks the new values up immediately.
    """
    path = Path(env_path).expanduser() if env_path else default_env_path()
    existing = _settings_for(path, None)
    warnings: list[str] = []

    def text(key: str, fallback: str = "") -> str:
        value = values.get(key, fallback)
        return str(value or "").strip()

    keys: dict[str, str] = {}
    for name in ("gemini", "openrouter"):
        supplied = text(f"{name}_api_key")
        if values.get(f"clear_{name}_key"):
            keys[name] = ""
        elif supplied:
            check = validate_key_format(name, supplied)
            if check["level"] == "warning":
                warnings.append(check["message"])
            keys[name] = supplied
        else:
            keys[name] = getattr(existing, f"{name}_api_key")

    if require_key and not (keys["gemini"] or keys["openrouter"]):
        raise SetupError(label("no_key", text("language", "bn")))

    order = parse_provider_order(
        values.get("provider_order") or values.get("provider"),
        provider=text("provider", existing.provider) or "auto")
    # Legacy provider setting follows the chosen order's head; "auto"
    # (Gemini first) is kept when that is the order, for old tooling.
    provider = "auto" if order[0] == "gemini" else order[0]
    language = normalize_language(text("language", existing.language))
    try:
        timeout = int(values.get("request_timeout",
                                 existing.request_timeout))
    except (TypeError, ValueError):
        timeout = existing.request_timeout
        warnings.append("request_timeout ঠিকমতো পড়া যায়নি, আগেরটাই "
                        "রাখা হলো / invalid timeout kept as before")

    settings = Settings(
        gemini_api_key=keys["gemini"],
        openrouter_api_key=keys["openrouter"],
        gemini_model=text("gemini_model", existing.gemini_model)
        or DEFAULT_GEMINI_MODEL,
        openrouter_model=text("openrouter_model",
                              existing.openrouter_model)
        or DEFAULT_OPENROUTER_MODEL,
        gemini_models=parse_model_list(
            values.get("gemini_models") or existing.gemini_models,
            DEFAULT_GEMINI_FALLBACK_MODELS),
        openrouter_models=parse_model_list(
            values.get("openrouter_models")
            or existing.openrouter_models,
            DEFAULT_OPENROUTER_FREE_MODELS),
        model_cache_file=existing.model_cache_file,
        provider=provider,
        provider_order=order,
        request_timeout=timeout,
        language=language,
        master_data_dir=text("master_data_dir", existing.master_data_dir),
        profiles_dir=text("profiles_dir", existing.profiles_dir),
        reports_dir=text("reports_dir", existing.reports_dir),
    )

    env_values = settings.to_env_values(include_secrets=True)
    for name, env_key in (("gemini", "GEMINI_API_KEY"),
                          ("openrouter", "OPENROUTER_API_KEY")):
        if values.get(f"clear_{name}_key"):
            # Removing a key deletes its line, not an empty value.
            env_values[env_key] = None  # type: ignore[assignment]
        elif not keys[name]:
            # No key anywhere: don't write a blank placeholder line.
            env_values.pop(env_key, None)
    saved_path = save_env(env_values, path)
    for folder in (settings.master_data_path, settings.profiles_path,
                   settings.reports_path):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            warnings.append(f"ফোল্ডার তৈরি করা যায়নি {folder}: {exc} / "
                            f"could not create folder {folder}")
    if update_environ:
        for env_key, value in env_values.items():
            if value is None:
                os.environ.pop(env_key, None)
            else:
                os.environ[env_key] = value

    result: dict[str, Any] = {
        "saved": True,
        "env_path": str(saved_path),
        "settings": settings,
        "summary": settings.summary(),
        "warnings": warnings,
        "needs_setup": not settings.has_any_key,
        "test_results": None,
        "selected_models": {},
    }
    if test:
        run_tester = tester or default_tester
        try:
            result["test_results"] = _normalise_test_results(
                run_tester(settings))
        except Exception as exc:
            result["test_results"] = {
                "connection": {"ok": False, "skipped": False,
                               "message": f"পরীক্ষা ব্যর্থ / test "
                                          f"failed: {exc}"}}
        # Auto-select: if a provider only worked via a fallback model
        # (Gemini 404 -> flash-latest, OpenRouter 402 -> free model),
        # save that working model name as the chosen model so later
        # chats go straight to it. Only model names are written here;
        # keys were already saved through the normal .env flow above.
        selected: dict[str, str] = {}
        for name, env_key in (("gemini", "GEMINI_MODEL"),
                              ("openrouter", "OPENROUTER_MODEL")):
            outcome = (result["test_results"] or {}).get(name) or {}
            working = str(outcome.get("working_model") or "").strip()
            if outcome.get("ok") and working and working != getattr(
                    settings, f"{name}_model"):
                setattr(settings, f"{name}_model", working)
                selected[env_key] = working
                result["selected_models"][name] = working
                warnings.append(
                    f"{name}: '{working}' মডেলটি কাজ করেছে, সেটাই "
                    "সেভ করা হলো / working model auto-selected and "
                    "saved")
        if selected:
            try:
                save_env(selected, path)
            except OSError as exc:
                warnings.append(
                    f"কাজ করা মডেল সেভ করা যায়নি: {exc} / could not "
                    "save the working model")
            else:
                if update_environ:
                    os.environ.update(selected)
            result["summary"] = settings.summary()
            result["warnings"] = warnings
    return result


# --------------------------------------------------------------------------
# Tkinter wizard (lazy import; headless-safe module)
# --------------------------------------------------------------------------
def create_setup_widgets(parent: Any,
                         initial: Mapping[str, Any] | None = None,
                         language: str = "bn",
                         on_save: Callable[[dict[str, Any]], None] | None = None,
                         env_path: str | Path | None = None,
                         tester: Callable[[Settings], Any] | None = None,
                         require_key: bool = False) -> dict[str, Any]:
    """Build the setup form inside ``parent``; return widget handles.

    Shared by the first-run wizard and the GUI Settings tab. The form
    owns Save/Test buttons; ``on_save(result)`` receives the
    :func:`apply_setup` result dict. Returns ``{frame, vars, collect,
    status}`` where ``collect()`` yields the current form values.
    """
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    lang = normalize_language(language)
    values = dict(initial or values_from_settings(
        _settings_for(env_path, None)))
    frame = ttk.Frame(parent, padding=12)
    frame.columnconfigure(1, weight=1)

    for _key, _default in (
            ("gemini_models", DEFAULT_GEMINI_FALLBACK_MODELS),
            ("openrouter_models", DEFAULT_OPENROUTER_FREE_MODELS)):
        _value = values.get(_key)
        values[_key] = ",".join(parse_model_list(_value, _default)) \
            if _value else ",".join(_default)
    vars_: dict[str, Any] = {
        "gemini_api_key": tk.StringVar(value=""),
        "openrouter_api_key": tk.StringVar(value=""),
        "gemini_model": tk.StringVar(
            value=values.get("gemini_model", DEFAULT_GEMINI_MODEL)),
        "openrouter_model": tk.StringVar(
            value=values.get("openrouter_model",
                             DEFAULT_OPENROUTER_MODEL)),
        "gemini_models": tk.StringVar(value=values["gemini_models"]),
        "openrouter_models": tk.StringVar(
            value=values["openrouter_models"]),
        "provider_order": tk.StringVar(
            value=values.get("provider_order", "gemini,openrouter")),
        "language": tk.StringVar(value=values.get("language", lang)),
        "master_data_dir": tk.StringVar(
            value=values.get("master_data_dir", "")),
        "profiles_dir": tk.StringVar(value=values.get("profiles_dir", "")),
    }
    status = tk.StringVar(value="")

    row = 0

    def add_row(label_key: str, widget: Any, hint: str = "") -> None:
        nonlocal row
        ttk.Label(frame, text=label(label_key, lang)).grid(
            row=row, column=0, sticky="w", padx=(0, 8), pady=3)
        widget.grid(row=row, column=1, sticky="ew", pady=3)
        if hint:
            ttk.Label(frame, text=hint, foreground="#666666").grid(
                row=row + 1, column=1, sticky="w")
            row += 1
        row += 1

    ttk.Label(frame, text=label("welcome", lang), wraplength=560,
              justify="left").grid(row=row, column=0, columnspan=2,
                                   sticky="w", pady=(0, 10))
    row += 1
    add_row("gemini_key",
            ttk.Entry(frame, textvariable=vars_["gemini_api_key"],
                      show="*"),
            f"{label('key_hint', lang)} "
            f"({values.get('gemini_key_hint', '(not set)')})")
    add_row("openrouter_key",
            ttk.Entry(frame, textvariable=vars_["openrouter_api_key"],
                      show="*"),
            f"{label('key_hint', lang)} "
            f"({values.get('openrouter_key_hint', '(not set)')})")
    add_row("gemini_model",
            ttk.Combobox(frame, textvariable=vars_["gemini_model"],
                         values=list(GEMINI_MODELS)))
    add_row("openrouter_model",
            ttk.Combobox(frame, textvariable=vars_["openrouter_model"],
                         values=list(OPENROUTER_MODELS)))
    # Editable fallback lists: Gemini models tried on 404, OpenRouter
    # free models tried when there are no credits (402).
    add_row("gemini_models",
            ttk.Entry(frame, textvariable=vars_["gemini_models"]))
    add_row("openrouter_models",
            ttk.Entry(frame, textvariable=vars_["openrouter_models"]))

    order_frame = ttk.Frame(frame)
    order_labels = {value: text for value, text in PROVIDER_ORDER_CHOICES}
    order_box = ttk.Combobox(
        order_frame, state="readonly",
        values=[text for _value, text in PROVIDER_ORDER_CHOICES])
    current_order = vars_["provider_order"].get()
    order_box.set(order_labels.get(current_order,
                                   PROVIDER_ORDER_CHOICES[0][1]))
    order_box.pack(fill="x", expand=True)

    def _order_changed(_event: Any = None) -> None:
        for value, text in PROVIDER_ORDER_CHOICES:
            if order_box.get() == text:
                vars_["provider_order"].set(value)

    order_box.bind("<<ComboboxSelected>>", _order_changed)
    add_row("provider_order", order_frame)

    language_frame = ttk.Frame(frame)
    for code, text in LANGUAGE_CHOICES:
        ttk.Radiobutton(language_frame, text=text, value=code,
                        variable=vars_["language"]).pack(side="left",
                                                          padx=6)
    add_row("language", language_frame)

    for key in ("master_data_dir", "profiles_dir"):
        picker = ttk.Frame(frame)
        ttk.Entry(picker, textvariable=vars_[key]).pack(
            side="left", fill="x", expand=True)

        def _browse(var: Any = vars_[key]) -> None:
            chosen = filedialog.askdirectory(
                initialdir=var.get() or str(Path.home()))
            if chosen:
                var.set(chosen)

        ttk.Button(picker, text=label("browse", lang),
                   command=_browse).pack(side="left", padx=(6, 0))
        add_row("master_dir" if key == "master_data_dir" else key, picker)

    def collect() -> dict[str, Any]:
        return {key: var.get().strip() for key, var in vars_.items()}

    def do_save(test: bool = False) -> None:
        try:
            result = apply_setup(collect(), env_path=env_path,
                                 tester=tester, test=test,
                                 require_key=require_key)
        except (SetupError, ValueError, OSError) as exc:
            messagebox.showerror(label("title", lang), str(exc))
            return
        lines = [label("saved", lang)]
        lines.extend(result["warnings"])
        if result["needs_setup"]:
            lines.append(label("no_key", lang))
        for name, outcome in (result["test_results"] or {}).items():
            mark = "✓" if outcome["ok"] else "✗"
            lines.append(f"{mark} {name}: {outcome['message']}")
            for warning in outcome.get("warnings") or []:
                lines.append(f"  ⚠ {warning}")
        # Show the auto-selected working model in the form.
        for name, model in (result.get("selected_models")
                            or {}).items():
            if f"{name}_model" in vars_:
                vars_[f"{name}_model"].set(model)
        status.set("\n".join(lines))
        # Never keep typed keys sitting in the form after saving.
        vars_["gemini_api_key"].set("")
        vars_["openrouter_api_key"].set("")
        if on_save is not None:
            on_save(result)

    buttons = ttk.Frame(frame)
    buttons.grid(row=row, column=0, columnspan=2, sticky="e", pady=(10, 4))
    ttk.Button(buttons, text=label("test", lang),
               command=lambda: do_save(test=True)).pack(side="left", padx=4)
    ttk.Button(buttons, text=label("save", lang),
               command=lambda: do_save(test=False)).pack(side="left", padx=4)
    row += 1
    ttk.Label(frame, textvariable=status, wraplength=560,
              justify="left").grid(row=row, column=0, columnspan=2,
                                   sticky="w")
    return {"frame": frame, "vars": vars_, "collect": collect,
            "status": status, "save": do_save}


def run_setup_wizard(parent: Any = None,
                     env_path: str | Path | None = None,
                     settings: Settings | None = None,
                     tester: Callable[[Settings], Any] | None = None,
                     on_done: Callable[[dict[str, Any] | None], None]
                     | None = None) -> bool:
    """Show the first-run wizard; True when settings were saved.

    With ``parent`` (the GUI root) it opens as a modal Toplevel;
    without one it creates its own window and runs the main loop.
    Skipping is allowed: data entry works without an API key, and the
    wizard can be reopened from the Settings tab.
    """
    try:
        import tkinter as tk
        from tkinter import ttk
    except ImportError as exc:  # pragma: no cover - depends on system
        raise SystemExit(
            "Tkinter is not available on this system. Set GEMINI_API_KEY "
            "/ OPENROUTER_API_KEY in a .env file instead (see "
            ".env.example).") from exc

    current = _settings_for(env_path, settings)
    lang = current.language
    standalone = parent is None
    root = tk.Tk() if standalone else tk.Toplevel(parent)
    root.title(label("title", lang))
    root.minsize(640, 520)
    outcome: dict[str, Any] = {"saved": False, "result": None}

    def _saved(result: dict[str, Any]) -> None:
        outcome["saved"] = True
        outcome["result"] = result

    widgets = create_setup_widgets(
        root, initial=values_from_settings(current), language=lang,
        on_save=_saved, env_path=env_path, tester=tester,
        require_key=False)
    widgets["frame"].pack(fill="both", expand=True)
    footer = ttk.Frame(root, padding=(12, 0, 12, 12))
    footer.pack(fill="x")
    ttk.Button(footer, text=label("skip", lang),
               command=root.destroy).pack(side="right")
    ttk.Button(footer, text="বন্ধ করুন / Close",
               command=root.destroy).pack(side="right", padx=6)
    if standalone:
        root.mainloop()
    else:
        root.transient(parent)
        root.grab_set()
        parent.wait_window(root)
    if on_done is not None:
        on_done(outcome["result"])
    return bool(outcome["saved"])


def main() -> int:  # pragma: no cover - interactive entry point
    return 0 if run_setup_wizard() else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
