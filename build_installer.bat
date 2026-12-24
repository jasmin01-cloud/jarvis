@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title JARVIS ইনস্টলার বিল্ড

rem ব্যবহার: build_installer.bat [nopause]
rem   ১) Inno Setup (ISCC.exe) পেলে JARVIS-Setup.iss দিয়ে বিল্ড
rem   ২) না পেলে setup_builder.py (PyInstaller) fallback ইনস্টলার
rem ফলাফল দুই ক্ষেত্রেই: installer\JARVIS-Setup.exe
rem Silent install পরীক্ষা: installer\JARVIS-Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART

echo ============================================================
echo   JARVIS — Windows ইনস্টলার তৈরি হচ্ছে
echo   ফলাফল: installer\JARVIS-Setup.exe
echo ============================================================
echo.

rem ---- আগে JARVIS.exe ----
if not exist "dist\JARVIS.exe" (
  echo dist\JARVIS.exe নেই — আগে EXE বিল্ড করা হচ্ছে...
  call build_exe.bat
  if not exist "dist\JARVIS.exe" (
    echo [সমস্যা] JARVIS.exe তৈরি হয়নি, ইনস্টলার বানানো যাচ্ছে না।
    goto :fail
  )
)

rem ---- ১) Inno Setup খোঁজা ----
set "ISCC="
where iscc >nul 2>nul && set "ISCC=iscc"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"

if defined ISCC (
  echo Inno Setup দিয়ে ইনস্টলার বানানো হচ্ছে...
  "%ISCC%" JARVIS-Setup.iss
  if errorlevel 1 (
    echo [সমস্যা] Inno Setup বিল্ড ব্যর্থ হয়েছে। উপরের বার্তা দেখুন।
    goto :fail
  )
  goto :done
)

rem ---- ২) Fallback: setup_builder.py (PyInstaller onefile) ----
echo Inno Setup পাওয়া যায়নি — fallback ইনস্টলার বানানো হচ্ছে
echo (setup_builder.py, PyInstaller)। চাইলে https://jrsoftware.org/isdl.php
echo থেকে Inno Setup 6 ইনস্টল করলে পরের বার সেটি ব্যবহার হবে।
echo.
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo [সমস্যা] Python পাওয়া যায়নি, fallback ইনস্টলারও বানানো যাচ্ছে না।
  echo Python 3 ইনস্টল করুন অথবা Inno Setup 6 ইনস্টল করুন।
  echo JARVIS.exe এমনিতেও ব্যবহার করা যায়: dist\JARVIS.exe ডাবল-ক্লিক।
  goto :fail
)
%PY% setup_builder.py build
if errorlevel 1 (
  echo [সমস্যা] Fallback ইনস্টলার বিল্ড ব্যর্থ হয়েছে। উপরের বার্তা দেখুন।
  goto :fail
)

:done
if not exist "installer\JARVIS-Setup.exe" (
  echo [সমস্যা] installer\JARVIS-Setup.exe তৈরি হয়নি।
  goto :fail
)
echo.
echo ============================================================
echo   ইনস্টলার তৈরি: installer\JARVIS-Setup.exe
echo   এটি চালালেই JARVIS ইনস্টল হবে, ডেস্কটপ শর্টকাটসহ।
echo   Silent: JARVIS-Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART
echo ============================================================
if /i not "%~1"=="nopause" pause
endlocal
exit /b 0

:fail
if /i not "%~1"=="nopause" pause
endlocal
exit /b 1
