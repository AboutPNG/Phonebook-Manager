import pytest

from phonebook.models import Scope
from phonebook.search import SearchIndex, parse_query


def numbers(entries):
    return sorted(e.number for e in entries)


@pytest.fixture
def index(seeded):
    return SearchIndex(seeded.list_entries())


@pytest.mark.parametrize("query, expected", [
    ("okafor", ["2212"]),                                    # user
    ("chief financial", ["(555) 203-4420"]),                 # position
    ('"Tower B"', ["4520"]),                                 # building (quoted phrase)
    ("security office", ["3310"]),                           # room
    ("REQ-11502", ["3120", "3121"]),                         # current ticket
    ("HR-OFF-1984", ["2002"]),                               # past ticket (history)
    ("hunt group 4439", ["(555) 203-4500"]),                 # forwarding destination
    ("spring term", ["4412"]),                               # reserved-for text
    ("fume hoods", ["2230"]),                                # notes
])
def test_matches_every_kind_of_field(index, query, expected):
    assert numbers(index.filter(query)) == expected


def test_words_match_at_word_starts(index):
    assert numbers(index.filter("kim")) == ["2210"]               # "Grace Kim"
    assert index.filter("race kim") == []                         # not mid-word
    room_12 = numbers(index.filter("room 12"))
    assert room_12 == ["3301"] and "2212" not in room_12          # "12" is not a substring hit
    assert len(index.filter("tower")) == 10                       # Tower A (9) + Tower B (1)


def test_words_must_all_match(index):
    assert numbers(index.filter("help desk technician")) == ["3012", "3013"]
    assert numbers(index.filter('"help desk technician" separated')) == ["3012"]


def test_digits_match_regardless_of_formatting(index):
    assert "(555) 203-4420" in numbers(index.filter("2034420"))
    assert "(555) 203-4420" in numbers(index.filter("555.203.4420"))
    assert numbers(index.filter("x4402")) == ["4402"]


def test_field_prefixes(index):
    assert numbers(index.filter("dept:admissions room:suite")) == ["4430", "4431", "4520"]
    assert numbers(index.filter("campus:downtown status:separated")) == ["4402"]
    assert numbers(index.filter("was:noah")) == ["2002"]
    assert index.filter("user:noah") == []


def test_status_and_forwarding_words(index):
    assert len(index.filter("status:reserved")) == 5
    assert len(index.filter("is:forwarded")) == 8
    assert numbers(index.filter("status:reserved is:forwarded")) == ["(555) 203-4500"]
    assert len(index.filter("separated")) == 4  # plain word matches the status too
    assert len(index.filter("spare")) == 2


def test_negation(index):
    science = index.filter("campus:north building:science")
    not_active = index.filter("campus:north building:science -status:active")
    assert numbers(not_active) == ["2212", "2215"]
    assert len(not_active) < len(science)


def test_scope_and_status_filter(index, seeded):
    tower_a = next(b for c in seeded.location_tree() for b in c.buildings if b.name == "Tower A")
    scope = Scope("building", tower_a.id)
    assert len(index.filter(scope=scope)) == 9
    assert numbers(index.filter("finance", scope=scope, status="separated")) == ["4402"]
    assert numbers(index.filter(scope=Scope(Scope.UNPLACED))) == ["(555) 203-4500", "(555) 203-4501"]
    assert len(index.filter(status="forwarded")) == 8


def test_empty_query_and_odd_input(index):
    assert len(index.filter("")) == len(index)
    assert len(index.filter('  "  ')) == len(index)
    assert index.filter("zzz-no-match") == []
    assert parse_query("http://x")[0].field is None  # unknown prefix searched literally
