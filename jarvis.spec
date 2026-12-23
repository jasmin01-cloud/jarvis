# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec — JARVIS v1.1.1 (Windows, onefile, windowed).

বিল্ড:  build_exe.bat   অথবা   pyinstaller jarvis.spec
ফলাফল: dist/JARVIS.exe

নোট:
- GUI ডিফল্টে খোলে; কমান্ড লাইন আর্গুমেন্ট দিলে সেই কমান্ডই চলে
  (যেমন: JARVIS.exe doctor)। Windowed বিল্ডে কনসোল আউটপুট দেখতে
  চাইলে console=True করে আবার বিল্ড করুন।
- examples/ ফোল্ডার (টেমপ্লেট, mapping, Troyee config) exe-র ভেতরে
  দেওয়া হয়, যাতে প্রথম চালানেই টেমপ্লেটগুলো পাওয়া যায়।
- .env exe-র ভেতরে দেওয়া হয় না — key সবসময় ব্যবহারকারীর নিজের
  .env ফাইলে (exe-র পাশে) থাকে।
- ঐচ্ছিক প্যাকেজ (pyautogui, playwright, voice, OCR, caldav, plyer)
  বিল্ড মেশিনে ইনস্টল থাকলে সেগুলোও exe-তে ঢুকবে; না থাকলে
  JARVIS সেই ফিচার ছাড়াই চলবে এবং doctor-এ তা জানিয়ে দেবে।
"""

import os

block_cipher = None

# examples ডেটা (টেমপ্লেট/mapping/config) — থাকলে অন্তর্ভুক্ত হবে।
datas = []
if os.path.isdir(os.path.join("jarvis", "assets", "avatar")):
    datas.append((os.path.join("jarvis", "assets", "avatar"),
                  os.path.join("jarvis", "assets", "avatar")))
if os.path.isdir("examples"):
    datas.append(("examples", "examples"))
for doc in ("README.md", "MANUAL-BN.md", "CHANGELOG.md", "ROADMAP.md",
            ".env.example"):
    if os.path.isfile(doc):
        datas.append((doc, "."))

# দেরিতে import হওয়া মডিউলগুলো (ঐচ্ছিক ফিচার) যাতে PyInstaller
# সেগুলো বাদ না দেয়।
hiddenimports = [
    # মূল
    "jarvis.cli", "jarvis.gui", "jarvis.llm", "jarvis.documents",
    "jarvis.entry", "jarvis.accounting", "jarvis.purchase",
    "jarvis.sales", "jarvis.voucher", "jarvis.calibrate",
    "jarvis.computer", "jarvis.store", "jarvis.files",
    "jarvis.skills", "jarvis.voice", "jarvis.vision",
    "jarvis.mapping", "jarvis.normalize", "jarvis.troyee_register",
    "jarvis.config", "jarvis.demo_data", "jarvis.brain",
    "jarvis.masterdata", "jarvis.selftest", "jarvis.mailcal",
    "jarvis.scheduler", "jarvis.setup_wizard", "jarvis.avatar", "jarvis.winconsole",
    "openpyxl", "xlrd", "pypdf", "requests", "dotenv",
    # ঐচ্ছিক (ইনস্টল থাকলে)
    "pyautogui", "PIL", "PIL.ImageGrab", "playwright",
    "speech_recognition", "pyttsx3", "pyaudio",
    "pytesseract", "pdf2image", "caldav", "send2trash", "plyer",
    "plyer.platforms.win.notification",
    # ইমেইল/ক্যালেন্ডার (স্ট্যান্ডার্ড লাইব্রেরি)
    "imaplib", "smtplib", "email", "email.mime.text",
    "email.mime.multipart",
    # Tkinter GUI
    "tkinter", "tkinter.ttk", "tkinter.filedialog",
    "tkinter.messagebox", "tkinter.scrolledtext",
]

a = Analysis(
    ["launcher.py"],  # absolute imports; see launcher.py
    pathex=["."],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # আকার ছোট রাখতে অপ্রয়োজনীয় ভারী মডিউল বাদ
        "matplotlib", "numpy", "pandas", "scipy", "IPython",
        "notebook", "pytest",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="JARVIS",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # UPX off: fewer antivirus false positives, reliable start
    upx_exclude=[],
    runtime_tmpdir=None,
    # GUI অ্যাপ: কনসোল উইন্ডো ছাড়া চলবে।
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version="version_info.txt" if os.path.isfile("version_info.txt") else None,
    icon=os.path.join("jarvis", "assets", "avatar", "avatar.ico")
    if os.path.isfile(os.path.join(
        "jarvis", "assets", "avatar", "avatar.ico")) else None,
)
