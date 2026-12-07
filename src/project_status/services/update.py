"""Preview and confirm.

`preview_status_update` reads the tracker and asks the log and chat for
their destination ids. It does not call `append` or `post`.

`confirm_action` does not take a tracker. It runs the stored plan.
`release` is called only when a destination check fails before any write.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from project_status.approval.store import ApprovalStore
from project_status.domain.models import (
    ActionPlan,
    ActionResult,
    AppendStatusRow,
    ChatMessage,
    ConfirmOutcome,
    ConfirmResult,
    PlannedAction,
    PostChatMessage,
    Preview,
    require_aware,
)
from project_status.errors import DestinationMismatch, NoDestination, UpstreamError
from project_status.ports.chat import Chat
from project_status.ports.status_log import StatusLog
from project_status.ports.tracker import Tracker
from project_status.rendering.update import render_status_update
from project_status.services.read import get_project_status

_ROW_ALREADY_WRITTEN = (
    "The status log row was already written. The chat post did not happen. "
    "Preview again with post_to_log set to false to send only the chat."
)
_LOG_MAY_HAVE_LANDED = (
    "The status log write may have landed. Check the sheet before previewing again."
)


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
    if not post_to_log and not post_to_chat:
        raise NoDestination("Choose the status log, chat, or both. Nothing was stored.")
    snapshot = get_project_status(
        tracker,
        project_key,
        as_of=as_of,
        zone=zone,
        week_of=week_of,
    )
    rendered = render_status_update(snapshot, note=note)
    actions: list[PlannedAction] = []
    if post_to_log:
        actions.append(
            AppendStatusRow(spreadsheet_id=status_log.destination_id(), row=rendered.row)
        )
    if post_to_chat:
        actions.append(
            PostChatMessage(
                message=ChatMessage(
                    channel_id=chat.destination_id(),
                    text=rendered.chat_text,
                )
            )
        )
    created = require_aware(as_of, "as_of")
    plan = ActionPlan(
        project_key=snapshot.project.key,
        snapshot=snapshot,
        actions=tuple(actions),
        created_at=created,
        expires_at=created + timedelta(seconds=ttl_seconds),
    )
    token = approvals.put(plan)
    return Preview(approval_token=token, expires_at=plan.expires_at, plan=plan)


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
    prior = approvals.recall(approval_token)
    if prior is not None:
        return prior
    plan = approvals.claim(approval_token, as_of)
    results: list[ActionResult] = []
    wrote_any = False
    for action in plan.actions:
        try:
            results.append(_execute(action, status_log, chat))
        except DestinationMismatch:
            if not wrote_any:
                approvals.release(approval_token)
                raise
            results.append(ActionResult(kind=action.kind, ok=False, detail=_ROW_ALREADY_WRITTEN))
            return _close_partial(approvals, approval_token, results)
        except UpstreamError as exc:
            detail = _upstream_detail(action, wrote_any, exc.message)
            results.append(ActionResult(kind=action.kind, ok=False, detail=detail))
            return _close_partial(approvals, approval_token, results)
        wrote_any = True
    result = ConfirmResult(
        approval_token=approval_token,
        outcome=ConfirmOutcome.COMPLETED,
        results=tuple(results),
    )
    approvals.complete(approval_token, result)
    return result


def _upstream_detail(action: PlannedAction, wrote_any: bool, message: str) -> str:
    if wrote_any:
        detail = _ROW_ALREADY_WRITTEN
    elif isinstance(action, AppendStatusRow):
        detail = _LOG_MAY_HAVE_LANDED
    else:
        detail = "The chat post may have landed. Check the channel before previewing again."
    if message:
        return f"{detail} {message}"
    return detail


def _execute(action: PlannedAction, status_log: StatusLog, chat: Chat) -> ActionResult:
    if isinstance(action, AppendStatusRow):
        receipt = status_log.append(action.spreadsheet_id, action.row)
        return ActionResult(kind=action.kind, ok=True, detail=receipt)
    receipt = chat.post(action.message)
    return ActionResult(kind=action.kind, ok=True, detail=receipt)


def _close_partial(
    approvals: ApprovalStore,
    approval_token: str,
    results: list[ActionResult],
) -> ConfirmResult:
    result = ConfirmResult(
        approval_token=approval_token,
        outcome=ConfirmOutcome.PARTIAL,
        results=tuple(results),
    )
    approvals.close_partial(approval_token, result)
    return result
