"""Domain model: enums, the Entry record, location nodes and small helpers.

This module has no Qt or SQL dependencies so it can be shared by the service
layer, the GUI, CSV import/export and the tests.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, fields, replace
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

# --------------------------------------------------------------------------- #
# Errors
# --------------------------------------------------------------------------- #


class PhonebookError(Exception):
    """An error whose message is safe and useful to show to the user."""


class ValidationError(PhonebookError):
    """Invalid input. ``field`` names the offending :class:`Entry` field, if any."""

    def __init__(self, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.field = field


class NotFoundError(PhonebookError):
    """The requested record does not exist (it may have been deleted)."""


# --------------------------------------------------------------------------- #
# Text helpers
# --------------------------------------------------------------------------- #

_WHITESPACE = re.compile(r"\s+")
_NON_DIGITS = re.compile(r"\D")
_NUMBER_SPLIT = re.compile(r"(\d+)")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def clean(value: Any) -> str:
    """Trim a single-line value and collapse internal whitespace."""
    if value is None:
        return ""
    return _WHITESPACE.sub(" ", str(value)).strip()


def digits_only(value: Any) -> str:
    """Return only the digits of ``value`` ("(555) 201-2200" -> "5552012200")."""
    return _NON_DIGITS.sub("", str(value or ""))


def natural_key(value: Any) -> Tuple[Tuple[int, int, str], ...]:
    """Sort key that orders "Room 9" before "Room 10"."""
    parts = _NUMBER_SPLIT.split(str(value or "").casefold())
    return tuple((0, int(p), "") if p.isdecimal() else (1, 0, p) for p in parts if p)


def parse_iso_date(value: Any) -> Optional[date]:
    """Parse ``YYYY-MM-DD``; return ``None`` for blank input, raise ValueError if invalid."""
    text = clean(value)
    if not text:
        return None
    if not _ISO_DATE.match(text):
        raise ValueError(text)
    return date.fromisoformat(text)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def format_timestamp(stamp: str, fmt: str = "%Y-%m-%d %H:%M") -> str:
    """Convert a stored UTC ``YYYY-MM-DD HH:MM:SS`` timestamp to local time text."""
    if not stamp:
        return ""
    try:
        moment = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return stamp
    return moment.astimezone().strftime(fmt)


# --------------------------------------------------------------------------- #
# Enumerations
# --------------------------------------------------------------------------- #


class LabeledEnum(str, Enum):
    """A string enum whose members carry a display label.

    The stored value is the lowercase identifier (``"active"``), the label is
    what the user sees (``"Active"``).
    """

    label: str

    def __new__(cls, value: str, label: str) -> "LabeledEnum":
        member = str.__new__(cls, value)
        member._value_ = value
        member.label = label
        return member

    def __str__(self) -> str:
        return self.label

    @classmethod
    def parse(cls, value: Any, default: Any = None) -> Any:
        """Accept a member, its value, its label or a known alias (case-insensitive)."""
        if isinstance(value, cls):
            return value
        text = clean(value).casefold()
        if text:
            for member in cls:
                if text in (member.value, member.label.casefold(), member.name.casefold()):
                    return member
            alias = _ALIASES.get(cls.__name__, {}).get(text)
            if alias is not None:
                return cls(alias)
        if default is not None:
            return default
        raise ValueError(f"Unknown {cls.__name__} value: {value!r}")


class Status(LabeledEnum):
    """Lifecycle status of a phone number."""

    ACTIVE = ("active", "Active")
    SEPARATED = ("separated", "Separated")
    RESERVED = ("reserved", "Reserved")
    AVAILABLE = ("available", "Available")


STATUS_DESCRIPTIONS: Dict[Status, str] = {
    Status.ACTIVE: "Assigned to a current user.",
    Status.SEPARATED: (
        "The user has left the organization. The number, location, position, "
        "department and ticket history are kept."
    ),
    Status.RESERVED: "Held for future use: a department, a location or an upcoming hire.",
    Status.AVAILABLE: "Spare number that is not assigned or reserved.",
}


class NumberType(LabeledEnum):
    EXTENSION = ("extension", "Extension")
    DIRECT = ("direct", "Direct line")
    DID = ("did", "DID")
    MAIN = ("main", "Main / hunt group")
    FAX = ("fax", "Fax")
    OTHER = ("other", "Other")


class ForwardType(LabeledEnum):
    INTERNAL = ("internal", "Internal number")
    QUEUE = ("queue", "Department queue / hunt group")
    VOICEMAIL = ("voicemail", "Voicemail")
    EXTERNAL = ("external", "External number")
    OTHER = ("other", "Other")


class ForwardCondition(LabeledEnum):
    ALWAYS = ("always", "Always")
    BUSY = ("busy", "When busy")
    NO_ANSWER = ("no_answer", "When unanswered")
    BUSY_NO_ANSWER = ("busy_no_answer", "When busy or unanswered")


# Extra spellings accepted by ``parse`` (handy for CSV import).
_ALIASES: Dict[str, Dict[str, str]] = {
    "Status": {
        "in use": "active", "assigned": "active", "current": "active",
        "former": "separated", "former employee": "separated", "terminated": "separated",
        "left": "separated", "inactive": "separated",
        "hold": "reserved", "held": "reserved", "on hold": "reserved",
        "spare": "available", "vacant": "available", "unassigned": "available", "free": "available",
    },
    "NumberType": {
        "ext": "extension", "ext.": "extension", "direct dial": "direct", "direct": "direct",
        "main": "main", "main line": "main", "hunt group": "main", "hunt": "main",
        "facsimile": "fax",
    },
    "ForwardType": {
        "number": "internal", "extension": "internal", "internal number": "internal",
        "queue": "queue", "hunt group": "queue", "department queue": "queue",
        "vm": "voicemail", "voice mail": "voicemail",
        "mobile": "external", "cell": "external", "external number": "external",
    },
    "ForwardCondition": {
        "all": "always", "all calls": "always", "unconditional": "always",
        "no answer": "no_answer", "unanswered": "no_answer",
        "busy/no answer": "busy_no_answer", "busy or no answer": "busy_no_answer",
    },
}


# --------------------------------------------------------------------------- #
# Entries
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Forwarding:
    """Call-forwarding settings for a number."""

    enabled: bool = False
    type: ForwardType = ForwardType.INTERNAL
    target: str = ""
    condition: ForwardCondition = ForwardCondition.ALWAYS

    def describe(self) -> str:
        if not (self.enabled and self.target):
            return "Not forwarded"
        details = [ForwardType.parse(self.type).label]
        condition = ForwardCondition.parse(self.condition)
        details.append(condition.label.lower())
        return f"{self.target} ({', '.join(details)})"


@dataclass
class Entry:
    """One phone number and everything recorded about it.

    Location and department are referenced *by name*: when an entry is saved
    the service layer matches them (case-insensitively) to existing records or
    creates them. The ``*_id`` fields are filled in when loading from the
    database and are ignored when saving.
    """

    number: str = ""
    number_type: NumberType = NumberType.EXTENSION
    status: Status = Status.ACTIVE
    user_name: str = ""
    user_email: str = ""
    user_phone: str = ""
    employee_id: str = ""
    position: str = ""
    department: str = ""
    campus: str = ""
    building: str = ""
    room: str = ""
    ticket_number: str = ""
    notes: str = ""
    reserved_for: str = ""
    reserved_until: str = ""
    separated_on: str = ""
    separation_ticket: str = ""
    separation_note: str = ""
    forward_enabled: bool = False
    forward_type: ForwardType = ForwardType.INTERNAL
    forward_target: str = ""
    forward_condition: ForwardCondition = ForwardCondition.ALWAYS
    # ---- read-only, populated when loaded from the database ----
    id: Optional[int] = None
    campus_id: Optional[int] = None
    building_id: Optional[int] = None
    room_id: Optional[int] = None
    department_id: Optional[int] = None
    created_at: str = ""
    updated_at: str = ""
    past_tickets: Tuple[str, ...] = ()   # every ticket recorded in the history log
    past_users: Tuple[str, ...] = ()     # earlier holders of the number (from history)

    # -- convenience -------------------------------------------------------
    @property
    def location_parts(self) -> List[str]:
        return [part for part in (self.campus, self.building, self.room) if part]

    @property
    def location_path(self) -> str:
        return " › ".join(self.location_parts)

    @property
    def is_forwarded(self) -> bool:
        return bool(self.forward_enabled and self.forward_target)

    @property
    def forwarding(self) -> Forwarding:
        return Forwarding(self.forward_enabled, self.forward_type, self.forward_target, self.forward_condition)

    def with_forwarding(self, forwarding: Forwarding) -> "Entry":
        return replace(
            self,
            forward_enabled=forwarding.enabled,
            forward_type=forwarding.type,
            forward_target=forwarding.target,
            forward_condition=forwarding.condition,
        )

    def copy(self, **changes: Any) -> "Entry":
        return replace(self, **changes)


READ_ONLY_FIELDS = frozenset(
    {"id", "campus_id", "building_id", "room_id", "department_id", "created_at", "updated_at",
     "past_tickets", "past_users"}
)
EDITABLE_FIELDS: Tuple[str, ...] = tuple(f.name for f in fields(Entry) if f.name not in READ_ONLY_FIELDS)
LOCATION_FIELDS: Tuple[str, ...] = ("campus", "building", "room")
USER_FIELDS: Tuple[str, ...] = ("user_name", "user_email", "user_phone", "employee_id")

FIELD_LABELS: Dict[str, str] = {
    "number": "Number",
    "number_type": "Number type",
    "status": "Status",
    "user_name": "User",
    "user_email": "Email",
    "user_phone": "Mobile / alt. phone",
    "employee_id": "Employee ID",
    "position": "Position",
    "department": "Department",
    "campus": "Campus",
    "building": "Building",
    "room": "Room / office",
    "ticket_number": "Ticket #",
    "notes": "Notes",
    "reserved_for": "Reserved for",
    "reserved_until": "Reserved until",
    "separated_on": "Separation date",
    "separation_ticket": "Separation ticket",
    "separation_note": "Separation note",
    "forward_enabled": "Forwarding",
    "forward_type": "Forward type",
    "forward_target": "Forward to",
    "forward_condition": "Forward when",
}


# --------------------------------------------------------------------------- #
# Locations
# --------------------------------------------------------------------------- #


@dataclass
class Room:
    id: int
    building_id: int
    name: str


@dataclass
class Building:
    id: int
    campus_id: int
    name: str
    rooms: List[Room] = field(default_factory=list)


@dataclass
class Campus:
    id: int
    name: str
    buildings: List[Building] = field(default_factory=list)


LOCATION_KIND_LABELS = {"campus": "Campus", "building": "Building", "room": "Room/office"}


@dataclass(frozen=True)
class Scope:
    """A node of the location tree, used to filter entries.

    ``kind`` is one of ``all``, ``unplaced``, ``campus``, ``building`` or
    ``room``. The names are carried along for display and for pre-filling the
    Add Entry form; they do not take part in equality.
    """

    ALL = "all"
    UNPLACED = "unplaced"

    kind: str = "all"
    id: Optional[int] = None
    campus: str = field(default="", compare=False)
    building: str = field(default="", compare=False)
    room: str = field(default="", compare=False)

    @property
    def key(self) -> Tuple[str, Optional[int]]:
        return (self.kind, self.id)

    @property
    def is_location(self) -> bool:
        return self.kind in ("campus", "building", "room")

    @property
    def label(self) -> str:
        if self.kind == self.ALL:
            return "All locations"
        if self.kind == self.UNPLACED:
            return "Unplaced numbers"
        return " › ".join(p for p in (self.campus, self.building, self.room) if p)

    @property
    def name(self) -> str:
        """Name of the node itself (e.g. just the room name)."""
        if self.kind == "campus":
            return self.campus
        if self.kind == "building":
            return self.building
        if self.kind == "room":
            return self.room
        return self.label

    def contains(self, entry: Entry) -> bool:
        if self.kind == self.ALL:
            return True
        if self.kind == self.UNPLACED:
            return entry.campus_id is None
        if self.kind == "campus":
            return entry.campus_id == self.id
        if self.kind == "building":
            return entry.building_id == self.id
        if self.kind == "room":
            return entry.room_id == self.id
        return False


# --------------------------------------------------------------------------- #
# History
# --------------------------------------------------------------------------- #

ACTION_LABELS = {
    "created": "Created",
    "updated": "Edited",
    "separated": "Separated",
    "reserved": "Reserved",
    "assigned": "Assigned",
    "released": "Marked available",
    "forwarding": "Forwarding",
    "moved": "Moved",
    "imported": "Imported",
}


@dataclass
class Event:
    """One entry in a number's append-only history log."""

    id: int
    entry_id: int
    occurred_at: str
    action: str
    summary: str
    ticket_number: str = ""
    actor: str = ""
    details: Dict[str, Any] = field(default_factory=dict)
    user_name: str = ""  # who held the number after this change

    @property
    def action_label(self) -> str:
        return ACTION_LABELS.get(self.action, self.action.replace("_", " ").title())

    def local_time(self, fmt: str = "%Y-%m-%d %H:%M") -> str:
        return format_timestamp(self.occurred_at, fmt)
