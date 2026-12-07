"""The two read tools, called through an in-process MCP client. Demo data only."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from mcp import Client
from mcp.server import MCPServer

from project_status.adapters.demo.chat import DemoChat
from project_status.adapters.demo.status_log import DemoStatusLog
from project_status.adapters.demo.tracker import DemoTracker
from project_status.approval.memory import InMemoryApprovalStore
from project_status.config import Mode, Settings
from project_status.server import INSTRUCTIONS, create_server
from project_status.wiring import App

NOW = datetime(2026, 12, 2, 15, tzinfo=UTC)
TODAY = date(2026, 12, 2)
ZONE = ZoneInfo("UTC")


def server() -> MCPServer:
    settings = Settings(
        mode=Mode.DEMO,
        timezone=ZONE,
        approval_ttl_seconds=1800,
        project_keys=(),
        jira_base_url=None,
        jira_email=None,
        jira_api_token=None,
        google_service_account_file=None,
        sheets_spreadsheet_id=None,
        slack_bot_token=None,
        slack_channel_id=None,
    )
    app = App(
        settings=settings,
        tracker=DemoTracker(zone=ZONE),
        status_log=DemoStatusLog(),
        chat=DemoChat(),
        approvals=InMemoryApprovalStore(),
        now=lambda: NOW,
    )
    return create_server(app)


def run(awaitable):
    return asyncio.run(awaitable)


async def listed_tools(mcp_server):
    async with Client(mcp_server) as client:
        page = await client.list_tools()
        return page.tools


async def call(mcp_server, name: str, arguments: dict):
    async with Client(mcp_server) as client:
        return await client.call_tool(name, arguments)


def schema_of(tool) -> dict:
    dumped = tool.model_dump(by_alias=True)
    return dumped.get("inputSchema") or dumped.get("input_schema")


def test_the_read_tools_stay_read_only():
    mcp_server = server()
    tools = {tool.name: tool for tool in run(listed_tools(mcp_server))}

    assert {"list_projects", "get_project_status"} <= set(tools)
    assert mcp_server.instructions == INSTRUCTIONS
    for name in ("list_projects", "get_project_status"):
        hints = tools[name].annotations
        assert hints.read_only_hint is True
        assert hints.open_world_hint is True

    projects = schema_of(tools["list_projects"])
    assert projects.get("required", []) == []
    assert "List the projects" in (tools["list_projects"].description or "")

    status = schema_of(tools["get_project_status"])
    assert status["required"] == ["project_key"]
    assert "week_of" in status["properties"]
    assert "PORTAL" in status["properties"]["project_key"]["description"]
    assert "Monday" in status["properties"]["week_of"]["description"]
    assert "Say where one project stands" in (tools["get_project_status"].description or "")


def test_list_projects_returns_the_demo_boards():
    result = run(call(server(), "list_projects", {}))

    assert result.is_error is False
    projects = result.structured_content["result"]
    assert [(project["key"], project["name"]) for project in projects] == [
        ("PORTAL", "Northwind Portal"),
        ("BILL", "Harbor Billing"),
    ]


def test_get_project_status_includes_the_messy_cases():
    result = run(call(server(), "get_project_status", {"project_key": "PORTAL"}))

    assert result.is_error is False
    status = result.structured_content
    counts = status["counts"]
    assert counts["todo"] == 3
    assert counts["in_progress"] == 1
    assert counts["blocked"] == 2
    assert counts["done_in_period"] == 1
    assert counts["open_count"] == 6
    assert status["period"]["end"] == "2026-12-06"
    blockers = {item["key"]: item for item in status["blockers"]}
    assert blockers["PORTAL-16"]["blocked_reason"] == "Waiting on legal"
    assert blockers["PORTAL-21"]["blocked_reason"] is None
    assert blockers["PORTAL-21"]["title"] == "Homepage banner is stuck"
    assert [item["key"] for item in status["completed"]] == ["PORTAL-12"]
    assert status["due_or_overdue"][0]["key"] == "PORTAL-19"
    assert status["due_or_overdue"][0]["due_on"] == TODAY.isoformat()


def test_week_of_selects_the_older_finished_ticket():
    older = (TODAY - timedelta(days=40)).isoformat()
    result = run(
        call(
            server(),
            "get_project_status",
            {"project_key": "PORTAL", "week_of": older},
        )
    )

    assert result.is_error is False
    status = result.structured_content
    assert [item["key"] for item in status["completed"]] == ["PORTAL-7"]
    assert status["counts"]["done_in_period"] == 1
    assert status["counts"]["todo"] == 3


def test_an_unknown_project_is_a_tool_error():
    result = run(call(server(), "get_project_status", {"project_key": "NOPE"}))

    assert result.is_error is True
    text = result.content[0].text
    assert "project_not_found" in text
    assert "list_projects" in text


def test_an_odd_project_key_is_not_repeated():
    secret = "odd-key-secret"
    result = run(call(server(), "get_project_status", {"project_key": f"nope\n{secret}"}))

    assert result.is_error is True
    text = result.content[0].text
    assert "No project with that key" in text
    assert secret not in text
    assert "\n" not in text
