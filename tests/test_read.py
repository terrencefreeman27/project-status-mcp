"""Read path against the demo tracker. No MCP tools and no network."""

from datetime import UTC, date, datetime, timedelta

import pytest
from zoneinfo import ZoneInfo

from project_status.adapters.demo.sample import DEMO_CHANNEL_ID, DEMO_SPREADSHEET_ID
from project_status.adapters.demo.tracker import DemoTracker
from project_status.config import Mode, Settings
from project_status.domain.models import WorkState
from project_status.domain.snapshot import iso_week_containing, local_date
from project_status.errors import ConfigError, ProjectNotFound
from project_status.services.read import get_project_status, list_projects
from project_status.wiring import build_app

NOW = datetime(2026, 12, 2, 15, tzinfo=UTC)
TODAY = date(2026, 12, 2)
ZONE = ZoneInfo("UTC")
SECRET = "super-secret-token-value"


def demo_tracker() -> DemoTracker:
    return DemoTracker(zone=ZONE)


def demo_settings(zone: str = "UTC") -> Settings:
    return Settings(
        mode=Mode.DEMO,
        timezone=ZoneInfo(zone),
        approval_ttl_seconds=1800,
        project_keys=(),
        jira_base_url=None,
        jira_email=None,
        jira_api_token=None,
        google_service_account_file=None,
        sheets_spreadsheet_id=None,
        slack_bot_token=None,
        slack_channel_id=None,
    )


def test_list_projects_returns_the_demo_boards():
    projects = list_projects(demo_tracker())

    assert [(project.key, project.name) for project in projects] == [
        ("PORTAL", "Northwind Portal"),
        ("BILL", "Harbor Billing"),
    ]


def test_portal_status_counts_the_messy_board_for_this_week():
    snapshot = get_project_status(demo_tracker(), "PORTAL", as_of=NOW, zone=ZONE)
    counts = snapshot.counts

    assert snapshot.project.name == "Northwind Portal"
    assert snapshot.period == iso_week_containing(TODAY)
    assert counts.todo == 3
    assert counts.in_progress == 1
    assert counts.blocked == 2
    assert counts.done_in_period == 1
    assert counts.open_count == 6
    assert [item.key for item in snapshot.blockers] == ["PORTAL-16", "PORTAL-21"]
    assert snapshot.blockers[0].blocked_reason == "Waiting on legal"
    assert snapshot.blockers[1].blocked_reason is None
    assert snapshot.blockers[1].title == "Homepage banner is stuck"
    assert [item.key for item in snapshot.completed] == ["PORTAL-12"]
    assert [item.key for item in snapshot.due_or_overdue] == ["PORTAL-19"]
    assert snapshot.due_or_overdue[0].due_on == TODAY
    assert "Launch the old homepage" not in [item.title for item in snapshot.completed]


def test_billing_status_names_the_finance_blocker():
    snapshot = get_project_status(demo_tracker(), "BILL", as_of=NOW, zone=ZONE)

    assert snapshot.counts.todo == 1
    assert snapshot.counts.in_progress == 1
    assert snapshot.counts.blocked == 1
    assert snapshot.counts.done_in_period == 1
    assert [item.key for item in snapshot.blockers] == ["BILL-7"]
    assert snapshot.blockers[0].blocked_reason == "Finance hasn't confirmed rounding"
    assert snapshot.blockers[0].state is WorkState.BLOCKED


def test_an_older_week_keeps_that_weeks_finished_work():
    older = TODAY - timedelta(days=40)
    snapshot = get_project_status(
        demo_tracker(),
        "PORTAL",
        as_of=NOW,
        zone=ZONE,
        week_of=older,
    )

    assert snapshot.period == iso_week_containing(older)
    assert [item.key for item in snapshot.completed] == ["PORTAL-7"]
    assert snapshot.counts.done_in_period == 1
    assert snapshot.counts.todo == 3
    assert snapshot.due_or_overdue == ()


def test_week_of_any_day_uses_that_monday_to_sunday():
    explicit = get_project_status(
        demo_tracker(),
        "PORTAL",
        as_of=NOW,
        zone=ZONE,
        week_of=date(2026, 12, 4),
    )
    omitted = get_project_status(demo_tracker(), "PORTAL", as_of=NOW, zone=ZONE)

    assert explicit.period == omitted.period
    assert explicit.counts == omitted.counts


def test_unknown_project_points_at_list_projects():
    with pytest.raises(ProjectNotFound, match="list_projects") as caught:
        get_project_status(demo_tracker(), "NOPE", as_of=NOW, zone=ZONE)

    assert str(caught.value).startswith("project_not_found:")


def test_a_naive_clock_is_rejected():
    with pytest.raises(ValueError, match="timezone"):
        get_project_status(
            demo_tracker(),
            "PORTAL",
            as_of=datetime(2026, 12, 2, 15),
            zone=ZONE,
        )


def test_monday_midnight_in_new_york_uses_that_one_instant():
    # 2026-12-07 05:00 UTC is Monday 00:00 in New York (eastern standard time).
    as_of = datetime(2026, 12, 7, 5, tzinfo=UTC)
    zone = ZoneInfo("America/New_York")
    snapshot = get_project_status(DemoTracker(zone=zone), "PORTAL", as_of=as_of, zone=zone)

    assert snapshot.period.start == date(2026, 12, 7)
    assert snapshot.period.end == date(2026, 12, 13)
    done = next(item for item in snapshot.completed if item.key == "PORTAL-12")
    assert local_date(done.updated_at, zone) == date(2026, 12, 7)
    certificate = next(item for item in snapshot.due_or_overdue if item.key == "PORTAL-19")
    assert certificate.due_on == date(2026, 12, 7)


def test_build_app_wires_demo_and_refuses_live_mode():
    app = build_app(demo_settings("America/New_York"))
    as_of = app.now()
    snapshot = get_project_status(
        app.tracker,
        "PORTAL",
        as_of=as_of,
        zone=app.settings.timezone,
    )

    assert [project.key for project in list_projects(app.tracker)] == ["PORTAL", "BILL"]
    assert app.status_log.destination_id() == DEMO_SPREADSHEET_ID
    assert app.chat.destination_id() == DEMO_CHANNEL_ID
    assert snapshot.counts.todo == 3
    assert snapshot.counts.done_in_period == 1
    assert snapshot.due_or_overdue[0].key == "PORTAL-19"
    assert snapshot.due_or_overdue[0].due_on == local_date(as_of, ZoneInfo("America/New_York"))

    live = Settings(
        mode=Mode.LIVE,
        timezone=ZONE,
        approval_ttl_seconds=1800,
        project_keys=("PORTAL",),
        jira_base_url="https://example.atlassian.net",
        jira_email="owner@example.com",
        jira_api_token=SECRET,
        google_service_account_file="/tmp/service-account.json",
        sheets_spreadsheet_id="sheet-123",
        slack_bot_token=SECRET,
        slack_channel_id="C123",
    )
    with pytest.raises(ConfigError) as caught:
        build_app(live)
    message = str(caught.value)
    assert "SLACK_BOT_TOKEN" in message
    assert "GOOGLE_SERVICE_ACCOUNT_FILE" in message
    assert "not wired" not in message
    assert SECRET not in message
    assert "owner@example.com" not in message
