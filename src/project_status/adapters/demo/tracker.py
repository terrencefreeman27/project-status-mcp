"""Demo tracker. No network.

The timezone is passed in. Each request passes one `as_of` instant, and
sample dates are taken from that instant. This module does not call
`datetime.now`.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from project_status.adapters.demo.sample import DEMO_PROJECTS, SAMPLE_RECORDS, DemoRecord
from project_status.domain.models import Period, Project, WorkItem, WorkState
from project_status.domain.snapshot import local_date
from project_status.errors import ProjectNotFound


class DemoTracker:
    """The two sample projects. Dates come from the `as_of` of each request."""

    def __init__(
        self,
        *,
        zone: ZoneInfo,
        records: tuple[DemoRecord, ...] | None = None,
    ) -> None:
        self._zone = zone
        self._records = SAMPLE_RECORDS if records is None else records

    def list_projects(self) -> list[Project]:
        """Northwind Portal and Harbor Billing, in that order."""
        return list(DEMO_PROJECTS)

    def list_work_items(
        self, project_key: str, period: Period, as_of: datetime
    ) -> list[WorkItem]:
        """Open items, plus items completed during `period`.

        A done item from an earlier week is left out. Catalog order is kept.
        Sample dates are offsets from `as_of`, not from a second clock read.
        """
        known = {project.key for project in DEMO_PROJECTS}
        if project_key not in known:
            raise ProjectNotFound(
                f"No project {project_key}. Use list_projects to see the keys."
            )
        items: list[WorkItem] = []
        for record in self._records:
            if record.project_key != project_key:
                continue
            item = record.to_work_item(as_of, self._zone)
            if _done_outside(item, period, self._zone):
                continue
            items.append(item)
        return items


def _done_outside(item: WorkItem, period: Period, zone: ZoneInfo) -> bool:
    if item.state is not WorkState.DONE:
        return False
    return not period.contains(local_date(item.updated_at, zone))
