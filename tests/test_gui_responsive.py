"""Responsive GUI tests: ui_components helpers + CollapsiblePanel +
full-GUI smoke at several window sizes.

Headless tests always run.  Widget tests need a display and skip
gracefully without one; run them under Xvfb:

    xvfb-run -a python -m unittest tests.test_gui_responsive -v
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jarvis.ui_components import (
    FONT_SCALE_MAX,
    FONT_SCALE_MIN,
    MIN_WINDOW_SIZE,
    NARROW_WIDTH,
    SPACING,
    THEMES,
    WIDE_WIDTH,
    PanelGroup,
    UiStateStore,
    avatar_size_for_width,
    clamp_font_scale,
    collapse_all,
    default_ui_state_path,
    enable_dpi_awareness,
    expand_all,
    layout_mode,
    normalize_theme,
    palette,
    reduced_motion_env,
    sanitize_geometry,
    scaled_font_size,
)

REPO = Path(__file__).resolve().parent.parent
HAS_DISPLAY = bool(os.environ.get("DISPLAY"))


def pump(root, seconds=0.35):
    """Run the Tk event loop briefly (animations, after() callbacks)."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        root.update_idletasks()
        root.update()
        time.sleep(0.01)


class TestSpacingAndThemes(unittest.TestCase):
    def test_spacing_scale_is_monotonic(self):
        values = [SPACING[k] for k in
                  ("none", "xs", "sm", "md", "lg", "xl", "xxl")]
        self.assertEqual(values, sorted(values))
        self.assertEqual(SPACING["none"], 0)
        self.assertTrue(all(isinstance(v, int) for v in values))

    def test_theme_palettes_complete_and_hex(self):
        self.assertEqual(set(THEMES), {"light", "dark"})
        self.assertEqual(set(THEMES["light"]), set(THEMES["dark"]))
        for name, colors in THEMES.items():
            for key, value in colors.items():
                self.assertRegex(value, r"^#[0-9a-f]{6}$",
                                 f"{name}.{key}={value}")
        self.assertNotEqual(THEMES["light"]["bg"], THEMES["dark"]["bg"])
        self.assertNotEqual(THEMES["light"]["text"],
                            THEMES["dark"]["text"])

    def test_palette_fallback_and_copy(self):
        self.assertEqual(normalize_theme("DARK"), "dark")
        self.assertEqual(normalize_theme("bogus"), "light")
        self.assertEqual(normalize_theme(None), "light")
        colors = palette("dark")
        colors["bg"] = "#000000"
        self.assertNotEqual(THEMES["dark"]["bg"], "#000000")


