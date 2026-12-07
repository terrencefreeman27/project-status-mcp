"""The package depends on the official MCP SDK. Tools come in a later step."""

import inspect

from project_status.server import SERVER_NAME, create_server
from project_status.services.update import confirm_action, preview_status_update


def test_create_server_uses_the_official_sdk():
    server = create_server()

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
