"""State table for both approval stores.

These tests call the store directly. The store does not log or post.
confirm_action, which decides when to release or close a plan, is covered
in tests/test_preview_tools.py.

The same cases run against the in-memory store and the SQLite store.
Restart cases open a second SQLite store on the same file.
"""

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from zoneinfo import ZoneInfo

from project_status.approval.memory import InMemoryApprovalStore
from project_status.approval.sqlite import SqliteApprovalStore
from project_status.approval.store import ApprovalPhase, ApprovalStore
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
                detail="The chat post may have landed. Check the channel before previewing again.",
            ),
        ),
    )


def run_success(store: ApprovalStore, token: str, writes: list[str]) -> ConfirmResult:
    """Recall, claim, record one write, complete. A repeat call only recalls."""
    prior = store.recall(token)
    if prior is not None:
        return prior
    plan = store.claim(token, BEFORE)
    writes.append(plan.actions[0].kind)
    result = completed(token)
    store.complete(token, result)
    return result


def run_partial(store: ApprovalStore, token: str, writes: list[str]) -> ConfirmResult:
    """Recall, claim, record the log write, then close the plan as partial."""
    prior = store.recall(token)
    if prior is not None:
        return prior
    plan = store.claim(token, BEFORE)
    writes.append(plan.actions[0].kind)
    result = partial(token)
    store.close_partial(token, result)
    return result


@pytest.fixture
def store(request: pytest.FixtureRequest, tmp_path: Path) -> ApprovalStore:
    if request.param == "memory":
        return InMemoryApprovalStore()
    return SqliteApprovalStore(tmp_path / "approvals.sqlite3")


