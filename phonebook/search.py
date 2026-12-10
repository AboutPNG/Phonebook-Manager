"""Live search: query parsing and matching (pure Python, no Qt).

Query syntax (all case-insensitive):

* ``smith`` - plain words; every word must match the *start of a word*
  somewhere in the entry (number, user, email, position, department, campus,
  building, room, ticket numbers incl. past ones, status, forwarding,
  reservation and separation details, notes). ``kim`` finds "Grace Kim",
  ``12`` finds "Room 12" but not extension 2212.
* ``2012200`` - three or more digits also match anywhere inside phone numbers,
  however they are formatted, e.g. ``(555) 201-2200``.
* ``"science hall"`` - quotes keep a phrase together.
* ``dept:finance``, ``room:210``, ``ticket:REQ`` ... - restrict a word to one field
  (see :data:`FIELD_PREFIXES`).
* ``status:reserved``, ``is:forwarded`` - filter by status or forwarding.
* ``was:okafor`` - current *or previous* holders of a number (from history).
* ``-word`` - exclude entries that match.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field as dc_field
from typing import Callable, Dict, Iterable, List, Optional, Pattern, Sequence, Tuple

from .models import Entry, Scope, Status, digits_only

_Getter = Callable[[Entry], Sequence[str]]

FIELD_PREFIXES: Dict[str, _Getter] = {
    "number": lambda e: (e.number,),
    "num": lambda e: (e.number,),
    "ext": lambda e: (e.number,),
    "phone": lambda e: (e.number, e.user_phone),
    "type": lambda e: (e.number_type.label,),
    "user": lambda e: (e.user_name,),
    "name": lambda e: (e.user_name,),
    "email": lambda e: (e.user_email,),
    "emp": lambda e: (e.employee_id,),
    "position": lambda e: (e.position,),
    "title": lambda e: (e.position,),
    "dept": lambda e: (e.department,),
    "department": lambda e: (e.department,),
    "campus": lambda e: (e.campus,),
    "building": lambda e: (e.building,),
    "bldg": lambda e: (e.building,),
    "room": lambda e: (e.room,),
    "office": lambda e: (e.room,),
    "location": lambda e: (e.campus, e.building, e.room),
    "loc": lambda e: (e.campus, e.building, e.room),
    "ticket": lambda e: (e.ticket_number, e.separation_ticket) + tuple(e.past_tickets),
    "notes": lambda e: (e.notes, e.separation_note),
    "reserved": lambda e: (e.reserved_for,),
    "was": lambda e: (e.user_name,) + tuple(e.past_users),
    "past": lambda e: (e.user_name,) + tuple(e.past_users),
    "fwd": lambda e: (e.forward_target,) if e.is_forwarded else (),
    "forward": lambda e: (e.forward_target,) if e.is_forwarded else (),
}
STATUS_PREFIXES = ("status", "is")
STATUS_FILTERS = ("all", "active", "separated", "reserved", "available", "forwarded")

_FORWARD_WORDS = ("forwarded", "forward", "fwd", "forwarding")
_STATUS_SYNONYMS: Dict[Status, Tuple[str, ...]] = {
    Status.ACTIVE: ("active",),
    Status.SEPARATED: ("separated", "former"),
    Status.RESERVED: ("reserved",),
    Status.AVAILABLE: ("available", "spare", "vacant"),
}
_TOKEN = re.compile(r'(-)?(?:([A-Za-z]+):)?(?:"([^"]*)"?|(\S+))')
_PHONE_LIKE = re.compile(r"^[\d\s().+\-/x#*]+$")
_HAS_ALNUM = re.compile(r"\w")


@dataclass(frozen=True)
class Term:
    """One parsed search word."""

    text: str                     # casefolded text to look for
    field: Optional[str] = None   # a FIELD_PREFIXES / STATUS_PREFIXES key
    negate: bool = False
    digits: str = ""              # set for phone-like words with 3+ digits
    pattern: Optional[Pattern[str]] = dc_field(default=None, compare=False, repr=False)

    def found_in(self, text: str) -> bool:
        """True if the term occurs in ``text`` at the start of a word."""
        if self.pattern is None:
            return self.text in text
        return self.pattern.search(text) is not None


def _word_start_pattern(text: str) -> Optional[Pattern[str]]:
    # Words must start where a word starts ("kim" matches "Grace Kim", not
    # "Kimberley" in the middle of "Akimberley"); terms that begin with
    # punctuation, e.g. "(555)" or "#12", are matched anywhere.
    if text[:1].isalnum():
        return re.compile(r"(?<!\w)" + re.escape(text))
    return None


def parse_query(query: str) -> List[Term]:
    terms: List[Term] = []
    for match in _TOKEN.finditer(query or ""):
        negate, key, quoted, word = match.groups()
        text = quoted if quoted is not None else (word or "")
        field = key.casefold() if key else None
        if field is not None and field not in FIELD_PREFIXES and field not in STATUS_PREFIXES:
            text, field = f"{key}:{text}", None  # e.g. "http:..." - search literally
        text = text.strip().casefold()
        if not _HAS_ALNUM.search(text):
            continue
        digits = digits_only(text)
        phone_like = len(digits) >= 3 and _PHONE_LIKE.match(text) is not None
        terms.append(Term(text, field, bool(negate), digits if phone_like else "", _word_start_pattern(text)))
    return terms


def status_matches(entry: Entry, status: Optional[str]) -> bool:
    """Apply a status filter: ``None``/``"all"``, a Status value, or ``"forwarded"``."""
    if not status or status == "all":
        return True
    if status == "forwarded":
        return entry.is_forwarded
    return entry.status.value == status


def _haystack_parts(e: Entry) -> List[str]:
    parts = [
        e.number, e.number_type.label, e.status.label, *_STATUS_SYNONYMS[e.status][1:],
        e.user_name, e.user_email, e.user_phone, e.employee_id, e.position, e.department,
        e.campus, e.building, e.room, e.ticket_number, e.separation_ticket, *e.past_tickets,
        e.reserved_for, e.reserved_until, e.separated_on, e.separation_note, e.notes,
    ]
    if e.is_forwarded:
        parts += ["forwarded", "fwd", e.forward_type.label, e.forward_target]
    if not e.campus:
        parts.append("unplaced")
    return [p for p in parts if p]


def _join(parts: Iterable[str]) -> Tuple[str, str]:
    parts = [p for p in parts if p]
    text = "\n".join(parts).casefold()
    digits = "\n".join(d for d in (digits_only(p) for p in parts) if d)
    return text, digits


def _status_term(entry: Entry, text: str) -> bool:
    if text in _FORWARD_WORDS or "forwarded".startswith(text) and len(text) >= 3:
        return entry.is_forwarded
    return any(word.startswith(text) for word in _STATUS_SYNONYMS[entry.status])


class SearchIndex:
    """Pre-computes search text for a list of entries so filtering stays fast."""

    def __init__(self, entries: Iterable[Entry]) -> None:
        self._items: List[Tuple[Entry, str, str]] = []
        for entry in entries:
            text, _ = _join(_haystack_parts(entry))
            digits = "\n".join(d for d in (digits_only(entry.number), digits_only(entry.user_phone),
                                           digits_only(entry.forward_target) if entry.is_forwarded else "") if d)
            self._items.append((entry, text, digits))

    def __len__(self) -> int:
        return len(self._items)

    @property
    def entries(self) -> List[Entry]:
        return [item[0] for item in self._items]

    def filter(self, query: str = "", *, scope: Optional[Scope] = None, status: Optional[str] = None) -> List[Entry]:
        terms = parse_query(query)
        results = []
        for entry, text, digits in self._items:
            if scope is not None and not scope.contains(entry):
                continue
            if not status_matches(entry, status):
                continue
            if all(_term_matches(entry, text, digits, term) != term.negate for term in terms):
                results.append(entry)
        return results


def _term_matches(entry: Entry, text: str, digits: str, term: Term) -> bool:
    if term.field in STATUS_PREFIXES:
        return _status_term(entry, term.text)
    if term.field is not None:
        text, digits = _join(FIELD_PREFIXES[term.field](entry))
    if term.found_in(text):
        return True
    return bool(term.digits) and term.digits in digits


def matches(entry: Entry, query: str) -> bool:
    """Convenience: does a single entry match ``query``?"""
    return bool(SearchIndex([entry]).filter(query))
