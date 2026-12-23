"""Simple computer-agent commands with safety guards.

Cross-platform (Windows-first, graceful on Linux/macOS). Optional
dependencies (pyperclip, pycaw, wmi, send2trash, psutil, pyautogui) are
used when installed; otherwise OS tools are tried and a clear
Bengali+English error explains what to install. Risky operations
(close_app, rename_file, delete_to_trash, safe_shell) require
``confirmed=True`` and never run without it.
"""
from __future__ import annotations

import csv
import importlib.util
import io
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote_plus, urlparse

# Destructive command patterns that JARVIS will never run, even with --yes.
_DENYLIST = [
    r"\brm\s+(-[a-z]*r[a-z]*f|-[a-z]*f[a-z]*r)\b",
    r"\brmdir\s+/s\b",
    r"\bdel\s+/[sq]\b",
    r"\bformat\s+[a-z]:",
    r"\bmkfs\b",
    r"\bdd\s+.*of=/dev/",
    r"\bshutdown\b",
    r"\breboot\b",
    r"remove-item\b.*-recurse",
    r":\(\)\s*\{",
    r">\s*/dev/sd",
]

# Processes JARVIS refuses to close even with confirmation.
_PROTECTED_PROCESSES = {
    "system", "system idle process", "registry", "smss", "csrss",
    "wininit", "winlogon", "services", "lsass", "svchost", "dwm",
    "init", "systemd", "kernel_task", "launchd", "loginwindow",
}


class ComputerError(Exception):
    pass


def _platform() -> str:
    """Seam for tests: current platform string (e.g. 'win32', 'linux')."""
    return sys.platform


def _is_windows() -> bool:
    return _platform().startswith("win")


def _is_mac() -> bool:
    return _platform() == "darwin"


def _require_confirmed(action: str, confirmed: bool) -> None:
    if not confirmed:
        raise ComputerError(
            f"নিশ্চিতকরণ ছাড়া {action} করা যাবে না — কিছুই করা হয়নি। "
            f"(Confirmation required: pass confirmed=True / --yes to {action}.)"
        )


def _run(args: list[str], input_text: str | None = None,
         timeout: int = 30) -> subprocess.CompletedProcess:
    """Run a command without a shell; ComputerError if the tool is absent."""
    try:
        return subprocess.run(
            args, input=input_text, capture_output=True, text=True,
            timeout=timeout)
    except FileNotFoundError as exc:
        raise ComputerError(
            f"প্রয়োজনীয় টুল পাওয়া যায়নি: {args[0]} "
            f"(required tool not found: {args[0]})") from exc
    except subprocess.TimeoutExpired as exc:
        raise ComputerError(
            f"কমান্ড সময়মতো শেষ হয়নি: {' '.join(args)} "
            f"(command timed out: {' '.join(args)})") from exc


def _optional_module(name: str):
    """Import an optional dependency, or return None when unavailable."""
    if importlib.util.find_spec(name) is None:
        return None
    try:
        return __import__(name)
    except Exception:
        return None


# --------------------------------------------------------------------------
# Open / launch
# --------------------------------------------------------------------------

def open_target(target: str) -> str:
    """Open a URL in the browser or launch an application/file."""
    if re.match(r"^https?://", target):
        webbrowser.open(target)
        return f"Opened URL: {target}"
    path = Path(target).expanduser()
    if path.exists():
        if sys.platform.startswith("win"):
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return f"Opened: {path}"
    # Treat as an application name, e.g. "notepad", "code", "calculator"
    try:
        subprocess.Popen(shlex.split(target))
    except (FileNotFoundError, OSError) as exc:
        raise ComputerError(f"Could not open '{target}': {exc}") from exc
    return f"Launched: {target}"


def open_url(url: str) -> str:
    """Open a web URL in the default browser (adds https:// if missing)."""
    candidate = url.strip()
    if not candidate:
        raise ComputerError("খালি URL খোলা যাবে না। (Empty URL.)")
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", candidate):
        candidate = "https://" + candidate
    parsed = urlparse(candidate)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ComputerError(
            f"সঠিক URL নয়: {url!r} (not a valid http/https URL)")
    if not webbrowser.open(candidate):
        raise ComputerError(
            f"ব্রাউজারে খোলা যায়নি: {candidate} "
            "(could not open a browser for this URL)")
    return f"Opened URL: {candidate}"


