"""Maintenance helpers: backup/restore, update check, PDF reports,
optional-feature status and the master-data editor.

Safety rules baked in:
  * A backup NEVER contains real ``.env`` secrets unless the caller
    explicitly passes ``include_secrets=True`` (CLI:
    ``--include-secrets``) and even then the result carries a loud
    warning.  By default only a secret-stripped ``settings.env`` is
    stored, so a backup zip is safe to copy/share for support.
  * Restore verifies the manifest + SHA-256 checksums BEFORE writing
    anything, refuses zip entries that would escape their target
    folders, and requires explicit confirmation.
  * The update checker only *reads* a version file/URL — it never
    downloads or installs anything.
  * The PDF writer is hand-rolled (no reportlab/fpdf dependency) and
    honest about Bengali text: without an embedded Bengali font it
    cannot shape Bengali script, so Bengali words are transliterated
    where a known label exists and otherwise replaced by a visible
    placeholder note (the CSV/TXT report keeps the full text).
"""
from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import tempfile
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from . import __version__


class MaintenanceError(Exception):
    pass


_SECRET_KEY_RE = re.compile(
    r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|AUTH|CREDENTIAL|PRIVATE|"
    r"BEARER|SESSION|COOKIE)", re.IGNORECASE)


def is_secret_key(key: str) -> bool:
    return bool(_SECRET_KEY_RE.search(str(key)))


def strip_secrets_from_env_text(text: str) -> str:
    """Blank secret values in .env text; keep keys/comments/structure."""
    out = []
    for line in text.splitlines():
        stripped = line.strip()
        probe = stripped[len("export "):].lstrip() \
            if stripped.startswith("export ") else stripped
        if probe and not probe.startswith("#") and "=" in probe:
            key = probe.partition("=")[0].strip()
            if is_secret_key(key):
                out.append(f"{key}=  # (secret removed from backup)")
                continue
        out.append(line)
    return "\n".join(out) + ("\n" if out else "")


# --------------------------------------------------------------------------
# Backup / restore
# --------------------------------------------------------------------------

def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _default_sources() -> dict[str, Any]:
    from .config import (app_dir, default_env_path,
                         default_master_data_dir, default_profiles_dir,
                         default_reports_dir, env_search_paths)
    from .store import default_db_path

    env_file = next((p for p in env_search_paths() if p.is_file()),
                    default_env_path())
    return {
        "env_file": env_file,
        "env_example": app_dir() / ".env.example",
        "db_file": default_db_path(),
        "master_dir": default_master_data_dir(),
        "profiles_dir": default_profiles_dir(),
        "reports_dir": default_reports_dir(),
    }


def _db_bytes(db_file: Path) -> bytes:
    """Consistent SQLite snapshot bytes (falls back to a plain read)."""
    try:
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = Path(tmp) / "snapshot.db"
            source = sqlite3.connect(f"file:{db_file}?mode=ro",
                                     uri=True)
            try:
                dest = sqlite3.connect(str(snapshot))
                try:
                    source.backup(dest)
                finally:
                    dest.close()
            finally:
                source.close()
            return snapshot.read_bytes()
    except Exception:
        return db_file.read_bytes()


