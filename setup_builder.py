"""JARVIS fallback installer (self-extracting setup), Bengali wizard.

দুটি ভূমিকা:

1. **বিল্ডার** (বিল্ড মেশিনে): ``python setup_builder.py build``
   PyInstaller onefile দিয়ে ``installer/JARVIS-Setup.exe`` বানায়,
   ভেতরে payload হিসেবে থাকে ``dist/JARVIS.exe``, ``MANUAL-BN.md``,
   ``.env.example`` ও ``avatar.ico``। Inno Setup (ISCC.exe) না
   থাকলে এটাই ব্যবহার হয়; থাকলে JARVIS-Setup.iss-ই প্রধান পথ।

2. **ইনস্টলার** (ব্যবহারকারীর PC-তে, frozen exe হিসেবে): tkinter
   উইজার্ড — স্বাগতম/তথ্য → ইনস্টল ফোল্ডার → API key (লুকানো
   ইনপুট, ঐচ্ছিক) → অগ্রগতি → শেষে JARVIS/সেটআপ চালু।
   Silent মোড: ``JARVIS-Setup.exe /VERYSILENT [/DIR=path]``
   (Wine smoke test-এর জন্য; Inno-র ফ্ল্যাগের সঙ্গে মিলিয়ে)।

নিরাপত্তা: কোনো API key এই ফাইলে বা payload-এ থাকে না। key শুধু
ব্যবহারকারী টাইপ করলে তাঁর নিজের ``.env``-তে লেখা হয়, কখনো
লগ/প্রিন্ট হয় না। আগে থেকে ``.env`` থাকলে তা মুছে ফেলা হয় না;
শুধু ব্যবহারকারীর স্পষ্টভাবে টাইপ করা নতুন key-টিই আপডেট হয়।
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Iterable, Mapping, Optional

APP_NAME = "JARVIS"
APP_VERSION = "1.2.0"  # jarvis/__init__.py __version__-এর সঙ্গে মিলিয়ে
EXE_NAME = "JARVIS.exe"
SETUP_NAME = "JARVIS-Setup"

# payload ফাইল: (payload-এর ভেতরের নাম, ইনস্টল ফোল্ডারে নাম)
PAYLOAD_FILES = (
    ("JARVIS.exe", "JARVIS.exe"),
    ("MANUAL-BN.md", "MANUAL-BN.md"),
    ("README.md", "README.md"),
    (".env.example", ".env.example"),
    ("avatar.ico", "avatar.ico"),
    ("info-before-bn.txt", "INSTALL-BN.txt"),
    ("info-after-bn.txt", "FIRST-RUN-BN.txt"),
)
REQUIRED_PAYLOAD = ("JARVIS.exe", "MANUAL-BN.md", ".env.example")

WELCOME_BN = (
    "JARVIS ইনস্টল উইজার্ডে স্বাগতম\n\n"
    "JARVIS আপনার Windows কম্পিউটারের ব্যক্তিগত সহকারী — বাংলা/"
    "ইংরেজিতে কথা বলে, Excel/PDF পড়ে এবং আপনার অনুমোদনে Troyee "
    "Accounting Software-এ Purchase/Sales এন্ট্রিতে সাহায্য করে।\n\n"
    "প্রয়োজন: Windows 10/11 (64-bit), 500 MB খালি জায়গা, AI উত্তরের "
    "জন্য ইন্টারনেট ও Gemini/OpenRouter-এর যেকোনো একটি API key "
    "(পরের ধাপে বসাতে পারবেন, এখন না বসালেও চলবে)।\n\n"
    "নিরাপত্তা: API key শুধু আপনার কম্পিউটারের .env ফাইলে থাকে। "
    "আগে থেকে .env থাকলে তা কখনো মুছে ফেলা হবে না। Troyee এন্ট্রির "
    "আগে JARVIS সবসময় আপনার অনুমোদন চাইবে। Administrator অনুমতি "
    "লাগবে না — ইনস্টল হবে আপনার নিজের অ্যাকাউন্টের ফোল্ডারে।"
)


class SetupError(RuntimeError):
    """ইনস্টল/বিল্ড ব্যর্থ হলে বাংলায় বোঝার মতো বার্তা।"""


# ---------------------------------------------------------------- payload

def payload_dir() -> Path:
    """Embedded payload-এর ফোল্ডার (frozen) বা প্রজেক্ট রুট (dev)।"""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass) / "payload"
    return Path(__file__).resolve().parent


def collect_payload_sources(root: Optional[Path] = None) -> dict[str, Path]:
    """বিল্ডের সময় payload ফাইলগুলোর আসল পথ খুঁজে বের করে।

    frozen ইনস্টলারে payload এক ফোল্ডারেই থাকে; dev/বিল্ড মোডে
    ফাইলগুলো প্রজেক্টের বিভিন্ন জায়গায় থাকে।
    """
    root = Path(root) if root else payload_dir()
    flat = {name: root / name for name, _ in PAYLOAD_FILES}
    if all(flat[n].is_file() for n in REQUIRED_PAYLOAD):
        return {n: p for n, p in flat.items() if p.is_file()}
    dev = {
        "JARVIS.exe": root / "dist" / "JARVIS.exe",
        "MANUAL-BN.md": root / "MANUAL-BN.md",
        "README.md": root / "README.md",
        ".env.example": root / ".env.example",
        "avatar.ico": root / "jarvis" / "assets" / "avatar" / "avatar.ico",
        "info-before-bn.txt": root / "installer" / "info-before-bn.txt",
        "info-after-bn.txt": root / "installer" / "info-after-bn.txt",
    }
    return {n: p for n, p in dev.items() if p.is_file()}


def default_install_dir(env: Optional[Mapping[str, str]] = None) -> Path:
    """Per-user ডিফল্ট: %LOCALAPPDATA%\\Programs\\JARVIS (admin লাগে না)।"""
    env = os.environ if env is None else env
    local = env.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "Programs" / APP_NAME
    return Path.home() / "AppData" / "Local" / "Programs" / APP_NAME


# ------------------------------------------------------------------- .env

def ensure_env(dest: Path, example_text: str) -> bool:
    """``dest/.env`` না থাকলে example থেকে তৈরি করে; থাকলে ছোঁয় না।

    Returns True যদি নতুন তৈরি হলো।
    """
    env_path = Path(dest) / ".env"
    if env_path.exists():
        return False
    env_path.parent.mkdir(parents=True, exist_ok=True)
    # 'x' মোড: race হলেও পুরনো ফাইল overwrite হবে না।
    with open(env_path, "x", encoding="utf-8") as fh:
        fh.write(example_text)
    return True


def write_env_keys(dest: Path, keys: Mapping[str, str]) -> Path:
    """ব্যবহারকারীর টাইপ করা key ``dest/.env``-তে বসায়।

    খালি মান উপেক্ষা করা হয় (আগের key থাকে); অন্য সব লাইন হুবহু
    থাকে। key কখনো লগ/রিটার্ন হয় না — শুধু ফাইলের পথ ফেরত আসে।
    """
    dest = Path(dest)
    env_path = dest / ".env"
    updates = {k: v.strip() for k, v in keys.items() if v and v.strip()}
    if not updates:
        return env_path
    lines: list[str] = []
    if env_path.is_file():
        lines = env_path.read_text(encoding="utf-8").splitlines()
    seen: set[str] = set()
    out: list[str] = []
    for line in lines:
        m = re.match(r"^\s*([A-Z][A-Z0-9_]*)\s*=", line)
        if m and m.group(1) in updates:
            out.append(f"{m.group(1)}={updates[m.group(1)]}")
            seen.add(m.group(1))
        else:
            out.append(line)
    for name, value in updates.items():
        if name not in seen:
            out.append(f"{name}={value}")
    dest.mkdir(parents=True, exist_ok=True)
    tmp = env_path.with_suffix(".env.tmp")
    tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
    os.replace(tmp, env_path)
    return env_path


# ---------------------------------------------------------------- install

def install_payload(
    sources: Mapping[str, Path],
    dest: Path,
    *,
    keys: Optional[Mapping[str, str]] = None,
    progress: Optional[Callable[[int, int, str], None]] = None,
) -> dict:
    """Payload ফাইলগুলো ``dest``-এ কপি করে, .env নিশ্চিত করে।

    আগে থেকে থাকা ``.env`` কখনো overwrite হয় না। ``keys``-এ
    ব্যবহারকারীর টাইপ করা key থাকলে শুধু সেগুলোই আপডেট হয়।
    """
    dest = Path(dest)
    missing = [n for n in REQUIRED_PAYLOAD
               if n not in sources or not Path(sources[n]).is_file()]
    if missing:
        raise SetupError(
            "ইনস্টলার প্যাকেজে প্রয়োজনীয় ফাইল নেই: "
            + ", ".join(missing)
            + "। ইনস্টলারটি আবার ডাউনলোড/বিল্ড করুন।")
    exe_src = Path(sources["JARVIS.exe"]).resolve()
    if dest.exists() and exe_src.parent == dest.resolve():
        raise SetupError("ইনস্টল ফোল্ডার আর সোর্স ফোল্ডার এক হতে পারবে না।")
    dest.mkdir(parents=True, exist_ok=True)

    todo = [(src_name, dst_name) for src_name, dst_name in PAYLOAD_FILES
            if src_name in sources and Path(sources[src_name]).is_file()]
    installed: list[str] = []
    for i, (src_name, dst_name) in enumerate(todo, 1):
        src, dst = Path(sources[src_name]), dest / dst_name
        if src.resolve() != dst.resolve():
            tmp = dst.with_name(dst.name + ".tmp")
            shutil.copyfile(src, tmp)
            os.replace(tmp, dst)
        installed.append(dst_name)
        if progress:
            progress(i, len(todo), dst_name)

    example = (dest / ".env.example").read_text(encoding="utf-8")
    env_created = ensure_env(dest, example)
    if keys:
        write_env_keys(dest, keys)
    return {
        "dest": str(dest),
        "installed": installed,
        "env_created": env_created,
        "exe": str(dest / EXE_NAME),
    }


# --------------------------------------------------------------- shortcuts

def _ps_quote(value: str) -> str:
    """PowerShell single-quoted string-এর জন্য escape।"""
    return "'" + value.replace("'", "''") + "'"


def shortcut_powershell(target: Path, link: Path, icon: Path,
                        args: str = "") -> str:
    """WScript.Shell দিয়ে .lnk বানানোর PowerShell স্ক্রিপ্ট।"""
    lines = [
        "$s = (New-Object -ComObject WScript.Shell)."
        f"CreateShortcut({_ps_quote(str(link))})",
        f"$s.TargetPath = {_ps_quote(str(target))}",
        f"$s.WorkingDirectory = {_ps_quote(str(Path(target).parent))}",
        f"$s.IconLocation = {_ps_quote(str(icon))}",
    ]
    if args:
        lines.append(f"$s.Arguments = {_ps_quote(args)}")
    lines.append("$s.Save()")
    return "; ".join(lines)


def create_shortcut(target: Path, link: Path, icon: Path, args: str = "",
                    runner: Callable[..., object] = subprocess.run) -> bool:
    """শর্টকাট তৈরি: আগে win32com, না হলে PowerShell fallback।"""
    link = Path(link)
    link.parent.mkdir(parents=True, exist_ok=True)
    try:  # pywin32 থাকলে সরাসরি COM
        from win32com.client import Dispatch  # type: ignore

        shell = Dispatch("WScript.Shell")
        shortcut = shell.CreateShortcut(str(link))
        shortcut.TargetPath = str(target)
        shortcut.WorkingDirectory = str(Path(target).parent)
        shortcut.IconLocation = str(icon)
        if args:
            shortcut.Arguments = args
        shortcut.Save()
        return True
    except Exception:
        pass
    try:
        result = runner(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             shortcut_powershell(target, link, icon, args)],
            capture_output=True, text=True, timeout=60)
        return getattr(result, "returncode", 1) == 0
    except Exception:
        return False


def shortcut_locations(env: Optional[Mapping[str, str]] = None) -> dict[str, Path]:
    env = os.environ if env is None else env
    profile = Path(env.get("USERPROFILE") or Path.home())
    appdata = Path(env.get("APPDATA") or profile / "AppData" / "Roaming")
    return {
        "desktop": profile / "Desktop" / "JARVIS.lnk",
        "start_menu": (appdata / "Microsoft" / "Windows" / "Start Menu"
                       / "Programs" / "JARVIS" / "JARVIS.lnk"),
        "start_menu_setup": (appdata / "Microsoft" / "Windows" / "Start Menu"
                             / "Programs" / "JARVIS"
                             / "JARVIS প্রথমবারের সেটআপ (API key).lnk"),
    }


def create_shortcuts(dest: Path, *, desktop: bool = True,
                     start_menu: bool = True,
                     env: Optional[Mapping[str, str]] = None,
                     runner: Callable[..., object] = subprocess.run,
                     ) -> dict[str, bool]:
    dest = Path(dest)
    exe, icon = dest / EXE_NAME, dest / "avatar.ico"
    if not icon.is_file():
        icon = exe
    places = shortcut_locations(env)
    results: dict[str, bool] = {}
    if desktop:
        results["desktop"] = create_shortcut(
            exe, places["desktop"], icon, runner=runner)
    if start_menu:
        results["start_menu"] = create_shortcut(
            exe, places["start_menu"], icon, runner=runner)
        results["start_menu_setup"] = create_shortcut(
            exe, places["start_menu_setup"], icon, args="setup --gui",
            runner=runner)
    return results


# -------------------------------------------------------------- uninstaller

def write_uninstaller(dest: Path,
                      env: Optional[Mapping[str, str]] = None) -> Path:
    """uninstall.bat লেখে (শুধু JARVIS-এর ফাইল/শর্টকাট মোছে, .env নয়)
    এবং সম্ভব হলে HKCU-তে আনইনস্টল এন্ট্রি যোগ করে (per-user)।"""
    dest = Path(dest)
    places = shortcut_locations(env)
    known = [dst for _, dst in PAYLOAD_FILES]
    lines = ["@echo off", "chcp 65001 >nul",
             "echo JARVIS আনইনস্টল হচ্ছে... (.env ও আপনার ডেটা থাকবে)"]
    for name in known:
        lines.append(f'if exist "%~dp0{name}" del /q "%~dp0{name}"')
    for link in places.values():
        lines.append(f'if exist "{link}" del /q "{link}"')
    lines += ["echo আনইনস্টল শেষ। .env ফাইলটি রেখে দেওয়া হয়েছে।",
              "pause"]
    bat = dest / "uninstall.bat"
    bat.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    try:  # Windows-এই শুধু; ব্যর্থ হলে নীরবে এড়িয়ে যাওয়া হয়
        import winreg  # type: ignore

        key_path = (r"Software\Microsoft\Windows\CurrentVersion"
                    r"\Uninstall\JARVIS")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ,
                              f"JARVIS {APP_VERSION}")
            winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ,
                              APP_VERSION)
            winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, "JARVIS")
            winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ,
                              str(dest))
            winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ,
                              str(dest / "avatar.ico"))
            winreg.SetValueEx(key, "UninstallString", 0, winreg.REG_SZ,
                              f'"{bat}"')
            winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)
    except Exception:
        pass
    return bat


def launch(dest: Path, args: Iterable[str] = (),
           runner: Callable[..., object] = subprocess.Popen) -> bool:
    exe = Path(dest) / EXE_NAME
    if not exe.is_file():
        return False
    try:
        runner([str(exe), *args], cwd=str(dest))
        return True
    except Exception:
        return False


# ------------------------------------------------------------------- build

def pyinstaller_command(root: Path, staging: Path) -> list[str]:
    """Fallback ইনস্টলার বিল্ডের PyInstaller কমান্ড (onefile, windowed)।"""
    sep = ";" if os.name == "nt" else ":"
    icon = root / "jarvis" / "assets" / "avatar" / "avatar.ico"
    return [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", SETUP_NAME,
        "--icon", str(icon),
        "--distpath", str(root / "installer"),
        "--workpath", str(root / "build" / "setup"),
        "--specpath", str(root / "build" / "setup"),
        "--add-data", f"{staging}{sep}payload",
        str(root / "setup_builder.py"),
    ]


def build_installer(root: Optional[Path] = None,
                    runner: Callable[..., object] = subprocess.run) -> Path:
    """Payload সাজিয়ে PyInstaller দিয়ে JARVIS-Setup.exe বানায়।"""
    root = Path(root) if root else Path(__file__).resolve().parent
    sources = collect_payload_sources(root)
    missing = [n for n in REQUIRED_PAYLOAD if n not in sources]
    if missing:
        raise SetupError(
            "বিল্ডের জন্য ফাইল নেই: " + ", ".join(missing)
            + " (আগে dist\\JARVIS.exe বিল্ড করুন — build_exe.bat)")
    staging = root / "build" / "setup" / "payload"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    for name, src in sources.items():
        shutil.copyfile(src, staging / name)
    cmd = pyinstaller_command(root, staging)
    result = runner(cmd, cwd=str(root))
    out = root / "installer" / f"{SETUP_NAME}.exe"
    if getattr(result, "returncode", 1) != 0 or not out.is_file():
        raise SetupError("PyInstaller দিয়ে ইনস্টলার বিল্ড ব্যর্থ হয়েছে।")
    return out


# --------------------------------------------------------------------- CLI

def parse_install_args(argv: list[str]) -> dict:
    """Inno-ধাঁচের ফ্ল্যাগ: /VERYSILENT /SILENT /DIR=... --silent ইত্যাদি।"""
    opts = {"silent": False, "dir": None, "launch": True,
            "shortcuts": True, "setup_wizard": True}
    for arg in argv:
        low = arg.lower()
        if low in ("/verysilent", "/silent", "--silent", "-silent"):
            opts["silent"] = True
        elif low.startswith(("/dir=", "--dir=")):
            opts["dir"] = arg.split("=", 1)[1].strip('"')
        elif low in ("/norun", "--no-launch"):
            opts["launch"] = False
        elif low in ("--no-shortcuts",):
            opts["shortcuts"] = False
        elif low in ("--no-setup-wizard",):
            opts["setup_wizard"] = False
    return opts


def run_silent(opts: dict) -> int:
    dest = Path(opts["dir"]) if opts["dir"] else default_install_dir()
    result = install_payload(collect_payload_sources(), dest)
    if opts["shortcuts"]:
        create_shortcuts(dest)
    write_uninstaller(dest)
    print(f"JARVIS {APP_VERSION} ইনস্টল হয়েছে: {result['dest']}")
    if opts["launch"]:
        # প্রথমবার: সেটআপ উইজার্ড (API key); না চাইলে সরাসরি GUI।
        launch(dest, ["setup", "--gui"] if opts["setup_wizard"] else [])
    return 0


def run_wizard() -> int:  # pragma: no cover - GUI, হাতে পরীক্ষা
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title(f"JARVIS {APP_VERSION} ইনস্টল")
    root.geometry("560x440")
    root.minsize(520, 400)

    state = {"page": 0, "dest": str(default_install_dir())}
    frame = ttk.Frame(root, padding=16)
    frame.pack(fill="both", expand=True)
    body = ttk.Frame(frame)
    body.pack(fill="both", expand=True)
    nav = ttk.Frame(frame)
    nav.pack(fill="x", pady=(12, 0))

    dest_var = tk.StringVar(value=state["dest"])
    desktop_var = tk.BooleanVar(value=True)
    gemini_var, openrouter_var = tk.StringVar(), tk.StringVar()
    launch_setup_var = tk.BooleanVar(value=True)
    launch_gui_var = tk.BooleanVar(value=False)
    progress_var = tk.DoubleVar(value=0)
    status_var = tk.StringVar(value="")

    def clear() -> None:
        for child in body.winfo_children():
            child.destroy()
        for child in nav.winfo_children():
            child.destroy()

    def show_welcome() -> None:
        clear()
        ttk.Label(body, text=WELCOME_BN, wraplength=500,
                  justify="left").pack(anchor="w")
        ttk.Button(nav, text="বাতিল", command=root.destroy).pack(side="right")
        ttk.Button(nav, text="পরবর্তী >", command=show_dir).pack(
            side="right", padx=6)

    def show_dir() -> None:
        clear()
        ttk.Label(body, text="ইনস্টলের ফোল্ডার বেছে নিন:",
                  font=("", 11, "bold")).pack(anchor="w", pady=(0, 8))
        row = ttk.Frame(body)
        row.pack(fill="x")
        ttk.Entry(row, textvariable=dest_var).pack(
            side="left", fill="x", expand=True)
        ttk.Button(row, text="খুঁজুন...", command=lambda: dest_var.set(
            filedialog.askdirectory(initialdir=dest_var.get())
            or dest_var.get())).pack(side="left", padx=6)
        ttk.Label(body, wraplength=500, justify="left", text=(
            "\nডিফল্ট ফোল্ডারটি আপনার নিজের অ্যাকাউন্টে, তাই "
            "Administrator অনুমতি লাগবে না। আগে থেকে .env থাকলে "
            "তা মুছে ফেলা হবে না।")).pack(anchor="w")
        ttk.Checkbutton(body, text="ডেস্কটপে JARVIS শর্টকাট তৈরি করুন",
                        variable=desktop_var).pack(anchor="w", pady=8)
        ttk.Button(nav, text="বাতিল", command=root.destroy).pack(side="right")
        ttk.Button(nav, text="পরবর্তী >", command=show_keys).pack(
            side="right", padx=6)
        ttk.Button(nav, text="< পেছনে", command=show_welcome).pack(
            side="right")

    def show_keys() -> None:
        clear()
        ttk.Label(body, text="API key (ঐচ্ছিক — পরে সেটআপ উইজার্ডেও "
                             "বসানো যাবে):",
                  font=("", 11, "bold")).pack(anchor="w", pady=(0, 8))
        for label, var in (("Gemini API key:", gemini_var),
                           ("OpenRouter API key:", openrouter_var)):
            ttk.Label(body, text=label).pack(anchor="w")
            # show="•" — টাইপ করা key পর্দায় দেখা যাবে না
            ttk.Entry(body, textvariable=var, show="•").pack(
                fill="x", pady=(0, 8))
        ttk.Label(body, wraplength=500, justify="left", text=(
            "অন্তত একটি key বসালে AI চ্যাট চলবে। key শুধু আপনার "
            "কম্পিউটারের .env ফাইলে থাকে, কোথাও পাঠানো হয় না। "
            "খালি রাখলে আগের key (থাকলে) অপরিবর্তিত থাকবে। "
            "key কখনো চ্যাটে বা অন্য কাউকে পাঠাবেন না।")).pack(anchor="w")
        ttk.Button(nav, text="বাতিল", command=root.destroy).pack(side="right")
        ttk.Button(nav, text="ইনস্টল করুন", command=do_install).pack(
            side="right", padx=6)
        ttk.Button(nav, text="< পেছনে", command=show_dir).pack(side="right")

    def do_install() -> None:
        clear()
        ttk.Label(body, text="JARVIS ইনস্টল হচ্ছে...",
                  font=("", 11, "bold")).pack(anchor="w", pady=(0, 8))
        ttk.Progressbar(body, variable=progress_var,
                        maximum=100).pack(fill="x")
        ttk.Label(body, textvariable=status_var).pack(anchor="w", pady=6)
        root.update_idletasks()

        def progress(done: int, total: int, name: str) -> None:
            progress_var.set(done * 100 / max(total, 1))
            status_var.set(f"{name} কপি হচ্ছে ({done}/{total})")
            root.update_idletasks()

        try:
            dest = Path(dest_var.get().strip()
                        or str(default_install_dir()))
            keys = {"GEMINI_API_KEY": gemini_var.get(),
                    "OPENROUTER_API_KEY": openrouter_var.get()}
            install_payload(collect_payload_sources(), dest,
                            keys=keys, progress=progress)
            gemini_var.set("")
            openrouter_var.set("")
            create_shortcuts(dest, desktop=desktop_var.get())
            write_uninstaller(dest)
            state["dest"] = str(dest)
        except Exception as exc:  # key কখনো বার্তায় আসে না
            messagebox.showerror("ইনস্টল ব্যর্থ", str(exc))
            show_welcome()
            return
        show_finish()

    def show_finish() -> None:
        clear()
        ttk.Label(body, wraplength=500, justify="left", text=(
            f"JARVIS {APP_VERSION} ইনস্টল হয়ে গেছে:\n{state['dest']}\n\n"
            "প্রথমবার Troyee এন্ট্রির আগে ক্যালিব্রেশন করে নিন এবং "
            "মাত্র ১টি ইনভয়েস দিয়ে পরীক্ষা করুন। বিস্তারিত: "
            "ইনস্টল ফোল্ডারের MANUAL-BN.md ও FIRST-RUN-BN.txt।"),
            font=("", 11)).pack(anchor="w")
        ttk.Checkbutton(
            body, variable=launch_setup_var,
            text="প্রথমবারের সেটআপ উইজার্ড চালু করুন (API key বসানো)"
        ).pack(anchor="w", pady=(12, 0))
        ttk.Checkbutton(body, variable=launch_gui_var,
                        text="JARVIS চালু করুন").pack(anchor="w")

        def finish() -> None:
            dest = Path(state["dest"])
            if launch_setup_var.get():
                launch(dest, ["setup", "--gui"])
            if launch_gui_var.get():
                launch(dest)
            root.destroy()

        ttk.Button(nav, text="শেষ করুন", command=finish).pack(side="right")

    show_welcome()
    root.mainloop()
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "build":
        try:
            out = build_installer()
        except SetupError as exc:
            print(f"[সমস্যা] {exc}", file=sys.stderr)
            return 1
        print(f"ইনস্টলার তৈরি: {out}")
        return 0
    opts = parse_install_args(argv)
    try:
        if opts["silent"]:
            return run_silent(opts)
        return run_wizard()
    except SetupError as exc:
        print(f"[সমস্যা] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
