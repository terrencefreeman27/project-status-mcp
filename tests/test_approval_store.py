"""State table for the in-memory approval store.

The real confirm function is a later step. These tests walk the same
sequence that function will use: recall, then claim, then complete or
close_partial. The store itself never logs or posts.
"""

from datetime import UTC, datetime, timedelta

import pytest
from zoneinfo import ZoneInfo

from project_status.approval.memory import InMemoryApprovalStore
from project_status.domain.models import (
    ActionPlan,
    ActionResult,
    AppendStatusRow,
    ConfirmOutcome,
    ConfirmResult,
    Project,
    StatusLogRow,
)
from project_status.domain.snapshot import build_snapshot
from project_status.errors import PlanClosed, PlanExpired, PlanInProgress, PlanNotFound

AS_OF = datetime(2026, 12, 2, 15, tzinfo=UTC)
DEADLINE = AS_OF + timedelta(minutes=30)
BEFORE = DEADLINE - timedelta(seconds=1)


def sample_plan() -> ActionPlan:
    project = Project(key="PORTAL", name="Northwind Portal")
    snapshot = build_snapshot(project, [], as_of=AS_OF, zone=ZoneInfo("UTC"))
    row = StatusLogRow(
        week_ending=snapshot.period.end,
        project_key="PORTAL",
        project_name="Northwind Portal",
        todo=0,
        in_progress=0,
        blocked=0,
        done_in_period=0,
        open_count=0,
        blocker_summary="none",
        note="",
        source_as_of=snapshot.as_of,
    )
    return ActionPlan(
        project_key="PORTAL",
        snapshot=snapshot,
        actions=(AppendStatusRow(spreadsheet_id="demo-sheet", row=row),),
        created_at=AS_OF,
        expires_at=DEADLINE,
    )


def completed(token: str) -> ConfirmResult:
    return ConfirmResult(
        approval_token=token,
        outcome=ConfirmOutcome.COMPLETED,
        results=(ActionResult(kind="append_status_row", ok=True, detail="appended row 14"),),
    )


def partial(token: str) -> ConfirmResult:
    return ConfirmResult(
        approval_token=token,
        outcome=ConfirmOutcome.PARTIAL,
        results=(
            ActionResult(kind="append_status_row", ok=True, detail="appended row 14"),
            ActionResult(
                kind="post_chat_message",
                ok=False,
                detail="The status log row was written. The chat post did not happen.",
            ),
        ),
    )


def run_success(store: InMemoryApprovalStore, token: str, writes: list[str]) -> ConfirmResult:
    """Recall, claim, record one write, complete. A repeat call only recalls."""
    prior = store.recall(token)
    if prior is not None:
        return prior
    plan = store.claim(token, BEFORE)
    writes.append(plan.actions[0].kind)
    result = completed(token)
    store.complete(token, result)
    return result


def run_partial(store: InMemoryApprovalStore, token: str, writes: list[str]) -> ConfirmResult:
    """Recall, claim, record the log write, then close the plan as partial."""
    prior = store.recall(token)
    if prior is not None:
        return prior
    plan = store.claim(token, BEFORE)
    writes.append(plan.actions[0].kind)
    result = partial(token)
    store.close_partial(token, result)
    return result


def test_an_expired_preview_is_not_handed_out_and_stays_pending():
    store = InMemoryApprovalStore()
    plan = sample_plan()
    token = store.put(plan)

    with pytest.raises(PlanExpired, match="Nothing was written") as caught:
        store.claim(token, DEADLINE)
    assert str(caught.value).startswith("plan_expired:")
    assert token not in str(caught.value)
    assert store.recall(token) is None

    with pytest.raises(PlanExpired):
        store.claim(token, DEADLINE + timedelta(minutes=1))

    claimed = store.claim(token, BEFORE)
    assert claimed is plan