_SEARCH_ENGINES = {
    "google": "https://www.google.com/search?q={q}",
    "bing": "https://www.bing.com/search?q={q}",
    "duckduckgo": "https://duckduckgo.com/?q={q}",
}


def search_web(query: str, engine: str = "google") -> str:
    """Open a web search for *query* in the default browser."""
    text = query.strip()
    if not text:
        raise ComputerError("খালি সার্চ করা যাবে না। (Empty search query.)")
    template = _SEARCH_ENGINES.get(engine.strip().lower())
    if template is None:
        raise ComputerError(
            f"অজানা সার্চ ইঞ্জিন: {engine!r} "
            f"(unknown engine; use one of {sorted(_SEARCH_ENGINES)})")
    url = template.format(q=quote_plus(text))
    open_url(url)
    return f"Searched ({engine.strip().lower()}): {text} -> {url}"


def close_app(name: str, confirmed: bool = False) -> str:
    """Close an application by process/app name. Requires confirmation.

    Windows: ``taskkill /IM <name>.exe`` (graceful close request, no /F).
    macOS: AppleScript quit, falling back to ``pkill -x``.
    Linux: ``pkill -x`` (exact process name).
    """
    _require_confirmed(f"'{name}' বন্ধ (close app)", confirmed)
    app = name.strip()
    if not app or re.search(r"[\\/:*?\"<>|;&`$]", app):
        raise ComputerError(
            f"সঠিক অ্যাপের নাম নয়: {name!r} (not a valid application name)")
    base = app[:-4] if app.lower().endswith(".exe") else app
    if base.lower() in _PROTECTED_PROCESSES:
        raise ComputerError(
            f"সিস্টেম প্রসেস '{base}' বন্ধ করা যাবে না। "
            f"(Refusing to close protected system process '{base}'.)")
    if _is_windows():
        result = _run(["taskkill", "/IM", base + ".exe"])
        if result.returncode != 0:
            raise ComputerError(
                f"'{base}' বন্ধ করা যায়নি — হয়তো চলছে না। "
                f"(Could not close '{base}'; it may not be running. "
                f"{(result.stderr or result.stdout).strip()})")
        return f"Closed app: {base}"
    if _is_mac():
        script = f'tell application "{base}" to quit'
        result = _run(["osascript", "-e", script])
        if result.returncode == 0:
            return f"Closed app: {base}"
        # Fall through to pkill for non-scriptable apps.
    result = _run(["pkill", "-x", base])
    if result.returncode != 0:
        raise ComputerError(
            f"'{base}' বন্ধ করা যায়নি — হয়তো চলছে না। "
            f"(Could not close '{base}'; it may not be running.)")
    return f"Closed app: {base}"


# --------------------------------------------------------------------------
# Clipboard
# --------------------------------------------------------------------------

def _clipboard_error() -> ComputerError:
    return ComputerError(
        "ক্লিপবোর্ড ব্যবহার করা যাচ্ছে না। সহজ সমাধান: pip install pyperclip "
        "(Linux-এ বিকল্প: sudo apt install xclip)। "
        "(Clipboard unavailable: install pyperclip, or xclip/xsel/"
        "wl-clipboard on Linux.)")


def get_clipboard() -> str:
    """Return the current clipboard text."""
    pyperclip = _optional_module("pyperclip")
    if pyperclip is not None:
        try:
            return str(pyperclip.paste())
        except Exception:
            pass  # fall through to OS tools
    if _is_windows():
        result = _run(["powershell", "-NoProfile", "-Command",
                       "Get-Clipboard"])
        if result.returncode == 0:
            return result.stdout.rstrip("\r\n")
        raise _clipboard_error()
    if _is_mac():
        result = _run(["pbpaste"])
        if result.returncode == 0:
            return result.stdout
        raise _clipboard_error()
    for args in (["xclip", "-selection", "clipboard", "-o"],
                 ["xsel", "--clipboard", "--output"],
                 ["wl-paste"]):
        if shutil.which(args[0]):
            result = _run(args)
            if result.returncode == 0:
                return result.stdout
    raise _clipboard_error()


