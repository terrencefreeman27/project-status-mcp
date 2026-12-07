"""The object graph. `build_app` is the only place that chooses implementations."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from project_status.approval.store import ApprovalStore
from project_status.config import Settings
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
    """Choose demo or live adapters and the approval store.

    Not implemented yet. Demo adapters and the store land in later steps.
    This function stays the only branch on `STATUS_MODE`.
    """
    raise NotImplementedError("build_app is implemented when the demo adapters exist.")
