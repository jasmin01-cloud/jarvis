@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title JARVIS ইনস্টলার বিল্ড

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
    pause
    exit /b 1
  )
)

rem ---- Inno Setup খোঁজা ----
set "ISCC="
where iscc >nul 2>nul && set "ISCC=iscc"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC (
  echo [সমস্যা] Inno Setup পাওয়া যায়নি।
  echo https://jrsoftware.org/isdl.php থেকে Inno Setup 6 ইনস্টল করে
  echo আবার এই ফাইলটি চালান। JARVIS.exe এমনিতেও ব্যবহার করা যায়:
  echo dist\JARVIS.exe ডাবল-ক্লিক করলেই চলবে।
  pause
  exit /b 1
)

echo Inno Setup দিয়ে ইনস্টলার বানানো হচ্ছে...
"%ISCC%" JARVIS-Setup.iss
if errorlevel 1 (
  echo [সমস্যা] ইনস্টলার বিল্ড ব্যর্থ হয়েছে। উপরের বার্তা দেখুন।
  pause
  exit /b 1
)

echo.
echo ============================================================
echo   ইনস্টলার তৈরি: installer\JARVIS-Setup.exe
echo   এটি চালালেই JARVIS ইনস্টল হবে, ডেস্কটপ শর্টকাটসহ।
echo ============================================================
pause
endlocal
