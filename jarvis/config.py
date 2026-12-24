"""Configuration from environment variables / a local ``.env`` file.

API keys are never hardcoded and never printed: :meth:`Settings.masked`
and :meth:`Settings.summary` are the only display helpers, and
:func:`save_env` writes values without echoing them anywhere.

Backward compatibility: ``Settings(gemini_api_key=..., openrouter_api_key=...)``,
``Settings.from_env()`` and ``settings.masked(key)`` behave as before.
New in the production build: UI language (``JARVIS_LANGUAGE``, ``bn``/``en``;
the legacy ``bn-BD``/``en-US`` spellings used by :mod:`jarvis.voice` are
accepted and written back), provider fallback order
(``JARVIS_PROVIDER_ORDER``), model names, master-data / calibration-profile /
report directories, safe ``.env`` writing and calibration-profile loading.
"""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

PROVIDERS = ("gemini", "openrouter")
LANGUAGES = ("bn", "en")
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
DEFAULT_OPENROUTER_MODEL = "openai/gpt-4o-mini"
# Fallback models tried (in order) when the configured model is
# unavailable. Gemini: on 404/model-not-found. OpenRouter: on
# 402 (no credits for paid models) / 404 / 429, so the free models
# keep JARVIS working without a balance. Both lists are overridable
# with the comma-separated JARVIS_GEMINI_MODELS /
# JARVIS_OPENROUTER_MODELS environment variables.
DEFAULT_GEMINI_FALLBACK_MODELS = (
    "gemini-flash-latest", "gemini-2.0-flash", "gemini-1.5-flash")
DEFAULT_OPENROUTER_FREE_MODELS = (
    "openrouter/free",
    "meta-llama/llama-3.3-70b-instruct:free",
    "google/gemini-2.0-flash-exp:free",
    "deepseek/deepseek-chat-v3-0324:free")


def parse_model_list(value: Any,
                     default: Any = ()) -> list[str]:
    """Normalise a model fallback list to a deduped list of names.

    Accepts a list/tuple or a comma/space separated string such as
    ``"gemini-flash-latest,gemini-2.0-flash"``. An empty/unusable
    value falls back to ``default`` (itself parsed the same way).
    A leading ``models/`` prefix (Gemini ListModels spelling) is
    stripped.
    """
    names: list[str] = []
    if isinstance(value, (list, tuple)):
        raw = [str(item) for item in value]
    elif value:
        raw = re.split(r"[,\s]+", str(value).strip())
    else:
        raw = []
    for item in raw:
        name = item.strip().strip(",")
        if name.startswith("models/"):
            name = name[len("models/"):]
        if name and name not in names:
            names.append(name)
    if not names and default:
        return parse_model_list(default)
    return names

# Master-data list kinds -> file name inside the master-data directory.
# Names follow jarvis.masterdata (``<kind>s.txt``) plus the two mapping
# files the voucher validators accept (name = value per line).
MASTER_FILES = {
    "party": "partys.txt",
    "customer": "customers.txt",
    "supplier": "suppliers.txt",
    "item": "items.txt",
    "ledger": "ledgers.txt",
    "bank": "banks.txt",
    "sales_ledger": "sales_ledgers.txt",
    "stock": "stocks.txt",
    "ledger_types": "ledger_types.txt",
    "party_balances": "party_balances.txt",
}

_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_BARE_VALUE_RE = re.compile(r"^[A-Za-z0-9_./:@%+=,-]+$")


def is_frozen() -> bool:
    """True when running as a PyInstaller-built executable."""
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """Directory of the running program.

    Frozen (JARVIS.exe): the folder containing the exe, so a ``.env``
    placed next to the exe is found no matter what the working
    directory / shortcut "Start in" folder is.  From source: the
    project root (parent of the ``jarvis`` package).
    """
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def env_search_paths() -> list[Path]:
    """Candidate .env locations, most specific first."""
    paths: list[Path] = []
    explicit = os.environ.get("JARVIS_ENV_FILE", "").strip()
    if explicit:
        paths.append(Path(explicit).expanduser())
    for candidate in (app_dir() / ".env", Path.cwd() / ".env",
                      Path.home() / ".jarvis" / ".env"):
        if candidate not in paths:
            paths.append(candidate)
    return paths