def set_clipboard(text: str) -> str:
    """Copy *text* to the clipboard."""
    pyperclip = _optional_module("pyperclip")
    if pyperclip is not None:
        try:
            pyperclip.copy(text)
            return f"Copied to clipboard ({len(text)} chars)"
        except Exception:
            pass
    if _is_windows():
        candidates = [["clip"]]
    elif _is_mac():
        candidates = [["pbcopy"]]
    else:
        candidates = [["xclip", "-selection", "clipboard"],
                      ["xsel", "--clipboard", "--input"],
                      ["wl-copy"]]
    for args in candidates:
        if _is_windows() or shutil.which(args[0]):
            result = _run(args, input_text=text)
            if result.returncode == 0:
                return f"Copied to clipboard ({len(text)} chars)"
    raise _clipboard_error()


# --------------------------------------------------------------------------
# Volume / brightness
# --------------------------------------------------------------------------

def _check_level(level: int, what: str) -> int:
    try:
        value = int(level)
    except (TypeError, ValueError) as exc:
        raise ComputerError(
            f"{what} ০–১০০ এর মধ্যে সংখ্যা হতে হবে: {level!r} "
            f"({what} must be a number 0-100)") from exc
    if not 0 <= value <= 100:
        raise ComputerError(
            f"{what} ০–১০০ এর মধ্যে হতে হবে: {value} "
            f"({what} must be between 0 and 100, got {value})")
    return value


def _windows_volume():
    """pycaw endpoint-volume interface, or None when unavailable."""
    try:
        from ctypes import POINTER, cast

        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

        speakers = AudioUtilities.GetSpeakers()
        interface = speakers.Activate(
            IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return cast(interface, POINTER(IAudioEndpointVolume))
    except Exception:
        return None


def _volume_error() -> ComputerError:
    return ComputerError(
        "ভলিউম নিয়ন্ত্রণ করা যাচ্ছে না। Windows-এ: pip install pycaw; "
        "Linux-এ PulseAudio (pactl) বা ALSA (amixer) দরকার। "
        "(Volume control unavailable: pip install pycaw on Windows; "
        "pactl/amixer on Linux.)")


def _parse_pactl_volume(output: str) -> int | None:
    match = re.search(r"(\d+)%", output)
    return int(match.group(1)) if match else None


def _parse_amixer(output: str) -> tuple[int | None, bool | None]:
    level_match = re.search(r"\[(\d+)%\]", output)
    level = int(level_match.group(1)) if level_match else None
    muted = None
    if "[off]" in output:
        muted = True
    elif "[on]" in output:
        muted = False
    return level, muted


def get_volume() -> dict[str, Any]:
    """Return {'level': 0-100|None, 'muted': bool|None, 'backend': str}."""
    if _is_windows():
        volume = _windows_volume()
        if volume is None:
            raise _volume_error()
        return {"level": round(volume.GetMasterVolumeLevelScalar() * 100),
                "muted": bool(volume.GetMute()), "backend": "pycaw"}
    if _is_mac():
        level = _run(["osascript", "-e",
                      "output volume of (get volume settings)"])
        muted = _run(["osascript", "-e",
                      "output muted of (get volume settings)"])
        if level.returncode != 0:
            raise _volume_error()
        try:
            level_value: int | None = int(level.stdout.strip())
        except ValueError:
            level_value = None
        return {"level": level_value,
                "muted": muted.stdout.strip().lower() == "true",
                "backend": "osascript"}
    if shutil.which("pactl"):
        level = _run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])
        muted = _run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"])
        if level.returncode == 0:
            return {"level": _parse_pactl_volume(level.stdout),
                    "muted": "yes" in muted.stdout.lower(),
                    "backend": "pactl"}
    if shutil.which("amixer"):
        result = _run(["amixer", "get", "Master"])
        if result.returncode == 0:
            level_value, muted_value = _parse_amixer(result.stdout)
            return {"level": level_value, "muted": muted_value,
                    "backend": "amixer"}
    raise _volume_error()


