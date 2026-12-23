"""JARVIS animated avatar — state machine + Tkinter canvas widget.

The avatar is Jasmin's chosen JARVIS emblem (circular blue/teal rings,
dark centre, glowing cyan core, gold accent).  Animated GIF frame
sequences extracted from the avatar variant videos live in
``jarvis/assets/avatar/`` (idle / waking / connecting / working /
making / milestone); listening / thinking / speaking / success /
error are rendered with canvas effects (waveform bars, orbiting dots,
particle bursts, red pulse) on top of the emblem.

No heavy dependencies: Tkinter Canvas only.  Pillow is used when
present to decode/scale frames; without it the widget falls back to
Tk's own GIF/PNG PhotoImage support, and if the assets are missing
entirely it draws the rings itself — the avatar never breaks the GUI.
"""

from __future__ import annotations

import math
import os
import random
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

STATES = ("idle", "waking", "connecting", "listening", "thinking",
          "speaking", "working", "making", "success", "milestone",
          "error")

# state -> (accent colour, animation speed factor, gif name or None,
#           Bengali label, English label)
STATE_META: dict[str, dict[str, Any]] = {
    "idle":       {"color": "#19c2c8", "speed": 0.6, "gif": "idle",
                   "bn": "প্রস্তুত", "en": "Ready"},
    "waking":     {"color": "#37e0e6", "speed": 1.2, "gif": "waking",
                   "bn": "জেগে উঠছে", "en": "Waking up"},
    "connecting": {"color": "#3a8fe0", "speed": 1.4, "gif": "connecting",
                   "bn": "সংযোগ হচ্ছে", "en": "Connecting"},
    "listening":  {"color": "#2ee6a8", "speed": 1.0, "gif": "idle",
                   "bn": "শুনছি", "en": "Listening"},
    "thinking":   {"color": "#8f7bf0", "speed": 1.6, "gif": "working",
                   "bn": "ভাবছি", "en": "Thinking"},
    "speaking":   {"color": "#19c2c8", "speed": 1.3, "gif": "idle",
                   "bn": "বলছি", "en": "Speaking"},
    "working":    {"color": "#ffb020", "speed": 1.5, "gif": "working",
                   "bn": "কাজ চলছে", "en": "Working"},
    "making":     {"color": "#ffb020", "speed": 1.5, "gif": "making",
                   "bn": "তৈরি করছি", "en": "Making"},
    "success":    {"color": "#2ee66b", "speed": 1.4, "gif": "milestone",
                   "bn": "সফল", "en": "Success"},
    "milestone":  {"color": "#ffd23f", "speed": 1.4, "gif": "milestone",
                   "bn": "অর্জন", "en": "Milestone"},
    "error":      {"color": "#ff4757", "speed": 1.8, "gif": "idle",
                   "bn": "সমস্যা", "en": "Error"},
}

# Transient states return to idle after this many seconds.
AUTO_RETURN = {"success": 3.0, "milestone": 4.0, "error": 4.0,
               "waking": 5.0, "speaking": 6.0}


