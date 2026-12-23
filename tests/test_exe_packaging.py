"""EXE packaging: frozen paths, console attach, spec/installer files."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jarvis import config  # noqa: E402
from jarvis.winconsole import attach_console_if_needed  # noqa: E402


class FrozenPathTests(unittest.TestCase):
    def test_app_dir_source_is_project_root(self):
        self.assertEqual(config.app_dir(), ROOT)
        self.assertFalse(config.is_frozen())

    def test_app_dir_frozen_is_exe_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "JARVIS.exe"
            exe.write_bytes(b"MZ")
            with mock.patch.object(sys, "frozen", True, create=True), \
                    mock.patch.object(sys, "executable", str(exe)):
                self.assertTrue(config.is_frozen())
                self.assertEqual(config.app_dir(), Path(tmp).resolve())
                # .env next to the exe is the first search candidate
                # (after an explicit JARVIS_ENV_FILE, unset here).
                with mock.patch.dict(os.environ, {}, clear=False):
                    os.environ.pop("JARVIS_ENV_FILE", None)
                    paths = config.env_search_paths()
                self.assertEqual(paths[0], Path(tmp).resolve() / ".env")
                # Writable exe folder -> setup writes .env beside exe.
                self.assertEqual(config.default_env_path(),
                                 Path(tmp).resolve() / ".env")

    def test_existing_env_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text("GEMINI_API_KEY=test\n", encoding="utf-8")
            with mock.patch.dict(os.environ,
                                 {"JARVIS_ENV_FILE": str(env_file)}):
                self.assertEqual(config.default_env_path(), env_file)
                self.assertEqual(config.env_search_paths()[0], env_file)


class WinConsoleTests(unittest.TestCase):
    def test_noop_off_windows(self):
        if sys.platform == "win32":
            self.skipTest("Windows-only behaviour checked on Windows")
        self.assertFalse(attach_console_if_needed(["self-test"]))
        self.assertFalse(attach_console_if_needed([]))


class NoArgsGuiTests(unittest.TestCase):
    def test_no_args_opens_gui(self):
        # Double-clicking JARVIS.exe passes no arguments -> GUI.
        from jarvis import cli
        with mock.patch("jarvis.gui.run_gui", return_value=0) as run_gui:
            self.assertEqual(cli.main([]), 0)
        run_gui.assert_called_once()


class PackagingFilesTests(unittest.TestCase):
    def test_spec_has_icon_version_and_avatar_datas(self):
        spec = (ROOT / "jarvis.spec").read_text(encoding="utf-8")
        self.assertIn("avatar.ico", spec)
        self.assertIn("version_info.txt", spec)
        self.assertIn("console=False", spec)
        self.assertIn("jarvis.winconsole", spec)
        self.assertTrue((ROOT / "version_info.txt").is_file())
        self.assertTrue(
            (ROOT / "jarvis" / "assets" / "avatar" / "avatar.ico").is_file())

    def test_build_scripts_exist(self):
        for name in ("build_exe.bat", "build_installer.bat",
                     "JARVIS-Setup.iss"):
            self.assertTrue((ROOT / name).is_file(), name)
        bat = (ROOT / "build_exe.bat").read_text(encoding="utf-8")
        self.assertIn("PyInstaller", bat)
        self.assertIn("venv", bat)
        iss = (ROOT / "JARVIS-Setup.iss").read_text(encoding="utf-8")
        self.assertIn("JARVIS.exe", iss)
        self.assertIn("avatar.ico", iss)


if __name__ == "__main__":
    unittest.main()