def set_volume(level: int) -> str:
    """Set the system volume to *level* percent (0-100)."""
    value = _check_level(level, "ভলিউম (volume)")
    if _is_windows():
        volume = _windows_volume()
        if volume is None:
            raise _volume_error()
        volume.SetMasterVolumeLevelScalar(value / 100.0, None)
        return f"Volume set to {value}%"
    if _is_mac():
        result = _run(["osascript", "-e",
                       f"set volume output volume {value}"])
        if result.returncode == 0:
            return f"Volume set to {value}%"
        raise _volume_error()
    if shutil.which("pactl"):
        result = _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@",
                       f"{value}%"])
        if result.returncode == 0:
            return f"Volume set to {value}%"
    if shutil.which("amixer"):
        result = _run(["amixer", "set", "Master", f"{value}%"])
        if result.returncode == 0:
            return f"Volume set to {value}%"
    raise _volume_error()


def set_mute(muted: bool = True) -> str:
    """Mute (default) or unmute the system output."""
    if _is_windows():
        volume = _windows_volume()
        if volume is None:
            raise _volume_error()
        volume.SetMute(1 if muted else 0, None)
        return "Muted" if muted else "Unmuted"
    if _is_mac():
        state = "true" if muted else "false"
        result = _run(["osascript", "-e",
                       f"set volume with output muted {state}"])
        if result.returncode == 0:
            return "Muted" if muted else "Unmuted"
        raise _volume_error()
    if shutil.which("pactl"):
        result = _run(["pactl", "set-sink-mute", "@DEFAULT_SINK@",
                       "1" if muted else "0"])
        if result.returncode == 0:
            return "Muted" if muted else "Unmuted"
    if shutil.which("amixer"):
        result = _run(["amixer", "set", "Master",
                       "mute" if muted else "unmute"])
        if result.returncode == 0:
            return "Muted" if muted else "Unmuted"
    raise _volume_error()


def toggle_mute() -> str:
    """Toggle mute based on the current state."""
    return set_mute(not bool(get_volume().get("muted")))


def _brightness_error() -> ComputerError:
    return ComputerError(
        "উজ্জ্বলতা (brightness) নিয়ন্ত্রণ করা যাচ্ছে না। Windows-এ: "
        "pip install WMI (ল্যাপটপের নিজস্ব ডিসপ্লে দরকার); Linux-এ: "
        "brightnessctl ইনস্টল করুন। "
        "(Brightness unavailable: pip install WMI on Windows; "
        "install brightnessctl on Linux.)")


def _windows_brightness():
    """WMI connection for monitor brightness, or None."""
    wmi = _optional_module("wmi")
    if wmi is None:
        return None
    try:
        return wmi.WMI(namespace="wmi")
    except Exception:
        return None


def get_brightness() -> dict[str, Any]:
    """Return {'level': 0-100|None, 'backend': str}."""
    if _is_windows():
        conn = _windows_brightness()
        if conn is not None:
            try:
                monitors = conn.WmiMonitorBrightness()
                if monitors:
                    return {"level": int(monitors[0].CurrentBrightness),
                            "backend": "wmi"}
            except Exception:
                pass
        raise _brightness_error()
    if not _is_mac() and shutil.which("brightnessctl"):
        result = _run(["brightnessctl", "-m"])
        if result.returncode == 0:
            # CSV: device,class,current,percent,max
            parts = result.stdout.strip().split(",")
            percent = next((p for p in parts if p.endswith("%")), "")
            if percent[:-1].isdigit():
                return {"level": int(percent[:-1]),
                        "backend": "brightnessctl"}
    raise _brightness_error()


def set_brightness(level: int) -> str:
    """Set display brightness to *level* percent (0-100), where the OS
    allows it (Windows WMI on laptops, brightnessctl on Linux)."""
    value = _check_level(level, "উজ্জ্বলতা (brightness)")
    if _is_windows():
        conn = _windows_brightness()
        if conn is not None:
            try:
                methods = conn.WmiMonitorBrightnessMethods()
                if methods:
                    methods[0].WmiSetBrightness(value, 0)
                    return f"Brightness set to {value}%"
            except Exception:
                pass
        raise _brightness_error()
    if not _is_mac() and shutil.which("brightnessctl"):
        result = _run(["brightnessctl", "set", f"{value}%"])
        if result.returncode == 0:
            return f"Brightness set to {value}%"
    raise _brightness_error()


# --------------------------------------------------------------------------
# Screenshot / files / processes
# --------------------------------------------------------------------------

