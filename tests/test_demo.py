"""Demo ports. Fixed clock, no network, no approval store."""

from datetime import UTC, date, datetime, timedelta

import pytest
from zoneinfo import ZoneInfo

from project_status.adapters.demo.chat import DemoChat
from project_status.adapters.demo.sample import (
    DEMO_CHANNEL_ID,
    DEMO_SPREADSHEET_ID,
    DemoRecord,
)
from project_status.adapters.demo.status_log import DemoStatusLog
from project_status.adapters.demo.tracker import DemoTracker
from project_status.domain.models import ChatMessage, StatusLogRow, WorkState
from project_status.domain.snapshot import iso_week_containing, local_date
from project_status.errors import DestinationMismatch, ProjectNotFound

NOW = datetime(2026, 12, 2, 15, tzinfo=UTC)
TODAY = date(2026, 12, 2)
THIS_WEEK = iso_week_containing(TODAY)
OLD_DAY = TODAY - timedelta(days=40)


def tracker(zone: ZoneInfo | None = None, records: tuple[DemoRecord, ...] | None = None) -> DemoTracker:
    return DemoTracker(zone=zone or ZoneInfo("UTC"), records=records)


def by_key(items: list, key: str):
    return next(item for item in items if item.key == key)


def test_list_projects_returns_the_two_sample_projects():
    projects = tracker().list_projects()

    assert [(project.key, project.name) for project in projects] == [
        ("PORTAL", "Northwind Portal"),
        ("BILL", "Harbor Billing"),
    ]


def test_current_week_includes_open_work_and_drops_an_older_done_item():
    items = tracker().list_work_items("PORTAL", THIS_WEEK, as_of=NOW)
    keys = [item.key for item in items]

    assert keys == [
        "PORTAL-18",
        "PORTAL-15",
        "PORTAL-16",
        "PORTAL-12",
        "PORTAL-19",
        "PORTAL-21",
        "PORTAL-22",
    ]
    assert "PORTAL-7" not in keys
    assert by_key(items, "PORTAL-12").state is WorkState.DONE
    assert local_date(by_key(items, "PORTAL-12").updated_at, ZoneInfo("UTC")) == TODAY


def test_messy_fields_stay_visible_and_odd_statuses_are_mapped():
    items = tracker().list_work_items("PORTAL", THIS_WEEK, as_of=NOW)
    empty_state = by_key(items, "PORTAL-18")
    in_review = by_key(items, "PORTAL-15")
    legal = by_key(items, "PORTAL-16")
    banner = by_key(items, "PORTAL-21")
    missing_title = by_key(items, "PORTAL-22")
    certificate = by_key(items, "PORTAL-19")

    assert empty_state.assignee is None
    assert empty_state.url is None
    assert empty_state.due_on is None
    assert in_review.state is WorkState.IN_PROGRESS
    assert legal.state is WorkState.BLOCKED
    assert legal.blocked_reason == "Waiting on legal"
    assert banner.state is WorkState.BLOCKED
    assert banner.blocked_reason is None
    assert missing_title.title == "(no title)"
    assert missing_title.assignee is None
    assert missing_title.url is None
    assert certificate.due_on == TODAY


def test_an_older_week_keeps_that_weeks_done_item_and_the_open_work():
    items = tracker().list_work_items("PORTAL", iso_week_containing(OLD_DAY), as_of=NOW)
    keys = [item.key for item in items]

    assert "PORTAL-7" in keys
    assert "PORTAL-12" not in keys
    assert "PORTAL-18" in keys
    assert by_key(items, "PORTAL-7").state is WorkState.DONE


def test_billing_has_its_own_working_set():
    items = tracker().list_work_items("BILL", THIS_WEEK, as_of=NOW)
    keys = [item.key for item in items]

    assert keys == ["BILL-3", "BILL-7", "BILL-1", "BILL-9"]
    assert by_key(items, "BILL-7").state is WorkState.BLOCKED
    assert by_key(items, "BILL-7").blocked_reason == "Finance hasn't confirmed rounding"
    assert by_key(items, "BILL-9").assignee is None
    assert by_key(items, "BILL-9").url is None


