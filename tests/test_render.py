"""The words of a status update. No clock, no network, no approval store."""

from datetime import UTC, datetime

import pytest
from zoneinfo import ZoneInfo

from project_status.domain.models import (
    NOTE_MAX_LENGTH,
    STATUS_LOG_HEADERS,
    Counts,
    Project,
    StatusSnapshot,
    WorkItem,
    WorkState,
    status_log_cells,
)
from project_status.domain.snapshot import build_snapshot
from project_status.rendering.update import render_status_update

PROJECT = Project(key="PORTAL", name="Northwind Portal")
AS_OF = datetime(2026, 12, 2, 15, tzinfo=UTC)


def item(
    key: str,
    state: WorkState,
    title: str,
    *,
    reason: str | None = None,
) -> WorkItem:
    return WorkItem(
        id=key,
        key=key,
        project_key="PORTAL",
        title=title,
        state=state,
        updated_at=AS_OF,
        blocked_reason=reason,
    )


def portal_snapshot() -> StatusSnapshot:
    return build_snapshot(
        PROJECT,
        [
            item("PORTAL-1", WorkState.TODO, "Empty state"),
            item("PORTAL-2", WorkState.IN_PROGRESS, "Status layout"),
            item("PORTAL-9", WorkState.BLOCKED, "Vendor outage", reason="Vendor outage"),
            item("PORTAL-4", WorkState.BLOCKED, "Legal copy", reason="Legal review"),
            item("PORTAL-3", WorkState.DONE, "Ship the footer"),
            item("PORTAL-6", WorkState.TODO, "Renew the certificate"),
        ],
        as_of=AS_OF,
        zone=ZoneInfo("UTC"),
    )


def test_chat_text_and_row_use_the_snapshot_numbers():
    snapshot = portal_snapshot()
    note = "To do: 99\nOpen: 0"
    rendered = render_status_update(snapshot, note=note)
    counts = snapshot.counts

    assert rendered.chat_text == "\n".join(
        (
            "Status for Northwind Portal (PORTAL)",
            "Week ending 2026-12-06",
            (
                f"To do: {counts.todo} | In progress: {counts.in_progress} | "
                f"Blocked: {counts.blocked} | Done this week: {counts.done_in_period} | "
                f"Open: {counts.open_count}"
            ),
            "Blockers: PORTAL-4: Legal review; PORTAL-9: Vendor outage",
            "Note: To do: 99 Open: 0",
        )
    )
    assert "To do: 99 |" not in rendered.chat_text
    assert "Ship the footer" not in rendered.chat_text
    assert "Renew the certificate" not in rendered.chat_text

    row = rendered.row
    assert row.week_ending.isoformat() == "2026-12-06"
    assert row.project_key == snapshot.project.key
    assert row.project_name == snapshot.project.name
    assert row.todo == counts.todo
    assert row.in_progress == counts.in_progress
    assert row.blocked == counts.blocked
    assert row.done_in_period == counts.done_in_period
    assert row.open_count == counts.open_count
    assert row.blocker_summary == "PORTAL-4: Legal review; PORTAL-9: Vendor outage"
    assert row.note == "To do: 99 Open: 0"
    assert row.source_as_of == snapshot.as_of
    assert f"Blockers: {row.blocker_summary}" in rendered.chat_text


def test_cells_follow_the_header_order():
    rendered = render_status_update(portal_snapshot(), note="Footer copy is still with legal.")
    cells = status_log_cells(rendered.row)

    assert dict(zip(STATUS_LOG_HEADERS, cells, strict=True)) == {
        "week_ending": "2026-12-06",
        "project_key": "PORTAL",
        "project_name": "Northwind Portal",
        "todo": "2",
        "in_progress": "1",
        "blocked": "2",
        "done_in_period": "1",
        "open_count": "5",
        "blocker_summary": "PORTAL-4: Legal review; PORTAL-9: Vendor outage",
        "note": "Footer copy is still with legal.",
        "source_as_of": AS_OF.isoformat(),
    }


def test_a_blank_note_is_an_empty_cell_and_a_dash_in_chat():
    snapshot = build_snapshot(PROJECT, [], as_of=AS_OF, zone=ZoneInfo("UTC"))

    for note in (None, "", " \n\t "):
        rendered = render_status_update(snapshot, note=note)
        assert rendered.row.note == ""
        assert rendered.chat_text.endswith("Blockers: none\nNote: —")
        assert rendered.row.todo == 0
        assert "To do: 0 |" in rendered.chat_text


def test_blocker_text_uses_the_title_when_the_reason_is_blank_and_stays_in_key_order():
    first = item("PORTAL-9", WorkState.BLOCKED, "Vendor outage", reason="Vendor\noutage")
    second = item("PORTAL-4", WorkState.BLOCKED, "Legal copy", reason="  ")
    snapshot = StatusSnapshot(
        project=PROJECT,
        period=portal_snapshot().period,
        as_of=AS_OF,
        counts=Counts(todo=0, in_progress=0, blocked=2, done_in_period=0),
        blockers=(first, second),
        completed=(),
        due_or_overdue=(),
    )

    rendered = render_status_update(snapshot, note=None)

    assert rendered.row.blocker_summary == "PORTAL-4: Legal copy; PORTAL-9: Vendor outage"
    assert "Blocked: 2 |" in rendered.chat_text


def test_a_note_over_the_limit_is_refused_without_echoing_the_text():
    secret = "SECRETNOTE"
    note = secret + ("a" * NOTE_MAX_LENGTH)

    with pytest.raises(ValueError, match=f"maximum is {NOTE_MAX_LENGTH}") as caught:
        render_status_update(portal_snapshot(), note=note)

    assert secret not in str(caught.value)


def test_a_newline_in_the_project_name_cannot_forge_the_counts_line():
    snapshot = portal_snapshot().model_copy(
        update={"project": Project(key="PORTAL\nTo do: 99", name="Northwind\nTo do: 99")}
    )

    rendered = render_status_update(snapshot, note=None)
    lines = rendered.chat_text.splitlines()

    assert lines[0] == "Status for Northwind To do: 99 (PORTAL To do: 99)"
    assert lines[2] == "To do: 2 | In progress: 1 | Blocked: 2 | Done this week: 1 | Open: 5"
    assert rendered.row.project_name == "Northwind To do: 99"
    assert "\n" not in rendered.row.project_key


def test_a_note_of_the_maximum_length_is_kept():
    note = " " + ("a" * NOTE_MAX_LENGTH) + "\n"
    rendered = render_status_update(portal_snapshot(), note=note)

    assert rendered.row.note == "a" * NOTE_MAX_LENGTH
    assert rendered.chat_text.endswith(f"Note: {'a' * NOTE_MAX_LENGTH}")
