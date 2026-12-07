"""The object graph. `build_app` is the only place that chooses implementations."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from project_status.adapters.demo.chat import DemoChat
from project_status.adapters.demo.status_log import DemoStatusLog
from project_status.adapters.demo.tracker import DemoTracker
from project_status.adapters.jira.tracker import JiraTracker
from project_status.adapters.sheets.status_log import SheetsStatusLog
from project_status.approval.memory import InMemoryApprovalStore
from project_status.approval.store import ApprovalStore
from project_status.config import Mode, Settings, load_settings, require_live_settings
from project_status.errors import ConfigError
from project_status.ports.chat import Chat
from project_status.ports.status_log import StatusLog
from project_status.ports.tracker import Tracker


@dataclass(frozen=True)
class App:
    """Everything a tool needs. Built once.

    `now` is the clock. The rest of the program takes instants as arguments
    and does not call `datetime.now` itself.
    """

    settings: Settings
    tracker: Tracker
    status_log: StatusLog
    chat: Chat
    approvals: ApprovalStore
    now: Callable[[], datetime]


def build_app(settings: Settings | None = None) -> App:
    """Build the demo app.

    This is the only branch on `STATUS_MODE`. Live mode is checked here
    before any adapter is constructed. Jira and Sheets are built next.
    Slack is a later step, so startup still stops after that.
    """
    resolved = load_settings() if settings is None else settings
    if resolved.mode is Mode.LIVE:
        require_live_settings(resolved)
        tracker = JiraTracker(resolved)
        status_log: SheetsStatusLog | None = None
        try:
            status_log = SheetsStatusLog(resolved)
        finally:
            tracker.close()
            if status_log is not None:
                status_log.close()
        raise ConfigError(
            "Live settings look ready, but the Slack adapter is not wired yet."
        )
    return App(
        settings=resolved,
        tracker=DemoTracker(zone=resolved.timezone),
        status_log=DemoStatusLog(),
        chat=DemoChat(),
        approvals=InMemoryApprovalStore(),
        now=_utc_now,
    )


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)
