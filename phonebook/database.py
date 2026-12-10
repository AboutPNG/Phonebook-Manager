"""SQLite connection handling, schema migrations and backups.

The schema version is tracked with ``PRAGMA user_version``; each migration in
``_MIGRATIONS`` upgrades the database by one version inside a transaction, so
future releases can evolve the schema without losing data. ``PRAGMA
application_id`` marks the file as a Phonebook Manager database so that the
app refuses to modify unrelated SQLite files.
"""
from __future__ import annotations

import itertools
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Union

APPLICATION_ID = 0x50484E42  # "PHNB"
SCHEMA_VERSION = 1

PathLike = Union[str, Path]


class DatabaseError(Exception):
    """The database file cannot be used (wrong format, newer version, ...)."""


_NOW = "strftime('%Y-%m-%d %H:%M:%S', 'now')"

_MIGRATIONS = {
    1: f"""
CREATE TABLE campus (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (trim(name) <> ''),
    created_at  TEXT NOT NULL DEFAULT ({_NOW})
);

CREATE TABLE building (
    id          INTEGER PRIMARY KEY,
    campus_id   INTEGER NOT NULL REFERENCES campus(id) ON DELETE CASCADE,
    name        TEXT NOT NULL COLLATE NOCASE CHECK (trim(name) <> ''),
    created_at  TEXT NOT NULL DEFAULT ({_NOW}),
    UNIQUE (campus_id, name)
);

CREATE TABLE room (
    id          INTEGER PRIMARY KEY,
    building_id INTEGER NOT NULL REFERENCES building(id) ON DELETE CASCADE,
    name        TEXT NOT NULL COLLATE NOCASE CHECK (trim(name) <> ''),
    created_at  TEXT NOT NULL DEFAULT ({_NOW}),
    UNIQUE (building_id, name)
);

CREATE TABLE department (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (trim(name) <> '')
);

-- One row per phone number. Location can be set at campus, building or room
-- level; ON DELETE RESTRICT keeps a location from being deleted while it still
-- holds numbers.
CREATE TABLE entry (
    id                INTEGER PRIMARY KEY,
    number            TEXT NOT NULL CHECK (trim(number) <> ''),
    number_digits     TEXT NOT NULL UNIQUE CHECK (number_digits <> ''),
    number_type       TEXT NOT NULL DEFAULT 'extension',
    status            TEXT NOT NULL DEFAULT 'active'
                      CHECK (status IN ('active', 'separated', 'reserved', 'available')),
    user_name         TEXT NOT NULL DEFAULT '',
    user_email        TEXT NOT NULL DEFAULT '',
    user_phone        TEXT NOT NULL DEFAULT '',
    employee_id       TEXT NOT NULL DEFAULT '',
    position          TEXT NOT NULL DEFAULT '',
    department_id     INTEGER REFERENCES department(id) ON DELETE RESTRICT,
    campus_id         INTEGER REFERENCES campus(id) ON DELETE RESTRICT,
    building_id       INTEGER REFERENCES building(id) ON DELETE RESTRICT,
    room_id           INTEGER REFERENCES room(id) ON DELETE RESTRICT,
    ticket_number     TEXT NOT NULL DEFAULT '',
    notes             TEXT NOT NULL DEFAULT '',
    reserved_for      TEXT NOT NULL DEFAULT '',
    reserved_until    TEXT NOT NULL DEFAULT '',
    separated_on      TEXT NOT NULL DEFAULT '',
    separation_ticket TEXT NOT NULL DEFAULT '',
    separation_note   TEXT NOT NULL DEFAULT '',
    forward_enabled   INTEGER NOT NULL DEFAULT 0 CHECK (forward_enabled IN (0, 1)),
    forward_type      TEXT NOT NULL DEFAULT 'internal',
    forward_target    TEXT NOT NULL DEFAULT '',
    forward_condition TEXT NOT NULL DEFAULT 'always',
    created_at        TEXT NOT NULL DEFAULT ({_NOW}),
    updated_at        TEXT NOT NULL DEFAULT ({_NOW}),
    CHECK (building_id IS NULL OR campus_id IS NOT NULL),
    CHECK (room_id IS NULL OR building_id IS NOT NULL)
);

CREATE INDEX ix_entry_campus     ON entry(campus_id);
CREATE INDEX ix_entry_building   ON entry(building_id);
CREATE INDEX ix_entry_room       ON entry(room_id);
CREATE INDEX ix_entry_department ON entry(department_id);
CREATE INDEX ix_entry_status     ON entry(status);

-- The building must belong to the campus and the room to the building.
CREATE TRIGGER entry_location_check_insert BEFORE INSERT ON entry
WHEN (NEW.building_id IS NOT NULL
      AND NEW.campus_id IS NOT (SELECT campus_id FROM building WHERE id = NEW.building_id))
  OR (NEW.room_id IS NOT NULL
      AND NEW.building_id IS NOT (SELECT building_id FROM room WHERE id = NEW.room_id))
BEGIN
    SELECT RAISE(ABORT, 'entry location hierarchy is inconsistent');
END;

CREATE TRIGGER entry_location_check_update BEFORE UPDATE OF campus_id, building_id, room_id ON entry
WHEN (NEW.building_id IS NOT NULL
      AND NEW.campus_id IS NOT (SELECT campus_id FROM building WHERE id = NEW.building_id))
  OR (NEW.room_id IS NOT NULL
      AND NEW.building_id IS NOT (SELECT building_id FROM room WHERE id = NEW.room_id))
BEGIN
    SELECT RAISE(ABORT, 'entry location hierarchy is inconsistent');
END;

-- Append-only history: every create/edit/status change/forwarding change,
-- including the ticket number that went with it.
CREATE TABLE entry_event (
    id            INTEGER PRIMARY KEY,
    entry_id      INTEGER NOT NULL REFERENCES entry(id) ON DELETE CASCADE,
    occurred_at   TEXT NOT NULL,
    action        TEXT NOT NULL,
    summary       TEXT NOT NULL DEFAULT '',
    ticket_number TEXT NOT NULL DEFAULT '',
    user_name     TEXT NOT NULL DEFAULT '',   -- who held the number after this change
    actor         TEXT NOT NULL DEFAULT '',
    details       TEXT NOT NULL DEFAULT '{{}}'
);

CREATE INDEX ix_event_entry ON entry_event(entry_id, occurred_at);
""",
}


