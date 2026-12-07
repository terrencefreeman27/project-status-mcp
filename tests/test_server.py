"""The package depends on the official MCP SDK."""

import inspect

from zoneinfo import ZoneInfo

from project_status.config import Mode, Settings
from project_status.server import SERVER_NAME, create_server
from project_status.services.update import confirm_action, preview_status_update
from project_status.wiring import build_app


def test_create_server_uses_the_official_sdk(monkeypatch):
    monkeypatch.setenv("STATUS_MODE", "live")
    monkeypatch.setenv("JIRA_API_TOKEN", "super-secret-token-value")
    app = build_app(
        Settings(
            mode=Mode.DEMO,
            timezone=ZoneInfo("UTC"),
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
    )
    server = create_server(app)

    assert server.name == SERVER_NAME
    assert server.name == "project-status"


def test_confirm_cannot_take_a_fresh_tracker_read():
    confirm_params = set(inspect.signature(confirm_action).parameters)
    preview_params = set(inspect.signature(preview_status_update).parameters)

    assert "tracker" not in confirm_params
    assert "approval_token" in confirm_params
    assert "note" not in confirm_params
    assert "tracker" in preview_params
    assert "note" in preview_params
