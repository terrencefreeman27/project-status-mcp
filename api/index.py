"""Web demo bridge. FastAPI over the real services, demo adapters only.

It refuses to start unless `STATUS_MODE=demo`. It reads no other setting,
and it never imports `wiring`, `server`, or the Jira, Sheets, or Slack
adapters, so no live credential can be reached from HTTP.

The bridge keeps no state between requests. Each response carries a
`session` (plans and their phases, sheet rows, chat messages, approval
events) that the browser sends back on the next call. That is how
preview, confirm, and re-confirm survive a serverless cold start.

Failure modes wrap the demo adapters. The real `confirm_action` decides
whether the plan ends completed, partial, or released.
"""

import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, TypeVar
from zoneinfo import ZoneInfo

_SRC = Path(__file__).resolve().parent.parent / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from fastapi import FastAPI  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from project_status.adapters.demo.chat import DemoChat  # noqa: E402
from project_status.adapters.demo.status_log import DemoStatusLog  # noqa: E402
from project_status.adapters.demo.tracker import DemoTracker  # noqa: E402
from project_status.approval.memory import InMemoryApprovalStore  # noqa: E402
from project_status.domain.models import (  # noqa: E402
    STATUS_LOG_HEADERS,
    ActionPlan,
    ChatMessage,
    ConfirmResult,
    StatusLogRow,
    status_log_cells,
)
from project_status.errors import StatusError, UpstreamError  # noqa: E402
from project_status.services import read as read_services  # noqa: E402
from project_status.services import update as update_services  # noqa: E402
from project_status.tracing import (  # noqa: E402
    ListRecorder,
    TracedApprovalStore,
    TracedChat,
    TracedStatusLog,
    TracedTracker,
)

ZONE = ZoneInfo("UTC")
TTL_SECONDS = 1800
MAX_PLANS = 20
MAX_ROWS = 100
MAX_MESSAGES = 100
MAX_EVENTS = 200

Phase = Literal["pending", "executing", "completed", "partial"]
EventPhase = Literal["pending", "executing", "completed", "partial", "released"]
FailureMode = Literal["normal", "slack_error", "mid_confirm_crash", "sheets_error"]
T = TypeVar("T")


# ---------------------------------------------------------------- session


class SessionPlan(BaseModel):
    token: str = Field(min_length=1, max_length=100)
    phase: Phase
    plan: ActionPlan
    result: ConfirmResult | None = None


class ApprovalEvent(BaseModel):
    token: str = Field(min_length=1, max_length=100)
    phase: EventPhase
    at: datetime


class Session(BaseModel):
    """Everything the demo remembers. The browser holds it between calls."""

    version: Literal[1] = 1
    plans: list[SessionPlan] = Field(default_factory=list, max_length=MAX_PLANS)
    rows: list[StatusLogRow] = Field(default_factory=list, max_length=MAX_ROWS)
    messages: list[ChatMessage] = Field(default_factory=list, max_length=MAX_MESSAGES)
    events: list[ApprovalEvent] = Field(default_factory=list, max_length=MAX_EVENTS)


# ---------------------------------------------------------- failure modes


class SheetsRefuses:
    """The sheet refuses before accepting the row. Nothing is written."""

    def __init__(self, inner: DemoStatusLog) -> None:
        self._inner = inner

    def destination_id(self) -> str:
        return self._inner.destination_id()

    def append(self, spreadsheet_id: str, row: StatusLogRow) -> str:
        raise UpstreamError("Google Sheets", 503, before_write=True)


class SlackFails:
    """Slack answers 500 after the row has landed. The post may have landed."""

    def __init__(self, inner: DemoChat) -> None:
        self._inner = inner

    def destination_id(self) -> str:
        return self._inner.destination_id()

    def post(self, message: ChatMessage) -> str:
        raise UpstreamError("Slack", 500)


class CrashesMidConfirm:
    """The process fails while posting, after the row has landed."""

    def __init__(self, inner: DemoChat) -> None:
        self._inner = inner

    def destination_id(self) -> str:
        return self._inner.destination_id()

    def post(self, message: ChatMessage) -> str:
        raise RuntimeError("demo crash during confirm")


# ---------------------------------------------------------------- runtime


@dataclass
class Runtime:
    """One request's object graph, rebuilt from the session."""

    now: datetime
    recorder: ListRecorder
    sheet: DemoStatusLog
    slack: DemoChat
    store: InMemoryApprovalStore
    events: list[ApprovalEvent]
    tracker: TracedTracker
    status_log: TracedStatusLog
    chat: TracedChat
    approvals: TracedApprovalStore


def build_runtime(
    session: Session, failure_mode: FailureMode = "normal", now: datetime | None = None
) -> Runtime:
    moment = now or datetime.now(UTC)
    recorder = ListRecorder()
    sheet = DemoStatusLog(rows=tuple(session.rows))
    slack = DemoChat(messages=tuple(session.messages))
    store = InMemoryApprovalStore.restore(
        [(p.token, p.phase, p.plan, p.result) for p in session.plans]
    )
    events = list(session.events)

    def on_phase(token: str, phase: str) -> None:
        events.append(ApprovalEvent(token=token, phase=phase, at=moment))

    log_adapter = SheetsRefuses(sheet) if failure_mode == "sheets_error" else sheet
    if failure_mode == "slack_error":
        chat_adapter = SlackFails(slack)
    elif failure_mode == "mid_confirm_crash":
        chat_adapter = CrashesMidConfirm(slack)
    else:
        chat_adapter = slack
    return Runtime(
        now=moment,
        recorder=recorder,
        sheet=sheet,
        slack=slack,
        store=store,
        events=events,
        tracker=TracedTracker(DemoTracker(zone=ZONE), recorder),
        status_log=TracedStatusLog(log_adapter, recorder),
        chat=TracedChat(chat_adapter, recorder),
        approvals=TracedApprovalStore(store, recorder, on_phase),
    )