def connect(path: PathLike) -> sqlite3.Connection:
    """Open (creating if needed) a phonebook database and bring its schema up to date."""
    target = str(path)
    if target != ":memory:":
        Path(target).expanduser().parent.mkdir(parents=True, exist_ok=True)
        target = str(Path(target).expanduser())
    try:
        conn = sqlite3.connect(target, isolation_level=None, timeout=10.0)
    except sqlite3.Error as exc:  # pragma: no cover - depends on the file system
        raise DatabaseError(f"Cannot open database {target}: {exc}") from exc
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        _migrate(conn, target)
    except sqlite3.DatabaseError as exc:
        conn.close()
        raise DatabaseError(f"{target} is not a usable database: {exc}") from exc
    except Exception:
        conn.close()
        raise
    return conn


def _migrate(conn: sqlite3.Connection, label: str) -> None:
    app_id = conn.execute("PRAGMA application_id").fetchone()[0]
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if app_id != APPLICATION_ID:
        user_tables = conn.execute(
            "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchone()[0]
        if user_tables or version:
            raise DatabaseError(f"{label} is not a Phonebook Manager database.")
    if version > SCHEMA_VERSION:
        raise DatabaseError(
            f"{label} was created by a newer version of Phonebook Manager "
            f"(schema {version}; this version supports up to {SCHEMA_VERSION})."
        )
    for target in range(version + 1, SCHEMA_VERSION + 1):
        script = (
            "BEGIN IMMEDIATE;\n"
            f"{_MIGRATIONS[target]}\n"
            f"PRAGMA user_version = {target};\n"
            f"PRAGMA application_id = {APPLICATION_ID};\n"
            "COMMIT;"
        )
        try:
            conn.executescript(script)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise


_savepoint_ids = itertools.count(1)


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run a block atomically. Nested use creates a SAVEPOINT."""
    if conn.in_transaction:
        name = f"sp_{next(_savepoint_ids)}"
        conn.execute(f"SAVEPOINT {name}")
        try:
            yield conn
        except BaseException:
            conn.execute(f"ROLLBACK TO {name}")
            conn.execute(f"RELEASE {name}")
            raise
        else:
            conn.execute(f"RELEASE {name}")
    else:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")


def backup(conn: sqlite3.Connection, destination: PathLike) -> Path:
    """Write a consistent copy of the open database to ``destination``."""
    dest = Path(destination).expanduser()
    dest.parent.mkdir(parents=True, exist_ok=True)
    target = sqlite3.connect(str(dest))
    try:
        conn.backup(target)
    finally:
        target.close()
    return dest


def delete_database_files(path: PathLike) -> None:
    """Remove a (closed) database file together with its journal/WAL side files."""
    base = Path(path).expanduser()
    for suffix in ("", "-wal", "-shm", "-journal"):
        candidate = Path(str(base) + suffix)
        if candidate.exists():
            candidate.unlink()
