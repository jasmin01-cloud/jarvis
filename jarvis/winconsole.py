"""Console attachment for the windowed Windows build (JARVIS.exe).

The exe is built windowed (``console=False``) so double-clicking it
opens the GUI with no black console window.  But CLI commands such as
``JARVIS.exe self-test`` or ``JARVIS.exe doctor`` must still print.
When arguments are present on Windows and stdout is missing/invalid,
attach to the parent console (or allocate one) and rebind
stdout/stderr to it.  No-op everywhere else.
"""
from __future__ import annotations

import os
import sys


def attach_console_if_needed(argv: list[str] | None = None) -> bool:
    """Attach a console for CLI use; return True if one was attached."""
    if sys.platform != "win32":
        return False
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        return False  # GUI launch: stay windowed, no console.
    # If stdout already works (run from a real console with a console
    # build, or redirected to a file/pipe), leave it alone.
    try:
        if sys.stdout is not None and sys.stdout.fileno() >= 0:
            os.fstat(sys.stdout.fileno())
            return False
    except Exception:
        pass
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        ATTACH_PARENT_PROCESS = 0xFFFFFFFF
        if not kernel32.AttachConsole(ATTACH_PARENT_PROCESS):
            if not kernel32.AllocConsole():
                return False
        # Rebind standard streams to the console.
        sys.stdout = open("CONOUT$", "w", encoding="utf-8",
                          errors="replace", buffering=1)
        sys.stderr = open("CONOUT$", "w", encoding="utf-8",
                          errors="replace", buffering=1)
        try:
            sys.stdin = open("CONIN$", "r", encoding="utf-8",
                             errors="replace")
        except Exception:
            pass
        return True
    except Exception:
        return False
