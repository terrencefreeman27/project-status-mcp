"""Preview and confirm, called through an in-process MCP client."""

import asyncio
import threading
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from mcp import Client
from mcp.server import MCPServer

from project_status.adapters.demo.chat import DemoChat
from project_status.adapters.demo.status_log import DemoStatusLog
from project_status.adapters.demo.tracker import DemoTracker
from project_status.approval.memory import InMemoryApprovalStore
from project_status.approval.store import ApprovalStore
from project_status.config import Mode, Settings
from project_status.domain.models import (
    ActionPlan,
    ActionResult,
    ChatMessage,
    ConfirmOutcome,
    ConfirmResult,
    Period,
    Project,
    StatusLogRow,
    WorkItem,
)
from project_status.errors import DestinationMismatch, PlanClosed, PlanInProgress, UpstreamError
from project_status.services.update import confirm_action, preview_status_update
from project_status.ports.chat import Chat
from project_status.ports.status_log import StatusLog
from project_status.ports.tracker import Tracker
from project_status.server import create_server
from project_status.wiring import App

NOW = datetime(2026, 12, 2, 15, tzinfo=UTC)
ZONE_NAME = "UTC"


class Clock:
    def __init__(self, moment: datetime) -> None:
        self.moment = moment

    def __call__(self) -> datetime:
        return self.moment


class TrapTracker:
    """Reads the demo board until armed, then any read is a failure."""

    def __init__(self, inner: DemoTracker) -> None:
        self._inner = inner
        self.armed = False
        self.reads = 0

    def list_projects(self) -> list[Project]:
        self._touch()
        return self._inner.list_projects()

    def list_work_items(self, project_key: str, period: Period, as_of: datetime) -> list[WorkItem]:
        self._touch()
        return self._inner.list_work_items(project_key, period, as_of=as_of)

    def _touch(self) -> None:
        self.reads += 1
        if self.armed:
            raise RuntimeError("confirm re-read the tracker")


class CountingApprovals:
    def __init__(self) -> None:
        self._inner = InMemoryApprovalStore()
        self.releases = 0

    def put(self, plan: ActionPlan) -> str:
        return self._inner.put(plan)

    def recall(self, token: str):
        return self._inner.recall(token)

    def claim(self, token: str, now: datetime):
        return self._inner.claim(token, now)

    def complete(self, token: str, result) -> None:
        self._inner.complete(token, result)

    def close_partial(self, token: str, result) -> None:
        self._inner.close_partial(token, result)

    def release(self, token: str) -> None:
        self.releases += 1
        self._inner.release(token)


class FailingChat:
    """destination_id works. post reports a failed attempt and stores nothing."""

    def __init__(self) -> None:
        self._inner = DemoChat()
        self.posts = 0

    def destination_id(self) -> str:
        return self._inner.destination_id()

    def post(self, message: ChatMessage) -> str:
        self.posts += 1
        raise UpstreamError("Slack", 500)

    def messages(self) -> tuple[ChatMessage, ...]:
        return self._inner.messages()


class MismatchLog(DemoStatusLog):
    """Preview stamps this id. append rejects it before storing a row."""

    def destination_id(self) -> str:
        return "other-sheet"


class UpstreamLog:
    def __init__(self) -> None:
        self.appends = 0

    def destination_id(self) -> str:
        return "demo-sheet"

    def append(self, spreadsheet_id: str, row: StatusLogRow) -> str:
        self.appends += 1
        raise UpstreamError("Sheets", 503)

    def rows(self) -> tuple[StatusLogRow, ...]:
        return ()


def settings(ttl_seconds: int = 1800) -> Settings:
    return Settings(
        mode=Mode.DEMO,
        timezone=ZoneInfo(ZONE_NAME),
        approval_ttl_seconds=ttl_seconds,
        project_keys=(),
        jira_base_url=None,
        jira_email=None,
        jira_api_token=None,
        google_service_account_file=None,
        sheets_spreadsheet_id=None,
        slack_bot_token=None,
        slack_channel_id=None,
    )


