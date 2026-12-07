"""Counting rules. Fixed dates, no clock and no network."""

from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import ValidationError
from zoneinfo import ZoneInfo

from project_status.domain.models import (
    STATUS_LOG_HEADERS,
    ActionPlan,
    AppendStatusRow,
    ChatMessage,
    Counts,
    PostChatMessage,
    Project,
    StatusLogRow,
    WorkItem,
    WorkState,
    status_log_cells,
)
from project_status.domain.snapshot import build_snapshot, iso_week_containing

PROJECT = Project(key="PORTAL", name="Northwind Portal")
AS_OF = datetime(2026, 12, 2, 15, tzinfo=UTC)
WEEK = iso_week_containing(date(2026, 12, 2))


def item(
    key: str,
    state: WorkState,
    title: str,
    *,
    updated: datetime | None = None,
    due: date | None = None,
    reason: str | None = None,
    project_key: str = "PORTAL",
) -> WorkItem:
    return WorkItem(
        id=key,
        key=key,
        project_key=project_key,
        title=title,
        state=state,
        updated_at=updated or AS_OF,
        due_on=due,
        blocked_reason=reason,
    )


def test_week_starts_on_monday_and_ends_on_sunday():
    # 2026-11-30 is Monday and 2026-12-06 is Sunday.
    assert WEEK == iso_week_containing(date(2026, 11, 30))
    assert WEEK == iso_week_containing(date(2026, 12, 6))
    assert WEEK.start == date(2026, 11, 30)
    assert WEEK.end == date(2026, 12, 6)


def test_snapshot_counts_open_work_and_this_week_only():
    snapshot = build_snapshot(
        PROJECT,
        [
            item("PORTAL-1", WorkState.TODO, "Empty state"),
            item("PORTAL-2", WorkState.IN_PROGRESS, "Status layout"),
            item("PORTAL-9", WorkState.BLOCKED, "Vendor outage", reason="Vendor outage"),
            item("PORTAL-4", WorkState.BLOCKED, "Legal copy", reason="Legal review"),
            item(
                "PORTAL-3",
                WorkState.DONE,
                "Ship the footer",
                updated=datetime(2026, 12, 1, 12, tzinfo=UTC),
            ),
            item(
                "PORTAL-8",
                WorkState.DONE,
                "Old launch",
                updated=datetime(2026, 11, 1, 12, tzinfo=UTC),
            ),
            item("PORTAL-6", WorkState.TODO, "Renew the certificate", due=date(2026, 12, 4)),
            item("PORTAL-7", WorkState.TODO, "Fix the redirect", due=date(2026, 11, 20)),
            item("PORTAL-5", WorkState.TODO, "Plan the launch", due=date(2026, 12, 20)),
        ],
        as_of=AS_OF,
        zone=ZoneInfo("UTC"),
    )

    assert snapshot.period == WEEK
    assert snapshot.counts.todo == 4
    assert snapshot.counts.in_progress == 1
    assert snapshot.counts.blocked == 2
    assert snapshot.counts.done_in_period == 1
    assert snapshot.counts.open_count == 7
    assert [blocker.key for blocker in snapshot.blockers] == ["PORTAL-4", "PORTAL-9"]
    assert [done.key for done in snapshot.completed] == ["PORTAL-3"]
    assert [due.key for due in snapshot.due_or_overdue] == ["PORTAL-7", "PORTAL-6"]


def test_empty_working_set_is_all_zeros():
    snapshot = build_snapshot(PROJECT, [], as_of=AS_OF, zone=ZoneInfo("UTC"))

    assert snapshot.counts.todo == 0
    assert snapshot.counts.open_count == 0
    assert snapshot.blockers == ()
    assert snapshot.completed == ()
    assert snapshot.due_or_overdue == ()


def test_configured_timezone_decides_which_week_a_done_item_falls_in():
    # 2026-12-07 01:00 UTC is still Sunday evening in New York, and Monday in UTC.
    updated = datetime(2026, 12, 7, 1, tzinfo=UTC)
    done = item("PORTAL-3", WorkState.DONE, "Ship the footer", updated=updated)

    new_york = build_snapshot(
        PROJECT,
        [done],
        as_of=AS_OF,
        zone=ZoneInfo("America/New_York"),
    )
    utc = build_snapshot(PROJECT, [done], as_of=AS_OF, zone=ZoneInfo("UTC"))

    assert new_york.period.end == date(2026, 12, 6)
    assert [entry.key for entry in new_york.completed] == ["PORTAL-3"]
    assert utc.period.end == date(2026, 12, 6)
    assert utc.completed == ()


def test_naive_timestamp_is_rejected():
    with pytest.raises(ValidationError, match="timezone"):
        item("PORTAL-1", WorkState.TODO, "Empty state", updated=datetime(2026, 12, 2, 15))


def test_item_from_another_project_is_rejected():
    other = item("BILL-1", WorkState.TODO, "Map invoice fields", project_key="BILL")

    with pytest.raises(ValueError, match="BILL"):
        build_snapshot(PROJECT, [other], as_of=AS_OF, zone=ZoneInfo("UTC"))


