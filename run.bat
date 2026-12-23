@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title JARVIS

REM আর্গুমেন্ট দিলে সেই কমান্ড, না দিলে GUI খুলবে।
REM উদাহরণ: run.bat doctor   /   run.bat ask "আজকের পরিকল্পনা বানাও"
if not exist ".venv\Scripts\python.exe" (
  echo [সমস্যা] JARVIS এখনো ইনস্টল করা হয়নি ^(.venv পাওয়া যায়নি^)।
  echo অনুগ্রহ করে আগে install.bat চালান, তারপর run.bat চালান।
  pause
  exit /b 1
)

call ".venv\Scripts\activate.bat"
if "%~1"=="" (
  echo JARVIS খুলছে...
  python -m jarvis gui
) else (
  python -m jarvis %*
)
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo [সতর্কতা] JARVIS বন্ধ হয়েছে ^(exit code %RC%^)। উপরের বার্তাটি দেখুন।
  echo সাহায্যের জন্য: run.bat doctor   অথবা   MANUAL-BN.md-এর
  echo "সমস্যা ও সমাধান" অংশটি দেখুন।
  pause
)
endlocal & exit /b %RC%
