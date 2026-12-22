"""Optional trace of one request: tool, service, port, adapter.

The default recorder does nothing, so code that never passes one behaves
as before. The traced wrappers sit between a service and an adapter. They
record each port call and the adapter call behind it, then pass the call
through unchanged. They never change arguments, results, or exceptions.

A step's `detail` is short and safe to show. It never holds an approval
token, a secret, or exception text other than a `StatusError` code.
"""

import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Literal, Protocol, TypeVar

from project_status.approval.store import ApprovalRecord, ApprovalStore
from project_status.domain.models import (
    ActionPlan,
    ChatMessage,
    ConfirmResult,
    Period,
    Project,
    StatusLogRow,
    WorkItem,
)
from project_status.errors import StatusError
from project_status.ports.chat import Chat
from project_status.ports.status_log import StatusLog
from project_status.ports.tracker import Tracker

Layer = Literal["tool", "service", "port", "adapter"]
T = TypeVar("T")


@dataclass
class TraceStep:
    """One call. `start_ms` is the offset from the first step of the trace."""

    layer: Layer
    node_id: str
    label: str
    start_ms: float = 0.0
    duration_ms: float = 0.0
    status: Literal["ok", "error"] = "ok"
    detail: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class TraceRecorder(Protocol):
    def span(
        self, layer: Layer, node_id: str, label: str
    ) -> AbstractContextManager[TraceStep | None]: ...


class NullRecorder:
    """Records nothing. The default."""

    @contextmanager
    def span(self, layer: Layer, node_id: str, label: str) -> Iterator[None]:
        yield None


NULL_RECORDER = NullRecorder()


class ListRecorder:
    """Keeps steps in the order they started."""

    def __init__(self, clock: Callable[[], float] = time.perf_counter) -> None:
        self._clock = clock
        self._origin: float | None = None
        self.steps: list[TraceStep] = []

    @contextmanager
    def span(self, layer: Layer, node_id: str, label: str) -> Iterator[TraceStep]:
        started = self._clock()
        if self._origin is None:
            self._origin = started
        step = TraceStep(
            layer=layer,
            node_id=node_id,
            label=label,
            start_ms=_ms(started - self._origin),
        )
        self.steps.append(step)
        try:
            yield step
        except BaseException as exc:
            step.status = "error"
            if not step.detail:
                step.detail = _error_detail(exc)
            raise
        finally:
            step.duration_ms = _ms(self._clock() - started)

    def to_list(self) -> list[dict]:
        return [step.to_dict() for step in self.steps]


def _ms(seconds: float) -> float:
    return round(seconds * 1000, 3)


def _error_detail(exc: BaseException) -> str:
    if isinstance(exc, StatusError):
        return exc.code
    return type(exc).__name__


# Graph node ids. The web client draws the same ids.
PORT_TRACKER = "port.tracker"
PORT_STATUS_LOG = "port.status_log"
PORT_CHAT = "port.chat"
PORT_APPROVALS = "port.approvals"
ADAPTER_TRACKER = "adapter.demo_tracker"
ADAPTER_STATUS_LOG = "adapter.demo_sheets"
ADAPTER_CHAT = "adapter.demo_slack"
ADAPTER_APPROVALS = "adapter.approval_store"


def _through(
    recorder: TraceRecorder,
    port: tuple[str, str],
    adapter: tuple[str, str],
    call: Callable[[], T],
    describe: Callable[[T], str] | None = None,
) -> T:
    with recorder.span("port", port[0], port[1]) as port_step:
        with recorder.span("adapter", adapter[0], adapter[1]) as adapter_step:
            value = call()
            if describe is not None:
                text = describe(value)
                for step in (port_step, adapter_step):
                    if step is not None:
                        step.detail = text
            return value


class TracedTracker:
    def __init__(self, inner: Tracker, recorder: TraceRecorder = NULL_RECORDER) -> None:
        self._inner = inner
        self._recorder = recorder

    def list_projects(self) -> list[Project]:
        return _through(
            self._recorder,
            (PORT_TRACKER, "Tracker.list_projects"),
            (ADAPTER_TRACKER, "DemoTracker.list_projects"),
            self._inner.list_projects,
            lambda projects: f"{len(projects)} projects",
        )

    def list_work_items(
        self, project_key: str, period: Period, as_of: datetime
    ) -> list[WorkItem]:
        return _through(
            self._recorder,
            (PORT_TRACKER, "Tracker.list_work_items"),
            (ADAPTER_TRACKER, "DemoTracker.list_work_items"),
            lambda: self._inner.list_work_items(project_key, period, as_of=as_of),
            lambda items: f"{len(items)} work items",
        )


