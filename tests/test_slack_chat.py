"""Slack chat against a fake HTTP client. No workspace and no real token."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from zoneinfo import ZoneInfo

from project_status.adapters.slack.chat import SlackChat
from project_status.approval.memory import InMemoryApprovalStore
from project_status.config import Mode, Settings
from project_status.domain.models import (
    ActionPlan,
    ChatMessage,
    PostChatMessage,
    Project,
)
from project_status.domain.snapshot import build_snapshot
from project_status.errors import DestinationMismatch, UpstreamError
from project_status.rendering.update import render_status_update
from project_status.services.update import confirm_action

CHANNEL = "C0123456789"
TOKEN = "xoxb-slack-secret-value"
TS = "1712345678.000100"
AS_OF = datetime(2026, 12, 2, 15, tzinfo=UTC)
NOTE = "See <!channel> <!here> <@U123> & friends"


def settings() -> Settings:
    return Settings(
        mode=Mode.LIVE,
        timezone=ZoneInfo("UTC"),
        approval_ttl_seconds=1800,
        project_keys=("PORTAL",),
        jira_base_url=None,
        jira_email=None,
        jira_api_token=None,
        google_service_account_file=None,
        sheets_spreadsheet_id=None,
        slack_bot_token=TOKEN,
        slack_channel_id=CHANNEL,
    )


def message(text: str, channel: str = CHANNEL) -> ChatMessage:
    return ChatMessage(channel_id=channel, text=text)


class Script:
    def __init__(self, responses: list[httpx.Response]) -> None:
        self.responses = responses
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if not self.responses:
            raise AssertionError(f"unexpected {request.method} {request.url}")
        return self.responses.pop(0)


def chat(script: Script, sleep=None) -> SlackChat:
    client = httpx.Client(transport=httpx.MockTransport(script))
    return SlackChat(settings(), client=client, sleep=sleep)


def posted(**extra) -> dict:
    body = {"ok": True, "channel": CHANNEL, "ts": TS, "message": {"text": TOKEN}}
    body.update(extra)
    return body


def assert_request(request: httpx.Request) -> dict:
    assert request.method == "POST"
    assert request.url.path == "/api/chat.postMessage"
    assert str(request.url).startswith("https://slack.com/api/chat.postMessage")
    assert request.extensions["timeout"]["read"] == 20.0
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in str(request.url)
    body = json.loads(request.content)
    assert TOKEN not in request.content.decode()
    return body


def test_a_note_cannot_broadcast_or_mention():
    script = Script([httpx.Response(200, json=posted())])
    project = Project(key="PORTAL", name="Northwind Portal")
    snapshot = build_snapshot(project, [], as_of=AS_OF, zone=ZoneInfo("UTC"))
    rendered = render_status_update(snapshot, note=NOTE)
    receipt = chat(script).post(message(rendered.chat_text))
    body = assert_request(script.requests[0])

    assert "<!channel>" in rendered.chat_text
    assert body["channel"] == CHANNEL
    assert body["unfurl_links"] is False
    assert body["unfurl_media"] is False
    assert body["mrkdwn"] is True
    assert "&lt;!channel&gt;" in body["text"]
    assert "&lt;!here&gt;" in body["text"]
    assert "&lt;@U123&gt;" in body["text"]
    assert "&amp; friends" in body["text"]
    assert "&amp;lt;" not in body["text"]
    for raw in ("<!channel>", "<!here>", "<@U123>"):
        assert raw not in body["text"]
    assert "To do:" in body["text"]
    assert receipt == f"posted {TS} in {CHANNEL}"
    assert TOKEN not in receipt


def test_the_wrong_channel_does_not_call_slack():
    script = Script([])
    with pytest.raises(DestinationMismatch, match="C999"):
        chat(script).post(message("Status", channel="C999"))
    assert script.requests == []


@pytest.mark.parametrize(
    ("error", "hint"),
    [
        ("not_in_channel", "Invite the app to the channel"),
        ("channel_not_found", "SLACK_CHANNEL_ID"),
        ("invalid_auth", "SLACK_BOT_TOKEN"),
        ("not_authed", "SLACK_BOT_TOKEN"),
        ("token_revoked", "SLACK_BOT_TOKEN"),
        ("missing_scope", "chat:write"),
    ],
)
def test_a_refusal_before_posting_names_the_fix(error: str, hint: str):
    script = Script(
        [httpx.Response(200, json={"ok": False, "error": error, "detail": TOKEN})]
    )
    with pytest.raises(DestinationMismatch, match=hint) as caught:
        chat(script).post(message("Status"))
    assert TOKEN not in str(caught.value)
    assert len(script.requests) == 1


def test_an_unknown_slack_error_does_not_echo_the_body():
    script = Script(
        [httpx.Response(200, json={"ok": False, "error": f"weird-{TOKEN}"})]
    )
    with pytest.raises(UpstreamError, match="HTTP 200") as caught:
        chat(script).post(message("Status"))
    assert TOKEN not in str(caught.value)
    assert "weird-" not in str(caught.value)


def test_a_server_error_is_not_retried():
    script = Script([httpx.Response(500, json={"ok": False, "error": TOKEN})])
    with pytest.raises(UpstreamError, match="HTTP 500") as caught:
        chat(script).post(message("Status"))
    assert TOKEN not in str(caught.value)
    assert len(script.requests) == 1


def test_a_timeout_is_not_retried():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectTimeout(TOKEN)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    slack = SlackChat(settings(), client=client)
    with pytest.raises(UpstreamError, match="HTTP 408") as caught:
        slack.post(message("Status"))
    assert calls["n"] == 1
    assert TOKEN not in str(caught.value)


def test_one_rate_limit_is_retried_then_the_saved_post_succeeds():
    waits: list[float] = []
    script = Script(
        [
            httpx.Response(429, headers={"Retry-After": "99"}, json={"error": TOKEN}),
            httpx.Response(200, json=posted()),
        ]
    )
    receipt = chat(script, sleep=waits.append).post(message("Status"))
    assert waits == [5.0]
    assert len(script.requests) == 2
    assert receipt == f"posted {TS} in {CHANNEL}"
    assert TOKEN not in receipt


def test_a_second_rate_limit_fails_without_another_wait():
    waits: list[float] = []
    script = Script(
        [
            httpx.Response(429, headers={"Retry-After": "soon"}, json={"error": TOKEN}),
            httpx.Response(429, headers={"Retry-After": "0"}, json={"error": TOKEN}),
        ]
    )
    with pytest.raises(UpstreamError, match="HTTP 429") as caught:
        chat(script, sleep=waits.append).post(message("Status"))
    assert waits == [1.0]
    assert len(script.requests) == 2
    assert TOKEN not in str(caught.value)


class UnusedLog:
    def destination_id(self) -> str:
        return "sheet-123"

    def append(self, spreadsheet_id: str, row: object) -> str:
        raise AssertionError("the sheet was called")


def _plan(text: str) -> ActionPlan:
    project = Project(key="PORTAL", name="Northwind Portal")
    snapshot = build_snapshot(project, [], as_of=AS_OF, zone=ZoneInfo("UTC"))
    return ActionPlan(
        project_key="PORTAL",
        snapshot=snapshot,
        actions=(PostChatMessage(message=message(text)),),
        created_at=AS_OF,
        expires_at=AS_OF + timedelta(minutes=30),
    )


def test_confirm_result_names_the_channel_and_timestamp():
    script = Script([httpx.Response(200, json=posted())])
    store = InMemoryApprovalStore()
    token = store.put(_plan("Status for Northwind"))
    result = confirm_action(store, UnusedLog(), chat(script), token, as_of=AS_OF)
    assert result.results[0].ok is True
    assert result.results[0].detail == f"posted {TS} in {CHANNEL}"
    assert TOKEN not in result.results[0].detail


def test_a_refusal_releases_the_plan_when_nothing_was_written():
    script = Script(
        [httpx.Response(200, json={"ok": False, "error": "not_in_channel", "detail": TOKEN})]
    )
    store = InMemoryApprovalStore()
    token = store.put(_plan("Status for Northwind"))
    with pytest.raises(DestinationMismatch, match="Invite the app"):
        confirm_action(store, UnusedLog(), chat(script), token, as_of=AS_OF)
    claimed = store.claim(token, AS_OF)
    store.release(token)
    assert claimed.project_key == "PORTAL"


def test_an_unclear_post_closes_the_plan_and_is_not_sent_again():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(500, json={"error": TOKEN})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    slack = SlackChat(settings(), client=client)
    store = InMemoryApprovalStore()
    token = store.put(_plan("Status for Northwind"))
    result = confirm_action(store, UnusedLog(), slack, token, as_of=AS_OF)
    again = confirm_action(store, UnusedLog(), slack, token, as_of=AS_OF)
    assert result.outcome.value == "partial"
    assert "may have landed" in result.results[0].detail
    assert CHANNEL in result.results[0].detail
    assert TOKEN not in result.results[0].detail
    assert again.results == result.results
    assert calls["n"] == 1
