"""Where work items come from."""

from datetime import datetime
from typing import Protocol

from project_status.domain.models import Period, Project, WorkItem


class Tracker(Protocol):
    """A project tracker.

    The implementation owns the client and the map from vendor statuses
    to `WorkState`. It does not count and it does not format the weekly update.
    """

    def list_projects(self) -> list[Project]:
        """Projects this server is allowed to report on."""
        ...

    def list_work_items(
        self, project_key: str, period: Period, as_of: datetime
    ) -> list[WorkItem]:
        """Working set for one project.

        Include every open item, plus items completed during `period`.
        Do not include the historical done pile from earlier weeks.
        Date any sample rows from `as_of`. Do not read the clock again.
        Raise `ProjectNotFound` for an unknown key.
        Raise `UpstreamError` when the tracker cannot be reached. Name the
        service and the status code, not the response body.
        """
        ...
