"""Preview and confirm.

`preview_status_update` may read the tracker and ask the log and chat for
their destination ids. It must not call `append` or `post`.

`confirm_action` does not take a tracker. It runs the stored plan.
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from project_status.approval.store import ApprovalStore
from project_status.domain.models import ConfirmResult, Preview
from project_status.ports.chat import Chat
from project_status.ports.status_log import StatusLog
from project_status.ports.tracker import Tracker


def preview_status_update(
    tracker: Tracker,
    status_log: StatusLog,
    chat: Chat,
    approvals: ApprovalStore,
    *,
    project_key: str,
    post_to_log: bool,
    post_to_chat: bool,
    note: str | None,
    as_of: datetime,
    zone: ZoneInfo,
    ttl_seconds: int,
    week_of: date | None = None,
) -> Preview:
    """Build a plan from the tracker, store it, and return the token. Do not write."""
    raise NotImplementedError(
        "preview_status_update is implemented in the preview-and-confirm step."
    )


def confirm_action(
    approvals: ApprovalStore,
    status_log: StatusLog,
    chat: Chat,
    approval_token: str,
    *,
    as_of: datetime,
) -> ConfirmResult:
    """Run the plan stored for `approval_token`, or return the result already stored.

    There is no tracker argument. Counts and text come from the stored plan.
    Call `release` only when no write was attempted. After `append` or `post`
    has been called, finish with `complete` or `close_partial` instead.
    """
    raise NotImplementedError("confirm_action is implemented in the preview-and-confirm step.")