def make_app(
    *,
    tracker: Tracker | None = None,
    status_log: StatusLog | None = None,
    chat: Chat | None = None,
    approvals: ApprovalStore | None = None,
    clock: Clock | None = None,
    ttl_seconds: int = 1800,
) -> tuple[App, Clock]:
    clock = clock or Clock(NOW)
    zone = ZoneInfo(ZONE_NAME)
    app = App(
        settings=settings(ttl_seconds),
        tracker=tracker or DemoTracker(zone=zone),
        status_log=status_log or DemoStatusLog(),
        chat=chat or DemoChat(),
        approvals=approvals or InMemoryApprovalStore(),
        now=clock,
    )
    return app, clock


def run(awaitable):
    return asyncio.run(awaitable)


async def call(mcp_server: MCPServer, name: str, arguments: dict):
    async with Client(mcp_server) as client:
        return await client.call_tool(name, arguments)


def text_of(result) -> str:
    return result.content[0].text


def test_preview_stores_a_plan_and_does_not_write():
    log = DemoStatusLog()
    chat = DemoChat()
    app, _clock = make_app(status_log=log, chat=chat)
    result = run(call(create_server(app), "preview_status_update", {"project_key": "PORTAL"}))

    assert result.is_error is False
    plan = result.structured_content["plan"]
    assert plan["actions"][0]["kind"] == "append_status_row"
    assert plan["actions"][1]["kind"] == "post_chat_message"
    assert plan["actions"][0]["row"]["todo"] == 3
    assert "Status for Northwind Portal" in plan["actions"][1]["message"]["text"]
    assert log.rows() == ()
    assert chat.messages() == ()


def test_confirm_runs_the_stored_plan_and_does_not_reread_the_tracker():
    trap = TrapTracker(DemoTracker(zone=ZoneInfo(ZONE_NAME)))
    log = DemoStatusLog()
    chat = DemoChat()
    app, _clock = make_app(tracker=trap, status_log=log, chat=chat)
    server = create_server(app)

    preview = run(call(server, "preview_status_update", {"project_key": "PORTAL", "note": "Footer copy"}))
    assert preview.is_error is False
    stored = preview.structured_content["plan"]
    reads_after_preview = trap.reads
    trap.armed = True

    confirmed = run(
        call(server, "confirm_action", {"approval_token": preview.structured_content["approval_token"]})
    )

    assert confirmed.is_error is False
    assert confirmed.structured_content["outcome"] == "completed"
    assert trap.reads == reads_after_preview
    assert log.rows()[0].todo == stored["actions"][0]["row"]["todo"]
    assert log.rows()[0].note == "Footer copy"
    assert chat.messages()[0].text == stored["actions"][1]["message"]["text"]
    assert "To do: 3 |" in chat.messages()[0].text


def test_replay_returns_the_same_result_without_a_second_write():
    log = DemoStatusLog()
    chat = DemoChat()
    app, _clock = make_app(status_log=log, chat=chat)
    server = create_server(app)
    preview = run(call(server, "preview_status_update", {"project_key": "BILL"}))
    token = preview.structured_content["approval_token"]

    first = run(call(server, "confirm_action", {"approval_token": token}))
    second = run(call(server, "confirm_action", {"approval_token": token}))

    assert first.is_error is False
    assert second.is_error is False
    assert second.structured_content == first.structured_content
    assert len(log.rows()) == 1
    assert len(chat.messages()) == 1


def test_an_expired_preview_writes_nothing():
    clock = Clock(NOW)
    log = DemoStatusLog()
    chat = DemoChat()
    app, _clock = make_app(status_log=log, chat=chat, clock=clock, ttl_seconds=30)
    server = create_server(app)
    preview = run(call(server, "preview_status_update", {"project_key": "PORTAL"}))
    token = preview.structured_content["approval_token"]
    clock.moment = NOW + timedelta(seconds=30)

    result = run(call(server, "confirm_action", {"approval_token": token}))

    assert result.is_error is True
    assert "plan_expired" in text_of(result)
    assert "Nothing was written" in text_of(result)
    assert token not in text_of(result)
    assert log.rows() == ()
    assert chat.messages() == ()


