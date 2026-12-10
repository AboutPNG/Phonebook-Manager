"""Business rules: validation, auto-placement, lifecycle transitions and history.

Every change to an entry goes through :meth:`PhonebookService._commit` (or
``add_entry``), which normalizes and validates the record, resolves location
and department names to rows (creating them when needed), writes the change
and appends an event to the entry's history log - all in one transaction.
"""
from __future__ import annotations

import getpass
import re
import sqlite3
from dataclasses import replace
from datetime import date, datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

from .database import transaction
from .models import (
    EDITABLE_FIELDS,
    FIELD_LABELS,
    LOCATION_FIELDS,
    LOCATION_KIND_LABELS,
    USER_FIELDS,
    Campus,
    Entry,
    Event,
    ForwardCondition,
    Forwarding,
    ForwardType,
    LabeledEnum,
    NotFoundError,
    NumberType,
    PhonebookError,
    Scope,
    Status,
    ValidationError,
    clean,
    digits_only,
    parse_iso_date,
    utc_now,
)
from .repository import LOCATION_KINDS, Repository
from .search import SearchIndex

DateLike = Union[str, date, None]
Clock = Callable[[], datetime]
Summary = Union[str, Callable[[Entry], str], None]

_MULTI_LINE_FIELDS = ("notes", "separation_note")
_SINGLE_LINE_FIELDS = tuple(
    name for name in EDITABLE_FIELDS
    if name not in _MULTI_LINE_FIELDS
    and name not in ("number_type", "status", "forward_enabled", "forward_type", "forward_condition")
)
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+$")
_PARENT_COLUMN = {"campus": None, "building": "campus_id", "room": "building_id"}
_STATUS_ACTIONS = {
    Status.ACTIVE: "assigned",
    Status.SEPARATED: "separated",
    Status.RESERVED: "reserved",
    Status.AVAILABLE: "released",
}


def current_user() -> str:
    """Login name of the person running the app (recorded in the history log)."""
    try:
        return getpass.getuser()
    except Exception:  # pragma: no cover - depends on the OS environment
        return ""


