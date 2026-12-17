"""Traced ports pass calls through unchanged and record them in order."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from project_status.adapters.demo.chat import DemoChat
from project_status.adapters.demo.status_log import DemoStatusLog
from project_status.adapters.demo.tracker import DemoTracker
from project_status.approval.memory import InMemoryApprovalStore
from project_status.errors import ProjectNotFound
from project_status.services.update import confirm_action, preview_status_update
from project_status.tracing import (
    ListRecorder,
    TracedApprovalStore,
    TracedChat,
    TracedStatusLog,
    TracedTracker,
)

NOW = datetime(2026, 12, 2, 15, tzinfo=UTC)
ZONE = ZoneInfo("UTC")


def run_preview_and_confirm(recorder=None):
    kwargs = {} if recorder is None else {"recorder": recorder}
    log, chat, store = DemoStatusLog(), DemoChat(), InMemoryApprovalStore()
    tracker = TracedTracker(DemoTracker(zone=ZONE), **kwargs)
    traced_log = TracedStatusLog(log, **kwargs)
    traced_chat = TracedChat(chat, **kwargs)
    approvals = TracedApprovalStore(store, **kwargs)
    preview = preview_status_update(
        tracker,
        traced_log,
        traced_chat,
        approvals,
        project_key="PORTAL",
        post_to_log=True,
        post_to_chat=True,
        note=None,
        as_of=NOW,
        zone=ZONE,
        ttl_seconds=1800,
    )
    result = confirm_action(approvals, traced_log, traced_chat, preview.approval_token, as_of=NOW)
    return result, log, chat


def test_without_a_recorder_the_wrappers_change_nothing():
    result, log, chat = run_preview_and_confirm()

    assert result.outcome == "completed"
    assert len(log.rows()) == 1
    assert len(chat.messages()) == 1


def test_each_port_call_is_followed_by_its_adapter_call():
    recorder = ListRecorder()
    run_preview_and_confirm(recorder)

    layers = [step.layer for step in recorder.steps]
    assert layers == ["port", "adapter"] * (len(layers) // 2)
    for port, adapter in zip(recorder.steps[::2], recorder.steps[1::2]):
        assert port.label.split(".")[1] == adapter.label.split(".")[1]
        assert adapter.start_ms >= port.start_ms


def test_an_adapter_error_is_recorded_and_still_raised():
    recorder = ListRecorder()
    tracker = TracedTracker(DemoTracker(zone=ZONE), recorder)

    with pytest.raises(ProjectNotFound):
        tracker.list_work_items("NOPE", None, as_of=NOW)

    assert [step.status for step in recorder.steps] == ["error", "error"]
    assert recorder.steps[1].detail == "project_not_found"


def test_restore_round_trips_the_store():
    store = InMemoryApprovalStore()
    recorder = ListRecorder()
    phases = []
    approvals = TracedApprovalStore(store, recorder, lambda token, phase: phases.append(phase))
    log, chat = DemoStatusLog(), DemoChat()
    preview = preview_status_update(
        DemoTracker(zone=ZONE),
        log,
        chat,
        approvals,
        project_key="BILL",
        post_to_log=True,
        post_to_chat=False,
        note=None,
        as_of=NOW,
        zone=ZONE,
        ttl_seconds=1800,
    )
    restored = InMemoryApprovalStore.restore(store.export())
    result = confirm_action(restored, log, chat, preview.approval_token, as_of=NOW)

    assert phases == ["pending"]
    assert result.outcome == "completed"
    assert restored.recall(preview.approval_token) == result
    assert store.recall(preview.approval_token) is None


def test_restore_rejects_a_finished_plan_without_a_result():
    store = InMemoryApprovalStore()
    entries = []
    log, chat = DemoStatusLog(), DemoChat()
    preview_status_update(
        DemoTracker(zone=ZONE),
        log,
        chat,
        store,
        project_key="BILL",
        post_to_log=True,
        post_to_chat=True,
        note=None,
        as_of=NOW,
        zone=ZONE,
        ttl_seconds=1800,
    )
    for token, _phase, plan, _result in store.export():
        entries.append((token, "completed", plan, None))

    with pytest.raises(ValueError):
        InMemoryApprovalStore.restore(entries)