def test_a_chat_failure_after_the_row_closes_the_plan():
    log = DemoStatusLog()
    chat = FailingChat()
    approvals = CountingApprovals()
    app, _clock = make_app(status_log=log, chat=chat, approvals=approvals)
    server = create_server(app)
    preview = run(call(server, "preview_status_update", {"project_key": "PORTAL"}))
    token = preview.structured_content["approval_token"]
    stored_text = preview.structured_content["plan"]["actions"][1]["message"]["text"]

    first = run(call(server, "confirm_action", {"approval_token": token}))
    second = run(call(server, "confirm_action", {"approval_token": token}))

    assert first.is_error is False
    assert first.structured_content["outcome"] == "partial"
    details = " ".join(item["detail"] for item in first.structured_content["results"])
    assert "already written" in details
    assert "may have landed" in details
    assert "demo-channel" in details
    assert "new preview" in details
    assert "did not happen" not in details
    assert "HTTP 500" not in details
    assert token not in details
    assert log.rows()[0].project_key == "PORTAL"
    assert len(log.rows()) == 1
    assert chat.messages() == ()
    assert chat.posts == 1
    assert approvals.releases == 0
    assert second.structured_content == first.structured_content
    assert len(log.rows()) == 1
    assert chat.posts == 1
    assert stored_text.startswith("Status for Northwind Portal")


def test_release_runs_only_when_no_write_was_attempted():
    mismatch = MismatchLog()
    mismatch_approvals = CountingApprovals()
    mismatch_app, _clock = make_app(status_log=mismatch, approvals=mismatch_approvals)
    mismatch_server = create_server(mismatch_app)
    preview = run(
        call(mismatch_server, "preview_status_update", {"project_key": "PORTAL", "post_to_chat": False})
    )
    token = preview.structured_content["approval_token"]

    first = run(call(mismatch_server, "confirm_action", {"approval_token": token}))
    second = run(call(mismatch_server, "confirm_action", {"approval_token": token}))

    assert "destination_mismatch" in text_of(first)
    assert "destination_mismatch" in text_of(second)
    assert "plan_in_progress" not in text_of(second)
    assert mismatch.rows() == ()
    assert mismatch_approvals.releases == 2

    upstream = UpstreamLog()
    upstream_approvals = CountingApprovals()
    upstream_app, _clock = make_app(status_log=upstream, approvals=upstream_approvals)
    upstream_server = create_server(upstream_app)
    upstream_preview = run(
        call(upstream_server, "preview_status_update", {"project_key": "PORTAL", "post_to_chat": False})
    )
    upstream_token = upstream_preview.structured_content["approval_token"]
    failed = run(call(upstream_server, "confirm_action", {"approval_token": upstream_token}))
    again = run(call(upstream_server, "confirm_action", {"approval_token": upstream_token}))

    assert failed.structured_content["outcome"] == "partial"
    detail = failed.structured_content["results"][0]["detail"]
    assert "may have landed" in detail
    assert "demo-sheet" in detail
    assert "HTTP 503" not in detail
    assert upstream.appends == 1
    assert upstream_approvals.releases == 0
    assert again.structured_content == failed.structured_content
    assert upstream.appends == 1


def test_preview_with_nowhere_to_send_stores_nothing():
    trap = TrapTracker(DemoTracker(zone=ZoneInfo(ZONE_NAME)))
    log = DemoStatusLog()
    chat = DemoChat()
    app, _clock = make_app(tracker=trap, status_log=log, chat=chat)
    result = run(
        call(
            create_server(app),
            "preview_status_update",
            {"project_key": "PORTAL", "post_to_log": False, "post_to_chat": False},
        )
    )

    assert result.is_error is True
    assert "no_destination" in text_of(result)
    assert trap.reads == 0
    assert log.rows() == ()
    assert chat.messages() == ()


class BoomLog(DemoStatusLog):
    def append(self, spreadsheet_id: str, row: StatusLogRow) -> str:
        raise RuntimeError("bearer SECRET-TOKEN-VALUE")


class MismatchChat(DemoChat):
    def post(self, message: ChatMessage) -> str:
        raise DestinationMismatch(
            "This plan names channel demo-channel, but this server posts to other-channel."
        )


class GateLog(DemoStatusLog):
    def __init__(self) -> None:
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def append(self, spreadsheet_id: str, row: StatusLogRow) -> str:
        self.entered.set()
        assert self.release.wait(timeout=5)
        return super().append(spreadsheet_id, row)