class TestLayoutHelpers(unittest.TestCase):
    def test_layout_mode_breakpoints(self):
        self.assertEqual(layout_mode(800), "narrow")
        self.assertEqual(layout_mode(NARROW_WIDTH - 1), "narrow")
        self.assertEqual(layout_mode(NARROW_WIDTH), "regular")
        self.assertEqual(layout_mode(1280), "regular")
        self.assertEqual(layout_mode(WIDE_WIDTH), "wide")
        self.assertEqual(layout_mode(1600), "wide")
        self.assertEqual(layout_mode("junk"), "regular")

    def test_font_scale_clamp_and_sizes(self):
        self.assertEqual(clamp_font_scale(0.1), FONT_SCALE_MIN)
        self.assertEqual(clamp_font_scale(9), FONT_SCALE_MAX)
        self.assertEqual(clamp_font_scale("junk"), 1.0)
        self.assertEqual(scaled_font_size(10, 1.0), 10)
        self.assertGreater(scaled_font_size(10, 1.4), 10)
        self.assertLess(scaled_font_size(10, 0.85), 10)

    def test_avatar_scales_with_width(self):
        self.assertLess(avatar_size_for_width(160, 800), 160)
        self.assertEqual(avatar_size_for_width(160, 1280), 160)
        self.assertGreater(avatar_size_for_width(160, 1600), 160)
        self.assertGreaterEqual(avatar_size_for_width(54, 800), 40)

    def test_min_window_fits_smallest_smoke_size(self):
        self.assertLessEqual(MIN_WINDOW_SIZE[0], 800)
        self.assertLessEqual(MIN_WINDOW_SIZE[1], 600)

    def test_sanitize_geometry(self):
        self.assertEqual(sanitize_geometry("1280x800+10+20"),
                         "1280x800+10+20")
        self.assertEqual(sanitize_geometry("1280x800"), "1280x800")
        self.assertEqual(sanitize_geometry("100x100+0+0"),
                         f"{MIN_WINDOW_SIZE[0]}x{MIN_WINDOW_SIZE[1]}+0+0")
        self.assertEqual(sanitize_geometry("1280x800-5+7"),
                         "1280x800-5+7")
        for bad in ("", None, "junk", "1280", "x800", "1280x800+"):
            self.assertIsNone(sanitize_geometry(bad), bad)

    def test_dpi_awareness_noop_off_windows(self):
        if sys.platform != "win32":
            self.assertFalse(enable_dpi_awareness())

    def test_reduced_motion_env(self):
        self.assertTrue(reduced_motion_env({"JARVIS_REDUCED_MOTION": "1"}))
        self.assertFalse(reduced_motion_env({}))
        self.assertFalse(
            reduced_motion_env({"JARVIS_REDUCED_MOTION": "off"}))


