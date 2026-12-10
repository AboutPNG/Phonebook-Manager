import sqlite3

import pytest

from phonebook import database
from phonebook.models import Entry
from phonebook.service import PhonebookService


def test_new_database_is_versioned_and_marked(tmp_path):
    conn = database.connect(tmp_path / "sub" / "pb.db")  # parent folder is created
    assert conn.execute("PRAGMA user_version").fetchone()[0] == database.SCHEMA_VERSION
    assert conn.execute("PRAGMA application_id").fetchone()[0] == database.APPLICATION_ID
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    conn.close()


def test_changes_survive_reopening(tmp_path):
    path = tmp_path / "pb.db"
    conn = database.connect(path)
    PhonebookService(conn).add_entry(Entry(number="4410", user_name="Ada", campus="North", building="A", room="1"))
    conn.close()

    conn = database.connect(path)
    entries = PhonebookService(conn).list_entries()
    assert [(e.number, e.user_name, e.location_path) for e in entries] == [("4410", "Ada", "North › A › 1")]
    conn.close()


def test_refuses_unrelated_sqlite_file(tmp_path):
    path = tmp_path / "other.db"
    other = sqlite3.connect(str(path))
    other.execute("CREATE TABLE invoices (id INTEGER)")
    other.commit()
    other.close()
    with pytest.raises(database.DatabaseError, match="not a Phonebook Manager database"):
        database.connect(path)


def test_refuses_database_from_newer_version(tmp_path):
    path = tmp_path / "pb.db"
    database.connect(path).close()
    raw = sqlite3.connect(str(path))
    raw.execute("PRAGMA user_version = 99")
    raw.close()
    with pytest.raises(database.DatabaseError, match="newer version"):
        database.connect(path)


def test_location_hierarchy_is_enforced_by_trigger(conn):
    conn.execute("INSERT INTO campus (id, name) VALUES (1, 'North'), (2, 'South')")
    conn.execute("INSERT INTO building (id, campus_id, name) VALUES (10, 1, 'Hall')")
    with pytest.raises(sqlite3.IntegrityError, match="hierarchy"):
        conn.execute(
            "INSERT INTO entry (number, number_digits, campus_id, building_id) VALUES ('1', '1', 2, 10)"
        )


def test_nested_transaction_rolls_back_inner_block_only(conn):
    with database.transaction(conn):
        conn.execute("INSERT INTO campus (name) VALUES ('Kept')")
        with pytest.raises(RuntimeError):
            with database.transaction(conn):
                conn.execute("INSERT INTO campus (name) VALUES ('Dropped')")
                raise RuntimeError("boom")
    names = [r[0] for r in conn.execute("SELECT name FROM campus")]
    assert names == ["Kept"]


def test_backup_creates_usable_copy(seeded, tmp_path):
    target = database.backup(seeded.conn, tmp_path / "backup.db")
    copy = database.connect(target)
    assert len(PhonebookService(copy).list_entries()) == len(seeded.list_entries())
    copy.close()
