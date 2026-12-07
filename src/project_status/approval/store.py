"""Lifecycle of an approved plan.

The in-memory implementation is a later step. The state table it has to
meet is in docs/ARCHITECTURE.md. This protocol is the whole surface:
callers do not touch the token map themselves.

`put` creates the token. Callers do not invent one. The deadline is
`plan.expires_at`, already chosen by the preview. The store enforces it
and does not extend it.
"""

from datetime import datetime
from typing import Protocol

from project_status.domain.models import ActionPlan, ConfirmResult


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