def asset_dir() -> Path:
    """Avatar asset folder (works from source and PyInstaller exe)."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidate = Path(base) / "jarvis" / "assets" / "avatar"
        if candidate.is_dir():
            return candidate
    return Path(__file__).resolve().parent / "assets" / "avatar"


def asset_path(name: str) -> Path:
    return asset_dir() / name


def assets_present() -> dict[str, bool]:
    folder = asset_dir()
    names = ["avatar.png", "avatar.ico", "idle.gif", "waking.gif",
             "connecting.gif", "working.gif", "making.gif",
             "milestone.gif"]
    return {name: (folder / name).is_file() for name in names}


class AvatarStateMachine:
    """Pure-logic avatar state machine (unit-testable, no Tk)."""

    def __init__(self, initial: str = "idle",
                 clock: Callable[[], float] = time.monotonic):
        if initial not in STATES:
            raise ValueError(f"unknown avatar state: {initial}")
        self.state = initial
        self.previous = initial
        self.history: list[str] = [initial]
        self._clock = clock
        self._entered_at = clock()
        self._listeners: list[Callable[[str, str], None]] = []

    def on_change(self, fn: Callable[[str, str], None]) -> None:
        self._listeners.append(fn)

    def set_state(self, state: str) -> str:
        if state not in STATES:
            raise ValueError(f"unknown avatar state: {state}")
        if state == self.state:
            self._entered_at = self._clock()
            return self.state
        old, self.previous, self.state = self.state, self.state, state
        self._entered_at = self._clock()
        self.history.append(state)
        for fn in list(self._listeners):
            try:
                fn(old, state)
            except Exception:
                pass
        return self.state

    def tick(self) -> str:
        """Auto-return transient states to idle when their time is up."""
        limit = AUTO_RETURN.get(self.state)
        if limit and self._clock() - self._entered_at >= limit:
            return self.set_state("idle")
        return self.state

    @property
    def meta(self) -> dict[str, Any]:
        return STATE_META[self.state]


@dataclass
class AvatarSettings:
    """Persisted avatar preferences (stored in .env via Settings)."""

    enabled: bool = True          # animation on/off
    speed: float = 1.0            # 0.25 .. 3.0
    size: int = 160               # dashboard hero size px
    floating: bool = False        # floating desktop mini-widget
    reduced_motion: bool = False  # accessibility: slow, minimal motion

    def __post_init__(self) -> None:
        try:
            self.speed = min(3.0, max(0.25, float(self.speed)))
        except (TypeError, ValueError):
            self.speed = 1.0
        try:
            self.size = min(320, max(48, int(self.size)))
        except (TypeError, ValueError):
            self.size = 160
        self.enabled = bool(self.enabled)
        self.floating = bool(self.floating)
        self.reduced_motion = bool(self.reduced_motion)

    @classmethod
    def from_env_values(cls, env: Any) -> "AvatarSettings":
        def truthy(name: str, default: bool) -> bool:
            raw = str(env.get(name, "") or "").strip().lower()
            if not raw:
                return default
            return raw in ("1", "true", "yes", "on")

        return cls(
            enabled=truthy("JARVIS_AVATAR_ANIMATION", True),
            speed=env.get("JARVIS_AVATAR_SPEED", 1.0),
            size=env.get("JARVIS_AVATAR_SIZE", 160),
            floating=truthy("JARVIS_AVATAR_FLOATING", False),
            reduced_motion=truthy("JARVIS_AVATAR_REDUCED_MOTION", False),
        )

    def to_env_values(self) -> dict[str, str]:
        return {
            "JARVIS_AVATAR_ANIMATION": "1" if self.enabled else "0",
            "JARVIS_AVATAR_SPEED": str(self.speed),
            "JARVIS_AVATAR_SIZE": str(self.size),
            "JARVIS_AVATAR_FLOATING": "1" if self.floating else "0",
            "JARVIS_AVATAR_REDUCED_MOTION":
                "1" if self.reduced_motion else "0",
        }


def _load_gif_frames(path: Path, size: int) -> list[Any]:
    """Decode GIF frames to Tk PhotoImages (Pillow if available)."""
    frames: list[Any] = []
    try:
        from PIL import Image, ImageTk

        with Image.open(path) as gif:
            index = 0
            while True:
                try:
                    gif.seek(index)
                except EOFError:
                    break
                frame = gif.convert("RGBA").resize(
                    (size, size), Image.LANCZOS)
                frames.append(ImageTk.PhotoImage(frame))
                index += 1
                if index >= 60:
                    break
        return frames
    except Exception:
        pass
    # Tk-native fallback: PhotoImage can read GIF frames by index.
    try:
        import tkinter as tk

        index = 0
        while index < 60:
            try:
                frames.append(tk.PhotoImage(
                    file=str(path), format=f"gif -index {index}"))
            except Exception:
                break
            index += 1
    except Exception:
        return []
    return frames


def _load_static_image(size: int) -> Any | None:
    path = asset_path("avatar.png")
    if not path.is_file():
        return None
    try:
        from PIL import Image, ImageTk

        with Image.open(path) as im:
            return ImageTk.PhotoImage(
                im.convert("RGBA").resize((size, size), Image.LANCZOS))
    except Exception:
        pass
    try:
        import tkinter as tk

        image = tk.PhotoImage(file=str(path))
        factor = max(1, image.width() // max(1, size))
        return image.subsample(factor, factor) if factor > 1 else image
    except Exception:
        return None


class AvatarWidget:
    """Animated JARVIS avatar on a Tkinter Canvas.

    Effects per state: rotating tick ring + pulsing glow + breathing
    scale always; waveform bars for listening/speaking; orbiting dots
    for thinking/connecting; progress arc for working/making (see
    :meth:`set_progress`); particle burst for success/milestone; red
    pulse ring for error.  Pauses when unmapped; honours the
    animation-off and reduced-motion settings.
    """

    def __init__(self, parent: Any, size: int = 160,
                 settings: AvatarSettings | None = None,
                 background: str = "#0b1626",
                 on_click: Callable[[], None] | None = None):
        import tkinter as tk

        self.tk = tk
        self.size = int(size)
        self.settings = settings or AvatarSettings()
        self.machine = AvatarStateMachine()
        self.progress: float | None = None
        self._frame_index = 0
        self._phase = 0.0
        self._particles: list[dict[str, float]] = []
        self._frames_cache: dict[str, list[Any]] = {}
        self._static: Any | None = None
        self._static_loaded = False
        self._after_id: str | None = None
        self._destroyed = False
        self.canvas = tk.Canvas(parent, width=self.size,
                                height=self.size, background=background,
                                highlightthickness=0, bd=0)
        if on_click is not None:
            self.canvas.bind("<Button-1>", lambda _e: on_click())
        self.canvas.bind("<Destroy>", self._on_destroy)
        self._schedule(30)

    # -- public API ----------------------------------------------------
    def pack(self, **kwargs: Any) -> None:
        self.canvas.pack(**kwargs)

    def grid(self, **kwargs: Any) -> None:
        self.canvas.grid(**kwargs)

    @property
    def state(self) -> str:
        return self.machine.state

    def set_state(self, state: str) -> None:
        self.machine.set_state(state)
        if state in ("success", "milestone"):
            self._burst()
        self._draw()

    def set_progress(self, fraction: float | None) -> None:
        self.progress = (None if fraction is None
                         else min(1.0, max(0.0, float(fraction))))

    def apply_settings(self, settings: AvatarSettings) -> None:
        self.settings = settings
        self._draw()

    def destroy(self) -> None:
        self._destroyed = True
        if self._after_id:
            try:
                self.canvas.after_cancel(self._after_id)
            except Exception:
                pass
        try:
            self.canvas.destroy()
        except Exception:
            pass

    # -- internals ------------------------------------------------------
    def _on_destroy(self, _event: Any = None) -> None:
        self._destroyed = True

    def _schedule(self, delay_ms: int) -> None:
        if self._destroyed:
            return
        try:
            self._after_id = self.canvas.after(delay_ms, self._tick)
        except Exception:
            self._destroyed = True

    def _fps_delay(self) -> int:
        if not self.settings.enabled:
            return 1000
        if self.settings.reduced_motion:
            return 500
        speed = self.settings.speed * self.machine.meta["speed"]
        return max(20, int(50 / max(0.1, speed)))  # ~20 fps at 1x

    def _tick(self) -> None:
        if self._destroyed:
            return
        try:
            mapped = bool(self.canvas.winfo_ismapped())
        except Exception:
            mapped = False
        if mapped and self.settings.enabled:
            self.machine.tick()
            step = 0.05 * self.settings.speed
            if self.settings.reduced_motion:
                step *= 0.15
            self._phase += step * self.machine.meta["speed"]
            self._frame_index += 1
            self._draw()
        self._schedule(self._fps_delay() if mapped else 400)

    def _frames(self, gif_name: str, inner: int) -> list[Any]:
        key = f"{gif_name}:{inner}"
        if key not in self._frames_cache:
            path = asset_path(f"{gif_name}.gif")
            self._frames_cache[key] = (
                _load_gif_frames(path, inner) if path.is_file() else [])
        return self._frames_cache[key]

    def _burst(self) -> None:
        centre = self.size / 2
        for _ in range(36):
            angle = random.uniform(0, 2 * math.pi)
            speed = random.uniform(0.6, 2.2)
            self._particles.append({
                "x": centre, "y": centre,
                "vx": math.cos(angle) * speed,
                "vy": math.sin(angle) * speed,
                "life": random.uniform(0.6, 1.4)})

    def _draw(self) -> None:
        if self._destroyed:
            return
        c = self.canvas
        try:
            c.delete("all")
        except Exception:
            self._destroyed = True
            return
        size, centre = self.size, self.size / 2
        meta = self.machine.meta
        colour = meta["color"]
        phase = self._phase
        reduced = self.settings.reduced_motion or not self.settings.enabled
        breathe = 1.0 if reduced else 1.0 + 0.02 * math.sin(phase * 2)
        pulse = 0.5 + 0.5 * math.sin(phase * 3)

        # Pulsing glow rings.
        for i in range(3):
            r = centre * (0.86 + 0.05 * i) * breathe
            shade = colour if i == 0 else "#123a4d"
            width = 2 if i == 0 else 1
            if self.machine.state == "error" and i == 0:
                width = 2 + int(3 * pulse)
            c.create_oval(centre - r, centre - r, centre + r, centre + r,
                          outline=shade, width=width)

        # Rotating tick ring.
        tick_r = centre * 0.94
        rotation = 0 if reduced else phase * 0.7
        for i in range(36):
            angle = rotation + i * (2 * math.pi / 36)
            length = centre * (0.055 if i % 3 == 0 else 0.03)
            x1 = centre + tick_r * math.cos(angle)
            y1 = centre + tick_r * math.sin(angle)
            x2 = centre + (tick_r - length) * math.cos(angle)
            y2 = centre + (tick_r - length) * math.sin(angle)
            c.create_line(x1, y1, x2, y2,
                          fill=colour if i % 3 == 0 else "#1d5a6b",
                          width=2 if i % 3 == 0 else 1)

        # Emblem image / animation frame (or drawn fallback rings).
        inner = max(16, int(size * 0.78 * breathe))
        image = None
        if self.settings.enabled and not reduced:
            frames = self._frames(meta["gif"], inner)
            if frames:
                image = frames[self._frame_index % len(frames)]
        if image is None:
            if not self._static_loaded:
                self._static = _load_static_image(inner)
                self._static_loaded = True
            image = self._static
        if image is not None:
            c.create_image(centre, centre, image=image)
            c._avatar_image_ref = image  # keep alive
        else:
            for frac, col in ((0.72, "#146b7a"), (0.55, "#19c2c8"),
                              (0.34, "#0b2a3a")):
                r = centre * frac
                c.create_oval(centre - r, centre - r, centre + r,
                              centre + r, outline=col, width=3)
            r = centre * (0.16 + 0.03 * pulse)
            c.create_oval(centre - r, centre - r, centre + r, centre + r,
                          fill="#37e0e6", outline="")

        state = self.machine.state
        if state in ("listening", "speaking"):
            self._draw_waveform(colour, phase)
        elif state in ("thinking", "connecting"):
            self._draw_orbit(colour, phase)
        if state in ("working", "making") and self.progress is not None:
            r = centre * 0.9
            c.create_arc(centre - r, centre - r, centre + r, centre + r,
                         start=90, extent=-360 * self.progress,
                         style="arc", outline="#ffb020", width=4)
        if self._particles:
            self._draw_particles()

    def _draw_waveform(self, colour: str, phase: float) -> None:
        c, size, centre = self.canvas, self.size, self.size / 2
        bars, bar_w = 9, max(3, size // 36)
        total_w = bars * bar_w * 1.8
        y = size * 0.88
        for i in range(bars):
            amp = abs(math.sin(phase * 4 + i * 0.9)) * size * 0.09 + 3
            x = centre - total_w / 2 + i * bar_w * 1.8
            c.create_rectangle(x, y - amp, x + bar_w, y + amp,
                               fill=colour, outline="")

    def _draw_orbit(self, colour: str, phase: float) -> None:
        c, centre = self.canvas, self.size / 2
        for i in range(3):
            angle = phase * 2.4 + i * (2 * math.pi / 3)
            r = centre * 0.82
            x = centre + r * math.cos(angle)
            y = centre + r * math.sin(angle)
            dot = max(3, self.size // 40)
            c.create_oval(x - dot, y - dot, x + dot, y + dot,
                          fill=colour, outline="")

    def _draw_particles(self) -> None:
        c = self.canvas
        alive = []
        for p in self._particles:
            p["x"] += p["vx"]
            p["y"] += p["vy"]
            p["vy"] += 0.03
            p["life"] -= 0.04
            if p["life"] > 0:
                alive.append(p)
                r = max(1.5, 3.5 * p["life"])
                colour = "#ffd23f" if p["life"] > 0.5 else "#2ee66b"
                c.create_oval(p["x"] - r, p["y"] - r, p["x"] + r,
                              p["y"] + r, fill=colour, outline="")
        self._particles = alive


def set_window_icon(root: Any) -> bool:
    """Set window/taskbar icon from the avatar (best effort)."""
    ok = False
    png = asset_path("avatar.png")
    if png.is_file():
        try:
            import tkinter as tk

            image = tk.PhotoImage(file=str(png))
            root.iconphoto(True, image)
            root._jarvis_icon_ref = image
            ok = True
        except Exception:
            pass
    ico = asset_path("avatar.ico")
    if ico.is_file() and sys.platform.startswith("win"):
        try:
            root.iconbitmap(default=str(ico))
            ok = True
        except Exception:
            pass
    return ok


def show_splash(root: Any, settings: AvatarSettings | None = None,
                duration_ms: int = 2200, version: str = "") -> Any:
    """Animated splash screen; returns the Toplevel (auto-closes)."""
    import tkinter as tk
    from tkinter import ttk

    splash = tk.Toplevel(root)
    splash.overrideredirect(True)
    splash.configure(background="#0b1626")
    try:
        splash.attributes("-topmost", True)
    except Exception:
        pass
    width, height = 420, 480
    x = (root.winfo_screenwidth() - width) // 2
    y = (root.winfo_screenheight() - height) // 2
    splash.geometry(f"{width}x{height}+{x}+{y}")
    avatar = AvatarWidget(splash, size=260, settings=settings,
                          background="#0b1626")
    avatar.pack(pady=(36, 6))
    avatar.set_state("waking")
    tk.Label(splash, text="JARVIS", font=("Segoe UI", 30, "bold"),
             foreground="#e8f6ff", background="#0b1626").pack()
    tk.Label(splash,
             text=f"v{version} — Troyee ডেটা এন্ট্রি সহকারী" if version
             else "Troyee ডেটা এন্ট্রি সহকারী",
             font=("Segoe UI", 11), foreground="#9fd8e8",
             background="#0b1626").pack(pady=(2, 14))
    bar = ttk.Progressbar(splash, mode="indeterminate", length=260)
    bar.pack(pady=6)
    bar.start(12)
    status = tk.Label(splash, text="জেগে উঠছে… / Waking up…",
                      font=("Segoe UI", 10), foreground="#5fb8c9",
                      background="#0b1626")
    status.pack(pady=4)

    def close() -> None:
        try:
            bar.stop()
            avatar.destroy()
            splash.destroy()
        except Exception:
            pass

    splash.after(max(400, duration_ms), close)
    splash.bind("<Button-1>", lambda _e: close())
    return splash


class FloatingAvatar:
    """Always-on-top draggable desktop mini-widget.

    Click opens the main window; right-click menu: open / voice /
    reminders / hide / exit.  Mirrors the main avatar's state.
    """

    def __init__(self, root: Any, settings: AvatarSettings | None = None,
                 size: int = 96,
                 on_open: Callable[[], None] | None = None,
                 on_voice: Callable[[], None] | None = None,
                 on_reminders: Callable[[], None] | None = None,
                 on_exit: Callable[[], None] | None = None):
        import tkinter as tk

        self.tk = tk
        self.root = root
        self.on_open = on_open
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.configure(background="#0b1626")
        try:
            self.win.attributes("-topmost", True)
        except Exception:
            pass
        screen_w = root.winfo_screenwidth()
        self.win.geometry(f"{size}x{size}+{screen_w - size - 24}+80")
        self.avatar = AvatarWidget(self.win, size=size,
                                   settings=settings,
                                   background="#0b1626")
        self.avatar.pack()
        self._drag: tuple[int, int, bool] | None = None
        canvas = self.avatar.canvas
        canvas.bind("<ButtonPress-1>", self._press)
        canvas.bind("<B1-Motion>", self._motion)
        canvas.bind("<ButtonRelease-1>", self._release)
        menu = tk.Menu(self.win, tearoff=0)
        menu.add_command(label="JARVIS খুলুন / Open JARVIS",
                         command=lambda: on_open and on_open())
        menu.add_command(label="ভয়েস নির্দেশ / Voice command",
                         command=lambda: on_voice and on_voice())
        menu.add_command(label="রিমাইন্ডার / Reminders",
                         command=lambda: on_reminders and on_reminders())
        menu.add_separator()
        menu.add_command(label="লুকান / Hide", command=self.hide)
        menu.add_command(label="বন্ধ করুন / Exit",
                         command=lambda: on_exit and on_exit())
        canvas.bind("<Button-3>",
                    lambda e: menu.tk_popup(e.x_root, e.y_root))

    def _press(self, event: Any) -> None:
        self._drag = (event.x_root - self.win.winfo_x(),
                      event.y_root - self.win.winfo_y(), False)

    def _motion(self, event: Any) -> None:
        if self._drag is None:
            return
        dx, dy, _ = self._drag
        self._drag = (dx, dy, True)
        self.win.geometry(f"+{event.x_root - dx}+{event.y_root - dy}")

    def _release(self, _event: Any) -> None:
        dragged = bool(self._drag and self._drag[2])
        self._drag = None
        if not dragged and self.on_open:
            self.on_open()

    def set_state(self, state: str) -> None:
        self.avatar.set_state(state)

    def show(self) -> None:
        self.win.deiconify()
        try:
            self.win.attributes("-topmost", True)
        except Exception:
            pass

    def hide(self) -> None:
        self.win.withdraw()

    def destroy(self) -> None:
        try:
            self.avatar.destroy()
            self.win.destroy()
        except Exception:
            pass
