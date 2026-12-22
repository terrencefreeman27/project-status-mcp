"""SQLite approval plans.

Live mode uses this store. Demo mode keeps the in-memory one.

One file, one table, no ORM. `claim` is a single UPDATE that matches only a
pending, unexpired row. The state is `executing` once that UPDATE commits,
which is before any sheet or chat write.

Opening the file closes every plan still marked `executing`. Those belong
to a process that stopped mid-confirm. They become `partial` and are never
run again. Run one server process per database file.
"""

import logging
import os
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from project_status.approval.store import (
    ALREADY_APPLIED,
    EXPIRED,
    IN_PROGRESS,
    NOT_IN_PROGRESS,
    NOT_RELEASABLE,
    UNKNOWN,
    UNREADABLE,
    WRONG_OUTCOME,
    WRONG_RESULT,
    ApprovalRecord,
    record_order,
)
from project_status.domain.models import (
    ActionPlan,
    ActionResult,
    AppendStatusRow,
    ConfirmOutcome,
    ConfirmResult,
    PostChatMessage,
    require_aware,
)
from project_status.errors import ConfigError, PlanClosed, PlanExpired, PlanInProgress, PlanNotFound

logger = logging.getLogger(__name__)

_FINISHED = frozenset({"completed", "partial"})


class SqliteApprovalStore:
    """The approval store that survives a process restart."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            os.chmod(self._path.parent, 0o700)
            # isolation_level None: this connection commits only when we say so.
            self._conn = sqlite3.connect(
                self._path,
                timeout=5.0,
                isolation_level=None,
                check_same_thread=False,
            )
            os.chmod(self._path, 0o600)
        except (OSError, sqlite3.Error):
            raise ConfigError(
                "Live mode cannot start. STATUS_DB_PATH could not be opened."
            ) from None
        self._lock = threading.Lock()
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA busy_timeout = 5000")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS approvals (
                token TEXT PRIMARY KEY,
                state TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                plan_json TEXT NOT NULL,
                result_json TEXT
            )
            """
        )
        self._close_interrupted()

    def close(self) -> None:
        self._conn.close()

    def __repr__(self) -> str:
        return f"SqliteApprovalStore(path={str(self._path)!r})"

    def put(self, plan: ActionPlan) -> str:
        """Store `plan` as pending and return a new token."""
        payload = plan.model_dump_json()
        expires = _stamp(plan.expires_at)
        with self._lock:
            for _attempt in range(5):
                token = secrets.token_urlsafe(32)
                try:
                    self._conn.execute(
                        """
                        INSERT INTO approvals (token, state, expires_at, plan_json)
                        VALUES (?, 'pending', ?, ?)
                        """,
                        (token, expires, payload),
                    )
                except sqlite3.IntegrityError:
                    continue
                return token
        raise RuntimeError("Could not allocate an approval token.")

    def recall(self, token: str) -> ConfirmResult | None:
        """Return the stored result of a finished plan, or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT state, result_json FROM approvals WHERE token = ?",
                (token,),
            ).fetchone()
            if row is None or row[0] not in _FINISHED:
                return None
            if not row[1]:
                raise RuntimeError("A finished preview has no stored result.")
            return ConfirmResult.model_validate_json(row[1])

    def claim(self, token: str, now: datetime) -> ActionPlan:
        """Move a pending, unexpired plan to executing and return it.

        The UPDATE is the lock. A second caller changes zero rows.
        """
        aware = require_aware(now, "now")
        stamp = _stamp(aware)
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                updated = self._conn.execute(
                    """
                    UPDATE approvals
                    SET state = 'executing'
                    WHERE token = ? AND state = 'pending' AND expires_at > ?
                    """,
                    (token, stamp),
                )
                if updated.rowcount == 1:
                    plan = self._read_plan(token)
                    self._conn.commit()
                    return plan
                error = self._why_claim_failed(token, stamp)
                self._rollback()
            except Exception:
                self._rollback()
                raise
        raise error

    def complete(self, token: str, result: ConfirmResult) -> None:
        """Record full success. The token must be executing."""
        self._finish(token, result, "completed", ConfirmOutcome.COMPLETED)

    def close_partial(self, token: str, result: ConfirmResult) -> None:
        """Record a partial write. The token must be executing, and it will not run again."""
        self._finish(token, result, "partial", ConfirmOutcome.PARTIAL)

    def release(self, token: str) -> None:
        """Return an executing plan to pending."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                updated = self._conn.execute(
                    """
                    UPDATE approvals
                    SET state = 'pending'
                    WHERE token = ? AND state = 'executing'
                    """,
                    (token,),
                )
                if updated.rowcount == 1:
                    self._conn.commit()
                    return
                if self._state(token) is None:
                    raise PlanNotFound(UNKNOWN)
                raise PlanClosed(NOT_RELEASABLE)
            except Exception:
                self._rollback()
                raise

    def list_records(self) -> list[ApprovalRecord]:
        """Every readable plan, oldest first. A row that will not parse is left out."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT token, state, plan_json, result_json FROM approvals"
            ).fetchall()
        parsed = [_record(row) for row in rows]
        records = [record for record in parsed if record is not None]
        if len(records) != len(rows):
            logger.warning("Stored plans that cannot be read: %d.", len(rows) - len(records))
        return sorted(records, key=record_order)

    def get_record(self, token: str) -> ApprovalRecord:
        """One stored plan in any phase."""
        with self._lock:
            row = self._conn.execute(
                "SELECT token, state, plan_json, result_json FROM approvals WHERE token = ?",
                (token,),
            ).fetchone()
        if row is None:
            raise PlanNotFound(UNKNOWN)
        record = _record(row)
        if record is None:
            raise PlanClosed(UNREADABLE)
        return record

    def _finish(
        self,
        token: str,
        result: ConfirmResult,
        state: str,
        outcome: ConfirmOutcome,
    ) -> None:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                current = self._state(token)
                if current is None:
                    raise PlanNotFound(UNKNOWN)
                if current != "executing":
                    raise PlanClosed(NOT_IN_PROGRESS)
                if result.approval_token != token:
                    raise PlanClosed(WRONG_RESULT)
                if result.outcome is not outcome:
                    raise PlanClosed(WRONG_OUTCOME)
                updated = self._conn.execute(
                    """
                    UPDATE approvals
                    SET state = ?, result_json = ?
                    WHERE token = ? AND state = 'executing'
                    """,
                    (state, result.model_dump_json(), token),
                )
                if updated.rowcount != 1:
                    raise PlanClosed(NOT_IN_PROGRESS)
                self._conn.commit()
            except Exception:
                self._rollback()
                raise

    def _rollback(self) -> None:
        try:
            self._conn.rollback()
        except sqlite3.OperationalError as exc:
            if "no transaction" not in str(exc).lower():
                raise

    def _close_interrupted(self) -> None:
        """A plan left executing belonged to a process that stopped."""
        rows = self._conn.execute(
            "SELECT token, plan_json FROM approvals WHERE state = 'executing'"
        ).fetchall()
        for token, plan_json in rows:
            detail = _interrupted_text(plan_json)
            result = ConfirmResult(
                approval_token=token,
                outcome=ConfirmOutcome.PARTIAL,
                results=(
                    ActionResult(
                        kind="interrupted",
                        ok=False,
                        detail=detail,
                    ),
                ),
            )
            self._conn.execute(
                """
                UPDATE approvals
                SET state = 'partial', result_json = ?
                WHERE token = ? AND state = 'executing'
                """,
                (result.model_dump_json(), token),
            )

    def _read_plan(self, token: str) -> ActionPlan:
        row = self._conn.execute(
            "SELECT plan_json FROM approvals WHERE token = ?",
            (token,),
        ).fetchone()
        if row is None:
            raise PlanNotFound(UNKNOWN)
        return ActionPlan.model_validate_json(row[0])

    def _state(self, token: str) -> str | None:
        row = self._conn.execute(
            "SELECT state FROM approvals WHERE token = ?",
            (token,),
        ).fetchone()
        if row is None:
            return None
        return row[0]

    def _why_claim_failed(self, token: str, stamp: str) -> Exception:
        row = self._conn.execute(
            "SELECT state, expires_at FROM approvals WHERE token = ?",
            (token,),
        ).fetchone()
        if row is None:
            return PlanNotFound(UNKNOWN)
        state, expires_at = row
        if state == "executing":
            return PlanInProgress(IN_PROGRESS)
        if state in _FINISHED:
            return PlanClosed(ALREADY_APPLIED)
        if state == "pending" and expires_at <= stamp:
            return PlanExpired(EXPIRED)
        return PlanClosed(NOT_IN_PROGRESS)


def _record(row: tuple[str, str, str, str | None]) -> ApprovalRecord | None:
    """The row as a record, or None. The parse error would repeat the stored text."""
    token, state, plan_json, result_json = row
    try:
        return ApprovalRecord(
            token=token,
            phase=state,
            plan=ActionPlan.model_validate_json(plan_json),
            result=ConfirmResult.model_validate_json(result_json) if result_json else None,
        )
    except ValueError:
        return None


def _stamp(value: datetime) -> str:
    """UTC timestamp that sorts in time order. Used only for the claim check."""
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _interrupted_text(plan_json: str) -> str:
    """A safe sentence. A plan that will not parse does not get into the error."""
    try:
        plan = ActionPlan.model_validate_json(plan_json)
    except Exception:
        return (
            "This preview may have landed - check the sheet and the channel "
            "before previewing again. It will not be run again."
        )
    return _interrupted_detail(plan)


def _interrupted_detail(plan: ActionPlan) -> str:
    sheets = [
        action.spreadsheet_id
        for action in plan.actions
        if isinstance(action, AppendStatusRow)
    ]
    channels = [
        action.message.channel_id
        for action in plan.actions
        if isinstance(action, PostChatMessage)
    ]
    parts: list[str] = []
    if sheets:
        parts.append("sheet " + ", ".join(sheets))
    if channels:
        parts.append("channel " + ", ".join(channels))
    where = " and the ".join(parts) if parts else "sheet and the channel"
    return (
        "This preview may have landed - check the "
        f"{where} before previewing again. It will not be run again."
    )