def _load_dotenv(env_path: str | Path | None = None) -> None:
    # Load every existing candidate without overriding real env vars;
    # earlier (more specific) files win because load_dotenv does not
    # overwrite values that are already set.
    candidates = [Path(env_path)] if env_path else env_search_paths()
    try:
        from dotenv import load_dotenv

        for candidate in candidates:
            if candidate.is_file():
                load_dotenv(dotenv_path=str(candidate))
    except Exception:
        # python-dotenv is a core dependency, but the app should still work
        # with plain environment variables if it is missing.  Fall back
        # to the built-in parser so exe users still get their keys.
        for candidate in candidates:
            if candidate.is_file():
                for key, value in read_env(candidate).items():
                    os.environ.setdefault(key, value)


def normalize_language(value: Any, default: str = "bn") -> str:
    """'bn', 'bn-BD', 'bengali', 'বাংলা' -> 'bn'; 'en*', 'english' -> 'en'."""
    text = str(value or "").strip().lower()
    if text.startswith("bn") or text in ("bengali", "bangla", "বাংলা"):
        return "bn"
    if text.startswith("en") or text == "english":
        return "en"
    return default if default in LANGUAGES else "bn"


def language_locale(language: Any) -> str:
    """Locale spelling written to .env so jarvis.voice keeps working."""
    return "bn-BD" if normalize_language(language) == "bn" else "en-US"


def parse_provider_order(value: Any,
                         provider: str | None = None) -> list[str]:
    """Normalise a provider fallback order to a list of provider names.

    Accepts a list/tuple or a string such as ``"openrouter,gemini"``,
    ``"openrouter>gemini"`` or ``"openrouter gemini"``. Unknown names are
    dropped, duplicates removed, and any provider not mentioned is
    appended as the final fallback. With no usable value the order is
    derived from the legacy ``provider`` setting (``auto``/``gemini`` ->
    Gemini first, ``openrouter`` -> OpenRouter first).
    """
    names: list[str] = []
    if isinstance(value, (list, tuple)):
        raw = [str(item) for item in value]
    elif value:
        raw = re.split(r"[,>\s]+", str(value).strip())
    else:
        raw = []
    for item in raw:
        name = item.strip().lower()
        if name in PROVIDERS and name not in names:
            names.append(name)
    if not names:
        first = str(provider or "auto").strip().lower()
        names = ["openrouter", "gemini"] if first == "openrouter" \
            else ["gemini", "openrouter"]
    for name in PROVIDERS:
        if name not in names:
            names.append(name)
    return names


def jarvis_home() -> Path:
    """Base data directory: ``$JARVIS_HOME`` or ``~/.jarvis``."""
    home = os.environ.get("JARVIS_HOME", "").strip()
    return Path(home).expanduser() if home else Path.home() / ".jarvis"


def default_master_data_dir() -> Path:
    env = os.environ.get("JARVIS_MASTER_DIR", "").strip()
    return Path(env).expanduser() if env else jarvis_home() / "master"


def default_profiles_dir() -> Path:
    env = os.environ.get("JARVIS_PROFILES_DIR", "").strip()
    return Path(env).expanduser() if env else jarvis_home() / "profiles"


def default_reports_dir() -> Path:
    env = os.environ.get("JARVIS_REPORTS_DIR", "").strip()
    return Path(env).expanduser() if env else jarvis_home() / "reports"


def default_env_path() -> Path:
    """Where setup writes keys.

    ``$JARVIS_ENV_FILE`` wins.  Frozen exe: ``.env`` next to the exe
    when that folder is writable, else ``~/.jarvis/.env`` (e.g. exe in
    Program Files).  From source: ``./.env`` as before.  An existing
    .env in any search location is reused so setup updates the file
    the user already has.
    """
    env = os.environ.get("JARVIS_ENV_FILE", "").strip()
    if env:
        return Path(env).expanduser()
    for candidate in env_search_paths():
        if candidate.is_file():
            return candidate
    if is_frozen():
        beside_exe = app_dir() / ".env"
        if os.access(app_dir(), os.W_OK):
            return beside_exe
        return Path.home() / ".jarvis" / ".env"
    return Path.cwd() / ".env"


# --------------------------------------------------------------------------
# .env reading / writing
# --------------------------------------------------------------------------
def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1]
    if len(value) >= 2 and value[0] == value[-1] == '"':
        body = value[1:-1]
        escapes = {"n": "\n", "r": "\r", "t": "\t", '"': '"',
                   "$": "$", "\\": "\\"}
        out: list[str] = []
        index = 0
        while index < len(body):
            char = body[index]
            if char == "\\" and index + 1 < len(body) \
                    and body[index + 1] in escapes:
                out.append(escapes[body[index + 1]])
                index += 2
            else:
                out.append(char)
                index += 1
        return "".join(out)
    # Bare value: an inline comment starts at ' #'.
    return value.split(" #", 1)[0].strip()