class PhonebookService:
    """High-level operations used by the GUI, CSV import and the seed script."""

    def __init__(self, conn: sqlite3.Connection, *, actor: Optional[str] = None, clock: Optional[Clock] = None):
        self.conn = conn
        self.repo = Repository(conn)
        self.actor = current_user() if actor is None else actor
        self._clock: Clock = clock or utc_now
        #: Human-readable names of locations/departments created by the last save.
        self.last_created: List[str] = []

    # ------------------------------------------------------------------ #
    # Time
    # ------------------------------------------------------------------ #
    def now(self) -> datetime:
        moment = self._clock()
        return moment if moment.tzinfo else moment.astimezone()

    def timestamp(self) -> str:
        """Current time as stored in the database (UTC)."""
        return self.now().astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    def today(self) -> str:
        return self.now().astimezone().date().isoformat()

    # ------------------------------------------------------------------ #
    # Queries
    # ------------------------------------------------------------------ #
    def is_empty(self) -> bool:
        return self.repo.count_entries() == 0

    def list_entries(self) -> List[Entry]:
        return self.repo.list_entries()

    def get_entry(self, entry_id: int) -> Entry:
        entry = self.repo.get_entry(entry_id)
        if entry is None:
            raise NotFoundError("This entry no longer exists. It may have been deleted.")
        return entry

    def find_by_number(self, number: str) -> Optional[Entry]:
        digits = digits_only(number)
        if not digits:
            return None
        entry_id = self.repo.find_entry_id_by_digits(digits)
        return self.repo.get_entry(entry_id) if entry_id is not None else None

    def search(self, query: str = "", *, scope: Optional[Scope] = None, status: Optional[str] = None) -> List[Entry]:
        """Entries matching a live-search query (see :mod:`phonebook.search`)."""
        return SearchIndex(self.list_entries()).filter(query, scope=scope, status=status)

    def history(self, entry_id: int, limit: Optional[int] = None) -> List[Event]:
        return self.repo.list_events(entry_id, limit)

    def location_tree(self) -> List[Campus]:
        return self.repo.location_tree()

    def departments(self) -> List[str]:
        return [name for _, name, _ in self.repo.department_usage()]

    def department_usage(self) -> List[Tuple[int, str, int]]:
        return self.repo.department_usage()

    def positions(self) -> List[str]:
        return self.repo.distinct_positions()

    def status_counts(self) -> Dict[str, int]:
        counts = {status.value: 0 for status in Status}
        counts["forwarded"] = 0
        for entry in self.list_entries():
            counts[entry.status.value] += 1
            counts["forwarded"] += int(entry.is_forwarded)
        return counts

    # ------------------------------------------------------------------ #
    # Validation
    # ------------------------------------------------------------------ #
    def normalize(self, entry: Entry) -> Entry:
        """Return a cleaned copy of ``entry`` or raise :class:`ValidationError`.

        Status rules:

        * Active    - must have a user.
        * Separated - must keep the former user's name; the separation date
                      defaults to today. Everything else is kept.
        * Reserved  - may name what it is reserved for and until when.
        * Available - spare number.

        Separation details only apply to separated numbers and reservation
        details only to reserved numbers; they are cleared for other statuses
        (the history log keeps the previous values).
        """
        e = replace(entry)
        try:
            e.status = Status.parse(e.status)
            e.number_type = NumberType.parse(e.number_type)
            e.forward_type = ForwardType.parse(e.forward_type)
            e.forward_condition = ForwardCondition.parse(e.forward_condition)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        for name in _SINGLE_LINE_FIELDS:
            setattr(e, name, clean(getattr(e, name)))
        for name in _MULTI_LINE_FIELDS:
            setattr(e, name, str(getattr(e, name) or "").strip())
        e.forward_enabled = bool(e.forward_enabled)

        if not e.number:
            raise ValidationError("Enter the phone number, extension or DID.", "number")
        if not digits_only(e.number):
            raise ValidationError("The phone number must contain digits.", "number")
        if e.room and not e.building:
            raise ValidationError(f"Enter the building that room/office “{e.room}” is in.", "building")
        if e.building and not e.campus:
            raise ValidationError(f"Enter the campus that building “{e.building}” is on.", "campus")
        if e.user_email and not _EMAIL.match(e.user_email):
            raise ValidationError(f"“{e.user_email}” doesn't look like an email address.", "user_email")
        for name in ("reserved_until", "separated_on"):
            try:
                parse_iso_date(getattr(e, name))
            except ValueError:
                raise ValidationError(f"{FIELD_LABELS[name]} must be a date like 2027-01-31.", name) from None

        if e.status is Status.ACTIVE and not e.user_name:
            raise ValidationError(
                "An active number must be assigned to a user. Enter the user's name, "
                "or set the status to Reserved or Available.",
                "user_name",
            )
        if e.status is Status.SEPARATED:
            if not e.user_name:
                raise ValidationError("Enter the name of the former user who was separated.", "user_name")
            if not e.separated_on:
                e.separated_on = self.today()
        else:
            e.separated_on = e.separation_ticket = e.separation_note = ""
        if e.status is not Status.RESERVED:
            e.reserved_for = e.reserved_until = ""

        if e.forward_enabled:
            if not e.forward_target:
                if e.forward_type is ForwardType.VOICEMAIL:
                    e.forward_target = "Voicemail"
                else:
                    raise ValidationError("Enter where calls should be forwarded to.", "forward_target")
            target_digits = digits_only(e.forward_target)
            if target_digits and target_digits == digits_only(e.number):
                raise ValidationError("A number can't be forwarded to itself.", "forward_target")

        self._canonicalize_names(e)
        return e

    def _canonicalize_names(self, e: Entry) -> None:
        """Adopt the stored spelling of existing locations/departments.

        Matching is case-insensitive, so typing "science hall" files the entry
        under the existing "Science Hall" node instead of creating a new one.
        """
        if e.department:
            found = self.repo.find_department(e.department)
            if found:
                e.department = found[1]
        parent_id: Optional[int] = None
        for kind in LOCATION_KINDS:
            name = getattr(e, kind)
            if not name:
                break
            found = self.repo.find_location(kind, parent_id, name)
            if not found:
                break
            parent_id = found[0]
            setattr(e, kind, found[1])

    def _ensure_unique(self, e: Entry, own_id: Optional[int]) -> None:
        other_id = self.repo.find_entry_id_by_digits(digits_only(e.number))
        if other_id is None or other_id == own_id:
            return
        other = self.repo.get_entry(other_id)
        details = [other.status.label.lower()] if other else []
        if other and other.user_name:
            details.append(other.user_name)
        if other and other.location_path:
            details.append(other.location_path)
        raise ValidationError(
            f"{e.number} is already in the phonebook ({', '.join(details)}).",
            "number",
        )

    # ------------------------------------------------------------------ #
    # Entry create / edit / delete
    # ------------------------------------------------------------------ #
    def add_entry(self, entry: Entry, *, action: str = "created", summary: Optional[str] = None) -> Entry:
        """Create an entry, placing it under its campus › building › room.

        Location nodes and the department are created automatically when they
        don't exist yet (see :attr:`last_created`).
        """
        e = self.normalize(entry)
        with transaction(self.conn):
            self._ensure_unique(e, None)
            refs, created = self._resolve_refs(e)
            stamp = self.timestamp()
            entry_id = self.repo.insert_entry(e, refs, stamp)
            text = summary or _describe_new(e)
            details: Dict[str, Any] = {"entry": {name: _plain(getattr(e, name)) for name in EDITABLE_FIELDS}}
            if created:
                details["created"] = created
            self.repo.add_event(entry_id, stamp, action, text, e.ticket_number, self.actor, details, e.user_name)
        self.last_created = created
        return self.get_entry(entry_id)

    def update_entry(self, entry: Entry, *, note: str = "", action: Optional[str] = None) -> Entry:
        """Save edits made to ``entry`` (identified by ``entry.id``)."""
        if entry.id is None:
            raise ValueError("update_entry() needs an entry that has an id")
        old = self.get_entry(entry.id)
        return self._commit(old, entry, action=action, note=note)

    def delete_entry(self, entry_id: int) -> None:
        """Permanently delete an entry and its history (use Separate/Reserve to keep it)."""
        self.get_entry(entry_id)
        with transaction(self.conn):
            self.repo.delete_entry(entry_id)

    # ------------------------------------------------------------------ #
    # Lifecycle
    # ------------------------------------------------------------------ #
    def separate(
        self,
        entry_id: int,
        *,
        effective_date: DateLike = None,
        ticket: str = "",
        reason: str = "",
        clear_contact: bool = False,
        forwarding: Optional[Forwarding] = None,
    ) -> Entry:
        """Mark the user of an active number as separated (former employee).

        The number, location, position, department, ticket number, notes and
        history are all kept; only the status and separation details change.
        Optionally clears the person's email/mobile and sets call forwarding
        (e.g. to their manager or a department queue).
        """
        old = self.get_entry(entry_id)
        if old.status is Status.SEPARATED:
            raise PhonebookError(f"{old.number} is already marked as separated.")
        if old.status is not Status.ACTIVE or not old.user_name:
            raise PhonebookError(
                f"{old.number} is {old.status.label.lower()} and has no current user to separate."
            )
        new = replace(
            old,
            status=Status.SEPARATED,
            separated_on=_date_text(effective_date) or self.today(),
            separation_ticket=clean(ticket),
            separation_note=str(reason or "").strip(),
        )
        if clear_contact:
            new.user_email = ""
            new.user_phone = ""
        if forwarding is not None:
            new = new.with_forwarding(forwarding)

        def describe(n: Entry) -> str:
            text = f"Separated {n.user_name} (effective {n.separated_on})"
            if n.separation_note:
                text += f": {clean(n.separation_note).rstrip('.')}"
            if n.is_forwarded and n.forwarding != old.forwarding:
                text += f". Calls forwarded to {n.forward_target}"
            elif old.is_forwarded and not n.is_forwarded:
                text += ". Forwarding removed"
            if clear_contact and (old.user_email or old.user_phone):
                text += ". Contact details cleared"
            return text

        return self._commit(old, new, action="separated", summary=describe, ticket=ticket)

    def reserve(
        self,
        entry_id: int,
        *,
        reserved_for: str = "",
        until: DateLike = None,
        department: Optional[str] = None,
        location: Optional[Sequence[str]] = None,
        ticket: str = "",
        note: str = "",
        clear_user: bool = True,
    ) -> Entry:
        """Reserve a number for future use, optionally for a department and/or location.

        With ``clear_user`` the current/former user is removed from the entry
        (the history log keeps who had it). ``ticket`` becomes the entry's
        current ticket number.
        """
        old = self.get_entry(entry_id)
        new = replace(old, status=Status.RESERVED, reserved_for=clean(reserved_for), reserved_until=_date_text(until))
        if department is not None:
            new.department = department
        if location is not None:
            new.campus, new.building, new.room = (tuple(location) + ("", "", ""))[:3]
        if clean(ticket):
            new.ticket_number = clean(ticket)
        if clear_user:
            for name in USER_FIELDS:
                setattr(new, name, "")

        def describe(n: Entry) -> str:
            text = "Reservation updated" if old.status is Status.RESERVED else "Reserved"
            if n.reserved_for:
                text += f" for {n.reserved_for}"
            if n.reserved_until:
                text += f" until {n.reserved_until}"
            extras = [x for x in (n.department, n.location_path) if x]
            if extras:
                text += f" ({'; '.join(extras)})"
            if clear_user and old.user_name and old.status is not Status.RESERVED:
                text += f". Previously {_holder(old)}"
            return text

        return self._commit(old, new, action="reserved", summary=describe, ticket=ticket, note=note)

    def assign(
        self,
        entry_id: int,
        *,
        user_name: str,
        user_email: str = "",
        user_phone: str = "",
        employee_id: str = "",
        position: Optional[str] = None,
        department: Optional[str] = None,
        ticket: str = "",
        note: str = "",
        clear_forwarding: bool = False,
    ) -> Entry:
        """Assign the number to a (new) user and make it Active.

        Works from any status: reassigning a separated or reserved number,
        reactivating an available one, or handing an active number to someone
        else. Separation/reservation details are cleared; history keeps them.
        """
        old = self.get_entry(entry_id)
        new = replace(
            old,
            status=Status.ACTIVE,
            user_name=user_name,
            user_email=user_email,
            user_phone=user_phone,
            employee_id=employee_id,
        )
        if position is not None:
            new.position = position
        if department is not None:
            new.department = department
        if clean(ticket):
            new.ticket_number = clean(ticket)
        if clear_forwarding:
            new.forward_enabled = False

        def describe(n: Entry) -> str:
            text = f"Assigned to {n.user_name}"
            same_person = clean(old.user_name).casefold() == n.user_name.casefold()
            if old.status is Status.SEPARATED:
                text += " (separation reversed)" if same_person else f" (previously {_holder(old)})"
            elif old.status is Status.RESERVED:
                text += f" (was reserved for {old.reserved_for})" if old.reserved_for else " (was reserved)"
            elif old.status is Status.AVAILABLE:
                text += " (was available)"
            elif old.user_name and not same_person:
                text += f" (previously {old.user_name})"
            if clear_forwarding and old.is_forwarded:
                text += ". Forwarding removed"
            return text

        return self._commit(old, new, action="assigned", summary=describe, ticket=ticket, note=note)

    def release(self, entry_id: int, *, ticket: str = "", note: str = "", clear_forwarding: bool = False) -> Entry:
        """Make a number Available (spare): removes the user and position, keeps location."""
        old = self.get_entry(entry_id)
        if old.status is Status.AVAILABLE:
            raise PhonebookError(f"{old.number} is already available.")
        new = replace(old, status=Status.AVAILABLE, position="")
        for name in USER_FIELDS:
            setattr(new, name, "")
        if clean(ticket):
            new.ticket_number = clean(ticket)
        if clear_forwarding:
            new.forward_enabled = False

        def describe(n: Entry) -> str:
            text = "Marked available"
            if old.user_name:
                text += f" (previously {_holder(old)})"
            elif old.status is Status.RESERVED:
                text += " (reservation released)"
            if clear_forwarding and old.is_forwarded:
                text += ". Forwarding removed"
            return text

        return self._commit(old, new, action="released", summary=describe, ticket=ticket, note=note)

    def set_forwarding(self, entry_id: int, forwarding: Forwarding, *, ticket: str = "", note: str = "") -> Entry:
        """Turn call forwarding on/off or change its destination.

        Forwarding is independent of the status: an active, separated,
        reserved or available number can be forwarded.
        """
        old = self.get_entry(entry_id)
        new = old.with_forwarding(forwarding)

        def describe(n: Entry) -> str:
            if n.is_forwarded:
                verb = "Forwarding changed" if old.is_forwarded else "Forwarding enabled"
                return (
                    f"{verb}: calls go to {n.forward_target} "
                    f"({n.forward_type.label.lower()}, {n.forward_condition.label.lower()})"
                )
            return "Forwarding removed" + (f" (was to {old.forward_target})" if old.is_forwarded else "")

        return self._commit(old, new, action="forwarding", summary=describe, ticket=ticket, note=note)

    def move(self, entry_id: int, campus: str = "", building: str = "", room: str = "", *,
             ticket: str = "", note: str = "") -> Entry:
        """Move an entry to another location (missing location nodes are created)."""
        old = self.get_entry(entry_id)
        new = replace(old, campus=campus, building=building, room=room)
        if clean(ticket):
            new.ticket_number = clean(ticket)

        def describe(n: Entry) -> str:
            return f"Moved from {old.location_path or 'no location'} to {n.location_path or 'no location'}"

        return self._commit(old, new, action="moved", summary=describe, ticket=ticket, note=note)

    # ------------------------------------------------------------------ #
    # Locations
    # ------------------------------------------------------------------ #
    def ensure_location(self, campus: str, building: str = "", room: str = "") -> Scope:
        """Create whichever of campus › building › room don't exist; return the deepest node."""
        names = [clean(campus), clean(building), clean(room)]
        if names[2] and not names[1]:
            raise ValidationError("Enter the building for this room/office.", "building")
        if names[1] and not names[0]:
            raise ValidationError("Enter the campus for this building.", "campus")
        if not names[0]:
            raise ValidationError("Enter a campus name.", "campus")
        with transaction(self.conn):
            ids, created = self._resolve_location(names)
        self.last_created = created
        depth = max(i for i, name in enumerate(names) if name)
        stored = [self.repo.get_location(LOCATION_KINDS[i], ids[i])["name"] if ids[i] else "" for i in range(3)]
        return Scope(LOCATION_KINDS[depth], ids[depth], *stored)

    def rename_location(self, kind: str, location_id: int, new_name: str) -> None:
        label = LOCATION_KIND_LABELS[kind].lower()
        name = clean(new_name)
        if not name:
            raise ValidationError(f"Enter a name for the {label}.")
        row = self.repo.get_location(kind, location_id)
        if row is None:
            raise NotFoundError(f"This {label} no longer exists.")
        parent_column = _PARENT_COLUMN[kind]
        parent_id = row[parent_column] if parent_column else None
        existing = self.repo.find_location(kind, parent_id, name)
        if existing and existing[0] != location_id:
            raise ValidationError(f"There is already a {label} called “{existing[1]}” here.")
        with transaction(self.conn):
            self.repo.rename_location(kind, location_id, name)

    def delete_location(self, kind: str, location_id: int) -> None:
        """Delete an empty location node (and its empty children)."""
        label = LOCATION_KIND_LABELS[kind].lower()
        if self.repo.get_location(kind, location_id) is None:
            raise NotFoundError(f"This {label} no longer exists.")
        count = self.repo.count_entries_at(kind, location_id)
        if count:
            plural = "number" if count == 1 else "numbers"
            raise PhonebookError(
                f"This {label} still holds {count} {plural}. Move or delete them first - "
                "locations with numbers can't be deleted."
            )
        with transaction(self.conn):
            self.repo.delete_location(kind, location_id)

    # ------------------------------------------------------------------ #
    # Departments
    # ------------------------------------------------------------------ #
    def rename_department(self, department_id: int, new_name: str) -> None:
        """Rename a department; renaming onto an existing name merges the two."""
        name = clean(new_name)
        if not name:
            raise ValidationError("Enter a department name.")
        existing = self.repo.find_department(name)
        with transaction(self.conn):
            if existing and existing[0] != department_id:
                self.repo.reassign_department(department_id, existing[0])
                self.repo.delete_department(department_id)
            else:
                self.repo.rename_department(department_id, name)

    def delete_department(self, department_id: int) -> None:
        for dept_id, name, uses in self.repo.department_usage():
            if dept_id == department_id and uses:
                raise PhonebookError(f"“{name}” is used by {uses} number(s) and can't be deleted.")
        with transaction(self.conn):
            self.repo.delete_department(department_id)

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #
    def _commit(
        self,
        old: Entry,
        proposed: Entry,
        *,
        action: Optional[str],
        summary: Summary = None,
        ticket: str = "",
        note: str = "",
    ) -> Entry:
        new = self.normalize(proposed)
        changed = [name for name in EDITABLE_FIELDS if getattr(old, name) != getattr(new, name)]
        if not changed:
            self.last_created = []
            return old
        if action is None:
            action = _infer_action(old, new, changed)
        text = summary(new) if callable(summary) else (summary or describe_changes(old, new, changed))
        if clean(note):
            text = f"{text.rstrip('.')}. Note: {clean(note)}"
        with transaction(self.conn):
            self._ensure_unique(new, old.id)
            refs, created = self._resolve_refs(new)
            stamp = self.timestamp()
            self.repo.update_entry(old.id, new, refs, stamp)
            details: Dict[str, Any] = {
                "changes": {name: [_plain(getattr(old, name)), _plain(getattr(new, name))] for name in changed}
            }
            if created:
                details["created"] = created
            event_ticket = clean(ticket) or (new.ticket_number if "ticket_number" in changed else "")
            self.repo.add_event(old.id, stamp, action, text, event_ticket, self.actor, details, new.user_name)
        self.last_created = created
        return self.get_entry(old.id)

    def _resolve_location(self, names: Sequence[str]) -> Tuple[List[Optional[int]], List[str]]:
        ids: List[Optional[int]] = [None, None, None]
        created: List[str] = []
        parent_id: Optional[int] = None
        for index, kind in enumerate(LOCATION_KINDS):
            name = names[index]
            if not name:
                break
            found = self.repo.find_location(kind, parent_id, name)
            if found:
                parent_id = found[0]
            else:
                parent_id = self.repo.insert_location(kind, parent_id, name, self.timestamp())
                created.append(f"{LOCATION_KIND_LABELS[kind].lower()} “{name}”")
            ids[index] = parent_id
        return ids, created

    def _resolve_refs(self, e: Entry) -> Tuple[Dict[str, Optional[int]], List[str]]:
        ids, created = self._resolve_location([e.campus, e.building, e.room])
        refs: Dict[str, Optional[int]] = {
            "campus_id": ids[0], "building_id": ids[1], "room_id": ids[2], "department_id": None,
        }
        if e.department:
            found = self.repo.find_department(e.department)
            if found:
                refs["department_id"] = found[0]
            else:
                refs["department_id"] = self.repo.insert_department(e.department)
                created.append(f"department “{e.department}”")
        return refs, created


