"""The object graph. `build_app` is the only place that chooses implementations."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from project_status.adapters.demo.chat import DemoChat
from project_status.adapters.demo.status_log import DemoStatusLog
from project_status.adapters.demo.tracker import DemoTracker
from project_status.approval.memory import InMemoryApprovalStore
from project_status.approval.store import ApprovalStore
from project_status.config import Mode, Settings, load_settings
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

    This is the only branch on `STATUS_MODE`. Live adapters are a later step,
    so live mode fails here before any client is constructed.
    """
    resolved = load_settings() if settings is None else settings
    if resolved.mode is not Mode.DEMO:
        raise ConfigError("Live mode is not wired yet. Set STATUS_MODE to demo.")
    return App(
        settings=resolved,
        tracker=DemoTracker(now=_utc_now, zone=resolved.timezone),
        status_log=DemoStatusLog(),
        chat=DemoChat(),
        approvals=InMemoryApprovalStore(),
        now=_utc_now,
    )


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)