@pytest.mark.parametrize("store", ["memory", "sqlite"], indirect=True)
class TestApprovalBehaviour:
    def test_an_expired_preview_is_not_handed_out_and_stays_pending(self, store: ApprovalStore):
        plan = sample_plan()
        token = store.put(plan)

        with pytest.raises(PlanExpired, match="Nothing was written") as caught:
            store.claim(token, DEADLINE)
        assert str(caught.value).startswith("plan_expired:")
        assert token not in str(caught.value)
        assert store.recall(token) is None

        with pytest.raises(PlanExpired):
            store.claim(token, DEADLINE + timedelta(minutes=1))

        assert store.claim(token, BEFORE) == plan

    def test_a_second_confirm_returns_the_stored_result_and_does_not_write_again(
        self, store: ApprovalStore
    ):
        token = store.put(sample_plan())
        writes: list[str] = []

        first = run_success(store, token, writes)
        second = run_success(store, token, writes)

        assert second == first
        assert first.outcome is ConfirmOutcome.COMPLETED
        assert writes == ["append_status_row"]
        with pytest.raises(PlanClosed, match="nothing new was written"):
            store.claim(token, BEFORE)
        assert token not in repr(store)

    def test_a_partial_failure_closes_the_plan_so_a_retry_does_not_run_it_again(
        self, store: ApprovalStore
    ):
        token = store.put(sample_plan())
        writes: list[str] = []

        first = run_partial(store, token, writes)
        second = run_partial(store, token, writes)

        assert second == first
        assert first.outcome is ConfirmOutcome.PARTIAL
        assert writes == ["append_status_row"]
        assert first.results[1].ok is False
        with pytest.raises(PlanClosed, match="nothing new was written"):
            store.claim(token, BEFORE)
        with pytest.raises(PlanClosed, match="in-progress"):
            store.release(token)
        assert store.recall(token) == first

    def test_a_second_claim_while_in_progress_does_not_hand_the_plan_out_again(
        self, store: ApprovalStore
    ):
        plan = sample_plan()
        token = store.put(plan)

        first = store.claim(token, BEFORE)
        with pytest.raises(PlanInProgress, match="same token") as caught:
            store.claim(token, BEFORE)

        assert first == plan
        assert store.recall(token) is None
        assert token not in str(caught.value)
        store.complete(token, completed(token))
        assert store.recall(token) == completed(token)

    def test_two_claims_at_once_only_one_gets_the_plan(self, store: ApprovalStore):
        token = store.put(sample_plan())
        barrier = threading.Barrier(2)
        outcomes: list[str] = []

        def attempt() -> None:
            barrier.wait()
            try:
                store.claim(token, BEFORE)
            except PlanInProgress:
                outcomes.append("busy")
            else:
                outcomes.append("ok")

        threads = [threading.Thread(target=attempt) for _index in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert sorted(outcomes) == ["busy", "ok"]

    def test_release_returns_an_unwritten_plan_to_pending(self, store: ApprovalStore):
        plan = sample_plan()
        token = store.put(plan)

        assert store.claim(token, BEFORE) == plan
        store.release(token)
        assert store.recall(token) is None
        assert store.claim(token, BEFORE) == plan

    def test_release_and_complete_refuse_a_plan_that_is_not_in_progress(self, store: ApprovalStore):
        token = store.put(sample_plan())

        with pytest.raises(PlanClosed, match="in-progress"):
            store.release(token)
        with pytest.raises(PlanClosed, match="not in progress"):
            store.complete(token, completed(token))

        assert store.claim(token, BEFORE).project_key == "PORTAL"

    def test_unknown_token_has_no_result_and_names_no_token(self, store: ApprovalStore):
        token = "missing-token"

        assert store.recall(token) is None
        with pytest.raises(PlanNotFound, match="Nothing was written") as caught:
            store.claim(token, BEFORE)
        assert token not in str(caught.value)
        with pytest.raises(PlanNotFound):
            store.complete(token, completed(token))
        with pytest.raises(PlanNotFound):
            store.release(token)

    def test_a_result_for_a_different_preview_is_refused_and_the_plan_stays_in_progress(
        self, store: ApprovalStore
    ):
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

    def test_claim_rejects_a_naive_clock_and_leaves_the_plan_pending(self, store: ApprovalStore):
        plan = sample_plan()
        token = store.put(plan)

        with pytest.raises(ValueError, match="timezone"):
            store.claim(token, datetime(2026, 12, 2, 15))

        assert store.claim(token, BEFORE) == plan

    def test_a_finished_preview_is_still_returned_after_it_expires(self, store: ApprovalStore):
        token = store.put(sample_plan())
        store.claim(token, BEFORE)
        saved = completed(token)
        store.complete(token, saved)

        assert store.recall(token) == saved
        with pytest.raises(PlanClosed, match="nothing new was written"):
            store.claim(token, DEADLINE + timedelta(days=1))
        assert store.recall(token) == saved

    def test_two_previews_get_different_tokens(self, store: ApprovalStore):
        first = store.put(sample_plan())
        second = store.put(sample_plan())

        assert first != second
        assert len(first) >= 32

    def test_records_show_every_phase_and_its_result(self, store: ApprovalStore):
        plan = sample_plan()
        pending, executing, done, half = (store.put(plan) for _index in range(4))
        for token in (executing, done, half):
            store.claim(token, BEFORE)
        store.complete(done, completed(done))
        store.close_partial(half, partial(half))

        found = {record.token: record for record in store.list_records()}

        assert {token: record.phase for token, record in found.items()} == {
            pending: ApprovalPhase.PENDING,
            executing: ApprovalPhase.EXECUTING,
            done: ApprovalPhase.COMPLETED,
            half: ApprovalPhase.PARTIAL,
        }
        assert all(record.plan == plan for record in found.values())
        assert found[pending].result is None
        assert found[executing].result is None
        assert found[done].result == completed(done)
        assert found[half].result == partial(half)
        for token, record in found.items():
            assert store.get_record(token) == record

    def test_records_are_oldest_first_then_by_token(self, store: ApprovalStore):
        newer = sample_plan().model_copy(update={"created_at": AS_OF + timedelta(minutes=1)})
        last = store.put(newer)
        tied = [store.put(sample_plan()) for _index in range(5)]

        assert [record.token for record in store.list_records()] == [*sorted(tied), last]

    def test_reading_records_does_not_change_a_plan(self, store: ApprovalStore):
        token = store.put(sample_plan())
        before = store.list_records()
        store.get_record(token)

        assert store.list_records() == before
        assert store.claim(token, BEFORE) == sample_plan()

    def test_an_unknown_record_is_not_found_and_an_empty_store_lists_nothing(
        self, store: ApprovalStore
    ):
        assert store.list_records() == []
        with pytest.raises(PlanNotFound) as caught:
            store.get_record("missing-token")
        assert "missing-token" not in str(caught.value)


def test_a_restart_keeps_a_pending_plan_and_closes_an_executing_one(tmp_path: Path):
    path = tmp_path / "approvals.sqlite3"
    first = SqliteApprovalStore(path)
    pending = sample_plan()
    pending_token = first.put(pending)
    executing_token = first.put(sample_plan())
    first.claim(executing_token, BEFORE)
    first.close()

    second = SqliteApprovalStore(path)
    assert second.claim(pending_token, BEFORE) == pending
    recovered = second.recall(executing_token)
    assert recovered is not None
    assert recovered.outcome is ConfirmOutcome.PARTIAL
    detail = recovered.results[0].detail
    assert "may have landed" in detail
    assert "demo-sheet" in detail
    assert "will not be run again" in detail
    assert executing_token not in detail
    with pytest.raises(PlanClosed, match="nothing new was written"):
        second.claim(executing_token, BEFORE)

    third = SqliteApprovalStore(path)
    assert third.recall(executing_token) == recovered


def test_the_database_file_and_directory_are_private(tmp_path: Path):
    import stat

    directory = tmp_path / "data"
    directory.mkdir()
    directory.chmod(0o755)
    path = directory / "approvals.sqlite3"
    path.touch()
    path.chmod(0o644)

    store = SqliteApprovalStore(path)
    store.close()

    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_an_unreadable_executing_plan_is_closed_without_its_json(tmp_path: Path):
    import sqlite3

    path = tmp_path / "data" / "approvals.sqlite3"
    first = SqliteApprovalStore(path)
    good = first.put(sample_plan())
    first.claim(good, BEFORE)
    first.close()
    secret = "stored-plan-secret"
    connection = sqlite3.connect(path)
    connection.execute(
        """
        INSERT INTO approvals (token, state, expires_at, plan_json)
        VALUES ('broken-token', 'executing', '2099-01-01T00:00:00.000000Z', ?)
        """,
        (secret,),
    )
    connection.commit()
    connection.close()

    second = SqliteApprovalStore(path)
    broken = second.recall("broken-token")
    kept = second.recall(good)

    assert broken is not None
    assert "may have landed" in broken.results[0].detail
    assert secret not in broken.results[0].detail
    assert kept is not None
    assert "demo-sheet" in kept.results[0].detail
    assert secret not in kept.results[0].detail
    with pytest.raises(PlanClosed):
        second.claim("broken-token", BEFORE)

    assert [record.token for record in second.list_records()] == [good]
    with pytest.raises(PlanClosed, match="cannot be read") as caught:
        second.get_record("broken-token")
    assert secret not in str(caught.value)


def test_a_restart_replays_a_finished_plan_after_it_expires(tmp_path: Path):
    path = tmp_path / "approvals.sqlite3"
    first = SqliteApprovalStore(path)
    token = first.put(sample_plan())
    first.claim(token, BEFORE)
    saved = completed(token)
    first.complete(token, saved)
    first.close()

    second = SqliteApprovalStore(path)
    assert second.recall(token) == saved
    with pytest.raises(PlanClosed, match="nothing new was written"):
        second.claim(token, DEADLINE + timedelta(days=1))
    assert second.recall(token) == saved