def test_dates_follow_the_injected_zone():
    moment = datetime(2026, 12, 7, 1, tzinfo=UTC)
    new_york = DemoTracker(zone=ZoneInfo("America/New_York"))
    utc = DemoTracker(zone=ZoneInfo("UTC"))
    ny_week = iso_week_containing(date(2026, 12, 6))
    utc_week = iso_week_containing(date(2026, 12, 7))

    ny_done = by_key(new_york.list_work_items("PORTAL", ny_week, as_of=moment), "PORTAL-12")
    utc_done = by_key(utc.list_work_items("PORTAL", utc_week, as_of=moment), "PORTAL-12")

    assert local_date(ny_done.updated_at, ZoneInfo("America/New_York")) == date(2026, 12, 6)
    assert local_date(utc_done.updated_at, ZoneInfo("UTC")) == date(2026, 12, 7)
    assert by_key(
        new_york.list_work_items("PORTAL", ny_week, as_of=moment), "PORTAL-19"
    ).due_on == date(2026, 12, 6)


def test_unknown_project_names_list_projects():
    with pytest.raises(ProjectNotFound, match="list_projects") as caught:
        tracker().list_work_items("NOPE", THIS_WEEK, as_of=NOW)

    assert str(caught.value).startswith("project_not_found:")


def test_an_unmapped_status_is_refused():
    bad = DemoRecord(
        id="10099",
        key="PORTAL-99",
        project_key="PORTAL",
        title="Mystery column",
        status="???",
        assignee=None,
        updated_days_ago=0,
        due_in_days=None,
        blocked_reason=None,
        url=None,
    )

    with pytest.raises(ValueError, match="No status mapping for '\\?\\?\\?' on PORTAL-99"):
        tracker(records=(bad,)).list_work_items("PORTAL", THIS_WEEK, as_of=NOW)


def test_a_naive_clock_is_rejected():
    naive = DemoTracker(zone=ZoneInfo("UTC"))

    with pytest.raises(ValueError, match="timezone"):
        naive.list_work_items("PORTAL", THIS_WEEK, as_of=datetime(2026, 12, 2, 15))


def test_status_log_stores_the_row_it_is_given():
    log = DemoStatusLog()
    row = _row(note="Footer copy is still with legal.")

    assert log.destination_id() == DEMO_SPREADSHEET_ID
    assert log.append(DEMO_SPREADSHEET_ID, row) == "appended row 1 on sheet demo-sheet"
    assert log.rows() == (row,)
    assert log.append(DEMO_SPREADSHEET_ID, row) == "appended row 2 on sheet demo-sheet"
    assert len(log.rows()) == 2


def test_status_log_refuses_a_different_spreadsheet_before_storing():
    log = DemoStatusLog()
    row = _row(note="SECRETNOTE")

    with pytest.raises(DestinationMismatch, match="demo-sheet") as caught:
        log.append("other-sheet", row)

    assert "SECRETNOTE" not in str(caught.value)
    assert log.rows() == ()


def test_chat_stores_the_message_it_is_given():
    chat = DemoChat()
    message = ChatMessage(
        channel_id=DEMO_CHANNEL_ID,
        text="Status for Northwind Portal\nTo do: 2",
    )

    assert chat.destination_id() == DEMO_CHANNEL_ID
    assert chat.post(message) == "posted message 1 to demo-channel"
    assert chat.messages() == (message,)
    assert chat.messages()[0].text == "Status for Northwind Portal\nTo do: 2"


def test_chat_refuses_a_different_channel_before_storing():
    chat = DemoChat()
    message = ChatMessage(channel_id="C999", text="SECRETNOTE")

    with pytest.raises(DestinationMismatch, match="demo-channel") as caught:
        chat.post(message)

    assert "SECRETNOTE" not in str(caught.value)
    assert chat.messages() == ()


def _row(note: str) -> StatusLogRow:
    return StatusLogRow(
        week_ending=THIS_WEEK.end,
        project_key="PORTAL",
        project_name="Northwind Portal",
        todo=2,
        in_progress=1,
        blocked=2,
        done_in_period=1,
        open_count=5,
        blocker_summary="PORTAL-16: Waiting on legal",
        note=note,
        source_as_of=NOW,
    )
