"""Default locations for the database files (per operating system)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

#: Environment variable that overrides the default database path.
DB_ENV_VAR = "PHONEBOOK_DB"


def data_dir() -> Path:
    """Per-user application data folder.

    * Windows: ``%APPDATA%\\PhonebookManager``
    * macOS:   ``~/Library/Application Support/PhonebookManager``
    * Linux:   ``$XDG_DATA_HOME/phonebook-manager`` (``~/.local/share/...``)
    """
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return base / "PhonebookManager"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "PhonebookManager"
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "phonebook-manager"


def default_db_path() -> Path:
    """The database used when no ``--db`` option is given."""
    override = os.environ.get(DB_ENV_VAR)
    if override:
        return Path(override).expanduser()
    return data_dir() / "phonebook.db"


def demo_db_path() -> Path:
    """Separate database used by ``--demo`` so sample data never mixes with real data."""
    return data_dir() / "demo-phonebook.db"
