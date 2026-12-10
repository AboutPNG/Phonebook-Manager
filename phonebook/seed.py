"""Sample data for trying the app.

Loaded automatically by ``python -m phonebook --demo`` (into a separate demo
database), offered on first start with an empty database, or run directly::

    python -m phonebook.seed --db path/to/phonebook.db

Everything is created through :class:`PhonebookService` with a simulated
clock, so the history log shows a realistic timeline of provisioning, moves,
separations, reservations and forwarding changes. All names, numbers and
tickets are fictional.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

from . import database
from .database import transaction
from .models import (
    Entry,
    ForwardCondition,
    Forwarding,
    ForwardType,
    NumberType,
    PhonebookError,
    Status,
)
from .paths import default_db_path
from .service import PhonebookService

NC, SC, DC = "North Campus", "South Campus", "Downtown Center"
ADMIN, SCIENCE, LIBRARY = "Administration Building", "Science Hall", "Library"
OPS, FACILITIES, TOWER_A, TOWER_B = "Operations Center", "Facilities Building", "Tower A", "Tower B"
IT_QUEUE = "IT Service Desk queue (hunt group 3900)"


class _Clock:
    """A settable clock so seeded history has believable timestamps."""

    def __init__(self) -> None:
        self.current = datetime(2023, 7, 1, 9, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.current

    def set(self, text: str) -> None:
        self.current = datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)


def _person(name: str) -> Dict[str, str]:
    first, _, last = name.partition(" ")
    handle = f"{first}.{last}".lower().replace("'", "").replace(" ", "")
    handle = handle.replace("í", "i").replace("á", "a").replace("é", "e")
    return {"user_name": name, "user_email": f"{handle}@example.org"}


def _row(created: str, number: str, location: Tuple[str, ...], dept: str, ticket: str, *,
         person: str = "", label: str = "", position: str = "", kind: NumberType = NumberType.EXTENSION,
         status: Status = Status.ACTIVE, notes: str = "", **extra: Any) -> Tuple[str, Entry]:
    fields: Dict[str, Any] = dict(
        number=number, number_type=kind, status=status, position=position, department=dept,
        ticket_number=ticket, notes=notes,
    )
    fields.update(dict(zip(("campus", "building", "room"), location)))
    if person:
        fields.update(_person(person))
    elif label:
        fields["user_name"] = label
    fields.update(extra)
    return created, Entry(**fields)


SPARE = Status.AVAILABLE

ENTRIES: List[Tuple[str, Entry]] = [
    # ---- North Campus · Administration Building
    _row("2023-08-14 09:00", "(555) 201-2000", (NC, ADMIN, "Reception"), "Administration", "CHG-23001",
         label="North Campus Reception", position="Main line (shared)", kind=NumberType.MAIN,
         notes="Published main number for North Campus. Rings all reception desk phones."),
    _row("2023-08-14 09:05", "2001", (NC, ADMIN, "Room 101"), "Administration", "REQ-10021",
         person="Avery Johnson", position="Campus Director", user_phone="+1 (555) 010-2001"),
    _row("2023-08-14 09:10", "2002", (NC, ADMIN, "Room 102"), "Administration", "REQ-09310",
         person="Noah Williams", position="Executive Assistant"),
    _row("2023-09-01 10:00", "2010", (NC, ADMIN, "Room 110"), "Human Resources", "REQ-10310",
         person="Sofia Ramirez", position="HR Generalist"),
    _row("2023-09-01 10:05", "2011", (NC, ADMIN, "Room 111"), "Human Resources", "REQ-10311",
         person="Hannah Schmidt", position="HR Manager", employee_id="E10311"),
    _row("2023-09-01 10:10", "2012", (NC, ADMIN, "Room 112"), "Human Resources", "REQ-10455",
         person="Fatima Hassan", position="Payroll Coordinator"),
    _row("2023-09-01 10:15", "2019", (NC, ADMIN, "Room 110"), "Human Resources", "CHG-23007",
         label="HR Fax", position="Fax line", kind=NumberType.FAX),
    _row("2023-09-05 14:00", "2030", (NC, ADMIN, "Conference A"), "Administration", "CHG-23012",
         label="Conference Room A", position="Conference phone"),
    # ---- North Campus · Science Hall
    _row("2023-08-21 09:00", "(555) 201-2200", (NC, SCIENCE, "Room 200"), "Science Faculty", "CHG-23020",
         label="Science Faculty Office", position="Department front desk", kind=NumberType.DID),
    _row("2023-08-21 09:10", "2210", (NC, SCIENCE, "Room 210"), "Science Faculty", "REQ-10501",
         person="Grace Kim", position="Professor of Chemistry"),
    _row("2023-08-21 09:15", "2211", (NC, SCIENCE, "Room 211"), "Science Faculty", "REQ-10502",
         person="Hiroshi Tanaka", position="Professor of Physics"),
    _row("2024-02-12 11:00", "2212", (NC, SCIENCE, "Room 212"), "Science Faculty", "REQ-10877",
         person="Daniel Okafor", position="Lab Manager", user_phone="+1 (555) 010-2212", employee_id="E10877"),
    _row("2024-02-12 11:05", "2213", (NC, SCIENCE, "Room 212"), "Science Faculty", "REQ-10878",
         person="Ella Martin", position="Lab Technician"),
    _row("2024-05-20 09:00", "2215", (NC, SCIENCE, "Room 240"), "Science Faculty", "CHG-24051",
         status=SPARE, notes="Added with the 2215–2219 extension block."),
    _row("2023-08-21 09:30", "2230", (NC, SCIENCE, "Lab 230"), "Science Faculty", "CHG-23021",
         label="Chemistry Lab 230", position="Lab phone", notes="Wall phone next to the fume hoods."),
    # ---- North Campus · Library
    _row("2023-08-28 09:00", "(555) 201-2300", (NC, LIBRARY, "Circulation Desk"), "Library Services", "CHG-23030",
         label="Library Circulation Desk", position="Service desk", kind=NumberType.DID),
    _row("2023-08-28 09:05", "2310", (NC, LIBRARY, "Room 105"), "Library Services", "REQ-10601",
         person="Nora Lindqvist", position="Head Librarian"),
    _row("2023-08-28 09:10", "2311", (NC, LIBRARY, "Room 105"), "Library Services", "REQ-10602",
         person="Lucas Silva", position="Archivist"),
    # ---- South Campus · Operations Center
    _row("2023-07-10 08:00", "(555) 202-3000", (SC, OPS, "Help Desk"), "Information Technology", "CHG-23040",
         label="IT Service Desk", position="Main line (hunt group)", kind=NumberType.MAIN),
    _row("2023-07-10 08:10", "3001", (SC, OPS, "Room 101"), "Information Technology", "REQ-10701",
         person="Ryan Murphy", position="IT Director", user_phone="+1 (555) 010-3001"),
    _row("2023-07-10 08:15", "3010", (SC, OPS, "NOC"), "Information Technology", "REQ-10702",
         person="Aisha Rahman", position="Network Engineer"),
    _row("2023-07-10 08:20", "3011", (SC, OPS, "NOC"), "Information Technology", "REQ-10703",
         person="Benjamin Lee", position="Systems Administrator"),
    _row("2024-03-04 09:00", "3012", (SC, OPS, "Help Desk"), "Information Technology", "REQ-10950",
         person="Ethan Wright", position="Help Desk Technician"),
    _row("2023-07-10 08:30", "3013", (SC, OPS, "Help Desk"), "Information Technology", "REQ-10704",
         person="Zoe Anderson", position="Help Desk Technician"),
    _row("2023-07-10 08:35", "3014", (SC, OPS, "Help Desk"), "Information Technology", "REQ-10705",
         person="Julia Kowalski", position="Desktop Support Lead"),
    _row("2024-06-03 10:00", "3120", (SC, OPS, "Room 118"), "Information Technology", "CHG-24060", status=SPARE),
    _row("2024-06-03 10:01", "3121", (SC, OPS, "Room 118"), "Information Technology", "CHG-24060", status=SPARE),
    _row("2024-06-03 10:02", "3199", (SC, OPS, "Room 115"), "Information Technology", "CHG-24060", status=SPARE,
         notes="Spare extension in the IT pool."),
    # ---- South Campus · Facilities Building
    _row("2023-07-17 08:00", "(555) 202-3300", (SC, FACILITIES, "Dispatch"), "Facilities", "CHG-23050",
         label="Facilities Dispatch", position="Work-order dispatch", kind=NumberType.DID),
    _row("2023-07-17 08:05", "3301", (SC, FACILITIES, "Room 12"), "Facilities", "REQ-10801",
         person="Omar Haddad", position="Facilities Manager"),
    _row("2023-07-17 08:10", "3302", (SC, FACILITIES, "Shop"), "Facilities", "REQ-10802",
         person="Victor Petrov", position="Maintenance Technician"),
    _row("2023-07-17 08:15", "3303", (SC, FACILITIES, "Shop"), "Facilities", "REQ-10803",
         person="Mateo Garcia", position="Maintenance Technician"),
    _row("2023-07-17 08:20", "3310", (SC, FACILITIES, "Security Office"), "Security", "CHG-23051",
         label="Campus Security Desk", position="Security desk (24/7)"),
    # ---- Downtown Center (main line placed at campus level)
    _row("2024-01-08 09:00", "(555) 203-4000", (DC,), "Administration", "CHG-24001",
         label="Downtown Center Main Line", position="Main line", kind=NumberType.MAIN,
         notes="Rings the lobby desk on every floor."),
    _row("2024-01-08 09:10", "4400", (DC, TOWER_A, "Suite 400"), "Finance", "REQ-11001",
         person="Olivia Brown", position="Finance Director"),
    _row("2024-01-08 09:15", "4401", (DC, TOWER_A, "Suite 400"), "Finance", "REQ-11002",
         person="Jacob Miller", position="Accountant"),
    _row("2024-01-08 09:20", "4402", (DC, TOWER_A, "Suite 400"), "Finance", "REQ-11003",
         person="Emily Novak", position="Payroll Specialist", user_phone="+1 (555) 010-4402"),
    _row("2024-01-08 09:25", "(555) 203-4420", (DC, TOWER_A, "Suite 420"), "Finance", "REQ-11004",
         person="Priya Patel", position="Chief Financial Officer", kind=NumberType.DID,
         user_phone="+1 (555) 010-4420"),
    _row("2024-01-08 09:30", "4410", (DC, TOWER_A, "Suite 410"), "Marketing", "REQ-11005",
         person="Isabella Rossi", position="Marketing Manager"),
    _row("2024-01-08 09:35", "4411", (DC, TOWER_A, "Suite 410"), "Marketing", "REQ-11006",
         person="Samuel Adeyemi", position="Communications Specialist"),
    _row("2024-01-08 09:40", "4412", (DC, TOWER_A, "Suite 410"), "Marketing", "CHG-24003", status=SPARE),
    _row("2024-01-08 09:45", "4430", (DC, TOWER_A, "Suite 430"), "Admissions", "REQ-11007",
         person="Chloe Dubois", position="Admissions Counselor"),
    _row("2024-01-08 09:50", "4431", (DC, TOWER_A, "Suite 430"), "Admissions", "REQ-11008",
         person="Liam O'Brien", position="Admissions Counselor"),
    _row("2024-04-15 10:00", "4520", (DC, TOWER_B, "Suite 210"), "Admissions", "REQ-11240",
         person="Mia Thompson", position="Director of Admissions"),
    # ---- Not yet placed at a location
    _row("2024-10-01 09:00", "(555) 203-4500", (), "Admissions", "CHG-24120", kind=NumberType.DID, status=SPARE),
    _row("2024-10-01 09:01", "(555) 203-4501", (), "", "CHG-24120", kind=NumberType.DID, status=SPARE,
         notes="Spare DID from the 4500 block."),
]


def load_sample_data(conn: sqlite3.Connection) -> int:
    """Fill an *empty* database with the sample organization. Returns the entry count."""
    clock = _Clock()
    svc = PhonebookService(conn, actor="sample-data", clock=clock)
    if not svc.is_empty():
        raise PhonebookError(
            "This database already has entries. Sample data can only be loaded into an empty database "
            "(try `python -m phonebook --demo` for a separate demo database)."
        )
    with transaction(conn):
        for created, entry in ENTRIES:
            clock.set(created)
            svc.add_entry(entry)
        ids = {e.number: e.id for e in svc.list_entries()}

        def step(when: str, method: str, number: str, *args: Any, **kwargs: Any) -> None:
            clock.set(when)
            getattr(svc, method)(ids[number], *args, **kwargs)

        # Empty rooms so browsing shows locations that are ready for new numbers.
        clock.set("2024-05-20 09:30")
        svc.ensure_location(NC, SCIENCE, "Lab 232")
        svc.ensure_location(SC, OPS, "Training Room")

        # A full lifecycle: separated, then reassigned to a new hire.
        step("2025-06-30 17:00", "separate", "2002", effective_date="2025-06-30", ticket="HR-OFF-1984",
             reason="Relocated out of state.")
        step("2025-07-14 09:30", "assign", "2002", ticket="REQ-10022", **_person("Marcus Chen"))
        # A move with a move ticket.
        step("2025-03-03 10:00", "move", "2311", NC, LIBRARY, "Room 106", ticket="MOV-0331",
             note="Archives office relocated next door.")

        # Routing / forwarding on active numbers.
        step("2024-01-15 08:30", "set_forwarding", "(555) 202-3000",
             Forwarding(True, ForwardType.QUEUE, IT_QUEUE, ForwardCondition.ALWAYS), ticket="CHG-24017")
        step("2024-01-08 16:00", "set_forwarding", "(555) 201-2300",
             Forwarding(True, ForwardType.VOICEMAIL, "Library voicemail (box 2300)", ForwardCondition.NO_ANSWER),
             ticket="CHG-24002")
        step("2024-09-09 15:00", "set_forwarding", "(555) 202-3300",
             Forwarding(True, ForwardType.EXTERNAL, "+1 (555) 010-7700", ForwardCondition.BUSY_NO_ANSWER),
             ticket="CHG-24088", note="After-hours on-call mobile.")
        step("2025-02-10 11:00", "set_forwarding", "(555) 203-4420",
             Forwarding(True, ForwardType.EXTERNAL, "+1 (555) 010-4420", ForwardCondition.NO_ANSWER),
             ticket="CHG-25014", note="Unanswered calls go to her mobile while travelling.")

        # Separations (former employees) - everything else on the entry is kept.
        step("2026-09-15 16:30", "separate", "3302", effective_date="2026-09-15", ticket="HR-OFF-2177",
             reason="Retired.")
        step("2026-10-31 17:00", "separate", "3012", effective_date="2026-10-31", ticket="HR-OFF-2240",
             reason="Contract ended.",
             forwarding=Forwarding(True, ForwardType.QUEUE, IT_QUEUE, ForwardCondition.ALWAYS))
        step("2026-11-21 15:45", "separate", "2212", effective_date="2026-11-21", ticket="HR-OFF-2291",
             reason="Resigned. Calls go to the department office until a replacement starts.",
             clear_contact=True,
             forwarding=Forwarding(True, ForwardType.INTERNAL, "(555) 201-2200", ForwardCondition.ALWAYS))
        step("2026-12-01 12:00", "separate", "4402", effective_date="2026-12-01", ticket="HR-OFF-2302",
             reason="Transferred to a partner organization.",
             forwarding=Forwarding(True, ForwardType.INTERNAL, "4400", ForwardCondition.ALWAYS))

        # Reservations for upcoming hires, departments and locations.
        step("2026-11-25 10:00", "reserve", "2215", ticket="REQ-11420", until="2027-01-31",
             reserved_for="Upcoming hire: Research Assistant (starts 2027-01-11)")
        step("2026-12-02 14:00", "reserve", "3120", ticket="REQ-11502", until="2027-03-31",
             reserved_for="IT expansion: new analyst desk")
        step("2026-12-02 14:01", "reserve", "3121", ticket="REQ-11502", until="2027-03-31",
             reserved_for="IT expansion: new analyst desk")
        step("2026-11-18 09:15", "reserve", "4412", ticket="REQ-11455", until="2027-02-01",
             reserved_for="Marketing intern (spring term)")
        step("2026-11-30 13:00", "reserve", "(555) 203-4500", ticket="REQ-11610",
             reserved_for="New Admissions call center (opening 2027)")
        step("2026-11-30 13:05", "set_forwarding", "(555) 203-4500",
             Forwarding(True, ForwardType.QUEUE, "Admissions counselors (hunt group 4439)", ForwardCondition.ALWAYS),
             ticket="REQ-11610", note="Published early on the website; route to counselors until launch.")
    return len(ENTRIES)


def main(argv: List[str] = None) -> int:
    parser = argparse.ArgumentParser(description="Load the sample phonebook into an empty database.")
    parser.add_argument("--db", default=str(default_db_path()), help="database file (default: %(default)s)")
    args = parser.parse_args(argv)
    conn = database.connect(args.db)
    try:
        count = load_sample_data(conn)
    except PhonebookError as exc:
        print(exc, file=sys.stderr)
        return 1
    finally:
        conn.close()
    print(f"Loaded {count} sample entries into {args.db}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