def read_env(path: str | Path | None = None) -> dict[str, str]:
    """Parse a .env file into a dict (no python-dotenv needed).

    Missing file -> ``{}``. Comments, blank lines and an optional
    ``export `` prefix are handled; later keys win.
    """
    target = Path(path).expanduser() if path else default_env_path()
    values: dict[str, str] = {}
    try:
        lines = target.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return values
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        if stripped.startswith("export "):
            stripped = stripped[len("export "):].lstrip()
        key, _, raw = stripped.partition("=")
        key = key.strip()
        if _ENV_KEY_RE.match(key):
            values[key] = _unquote(raw)
    return values


def _quote_env_value(value: str) -> str:
    if value and _BARE_VALUE_RE.match(value):
        return value
    if "$" in value and "'" not in value and "\n" not in value \
            and "\r" not in value:
        # Single quotes: literal in both python-dotenv and read_env, so
        # '$' cannot trigger variable expansion.
        return f"'{value}'"
    escaped = (value.replace("\\", "\\\\").replace('"', '\\"')
               .replace("$", "\\$").replace("\n", "\\n")
               .replace("\r", "\\r").replace("\t", "\\t"))
    return f'"{escaped}"'


def save_env(values: Mapping[str, Any],
             path: str | Path | None = None) -> Path:
    """Write ``values`` into a .env file safely; return the file path.

    Existing comments, blank lines and unrelated keys are preserved;
    updated keys are replaced in place (duplicate lines for an updated
    key are dropped) and new keys are appended. A value of ``None``
    removes the key. Values are quoted when they contain spaces, ``#``,
    quotes, ``$`` or other special characters, so the file round-trips
    through python-dotenv and :func:`read_env`. The write is atomic
    (temp file + replace) and best-effort ``0600``. Nothing is printed,
    so secrets never reach the console or a log.
    """
    target = Path(path).expanduser() if path else default_env_path()
    updates: dict[str, str | None] = {}
    for key, value in values.items():
        name = str(key).strip()
        if not _ENV_KEY_RE.match(name):
            raise ValueError(f"Invalid environment variable name: {key!r}")
        updates[name] = None if value is None else str(value)

    try:
        existing = target.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        existing = []

    out: list[str] = []
    written: set[str] = set()
    for line in existing:
        stripped = line.strip()
        probe = stripped[len("export "):].lstrip() \
            if stripped.startswith("export ") else stripped
        key = probe.partition("=")[0].strip() if "=" in probe else ""
        if key in updates:
            if key in written or updates[key] is None:
                written.add(key)
                continue  # drop duplicate / removed key lines
            out.append(f"{key}={_quote_env_value(updates[key] or '')}")
            written.add(key)
        else:
            out.append(line)
    for key, value in updates.items():
        if key not in written and value is not None:
            out.append(f"{key}={_quote_env_value(value)}")
    text = "\n".join(out).rstrip("\n")
    text = text + "\n" if text else ""

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass  # e.g. Windows: ACLs govern access instead
    tmp.replace(target)
    return target


def load_profiles(profiles_dir: str | Path | None = None) \
        -> dict[str, dict[str, Any]]:
    """Load calibration profile JSON files: ``{module: profile}``.

    Unreadable or non-object files are skipped here (the calibration
    module reports them properly); a missing directory yields ``{}``.
    """
    folder = Path(profiles_dir).expanduser() if profiles_dir \
        else default_profiles_dir()
    profiles: dict[str, dict[str, Any]] = {}
    if not folder.is_dir():
        return profiles
    for file in sorted(folder.glob("*.json")):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            profiles[str(data.get("module") or file.stem)] = data
    return profiles


# --------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------
def _avatar_kwargs(env) -> dict:
    from .avatar import AvatarSettings

    avatar = AvatarSettings.from_env_values(env)
    return {"avatar_animation": avatar.enabled,
            "avatar_speed": avatar.speed,
            "avatar_size": avatar.size,
            "avatar_floating": avatar.floating,
            "avatar_reduced_motion": avatar.reduced_motion}


