"""Resources and prompts, read through an in-process MCP client."""

import asyncio
import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest
from mcp import Client
from mcp.shared.exceptions import MCPError

from project_status.adapters.demo.chat import DemoChat
from project_status.adapters.demo.status_log import DemoStatusLog
from project_status.approval.memory import InMemoryApprovalStore
from project_status.approval.sqlite import SqliteApprovalStore
from project_status.config import load_settings
from project_status.domain.models import Project
from project_status.errors import UpstreamError
from project_status.server import create_server
from project_status.wiring import App, build_app

NOW = datetime(2026, 12, 2, 15, tzinfo=UTC)


def make_app(**overrides) -> App:
    demo = build_app(load_settings({}))
    values = {**vars(demo), "now": lambda: NOW, **overrides}
    return App(**values)


def session(app: App, steps):
    async def go():
        async with Client(create_server(app)) as client:
            return await steps(client)

    return asyncio.run(go())


async def read(client: Client, uri: str):
    result = await client.read_resource(uri)
    assert len(result.contents) == 1
    assert result.contents[0].mime_type == "application/json"
    return json.loads(result.contents[0].text)


async def read_error(client: Client, uri: str) -> MCPError:
    """The protocol error. Caught here because leaving the client wraps it in a group."""
    with pytest.raises(MCPError) as caught:
        await client.read_resource(uri)
    return caught.value


async def preview(client: Client, key: str = "PORTAL") -> str:
    result = await client.call_tool("preview_status_update", {"project_key": key})
    assert result.is_error is False
    return result.structured_content["approval_token"]


@pytest.fixture(params=["memory", "sqlite"])
def approvals(request: pytest.FixtureRequest, tmp_path: Path):
    if request.param == "memory":
        return InMemoryApprovalStore()
    return SqliteApprovalStore(tmp_path / "approvals.sqlite3")


def test_the_server_lists_its_resources_and_prompts():
    async def steps(client: Client):
        return (
            await client.list_resources(),
            await client.list_resource_templates(),
            await client.list_prompts(),
        )

    resources, templates, prompts = session(make_app(), steps)

    assert {(str(item.uri), item.mime_type) for item in resources.resources} == {
        ("status://projects", "application/json"),
        ("status://approvals", "application/json"),
    }
    assert [(item.uri_template, item.mime_type) for item in templates.resource_templates] == [
        ("status://audit/{token}", "application/json")
    ]
    arguments = {
        prompt.name: {item.name: item.required for item in prompt.arguments}
        for prompt in prompts.prompts
    }
    assert arguments == {
        "weekly-status-brief": {"project_key": True, "week_of": False},
        "blocker-escalation": {"project_key": True, "week_of": False},
    }


def test_projects_are_sorted_by_key():
    projects = session(make_app(), lambda client: read(client, "status://projects"))

    assert [project["key"] for project in projects] == ["BILL", "PORTAL"]
    assert set(projects[0]) == {"key", "name", "url"}


def test_a_tracker_failure_names_the_service_and_status_only():
    class Down:
        def list_projects(self) -> list[Project]:
            raise UpstreamError("GitHub", 503)

    failure = session(
        make_app(tracker=Down()), lambda client: read_error(client, "status://projects")
    )

    assert failure.error.message == "upstream_error: GitHub could not be reached (HTTP 503)."


def test_approvals_and_audit_follow_a_plan_through_confirm(approvals):
    async def steps(client: Client):
        empty = await read(client, "status://approvals")
        token = await preview(client)
        pending = await read(client, "status://approvals")
        pending_audit = await read(client, f"status://audit/{token}")
        confirmed = await client.call_tool("confirm_action", {"approval_token": token})
        done = await read(client, "status://approvals")
        done_audit = await read(client, f"status://audit/{token}")
        return empty, token, pending, pending_audit, confirmed, done, done_audit

    empty, token, pending, pending_audit, confirmed, done, done_audit = session(
        make_app(approvals=approvals), steps
    )

    assert empty == []
    expected = {
        "token": token,
        "phase": "pending",
        "project_key": "PORTAL",
        "week_start": "2026-11-30",
        "week_end": "2026-12-06",
        "expires_at": "2026-12-02T15:30:00Z",
        "outcome": None,
    }
    assert pending == [expected]
    assert set(pending_audit) == {"token", "phase", "plan", "result"}
    assert pending_audit["phase"] == "pending"
    assert pending_audit["result"] is None
    assert done == [{**expected, "phase": "completed", "outcome": "completed"}]
    assert done_audit["plan"] == pending_audit["plan"]
    assert done_audit["result"] == confirmed.structured_content


def test_reading_resources_writes_nothing_and_gives_the_same_text(approvals):
    log, chat = DemoStatusLog(), DemoChat()
    app = make_app(approvals=approvals, status_log=log, chat=chat)

    async def steps(client: Client):
        first = await preview(client)
        await preview(client, "BILL")
        before = approvals.list_records()
        rounds = []
        for _round in range(2):
            texts = []
            for uri in ("status://projects", "status://approvals", f"status://audit/{first}"):
                texts.append((await client.read_resource(uri)).contents[0].text)
            rounds.append(texts)
        return before, rounds

    before, rounds = session(app, steps)

    assert rounds[0] == rounds[1]
    assert approvals.list_records() == before
    assert log.rows() == ()
    assert chat.messages() == ()


def test_an_unknown_audit_token_is_a_clean_error(approvals, caplog):
    caplog.set_level(logging.INFO)

    failure = session(
        make_app(approvals=approvals),
        lambda client: read_error(client, "status://audit/missing-token"),
    )

    assert failure.error.code == -32602
    assert failure.error.message == (
        "plan_not_found: No preview matches this token. "
        "Run the preview again. Nothing was written."
    )
    assert "Traceback" not in caplog.text


def prompt_text(name: str, arguments: dict[str, str]) -> str:
    result = session(make_app(), lambda client: client.get_prompt(name, arguments))
    assert [message.role for message in result.messages] == ["user"]
    return result.messages[0].content.text


def test_the_weekly_brief_waits_for_approval_before_confirm():
    text = prompt_text("weekly-status-brief", {"project_key": "PORTAL", "week_of": "2026-12-02"})

    assert 'project_key="PORTAL" and week_of="2026-12-02"' in text
    assert "Do not invent" in text
    steps = [text.index(name) for name in ("get_project_status", "preview_status_update", "confirm_action")]
    assert steps == sorted(steps)
    assert "only after I explicitly approve" in text


def test_the_escalation_is_a_draft_and_is_not_posted():
    text = prompt_text("blocker-escalation", {"project_key": "BILL"})

    assert 'project_key="BILL"' in text
    assert "week_of" not in text
    assert "get_project_status" in text
    assert "owner" in text and "blocked reason" in text
    assert "human review" in text
    assert "do not call preview_status_update or confirm_action" in text


@pytest.mark.parametrize("name", ["weekly-status-brief", "blocker-escalation"])
def test_a_blank_week_is_the_current_week(name: str):
    assert prompt_text(name, {"project_key": "PORTAL", "week_of": " "}) == prompt_text(
        name, {"project_key": "PORTAL"}
    )
