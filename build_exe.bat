@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title JARVIS EXE বিল্ড

echo ============================================================
echo   JARVIS — Windows EXE তৈরি হচ্ছে (এক ক্লিকেই সব)
echo   ফলাফল: dist\JARVIS.exe
echo ============================================================
echo.

rem ---- Python খোঁজা (py launcher, তারপর python) ----
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo [সমস্যা] Python পাওয়া যায়নি।
  echo https://www.python.org/downloads/ থেকে Python 3.12 ইনস্টল করুন,
  echo ইনস্টলের সময় "Add python.exe to PATH" টিক দিন, তারপর আবার চালান।
  pause
  exit /b 1
)
echo [ধাপ ১/৫] Python: %PY%
%PY% --version
if errorlevel 1 (
  echo [সমস্যা] Python চালানো যাচ্ছে না।
  pause
  exit /b 1
)

rem ---- venv (না থাকলে তৈরি) ----
if not exist ".venv\Scripts\python.exe" (
  echo [ধাপ ২/৫] ভার্চুয়াল এনভায়রনমেন্ট (.venv) তৈরি হচ্ছে...
  %PY% -m venv .venv
  if errorlevel 1 (
    echo [সমস্যা] .venv তৈরি ব্যর্থ হয়েছে।
    pause
    exit /b 1
  )
) else (
  echo [ধাপ ২/৫] .venv আছে, সেটাই ব্যবহার হচ্ছে।
)
set "VPY=.venv\Scripts\python.exe"

rem ---- প্যাকেজ ইনস্টল ----
echo [ধাপ ৩/৫] প্রয়োজনীয় প্যাকেজ ইনস্টল হচ্ছে (ইন্টারনেট লাগবে)...
"%VPY%" -m pip install --upgrade pip
"%VPY%" -m pip install -r requirements.txt
if errorlevel 1 (
  echo [সমস্যা] মূল প্যাকেজ ইনস্টল ব্যর্থ হয়েছে। ইন্টারনেট সংযোগ দেখুন।
  pause
  exit /b 1
)
"%VPY%" -m pip install --upgrade pyinstaller pillow
if errorlevel 1 (
  echo [সমস্যা] PyInstaller ইনস্টল ব্যর্থ হয়েছে। ইন্টারনেট সংযোগ দেখুন।
  pause
  exit /b 1
)

echo.
echo ঐচ্ছিক ফিচার (ডেস্কটপ এন্ট্রি, ভয়েস, OCR, নোটিফিকেশন) exe-তে
echo রাখতে চাইলে সেগুলোও ইনস্টল করা যায়। সময় বেশি লাগবে।
set /p "OPT=ঐচ্ছিক প্যাকেজসহ বিল্ড করবেন? (Y/N, Enter = N): "
if /i "%OPT%"=="Y" (
  "%VPY%" -m pip install -r requirements-optional.txt
  if errorlevel 1 echo [সতর্কতা] কিছু ঐচ্ছিক প্যাকেজ হয়নি; যা আছে তা নিয়েই বিল্ড হবে।
)

rem ---- বিল্ড ----
echo [ধাপ ৪/৫] পুরনো বিল্ড পরিষ্কার হচ্ছে...
if exist "build" rmdir /s /q "build"
if exist "dist\JARVIS.exe" del /q "dist\JARVIS.exe"

echo [ধাপ ৫/৫] EXE বিল্ড চলছে (কয়েক মিনিট লাগতে পারে, অপেক্ষা করুন)...
"%VPY%" -m PyInstaller --clean --noconfirm jarvis.spec
if errorlevel 1 (
  echo [সমস্যা] বিল্ড ব্যর্থ হয়েছে। উপরের বার্তাগুলো দেখুন।
  pause
  exit /b 1
)
if not exist "dist\JARVIS.exe" (
  echo [সমস্যা] dist\JARVIS.exe তৈরি হয়নি। উপরের বার্তাগুলো দেখুন।
  pause
  exit /b 1
)

rem ---- পাশে দরকারি ফাইল কপি ----
copy /y "MANUAL-BN.md" "dist\MANUAL-BN.md" >nul
copy /y ".env.example" "dist\.env.example" >nul
if not exist "dist\.env" copy /y ".env.example" "dist\.env" >nul

echo.
echo ============================================================
echo   বিল্ড শেষ: dist\JARVIS.exe
echo.
echo   ব্যবহারের নিয়ম:
echo   ১) dist ফোল্ডারের .env ফাইলে নিজের API key বসান
echo      (JARVIS.exe-র পাশেই .env থাকবে)।
echo   ২) JARVIS.exe ডাবল-ক্লিক করলে GUI খুলবে।
echo   ৩) কমান্ড লাইন থেকেও চলবে, যেমন: JARVIS.exe self-test
echo   ৪) প্রথমবার Windows SmartScreen সতর্কতা দিলে
echo      "More info" ^> "Run anyway" চাপুন (নিজে বিল্ড করা exe)।
echo   ৫) ইনস্টলার বানাতে চাইলে build_installer.bat চালান
echo      (আগে Inno Setup ইনস্টল থাকতে হবে)।
echo ============================================================
pause
endlocal