def screenshot(path: str | Path = "screenshot.png") -> Path:
    """Capture the screen to a PNG (pyautogui/Pillow via jarvis.vision)."""
    from .vision import VisionError, capture_screenshot

    try:
        return capture_screenshot(path)
    except VisionError as exc:
        raise ComputerError(
            f"স্ক্রিনশট নেওয়া যায়নি। (Screenshot failed: {exc})") from exc


def rename_file(source: str | Path, new_name: str,
                confirmed: bool = False, store: Any = None) -> dict[str, Any]:
    """Rename/move a file or folder. Requires confirmation, never
    overwrites, and returns an undo record (also audit-logged when a
    Store is supplied). *new_name* may be a plain name (same folder) or
    a full destination path."""
    _require_confirmed("ফাইল rename (rename file)", confirmed)
    src = Path(source).expanduser()
    if not src.exists():
        raise ComputerError(
            f"ফাইল পাওয়া যায়নি: {src} (file not found: {src})")
    name = str(new_name).strip()
    if not name:
        raise ComputerError("নতুন নাম খালি হতে পারবে না। (Empty new name.)")
    dest = (Path(name).expanduser()
            if os.sep in name or (os.altsep and os.altsep in name)
            else src.parent / name)
    if dest.resolve() == src.resolve():
        raise ComputerError(
            "নতুন নাম আগের নামের মতোই। (New name is the same as the old.)")
    if dest.exists():
        raise ComputerError(
            f"ওই নামে ইতিমধ্যে ফাইল আছে, overwrite করা হয়নি: {dest} "
            f"(destination already exists, not overwritten: {dest})")
    dest.parent.mkdir(parents=True, exist_ok=True)
    src.rename(dest)
    record: dict[str, Any] = {
        "source": str(src), "destination": str(dest),
        "undo": {"rename_back": {"from": str(dest), "to": str(src)}},
    }
    if store is not None:
        store.audit("file_rename", f"{src} -> {dest}", undo=record["undo"])
    return record


def undo_rename(record: dict[str, Any]) -> dict[str, str]:
    """Undo a rename_file() record. Never overwrites."""
    undo = (record.get("undo") or {}).get("rename_back") or {}
    current = Path(undo.get("from") or record.get("destination", ""))
    original = Path(undo.get("to") or record.get("source", ""))
    if not current.exists():
        raise ComputerError(
            f"ফেরত আনার ফাইল পাওয়া যায়নি: {current} "
            f"(renamed file not found: {current})")
    if original.exists():
        raise ComputerError(
            f"আগের জায়গায় ফাইল আছে, overwrite করা হয়নি: {original} "
            f"(original location occupied, not overwritten: {original})")
    original.parent.mkdir(parents=True, exist_ok=True)
    current.rename(original)
    return {"source": str(current), "destination": str(original)}


def _send2trash_fn() -> Callable[[str], None] | None:
    module = _optional_module("send2trash")
    return getattr(module, "send2trash", None) if module else None


def delete_to_trash(path: str | Path, confirmed: bool = False,
                    store: Any = None) -> str:
    """Move a file/folder to the Recycle Bin / Trash. Requires
    confirmation. Without the send2trash package JARVIS refuses rather
    than deleting permanently."""
    _require_confirmed("ফাইল মুছা (delete to trash)", confirmed)
    target = Path(path).expanduser()
    if not target.exists():
        raise ComputerError(
            f"ফাইল পাওয়া যায়নি: {target} (file not found: {target})")
    send2trash = _send2trash_fn()
    if send2trash is None:
        raise ComputerError(
            "স্থায়ীভাবে মুছা হবে না বলে কিছুই মুছা হয়নি। Recycle Bin/"
            "Trash-এ পাঠাতে ইনস্টল করুন: pip install Send2Trash "
            "(Refusing permanent delete; install Send2Trash to move "
            "files to the Recycle Bin/Trash.)")
    send2trash(str(target))
    if store is not None:
        store.audit("file_delete_trash", str(target))
    return f"Moved to trash: {target}"


def _parse_tasklist_csv(output: str) -> list[dict[str, Any]]:
    rows = []
    for row in csv.reader(io.StringIO(output)):
        if len(row) >= 2 and row[1].strip().isdigit():
            rows.append({"pid": int(row[1]), "name": row[0],
                         "cpu_percent": None, "memory_percent": None})
    return rows