def create_backup(output: str | Path,
                  include_secrets: bool = False,
                  overwrite: bool = False,
                  sources: dict[str, Any] | None = None,
                  extra_paths: Iterable[str | Path] = (),
                  ) -> dict[str, Any]:
    """Zip settings (secret-safe), memory DB, master data, calibration
    profiles and reports, with a manifest + SHA-256 checksums.

    ``sources`` overrides any of env_file / env_example / db_file /
    master_dir / profiles_dir / reports_dir (used by tests and the
    CLI's path flags).  Missing pieces are noted, not fatal.
    """
    target = Path(output)
    if target.exists() and not overwrite:
        raise MaintenanceError(
            f"ব্যাকআপ ফাইল আগেই আছে: {target} — অন্য নাম দিন বা "
            "--force ব্যবহার করুন / backup file already exists; "
            "choose another name or pass --force")
    src = {**_default_sources(), **(sources or {})}
    files: list[dict[str, Any]] = []
    payloads: list[tuple[str, bytes]] = []
    notes: list[str] = []

    def add(arcname: str, data: bytes, kind: str) -> None:
        payloads.append((arcname, data))
        files.append({"arcname": arcname, "kind": kind,
                      "size": len(data), "sha256": _sha256(data)})

    env_file = Path(src["env_file"]) if src.get("env_file") else None
    if env_file and env_file.is_file():
        raw = env_file.read_bytes()
        if include_secrets:
            add("settings/.env", raw, "settings_secrets")
        else:
            safe = strip_secrets_from_env_text(
                raw.decode("utf-8", "replace"))
            add("settings/settings.env", safe.encode("utf-8"),
                "settings")
    else:
        notes.append("no .env file found; settings not backed up")
    example = Path(src["env_example"]) if src.get("env_example") else None
    if example and example.is_file():
        add("settings/.env.example", example.read_bytes(),
            "settings_example")

    db_file = Path(src["db_file"]) if src.get("db_file") else None
    if db_file and db_file.is_file():
        add("data/jarvis.db", _db_bytes(db_file), "memory_db")
    else:
        notes.append("memory database not found; skipped")

    for kind, key in (("master", "master_dir"),
                      ("profiles", "profiles_dir"),
                      ("reports", "reports_dir")):
        folder = Path(src[key]) if src.get(key) else None
        if not folder or not folder.is_dir():
            notes.append(f"{kind} folder not found; skipped")
            continue
        for path in sorted(folder.rglob("*")):
            if path.is_file() and path.name != ".env":
                rel = path.relative_to(folder).as_posix()
                add(f"{kind}/{rel}", path.read_bytes(), kind)

    for extra in extra_paths:
        path = Path(extra)
        if path.is_file():
            add(f"extra/{path.name}", path.read_bytes(), "extra")
        else:
            notes.append(f"extra path not found: {path}")

    manifest = {
        "format": "jarvis-backup",
        "format_version": 1,
        "jarvis_version": __version__,
        "created_at": datetime.now().astimezone().isoformat(
            timespec="seconds"),
        "include_secrets": bool(include_secrets),
        "files": files,
        "notes": notes,
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for arcname, data in payloads:
            archive.writestr(arcname, data)
        archive.writestr("manifest.json", json.dumps(
            manifest, ensure_ascii=False, indent=2))
    result: dict[str, Any] = {
        "path": str(target),
        "files": len(files),
        "include_secrets": bool(include_secrets),
        "manifest": manifest,
        "notes": notes,
    }
    if include_secrets:
        result["warning"] = (
            "⚠️ এই ব্যাকআপে আসল .env সিক্রেট (API key/password) আছে — "
            "কারো সঙ্গে শেয়ার করবেন না, নিরাপদ জায়গায় রাখুন। / "
            "This backup contains real .env secrets (API keys / "
            "passwords). Do NOT share it; store it somewhere safe.")
    return result


def _read_manifest(archive: zipfile.ZipFile) -> dict[str, Any]:
    try:
        raw = archive.read("manifest.json")
    except KeyError as exc:
        raise MaintenanceError(
            "এটি JARVIS ব্যাকআপ নয় (manifest.json নেই) / not a JARVIS "
            "backup: manifest.json missing") from exc
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise MaintenanceError(
            "ব্যাকআপ manifest পড়া যায়নি / backup manifest is "
            "unreadable") from exc
    if manifest.get("format") != "jarvis-backup":
        raise MaintenanceError(
            "এটি JARVIS ব্যাকআপ নয় / not a JARVIS backup "
            f"(format={manifest.get('format')!r})")
    return manifest


def verify_backup(path: str | Path) -> dict[str, Any]:
    """Check manifest + every checksum; writes nothing."""
    target = Path(path)
    if not target.is_file():
        raise MaintenanceError(
            f"ব্যাকআপ ফাইল পাওয়া যাচ্ছে না / backup not found: {target}")
    try:
        archive = zipfile.ZipFile(target)
    except zipfile.BadZipFile as exc:
        raise MaintenanceError(
            f"ব্যাকআপ ফাইলটি নষ্ট (zip নয়) / not a valid zip: {target}"
        ) from exc
    with archive:
        manifest = _read_manifest(archive)
        problems = []
        for entry in manifest.get("files", []):
            arcname = entry.get("arcname", "")
            try:
                data = archive.read(arcname)
            except KeyError:
                problems.append(f"missing in zip: {arcname}")
                continue
            if _sha256(data) != entry.get("sha256"):
                problems.append(f"checksum mismatch: {arcname}")
            if len(data) != entry.get("size"):
                problems.append(f"size mismatch: {arcname}")
    return {"path": str(target), "ok": not problems,
            "problems": problems, "manifest": manifest}


_RESTORE_PREFIXES = ("settings/", "data/", "master/", "profiles/",
                     "reports/", "extra/")


def restore_backup(path: str | Path,
                   confirmed: bool = False,
                   destinations: dict[str, Any] | None = None,
                   ) -> dict[str, Any]:
    """Restore a backup after checksum verification.

    Requires ``confirmed=True`` (CLI ``--yes``).  Existing files that
    would be overwritten are first copied to ``<name>.bak-<stamp>``
    beside themselves.  A secret-safe ``settings.env`` is merged into
    the live .env (existing secret values are preserved); a full
    ``settings/.env`` (only present in --include-secrets backups)
    replaces it after the .bak copy.
    """
    if not confirmed:
        raise MaintenanceError(
            "নিশ্চিতকরণ ছাড়া restore করা যাবে না — কিছুই বদলায়নি। "
            "--yes দিয়ে আবার চালান। / Restore needs explicit "
            "confirmation (--yes); nothing was changed.")
    check = verify_backup(path)
    if not check["ok"]:
        raise MaintenanceError(
            "ব্যাকআপ যাচাই ব্যর্থ, restore বন্ধ: "
            + "; ".join(check["problems"])
            + " / backup verification failed; restore aborted")
    dest = {**_default_sources(), **(destinations or {})}
    roots = {
        "master": Path(dest["master_dir"]),
        "profiles": Path(dest["profiles_dir"]),
        "reports": Path(dest["reports_dir"]),
        "extra": Path(dest.get("extra_dir")
                      or Path(dest["reports_dir"]).parent / "extra"),
    }
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    restored: list[str] = []
    backed_up: list[str] = []

    def write_file(target: Path, data: bytes) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            bak = target.with_name(target.name + f".bak-{stamp}")
            shutil.copy2(target, bak)
            backed_up.append(str(bak))
        target.write_bytes(data)
        restored.append(str(target))

    with zipfile.ZipFile(path) as archive:
        for entry in check["manifest"].get("files", []):
            arcname = entry["arcname"]
            # Zip-slip guard: only known prefixes, no traversal.
            if (not arcname.startswith(_RESTORE_PREFIXES)
                    or ".." in Path(arcname).parts
                    or arcname.startswith("/")):
                raise MaintenanceError(
                    f"সন্দেহজনক ব্যাকআপ এন্ট্রি, restore বন্ধ: "
                    f"{arcname} / suspicious backup entry; aborted")
            data = archive.read(arcname)
            if arcname == "settings/.env":
                write_file(Path(dest["env_file"]), data)
            elif arcname == "settings/settings.env":
                from .config import read_env, save_env

                env_target = Path(dest["env_file"])
                if env_target.exists():
                    bak = env_target.with_name(
                        env_target.name + f".bak-{stamp}")
                    shutil.copy2(env_target, bak)
                    backed_up.append(str(bak))
                with tempfile.NamedTemporaryFile(
                        "w", suffix=".env", delete=False,
                        encoding="utf-8") as handle:
                    handle.write(data.decode("utf-8", "replace"))
                    temp_name = handle.name
                try:
                    values = {k: v for k, v in
                              read_env(temp_name).items()
                              if not is_secret_key(k)}
                finally:
                    os.unlink(temp_name)
                save_env(values, env_target)
                restored.append(str(env_target)
                                + " (settings merged, secrets kept)")
            elif arcname == "settings/.env.example":
                write_file(Path(dest["env_example"]), data)
            elif arcname == "data/jarvis.db":
                write_file(Path(dest["db_file"]), data)
            else:
                prefix, _, rel = arcname.partition("/")
                write_file(roots[prefix] / rel, data)
    return {"path": str(path), "restored": restored,
            "backed_up_existing": backed_up,
            "include_secrets": bool(
                check["manifest"].get("include_secrets"))}


# --------------------------------------------------------------------------
# Update checker (read-only; never downloads/installs)
# --------------------------------------------------------------------------

def parse_version(text: str) -> tuple[int, ...] | None:
    match = re.search(r"(\d+(?:\.\d+){1,3})", str(text or ""))
    if not match:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def _version_from_payload(text: str) -> tuple[str, str]:
    """(version, notes) from plain text, JSON or key=value payload."""
    stripped = text.strip()
    if stripped.startswith("{"):
        try:
            data = json.loads(stripped)
            version = str(data.get("version")
                          or data.get("latest_version") or "")
            notes = str(data.get("notes") or data.get("url") or "")
            if version:
                return version, notes
        except ValueError:
            pass
    for line in stripped.splitlines():
        if "=" in line:
            key, _, value = line.partition("=")
            if key.strip().lower() in ("version", "latest_version",
                                       "jarvis_version"):
                return value.strip(), ""
    return stripped.splitlines()[0].strip() if stripped else "", ""


def check_for_update(source: str | None = None,
                     current_version: str | None = None,
                     timeout: float = 5.0,
                     fetcher: Callable[[str], str] | None = None,
                     env: dict[str, str] | None = None,
                     ) -> dict[str, Any]:
    """Compare the local version with a version file URL/path.

    Source resolution: explicit ``source`` -> ``JARVIS_UPDATE_URL``
    -> ``JARVIS_UPDATE_FILE`` (env/.env).  Offline/unreachable sources
    produce a graceful Bengali message, never an exception, and
    nothing is ever downloaded beyond that small version file.
    """
    environ = os.environ if env is None else env
    current = current_version or __version__
    resolved = (source or environ.get("JARVIS_UPDATE_URL", "").strip()
                or environ.get("JARVIS_UPDATE_FILE", "").strip())
    base: dict[str, Any] = {"current_version": current,
                            "source": resolved or None,
                            "latest_version": None, "notes": ""}
    if not resolved:
        return {**base, "status": "not_configured",
                "message_bn": "আপডেট চেকের উৎস সেট করা নেই। .env-তে "
                              "JARVIS_UPDATE_URL বা JARVIS_UPDATE_FILE "
                              "বসান।",
                "message_en": "No update source configured. Set "
                              "JARVIS_UPDATE_URL or JARVIS_UPDATE_FILE "
                              "in .env."}
    try:
        if fetcher is not None:
            payload = fetcher(resolved)
        elif resolved.startswith(("http://", "https://")):
            request = urllib.request.Request(
                resolved, headers={"User-Agent": "JARVIS-update-check"})
            with urllib.request.urlopen(request,
                                        timeout=timeout) as response:
                payload = response.read(65536).decode(
                    "utf-8", "replace")
        else:
            local = Path(resolved.removeprefix("file://")).expanduser()
            payload = local.read_text(encoding="utf-8-sig")
    except Exception as exc:
        return {**base, "status": "offline",
                "message_bn": "আপডেট চেক করা যায়নি — ইন্টারনেট/উৎস "
                              "পাওয়া যাচ্ছে না। পরে আবার চেষ্টা করুন; "
                              "JARVIS আগের মতোই চলবে।",
                "message_en": f"Update check unavailable (offline or "
                              f"source unreachable: {exc}). JARVIS "
                              "keeps working as before."}
    latest, notes = _version_from_payload(payload)
    latest_tuple, current_tuple = parse_version(latest), \
        parse_version(current)
    if latest_tuple is None or current_tuple is None:
        return {**base, "status": "unknown", "latest_version": latest,
                "notes": notes,
                "message_bn": "উৎসে সংস্করণ নম্বর বোঝা যায়নি।",
                "message_en": "Could not parse a version number from "
                              "the update source."}
    width = max(len(latest_tuple), len(current_tuple))
    latest_pad = latest_tuple + (0,) * (width - len(latest_tuple))
    current_pad = current_tuple + (0,) * (width - len(current_tuple))
    if latest_pad > current_pad:
        status = "update_available"
        message_bn = (f"নতুন সংস্করণ {latest} পাওয়া যাচ্ছে "
                      f"(আপনারটি {current})। আপডেট নিজে থেকে ডাউনলোড "
                      "হবে না — নতুন ইনস্টলার/zip নিয়ে আপডেট করুন।")
        message_en = (f"Version {latest} is available (you have "
                      f"{current}). Nothing was downloaded; update "
                      "with the new installer/zip when ready.")
    elif latest_pad < current_pad:
        status = "newer_local"
        message_bn = (f"আপনার সংস্করণ {current} উৎসের {latest}-এর "
                      "চেয়ে নতুন।")
        message_en = (f"Your version {current} is newer than the "
                      f"source's {latest}.")
    else:
        status = "up_to_date"
        message_bn = f"আপনি সর্বশেষ সংস্করণেই আছেন ({current})।"
        message_en = f"You are on the latest version ({current})."
    return {**base, "status": status, "latest_version": latest,
            "notes": notes, "message_bn": message_bn,
            "message_en": message_en}


# --------------------------------------------------------------------------
# Optional features / doctor
# --------------------------------------------------------------------------

_FEATURES: list[dict[str, Any]] = [
    {"name": "web_entry", "label": "Web form entry (Playwright)",
     "modules": ["playwright"],
     "install": "pip install playwright",
     "extra": "then run: playwright install chromium"},
    {"name": "desktop_entry", "label": "Desktop entry (Troyee)",
     "modules": ["pyautogui", "PIL"],
     "install": "pip install pyautogui Pillow"},
    {"name": "voice", "label": "Voice listen/speak + wake word",
     "modules": ["speech_recognition", "pyttsx3", "pyaudio"],
     "install": "pip install SpeechRecognition pyttsx3 PyAudio",
     "extra": "needs a microphone; PyAudio may need system audio "
              "libraries"},
    {"name": "ocr", "label": "OCR for scanned PDFs",
     "modules": ["pytesseract", "pdf2image"],
     "install": "pip install pytesseract pdf2image",
     "extra": "also needs the Tesseract + Poppler system tools "
              "(Bengali OCR: Tesseract 'ben' language pack)",
     "binaries": ["tesseract"]},
    {"name": "caldav", "label": "Calendar (CalDAV)",
     "modules": ["caldav"],
     "install": "pip install caldav",
     "extra": "email (IMAP/SMTP) works without it; a missing/broken "
              "caldav package never blocks JARVIS startup"},
    {"name": "notifications", "label": "Desktop notifications",
     "modules": ["plyer"],
     "install": "pip install plyer"},
    {"name": "clipboard_system",
     "label": "Clipboard / volume / brightness helpers",
     "modules": ["pyperclip", "psutil"],
     "install": "pip install pyperclip psutil"},
    {"name": "safe_delete", "label": "Safe delete (Recycle Bin)",
     "modules": ["send2trash"],
     "install": "pip install send2trash"},
    {"name": "pdf_read", "label": "PDF text reading",
     "modules": ["pypdf"],
     "install": "pip install pypdf"},
    {"name": "excel", "label": "Excel read/write (.xlsx/.xls)",
     "modules": ["openpyxl", "xlrd"],
     "install": "pip install openpyxl xlrd"},
]


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False  # broken optional install must not crash doctor


def optional_features() -> list[dict[str, Any]]:
    """Availability + exact install command per optional feature."""
    out = []
    for feature in _FEATURES:
        modules = {name: _module_available(name)
                   for name in feature["modules"]}
        binaries = {name: shutil.which(name) is not None
                    for name in feature.get("binaries", [])}
        out.append({
            **feature,
            "module_status": modules,
            "binary_status": binaries,
            "available": all(modules.values())
            and all(binaries.values()),
        })
    return out


def format_features(features: list[dict[str, Any]] | None = None) -> str:
    lines = ["ঐচ্ছিক সুবিধা / Optional features "
             "(সব একসাথে: pip install -r requirements-optional.txt)"]
    for feature in features or optional_features():
        mark = "OK     " if feature["available"] else "MISSING"
        lines.append(f"  [{mark}] {feature['label']}")
        if not feature["available"]:
            missing = [name for name, ok
                       in feature["module_status"].items() if not ok]
            if missing:
                lines.append(f"           install: {feature['install']}")
            for name, ok in feature["binary_status"].items():
                if not ok:
                    lines.append(
                        f"           system tool missing: {name} "
                        "(install it from your OS package manager / "
                        "the Tesseract Windows installer)")
            if feature.get("extra"):
                lines.append(f"           note: {feature['extra']}")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Master-data editor (list / add / remove with validation)
# --------------------------------------------------------------------------

MASTER_KINDS = ("party", "customer", "supplier", "item", "ledger",
                "bank", "sales_ledger", "stock")


def master_file_for(kind: str,
                    master_dir: str | Path | None = None,
                    file: str | Path | None = None) -> Path:
    if file:
        return Path(file)
    if kind not in MASTER_KINDS:
        raise MaintenanceError(
            f"অজানা master ধরন '{kind}' / unknown master kind; "
            f"use one of: {', '.join(MASTER_KINDS)}")
    from .config import MASTER_FILES, default_master_data_dir

    folder = Path(master_dir) if master_dir \
        else default_master_data_dir()
    return folder / MASTER_FILES[kind]


def _validate_master_name(name: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(name or "")).strip()
    if not cleaned:
        raise MaintenanceError(
            "নাম খালি হতে পারবে না / name must not be empty")
    if len(cleaned) > 200:
        raise MaintenanceError(
            "নাম খুব লম্বা (সর্বোচ্চ ২০০ অক্ষর) / name too long "
            "(max 200 characters)")
    if any(ord(ch) < 32 for ch in cleaned) or "=" in cleaned:
        raise MaintenanceError(
            "নামে '=' বা নিয়ন্ত্রণ অক্ষর চলবে না / name must not "
            "contain '=' or control characters")
    if cleaned.startswith("#"):
        raise MaintenanceError(
            "নাম '#' দিয়ে শুরু হতে পারবে না (মন্তব্য হয়ে যাবে) / "
            "name must not start with '#' (it would read as a comment)")
    return cleaned


def _norm_name(name: str) -> str:
    return re.sub(r"\s+", " ", str(name).strip()).casefold()


def master_list(kind: str, master_dir: str | Path | None = None,
                file: str | Path | None = None) -> dict[str, Any]:
    from .masterdata import load_master_list

    target = master_file_for(kind, master_dir, file)
    names = load_master_list(target)
    return {"kind": kind, "path": str(target), "names": names,
            "total": len(names)}


def master_add(kind: str, names: Iterable[str],
               master_dir: str | Path | None = None,
               file: str | Path | None = None) -> dict[str, Any]:
    from .masterdata import append_master_names

    cleaned = [_validate_master_name(name) for name in names]
    if not cleaned:
        raise MaintenanceError(
            "যোগ করার মতো নাম দেওয়া হয়নি / no names given to add")
    target = master_file_for(kind, master_dir, file)
    result = append_master_names(target, cleaned)
    return {"kind": kind, **result}


def master_remove(kind: str, names: Iterable[str],
                  master_dir: str | Path | None = None,
                  file: str | Path | None = None) -> dict[str, Any]:
    from .masterdata import load_master_list, save_master_list

    cleaned = [_validate_master_name(name) for name in names]
    if not cleaned:
        raise MaintenanceError(
            "বাদ দেওয়ার মতো নাম দেওয়া হয়নি / no names given to remove")
    target = master_file_for(kind, master_dir, file)
    existing = load_master_list(target)
    wanted = {_norm_name(name) for name in cleaned}
    removed = [name for name in existing
               if _norm_name(name) in wanted]
    not_found = [name for name in cleaned
                 if _norm_name(name)
                 not in {_norm_name(n) for n in existing}]
    if not_found:
        raise MaintenanceError(
            "তালিকায় নেই, কিছুই বাদ দেওয়া হয়নি: "
            + ", ".join(not_found)
            + " / not in the list; nothing removed")
    kept = [name for name in existing
            if _norm_name(name) not in wanted]
    save_master_list(kept, target)
    return {"kind": kind, "path": str(target), "removed": removed,
            "total": len(kept)}


# --------------------------------------------------------------------------
# Dependency-light PDF report writer (hand-rolled, no reportlab)
# --------------------------------------------------------------------------

_BENGALI_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
# Known report labels: honest transliteration/translation for the
# built-in PDF font, which cannot shape Bengali script.
_BN_LABELS = {
    "সফল": "successful", "ব্যর্থ": "failed", "বাদ": "skipped",
    "মোট": "total", "রিপোর্ট": "report", "এন্ট্রি": "entry",
    "ভাউচার": "voucher", "ইনভয়েস": "invoice", "তারিখ": "date",
    "নাম": "name", "পরিমাণ": "amount", "মিলেছে": "matched",
    "ব্যাংক": "bank", "মিলকরণ": "reconciliation",
    "সম্পূর্ণ মিলেছে": "fully reconciled",
}
_BENGALI_RE = re.compile(r"[\u0980-\u09FF]+")


def sanitize_pdf_text(text: str) -> tuple[str, bool]:
    """(latin-1-safe text, had_bengali) for the built-in PDF font."""
    cleaned = str(text).translate(_BENGALI_DIGITS)
    had_bengali = bool(_BENGALI_RE.search(cleaned))
    for bengali, english in sorted(_BN_LABELS.items(),
                                   key=lambda item: -len(item[0])):
        cleaned = cleaned.replace(bengali, english)
    cleaned = _BENGALI_RE.sub("[Bengali text - see CSV/TXT report]",
                              cleaned)
    cleaned = cleaned.encode("latin-1", "replace").decode("latin-1")
    return cleaned, had_bengali


def _pdf_escape(text: str) -> str:
    return (text.replace("\\", "\\\\").replace("(", "\\(")
            .replace(")", "\\)"))


def write_pdf_report(path: str | Path, title: str,
                     lines: Iterable[str],
                     subtitle: str = "") -> dict[str, Any]:
    """Write a simple multi-page text PDF (Helvetica, A4).

    Returns {path, pages, bengali_fallback} — ``bengali_fallback`` is
    True when Bengali text had to be transliterated/placeholdered
    because the dependency-light writer embeds no Bengali font.
    """
    raw_lines = [str(line) for line in lines]
    safe_title, title_bn = sanitize_pdf_text(title)
    safe_subtitle, subtitle_bn = sanitize_pdf_text(subtitle)
    wrapped: list[str] = []
    had_bengali = title_bn or subtitle_bn
    for line in raw_lines:
        safe, line_bn = sanitize_pdf_text(line)
        had_bengali = had_bengali or line_bn
        if not safe:
            wrapped.append("")
            continue
        while len(safe) > 96:
            cut = safe.rfind(" ", 0, 96)
            cut = cut if cut > 40 else 96
            wrapped.append(safe[:cut])
            safe = "    " + safe[cut:].lstrip()
        wrapped.append(safe)
    if had_bengali:
        wrapped += ["",
                    "Note: Bengali text is shown with English labels /",
                    "placeholders in this PDF (no Bengali font is",
                    "embedded). The CSV/TXT report has the full text."]

    per_page = 46
    pages = [wrapped[i:i + per_page]
             for i in range(0, len(wrapped), per_page)] or [[]]

    objects: list[bytes] = []

    def add_object(body: bytes) -> int:
        objects.append(body)
        return len(objects)  # 1-based object number

    font_id = add_object(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
        b"/Encoding /WinAnsiEncoding >>")
    page_ids: list[int] = []
    content_ids: list[int] = []
    for page_no, page_lines in enumerate(pages, start=1):
        stream_lines = [
            "BT /F1 16 Tf 48 800 Td "
            f"({_pdf_escape(safe_title)}) Tj ET",
        ]
        if safe_subtitle:
            stream_lines.append(
                "BT /F1 10 Tf 48 782 Td "
                f"({_pdf_escape(safe_subtitle)}) Tj ET")
        y = 752
        for line in page_lines:
            stream_lines.append(
                f"BT /F1 10 Tf 48 {y} Td "
                f"({_pdf_escape(line)}) Tj ET")
            y -= 15
        stream_lines.append(
            f"BT /F1 8 Tf 48 36 Td (JARVIS v{__version__} - page "
            f"{page_no} of {len(pages)}) Tj ET")
        stream = "\n".join(stream_lines).encode("latin-1", "replace")
        content_ids.append(add_object(
            b"<< /Length " + str(len(stream)).encode() + b" >>\n"
            b"stream\n" + stream + b"\nendstream"))
    pages_id_placeholder = len(objects) + len(pages) + 1
    for content_id in content_ids:
        page_ids.append(add_object(
            b"<< /Type /Page /Parent "
            + str(pages_id_placeholder).encode()
            + b" 0 R /MediaBox [0 0 595 842] /Contents "
            + str(content_id).encode()
            + b" 0 R /Resources << /Font << /F1 "
            + str(font_id).encode() + b" 0 R >> >> >>"))
    pages_id = add_object(
        b"<< /Type /Pages /Kids ["
        + b" ".join(str(pid).encode() + b" 0 R" for pid in page_ids)
        + b"] /Count " + str(len(page_ids)).encode() + b" >>")
    assert pages_id == pages_id_placeholder
    catalog_id = add_object(
        b"<< /Type /Catalog /Pages " + str(pages_id).encode()
        + b" 0 R >>")

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root "
            f"{catalog_id} 0 R >>\nstartxref\n{xref_at}\n%%EOF\n"
            ).encode()

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(bytes(out))
    return {"path": str(target), "pages": len(pages),
            "bengali_fallback": had_bengali}