# ---------------------------------------------------------------------- #
# Formatting helpers
# ---------------------------------------------------------------------- #


def _date_text(value: DateLike) -> str:
    if value is None:
        return ""
    if isinstance(value, (date, datetime)):
        return value.isoformat()[:10]
    return clean(value)


def _plain(value: Any) -> Any:
    """JSON-friendly representation of a field value."""
    if isinstance(value, LabeledEnum):
        return value.value
    return value


def display_value(value: Any) -> str:
    if isinstance(value, LabeledEnum):
        return value.label
    if isinstance(value, bool):
        return "on" if value else "off"
    text = clean(value)
    if not text:
        return "—"
    return text if len(text) <= 60 else text[:57] + "…"


def describe_changes(old: Entry, new: Entry, changed: Sequence[str]) -> str:
    """Human-readable one-line summary of the differences between two entries."""
    parts: List[str] = []
    if any(name in changed for name in LOCATION_FIELDS):
        parts.append(f"Location: {old.location_path or 'none'} → {new.location_path or 'none'}")
    for name in changed:
        if name in LOCATION_FIELDS:
            continue
        label = FIELD_LABELS[name]
        if name in _MULTI_LINE_FIELDS:
            parts.append(f"{label} updated")
        else:
            parts.append(f"{label}: {display_value(getattr(old, name))} → {display_value(getattr(new, name))}")
    return "; ".join(parts)


def _infer_action(old: Entry, new: Entry, changed: Sequence[str]) -> str:
    if "status" in changed:
        return _STATUS_ACTIONS[new.status]
    if all(name in LOCATION_FIELDS or name == "ticket_number" for name in changed):
        return "moved"
    if all(name.startswith("forward_") for name in changed):
        return "forwarding"
    return "updated"


def _describe_new(e: Entry) -> str:
    text = f"Created as {e.status.label}"
    if e.user_name:
        text += f" for {e.user_name}"
    if e.status is Status.RESERVED and e.reserved_for:
        text += f" (reserved for {e.reserved_for})"
    text += f" at {e.location_path}" if e.location_path else " (no location)"
    if e.is_forwarded:
        text += f"; forwarded to {e.forward_target}"
    return text


def _holder(e: Entry) -> str:
    if e.status is Status.SEPARATED:
        return f"{e.user_name}, separated {e.separated_on}" if e.separated_on else f"{e.user_name}, separated"
    return e.user_name