class TracedStatusLog:
    def __init__(self, inner: StatusLog, recorder: TraceRecorder = NULL_RECORDER) -> None:
        self._inner = inner
        self._recorder = recorder

    def destination_id(self) -> str:
        return _through(
            self._recorder,
            (PORT_STATUS_LOG, "StatusLog.destination_id"),
            (ADAPTER_STATUS_LOG, "DemoStatusLog.destination_id"),
            self._inner.destination_id,
            str,
        )

    def append(self, spreadsheet_id: str, row: StatusLogRow) -> str:
        return _through(
            self._recorder,
            (PORT_STATUS_LOG, "StatusLog.append"),
            (ADAPTER_STATUS_LOG, "DemoStatusLog.append"),
            lambda: self._inner.append(spreadsheet_id, row),
            str,
        )


class TracedChat:
    def __init__(self, inner: Chat, recorder: TraceRecorder = NULL_RECORDER) -> None:
        self._inner = inner
        self._recorder = recorder

    def destination_id(self) -> str:
        return _through(
            self._recorder,
            (PORT_CHAT, "Chat.destination_id"),
            (ADAPTER_CHAT, "DemoChat.destination_id"),
            self._inner.destination_id,
            str,
        )

    def post(self, message: ChatMessage) -> str:
        return _through(
            self._recorder,
            (PORT_CHAT, "Chat.post"),
            (ADAPTER_CHAT, "DemoChat.post"),
            lambda: self._inner.post(message),
            str,
        )


class TracedApprovalStore:
    """Records each store call. `on_phase` hears every phase change, without the plan."""

    def __init__(
        self,
        inner: ApprovalStore,
        recorder: TraceRecorder = NULL_RECORDER,
        on_phase: Callable[[str, str], None] | None = None,
    ) -> None:
        self._inner = inner
        self._recorder = recorder
        self._on_phase = on_phase or (lambda token, phase: None)

    def _call(self, name: str, call: Callable[[], T], describe: Callable[[T], str]) -> T:
        return _through(
            self._recorder,
            (PORT_APPROVALS, f"ApprovalStore.{name}"),
            (ADAPTER_APPROVALS, f"InMemoryApprovalStore.{name}"),
            call,
            describe,
        )

    def put(self, plan: ActionPlan) -> str:
        token = self._call("put", lambda: self._inner.put(plan), lambda _: "pending")
        self._on_phase(token, "pending")
        return token

    def recall(self, token: str) -> ConfirmResult | None:
        return self._call(
            "recall",
            lambda: self._inner.recall(token),
            lambda found: "no stored result" if found is None else f"stored {found.outcome}",
        )

    def claim(self, token: str, now: datetime) -> ActionPlan:
        plan = self._call("claim", lambda: self._inner.claim(token, now), lambda _: "executing")
        self._on_phase(token, "executing")
        return plan

    def complete(self, token: str, result: ConfirmResult) -> None:
        self._call("complete", lambda: self._inner.complete(token, result), lambda _: "completed")
        self._on_phase(token, "completed")

    def close_partial(self, token: str, result: ConfirmResult) -> None:
        self._call(
            "close_partial",
            lambda: self._inner.close_partial(token, result),
            lambda _: "partial",
        )
        self._on_phase(token, "partial")

    def release(self, token: str) -> None:
        self._call("release", lambda: self._inner.release(token), lambda _: "released")
        self._on_phase(token, "released")

    def list_records(self) -> list[ApprovalRecord]:
        return self._call(
            "list_records", self._inner.list_records, lambda records: f"{len(records)} plans"
        )

    def get_record(self, token: str) -> ApprovalRecord:
        return self._call(
            "get_record",
            lambda: self._inner.get_record(token),
            lambda record: record.phase.value,
        )
