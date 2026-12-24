"""Windows installer: Inno .iss, build_installer.bat, fallback setup.

কোনো আসল exe/ইনস্টলার বিল্ড হয় না — dummy payload দিয়ে
setup_builder-এর extraction/.env/shortcut লজিক পরীক্ষা হয়।
কোনো আসল API key এখানে নেই; dummy মান ব্যবহার হয়।
"""
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import setup_builder as sb  # noqa: E402

ISS = (ROOT / "JARVIS-Setup.iss").read_text(encoding="utf-8-sig")
BAT = (ROOT / "build_installer.bat").read_text(encoding="utf-8-sig")


def dummy_payload(tmp: Path) -> dict[str, Path]:
    src = tmp / "payload"
    src.mkdir(exist_ok=True)
    files = {
        "JARVIS.exe": b"MZ-dummy-jarvis",
        "MANUAL-BN.md": "# ম্যানুয়াল\n".encode(),
        "README.md": b"# JARVIS\n",
        ".env.example": b"GEMINI_API_KEY=\nOPENROUTER_API_KEY=\n"
                        b"JARVIS_LANGUAGE=bn-BD\n",
        "avatar.ico": b"\x00\x00\x01\x00dummy",
        "info-before-bn.txt": "আগে\n".encode(),
        "info-after-bn.txt": "পরে\n".encode(),
    }
    out = {}
    for name, data in files.items():
        p = src / name
        p.write_bytes(data)
        out[name] = p
    return out


class InnoScriptTests(unittest.TestCase):
    def test_required_sections(self):
        for section in ("[Setup]", "[Languages]", "[Tasks]", "[Files]",
                        "[Icons]", "[Run]"):
            self.assertIn(section, ISS)

    def test_app_name_version_icon(self):
        self.assertIn('#define MyAppName "JARVIS"', ISS)
        self.assertIn('#define MyAppVersion "1.2.0"', ISS)
        # parent ISCC /DMyAppVersion=... দিয়ে বদলাতে পারবে
        self.assertIn("#ifndef MyAppVersion", ISS)
        self.assertIn(
            r"SetupIconFile=jarvis\assets\avatar\avatar.ico", ISS)
        self.assertTrue(
            (ROOT / "jarvis/assets/avatar/avatar.ico").is_file())

    def test_per_user_no_admin(self):
        self.assertIn("PrivilegesRequired=lowest", ISS)
        self.assertIn(r"DefaultDirName={localappdata}\Programs\JARVIS", ISS)
        self.assertNotIn("{autopf}", ISS)

    def test_files_installed(self):
        self.assertIn(r'Source: "dist\JARVIS.exe"; DestDir: "{app}"', ISS)
        self.assertIn(r'Source: "MANUAL-BN.md"', ISS)
        self.assertIn(r'Source: ".env.example"; DestDir: "{app}"', ISS)
        self.assertIn("avatar.ico", ISS)

    def test_env_only_if_absent_beside_exe(self):
        # .env exe-র পাশে ({app}) — config.py সেখানেই প্রথমে খোঁজে;
        # আগে থাকলে overwrite নয়, আনইনস্টলেও মোছে না।
        line = [ln for ln in ISS.splitlines()
                if 'DestName: ".env"' in ln]
        self.assertEqual(len(line), 1)
        self.assertIn('DestDir: "{app}"', line[0])
        self.assertIn("onlyifdoesntexist", line[0])
        self.assertIn("uninsneveruninstall", line[0])

    def test_shortcuts_with_icon(self):
        self.assertIn(r'Name: "{group}\JARVIS"', ISS)
        self.assertIn(r'Name: "{userdesktop}\JARVIS"', ISS)
        self.assertIn("Tasks: desktopicon", ISS)
        self.assertIn(r'IconFilename: "{app}\avatar.ico"', ISS)

    def test_bengali_info_pages(self):
        self.assertIn(r"InfoBeforeFile=installer\info-before-bn.txt", ISS)
        self.assertIn(r"InfoAfterFile=installer\info-after-bn.txt", ISS)
        before = (ROOT / "installer/info-before-bn.txt").read_text(
            encoding="utf-8-sig")
        after = (ROOT / "installer/info-after-bn.txt").read_text(
            encoding="utf-8-sig")
        for word in ("Windows 10", "API key", "Troyee", "নিরাপত্তা"):
            self.assertIn(word, before)
        for word in ("setup --gui", "ক্যালিব্রেশন", "MANUAL-BN.md"):
            self.assertIn(word, after)
        # Inno Unicode-এর জন্য UTF-8 BOM
        for name in ("info-before-bn.txt", "info-after-bn.txt"):
            raw = (ROOT / "installer" / name).read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), name)

    def test_postinstall_setup_wizard_and_gui(self):
        self.assertIn('Parameters: "setup --gui"', ISS)
        self.assertIn("postinstall", ISS)
        self.assertIn("skipifsilent", ISS)  # silent-এ কিছু চালু হবে না

    def test_silent_install_documented(self):
        self.assertIn("/VERYSILENT", ISS)
        self.assertIn("UninstallDisplayIcon", ISS)

    def test_no_secrets_in_installer_files(self):
        texts = [ISS, BAT,
                 (ROOT / "setup_builder.py").read_text(encoding="utf-8")]
        for name in ("info-before-bn.txt", "info-after-bn.txt"):
            texts.append((ROOT / "installer" / name).read_text(
                encoding="utf-8-sig"))
        pattern = re.compile(
            r"(GEMINI_API_KEY|OPENROUTER_API_KEY)\s*=\s*(\S+)")
        for text in texts:
            for _, value in pattern.findall(text):
                self.assertIn(value.strip('"\''), ("",), value)
            self.assertNotIn("sk-or-", text)
            self.assertNotRegex(text, r"AIza[0-9A-Za-z_-]{10,}")


