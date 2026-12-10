"""Application entry point: command-line options, choosing the database, Qt setup."""
from __future__ import annotations

import argparse
import os
import signal
import sqlite3
import sys
import traceback
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from . import APP_NAME, __version__
from .database import DatabaseError, connect, delete_database_files
from .models import PhonebookError
from .paths import DB_ENV_VAR, data_dir, default_db_path, demo_db_path
from .seed import load_sample_data
from .service import PhonebookService

ORGANIZATION = "PhonebookManager"
WINDOWS_APP_ID = "PhonebookManager.PhonebookManager"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="phonebook-manager",
        description=f"{APP_NAME}: desktop phonebook with a Campus › Building › Room/office tree, live search "
                    "and number lifecycle (active, separated, reserved, available, forwarded).",
        epilog=f"Without --db: ${DB_ENV_VAR} if it is set, else the database you opened last, else "
               f"{data_dir() / 'phonebook.db'}. Qt options such as -style Fusion are passed on to Qt.",
    )
    parser.add_argument("--db", metavar="PATH", help="open (or create) this database file")
    parser.add_argument("--demo", action="store_true",
                        help="open the demo phonebook with sample data (kept in its own database)")
    parser.add_argument("--reset-demo", action="store_true",
                        help="recreate the demo phonebook with fresh sample data (implies --demo)")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    return parser


def resolve_database(args: argparse.Namespace, settings: QSettings) -> Tuple[Path, bool]:
    """Which database to open, and whether it is the demo database."""
    if args.demo or args.reset_demo:
        return demo_db_path(), True
    if args.db:
        return Path(args.db).expanduser(), False
    if os.environ.get(DB_ENV_VAR):
        return default_db_path(), False
    last = settings.value("lastDatabase", "", type=str)
    if last and Path(last).exists() and Path(last) != demo_db_path():
        return Path(last), False
    return default_db_path(), False


def open_database(path: Path, *, demo: bool = False, reset: bool = False) -> sqlite3.Connection:
    """Connect (creating the file if needed); the demo database is filled with sample data."""
    if reset:
        delete_database_files(path)
    conn = connect(path)
    if demo and PhonebookService(conn).is_empty():
        try:
            load_sample_data(conn)
        except Exception:
            conn.close()
            raise
    return conn


def _install_excepthook() -> None:
    """Show unexpected errors in a dialog instead of silently dying."""

    def hook(exc_type, exc, tb) -> None:
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        if sys.stderr is not None:
            sys.stderr.write(text)
        if issubclass(exc_type, KeyboardInterrupt):
            QApplication.quit()
            return
        if QApplication.instance() is None:
            return
        box = QMessageBox(QMessageBox.Icon.Critical, APP_NAME,
                          "Something went wrong and the last action may not have been completed. "
                          "Your data is safe: unfinished changes are rolled back.")
        box.setInformativeText(str(exc) or exc_type.__name__)
        box.setDetailedText(text)
        box.exec()

    sys.excepthook = hook


def _set_windows_app_id() -> None:
    """Give the taskbar button our own icon/grouping instead of Python's."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(WINDOWS_APP_ID)
    except Exception:  # pragma: no cover - cosmetic only
        pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    args, qt_args = build_parser().parse_known_args(list(sys.argv[1:] if argv is None else argv))
    _set_windows_app_id()
    QApplication.setOrganizationName(ORGANIZATION)
    QApplication.setApplicationName(APP_NAME)
    QApplication.setApplicationVersion(__version__)
    # argv[0] becomes the X11 WM_CLASS instance; it matches the installed phonebook-manager.desktop.
    program: List[str] = ["phonebook-manager"]
    app = QApplication.instance() or QApplication(program + qt_args)

    # Imported here so that importing phonebook.app does not pull in all widgets.
    from .ui.icons import app_icon
    from .ui.main_window import MainWindow

    app.setWindowIcon(app_icon())
    if sys.platform.startswith("linux"):
        app.setDesktopFileName("phonebook-manager")  # matches the installed .desktop file
    _install_excepthook()

    settings = QSettings()
    path, demo = resolve_database(args, settings)
    try:
        conn = open_database(path, demo=demo, reset=args.reset_demo)
    except (DatabaseError, PhonebookError, sqlite3.Error, OSError) as exc:
        QMessageBox.critical(None, APP_NAME, f"Could not open the phonebook database\n{path}\n\n{exc}\n\n"
                                             "Start the program with --db PATH to use another file.")
        return 1

    window = MainWindow(PhonebookService(conn), path, demo=demo, settings=settings)
    window.show()
    # Let Ctrl+C in the terminal end the program (Qt's event loop would otherwise ignore it).
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    try:
        return app.exec()
    finally:
        window.close_database()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