class RecallThenClosed:
    """First recall looks unfinished. claim then finds the plan already closed."""

    def __init__(self, inner: InMemoryApprovalStore) -> None:
        self.inner = inner
        self.hides_first = True

    def put(self, plan: ActionPlan) -> str:
        return self.inner.put(plan)

    def recall(self, token: str):
        found = self.inner.recall(token)
        if self.hides_first:
            self.hides_first = False
            return None
        return found

    def claim(self, token: str, now: datetime):
        raise PlanClosed(
            "This preview was already applied. Its result is unchanged, and nothing new was written."
        )

    def complete(self, token: str, result: ConfirmResult) -> None:
        self.inner.complete(token, result)

    def close_partial(self, token: str, result: ConfirmResult) -> None:
        self.inner.close_partial(token, result)

    def release(self, token: str) -> None:
        self.inner.release(token)


def test_an_unexpected_failure_closes_the_plan_without_leaking_the_exception():
    log = BoomLog()
    approvals = CountingApprovals()
    app, _clock = make_app(status_log=log, approvals=approvals)
    server = create_server(app)
    preview = run(
        call(server, "preview_status_update", {"project_key": "PORTAL", "post_to_chat": False})
    )
    token = preview.structured_content["approval_token"]

    first = run(call(server, "confirm_action", {"approval_token": token}))
    second = run(call(server, "confirm_action", {"approval_token": token}))

    assert first.is_error is False
    assert first.structured_content["outcome"] == "partial"
    detail = first.structured_content["results"][0]["detail"]
    assert "may have landed" in detail
    assert "demo-sheet" in detail
    assert "SECRET-TOKEN-VALUE" not in detail
    assert "SECRET-TOKEN-VALUE" not in text_of(first)
    assert approvals.releases == 0
    assert second.structured_content == first.structured_content
    assert "plan_in_progress" not in text_of(second)


def test_a_channel_mismatch_after_the_row_keeps_the_mismatch_text():
    log = DemoStatusLog()
    chat = MismatchChat()
    approvals = CountingApprovals()
    app, _clock = make_app(status_log=log, chat=chat, approvals=approvals)
    server = create_server(app)
    preview = run(call(server, "preview_status_update", {"project_key": "PORTAL"}))
    token = preview.structured_content["approval_token"]

    result = run(call(server, "confirm_action", {"approval_token": token}))

    assert result.is_error is False
    assert result.structured_content["outcome"] == "partial"
    detail = result.structured_content["results"][1]["detail"]
    assert "other-channel" in detail
    assert "was not sent" in detail
    assert "already written" in detail
    assert "new preview" in detail
    assert len(log.rows()) == 1
    assert chat.messages() == ()
    assert approvals.releases == 0


def test_replay_after_the_deadline_does_not_write_again():
    clock = Clock(NOW)
    log = DemoStatusLog()
    chat = DemoChat()
    app, _clock = make_app(status_log=log, chat=chat, clock=clock, ttl_seconds=30)
    server = create_server(app)
    preview = run(call(server, "preview_status_update", {"project_key": "PORTAL"}))
    token = preview.structured_content["approval_token"]
    first = run(call(server, "confirm_action", {"approval_token": token}))
    clock.moment = NOW + timedelta(hours=2)

    second = run(call(server, "confirm_action", {"approval_token": token}))

    assert first.is_error is False
    assert second.is_error is False
    assert second.structured_content == first.structured_content
    assert len(log.rows()) == 1
    assert len(chat.messages()) == 1


def test_recording_the_result_cannot_leave_the_plan_executing():
    class CompleteBreaks(InMemoryApprovalStore):
        def complete(self, token: str, result: ConfirmResult) -> None:
            raise RuntimeError("disk SECRET-STORE")

    log = DemoStatusLog()
    chat = DemoChat()
    approvals = CompleteBreaks()
    app, _clock = make_app(status_log=log, chat=chat, approvals=approvals)
    preview = preview_status_update(
        app.tracker,
        app.status_log,
        app.chat,
        approvals,
        project_key="PORTAL",
        post_to_log=True,
        post_to_chat=True,
        note=None,
        as_of=NOW,
        zone=ZoneInfo(ZONE_NAME),
        ttl_seconds=1800,
    )

    result = confirm_action(approvals, log, chat, preview.approval_token, as_of=NOW)

    assert result.outcome is ConfirmOutcome.PARTIAL
    assert "may have landed" in result.results[0].detail
    assert "SECRET-STORE" not in str(result)
    assert approvals.recall(preview.approval_token) == result
    with pytest.raises(PlanClosed):
        approvals.claim(preview.approval_token, NOW)
    assert len(log.rows()) == 1
    assert len(chat.messages()) == 1


