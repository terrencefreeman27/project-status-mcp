"""The web demo bridge, called through FastAPI's TestClient.

Each call sends back the session from the previous response, the way the
browser does. A fresh bridge module stands in for a serverless cold start.
"""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
BRIDGE = ROOT / "api" / "index.py"
LIVE_MODULES = (
    "project_status.adapters.jira.tracker",
    "project_status.adapters.sheets.status_log",
    "project_status.adapters.slack.chat",
    "project_status.wiring",
    "project_status.server",
)


def load_bridge(name: str = "demo_bridge"):
    spec = importlib.util.spec_from_file_location(name, BRIDGE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def bridge(monkeypatch):
    monkeypatch.setenv("STATUS_MODE", "demo")
    return load_bridge()


@pytest.fixture
def client(bridge):
    return TestClient(bridge.app)


class Visitor:
    """Holds the session between calls, like the browser."""

    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.session = None

    def post(self, path: str, **body) -> dict:
        response = self.client.post(f"/api/demo/{path}", json={"session": self.session, **body})
        assert response.status_code == 200, response.text
        data = response.json()
        self.session = data["session"]
        return data

    def preview(self, key: str = "PORTAL") -> dict:
        return self.post("preview", project_key=key)

    def confirm(self, token: str, mode: str = "normal") -> dict:
        return self.post("confirm", approval_token=token, failure_mode=mode)


def labels(trace: list[dict]) -> list[str]:
    return [step["label"] for step in trace]


def phases(state: dict, token: str) -> list[str]:
    return [event["phase"] for event in state["events"] if event["token"] == token]


# ------------------------------------------------------------- endpoints


def test_state_starts_empty(client):
    data = client.get("/api/demo/state").json()

    assert set(data) == {"result", "error", "trace", "state", "session"}
    assert data["state"]["sheet"]["rows"] == []
    assert data["state"]["messages"] == []
    assert data["state"]["plans"] == []
    assert data["state"]["sheet"]["headers"][0] == "week_ending"


def test_list_projects_returns_the_two_boards_and_traces_the_read_path(client):
    data = Visitor(client).post("list-projects")

    assert [project["key"] for project in data["result"]] == ["PORTAL", "BILL"]
    assert [(s["layer"], s["node_id"]) for s in data["trace"]] == [
        ("tool", "tool.list_projects"),
        ("service", "service.read"),
        ("port", "port.tracker"),
        ("adapter", "adapter.demo_tracker"),
    ]


def test_get_status_counts_portal(client):
    data = Visitor(client).post("get-status", project_key="PORTAL")

    counts = data["result"]["counts"]
    assert (counts["todo"], counts["in_progress"], counts["blocked"]) == (3, 1, 2)
    assert counts["done_in_period"] == 1
    assert data["trace"][0]["node_id"] == "tool.get_project_status"
    assert "Tracker.list_work_items" in labels(data["trace"])


def test_unknown_project_is_an_error_with_a_trace(client):
    data = Visitor(client).post("get-status", project_key="NOPE")

    assert data["result"] is None
    assert data["error"]["code"] == "project_not_found"
    assert data["trace"][0]["status"] == "error"


def test_preview_stores_a_pending_plan_and_writes_nothing(client):
    visitor = Visitor(client)
    data = visitor.preview()

    token = data["result"]["approval_token"]
    assert data["result"]["plan"]["actions"][0]["row"]["project_key"] == "PORTAL"
    assert data["state"]["sheet"]["rows"] == []
    assert data["state"]["messages"] == []
    assert data["state"]["plans"][0]["phase"] == "pending"
    assert phases(data["state"], token) == ["pending"]
    assert labels(data["trace"]) == [
        "preview_status_update",
        "services.update.preview_status_update",
        "Tracker.list_projects",
        "DemoTracker.list_projects",
        "Tracker.list_work_items",
        "DemoTracker.list_work_items",
        "StatusLog.destination_id",
        "DemoStatusLog.destination_id",
        "Chat.destination_id",
        "DemoChat.destination_id",
        "ApprovalStore.put",
        "InMemoryApprovalStore.put",
    ]


def test_confirm_writes_one_row_and_one_message_in_trace_order(client):
    visitor = Visitor(client)
    token = visitor.preview()["result"]["approval_token"]
    data = visitor.confirm(token)

    assert data["result"]["outcome"] == "completed"
    assert len(data["state"]["sheet"]["rows"]) == 1
    assert len(data["state"]["messages"]) == 1
    assert data["state"]["messages"][0]["text"].startswith("Status for Northwind Portal")
    assert phases(data["state"], token) == ["pending", "executing", "completed"]
    assert labels(data["trace"]) == [
        "confirm_action",
        "services.update.confirm_action",
        "ApprovalStore.recall",
        "InMemoryApprovalStore.recall",
        "ApprovalStore.claim",
        "InMemoryApprovalStore.claim",
        "StatusLog.append",
        "DemoStatusLog.append",
        "Chat.post",
        "DemoChat.post",
        "ApprovalStore.complete",
        "InMemoryApprovalStore.complete",
    ]
    starts = [step["start_ms"] for step in data["trace"]]
    assert starts == sorted(starts)
    assert all(step["duration_ms"] >= 0 for step in data["trace"])


def test_trace_details_do_not_carry_the_token(client):
    visitor = Visitor(client)
    token = visitor.preview()["result"]["approval_token"]
    data = visitor.confirm(token)

    assert all(token not in step["detail"] for step in data["trace"])


def test_reconfirm_returns_the_stored_result_and_writes_nothing(client):
    visitor = Visitor(client)
    token = visitor.preview()["result"]["approval_token"]
    first = visitor.confirm(token)
    second = visitor.confirm(token)

    assert second["result"] == first["result"]
    assert len(second["state"]["sheet"]["rows"]) == 1
    assert len(second["state"]["messages"]) == 1
    assert labels(second["trace"])[2:] == [
        "ApprovalStore.recall",
        "InMemoryApprovalStore.recall",
    ]


def test_reset_clears_everything(client):
    visitor = Visitor(client)
    visitor.confirm(visitor.preview()["result"]["approval_token"])
    data = client.post("/api/demo/reset").json()

    assert data["state"]["sheet"]["rows"] == []
    assert data["state"]["plans"] == []
    assert data["session"]["plans"] == []


# --------------------------------------------------------- failure modes


@pytest.mark.parametrize("mode", ["slack_error", "mid_confirm_crash"])
def test_chat_failure_after_the_row_is_partial(client, mode):
    visitor = Visitor(client)
    token = visitor.preview()["result"]["approval_token"]
    data = visitor.confirm(token, mode)

    result = data["result"]
    assert result["outcome"] == "partial"
    assert result["results"][0]["ok"] is True
    assert result["results"][1]["ok"] is False
    assert "may have landed" in result["results"][1]["detail"]
    assert "already written" in result["results"][1]["detail"]
    assert len(data["state"]["sheet"]["rows"]) == 1
    assert data["state"]["messages"] == []
    assert phases(data["state"], token) == ["pending", "executing", "partial"]
    post = next(step for step in data["trace"] if step["label"] == "DemoChat.post")
    assert post["status"] == "error"
    # The graph lights Demo Slack and the Chat -> Demo Slack edge from these ids.
    assert post["node_id"] == "adapter.demo_slack"
    port = data["trace"][data["trace"].index(post) - 1]
    assert (port["node_id"], port["status"]) == ("port.chat", "error")

    again = visitor.confirm(token, "normal")
    assert again["result"] == result
    assert len(again["state"]["sheet"]["rows"]) == 1


def test_sheets_refusal_releases_the_plan_and_the_same_token_then_completes(client):
    visitor = Visitor(client)
    token = visitor.preview()["result"]["approval_token"]
    failed = visitor.confirm(token, "sheets_error")

    assert failed["result"] is None
    assert failed["error"]["code"] == "upstream_error"
    assert "Google Sheets" in failed["error"]["message"]
    assert failed["state"]["sheet"]["rows"] == []
    assert failed["state"]["plans"][0]["phase"] == "pending"
    assert phases(failed["state"], token) == ["pending", "executing", "released"]

    done = visitor.confirm(token, "normal")
    assert done["result"]["outcome"] == "completed"
    assert len(done["state"]["sheet"]["rows"]) == 1
    assert len(done["state"]["messages"]) == 1
    assert phases(done["state"], token) == [
        "pending",
        "executing",
        "released",
        "executing",
        "completed",
    ]


# --------------------------------------------------------------- session


def test_session_round_trip_survives_a_cold_start(monkeypatch):
    monkeypatch.setenv("STATUS_MODE", "demo")
    warm = Visitor(TestClient(load_bridge("warm_bridge").app))
    token = warm.preview("BILL")["result"]["approval_token"]

    cold = Visitor(TestClient(load_bridge("cold_bridge").app))
    cold.session = warm.session
    data = cold.confirm(token)

    assert data["result"]["outcome"] == "completed"
    assert data["state"]["messages"][0]["text"].startswith("Status for Harbor Billing")

    again = Visitor(TestClient(load_bridge("third_bridge").app))
    again.session = cold.session
    repeat = again.confirm(token)
    assert repeat["result"] == data["result"]
    assert len(repeat["state"]["messages"]) == 1


def test_an_unknown_token_writes_nothing(client):
    data = Visitor(client).confirm("not-a-token")

    assert data["error"]["code"] == "plan_not_found"
    assert data["state"]["sheet"]["rows"] == []


def test_a_malformed_session_is_rejected(client):
    response = client.post(
        "/api/demo/confirm",
        json={"approval_token": "x", "session": {"plans": [{"token": "x", "phase": "done"}]}},
    )

    assert response.status_code == 422


def test_a_pending_plan_past_its_deadline_shows_expired(bridge):
    from datetime import timedelta

    rt = bridge.build_runtime(bridge.Session())
    preview = bridge.respond(
        rt,
        lambda: bridge.update_services.preview_status_update(
            rt.tracker,
            rt.status_log,
            rt.chat,
            rt.approvals,
            project_key="PORTAL",
            post_to_log=True,
            post_to_chat=True,
            note=None,
            as_of=rt.now,
            zone=bridge.ZONE,
            ttl_seconds=60,
        ),
    )
    session = bridge.Session.model_validate(preview["session"])
    state = bridge.state_of(session, rt.now + timedelta(seconds=61))

    assert state["plans"][0]["phase"] == "expired"


# ------------------------------------------------------------- demo only


@pytest.mark.parametrize("environ", [{}, {"STATUS_MODE": "live"}, {"STATUS_MODE": ""}])
def test_bridge_refuses_any_mode_but_demo(bridge, environ):
    with pytest.raises(RuntimeError, match="STATUS_MODE=demo"):
        bridge.create_app(environ)


def _import_in_fresh_process(mode: str | None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "STATUS_MODE"}
    if mode is not None:
        env["STATUS_MODE"] = mode
    script = (
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('b', {str(BRIDGE)!r})\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        f"print(sorted(n for n in {LIVE_MODULES!r} if n in sys.modules))\n"
    )
    return subprocess.run(
        [sys.executable, "-c", script], cwd=ROOT, env=env, capture_output=True, text=True
    )


def test_bridge_will_not_import_without_demo_mode():
    proc = _import_in_fresh_process(None)

    assert proc.returncode != 0
    assert "STATUS_MODE=demo" in proc.stderr


def test_bridge_never_loads_live_adapters():
    proc = _import_in_fresh_process("demo")

    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "[]"