@dataclass
class Settings:
    gemini_api_key: str = ""
    openrouter_api_key: str = ""
    gemini_model: str = DEFAULT_GEMINI_MODEL
    openrouter_model: str = DEFAULT_OPENROUTER_MODEL
    # Fallback model lists (see DEFAULT_* above; env:
    # JARVIS_GEMINI_MODELS / JARVIS_OPENROUTER_MODELS, comma-separated).
    gemini_models: list[str] = field(default_factory=list)
    openrouter_models: list[str] = field(default_factory=list)
    # Optional file caching the last working provider+model names
    # (never keys); env JARVIS_MODEL_CACHE_FILE. Empty = memory only.
    model_cache_file: str = ""
    # auto | gemini | openrouter  (auto = Gemini first, OpenRouter fallback)
    provider: str = "auto"
    request_timeout: int = 60
    # UI language: "bn" (default) or "en"; JARVIS_LANGUAGE also accepts
    # the bn-BD / en-US spellings jarvis.voice uses.
    language: str = "bn"
    # Provider fallback order, e.g. ["openrouter", "gemini"]. Derived
    # from `provider` when not given explicitly.
    provider_order: list[str] = field(default_factory=list)
    master_data_dir: str = ""
    profiles_dir: str = ""
    reports_dir: str = ""
    # Animated avatar preferences (see jarvis.avatar.AvatarSettings).
    avatar_animation: bool = True
    avatar_speed: float = 1.0
    avatar_size: int = 160
    avatar_floating: bool = False
    avatar_reduced_motion: bool = False

    def __post_init__(self) -> None:
        self.gemini_api_key = str(self.gemini_api_key or "").strip()
        self.openrouter_api_key = str(self.openrouter_api_key or "").strip()
        self.gemini_model = str(self.gemini_model or "").strip() \
            or DEFAULT_GEMINI_MODEL
        self.openrouter_model = str(self.openrouter_model or "").strip() \
            or DEFAULT_OPENROUTER_MODEL
        self.gemini_models = parse_model_list(
            self.gemini_models, DEFAULT_GEMINI_FALLBACK_MODELS)
        self.openrouter_models = parse_model_list(
            self.openrouter_models, DEFAULT_OPENROUTER_FREE_MODELS)
        self.model_cache_file = str(self.model_cache_file or "").strip()
        provider = str(self.provider or "auto").strip().lower()
        self.provider = provider if provider in ("auto",) + PROVIDERS \
            else "auto"
        try:
            self.request_timeout = max(1, int(self.request_timeout))
        except (TypeError, ValueError):
            self.request_timeout = 60
        self.language = normalize_language(self.language)
        self.provider_order = parse_provider_order(
            self.provider_order, provider=self.provider)
        self.master_data_dir = str(self.master_data_dir or "").strip() \
            or str(default_master_data_dir())
        self.profiles_dir = str(self.profiles_dir or "").strip() \
            or str(default_profiles_dir())
        self.reports_dir = str(self.reports_dir or "").strip() \
            or str(default_reports_dir())
        from .avatar import AvatarSettings

        avatar = AvatarSettings(
            enabled=self.avatar_animation, speed=self.avatar_speed,
            size=self.avatar_size, floating=self.avatar_floating,
            reduced_motion=self.avatar_reduced_motion)
        self.avatar_animation = avatar.enabled
        self.avatar_speed = avatar.speed
        self.avatar_size = avatar.size
        self.avatar_floating = avatar.floating
        self.avatar_reduced_motion = avatar.reduced_motion

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None,
                 env_path: str | Path | None = None) -> "Settings":
        """Build from the environment (loading .env first), or from an
        explicit mapping when ``env`` is given (used by tests/setup)."""
        if env is None:
            _load_dotenv(env_path)
            env = os.environ

        def get(name: str, default: str = "") -> str:
            return str(env.get(name, default) or "").strip()

        try:
            timeout = int(get("JARVIS_TIMEOUT", "60") or "60")
        except ValueError:
            timeout = 60
        provider = get("JARVIS_PROVIDER", "auto").lower() or "auto"
        return cls(
            gemini_api_key=get("GEMINI_API_KEY"),
            openrouter_api_key=get("OPENROUTER_API_KEY"),
            gemini_model=get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL),
            openrouter_model=get("OPENROUTER_MODEL",
                                 DEFAULT_OPENROUTER_MODEL),
            gemini_models=parse_model_list(
                get("JARVIS_GEMINI_MODELS"),
                DEFAULT_GEMINI_FALLBACK_MODELS),
            openrouter_models=parse_model_list(
                get("JARVIS_OPENROUTER_MODELS"),
                DEFAULT_OPENROUTER_FREE_MODELS),
            model_cache_file=get("JARVIS_MODEL_CACHE_FILE"),
            provider=provider,
            request_timeout=timeout,
            language=get("JARVIS_LANGUAGE", "bn-BD"),
            provider_order=parse_provider_order(
                get("JARVIS_PROVIDER_ORDER"), provider=provider),
            master_data_dir=get("JARVIS_MASTER_DIR"),
            profiles_dir=get("JARVIS_PROFILES_DIR"),
            reports_dir=get("JARVIS_REPORTS_DIR"),
            **_avatar_kwargs(env),
        )

    # -- derived values ---------------------------------------------------
    @property
    def has_gemini_key(self) -> bool:
        return bool(self.gemini_api_key)

    @property
    def has_openrouter_key(self) -> bool:
        return bool(self.openrouter_api_key)

    @property
    def has_any_key(self) -> bool:
        return self.has_gemini_key or self.has_openrouter_key

    @property
    def primary_provider(self) -> str:
        return self.provider_order[0] if self.provider_order else "gemini"

    @property
    def master_data_path(self) -> Path:
        return Path(self.master_data_dir).expanduser()

    @property
    def profiles_path(self) -> Path:
        return Path(self.profiles_dir).expanduser()

    @property
    def reports_path(self) -> Path:
        return Path(self.reports_dir).expanduser()

    @property
    def master_paths(self) -> dict[str, Path]:
        """Master-data list files by kind (see :data:`MASTER_FILES`)."""
        return {kind: self.master_data_path / name
                for kind, name in MASTER_FILES.items()}

    @property
    def avatar_settings(self):
        from .avatar import AvatarSettings

        return AvatarSettings(
            enabled=self.avatar_animation, speed=self.avatar_speed,
            size=self.avatar_size, floating=self.avatar_floating,
            reduced_motion=self.avatar_reduced_motion)

    def load_profiles(self) -> dict[str, dict[str, Any]]:
        return load_profiles(self.profiles_dir)

    def masked(self, key: str) -> str:
        if not key:
            return "(not set)"
        return key[:4] + "..." + key[-2:] if len(key) > 8 else "(set)"

    def summary(self) -> dict[str, Any]:
        """Display-safe snapshot (keys masked) for dashboard/logs."""
        return {
            "gemini_api_key": self.masked(self.gemini_api_key),
            "openrouter_api_key": self.masked(self.openrouter_api_key),
            "gemini_model": self.gemini_model,
            "openrouter_model": self.openrouter_model,
            "gemini_models": list(self.gemini_models),
            "openrouter_models": list(self.openrouter_models),
            "model_cache_file": self.model_cache_file,
            "provider": self.provider,
            "provider_order": list(self.provider_order),
            "language": self.language,
            "request_timeout": self.request_timeout,
            "master_data_dir": self.master_data_dir,
            "profiles_dir": self.profiles_dir,
            "reports_dir": self.reports_dir,
            "avatar_animation": self.avatar_animation,
            "avatar_speed": self.avatar_speed,
            "avatar_size": self.avatar_size,
            "avatar_floating": self.avatar_floating,
            "avatar_reduced_motion": self.avatar_reduced_motion,
        }

    def to_env_values(self, include_secrets: bool = False) \
            -> dict[str, str]:
        """Env-var mapping for :func:`save_env`.

        Secrets are included only when ``include_secrets`` is true, so a
        plain settings save can never blank or leak a key by accident.
        Language is written as a locale (``bn-BD``/``en-US``) for
        jarvis.voice compatibility.
        """
        values = {
            "GEMINI_MODEL": self.gemini_model,
            "OPENROUTER_MODEL": self.openrouter_model,
            "JARVIS_GEMINI_MODELS": ",".join(self.gemini_models),
            "JARVIS_OPENROUTER_MODELS": ",".join(self.openrouter_models),
            "JARVIS_PROVIDER": self.provider,
            "JARVIS_PROVIDER_ORDER": ",".join(self.provider_order),
            "JARVIS_TIMEOUT": str(self.request_timeout),
            "JARVIS_LANGUAGE": language_locale(self.language),
            "JARVIS_MASTER_DIR": self.master_data_dir,
            "JARVIS_PROFILES_DIR": self.profiles_dir,
            "JARVIS_REPORTS_DIR": self.reports_dir,
            **self.avatar_settings.to_env_values(),
        }
        if self.model_cache_file:
            values["JARVIS_MODEL_CACHE_FILE"] = self.model_cache_file
        if include_secrets:
            values["GEMINI_API_KEY"] = self.gemini_api_key
            values["OPENROUTER_API_KEY"] = self.openrouter_api_key
        return values
