"""Data-access layer. All SQL statements live in this module.

The repository performs no validation and opens no transactions; that is the
job of :mod:`phonebook.service`.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from .models import (
    Building,
    Campus,
    Entry,
    Event,
    ForwardCondition,
    ForwardType,
    NumberType,
    Room,
    Status,
    clean,
    digits_only,
    natural_key,
)

LOCATION_KINDS = ("campus", "building", "room")
_PARENT_COLUMN: Dict[str, Optional[str]] = {"campus": None, "building": "campus_id", "room": "building_id"}

#: Columns written by insert/update, in the order produced by ``_entry_values``.
_ENTRY_COLUMNS = (
    "number", "number_digits", "number_type", "status",
    "user_name", "user_email", "user_phone", "employee_id", "position",
    "department_id", "campus_id", "building_id", "room_id",
    "ticket_number", "notes", "reserved_for", "reserved_until",
    "separated_on", "separation_ticket", "separation_note",
    "forward_enabled", "forward_type", "forward_target", "forward_condition",
)

_SELECT_ENTRIES = """
SELECT e.*,
       COALESCE(d.name, '') AS department_name,
       COALESCE(c.name, '') AS campus_name,
       COALESCE(b.name, '') AS building_name,
       COALESCE(r.name, '') AS room_name,
       COALESCE((SELECT group_concat(t, char(31))
                   FROM (SELECT DISTINCT ev.ticket_number AS t
                           FROM entry_event ev
                          WHERE ev.entry_id = e.id AND ev.ticket_number <> '')), '') AS event_tickets,
       COALESCE((SELECT group_concat(u, char(31))
                   FROM (SELECT DISTINCT ev.user_name AS u
                           FROM entry_event ev
                          WHERE ev.entry_id = e.id AND ev.user_name <> '')), '') AS event_users
  FROM entry e
  LEFT JOIN department d ON d.id = e.department_id
  LEFT JOIN campus     c ON c.id = e.campus_id
  LEFT JOIN building   b ON b.id = e.building_id
  LEFT JOIN room       r ON r.id = e.room_id