def test_confirm_rejects_arguments_that_would_change_the_plan():
    log = DemoStatusLog()
    chat = DemoChat()
    app, _clock = make_app(status_log=log, chat=chat)
    server = create_server(app)
    preview = run(call(server, "preview_status_update", {"project_key": "PORTAL"}))
    token = preview.structured_content["approval_token"]

    result = run(
        call(
            server,
            "confirm_action",
            {
                "approval_token": token,
                "note": "SECRET-NOTE",
                "post_to_log": False,
                "channel_id": "C999",
            },
        )
    )

    assert result.is_error is True
    assert text_of(result) == "confirm_action accepts only approval_token."
    assert "SECRET-NOTE" not in text_of(result)
    assert log.rows() == ()
    assert chat.messages() == ()


def test_an_overlapping_confirm_is_told_the_plan_is_in_progress():
    log = GateLog()
    chat = DemoChat()
    app, _clock = make_app(status_log=log, chat=chat)
    preview = preview_status_update(
        app.tracker,
        app.status_log,
        app.chat,
        app.approvals,
        project_key="PORTAL",
        post_to_log=True,
        post_to_chat=False,
        note=None,
        as_of=NOW,
        zone=ZoneInfo(ZONE_NAME),
        ttl_seconds=1800,
    )
    outcome: list[ConfirmResult] = []
    overlap: list[BaseException] = []

    def first() -> None:
        outcome.append(
            confirm_action(
                app.approvals,
                app.status_log,
                app.chat,
                preview.approval_token,
                as_of=NOW,
            )
        )

    def second() -> None:
        try:
            confirm_action(
                app.approvals,
                app.status_log,
                app.chat,
                preview.approval_token,
                as_of=NOW,
            )
        except PlanInProgress as exc:
            overlap.append(exc)

    worker = threading.Thread(target=first)
    worker.start()
    assert log.entered.wait(timeout=5)
    other = threading.Thread(target=second)
    other.start()
    other.join(timeout=5)
    log.release.set()
    worker.join(timeout=5)

    assert overlap and isinstance(overlap[0], PlanInProgress)
    assert "already being applied" in str(overlap[0])
    assert len(outcome) == 1
    assert outcome[0].outcome is ConfirmOutcome.COMPLETED
    assert len(log.rows()) == 1


def test_a_plan_that_closes_between_recall_and_claim_returns_the_stored_result():
    log = DemoStatusLog()
    chat = DemoChat()
    inner = InMemoryApprovalStore()
    app, _clock = make_app(status_log=log, chat=chat, approvals=inner)
    preview = preview_status_update(
        app.tracker,
        log,
        chat,
        inner,
        project_key="PORTAL",
        post_to_log=True,
        post_to_chat=False,
        note=None,
        as_of=NOW,
        zone=ZoneInfo(ZONE_NAME),
        ttl_seconds=1800,
    )
    plan = inner.claim(preview.approval_token, NOW)
    stored = ConfirmResult(
        approval_token=preview.approval_token,
        outcome=ConfirmOutcome.COMPLETED,
        results=(ActionResult(kind=plan.actions[0].kind, ok=True, detail="appended row 1"),),
    )
    inner.complete(preview.approval_token, stored)
    raced = RecallThenClosed(inner)

    result = confirm_action(raced, log, chat, preview.approval_token, as_of=NOW)

    assert result == stored
    assert log.rows() == ()


def test_confirm_schema_has_no_way_to_change_the_plan():
    async def listed(mcp_server: MCPServer):
        async with Client(mcp_server) as client:
            page = await client.list_tools()
            return {tool.name: tool for tool in page.tools}

    app, _clock = make_app()
    tools = run(listed(create_server(app)))
    confirm = tools["confirm_action"].model_dump(by_alias=True)
    schema = confirm.get("inputSchema") or confirm.get("input_schema")
    preview = tools["preview_status_update"].annotations

    assert schema["required"] == ["approval_token"]
    assert set(schema["properties"]) == {"approval_token"}
    assert schema["additionalProperties"] is False
    assert tools["confirm_action"].annotations.idempotent_hint is True
    assert tools["confirm_action"].annotations.read_only_hint is False
    assert preview.idempotent_hint is False
    assert preview.destructive_hint is False
