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
from project_status.errors import DestinationMismatch, NoDestination, PlanClosed
from project_status.ports.chat import Chat
from project_status.ports.status_log import StatusLog
from project_status.ports.tracker import Tracker
from project_status.rendering.update import render_status_update
from project_status.services.read import get_project_status

_CHAT_RETRY = "A chat-only retry is a new preview, not a copy of this message."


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
    `release` runs only when a destination check fails before any write.
    Any other failure closes the plan. The result names the sheet or channel
    to check and does not include the exception text.
    """
    prior = approvals.recall(approval_token)
    if prior is not None:
        return prior
    try:
        plan = approvals.claim(approval_token, as_of)
    except PlanClosed:
        finished = approvals.recall(approval_token)
        if finished is not None:
            return finished
        raise
    results: list[ActionResult] = []
    logged: AppendStatusRow | None = None
    for action in plan.actions:
        try:
            results.append(_execute(action, status_log, chat))
        except DestinationMismatch as exc:
            if not results:
                approvals.release(approval_token)
                raise
            results.append(
                ActionResult(
                    kind=action.kind,
                    ok=False,
                    detail=_mismatch_after_write(logged, exc.message),
                )
            )
            return _close_partial(approvals, approval_token, results)
        except Exception:
            # Any other failure, including the first action, may have landed.
            # The detail is ours. The exception text can hold a secret, so it
            # stays out of the result and out of the tool error.
            results.append(
                ActionResult(kind=action.kind, ok=False, detail=_may_have_landed(action, logged))
            )
            return _close_partial(approvals, approval_token, results)
        if isinstance(action, AppendStatusRow):
            logged = action
    result = ConfirmResult(
        approval_token=approval_token,
        outcome=ConfirmOutcome.COMPLETED,
        results=tuple(results),
    )
    approvals.complete(approval_token, result)
    return result


def _may_have_landed(action: PlannedAction, logged: AppendStatusRow | None) -> str:
    if isinstance(action, AppendStatusRow):
        return (
            "The status log write may have landed. "
            f"Check the sheet {action.spreadsheet_id} before previewing again."
        )
    sentences = []
    if logged is not None:
        sentences.append(
            f"The status log row was already written to {logged.spreadsheet_id}."
        )
    sentences.append(
        "The chat post may have landed. "
        f"Check the channel {action.message.channel_id} before previewing again."
    )
    sentences.append(_CHAT_RETRY)
    return " ".join(sentences)


def _mismatch_after_write(logged: AppendStatusRow | None, mismatch: str) -> str:
    sentences = []
    if logged is not None:
        sentences.append(
            f"The status log row was already written to {logged.spreadsheet_id}."
        )
    sentences.append("The chat post was not sent.")
    sentences.append(mismatch)
    sentences.append(_CHAT_RETRY)
    return " ".join(sentences)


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