"""

Refs = Dict[str, Optional[int]]


def _check_kind(kind: str) -> None:
    if kind not in LOCATION_KINDS:
        raise ValueError(f"Unknown location kind: {kind!r}")


def _entry_from_row(row: sqlite3.Row) -> Entry:
    return Entry(
        id=row["id"],
        number=row["number"],
        number_type=NumberType.parse(row["number_type"], NumberType.OTHER),
        status=Status.parse(row["status"], Status.ACTIVE),
        user_name=row["user_name"],
        user_email=row["user_email"],
        user_phone=row["user_phone"],
        employee_id=row["employee_id"],
        position=row["position"],
        department=row["department_name"],
        department_id=row["department_id"],
        campus=row["campus_name"],
        building=row["building_name"],
        room=row["room_name"],
        campus_id=row["campus_id"],
        building_id=row["building_id"],
        room_id=row["room_id"],
        ticket_number=row["ticket_number"],
        notes=row["notes"],
        reserved_for=row["reserved_for"],
        reserved_until=row["reserved_until"],
        separated_on=row["separated_on"],
        separation_ticket=row["separation_ticket"],
        separation_note=row["separation_note"],
        forward_enabled=bool(row["forward_enabled"]),
        forward_type=ForwardType.parse(row["forward_type"], ForwardType.OTHER),
        forward_target=row["forward_target"],
        forward_condition=ForwardCondition.parse(row["forward_condition"], ForwardCondition.ALWAYS),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        past_tickets=tuple(t for t in row["event_tickets"].split("\x1f") if t),
        past_users=tuple(
            u for u in row["event_users"].split("\x1f")
            if u and u.casefold() != row["user_name"].casefold()
        ),
    )


def _entry_values(entry: Entry, refs: Refs) -> Tuple[Any, ...]:
    return (
        entry.number, digits_only(entry.number), entry.number_type.value, entry.status.value,
        entry.user_name, entry.user_email, entry.user_phone, entry.employee_id, entry.position,
        refs.get("department_id"), refs.get("campus_id"), refs.get("building_id"), refs.get("room_id"),
        entry.ticket_number, entry.notes, entry.reserved_for, entry.reserved_until,
        entry.separated_on, entry.separation_ticket, entry.separation_note,
        1 if entry.forward_enabled else 0, entry.forward_type.value, entry.forward_target,
        entry.forward_condition.value,
    )


class Repository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    # ------------------------------------------------------------------ #
    # Locations
    # ------------------------------------------------------------------ #
    def location_tree(self) -> List[Campus]:
        """All campuses with their buildings and rooms, naturally sorted."""
        campuses: Dict[int, Campus] = {}
        for row in self.conn.execute("SELECT id, name FROM campus"):
            campuses[row["id"]] = Campus(row["id"], row["name"])
        buildings: Dict[int, Building] = {}
        for row in self.conn.execute("SELECT id, campus_id, name FROM building"):
            building = Building(row["id"], row["campus_id"], row["name"])
            buildings[building.id] = building
            campuses[building.campus_id].buildings.append(building)
        for row in self.conn.execute("SELECT id, building_id, name FROM room"):
            buildings[row["building_id"]].rooms.append(Room(row["id"], row["building_id"], row["name"]))
        for building in buildings.values():
            building.rooms.sort(key=lambda r: natural_key(r.name))
        for campus in campuses.values():
            campus.buildings.sort(key=lambda b: natural_key(b.name))
        return sorted(campuses.values(), key=lambda c: natural_key(c.name))

    def find_location(self, kind: str, parent_id: Optional[int], name: str) -> Optional[Tuple[int, str]]:
        """Return ``(id, stored_name)`` of the child called ``name`` (case-insensitive)."""
        _check_kind(kind)
        parent_column = _PARENT_COLUMN[kind]
        if parent_column is None:
            rows = self.conn.execute("SELECT id, name FROM campus")
        else:
            rows = self.conn.execute(f"SELECT id, name FROM {kind} WHERE {parent_column} = ?", (parent_id,))
        wanted = clean(name).casefold()
        for row in rows:
            if row["name"].casefold() == wanted:
                return row["id"], row["name"]
        return None

    def insert_location(self, kind: str, parent_id: Optional[int], name: str, created_at: str) -> int:
        _check_kind(kind)
        parent_column = _PARENT_COLUMN[kind]
        if parent_column is None:
            cursor = self.conn.execute("INSERT INTO campus (name, created_at) VALUES (?, ?)", (name, created_at))
        else:
            cursor = self.conn.execute(
                f"INSERT INTO {kind} ({parent_column}, name, created_at) VALUES (?, ?, ?)",
                (parent_id, name, created_at),
            )
        return int(cursor.lastrowid)

    def get_location(self, kind: str, location_id: int) -> Optional[sqlite3.Row]:
        _check_kind(kind)
        return self.conn.execute(f"SELECT * FROM {kind} WHERE id = ?", (location_id,)).fetchone()

    def rename_location(self, kind: str, location_id: int, name: str) -> None:
        _check_kind(kind)
        self.conn.execute(f"UPDATE {kind} SET name = ? WHERE id = ?", (name, location_id))

    def delete_location(self, kind: str, location_id: int) -> None:
        _check_kind(kind)
        self.conn.execute(f"DELETE FROM {kind} WHERE id = ?", (location_id,))

    def count_entries_at(self, kind: str, location_id: int) -> int:
        """Number of entries placed at this node or anywhere below it."""
        _check_kind(kind)
        return int(self.conn.execute(f"SELECT count(*) FROM entry WHERE {kind}_id = ?", (location_id,)).fetchone()[0])

    # ------------------------------------------------------------------ #
    # Departments
    # ------------------------------------------------------------------ #
    def find_department(self, name: str) -> Optional[Tuple[int, str]]:
        wanted = clean(name).casefold()
        for row in self.conn.execute("SELECT id, name FROM department"):
            if row["name"].casefold() == wanted:
                return row["id"], row["name"]
        return None

    def insert_department(self, name: str) -> int:
        return int(self.conn.execute("INSERT INTO department (name) VALUES (?)", (name,)).lastrowid)

    def department_usage(self) -> List[Tuple[int, str, int]]:
        """``(id, name, number_of_entries)`` for every department, sorted by name."""
        rows = self.conn.execute(
            "SELECT d.id, d.name, count(e.id) AS uses FROM department d "
            "LEFT JOIN entry e ON e.department_id = d.id GROUP BY d.id"
        ).fetchall()
        return sorted(((r["id"], r["name"], r["uses"]) for r in rows), key=lambda t: natural_key(t[1]))

    def rename_department(self, department_id: int, name: str) -> None:
        self.conn.execute("UPDATE department SET name = ? WHERE id = ?", (name, department_id))

    def reassign_department(self, from_id: int, to_id: int) -> None:
        self.conn.execute("UPDATE entry SET department_id = ? WHERE department_id = ?", (to_id, from_id))

    def delete_department(self, department_id: int) -> None:
        self.conn.execute("DELETE FROM department WHERE id = ?", (department_id,))

    # ------------------------------------------------------------------ #
    # Entries
    # ------------------------------------------------------------------ #
    def list_entries(self) -> List[Entry]:
        rows = self.conn.execute(_SELECT_ENTRIES + " ORDER BY e.number_digits").fetchall()
        return [_entry_from_row(row) for row in rows]

    def get_entry(self, entry_id: int) -> Optional[Entry]:
        row = self.conn.execute(_SELECT_ENTRIES + " WHERE e.id = ?", (entry_id,)).fetchone()
        return _entry_from_row(row) if row else None

    def find_entry_id_by_digits(self, digits: str) -> Optional[int]:
        row = self.conn.execute("SELECT id FROM entry WHERE number_digits = ?", (digits,)).fetchone()
        return int(row["id"]) if row else None

    def count_entries(self) -> int:
        return int(self.conn.execute("SELECT count(*) FROM entry").fetchone()[0])

    def insert_entry(self, entry: Entry, refs: Refs, timestamp: str) -> int:
        columns = ", ".join(_ENTRY_COLUMNS + ("created_at", "updated_at"))
        placeholders = ", ".join("?" for _ in range(len(_ENTRY_COLUMNS) + 2))
        cursor = self.conn.execute(
            f"INSERT INTO entry ({columns}) VALUES ({placeholders})",
            _entry_values(entry, refs) + (timestamp, timestamp),
        )
        return int(cursor.lastrowid)

    def update_entry(self, entry_id: int, entry: Entry, refs: Refs, timestamp: str) -> None:
        assignments = ", ".join(f"{column} = ?" for column in _ENTRY_COLUMNS + ("updated_at",))
        self.conn.execute(
            f"UPDATE entry SET {assignments} WHERE id = ?",
            _entry_values(entry, refs) + (timestamp, entry_id),
        )

    def delete_entry(self, entry_id: int) -> None:
        self.conn.execute("DELETE FROM entry WHERE id = ?", (entry_id,))

    def distinct_positions(self) -> List[str]:
        rows = self.conn.execute("SELECT DISTINCT position FROM entry WHERE position <> ''").fetchall()
        return sorted({row[0] for row in rows}, key=natural_key)

    # ------------------------------------------------------------------ #
    # History
    # ------------------------------------------------------------------ #
    def add_event(
        self,
        entry_id: int,
        occurred_at: str,
        action: str,
        summary: str,
        ticket_number: str = "",
        actor: str = "",
        details: Optional[Dict[str, Any]] = None,
        user_name: str = "",
    ) -> int:
        cursor = self.conn.execute(
            "INSERT INTO entry_event (entry_id, occurred_at, action, summary, ticket_number, user_name, actor, details) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (entry_id, occurred_at, action, summary, ticket_number, user_name, actor,
             json.dumps(details or {}, ensure_ascii=False)),
        )
        return int(cursor.lastrowid)

    def list_events(self, entry_id: int, limit: Optional[int] = None) -> List[Event]:
        sql = "SELECT * FROM entry_event WHERE entry_id = ? ORDER BY occurred_at DESC, id DESC"
        params: Tuple[Any, ...] = (entry_id,)
        if limit is not None:
            sql += " LIMIT ?"
            params += (int(limit),)
        events = []
        for row in self.conn.execute(sql, params):
            try:
                details = json.loads(row["details"] or "{}")
            except ValueError:
                details = {}
            events.append(
                Event(
                    id=row["id"],
                    entry_id=row["entry_id"],
                    occurred_at=row["occurred_at"],
                    action=row["action"],
                    summary=row["summary"],
                    ticket_number=row["ticket_number"],
                    user_name=row["user_name"],
                    actor=row["actor"],
                    details=details,
                )
            )
        return events
