"""Reusable responsive-UI components for the JARVIS desktop GUI.

Headless-safe: importing this module never imports Tkinter.  The widget
classes (:class:`CollapsiblePanel`, :class:`ScrollableFrame`) import
Tkinter lazily inside ``__init__`` so the pure helpers (spacing scale,
theme palettes, layout breakpoints, :class:`UiStateStore` persistence)
stay unit-testable without a display.

Persisted UI state (panel expand/collapse, theme, font scale, window
geometry, paned-window sash positions) lives in one JSON file:
``$JARVIS_UI_STATE`` if set, else ``$JARVIS_HOME/ui_state.json``, else
``~/.jarvis/ui_state.json`` (same data dir as the rest of JARVIS).
Writes are atomic (temp file + ``os.replace``) and every read/write
failure is swallowed into defaults — a corrupt state file must never
stop the GUI from starting.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable, Iterable

__all__ = [
    "SPACING", "THEMES", "THEME_NAMES", "DEFAULT_THEME",
    "NARROW_WIDTH", "WIDE_WIDTH", "MIN_WINDOW_SIZE",
    "FONT_SCALE_MIN", "FONT_SCALE_MAX", "FONT_SCALE_STEP",
    "layout_mode", "is_narrow", "clamp_font_scale", "scaled_font_size",
    "avatar_size_for_width", "palette", "normalize_theme",
    "default_ui_state_path", "UiStateStore",
    "sanitize_geometry", "enable_dpi_awareness", "reduced_motion_env",
    "CollapsiblePanel", "ScrollableFrame", "PanelGroup",
    "expand_all", "collapse_all", "add_tree_scrollbars",
]

# --------------------------------------------------------------------------
# Spacing scale (px) — every margin/padding in the GUI comes from here.
# --------------------------------------------------------------------------
SPACING: dict[str, int] = {
    "none": 0, "xs": 2, "sm": 4, "md": 8, "lg": 12, "xl": 16, "xxl": 24,
}

# Layout breakpoints (window width in px).
NARROW_WIDTH = 900    # below: stack panels, shrink avatar, hide extras
WIDE_WIDTH = 1400     # at/above: roomy layout
MIN_WINDOW_SIZE = (800, 560)

FONT_SCALE_MIN = 0.85
FONT_SCALE_MAX = 1.40
FONT_SCALE_STEP = 0.10
BASE_FONT_SIZE = 10


def layout_mode(width: int | float) -> str:
    """``"narrow"`` / ``"regular"`` / ``"wide"`` for a window width."""
    try:
        width = float(width)
    except (TypeError, ValueError):
        return "regular"
    if width < NARROW_WIDTH:
        return "narrow"
    if width >= WIDE_WIDTH:
        return "wide"
    return "regular"


def is_narrow(width: int | float) -> bool:
    return layout_mode(width) == "narrow"


def clamp_font_scale(scale: Any) -> float:
    try:
        value = float(scale)
    except (TypeError, ValueError):
        return 1.0
    return round(min(FONT_SCALE_MAX, max(FONT_SCALE_MIN, value)), 2)


def scaled_font_size(base: int, scale: Any) -> int:
    return max(7, int(round(base * clamp_font_scale(scale))))


def avatar_size_for_width(base: int, width: int | float) -> int:
    """Avatar px size adapted to the window width (never below 40)."""
    mode = layout_mode(width)
    factor = {"narrow": 0.62, "regular": 1.0, "wide": 1.12}[mode]
    return max(40, int(round(base * factor)))


# --------------------------------------------------------------------------
# Theme palettes
# --------------------------------------------------------------------------
THEMES: dict[str, dict[str, str]] = {
    "light": {
        "bg": "#f2f5f9", "surface": "#ffffff", "surface_alt": "#e8eef5",
        "text": "#17222e", "muted": "#5a6b7c", "border": "#c3d0dd",
        "accent": "#1f5fa8", "accent_text": "#ffffff",
        "header_bg": "#1f3a5f", "header_text": "#ffffff",
        "header_sub": "#d7e3f4",
        "hero_bg": "#0b1626", "hero_text": "#e8f6ff",
        "hero_sub": "#9fd8e8",
        "panel_header_bg": "#dde7f1", "panel_header_text": "#17324f",
        "panel_header_hover": "#cddcee",
        "entry_bg": "#ffffff", "selection_bg": "#bcd6f2",
        "warn": "#b00020", "focus": "#1f5fa8",
        "tree_alt": "#eef3f8",
    },
    "dark": {
        "bg": "#10161f", "surface": "#182130", "surface_alt": "#1f2b3d",
        "text": "#e6eef7", "muted": "#9db2c6", "border": "#33465c",
        "accent": "#4da3e8", "accent_text": "#08121f",
        "header_bg": "#0b1626", "header_text": "#e8f6ff",
        "header_sub": "#9fd8e8",
        "hero_bg": "#0b1626", "hero_text": "#e8f6ff",
        "hero_sub": "#9fd8e8",
        "panel_header_bg": "#22344c", "panel_header_text": "#dcebf8",
        "panel_header_hover": "#2b425f",
        "entry_bg": "#121c29", "selection_bg": "#2b4d75",
        "warn": "#ff8a80", "focus": "#7db9ec",
        "tree_alt": "#1c2839",
    },
}
THEME_NAMES = tuple(THEMES)
DEFAULT_THEME = "light"


def normalize_theme(name: Any) -> str:
    name = str(name or "").strip().lower()
    return name if name in THEMES else DEFAULT_THEME


def palette(name: Any = DEFAULT_THEME) -> dict[str, str]:
    """A copy of the palette for ``name`` (falls back to light)."""
    return dict(THEMES[normalize_theme(name)])


# --------------------------------------------------------------------------
# Persisted UI state
# --------------------------------------------------------------------------
def default_ui_state_path() -> Path:
    override = os.environ.get("JARVIS_UI_STATE", "").strip()
    if override:
        return Path(override).expanduser()
    home = os.environ.get("JARVIS_HOME", "").strip()
    base = Path(home).expanduser() if home else Path.home() / ".jarvis"
    return base / "ui_state.json"


_GEOMETRY_RE = re.compile(
    r"^(\d+)x(\d+)(?:([+-]\d+)([+-]\d+))?$")


def sanitize_geometry(value: Any,
                      min_size: tuple[int, int] = MIN_WINDOW_SIZE,
                      max_size: tuple[int, int] = (7680, 4320)) -> str | None:
    """Validate a Tk geometry string; clamp size, drop absurd offsets.

    Returns ``"WxH+X+Y"`` / ``"WxH"`` or ``None`` when unusable.
    """
    match = _GEOMETRY_RE.match(str(value or "").strip())
    if not match:
        return None
    width = min(max_size[0], max(min_size[0], int(match.group(1))))
    height = min(max_size[1], max(min_size[1], int(match.group(2))))
    if match.group(3) is None:
        return f"{width}x{height}"
    x, y = int(match.group(3)), int(match.group(4))
    if not (-max_size[0] <= x <= max_size[0]
            and -max_size[1] <= y <= max_size[1]):
        return f"{width}x{height}"
    return f"{width}x{height}{x:+d}{y:+d}"


class UiStateStore:
    """JSON-backed UI preferences with atomic, failure-proof saves."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path).expanduser() if path \
            else default_ui_state_path()
        self.data: dict[str, Any] = {}
        self.load()

    def load(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.data = raw if isinstance(raw, dict) else {}
        except Exception:
            self.data = {}
        return self.data

    def save(self) -> bool:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False,
                                      indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
            return True
        except Exception:
            return False

    # -- generic -----------------------------------------------------------
    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def set(self, key: str, value: Any, *, save: bool = True) -> None:
        self.data[key] = value
        if save:
            self.save()

    # -- panels -------------------------------------------------------------
    def panel_expanded(self, key: str, default: bool = True) -> bool:
        panels = self.data.get("panels")
        if isinstance(panels, dict) and key in panels:
            return bool(panels[key])
        return bool(default)

    def set_panel_expanded(self, key: str, expanded: bool) -> None:
        panels = self.data.get("panels")
        if not isinstance(panels, dict):
            panels = {}
            self.data["panels"] = panels
        panels[key] = bool(expanded)
        self.save()

    # -- theme / font ---------------------------------------------------------
    @property
    def theme(self) -> str:
        return normalize_theme(self.data.get("theme"))

    def set_theme(self, name: str) -> str:
        self.set("theme", normalize_theme(name))
        return self.theme

    @property
    def font_scale(self) -> float:
        return clamp_font_scale(self.data.get("font_scale", 1.0))

    def set_font_scale(self, scale: Any) -> float:
        self.set("font_scale", clamp_font_scale(scale))
        return self.font_scale

    # -- window / sashes --------------------------------------------------------
    @property
    def window_geometry(self) -> str | None:
        return sanitize_geometry(self.data.get("window_geometry"))

    def set_window_geometry(self, geometry: str) -> None:
        clean = sanitize_geometry(geometry)
        if clean:
            self.set("window_geometry", clean)

    def sash_position(self, key: str) -> int | None:
        sashes = self.data.get("sashes")
        if isinstance(sashes, dict):
            try:
                value = int(sashes[key])
            except (KeyError, TypeError, ValueError):
                return None
            return value if 0 < value < 10000 else None
        return None

    def set_sash_position(self, key: str, position: int) -> None:
        sashes = self.data.get("sashes")
        if not isinstance(sashes, dict):
            sashes = {}
            self.data["sashes"] = sashes
        try:
            sashes[key] = int(position)
        except (TypeError, ValueError):
            return
        self.save()


# --------------------------------------------------------------------------
# Platform helpers
# --------------------------------------------------------------------------
def enable_dpi_awareness() -> bool:
    """Opt into per-monitor DPI awareness on Windows (guarded no-op
    elsewhere).  Call before creating the Tk root so text stays crisp
    on scaled displays.  Returns True when a Windows API succeeded."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        try:  # Windows 8.1+: PROCESS_PER_MONITOR_DPI_AWARE = 2
            result = ctypes.windll.shcore.SetProcessDpiAwareness(2)
            if result == 0:
                return True
        except Exception:
            pass
        try:  # older Windows fallback
            return bool(ctypes.windll.user32.SetProcessDPIAware())
        except Exception:
            return False
    except Exception:
        return False


def reduced_motion_env(env: Any = None) -> bool:
    env = os.environ if env is None else env
    return str(env.get("JARVIS_REDUCED_MOTION", "")).strip().lower() \
        in ("1", "true", "yes", "on")


# --------------------------------------------------------------------------
# CollapsiblePanel
# --------------------------------------------------------------------------
class CollapsiblePanel:
    """A titled section whose body expands/collapses from its header.

    - Header click (or keyboard focus + Enter/Space) toggles; the
      indicator shows ▼ expanded / ▲ collapsed.
    - ``key`` + ``store`` (:class:`UiStateStore`) persist the state;
      a stored value wins over the ``expanded`` default.
    - ``animate=True`` gives a short height animation, skipped when
      ``reduced_motion`` is set (or the panel is not mapped yet).
    - Use ``panel.body`` as the parent for content and pack/grid the
      panel itself via :meth:`pack` / :meth:`grid`.
    """

    INDICATOR_EXPANDED = "▼"
    INDICATOR_COLLAPSED = "▲"

    def __init__(self, parent: Any, title: str, *,
                 key: str | None = None,
                 expanded: bool = True,
                 store: UiStateStore | None = None,
                 theme: str = DEFAULT_THEME,
                 font_scale: float = 1.0,
                 animate: bool = False,
                 reduced_motion: bool = False,
                 body_fill: str = "both",
                 body_expand: bool = False,
                 on_toggle: Callable[["CollapsiblePanel"], None] | None
                 = None):
        import tkinter as tk
        from tkinter import ttk

        self.tk, self.ttk = tk, ttk
        self.title = title
        self.key = key
        self.store = store
        self.animate = bool(animate)
        self.reduced_motion = bool(reduced_motion)
        self.body_fill = body_fill
        self.body_expand = bool(body_expand)
        self.on_toggle = on_toggle
        self._font_scale = clamp_font_scale(font_scale)
        self._after_id: str | None = None
        self._animating = False
        if key and store is not None:
            expanded = store.panel_expanded(key, expanded)
        self.expanded = bool(expanded)

        colors = palette(theme)
        self.frame = ttk.Frame(parent)
        self.frame.columnconfigure(0, weight=1)
        self.frame.rowconfigure(1, weight=1 if body_expand else 0)

        self.header = tk.Frame(
            self.frame, background=colors["panel_header_bg"],
            highlightthickness=1, highlightbackground=colors["border"],
            highlightcolor=colors["focus"], takefocus=1, cursor="hand2")
        self.header.grid(row=0, column=0, sticky="ew")
        self.header.columnconfigure(1, weight=1)
        font = ("Segoe UI", scaled_font_size(10, self._font_scale), "bold")
        self.indicator = tk.Label(
            self.header, text=self._indicator_text(), font=font,
            background=colors["panel_header_bg"],
            foreground=colors["panel_header_text"], cursor="hand2")
        self.indicator.grid(row=0, column=0, sticky="w",
                            padx=(SPACING["md"], SPACING["sm"]),
                            pady=SPACING["sm"])
        self.title_label = tk.Label(
            self.header, text=title, font=font, anchor="w",
            background=colors["panel_header_bg"],
            foreground=colors["panel_header_text"], cursor="hand2")
        self.title_label.grid(row=0, column=1, sticky="ew",
                              pady=SPACING["sm"])
        for widget in (self.header, self.indicator, self.title_label):
            widget.bind("<Button-1>", self._on_header_click)
            widget.bind("<Enter>", self._on_hover)
            widget.bind("<Leave>", self._on_leave)
        self.header.bind("<Return>", self._on_key_toggle)
        self.header.bind("<space>", self._on_key_toggle)
        self.header.bind("<KP_Enter>", self._on_key_toggle)

        self.body = ttk.Frame(self.frame, padding=SPACING["sm"])
        self.body.columnconfigure(0, weight=1)
        if self.expanded:
            self._show_body()
        self._colors = colors

    # -- geometry delegates -------------------------------------------------
    def pack(self, **kwargs: Any) -> "CollapsiblePanel":
        self.frame.pack(**kwargs)
        return self

    def grid(self, **kwargs: Any) -> "CollapsiblePanel":
        self.frame.grid(**kwargs)
        return self

    def pack_forget(self) -> None:
        self.frame.pack_forget()

    # -- state ---------------------------------------------------------------
    def _indicator_text(self) -> str:
        return self.INDICATOR_EXPANDED if self.expanded \
            else self.INDICATOR_COLLAPSED

    def _show_body(self) -> None:
        self.body.grid(row=1, column=0, sticky="nsew")

    def _hide_body(self) -> None:
        self.body.grid_remove()

    def is_body_visible(self) -> bool:
        try:
            return bool(self.body.winfo_ismapped())
        except Exception:
            return False

    def set_expanded(self, expanded: bool, *, persist: bool = True,
                     animate: bool | None = None) -> bool:
        expanded = bool(expanded)
        if expanded == self.expanded and not self._animating:
            self.indicator.configure(text=self._indicator_text())
            return self.expanded
        self.expanded = expanded
        self.indicator.configure(text=self._indicator_text())
        if persist and self.key and self.store is not None:
            self.store.set_panel_expanded(self.key, expanded)
        use_animation = self.animate if animate is None else bool(animate)
        if use_animation and not self.reduced_motion \
                and self._can_animate():
            self._animate(expanded)
        else:
            self._cancel_animation()
            if expanded:
                self.body.configure(height=0)
                self.body.grid_propagate(True)
                self._show_body()
            else:
                self._hide_body()
        if self.on_toggle is not None:
            try:
                self.on_toggle(self)
            except Exception:
                pass
        return self.expanded

    def toggle(self) -> bool:
        return self.set_expanded(not self.expanded)

    def expand(self) -> bool:
        return self.set_expanded(True)

    def collapse(self) -> bool:
        return self.set_expanded(False)

    # -- events ---------------------------------------------------------------
    def _on_header_click(self, _event: Any = None) -> None:
        try:
            self.header.focus_set()
        except Exception:
            pass
        self.toggle()

    def _on_key_toggle(self, _event: Any = None) -> str:
        self.toggle()
        return "break"

    def _on_hover(self, _event: Any = None) -> None:
        self._paint_header(self._colors["panel_header_hover"])

    def _on_leave(self, _event: Any = None) -> None:
        self._paint_header(self._colors["panel_header_bg"])

    def _paint_header(self, background: str) -> None:
        for widget in (self.header, self.indicator, self.title_label):
            try:
                widget.configure(background=background)
            except Exception:
                pass

    # -- animation --------------------------------------------------------------
    def _can_animate(self) -> bool:
        try:
            return bool(self.frame.winfo_ismapped()
                        and self.frame.winfo_width() > 1)
        except Exception:
            return False

    def _cancel_animation(self) -> None:
        if self._after_id:
            try:
                self.frame.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        self._animating = False

    def _animate(self, expanding: bool) -> None:
        """Short height ramp (~6 frames); final state is exact."""
        self._cancel_animation()
        try:
            if expanding:
                self._show_body()
                self.body.update_idletasks()
                target = max(1, self.body.winfo_reqheight())
                start = 0
            else:
                start = max(1, self.body.winfo_height())
                target = 0
        except Exception:
            if expanding:
                self._show_body()
            else:
                self._hide_body()
            return
        self.body.grid_propagate(False)
        self.body.configure(height=start)
        steps = 6
        self._animating = True

        def step(index: int) -> None:
            self._after_id = None
            try:
                if not self.frame.winfo_exists():
                    return
            except Exception:
                return
            if index >= steps:
                self._animating = False
                self.body.grid_propagate(True)
                self.body.configure(height=0)
                if not expanding:
                    self._hide_body()
                return
            height = int(start + (target - start) * (index + 1) / steps)
            self.body.configure(height=max(0, height))
            self._after_id = self.frame.after(16, lambda: step(index + 1))

        self._after_id = self.frame.after(16, lambda: step(0))

    # -- theming ------------------------------------------------------------------
    def apply_theme(self, theme: str, font_scale: float | None = None) \
            -> None:
        self._colors = palette(theme)
        if font_scale is not None:
            self._font_scale = clamp_font_scale(font_scale)
        font = ("Segoe UI", scaled_font_size(10, self._font_scale), "bold")
        self.header.configure(
            background=self._colors["panel_header_bg"],
            highlightbackground=self._colors["border"],
            highlightcolor=self._colors["focus"])
        for widget in (self.indicator, self.title_label):
            widget.configure(
                background=self._colors["panel_header_bg"],
                foreground=self._colors["panel_header_text"], font=font)


def expand_all(panels: Iterable[CollapsiblePanel]) -> int:
    count = 0
    for panel in panels:
        panel.expand()
        count += 1
    return count


def collapse_all(panels: Iterable[CollapsiblePanel]) -> int:
    count = 0
    for panel in panels:
        panel.collapse()
        count += 1
    return count


class PanelGroup:
    """Registry of one tab's panels + an expand/collapse-all toolbar."""

    def __init__(self, name: str = ""):
        self.name = name
        self.panels: list[CollapsiblePanel] = []

    def add(self, panel: CollapsiblePanel) -> CollapsiblePanel:
        self.panels.append(panel)
        return panel

    def expand_all(self) -> int:
        return expand_all(self.panels)

    def collapse_all(self) -> int:
        return collapse_all(self.panels)

    def toolbar(self, parent: Any, *, expand_text: str = "সব খুলুন / "
                "Expand all", collapse_text: str = "সব বন্ধ করুন / "
                "Collapse all") -> Any:
        from tkinter import ttk

        bar = ttk.Frame(parent)
        ttk.Button(bar, text=expand_text,
                   command=self.expand_all).pack(
                       side="left", padx=(0, SPACING["sm"]))
        ttk.Button(bar, text=collapse_text,
                   command=self.collapse_all).pack(side="left")
        return bar


# --------------------------------------------------------------------------
# ScrollableFrame
# --------------------------------------------------------------------------
class ScrollableFrame:
    """Vertically (optionally horizontally) scrollable content area.

    ``.frame`` is packed/gridded by the caller; children go in
    ``.inner``.  The inner frame is stretched to at least the canvas
    size so ``expand``-style children still fill the viewport, and
    grows beyond it (with scrollbars) when content is taller/wider.
    Mouse-wheel scrolling is active while the pointer is inside,
    except over Text/Treeview/Listbox widgets which scroll natively.
    """

    _NATIVE_SCROLL_CLASSES = ("Text", "Treeview", "Listbox", "Canvas")

    def __init__(self, parent: Any, *, horizontal: bool = False,
                 theme: str = DEFAULT_THEME):
        import tkinter as tk
        from tkinter import ttk

        self.tk, self.ttk = tk, ttk
        self.horizontal = bool(horizontal)
        colors = palette(theme)
        self.frame = ttk.Frame(parent)
        self.frame.rowconfigure(0, weight=1)
        self.frame.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(
            self.frame, highlightthickness=0, bd=0,
            background=colors["bg"])
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vscroll = ttk.Scrollbar(
            self.frame, orient="vertical", command=self.canvas.yview)
        self.vscroll.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=self.vscroll.set)
        self.hscroll = None
        if horizontal:
            self.hscroll = ttk.Scrollbar(
                self.frame, orient="horizontal",
                command=self.canvas.xview)
            self.hscroll.grid(row=1, column=0, sticky="ew")
            self.canvas.configure(xscrollcommand=self.hscroll.set)
        self.inner = ttk.Frame(self.canvas)
        self.inner.columnconfigure(0, weight=1)
        self._window = self.canvas.create_window(
            (0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._sync)
        self.canvas.bind("<Configure>", self._sync)
        self.frame.bind("<Enter>", self._bind_wheel)
        self.frame.bind("<Leave>", self._unbind_wheel)

    def pack(self, **kwargs: Any) -> "ScrollableFrame":
        self.frame.pack(**kwargs)
        return self

    def grid(self, **kwargs: Any) -> "ScrollableFrame":
        self.frame.grid(**kwargs)
        return self

    def _sync(self, _event: Any = None) -> None:
        try:
            canvas_w = self.canvas.winfo_width()
            canvas_h = self.canvas.winfo_height()
            req_w = self.inner.winfo_reqwidth()
            req_h = self.inner.winfo_reqheight()
        except Exception:
            return
        if canvas_w <= 1 or canvas_h <= 1:
            return
        width = max(canvas_w, req_w) if self.horizontal else canvas_w
        height = max(canvas_h, req_h)
        try:
            self.canvas.itemconfigure(self._window, width=width,
                                      height=height)
            self.canvas.configure(scrollregion=(0, 0, width, height))
        except Exception:
            pass

    def _bind_wheel(self, _event: Any = None) -> None:
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)
        self.canvas.bind_all("<Button-4>", self._on_wheel)
        self.canvas.bind_all("<Button-5>", self._on_wheel)
        self.canvas.bind_all("<Shift-MouseWheel>", self._on_shift_wheel)

    def _unbind_wheel(self, _event: Any = None) -> None:
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>",
                         "<Shift-MouseWheel>"):
            try:
                self.canvas.unbind_all(sequence)
            except Exception:
                pass

    def _wheel_units(self, event: Any) -> int:
        delta = getattr(event, "delta", 0) or 0
        if delta:
            return -1 if delta > 0 else 1
        return -1 if getattr(event, "num", 0) == 4 else 1

    def _native_target(self, event: Any) -> bool:
        try:
            return event.widget.winfo_class() in \
                self._NATIVE_SCROLL_CLASSES
        except Exception:
            return False

    def _on_wheel(self, event: Any) -> None:
        if not self._native_target(event):
            self.canvas.yview_scroll(self._wheel_units(event), "units")

    def _on_shift_wheel(self, event: Any) -> None:
        if self.horizontal and not self._native_target(event):
            self.canvas.xview_scroll(self._wheel_units(event), "units")

    def apply_theme(self, theme: str) -> None:
        try:
            self.canvas.configure(background=palette(theme)["bg"])
        except Exception:
            pass

    def scroll_to_top(self) -> None:
        self.canvas.yview_moveto(0)


def add_tree_scrollbars(parent: Any, tree: Any, *,
                        columns: Iterable[tuple[str, str, int, bool]]
                        = ()) -> Any:
    """Grid ``tree`` into ``parent`` with both scrollbars + weights.

    ``columns`` items are ``(name, title, width, stretch)``; every
    column stays user-resizable (drag the heading divider) with a
    sane minimum width.  Returns the tree.
    """
    from tkinter import ttk

    parent.rowconfigure(0, weight=1)
    parent.columnconfigure(0, weight=1)
    yscroll = ttk.Scrollbar(parent, orient="vertical",
                            command=tree.yview)
    xscroll = ttk.Scrollbar(parent, orient="horizontal",
                            command=tree.xview)
    tree.configure(yscrollcommand=yscroll.set,
                   xscrollcommand=xscroll.set)
    tree.grid(row=0, column=0, sticky="nsew")
    yscroll.grid(row=0, column=1, sticky="ns")
    xscroll.grid(row=1, column=0, sticky="ew")
    for name, title, width, stretch in columns:
        tree.heading(name, text=title)
        tree.column(name, width=width, minwidth=48, stretch=stretch)
    return tree
