"""PyInstaller entry point for JARVIS.exe.

PyInstaller runs the entry script as a top-level ``__main__`` with no
parent package, so relative imports (``from .cli import main`` in
``jarvis/__main__.py``) fail inside the exe.  This launcher uses
absolute imports only.  ``python -m jarvis`` keeps working through
``jarvis/__main__.py``.
"""
import sys

from jarvis.winconsole import attach_console_if_needed

# Windowed JARVIS.exe: GUI when double-clicked, console output for
# CLI commands (self-test, doctor, ...). No-op on other platforms.
attach_console_if_needed(sys.argv[1:])

from jarvis.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
