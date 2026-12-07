"""In-memory approval plans.

Plans live in this process only. A restart drops them, and nothing here is
written to disk. This class only stores the plan and moves it through the
states below. Confirm decides when to release, complete, or close a plan.

    pending -> executing -> completed
                         -> partial
              executing -> pending   (release, and only from executing)

`claim` is the single-flight lock: two callers cannot both take the same
pending plan.
"""

import secrets
import threading
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from project_status.domain.models import ActionPlan, ConfirmOutcome, ConfirmResult, require_aware
from project_status.errors import PlanClosed, PlanExpired, PlanInProgress, PlanNotFound

_UNKNOWN = "No preview matches this token. Run the preview again. Nothing was written."
_EXPIRED = "This preview expired. Run the preview again. Nothing was written."
_IN_PROGRESS = (
    "This preview is already being applied. "
    "Call confirm_action again with the same token. "
    "Do not start a new preview."
)
_ALREADY_APPLIED = (
    "This preview was already applied. Its result is unchanged, and nothing new was written."
)
_NOT_IN_PROGRESS = "This preview is not in progress. Nothing new was written."
_WRONG_RESULT = "The result does not belong to this preview. Nothing was written."
_WRONG_OUTCOME = "The result outcome does not match this operation. Nothing was written."
_NOT_RELEASABLE = (
    "Only an in-progress preview can be returned to pending. Nothing new was written."
)


class _Phase(StrEnum):
    PENDING = "pending"
    EXECUTING = "executing"
    COMPLETED = "completed"
    PARTIAL = "partial"


_FINISHED = frozenset({_Phase.COMPLETED, _Phase.PARTIAL})


@dataclass
class _StoredPlan:
    """One token's plan. Only InMemoryApprovalStore writes `phase` and `result`."""

    plan: ActionPlan
    phase: _Phase
    result: ConfirmResult | None = None


class InMemoryApprovalStore:
    """The approval store for a single process."""

    def __init__(self) -> None:
        self._plans: dict[str, _StoredPlan] = {}
        self._lock = threading.Lock()

    def __repr__(self) -> str:
        return f"InMemoryApprovalStore(plans={len(self._plans)})"

    def put(self, plan: ActionPlan) -> str:
        """Store `plan` as pending and return a new token."""
        with self._lock:
            token = self._allocate_token()
            self._plans[token] = _StoredPlan(plan=plan, phase=_Phase.PENDING)
            return token

    def recall(self, token: str) -> ConfirmResult | None:
        """Return the stored result of a finished plan, or None."""
        with self._lock:
            stored = self._plans.get(token)
            if stored is None or stored.phase not in _FINISHED:
                return None
            if stored.result is None:
                raise RuntimeError("A finished preview has no stored result.")
            return stored.result

    def claim(self, token: str, now: datetime) -> ActionPlan:
        """Move a pending, unexpired plan to executing and return that same plan."""
        aware = require_aware(now, "now")
        with self._lock:
            stored = self._plans.get(token)
            if stored is None:
                raise PlanNotFound(_UNKNOWN)
            if stored.phase is _Phase.EXECUTING:
                raise PlanInProgress(_IN_PROGRESS)
            if stored.phase in _FINISHED:
                raise PlanClosed(_ALREADY_APPLIED)
            if aware >= stored.plan.expires_at:
                raise PlanExpired(_EXPIRED)
            stored.phase = _Phase.EXECUTING
            return stored.plan

    def complete(self, token: str, result: ConfirmResult) -> None:
        """Record full success. The token must be executing."""
        self._finish(token, result, _Phase.COMPLETED, ConfirmOutcome.COMPLETED)

    def close_partial(self, token: str, result: ConfirmResult) -> None:
        """Record a partial write. The token must be executing, and it will not run again."""
        self._finish(token, result, _Phase.PARTIAL, ConfirmOutcome.PARTIAL)

    def release(self, token: str) -> None:
        """Return an executing plan to pending.

        Call this only when no write was attempted. A finished plan stays finished.
        """
        with self._lock:
            stored = self._require(token)
            if stored.phase is not _Phase.EXECUTING:
                raise PlanClosed(_NOT_RELEASABLE)
            stored.phase = _Phase.PENDING

    def _finish(
        self,
        token: str,
        result: ConfirmResult,
        phase: _Phase,
        outcome: ConfirmOutcome,
    ) -> None:
        with self._lock:
            stored = self._require(token)
            if stored.phase is not _Phase.EXECUTING:
                raise PlanClosed(_NOT_IN_PROGRESS)
            if result.approval_token != token:
                raise PlanClosed(_WRONG_RESULT)
            if result.outcome is not outcome:
                raise PlanClosed(_WRONG_OUTCOME)
            stored.result = result
            stored.phase = phase

    def _require(self, token: str) -> _StoredPlan:
        """Return the record for `token`. Caller holds `self._lock`."""
        stored = self._plans.get(token)
        if stored is None:
            raise PlanNotFound(_UNKNOWN)
        return stored

    def _allocate_token(self) -> str:
        """Return a token that is not already in use. Caller holds `self._lock`."""
        for _attempt in range(5):
            token = secrets.token_urlsafe(32)
            if token not in self._plans:
                return token
        raise RuntimeError("Could not allocate an approval token.")