def test_status_log_cells_follow_the_header_order():
    row = StatusLogRow(
        week_ending=WEEK.end,
        project_key="PORTAL",
        project_name="Northwind Portal",
        todo=4,
        in_progress=1,
        blocked=2,
        done_in_period=1,
        open_count=7,
        blocker_summary="PORTAL-4: Legal review",
        note="Footer copy is still with legal.",
        source_as_of=AS_OF,
    )

    cells = status_log_cells(row)

    assert len(cells) == len(STATUS_LOG_HEADERS)
    assert cells[STATUS_LOG_HEADERS.index("week_ending")] == "2026-12-06"
    assert cells[STATUS_LOG_HEADERS.index("open_count")] == "7"
    assert cells[STATUS_LOG_HEADERS.index("note")] == "Footer copy is still with legal."
    assert cells[STATUS_LOG_HEADERS.index("source_as_of")] == AS_OF.isoformat()


def test_row_rejects_a_newline_and_a_drifting_open_count():
    with pytest.raises(ValidationError, match="single line"):
        StatusLogRow(
            week_ending=WEEK.end,
            project_key="PORTAL",
            project_name="Northwind Portal",
            todo=0,
            in_progress=0,
            blocked=0,
            done_in_period=0,
            open_count=0,
            blocker_summary="none",
            note="line one\nline two",
            source_as_of=AS_OF,
        )

    with pytest.raises(ValidationError, match="open_count"):
        StatusLogRow(
            week_ending=WEEK.end,
            project_key="PORTAL",
            project_name="Northwind Portal",
            todo=1,
            in_progress=0,
            blocked=0,
            done_in_period=0,
            open_count=5,
            blocker_summary="none",
            note="",
            source_as_of=AS_OF,
        )


def test_plan_holds_the_row_and_the_message_and_not_the_token():
    snapshot = build_snapshot(PROJECT, [], as_of=AS_OF, zone=ZoneInfo("UTC"))
    row = StatusLogRow(
        week_ending=snapshot.period.end,
        project_key="PORTAL",
        project_name="Northwind Portal",
        todo=0,
        in_progress=0,
        blocked=0,
        done_in_period=0,
        open_count=0,
        blocker_summary="none",
        note="",
        source_as_of=snapshot.as_of,
    )
    message = ChatMessage(channel_id="demo-channel", text="Status for Northwind Portal")
    plan = ActionPlan(
        project_key="PORTAL",
        snapshot=snapshot,
        actions=(
            AppendStatusRow(spreadsheet_id="demo-sheet", row=row),
            PostChatMessage(message=message),
        ),
        created_at=AS_OF,
        expires_at=AS_OF + timedelta(minutes=30),
    )

    assert "approval_token" not in ActionPlan.model_fields
    assert isinstance(plan.actions[0], AppendStatusRow)
    assert plan.actions[0].row == row
    assert isinstance(plan.actions[1], PostChatMessage)
    assert plan.actions[1].message == message


def test_plan_rejects_an_empty_action_list_and_a_deadline_that_is_not_later():
    snapshot = build_snapshot(PROJECT, [], as_of=AS_OF, zone=ZoneInfo("UTC"))

    with pytest.raises(ValidationError):
        ActionPlan(
            project_key="PORTAL",
            snapshot=snapshot,
            actions=(),
            created_at=AS_OF,
            expires_at=AS_OF + timedelta(minutes=30),
        )

    with pytest.raises(ValidationError, match="expires_at"):
        ActionPlan(
            project_key="PORTAL",
            snapshot=snapshot,
            actions=(
                PostChatMessage(
                    message=ChatMessage(channel_id="demo-channel", text="Status"),
                ),
            ),
            created_at=AS_OF,
            expires_at=AS_OF,
        )


def test_open_count_is_filled_after_string_numbers_are_coerced():
    counts = Counts.model_validate(
        {"todo": "1", "in_progress": "2", "blocked": "3", "done_in_period": "0"}
    )

    assert counts.open_count == 6

    with pytest.raises(ValidationError, match="open_count"):
        Counts.model_validate(
            {
                "todo": "1",
                "in_progress": "0",
                "blocked": "0",
                "done_in_period": "0",
                "open_count": "9",
            }
        )


def test_status_log_cells_neutralize_formula_text():
    row = StatusLogRow(
        week_ending=WEEK.end,
        project_key="=PORTAL",
        project_name="+Northwind",
        todo=0,
        in_progress=0,
        blocked=0,
        done_in_period=0,
        open_count=0,
        blocker_summary="@blocked",
        note="=1+1",
        source_as_of=AS_OF,
    )

    cells = dict(zip(STATUS_LOG_HEADERS, status_log_cells(row), strict=True))

    assert cells["project_key"] == "'=PORTAL"
    assert cells["project_name"] == "'+Northwind"
    assert cells["blocker_summary"] == "'@blocked"
    assert cells["note"] == "'=1+1"
    assert cells["todo"] == "0"
