"""Fictional demo projects.

Dates are offsets from the clock the tracker is given. Nothing here is a
fixed calendar day, so "done this week" stays in the current week.

Statuses are the words a tracker might send. `STATUS_MAP` is the only
translation into `WorkState`. A status that is not in the map is an error.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from project_status.domain.models import Project, WorkItem, WorkState
from project_status.domain.snapshot import local_date

DEMO_SPREADSHEET_ID = "demo-sheet"
DEMO_CHANNEL_ID = "demo-channel"

DEMO_PROJECTS: tuple[Project, ...] = (
    Project(
        key="PORTAL",
        name="Northwind Portal",
        url="https://demo.example/projects/PORTAL",
    ),
    Project(
        key="BILL",
        name="Harbor Billing",
        url="https://demo.example/projects/BILL",
    ),
)

STATUS_MAP: dict[str, WorkState] = {
    "To Do": WorkState.TODO,
    "In Progress": WorkState.IN_PROGRESS,
    "In Review": WorkState.IN_PROGRESS,
    "Blocked": WorkState.BLOCKED,
    "Waiting for legal": WorkState.BLOCKED,
    "Waiting for finance": WorkState.BLOCKED,
    "Done": WorkState.DONE,
}


@dataclass(frozen=True)
class DemoRecord:
    """One raw ticket, before statuses and blank fields are cleaned up."""

    id: str
    key: str
    project_key: str
    title: str | None
    status: str
    assignee: str | None
    updated_days_ago: int
    due_in_days: int | None
    blocked_reason: str | None
    url: str | None

    def to_work_item(self, now: datetime, zone: ZoneInfo) -> WorkItem:
        """Build a work item dated from `now` in `zone`."""
        state = STATUS_MAP.get(self.status)
        if state is None:
            raise ValueError(f"No status mapping for {self.status!r} on {self.key}.")
        today = local_date(now, zone)
        updated_day = today - timedelta(days=self.updated_days_ago)
        updated_at = datetime(
            updated_day.year,
            updated_day.month,
            updated_day.day,
            12,
            tzinfo=zone,
        )
        due_on = None
        if self.due_in_days is not None:
            due_on = today + timedelta(days=self.due_in_days)
        return WorkItem(
            id=self.id,
            key=self.key,
            project_key=self.project_key,
            title=_filled_title(self.title),
            state=state,
            assignee=_blank_to_none(self.assignee),
            updated_at=updated_at,
            due_on=due_on,
            blocked_reason=_blank_to_none(self.blocked_reason),
            url=_blank_to_none(self.url),
        )


def _filled_title(title: str | None) -> str:
    if title is None:
        return "(no title)"
    stripped = title.strip()
    if not stripped:
        return "(no title)"
    return stripped


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    return stripped


# Offsets are whole days from the injected clock. Zero is "today".
# Forty days ago is an older done ticket, outside the current week.
SAMPLE_RECORDS: tuple[DemoRecord, ...] = (
    DemoRecord(
        id="10018",
        key="PORTAL-18",
        project_key="PORTAL",
        title="Empty state for the project list",
        status="To Do",
        assignee=None,
        updated_days_ago=2,
        due_in_days=None,
        blocked_reason=None,
        url=None,
    ),
    DemoRecord(
        id="10015",
        key="PORTAL-15",
        project_key="PORTAL",
        title="Status page layout",
        status="In Review",
        assignee="Avery Chen",
        updated_days_ago=1,
        due_in_days=None,
        blocked_reason=None,
        url="https://demo.example/browse/PORTAL-15",
    ),
    DemoRecord(
        id="10016",
        key="PORTAL-16",
        project_key="PORTAL",
        title="Legal copy for the footer",
        status="Waiting for legal",
        assignee="Sam Patel",
        updated_days_ago=3,
        due_in_days=None,
        blocked_reason="Waiting on legal",
        url="https://demo.example/browse/PORTAL-16",
    ),
    DemoRecord(
        id="10012",
        key="PORTAL-12",
        project_key="PORTAL",
        title="Pick the typeface",
        status="Done",
        assignee="Avery Chen",
        updated_days_ago=0,
        due_in_days=None,
        blocked_reason=None,
        url="https://demo.example/browse/PORTAL-12",
    ),
    DemoRecord(
        id="10019",
        key="PORTAL-19",
        project_key="PORTAL",
        title="Renew the TLS certificate",
        status="To Do",
        assignee=None,
        updated_days_ago=4,
        due_in_days=0,
        blocked_reason=None,
        url=None,
    ),
    DemoRecord(
        id="10021",
        key="PORTAL-21",
        project_key="PORTAL",
        title="Homepage banner is stuck",
        status="Blocked",
        assignee=None,
        updated_days_ago=1,
        due_in_days=None,
        blocked_reason=None,
        url=None,
    ),
    DemoRecord(
        id="10022",
        key="PORTAL-22",
        project_key="PORTAL",
        title="   ",
        status="To Do",
        assignee="  ",
        updated_days_ago=6,
        due_in_days=None,
        blocked_reason=None,
        url="  ",
    ),
    DemoRecord(
        id="10007",
        key="PORTAL-7",
        project_key="PORTAL",
        title="Launch the old homepage",
        status="Done",
        assignee="Avery Chen",
        updated_days_ago=40,
        due_in_days=None,
        blocked_reason=None,
        url=None,
    ),
    DemoRecord(
        id="20003",
        key="BILL-3",
        project_key="BILL",
        title="Map old invoice fields",
        status="In Progress",
        assignee="Riley Nguyen",
        updated_days_ago=1,
        due_in_days=None,
        blocked_reason=None,
        url="https://demo.example/browse/BILL-3",
    ),
    DemoRecord(
        id="20007",
        key="BILL-7",
        project_key="BILL",
        title="Tax rounding",
        status="Waiting for finance",
        assignee="Riley Nguyen",
        updated_days_ago=2,
        due_in_days=None,
        blocked_reason="Finance hasn't confirmed rounding",
        url="https://demo.example/browse/BILL-7",
    ),
    DemoRecord(
        id="20001",
        key="BILL-1",
        project_key="BILL",
        title="Export last quarter",
        status="Done",
        assignee="Riley Nguyen",
        updated_days_ago=0,
        due_in_days=None,
        blocked_reason=None,
        url="https://demo.example/browse/BILL-1",
    ),
    DemoRecord(
        id="20009",
        key="BILL-9",
        project_key="BILL",
        title="Write the rollback note",
        status="To Do",
        assignee=None,
        updated_days_ago=5,
        due_in_days=None,
        blocked_reason=None,
        url=None,
    ),
    DemoRecord(
        id="20002",
        key="BILL-2",
        project_key="BILL",
        title="Import the 2019 archive",
        status="Done",
        assignee=None,
        updated_days_ago=40,
        due_in_days=None,
        blocked_reason=None,
        url=None,
    ),
)
