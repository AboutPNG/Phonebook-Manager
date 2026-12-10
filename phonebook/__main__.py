"""``python -m phonebook`` starts Phonebook Manager.

Kept free of newer syntax so that an old Python can still print a helpful
message instead of a syntax error.
"""
import sys

MIN_PYTHON = (3, 9)

HELP = (
    "Run the installer to set everything up:\n"
    "    Windows:  install.bat\n"
    "    Linux:    ./install.sh\n"
    "or list what is missing with:\n"
    "    python tools/install_deps.py --check"
)


def _report(message):
    """Print to the console, and on Windows also show a message box (pythonw has no console)."""
    if sys.stderr is not None:
        try:
            sys.stderr.write(message + "\n")
        except Exception:
            pass
    if sys.platform == "win32" and (sys.stderr is None or not sys.stderr.isatty()):
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, message, "Phonebook Manager", 0x10)
        except Exception:
            pass


def run():
    if sys.version_info < MIN_PYTHON:
        _report("Phonebook Manager needs Python %d.%d or newer (this is Python %d.%d).\n\n%s"
                % (MIN_PYTHON + sys.version_info[:2] + (HELP,)))
        return 1
    try:
        from phonebook.app import main
    except ImportError as exc:
        _report("Phonebook Manager could not start because a required component is missing:\n\n    %s\n\n%s"
                % (exc, HELP))
        return 1
    return main()


if __name__ == "__main__":
    sys.exit(run())
