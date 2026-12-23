import sys

from .winconsole import attach_console_if_needed

# Windowed JARVIS.exe: GUI when double-clicked, console output for
# CLI commands (self-test, doctor, ...). No-op on other platforms.
attach_console_if_needed(sys.argv[1:])

from .cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
