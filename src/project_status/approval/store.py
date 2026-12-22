"""Lifecycle of an approved plan.

`InMemoryApprovalStore` keeps plans in the process. `SqliteApprovalStore`
keeps them in a file. This protocol is the whole surface: callers do not
touch the rows.

The sentences below are the ones both stores raise. Tests lock them.

`put` creates the token. Callers do not invent one. The deadline is
`plan.expires_at`, already chosen by the preview. The store enforces it
and does not extend it.
"""

from datetime import datetime
from enum import StrEnum
from typing import Protocol

from project_status.domain.models import ActionPlan, ConfirmResult, FrozenModel


class ApprovalPhase(StrEnum):
    PENDING = "pending"
    EXECUTING = "executing"
    COMPLETED = "completed"
    PARTIAL = "partial"


class ApprovalRecord(FrozenModel):
    """A read-only copy of one stored plan. Changing the store does not change it."""

    token: str
    phase: ApprovalPhase
    plan: ActionPlan
    result: ConfirmResult | None = None


def record_order(record: ApprovalRecord) -> tuple[datetime, str]:
    """Oldest first. The token breaks a tie, so the order never varies."""
    return (record.plan.created_at, record.token)


class ApprovalStore(Protocol):
    def put(self, plan: ActionPlan) -> str:
        """Store `plan` and return a new unguessable token. The plan stays pending."""
        ...

    def recall(self, token: str) -> ConfirmResult | None:
        """Return the stored result of a finished plan.

        Finished means completed or partial. Pending, in progress, and
        unknown tokens return None. Recall never writes anywhere.
        """
        ...

    def claim(self, token: str, now: datetime) -> ActionPlan:
        """Move a pending, unexpired plan to in progress and return it.

        Unknown token raises `PlanNotFound`.
        Past `expires_at` raises `PlanExpired` and leaves the plan pending.
        Already in progress raises `PlanInProgress`.
        Already finished raises `PlanClosed`. Call `recall` first when a
        repeat confirm should return the earlier result instead.
        """
        ...

    def complete(self, token: str, result: ConfirmResult) -> None:
        """Record a full success. The token must be in progress."""
        ...

    def close_partial(self, token: str, result: ConfirmResult) -> None:
        """Record that a write was attempted and the plan must not run again.

        The token must be in progress. A later recall returns `result`.
        """
        ...

    def release(self, token: str) -> None:
        """Put an in-progress plan back to pending.

        Only legal when no write has been attempted, such as a local
        destination mismatch before any request was sent.
        """
        ...

    def list_records(self) -> list[ApprovalRecord]:
        """Every stored plan in `record_order`. Never changes a plan."""
        ...

    def get_record(self, token: str) -> ApprovalRecord:
        """One stored plan in any phase. Never changes it.

        Unknown token raises `PlanNotFound`.
        """
        ...


UNKNOWN = "No preview matches this token. Run the preview again. Nothing was written."
EXPIRED = "This preview expired. Run the preview again. Nothing was written."
IN_PROGRESS = (
    "This preview is already being applied. "
    "Call confirm_action again with the same token. "
    "Do not start a new preview."
)
ALREADY_APPLIED = (
    "This preview was already applied. Its result is unchanged, and nothing new was written."
)
UNREADABLE = "This preview's stored plan cannot be read. Nothing was changed."
NOT_IN_PROGRESS = "This preview is not in progress. Nothing new was written."
WRONG_RESULT = "The result does not belong to this preview. Nothing was written."
WRONG_OUTCOME = "The result outcome does not match this operation. Nothing was written."
NOT_RELEASABLE = (
    "Only an in-progress preview can be returned to pending. Nothing new was written."
)