class BuildBatTests(unittest.TestCase):
    def test_inno_first_then_fallback(self):
        self.assertIn("ISCC.exe", BAT)
        self.assertIn("JARVIS-Setup.iss", BAT)
        self.assertIn("setup_builder.py build", BAT)
        self.assertLess(BAT.index("JARVIS-Setup.iss"),
                        BAT.index("setup_builder.py build"))

    def test_checks_exe_and_output(self):
        self.assertIn(r"dist\JARVIS.exe", BAT)
        self.assertIn(r"installer\JARVIS-Setup.exe", BAT)
        self.assertIn("/VERYSILENT", BAT)


class SetupBuilderLogicTests(unittest.TestCase):
    def test_install_payload_extracts_and_creates_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "Programs" / "JARVIS"
            seen = []
            result = sb.install_payload(
                dummy_payload(tmp), dest,
                progress=lambda d, t, n: seen.append((d, t, n)))
            self.assertTrue((dest / "JARVIS.exe").is_file())
            self.assertTrue((dest / "MANUAL-BN.md").is_file())
            self.assertTrue((dest / "avatar.ico").is_file())
            self.assertTrue((dest / "INSTALL-BN.txt").is_file())
            self.assertTrue((dest / "FIRST-RUN-BN.txt").is_file())
            self.assertTrue(result["env_created"])
            self.assertIn("GEMINI_API_KEY=",
                          (dest / ".env").read_text(encoding="utf-8"))
            self.assertEqual(seen[-1][0], seen[-1][1])  # progress শেষ

    def test_existing_env_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "JARVIS"
            dest.mkdir()
            original = "GEMINI_API_KEY=dummy-old-value\n# আমার নোট\n"
            (dest / ".env").write_text(original, encoding="utf-8")
            result = sb.install_payload(dummy_payload(tmp), dest)
            self.assertFalse(result["env_created"])
            self.assertEqual((dest / ".env").read_text(encoding="utf-8"),
                             original)
            # আবার ইনস্টল (আপগ্রেড) হলেও একই
            sb.install_payload(dummy_payload(tmp), dest)
            self.assertEqual((dest / ".env").read_text(encoding="utf-8"),
                             original)

    def test_missing_payload_raises_bengali_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(sb.SetupError):
                sb.install_payload({}, Path(tmp) / "JARVIS")

    def test_write_env_keys_only_typed_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            (dest / ".env").write_text(
                "GEMINI_API_KEY=dummy-old\nJARVIS_LANGUAGE=bn-BD\n",
                encoding="utf-8")
            # খালি মান = আগেরটাই থাকে; নতুন key যোগ হয়
            sb.write_env_keys(dest, {"GEMINI_API_KEY": "  ",
                                     "OPENROUTER_API_KEY": "dummy-new"})
            text = (dest / ".env").read_text(encoding="utf-8")
            self.assertIn("GEMINI_API_KEY=dummy-old", text)
            self.assertIn("OPENROUTER_API_KEY=dummy-new", text)
            self.assertIn("JARVIS_LANGUAGE=bn-BD", text)
            # স্পষ্টভাবে টাইপ করা নতুন মানই শুধু আপডেট হয়
            sb.write_env_keys(dest, {"GEMINI_API_KEY": "dummy-replaced"})
            text = (dest / ".env").read_text(encoding="utf-8")
            self.assertIn("GEMINI_API_KEY=dummy-replaced", text)
            self.assertIn("OPENROUTER_API_KEY=dummy-new", text)

    def test_keys_written_during_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "JARVIS"
            sb.install_payload(dummy_payload(tmp), dest,
                               keys={"GEMINI_API_KEY": "dummy-typed"})
            self.assertIn("GEMINI_API_KEY=dummy-typed",
                          (dest / ".env").read_text(encoding="utf-8"))

    def test_default_install_dir_per_user(self):
        dest = sb.default_install_dir({"LOCALAPPDATA": r"C:\Users\x\AppData\Local"})
        self.assertEqual(dest.parts[-2:], ("Programs", "JARVIS"))

    def test_parse_silent_args(self):
        opts = sb.parse_install_args(
            ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
             r"/DIR=C:\Temp\JARVIS"])
        self.assertTrue(opts["silent"])
        self.assertEqual(opts["dir"], r"C:\Temp\JARVIS")
        opts = sb.parse_install_args(["--silent", "--no-launch"])
        self.assertTrue(opts["silent"])
        self.assertFalse(opts["launch"])
        self.assertFalse(sb.parse_install_args([])["silent"])

    def test_shortcut_powershell_quoting(self):
        script = sb.shortcut_powershell(
            Path(r"C:\Users\O'Brien\JARVIS\JARVIS.exe"),
            Path(r"C:\Users\O'Brien\Desktop\JARVIS.lnk"),
            Path(r"C:\Users\O'Brien\JARVIS\avatar.ico"),
            args="setup --gui")
        self.assertIn("O''Brien", script)  # single-quote escape
        self.assertIn("WScript.Shell", script)
        self.assertIn("setup --gui", script)
        self.assertIn("avatar.ico", script)

    def test_create_shortcuts_uses_runner_fallback(self):
        calls = []

        def runner(cmd, **kw):
            calls.append(cmd)
            return mock.Mock(returncode=0)

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "JARVIS"
            dest.mkdir()
            (dest / "JARVIS.exe").write_bytes(b"MZ")
            (dest / "avatar.ico").write_bytes(b"ico")
            env = {"USERPROFILE": tmp, "APPDATA": str(Path(tmp) / "Roaming")}
            # win32com নেই এমন পরিবেশে PowerShell fallback চলবে;
            # win32com থাকলে সরাসরি COM — দুটোতেই True আসা উচিত
            with mock.patch.dict(sys.modules, {"win32com": None,
                                               "win32com.client": None}):
                results = sb.create_shortcuts(dest, env=env, runner=runner)
            self.assertTrue(all(results.values()))
            self.assertEqual(set(results),
                             {"desktop", "start_menu", "start_menu_setup"})
            if calls:  # fallback পথে গেলে powershell ডাকা হয়েছে
                self.assertEqual(calls[0][0], "powershell")

    def test_uninstaller_keeps_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "JARVIS"
            dest.mkdir()
            env = {"USERPROFILE": tmp, "APPDATA": str(Path(tmp) / "Roaming")}
            bat = sb.write_uninstaller(dest, env=env)
            text = bat.read_text(encoding="utf-8")
            self.assertIn("JARVIS.exe", text)
            self.assertNotIn('del /q "%~dp0.env"', text)
            self.assertIn(".env", text)  # রাখা হবে বলে জানানো হয়

    def test_pyinstaller_command_embeds_payload(self):
        cmd = sb.pyinstaller_command(ROOT, ROOT / "build/setup/payload")
        joined = " ".join(cmd)
        self.assertIn("--onefile", joined)
        self.assertIn("--windowed", joined)
        self.assertIn("JARVIS-Setup", joined)
        self.assertIn("avatar.ico", joined)
        self.assertIn("payload", joined)
        self.assertIn("setup_builder.py", joined)

    def test_version_matches_package(self):
        init = (ROOT / "jarvis/__init__.py").read_text(encoding="utf-8")
        m = re.search(r'__version__\s*=\s*"([^"]+)"', init)
        self.assertEqual(sb.APP_VERSION, m.group(1))
        self.assertIn(f'#define MyAppVersion "{m.group(1)}"', ISS)

    def test_run_silent_installs_without_gui(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dest = tmp / "JARVIS"
            opts = sb.parse_install_args(
                ["/VERYSILENT", f"/DIR={dest}", "--no-shortcuts"])
            with mock.patch.object(sb, "collect_payload_sources",
                                   return_value=dummy_payload(tmp)), \
                    mock.patch.object(sb, "launch",
                                      return_value=True) as launch:
                self.assertEqual(sb.run_silent(opts), 0)
            self.assertTrue((dest / "JARVIS.exe").is_file())
            self.assertTrue((dest / ".env").is_file())
            self.assertTrue((dest / "uninstall.bat").is_file())
            # silent হলেও প্রথমবার সেটআপ উইজার্ডই চালু হয়
            launch.assert_called_once_with(dest, ["setup", "--gui"])

    def test_wizard_hides_key_input(self):
        src = (ROOT / "setup_builder.py").read_text(encoding="utf-8")
        self.assertIn('show="•"', src)
        self.assertIn('"setup", "--gui"', src)


if __name__ == "__main__":
    unittest.main()