class TestUiStateStore(unittest.TestCase):
    def test_roundtrip_panels_theme_font_geometry_sash(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ui_state.json"
            store = UiStateStore(path)
            self.assertEqual(store.theme, "light")
            self.assertTrue(store.panel_expanded("a.b", True))
            self.assertFalse(store.panel_expanded("a.c", False))
            store.set_panel_expanded("a.b", False)
            store.set_theme("dark")
            store.set_font_scale(1.3)
            store.set_window_geometry("1280x800+5+6")
            store.set_sash_position("main", 432)
            again = UiStateStore(path)
            self.assertFalse(again.panel_expanded("a.b", True))
            self.assertEqual(again.theme, "dark")
            self.assertEqual(again.font_scale, 1.3)
            self.assertEqual(again.window_geometry, "1280x800+5+6")
            self.assertEqual(again.sash_position("main"), 432)
            self.assertIsNone(again.sash_position("missing"))
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(raw["panels"]["a.b"], False)

    def test_corrupt_state_falls_back_to_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ui_state.json"
            path.write_text("{not json", encoding="utf-8")
            store = UiStateStore(path)
            self.assertEqual(store.theme, "light")
            self.assertEqual(store.font_scale, 1.0)
            self.assertIsNone(store.window_geometry)
            store.set_theme("dark")  # saving still works afterwards
            self.assertEqual(UiStateStore(path).theme, "dark")

    def test_invalid_values_are_clamped(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = UiStateStore(Path(tmp) / "ui.json")
            self.assertEqual(store.set_theme("neon"), "light")
            self.assertEqual(store.set_font_scale(99), FONT_SCALE_MAX)
            store.set_window_geometry("junk")
            self.assertIsNone(store.window_geometry)

    def test_default_path_honours_env(self):
        with mock.patch.dict(os.environ,
                             {"JARVIS_UI_STATE": "/tmp/x/ui.json"}):
            self.assertEqual(default_ui_state_path(),
                             Path("/tmp/x/ui.json"))
        env = {k: v for k, v in os.environ.items()
               if k != "JARVIS_UI_STATE"}
        env["JARVIS_HOME"] = "/tmp/jhome"
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(default_ui_state_path(),
                             Path("/tmp/jhome/ui_state.json"))


class TestHeadlessImport(unittest.TestCase):
    def test_ui_components_and_gui_import_without_tkinter(self):
        code = ("import sys; import jarvis.ui_components; "
                "import jarvis.gui; "
                "assert 'tkinter' not in sys.modules, 'tkinter imported'")
        result = subprocess.run([sys.executable, "-c", code], cwd=REPO,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_help_sections_topics(self):
        from jarvis.gui import help_sections

        sections = help_sections()
        self.assertGreaterEqual(len(sections), 4)
        titles = [title for title, _body in sections]
        self.assertTrue(any("সেটআপ" in t for t in titles))
        self.assertTrue(any("ক্যালিব্রেশন" in t for t in titles))
        for _title, body in sections:
            self.assertTrue(body.strip())


@unittest.skipUnless(HAS_DISPLAY, "needs a display (run under Xvfb)")
class TestCollapsiblePanel(unittest.TestCase):
    def setUp(self):
        import tkinter as tk

        self.tk = tk
        self.root = tk.Tk()
        self.root.geometry("900x700")
        self.tmp = tempfile.TemporaryDirectory()
        self.store = UiStateStore(Path(self.tmp.name) / "ui.json")

    def tearDown(self):
        self.root.destroy()
        self.tmp.cleanup()

    def _panel(self, **kwargs):
        from tkinter import ttk

        from jarvis.ui_components import CollapsiblePanel

        panel = CollapsiblePanel(self.root, "বিভাগ / Section", **kwargs)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel.body, text="content").pack()
        self.root.update()
        return panel

    def test_toggle_indicator_and_body_visibility(self):
        panel = self._panel(key="t.one", store=self.store)
        self.assertTrue(panel.expanded)
        self.assertEqual(panel.indicator.cget("text"), "▼")
        self.assertTrue(panel.body.winfo_ismapped())
        panel.toggle()
        self.root.update()
        self.assertFalse(panel.expanded)
        self.assertEqual(panel.indicator.cget("text"), "▲")
        self.assertFalse(panel.body.winfo_ismapped())
        panel.expand()
        self.root.update()
        self.assertTrue(panel.body.winfo_ismapped())

    def test_header_click_toggles(self):
        panel = self._panel()
        panel.header.event_generate("<Button-1>")
        self.root.update()
        self.assertFalse(panel.expanded)
        panel.title_label.event_generate("<Button-1>")
        self.root.update()
        self.assertTrue(panel.expanded)

    def test_keyboard_enter_and_space_toggle(self):
        panel = self._panel()
        self.assertEqual(str(panel.header.cget("takefocus")), "1")
        panel.header.focus_force()  # no WM under Xvfb: force focus
        self.root.update()
        self.assertIs(self.root.focus_get(), panel.header)
        panel.header.event_generate("<KeyPress>", keysym="Return",
                                    when="now")
        self.root.update()
        self.assertFalse(panel.expanded)
        panel.header.event_generate("<KeyPress>", keysym="space",
                                    when="now")
        self.root.update()
        self.assertTrue(panel.expanded)

    def test_state_persists_across_recreate(self):
        panel = self._panel(key="t.persist", store=self.store,
                            expanded=True)
        panel.collapse()
        panel.frame.destroy()
        again = self._panel(key="t.persist", store=self.store,
                            expanded=True)  # stored False wins
        self.assertFalse(again.expanded)
        raw = json.loads((Path(self.tmp.name) / "ui.json")
                         .read_text(encoding="utf-8"))
        self.assertEqual(raw["panels"]["t.persist"], False)

    def test_expand_collapse_all_and_toolbar(self):
        panels = [self._panel(key=f"t.{i}", store=self.store)
                  for i in range(3)]
        self.assertEqual(collapse_all(panels), 3)
        self.assertTrue(all(not p.expanded for p in panels))
        self.assertEqual(expand_all(panels), 3)
        self.assertTrue(all(p.expanded for p in panels))
        group = PanelGroup("t")
        for panel in panels:
            group.add(panel)
        bar = group.toolbar(self.root)
        bar.pack()
        buttons = [w for w in bar.winfo_children()
                   if w.winfo_class() == "TButton"]
        self.assertEqual(len(buttons), 2)
        buttons[1].invoke()  # collapse all
        self.assertTrue(all(not p.expanded for p in panels))
        buttons[0].invoke()  # expand all
        self.assertTrue(all(p.expanded for p in panels))

    def test_animation_completes_and_reduced_motion_is_instant(self):
        panel = self._panel(animate=True, reduced_motion=False)
        panel.collapse()
        self.assertFalse(panel.expanded)
        pump(self.root, 0.4)
        self.assertFalse(panel.body.winfo_ismapped())
        panel.expand()
        pump(self.root, 0.4)
        self.assertTrue(panel.body.winfo_ismapped())
        still = self._panel(animate=True, reduced_motion=True)
        still.collapse()
        self.root.update()
        self.assertFalse(still.body.winfo_ismapped())

    def test_apply_theme_and_font(self):
        panel = self._panel(theme="light")
        light_bg = panel.header.cget("background")
        panel.apply_theme("dark", font_scale=1.3)
        self.assertNotEqual(panel.header.cget("background"), light_bg)
        self.assertEqual(panel.header.cget("background"),
                         palette("dark")["panel_header_bg"])


@unittest.skipUnless(HAS_DISPLAY, "needs a display (run under Xvfb)")
class TestScrollableAndTree(unittest.TestCase):
    def setUp(self):
        import tkinter as tk

        self.root = tk.Tk()
        self.root.geometry("700x400")

    def tearDown(self):
        self.root.destroy()

    def test_scrollable_frame_scrolls_tall_content(self):
        from tkinter import ttk

        from jarvis.ui_components import ScrollableFrame

        scrollable = ScrollableFrame(self.root)
        scrollable.pack(fill="both", expand=True)
        for i in range(60):
            ttk.Label(scrollable.inner, text=f"row {i}").pack(anchor="w")
        pump(self.root, 0.2)
        region = scrollable.canvas.cget("scrollregion").split()
        self.assertGreater(int(float(region[3])),
                           scrollable.canvas.winfo_height())
        scrollable.canvas.yview_moveto(1.0)
        self.root.update()
        self.assertGreater(scrollable.canvas.yview()[0], 0)
        scrollable.apply_theme("dark")
        self.assertEqual(scrollable.canvas.cget("background"),
                         palette("dark")["bg"])

    def test_tree_both_scrollbars_and_resizable_columns(self):
        from tkinter import ttk

        from jarvis.ui_components import add_tree_scrollbars

        holder = ttk.Frame(self.root)
        holder.pack(fill="both", expand=True)
        tree = ttk.Treeview(holder, columns=("a", "b"), show="headings")
        add_tree_scrollbars(holder, tree,
                            columns=[("a", "A", 200, True),
                                     ("b", "B", 120, False)])
        self.root.update()
        self.assertTrue(tree.cget("yscrollcommand"))
        self.assertTrue(tree.cget("xscrollcommand"))
        self.assertEqual(int(tree.column("a", "minwidth")), 48)
        self.assertEqual(int(tree.column("b", "width")), 120)


@unittest.skipUnless(HAS_DISPLAY, "needs a display (run under Xvfb)")
class TestGuiResponsiveSmoke(unittest.TestCase):
    def _make_app(self, tmp, size=None):
        import tkinter as tk

        from jarvis.config import Settings
        from jarvis.gui import JarvisGui

        root = tk.Tk()
        app = JarvisGui(root, settings=Settings.from_env(env={}),
                        store_path=Path(tmp) / "t.db",
                        ui_state_path=Path(tmp) / "ui.json")
        if size:
            root.geometry(size)
        pump(root, 0.25)
        return root, app

    def test_gui_at_multiple_sizes(self):
        expected_mode = {"800x600": "narrow", "1280x800": "regular",
                         "1600x900": "wide"}
        for size, mode in expected_mode.items():
            with self.subTest(size=size), \
                    tempfile.TemporaryDirectory() as tmp:
                root, app = self._make_app(tmp, size)
                try:
                    width, height = (int(v) for v in size.split("x"))
                    self.assertEqual(root.winfo_width(), width)
                    self.assertEqual(root.winfo_height(), height)
                    self.assertEqual(app._layout_mode, mode)
                    self.assertEqual(app.notebook.index("end"), 9)
                    # Every tab has collapsible sections.
                    for tab in ("dashboard", "chat", "data_entry",
                                "calibration", "settings", "memory",
                                "reminders", "reports", "help"):
                        self.assertGreaterEqual(
                            len(app.panels[tab].panels), 2, tab)
                    self.assertGreaterEqual(
                        sum(len(g.panels) for g in app.panels.values()),
                        30)
                    # Visit every tab, collapse + expand everything.
                    for index in range(app.notebook.index("end")):
                        app.notebook.select(index)
                        root.update()
                    for group in app.panels.values():
                        group.collapse_all()
                    pump(root, 0.4)
                    self.assertTrue(all(
                        not p.expanded
                        for g in app.panels.values() for p in g.panels))
                    for group in app.panels.values():
                        group.expand_all()
                    pump(root, 0.4)
                    self.assertTrue(all(
                        p.expanded
                        for g in app.panels.values() for p in g.panels))
                    # Avatar adapts; header status hides when narrow.
                    dashboard = app.avatars["dashboard"]
                    if mode == "narrow":
                        self.assertLess(dashboard.size,
                                        app.settings.avatar_size)
                        self.assertFalse(
                            app.header_status.winfo_ismapped())
                    else:
                        self.assertGreaterEqual(
                            dashboard.size, app.settings.avatar_size)
                finally:
                    app._on_close()

    def test_theme_font_geometry_and_panels_persist(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, app = self._make_app(tmp, "1024x700")
            app.set_theme("dark")
            app.set_font_scale(1.2)
            app.panels["dashboard"].panels[0].collapse()
            pump(root, 0.3)
            app._on_close()
            raw = json.loads((Path(tmp) / "ui.json")
                             .read_text(encoding="utf-8"))
            self.assertEqual(raw["theme"], "dark")
            self.assertEqual(raw["font_scale"], 1.2)
            self.assertTrue(raw["window_geometry"].startswith("1024x700"))
            self.assertIn("main", raw["sashes"])
            root2, app2 = self._make_app(tmp)
            try:
                self.assertEqual(app2.theme_name, "dark")
                self.assertEqual(app2.font_scale, 1.2)
                self.assertEqual(root2.winfo_width(), 1024)
                self.assertFalse(
                    app2.panels["dashboard"].panels[0].expanded)
                app2.toggle_theme()
                self.assertEqual(app2.theme_name, "light")
                app2.adjust_font(1)
                self.assertEqual(app2.font_scale, 1.3)
            finally:
                app2._on_close()

    def test_data_entry_still_loads_and_previews(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, app = self._make_app(tmp, "1280x800")
            try:
                app.source_var.set(str(REPO / "samples" / "sample.csv"))
                app._load_source()
                pump(root, 0.3)
                self.assertEqual(len(app.records), 3)
                self.assertEqual(len(app.preview.get_children()), 3)
                self.assertTrue(app.preview_panel.expanded)
                self.assertTrue(app.preview.cget("xscrollcommand"))
                self.assertTrue(app.preview.cget("yscrollcommand"))
                # Validation/plan/log sections exist and auto-expand
                # hooks are wired (expand without error).
                app.validation_panel.expand()
                app.plan_panel.expand()
                app.entry_log_panel.expand()
                pump(root, 0.3)
                self.assertIn("GUI started", app.entry_log_text.get(
                    "1.0", "end"))
            finally:
                app._on_close()


if __name__ == "__main__":
    unittest.main()
