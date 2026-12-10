import pytest

from phonebook.models import Entry, Status, ValidationError


def make(**kw):
    base = dict(number="2210", user_name="Grace Kim", campus="North Campus", building="Science Hall", room="Room 210")
    base.update(kw)
    return Entry(**base)


class TestAutoPlacement:
    def test_creates_missing_location_nodes_and_department(self, service):
        entry = service.add_entry(make(department="Science Faculty"))
        assert entry.location_path == "North Campus › Science Hall › Room 210"
        assert entry.campus_id and entry.building_id and entry.room_id
        assert service.last_created == [
            "campus “North Campus”", "building “Science Hall”", "room/office “Room 210”",
            "department “Science Faculty”",
        ]
        [campus] = service.location_tree()
        assert campus.buildings[0].rooms[0].name == "Room 210"

    def test_reuses_existing_nodes_case_and_space_insensitively(self, service):
        first = service.add_entry(make())
        second = service.add_entry(make(number="2211", user_name="Hiroshi", campus="  north   campus ",
                                         building="SCIENCE HALL", room="room 210"))
        assert service.last_created == []
        assert (second.campus_id, second.building_id, second.room_id) == (first.campus_id, first.building_id,
                                                                        first.room_id)
        assert second.location_path == "North Campus › Science Hall › Room 210"  # stored spelling wins

    def test_partial_and_missing_locations(self, service):
        campus_level = service.add_entry(make(number="4000", building="", room="", campus="Downtown"))
        assert campus_level.campus == "Downtown" and campus_level.building_id is None
        unplaced = service.add_entry(make(number="4501", campus="", building="", room=""))
        assert unplaced.campus_id is None and unplaced.location_path == ""

    @pytest.mark.parametrize("fields, field", [
        (dict(building=""), "building"),          # room without building
        (dict(campus=""), "campus"),              # building without campus
    ])
    def test_location_hierarchy_must_be_complete_from_the_top(self, service, fields, field):
        with pytest.raises(ValidationError) as info:
            service.add_entry(make(**fields))
        assert info.value.field == field


class TestValidation:
    def test_number_required_and_must_contain_digits(self, service):
        with pytest.raises(ValidationError) as info:
            service.add_entry(make(number="  "))
        assert info.value.field == "number"
        with pytest.raises(ValidationError, match="digits"):
            service.add_entry(make(number="TBD"))

    def test_duplicate_numbers_are_rejected_regardless_of_formatting(self, service):
        service.add_entry(make(number="(555) 201-2210"))
        with pytest.raises(ValidationError, match="already in the phonebook") as info:
            service.add_entry(make(number="555.201.2210", user_name="Someone Else"))
        assert info.value.field == "number"

    def test_active_requires_a_user(self, service):
        with pytest.raises(ValidationError) as info:
            service.add_entry(make(user_name=""))
        assert info.value.field == "user_name"
        assert service.add_entry(make(user_name="", status=Status.RESERVED)).status is Status.RESERVED

    def test_separated_requires_former_user_and_defaults_date(self, service):
        with pytest.raises(ValidationError):
            service.add_entry(make(user_name="", status=Status.SEPARATED))
        entry = service.add_entry(make(status=Status.SEPARATED))
        assert entry.separated_on == service.today()

    def test_email_and_dates_are_checked(self, service):
        with pytest.raises(ValidationError) as info:
            service.add_entry(make(user_email="not-an-email"))
        assert info.value.field == "user_email"
        with pytest.raises(ValidationError) as info:
            service.add_entry(make(status=Status.RESERVED, reserved_until="31/01/2027"))
        assert info.value.field == "reserved_until"

    def test_status_specific_details_are_cleared_for_other_statuses(self, service):
        entry = service.add_entry(make(status=Status.ACTIVE, reserved_for="x", separation_note="y"))
        assert entry.reserved_for == "" and entry.separation_note == ""


class TestEditing:
    def test_edit_records_a_readable_history_event(self, service):
        entry = service.add_entry(make(position="Professor", ticket_number="REQ-1"))
        edited = service.update_entry(entry.copy(position="Dean", ticket_number="CHG-2"))
        assert edited.position == "Dean"
        latest = service.history(entry.id)[0]
        assert latest.action == "updated"
        assert "Position: Professor → Dean" in latest.summary
        assert latest.ticket_number == "CHG-2"
        assert set(edited.past_tickets) == {"REQ-1", "CHG-2"}

    def test_unchanged_save_adds_no_history(self, service):
        entry = service.add_entry(make())
        service.update_entry(entry.copy())
        assert len(service.history(entry.id)) == 1

    def test_location_change_is_logged_as_move_and_creates_nodes(self, service):
        entry = service.add_entry(make())
        moved = service.update_entry(entry.copy(building="Library", room="Room 105"))
        assert moved.location_path == "North Campus › Library › Room 105"
        event = service.history(entry.id)[0]
        assert event.action == "moved"
        assert "Science Hall" in event.summary and "Library" in event.summary

    def test_changing_status_in_the_editor_uses_lifecycle_action(self, service):
        entry = service.add_entry(make())
        service.update_entry(entry.copy(status=Status.SEPARATED, separated_on="2026-01-31"))
        assert service.history(entry.id)[0].action == "separated"

    def test_delete_removes_entry_and_history(self, service):
        entry = service.add_entry(make())
        service.delete_entry(entry.id)
        assert service.list_entries() == []
        assert service.history(entry.id) == []
