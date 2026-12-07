"""Read path. These functions do not log, post, or store a plan."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from project_status.domain.models import Project, StatusSnapshot
from project_status.ports.tracker import Tracker


def list_projects(tracker: Tracker) -> list[Project]:
    """Return the projects this server is allowed to report on."""
    raise NotImplementedError("list_projects is implemented in the read-path step.")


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
    """
    raise NotImplementedError("get_project_status is implemented in the read-path step.")
