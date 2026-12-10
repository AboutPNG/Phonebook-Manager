import pytest

from phonebook.models import (
    Entry,
    ForwardCondition,
    Forwarding,
    ForwardType,
    PhonebookError,
    Status,
    ValidationError,
)


@pytest.fixture
def active(service):
    return service.add_entry(Entry(
        number="2212", user_name="Daniel Okafor", user_email="daniel@example.org", user_phone="555-0100",
        employee_id="E1", position="Lab Manager", department="Science Faculty", campus="North Campus",
        building="Science Hall", room="Room 212", ticket_number="REQ-10877", notes="Desk by the window",
    ))


class TestSeparation:
    def test_keeps_number_location_position_department_and_tickets(self, service, active):
        result = service.separate(active.id, effective_date="2026-11-21", ticket="HR-OFF-2291", reason="Resigned")
        assert result.status is Status.SEPARATED
        assert result.user_name == "Daniel Okafor"  # marked as former user, not deleted
        for name in ("number", "position", "department", "campus", "building", "room", "ticket_number",
                     "notes", "employee_id", "user_email", "user_phone"):
            assert getattr(result, name) == getattr(active, name), name
        assert (result.separated_on, result.separation_ticket, result.separation_note) == (
            "2026-11-21", "HR-OFF-2291", "Resigned")
        assert set(result.past_tickets) == {"REQ-10877", "HR-OFF-2291"}
        event = service.history(active.id)[0]
        assert event.action == "separated" and event.ticket_number == "HR-OFF-2291"
        assert "Daniel Okafor" in event.summary and "2026-11-21" in event.summary

    def test_can_forward_and_clear_contact_details(self, service, active):
        result = service.separate(active.id, clear_contact=True,
                                  forwarding=Forwarding(True, ForwardType.INTERNAL, "2200"))
        assert result.user_email == "" and result.user_phone == ""
        assert result.is_forwarded and result.forward_target == "2200"
        assert result.separated_on == service.today()
        assert "forwarded to 2200" in service.history(active.id)[0].summary

    def test_only_active_numbers_can_be_separated(self, service, active):
        service.separate(active.id)
        with pytest.raises(PhonebookError, match="already"):
            service.separate(active.id)
        spare = service.add_entry(Entry(number="2299", status=Status.AVAILABLE))
        with pytest.raises(PhonebookError, match="no current user"):
            service.separate(spare.id)


class TestReservation:
    def test_reserve_clears_user_but_keeps_role_and_location(self, service, active):
        service.separate(active.id)
        result = service.reserve(active.id, reserved_for="Upcoming hire: Lab Manager", until="2027-01-31",
                                 ticket="REQ-11420")
        assert result.status is Status.RESERVED
        assert result.user_name == "" and result.user_email == ""
        assert (result.position, result.department, result.location_path) == (
            "Lab Manager", "Science Faculty", "North Campus › Science Hall › Room 212")
        assert (result.reserved_for, result.reserved_until, result.ticket_number) == (
            "Upcoming hire: Lab Manager", "2027-01-31", "REQ-11420")
        assert result.separated_on == ""  # separation details only apply to separated numbers
        assert result.past_users == ("Daniel Okafor",)
        assert "Previously Daniel Okafor, separated" in service.history(active.id)[0].summary

    def test_reserve_for_department_and_new_location(self, service):
        spare = service.add_entry(Entry(number="4500", status=Status.AVAILABLE))
        result = service.reserve(spare.id, reserved_for="Call center", department="Admissions",
                                 location=("Downtown", "Tower B", "Suite 300"))
        assert result.department == "Admissions"
        assert result.location_path == "Downtown › Tower B › Suite 300"
        assert "room/office “Suite 300”" in service.last_created

    def test_reserve_can_keep_the_name_of_the_incoming_user(self, service, active):
        result = service.reserve(active.id, reserved_for="Transfer", clear_user=False)
        assert result.status is Status.RESERVED and result.user_name == "Daniel Okafor"


class TestAssignment:
    def test_reassigning_a_separated_number(self, service, active):
        service.separate(active.id, effective_date="2026-11-21",
                         forwarding=Forwarding(True, ForwardType.INTERNAL, "2200"))
        result = service.assign(active.id, user_name="Mia Thompson", ticket="REQ-12000", clear_forwarding=True)
        assert result.status is Status.ACTIVE and result.user_name == "Mia Thompson"
        assert result.position == "Lab Manager"  # kept unless changed
        assert result.separated_on == "" and not result.is_forwarded
        assert result.ticket_number == "REQ-12000"
        assert result.past_users == ("Daniel Okafor",)
        summary = service.history(active.id)[0].summary
        assert "previously Daniel Okafor, separated 2026-11-21" in summary and "Forwarding removed" in summary

    def test_assign_requires_a_name(self, service, active):
        with pytest.raises(ValidationError) as info:
            service.assign(active.id, user_name="  ")
        assert info.value.field == "user_name"

    def test_release_makes_number_available(self, service, active):
        result = service.release(active.id, ticket="CHG-1")
        assert result.status is Status.AVAILABLE
        assert result.user_name == "" and result.position == ""
        assert result.location_path  # location kept
        with pytest.raises(PhonebookError):
            service.release(active.id)


class TestForwarding:
    def test_enable_change_and_remove(self, service, active):
        on = service.set_forwarding(active.id, Forwarding(True, ForwardType.EXTERNAL, "+1 555 010 9999",
                                                          ForwardCondition.NO_ANSWER), ticket="CHG-7")
        assert on.is_forwarded and on.forward_condition is ForwardCondition.NO_ANSWER
        assert on.status is Status.ACTIVE  # forwarding is independent of status
        event = service.history(active.id)[0]
        assert event.action == "forwarding" and event.ticket_number == "CHG-7"
        assert on.ticket_number == "REQ-10877"  # forwarding tickets go to history only

        off = service.set_forwarding(active.id, Forwarding(False, ForwardType.EXTERNAL, "+1 555 010 9999"))
        assert not off.is_forwarded
        assert "Forwarding removed" in service.history(active.id)[0].summary

    def test_forwarding_rules(self, service, active):
        with pytest.raises(ValidationError) as info:
            service.set_forwarding(active.id, Forwarding(True, ForwardType.INTERNAL, ""))
        assert info.value.field == "forward_target"
        with pytest.raises(ValidationError, match="itself"):
            service.set_forwarding(active.id, Forwarding(True, ForwardType.INTERNAL, "x2212"))
        voicemail = service.set_forwarding(active.id, Forwarding(True, ForwardType.VOICEMAIL, ""))
        assert voicemail.forward_target == "Voicemail"


def test_move_updates_ticket_and_logs_both_locations(service, active):
    result = service.move(active.id, "South Campus", "Operations Center", "Room 101", ticket="MOV-1")
    assert result.location_path == "South Campus › Operations Center › Room 101"
    assert result.ticket_number == "MOV-1"
    event = service.history(active.id)[0]
    assert event.action == "moved"
    assert "North Campus › Science Hall › Room 212" in event.summary


def test_history_is_newest_first_and_records_actor(service, active):
    service.separate(active.id)
    service.assign(active.id, user_name="Mia Thompson")
    actions = [e.action for e in service.history(active.id)]
    assert actions == ["assigned", "separated", "created"]
    assert {e.actor for e in service.history(active.id)} == {"tester"}
