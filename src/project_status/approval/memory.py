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

from project_status.approval.store import (
    ALREADY_APPLIED,
    EXPIRED,
    IN_PROGRESS,
    NOT_IN_PROGRESS,
    NOT_RELEASABLE,
    UNKNOWN,
    WRONG_OUTCOME,
    WRONG_RESULT,
    ApprovalPhase,
    ApprovalRecord,
    record_order,
)
from project_status.domain.models import ActionPlan, ConfirmOutcome, ConfirmResult, require_aware
from project_status.errors import PlanClosed, PlanExpired, PlanInProgress, PlanNotFound


_FINISHED = frozenset({ApprovalPhase.COMPLETED, ApprovalPhase.PARTIAL})


@dataclass
class _StoredPlan:
    """One token's plan. Only InMemoryApprovalStore writes `phase` and `result`."""

    plan: ActionPlan
    phase: ApprovalPhase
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
            self._plans[token] = _StoredPlan(plan=plan, phase=ApprovalPhase.PENDING)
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
                raise PlanNotFound(UNKNOWN)
            if stored.phase is ApprovalPhase.EXECUTING:
                raise PlanInProgress(IN_PROGRESS)
            if stored.phase in _FINISHED:
                raise PlanClosed(ALREADY_APPLIED)
            if aware >= stored.plan.expires_at:
                raise PlanExpired(EXPIRED)
            stored.phase = ApprovalPhase.EXECUTING
            return stored.plan

    def complete(self, token: str, result: ConfirmResult) -> None:
        """Record full success. The token must be executing."""
        self._finish(token, result, ApprovalPhase.COMPLETED, ConfirmOutcome.COMPLETED)

    def close_partial(self, token: str, result: ConfirmResult) -> None:
        """Record a partial write. The token must be executing, and it will not run again."""
        self._finish(token, result, ApprovalPhase.PARTIAL, ConfirmOutcome.PARTIAL)

    def release(self, token: str) -> None:
        """Return an executing plan to pending.

        Call this only when no write was attempted. A finished plan stays finished.
        """
        with self._lock:
            stored = self._require(token)
            if stored.phase is not ApprovalPhase.EXECUTING:
                raise PlanClosed(NOT_RELEASABLE)
            stored.phase = ApprovalPhase.PENDING

    def list_records(self) -> list[ApprovalRecord]:
        """Every stored plan, oldest first."""
        with self._lock:
            records = [_record(token, stored) for token, stored in self._plans.items()]
        return sorted(records, key=record_order)

    def get_record(self, token: str) -> ApprovalRecord:
        """One stored plan in any phase."""
        with self._lock:
            return _record(token, self._require(token))

    def _finish(
        self,
        token: str,
        result: ConfirmResult,
        phase: ApprovalPhase,
        outcome: ConfirmOutcome,
    ) -> None:
        with self._lock:
            stored = self._require(token)
            if stored.phase is not ApprovalPhase.EXECUTING:
                raise PlanClosed(NOT_IN_PROGRESS)
            if result.approval_token != token:
                raise PlanClosed(WRONG_RESULT)
            if result.outcome is not outcome:
                raise PlanClosed(WRONG_OUTCOME)
            stored.result = result
            stored.phase = phase

    def export(self) -> list[tuple[str, str, ActionPlan, ConfirmResult | None]]:
        """Every stored plan as (token, phase, plan, result), oldest first.

        The web demo uses this to hand the state back to its browser session.
        """
        with self._lock:
            return [
                (token, stored.phase.value, stored.plan, stored.result)
                for token, stored in self._plans.items()
            ]

    @classmethod
    def restore(
        cls, entries: list[tuple[str, str, ActionPlan, ConfirmResult | None]]
    ) -> "InMemoryApprovalStore":
        """Rebuild a store from `export` output. A finished plan must carry its result."""
        store = cls()
        for token, phase, plan, result in entries:
            parsed = ApprovalPhase(phase)
            if (parsed in _FINISHED) != (result is not None):
                raise ValueError("Only a finished plan carries a result.")
            store._plans[token] = _StoredPlan(plan=plan, phase=parsed, result=result)
        return store

    def _require(self, token: str) -> _StoredPlan:
        """Return the record for `token`. Caller holds `self._lock`."""
        stored = self._plans.get(token)
        if stored is None:
            raise PlanNotFound(UNKNOWN)
        return stored

    def _allocate_token(self) -> str:
        """Return a token that is not already in use. Caller holds `self._lock`."""
        for _attempt in range(5):
            token = secrets.token_urlsafe(32)
            if token not in self._plans:
                return token
        raise RuntimeError("Could not allocate an approval token.")


def _record(token: str, stored: _StoredPlan) -> ApprovalRecord:
    return ApprovalRecord(
        token=token, phase=stored.phase, plan=stored.plan, result=stored.result
    )
