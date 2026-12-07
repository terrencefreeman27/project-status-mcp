"""Turn a working set of work items into one status snapshot.

This is the only place that counts. Adapters do not count. The renderer
does not count. Confirm does not call this again.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from project_status.domain.models import (
    Counts,
    Period,
    Project,
    StatusSnapshot,
    WorkItem,
    WorkState,
    require_aware,
)


def iso_week_containing(day: date) -> Period:
    """Monday-through-Sunday week that contains `day`."""
    monday = day - timedelta(days=day.weekday())
    return Period(start=monday, end=monday + timedelta(days=6))


def local_date(moment: datetime, zone: ZoneInfo) -> date:
    """Civil date of an aware instant in `zone`."""
    return require_aware(moment, "moment").astimezone(zone).date()


def build_snapshot(
    project: Project,
    items: list[WorkItem] | tuple[WorkItem, ...],
    *,
    as_of: datetime,
    zone: ZoneInfo,
    week_of: date | None = None,
) -> StatusSnapshot:
    """Count one project's working set.

    `items` should be every open item, plus items completed during the week.
    A done item from an earlier week is ignored, so a too-wide query cannot
    inflate "done this week".

    `week_of` is any civil date in the week you want. Omit it to use the
    week that contains `as_of` in `zone`.
    """
    aware = require_aware(as_of, "as_of")
    anchor = week_of if week_of is not None else local_date(aware, zone)
    period = iso_week_containing(anchor)

    todo = 0
    in_progress = 0
    blocked = 0
    done_in_period = 0
    blockers: list[WorkItem] = []
    completed: list[WorkItem] = []
    due_or_overdue: list[WorkItem] = []

    for item in items:
        if item.project_key != project.key:
            raise ValueError(
                f"{item.key} belongs to project {item.project_key}, not {project.key}."
            )
        if item.state is WorkState.DONE:
            if period.contains(local_date(item.updated_at, zone)):
                done_in_period += 1
                completed.append(item)
            continue
        if item.state is WorkState.TODO:
            todo += 1
        elif item.state is WorkState.IN_PROGRESS:
            in_progress += 1
        elif item.state is WorkState.BLOCKED:
            blocked += 1
            blockers.append(item)
        else:
            raise ValueError(f"No counting rule for {item.key} in state {item.state.value}.")
        if item.due_on is not None and item.due_on <= period.end:
            due_or_overdue.append(item)

    blockers.sort(key=lambda item: item.key)
    completed.sort(key=lambda item: item.key)
    due_or_overdue.sort(key=_due_sort_key)

    return StatusSnapshot(
        project=project,
        period=period,
        as_of=aware,
        counts=Counts(
            todo=todo,
            in_progress=in_progress,
            blocked=blocked,
            done_in_period=done_in_period,
        ),
        blockers=tuple(blockers),
        completed=tuple(completed),
        due_or_overdue=tuple(due_or_overdue),
    )


def _due_sort_key(item: WorkItem) -> tuple[date, str]:
    if item.due_on is None:
        raise ValueError(f"{item.key} is in the due list without a due date.")
    return (item.due_on, item.key)
