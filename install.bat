@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title JARVIS ইনস্টলার

echo ============================================================
echo   JARVIS v1.0.0 ইনস্টলেশন শুরু হচ্ছে
echo ============================================================
echo.

REM --- Python আছে কিনা যাচাই ---
set "PYCMD="
where py >nul 2>nul && set "PYCMD=py -3"
if not defined PYCMD (
  where python >nul 2>nul && set "PYCMD=python"
)
if not defined PYCMD (
  echo [সমস্যা] এই কম্পিউটারে Python পাওয়া যায়নি।
  echo অনুগ্রহ করে https://www.python.org/downloads/ থেকে Python 3.10 বা তার
  echo নতুন সংস্করণ ইনস্টল করুন। ইনস্টলের সময় "Add python.exe to PATH"
  echo অপশনটিতে টিক দিন, তারপর install.bat আবার চালান।
  pause
  exit /b 1
)
for /f "delims=" %%V in ('%PYCMD% --version 2^>^&1') do set "PYVER=%%V"
echo [ঠিক আছে] পাওয়া গেছে: %PYVER%
%PYCMD% -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)"
if errorlevel 1 (
  echo [সমস্যা] JARVIS-এর জন্য Python 3.10 বা তার নতুন সংস্করণ লাগবে।
  echo নতুন Python ইনস্টল করে install.bat আবার চালান।
  pause
  exit /b 1
)

REM --- ভার্চুয়াল পরিবেশ (.venv) ---
if not exist ".venv\Scripts\python.exe" (
  echo [ধাপ ১] ভার্চুয়াল পরিবেশ (.venv) তৈরি হচ্ছে...
  %PYCMD% -m venv .venv
  if errorlevel 1 (
    echo [সমস্যা] .venv তৈরি করা যায়নি। উপরের বার্তাটি দেখুন।
    pause
    exit /b 1
  )
) else (
  echo [ধাপ ১] .venv আগে থেকেই আছে, সেটাই ব্যবহার হবে।
)
set "VPY=.venv\Scripts\python.exe"

echo [ধাপ ২] pip হালনাগাদ হচ্ছে...
"%VPY%" -m pip install --upgrade pip
if errorlevel 1 echo [সতর্কতা] pip হালনাগাদ হয়নি; তবু মূল ইনস্টল চেষ্টা করা হচ্ছে।

echo [ধাপ ৩] মূল প্যাকেজ ইনস্টল হচ্ছে (requirements.txt)...
"%VPY%" -m pip install -r requirements.txt
if errorlevel 1 (
  echo [সমস্যা] মূল প্যাকেজ ইনস্টল ব্যর্থ হয়েছে। ইন্টারনেট সংযোগ দেখে
  echo install.bat আবার চালান।
  pause
  exit /b 1
)

REM --- ঐচ্ছিক প্যাকেজ (ডেস্কটপ এন্ট্রি, ওয়েব এন্ট্রি, ভয়েস, OCR, নোটিফিকেশন) ---
echo.
echo ঐচ্ছিক প্যাকেজে আছে: ডেস্কটপ এন্ট্রি (pyautogui), ওয়েব এন্ট্রি
echo (Playwright), ভয়েস (SpeechRecognition/pyttsx3/PyAudio), OCR
echo (pytesseract/pdf2image), ক্যালেন্ডার (caldav), নোটিফিকেশন (plyer)।
echo Troyee ডেস্কটপ এন্ট্রি ও ভয়েসের জন্য এগুলো দরকার হবে।
set /p "OPT=ঐচ্ছিক প্যাকেজ এখনই ইনস্টল করবেন? (Y/N): "
if /i "%OPT%"=="Y" (
  echo [ধাপ ৪] ঐচ্ছিক প্যাকেজ ইনস্টল হচ্ছে...
  "%VPY%" -m pip install -r requirements-optional.txt
  if errorlevel 1 (
    echo [সতর্কতা] কিছু ঐচ্ছিক প্যাকেজ ইনস্টল হয়নি। JARVIS মূল কাজে চলবে;
    echo পরে আবার চেষ্টা করতে পারেন: .venv\Scripts\python -m pip install -r requirements-optional.txt
  ) else (
    echo ওয়েব এন্ট্রির ব্রাউজার (Chromium) নামানো হচ্ছে...
    "%VPY%" -m playwright install chromium
    if errorlevel 1 echo [সতর্কতা] Chromium নামানো যায়নি; ওয়েব এন্ট্রি ছাড়া বাকি সব চলবে।
  )
) else (
  echo [ধাপ ৪] ঐচ্ছিক প্যাকেজ বাদ দেওয়া হলো। পরে দরকার হলে চালান:
  echo         .venv\Scripts\python -m pip install -r requirements-optional.txt
)

REM --- .env তৈরি (আগেরটি থাকলে ছোঁয়া হবে না) ---
if not exist ".env" (
  copy /y ".env.example" ".env" >nul
  echo [ধাপ ৫] .env ফাইল তৈরি হয়েছে। এতে নিজের Gemini / OpenRouter API key,
  echo         ইমেইল ও ক্যালেন্ডারের তথ্য বসান। key কারো সঙ্গে ভাগ করবেন না।
) else (
  echo [ধাপ ৫] .env আগে থেকেই আছে, অপরিবর্তিত রাখা হলো।
)

REM --- ডেস্কটপ শর্টকাট (ঐচ্ছিক) ---
echo.
set /p "SC=ডেস্কটপে JARVIS শর্টকাট তৈরি করবেন? (Y/N): "
if /i "%SC%"=="Y" (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\JARVIS.lnk'); $s.TargetPath='%~dp0run.bat'; $s.WorkingDirectory='%~dp0'; $s.Description='JARVIS'; $s.IconLocation='%~dp0jarvis\assets\avatar\avatar.ico'; $s.Save()"
  if errorlevel 1 (
    echo [সতর্কতা] শর্টকাট তৈরি করা যায়নি। run.bat দিয়েই JARVIS চালাতে পারবেন।
  ) else (
    echo [ঠিক আছে] ডেস্কটপে JARVIS শর্টকাট তৈরি হয়েছে।
  )
)

echo.
echo [যাচাই] ইনস্টল ঠিক আছে কিনা দেখা হচ্ছে (doctor)...
"%VPY%" -m jarvis doctor

echo.
echo ============================================================
echo   ইনস্টলেশন শেষ।
echo   ১) .env ফাইলে নিজের API key বসান।
echo   ২) run.bat চালিয়ে JARVIS খুলুন, অথবা: python -m jarvis gui
echo   ৩) প্রথম সেটআপের জন্য GUI-এর Settings ট্যাব বা
echo      "python -m jarvis setup" কমান্ড ব্যবহার করুন।
echo   বিস্তারিত নির্দেশনা: MANUAL-BN.md
echo ============================================================
pause
endlocal
