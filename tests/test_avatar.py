"""Avatar: assets, state machine, settings persist, GUI smoke."""
import os
import unittest

from jarvis.avatar import (STATES, AvatarSettings, AvatarStateMachine,
                           asset_dir, assets_present)
from jarvis.config import Settings


class TestAvatarAssets(unittest.TestCase):
    def test_assets_exist_and_size_sane(self):
        present = assets_present()
        self.assertTrue(all(present.values()), present)
        total = sum((asset_dir() / name).stat().st_size
                    for name in present)
        self.assertLess(total, 5 * 1024 * 1024)

    def test_ico_multisize(self):
        from PIL import Image

        with Image.open(asset_dir() / "avatar.ico") as ico:
            sizes = ico.info.get("sizes") or set()
        self.assertGreaterEqual(len(sizes), 4)


class TestStateMachine(unittest.TestCase):
    def test_all_states_and_history(self):
        machine = AvatarStateMachine()
        for state in STATES:
            self.assertEqual(machine.set_state(state), state)
        self.assertEqual(machine.history[0], "idle")

    def test_unknown_state_rejected(self):
        with self.assertRaises(ValueError):
            AvatarStateMachine().set_state("dancing")

    def test_transient_auto_return(self):
        now = [100.0]
        machine = AvatarStateMachine(clock=lambda: now[0])
        machine.set_state("success")
        now[0] += 2.0
        self.assertEqual(machine.tick(), "success")
        now[0] += 2.0
        self.assertEqual(machine.tick(), "idle")

    def test_listener_called(self):
        seen = []
        machine = AvatarStateMachine()
        machine.on_change(lambda old, new: seen.append((old, new)))
        machine.set_state("thinking")
        self.assertEqual(seen, [("idle", "thinking")])


class TestAvatarSettings(unittest.TestCase):
    def test_clamping(self):
        s = AvatarSettings(speed=99, size=9999)
        self.assertEqual((s.speed, s.size), (3.0, 320))

    def test_env_roundtrip_via_settings(self):
        settings = Settings.from_env(env={
            "JARVIS_AVATAR_ANIMATION": "0",
            "JARVIS_AVATAR_SPEED": "1.5",
            "JARVIS_AVATAR_SIZE": "192",
            "JARVIS_AVATAR_FLOATING": "1",
            "JARVIS_AVATAR_REDUCED_MOTION": "1"})
        avatar = settings.avatar_settings
        self.assertFalse(avatar.enabled)
        self.assertEqual((avatar.speed, avatar.size), (1.5, 192))
        self.assertTrue(avatar.floating and avatar.reduced_motion)
        values = settings.to_env_values()
        again = Settings.from_env(env=values)
        self.assertEqual(again.avatar_settings, avatar)


@unittest.skipUnless(os.environ.get("DISPLAY"),
                     "needs a display (run under Xvfb)")
class TestAvatarGuiSmoke(unittest.TestCase):
    def test_widget_states_render(self):
        import tkinter as tk

        from jarvis.avatar import AvatarWidget, FloatingAvatar

        root = tk.Tk()
        root.withdraw()
        try:
            widget = AvatarWidget(root, size=120)
            widget.pack()
            root.update_idletasks()
            root.update()
            for state in STATES:
                widget.set_state(state)
                widget.set_progress(0.5)
                root.update()
                self.assertEqual(widget.state, state)
                self.assertGreater(len(widget.canvas.find_all()), 10)
            floating = FloatingAvatar(root, size=72)
            floating.set_state("working")
            root.update()
            floating.destroy()
            widget.destroy()
        finally:
            root.destroy()

    def test_main_gui_has_avatars(self):
        import tempfile
        import tkinter as tk
        from pathlib import Path

        from jarvis.gui import JarvisGui

        root = tk.Tk()
        root.withdraw()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                app = JarvisGui(
                    root, settings=Settings.from_env(env={}),
                    store_path=Path(tmp) / "t.db")
                root.update()
                self.assertTrue(
                    {"header", "dashboard", "chat", "entry"}
                    <= set(app.avatars))
                app.set_avatar_state("working", progress=0.25)
                root.update()
                self.assertEqual(app.avatars["entry"].state, "working")
                app.set_avatar_state("success")
                root.update()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