def export_session(rt: Runtime) -> Session:
    plans = [
        SessionPlan(token=token, phase=phase, plan=plan, result=result)
        for token, phase, plan, result in rt.store.export()
    ][-MAX_PLANS:]
    kept = {plan.token for plan in plans}
    events = [event for event in rt.events if event.token in kept][-MAX_EVENTS:]
    return Session(
        plans=plans,
        rows=list(rt.sheet.rows())[-MAX_ROWS:],
        messages=list(rt.slack.messages())[-MAX_MESSAGES:],
        events=events,
    )


def state_of(session: Session, now: datetime) -> dict:
    """What the panels draw. `expired` is derived, like the store's own check."""
    plans = []
    for entry in session.plans:
        phase = entry.phase
        if phase == "pending" and now >= entry.plan.expires_at:
            phase = "expired"
        plans.append(
            {
                "token": entry.token,
                "project_key": entry.plan.project_key,
                "phase": phase,
                "created_at": entry.plan.created_at.isoformat(),
                "expires_at": entry.plan.expires_at.isoformat(),
                "result": None if entry.result is None else entry.result.model_dump(mode="json"),
            }
        )
    return {
        "plans": plans,
        "sheet": {
            "headers": list(STATUS_LOG_HEADERS),
            "rows": [list(status_log_cells(row)) for row in session.rows],
        },
        "messages": [message.model_dump(mode="json") for message in session.messages],
        "events": [event.model_dump(mode="json") for event in session.events],
    }


def run_tool(
    rt: Runtime,
    tool: str,
    service: tuple[str, str],
    call: Callable[[], T],
) -> T:
    """Mirror of the MCP tool body: the tool calls one service function."""
    with rt.recorder.span("tool", f"tool.{tool}", tool):
        with rt.recorder.span("service", service[0], service[1]):
            return call()


def _dump(value) -> object:
    if isinstance(value, list):
        return [_dump(item) for item in value]
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return value


def respond(rt: Runtime, call: Callable[[], object]) -> dict:
    """Run `call` and return the four-part answer. Expected failures become `error`."""
    error = None
    result = None
    try:
        result = _dump(call())
    except StatusError as exc:
        error = {"code": exc.code, "message": exc.message}
    session = export_session(rt)
    return {
        "result": result,
        "error": error,
        "trace": rt.recorder.to_list(),
        "state": state_of(session, rt.now),
        "session": session.model_dump(mode="json"),
    }


# ------------------------------------------------------------------- HTTP


class SessionBody(BaseModel):
    session: Session | None = None


class ProjectBody(SessionBody):
    project_key: str = Field(min_length=1, max_length=40)


class ConfirmBody(SessionBody):
    approval_token: str = Field(min_length=1, max_length=100)
    failure_mode: FailureMode = "normal"


def create_app(environ: Mapping[str, str]) -> FastAPI:
    """Build the bridge. Refuse unless `STATUS_MODE` is exactly demo."""
    mode = (environ.get("STATUS_MODE") or "").strip().lower()
    if mode != "demo":
        raise RuntimeError("The web demo bridge only runs with STATUS_MODE=demo.")

    api = FastAPI(title="project-status demo bridge", docs_url=None, redoc_url=None)

    @api.get("/api/demo/state")
    def demo_state() -> dict:
        return respond(build_runtime(Session()), lambda: None)

    @api.post("/api/demo/list-projects")
    def demo_list_projects(body: SessionBody) -> dict:
        rt = build_runtime(body.session or Session())
        return respond(
            rt,
            lambda: run_tool(
                rt,
                "list_projects",
                ("service.read", "services.read.list_projects"),
                lambda: read_services.list_projects(rt.tracker),
            ),
        )

    @api.post("/api/demo/get-status")
    def demo_get_status(body: ProjectBody) -> dict:
        rt = build_runtime(body.session or Session())
        return respond(
            rt,
            lambda: run_tool(
                rt,
                "get_project_status",
                ("service.read", "services.read.get_project_status"),
                lambda: read_services.get_project_status(
                    rt.tracker, body.project_key, as_of=rt.now, zone=ZONE
                ),
            ),
        )

    @api.post("/api/demo/preview")
    def demo_preview(body: ProjectBody) -> dict:
        rt = build_runtime(body.session or Session())
        return respond(
            rt,
            lambda: run_tool(
                rt,
                "preview_status_update",
                ("service.update", "services.update.preview_status_update"),
                lambda: update_services.preview_status_update(
                    rt.tracker,
                    rt.status_log,
                    rt.chat,
                    rt.approvals,
                    project_key=body.project_key,
                    post_to_log=True,
                    post_to_chat=True,
                    note=None,
                    as_of=rt.now,
                    zone=ZONE,
                    ttl_seconds=TTL_SECONDS,
                ),
            ),
        )

    @api.post("/api/demo/confirm")
    def demo_confirm(body: ConfirmBody) -> dict:
        rt = build_runtime(body.session or Session(), body.failure_mode)
        return respond(
            rt,
            lambda: run_tool(
                rt,
                "confirm_action",
                ("service.update", "services.update.confirm_action"),
                lambda: update_services.confirm_action(
                    rt.approvals,
                    rt.status_log,
                    rt.chat,
                    body.approval_token,
                    as_of=rt.now,
                ),
            ),
        )

    @api.post("/api/demo/reset")
    def demo_reset() -> dict:
        return respond(build_runtime(Session()), lambda: None)

    return api


app = create_app(os.environ)