def test_a_second_confirm_returns_the_stored_result_and_does_not_write_again():
    store = InMemoryApprovalStore()
    token = store.put(sample_plan())
    writes: list[str] = []

    first = run_success(store, token, writes)
    second = run_success(store, token, writes)

    assert second is first
    assert first.outcome is ConfirmOutcome.COMPLETED
    assert writes == ["append_status_row"]
    with pytest.raises(PlanClosed, match="nothing new was written"):
        store.claim(token, BEFORE)
    assert token not in repr(store)


def test_a_partial_failure_closes_the_plan_so_a_retry_does_not_run_it_again():
    store = InMemoryApprovalStore()
    token = store.put(sample_plan())
    writes: list[str] = []

    first = run_partial(store, token, writes)
    second = run_partial(store, token, writes)

    assert second is first
    assert first.outcome is ConfirmOutcome.PARTIAL
    assert writes == ["append_status_row"]
    assert first.results[1].ok is False
    with pytest.raises(PlanClosed, match="nothing new was written"):
        store.claim(token, BEFORE)
    with pytest.raises(PlanClosed, match="in-progress"):
        store.release(token)
    assert store.recall(token) is first


def test_a_second_claim_while_in_progress_does_not_hand_the_plan_out_again():
    store = InMemoryApprovalStore()
    plan = sample_plan()
    token = store.put(plan)

    first = store.claim(token, BEFORE)
    with pytest.raises(PlanInProgress, match="same token") as caught:
        store.claim(token, BEFORE)

    assert first is plan
    assert store.recall(token) is None
    assert token not in str(caught.value)
    store.complete(token, completed(token))
    assert store.recall(token) == completed(token)


def test_release_returns_an_unwritten_plan_to_pending():
    store = InMemoryApprovalStore()
    plan = sample_plan()
    token = store.put(plan)

    assert store.claim(token, BEFORE) is plan
    store.release(token)
    assert store.recall(token) is None

    assert store.claim(token, BEFORE) is plan


def test_release_and_complete_refuse_a_plan_that_is_not_in_progress():
    store = InMemoryApprovalStore()
    token = store.put(sample_plan())

    with pytest.raises(PlanClosed, match="in-progress"):
        store.release(token)
    with pytest.raises(PlanClosed, match="not in progress"):
        store.complete(token, completed(token))

    assert store.claim(token, BEFORE) is not None


def test_unknown_token_has_no_result_and_names_no_token():
    store = InMemoryApprovalStore()
    token = "missing-token"

    assert store.recall(token) is None
    with pytest.raises(PlanNotFound, match="Nothing was written") as caught:
        store.claim(token, BEFORE)
    assert token not in str(caught.value)
    with pytest.raises(PlanNotFound):
        store.complete(token, completed(token))
    with pytest.raises(PlanNotFound):
        store.release(token)


def test_a_result_for_a_different_preview_is_refused_and_the_plan_stays_in_progress():
    store = InMemoryApprovalStore()
    token = store.put(sample_plan())
    other = store.put(sample_plan())
    store.claim(token, BEFORE)

    with pytest.raises(PlanClosed, match="does not belong") as caught:
        store.complete(token, completed(other))

    assert token not in str(caught.value)
    assert other not in str(caught.value)
    assert store.recall(token) is None
    with pytest.raises(PlanClosed, match="outcome"):
        store.complete(token, partial(token))
    with pytest.raises(PlanInProgress):
        store.claim(token, BEFORE)


def test_claim_rejects_a_naive_clock_and_leaves_the_plan_pending():
    store = InMemoryApprovalStore()
    plan = sample_plan()
    token = store.put(plan)

    with pytest.raises(ValueError, match="timezone"):
        store.claim(token, datetime(2026, 12, 2, 15))

    assert store.claim(token, BEFORE) is plan


def test_two_previews_get_different_tokens():
    store = InMemoryApprovalStore()
    first = store.put(sample_plan())
    second = store.put(sample_plan())

    assert first != second
    assert len(first) >= 32
