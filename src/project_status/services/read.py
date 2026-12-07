"""Read path. These functions do not log, post, or store a plan."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from project_status.domain.models import Project, StatusSnapshot, require_aware
from project_status.domain.snapshot import build_snapshot, iso_week_containing, local_date
from project_status.errors import ProjectNotFound
from project_status.keys import unknown_project_message
from project_status.ports.tracker import Tracker


def list_projects(tracker: Tracker) -> list[Project]:
    """Return the projects this server is allowed to report on."""
    return tracker.list_projects()


def get_project_status(
    tracker: Tracker,
    project_key: str,
    *,
    as_of: datetime,
    zone: ZoneInfo,
    week_of: date | None = None,
) -> StatusSnapshot:
    """Return where one project stands for the week containing `week_of`.

    Omit `week_of` to use the week that contains `as_of` in `zone`.
    The same week is used to ask the tracker and to count the snapshot.
    """
    aware = require_aware(as_of, "as_of")
    anchor = week_of if week_of is not None else local_date(aware, zone)
    period = iso_week_containing(anchor)
    project = _project(tracker, project_key)
    items = tracker.list_work_items(project_key, period, as_of=aware)
    return build_snapshot(project, items, as_of=aware, zone=zone, week_of=anchor)


def _project(tracker: Tracker, project_key: str) -> Project:
    for project in tracker.list_projects():
        if project.key == project_key:
            return project
    raise ProjectNotFound(unknown_project_message(project_key))