def entry_report_pdf(report_csv: str | Path,
                     output: str | Path,
                     title: str = "JARVIS entry report") -> dict[str, Any]:
    """PDF summary from an entry report CSV (index/hash/status/...)."""
    source = Path(report_csv)
    if not source.is_file():
        raise MaintenanceError(
            f"রিপোর্ট ফাইল পাওয়া যাচ্ছে না / report not found: {source}")
    with open(source, newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    counts: dict[str, int] = {}
    for row in rows:
        status = str(row.get("status", "") or "unknown")
        counts[status] = counts.get(status, 0) + 1
    lines = [
        f"Source report: {source.name}",
        f"Total records: {len(rows)}",
        " | ".join(f"{status}: {count}"
                   for status, count in sorted(counts.items())),
        "",
    ]
    for row in rows:
        record = str(row.get("record_json", "") or "")
        try:
            parsed = json.loads(record) if record else {}
        except ValueError:
            parsed = {}
        label = " / ".join(str(parsed.get(key, ""))
                            for key in ("voucher_no", "invoice_no",
                                        "date", "party", "customer",
                                        "supplier", "expected_total")
                            if parsed.get(key))
        lines.append(
            f"#{row.get('index', '')} [{row.get('status', '')}] "
            f"{label} {row.get('message', '')}".strip())
    return write_pdf_report(
        output, title, lines,
        subtitle=f"Generated {datetime.now():%Y-%m-%d %H:%M} - "
                 f"JARVIS v{__version__}")
