"""CSV export and import.

Export writes one row per entry with human-readable values (UTF-8 with BOM so
Excel detects the encoding). Import is two-phase: :func:`plan_import` reads and
validates the file without touching the database, then :func:`apply_import`
writes all valid rows in a single transaction. Rows are matched to existing
entries by phone number (digits only); only the columns present in the file
are changed on existing entries.
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple, Union

from .database import transaction
from .models import (
    EDITABLE_FIELDS,
    Entry,
    ForwardCondition,
    ForwardType,
    LabeledEnum,
    NumberType,
    PhonebookError,
    Status,
    ValidationError,
    digits_only,
)
from .service import PhonebookService

PathLike = Union[str, Path]

#: (CSV header, Entry field) in export order.
COLUMNS: List[Tuple[str, str]] = [
    ("Number", "number"),
    ("Number Type", "number_type"),
    ("Status", "status"),
    ("User", "user_name"),
    ("Email", "user_email"),
    ("Mobile / Alt Phone", "user_phone"),
    ("Employee ID", "employee_id"),
    ("Position", "position"),
    ("Department", "department"),
    ("Campus", "campus"),
    ("Building", "building"),
    ("Room / Office", "room"),
    ("Ticket #", "ticket_number"),
    ("Reserved For", "reserved_for"),
    ("Reserved Until", "reserved_until"),
    ("Separated On", "separated_on"),
    ("Separation Ticket", "separation_ticket"),
    ("Separation Note", "separation_note"),
    ("Forwarding", "forward_enabled"),
    ("Forward Type", "forward_type"),
    ("Forward To", "forward_target"),
    ("Forward When", "forward_condition"),
    ("Notes", "notes"),
]
_READ_ONLY_EXPORT = [("Created (UTC)", "created_at"), ("Last Updated (UTC)", "updated_at")]

_ALIASES = {
    "phone": "number", "phone number": "number", "extension": "number", "ext": "number", "did": "number",
    "type": "number_type",
    "name": "user_name", "user name": "user_name", "assigned user": "user_name", "assigned to": "user_name",
    "employee": "user_name", "e-mail": "user_email", "mobile": "user_phone", "cell": "user_phone",
    "alt phone": "user_phone", "emp id": "employee_id", "title": "position", "job title": "position",
    "dept": "department", "room": "room", "office": "room", "room/office": "room",
    "ticket": "ticket_number", "ticket number": "ticket_number",
    "forwarded": "forward_enabled", "forward": "forward_enabled", "forward enabled": "forward_enabled",
    "forward target": "forward_target", "forwarded to": "forward_target", "forward destination": "forward_target",
    "forward condition": "forward_condition", "note": "notes",
}
_TRUE = {"yes", "y", "true", "1", "on", "x", "forwarded", "enabled"}
_FALSE = {"", "no", "n", "false", "0", "off", "disabled"}


def _normalize_header(title: str) -> str:
    return re.sub(r"[\s_]+", " ", (title or "").strip().casefold())


HEADER_MAP: Dict[str, str] = {}
for _title, _field in COLUMNS:
    HEADER_MAP[_normalize_header(_title)] = _field
    HEADER_MAP[_normalize_header(_field)] = _field
for _alias, _field in _ALIASES.items():
    HEADER_MAP.setdefault(_normalize_header(_alias), _field)


# --------------------------------------------------------------------------- #
# Export
# --------------------------------------------------------------------------- #


def _export_value(value: object) -> str:
    if isinstance(value, LabeledEnum):
        return value.label
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return "" if value is None else str(value)


def export_csv(entries: Iterable[Entry], path: PathLike) -> int:
    """Write ``entries`` to ``path``; returns the number of rows written."""
    columns = COLUMNS + _READ_ONLY_EXPORT
    count = 0
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow([title for title, _ in columns])
        for entry in entries:
            writer.writerow([_export_value(getattr(entry, name)) for _, name in columns])
            count += 1
    return count


# --------------------------------------------------------------------------- #
# Import
# --------------------------------------------------------------------------- #


@dataclass
class ImportRow:
    line: int
    entry: Entry
    existing: Optional[Entry]


@dataclass
class ImportPlan:
    path: Path
    rows: List[ImportRow] = field(default_factory=list)
    errors: List[Tuple[int, str]] = field(default_factory=list)
    ignored_columns: List[str] = field(default_factory=list)

    @property
    def new_count(self) -> int:
        return sum(1 for row in self.rows if row.existing is None)

    @property
    def update_count(self) -> int:
        return sum(1 for row in self.rows if row.existing is not None)


@dataclass
class ImportResult:
    created: int = 0
    updated: int = 0
    unchanged: int = 0


def _parse_bool(raw: str) -> bool:
    text = raw.strip().casefold()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise ValueError(f"“{raw}” is not yes/no")


def _row_to_entry(values: Dict[str, str], existing: Optional[Entry]) -> Entry:
    entry = replace(existing) if existing else Entry()
    for name, raw in values.items():
        raw = raw.strip()
        if name == "status":
            continue
        if name == "number_type":
            if raw:
                entry.number_type = NumberType.parse(raw)
        elif name == "forward_type":
            if raw:
                entry.forward_type = ForwardType.parse(raw)
        elif name == "forward_condition":
            if raw:
                entry.forward_condition = ForwardCondition.parse(raw)
        elif name == "forward_enabled":
            entry.forward_enabled = _parse_bool(raw)
        else:
            setattr(entry, name, raw)
    if "forward_enabled" not in values and "forward_target" in values:
        entry.forward_enabled = bool(entry.forward_target)
    status_raw = values.get("status", "").strip()
    if status_raw:
        entry.status = Status.parse(status_raw)
    elif existing is None:
        entry.status = Status.ACTIVE if entry.user_name else Status.AVAILABLE
    return entry


def plan_import(service: PhonebookService, path: PathLike) -> ImportPlan:
    """Read and validate a CSV file without changing the database."""
    path = Path(path)
    with open(path, newline="", encoding="utf-8-sig") as handle:
        sample = handle.read(8192)
        handle.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.reader(handle, dialect)
        header = next(reader, None)
        if not header:
            raise PhonebookError("The file is empty.")
        mapping: Dict[int, str] = {}
        ignored: List[str] = []
        for index, title in enumerate(header):
            name = HEADER_MAP.get(_normalize_header(title))
            if name and name not in mapping.values():
                mapping[index] = name
            elif title.strip():
                ignored.append(title.strip())
        if "number" not in mapping.values():
            raise PhonebookError("The file needs a “Number” column (phone number, extension or DID).")

        plan = ImportPlan(path, ignored_columns=ignored)
        seen: Dict[str, int] = {}
        for row in reader:
            line = reader.line_num
            if not any(cell.strip() for cell in row):
                continue
            values = {name: (row[index] if index < len(row) else "") for index, name in mapping.items()}
            try:
                existing = service.find_by_number(values["number"])
                entry = service.normalize(_row_to_entry(values, existing))
                key = digits_only(entry.number)
                if key in seen:
                    raise ValidationError(f"{entry.number} also appears on line {seen[key]}")
                seen[key] = line
                plan.rows.append(ImportRow(line, entry, existing))
            except (PhonebookError, ValueError) as exc:
                plan.errors.append((line, str(exc)))
    return plan


def apply_import(service: PhonebookService, plan: ImportPlan) -> ImportResult:
    """Write a validated plan. All rows are applied atomically."""
    result = ImportResult()
    note = f"Imported from {plan.path.name}"
    with transaction(service.conn):
        for row in plan.rows:
            if row.existing is None:
                service.add_entry(row.entry, action="imported", summary=f"{note} as {row.entry.status.label}")
                result.created += 1
            else:
                before = service.get_entry(row.existing.id)
                after = service.update_entry(replace(row.entry, id=before.id), action="imported", note=note)
                if all(getattr(before, name) == getattr(after, name) for name in EDITABLE_FIELDS):
                    result.unchanged += 1
                else:
                    result.updated += 1
    return result