def _parse_ps_output(output: str) -> list[dict[str, Any]]:
    rows = []
    for line in output.splitlines():
        parts = line.split(None, 3)
        if len(parts) == 4 and parts[0].isdigit():
            try:
                cpu, mem = float(parts[1]), float(parts[2])
            except ValueError:
                cpu = mem = None
            rows.append({"pid": int(parts[0]), "name": parts[3].strip(),
                         "cpu_percent": cpu, "memory_percent": mem})
    return rows


def list_processes(limit: int = 50) -> list[dict[str, Any]]:
    """Running processes: [{'pid', 'name', 'cpu_percent',
    'memory_percent'}], busiest first where the OS reports it."""
    psutil = _optional_module("psutil")
    if psutil is not None:
        rows = []
        for proc in psutil.process_iter(
                ["pid", "name", "cpu_percent", "memory_percent"]):
            try:
                info = proc.info
            except Exception:
                continue
            rows.append({"pid": info.get("pid"), "name": info.get("name"),
                         "cpu_percent": info.get("cpu_percent"),
                         "memory_percent": info.get("memory_percent")})
        rows.sort(key=lambda r: r["cpu_percent"] or 0, reverse=True)
        return rows[:limit]
    if _is_windows():
        result = _run(["tasklist", "/FO", "CSV", "/NH"])
        if result.returncode != 0:
            raise ComputerError(
                "প্রসেস তালিকা পাওয়া যায়নি। (Could not list processes.)")
        return _parse_tasklist_csv(result.stdout)[:limit]
    result = _run(["ps", "-eo", "pid=,pcpu=,pmem=,comm="])
    if result.returncode != 0:
        raise ComputerError(
            "প্রসেস তালিকা পাওয়া যায়নি। (Could not list processes.)")
    rows = _parse_ps_output(result.stdout)
    rows.sort(key=lambda r: r["cpu_percent"] or 0, reverse=True)
    return rows[:limit]


def computer_status() -> dict[str, Any]:
    """Which computer-agent backends are available on this machine."""
    return {
        "platform": _platform(),
        "pyperclip": importlib.util.find_spec("pyperclip") is not None,
        "pycaw": importlib.util.find_spec("pycaw") is not None,
        "wmi": importlib.util.find_spec("wmi") is not None,
        "send2trash": importlib.util.find_spec("send2trash") is not None,
        "psutil": importlib.util.find_spec("psutil") is not None,
        "pyautogui": importlib.util.find_spec("pyautogui") is not None,
        "pactl": shutil.which("pactl") is not None,
        "amixer": shutil.which("amixer") is not None,
        "brightnessctl": shutil.which("brightnessctl") is not None,
        "xclip": shutil.which("xclip") is not None,
    }


# --------------------------------------------------------------------------
# Existing helpers (unchanged behaviour)
# --------------------------------------------------------------------------

def list_folder(path: str = ".") -> list[dict[str, str]]:
    folder = Path(path).expanduser()
    if not folder.is_dir():
        raise ComputerError(f"Not a folder: {folder}")
    entries = []
    for item in sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        entries.append({
            "name": item.name,
            "type": "folder" if item.is_dir() else "file",
            "size": "" if item.is_dir() else str(item.stat().st_size),
        })
    return entries


def system_info() -> dict[str, str]:
    return {
        "os": f"{platform.system()} {platform.release()}",
        "machine": platform.machine(),
        "python": platform.python_version(),
        "user": os.getenv("USERNAME") or os.getenv("USER") or "",
        "home": str(Path.home()),
        "cwd": str(Path.cwd()),
    }


def safe_shell(command: str, confirmed: bool = False) -> str:
    """Run a shell command only with explicit confirmation + denylist check."""
    if not confirmed:
        raise ComputerError(
            "নিশ্চিতকরণ ছাড়া shell কমান্ড চলবে না। "
            "Shell commands need explicit confirmation (--yes). "
            f"Command was NOT run: {command}"
        )
    lowered = command.lower()
    for pattern in _DENYLIST:
        if re.search(pattern, lowered):
            raise ComputerError(
                f"Blocked by safety denylist, command NOT run: {command}"
            )
    completed = subprocess.run(
        command, shell=True, capture_output=True, text=True, timeout=120
    )
    output = (completed.stdout or "") + (completed.stderr or "")
    return output.strip() or f"(exit code {completed.returncode}, no output)"
