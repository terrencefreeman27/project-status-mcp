"""Sheets status log against a fake HTTP client. No Google account and no network."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from zoneinfo import ZoneInfo

from project_status.adapters.sheets.status_log import SheetsStatusLog
from project_status.approval.memory import InMemoryApprovalStore
from project_status.config import Mode, Settings
from project_status.domain.models import (
    STATUS_LOG_HEADERS,
    ActionPlan,
    AppendStatusRow,
    Project,
    StatusLogRow,
)
from project_status.domain.snapshot import build_snapshot
from project_status.errors import ConfigError, DestinationMismatch, UpstreamError
from project_status.services.update import confirm_action

SHEET = "sheet-123"
TOKEN = "ya29-sheets-secret"
SECRET_KEY = "private-key-secret-value"
ACCOUNT_EMAIL = "bot@project.iam.gserviceaccount.com"
AS_OF = datetime(2026, 12, 2, 15, tzinfo=UTC)


def settings(**overrides) -> Settings:
    values = {
        "mode": Mode.LIVE,
        "timezone": ZoneInfo("UTC"),
        "approval_ttl_seconds": 1800,
        "project_keys": ("PORTAL",),
        "jira_base_url": None,
        "jira_email": None,
        "jira_api_token": None,
        "google_service_account_file": "/tmp/service-account.json",
        "sheets_spreadsheet_id": SHEET,
        "slack_bot_token": None,
        "slack_channel_id": None,
        "sheets_tab_name": "Status Log",
    }
    values.update(overrides)
    return Settings(**values)


def sample_row(note: str = "Ship the banner") -> StatusLogRow:
    return StatusLogRow(
        week_ending=datetime(2026, 12, 6).date(),
        project_key="PORTAL",
        project_name="Northwind Portal",
        todo=1,
        in_progress=2,
        blocked=1,
        done_in_period=1,
        open_count=4,
        blocker_summary="Waiting on legal",
        note=note,
        source_as_of=AS_OF,
    )


def append_body(updated_range: str = "'Status Log'!A2:K2") -> dict:
    return {"updates": {"updatedRange": updated_range, "updatedRows": 1}}


class Script:
    """Saved responses in order. Each call is recorded."""

    def __init__(self, responses: list[httpx.Response]) -> None:
        self.responses = responses
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if not self.responses:
            raise AssertionError(f"unexpected {request.method} {request.url}")
        return self.responses.pop(0)


def log(script: Script, **setting_overrides) -> SheetsStatusLog:
    client = httpx.Client(transport=httpx.MockTransport(script))
    return SheetsStatusLog(
        settings(**setting_overrides),
        client=client,
        access_token=TOKEN,
    )


def assert_timed_and_authorized(request: httpx.Request) -> None:
    assert request.extensions["timeout"]["read"] == 20.0
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in str(request.url)


def test_matching_header_appends_raw_text_and_names_the_range():
    script = Script(
        [
            httpx.Response(200, json={"values": [list(STATUS_LOG_HEADERS)]}),
            httpx.Response(200, json=append_body()),
        ]
    )
    receipt = log(script).append(SHEET, sample_row("=1+1"))

    assert receipt == "appended 'Status Log'!A2:K2 on sheet sheet-123 tab Status Log"
    assert len(script.requests) == 2
    read, write = script.requests
    assert read.method == "GET"
    assert "%27Status%20Log%27%211%3A1" in str(read.url)
    assert write.method == "POST"
    assert write.url.params["valueInputOption"] == "RAW"
    assert write.url.params["insertDataOption"] == "INSERT_ROWS"
    body = json.loads(write.content)
    assert body["values"][0][STATUS_LOG_HEADERS.index("note")] == "'=1+1"
    for request in script.requests:
        assert_timed_and_authorized(request)
        assert TOKEN not in request.content.decode()


def test_an_empty_tab_gets_the_header_before_the_row():
    script = Script(
        [
            httpx.Response(200, json={}),
            httpx.Response(200, json=append_body("'Status Log'!A1:K1")),
            httpx.Response(200, json=append_body("'Status Log'!A2:K2")),
        ]
    )
    receipt = log(script).append(SHEET, sample_row())
    posts = [request for request in script.requests if request.method == "POST"]

    assert len(script.requests) == 3
    assert json.loads(posts[0].content)["values"] == [list(STATUS_LOG_HEADERS)]
    assert json.loads(posts[1].content)["values"][0][0] == "2026-12-06"
    assert posts[0].url.params["valueInputOption"] == "RAW"
    assert receipt == "appended 'Status Log'!A2:K2 on sheet sheet-123 tab Status Log"


def test_a_wrong_header_or_missing_tab_writes_nothing():
    mismatch = Script(
        [httpx.Response(200, json={"values": [["secret-header", "other"]]})]
    )
    with pytest.raises(DestinationMismatch, match="Status Log") as wrong:
        log(mismatch).append(SHEET, sample_row())
    assert list(STATUS_LOG_HEADERS)[0] in str(wrong.value)
    assert "secret-header" not in str(wrong.value)
    assert mismatch.requests[0].method == "GET"
    assert len(mismatch.requests) == 1

    missing = Script([httpx.Response(400, json={"error": "secret-body"})])
    with pytest.raises(DestinationMismatch, match="missing") as gone:
        log(missing, sheets_tab_name="Weekly").append(SHEET, sample_row())
    assert "Weekly" in str(gone.value)
    assert "secret-body" not in str(gone.value)
    assert len(missing.requests) == 1


def test_the_wrong_spreadsheet_does_not_call_sheets():
    script = Script([])
    with pytest.raises(DestinationMismatch, match="other-sheet"):
        log(script).append("other-sheet", sample_row())
    assert script.requests == []


def test_http_errors_name_the_status_and_the_setup_variable():
    forbidden = Script(
        [
            httpx.Response(
                403,
                json={"error": {"message": f"share with {ACCOUNT_EMAIL} {TOKEN}"}},
            )
        ]
    )
    with pytest.raises(UpstreamError, match="HTTP 403") as denied:
        log(forbidden).append(SHEET, sample_row())
    text = str(denied.value)
    assert "GOOGLE_SERVICE_ACCOUNT_FILE" in text
    assert ACCOUNT_EMAIL not in text
    assert TOKEN not in text

    missing = Script([httpx.Response(404, json={"error": TOKEN})])
    with pytest.raises(UpstreamError, match="HTTP 404") as lost:
        log(missing).append(SHEET, sample_row())
    assert "SHEETS_SPREADSHEET_ID" in str(lost.value)
    assert TOKEN not in str(lost.value)


def test_a_timeout_does_not_include_the_transport_message():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout(TOKEN)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    sheet = SheetsStatusLog(settings(), client=client, access_token=TOKEN)
    with pytest.raises(UpstreamError, match="HTTP 408") as caught:
        sheet.append(SHEET, sample_row())
    assert TOKEN not in str(caught.value)


def test_a_quoted_tab_name_is_escaped():
    script = Script(
        [
            httpx.Response(200, json={"values": [list(STATUS_LOG_HEADERS)]}),
            httpx.Response(200, json=append_body("'O''Brien'!A2:K2")),
        ]
    )
    receipt = log(script, sheets_tab_name="O'Brien").append(SHEET, sample_row())
    assert "O%27%27Brien" in str(script.requests[0].url)
    assert receipt == "appended 'O''Brien'!A2:K2 on sheet sheet-123 tab O'Brien"


def test_confirm_result_names_the_sheet_tab_and_range():
    script = Script(
        [
            httpx.Response(200, json={"values": [list(STATUS_LOG_HEADERS)]}),
            httpx.Response(200, json=append_body()),
        ]
    )
    project = Project(key="PORTAL", name="Northwind Portal")
    snapshot = build_snapshot(project, [], as_of=AS_OF, zone=ZoneInfo("UTC"))
    row = sample_row()
    plan = ActionPlan(
        project_key="PORTAL",
        snapshot=snapshot,
        actions=(AppendStatusRow(spreadsheet_id=SHEET, row=row),),
        created_at=AS_OF,
        expires_at=AS_OF + timedelta(minutes=30),
    )
    store = InMemoryApprovalStore()
    token = store.put(plan)

    class UnusedChat:
        def destination_id(self) -> str:
            return "C0"

        def post(self, message: object) -> str:
            raise AssertionError("chat was called")

    result = confirm_action(
        store,
        log(script),
        UnusedChat(),
        token,
        as_of=AS_OF,
    )

    assert result.results[0].ok is True
    assert result.results[0].detail == (
        "appended 'Status Log'!A2:K2 on sheet sheet-123 tab Status Log"
    )


def test_the_service_account_file_supplies_the_token(tmp_path: Path, monkeypatch):
    path = tmp_path / "service-account.json"
    path.write_text(
        json.dumps(
            {
                "type": "service_account",
                "client_email": ACCOUNT_EMAIL,
                "private_key": SECRET_KEY,
            }
        ),
        encoding="utf-8",
    )
    seen: dict = {}

    class FakeCredentials:
        token = "ya29-from-file"

        def refresh(self, request: object) -> None:
            seen["refreshed"] = True

    def from_info(info: dict, scopes: list[str]):
        seen["info"] = info
        seen["scopes"] = scopes
        return FakeCredentials()

    monkeypatch.setattr(
        "google.oauth2.service_account.Credentials.from_service_account_info",
        from_info,
    )
    script = Script(
        [
            httpx.Response(200, json={"values": [list(STATUS_LOG_HEADERS)]}),
            httpx.Response(200, json=append_body()),
        ]
    )
    client = httpx.Client(transport=httpx.MockTransport(script))
    sheet = SheetsStatusLog(
        settings(google_service_account_file=str(path)),
        client=client,
    )

    sheet.append(SHEET, sample_row())

    assert seen["refreshed"] is True
    assert seen["scopes"] == ["https://www.googleapis.com/auth/spreadsheets"]
    assert seen["info"]["client_email"] == ACCOUNT_EMAIL
    assert script.requests[0].headers["authorization"] == "Bearer ya29-from-file"
    blob = str(script.requests[0].url) + script.requests[0].content.decode()
    assert SECRET_KEY not in blob
    assert ACCOUNT_EMAIL not in blob


def test_a_bad_service_account_file_names_the_variable_only(tmp_path: Path):
    path = tmp_path / "service-account.json"
    path.write_text(
        json.dumps({"type": "service_account", "private_key": SECRET_KEY}),
        encoding="utf-8",
    )
    script = Script([])
    client = httpx.Client(transport=httpx.MockTransport(script))
    sheet = SheetsStatusLog(
        settings(google_service_account_file=str(path)),
        client=client,
    )

    with pytest.raises(ConfigError, match="GOOGLE_SERVICE_ACCOUNT_FILE") as caught:
        sheet.append(SHEET, sample_row())

    assert SECRET_KEY not in str(caught.value)
    assert ACCOUNT_EMAIL not in str(caught.value)
    assert script.requests == []


def _sheet_plan() -> ActionPlan:
    project = Project(key="PORTAL", name="Northwind Portal")
    snapshot = build_snapshot(project, [], as_of=AS_OF, zone=ZoneInfo("UTC"))
    return ActionPlan(
        project_key="PORTAL",
        snapshot=snapshot,
        actions=(AppendStatusRow(spreadsheet_id=SHEET, row=sample_row()),),
        created_at=AS_OF,
        expires_at=AS_OF + timedelta(minutes=30),
    )


class _QuietChat:
    def destination_id(self) -> str:
        return "C0"

    def post(self, message: object) -> str:
        raise AssertionError("chat was called")


def test_a_sign_in_failure_releases_the_plan(tmp_path: Path):
    path = tmp_path / "service-account.json"
    path.write_text(
        json.dumps({"type": "service_account", "private_key": SECRET_KEY}),
        encoding="utf-8",
    )
    script = Script([])
    client = httpx.Client(transport=httpx.MockTransport(script))
    sheet = SheetsStatusLog(settings(google_service_account_file=str(path)), client=client)
    store = InMemoryApprovalStore()
    token = store.put(_sheet_plan())

    with pytest.raises(ConfigError, match="GOOGLE_SERVICE_ACCOUNT_FILE") as caught:
        confirm_action(store, sheet, _QuietChat(), token, as_of=AS_OF)

    assert SECRET_KEY not in str(caught.value)
    assert store.recall(token) is None
    assert script.requests == []


def test_a_header_read_failure_releases_the_plan():
    script = Script([httpx.Response(403, json={"error": TOKEN})])
    store = InMemoryApprovalStore()
    token = store.put(_sheet_plan())

    with pytest.raises(UpstreamError, match="HTTP 403") as caught:
        confirm_action(store, log(script), _QuietChat(), token, as_of=AS_OF)

    assert "GOOGLE_SERVICE_ACCOUNT_FILE" in str(caught.value)
    assert TOKEN not in str(caught.value)
    assert store.recall(token) is None
    assert [request.method for request in script.requests] == ["GET"]
    claimed = store.claim(token, AS_OF)
    store.release(token)
    assert claimed.project_key == "PORTAL"


def test_a_post_failure_closes_the_plan():
    script = Script(
        [
            httpx.Response(200, json={"values": [list(STATUS_LOG_HEADERS)]}),
            httpx.Response(500, json={"error": TOKEN}),
        ]
    )
    store = InMemoryApprovalStore()
    token = store.put(_sheet_plan())

    result = confirm_action(store, log(script), _QuietChat(), token, as_of=AS_OF)

    assert result.outcome.value == "partial"
    assert "may have landed" in result.results[0].detail
    assert TOKEN not in result.results[0].detail
    assert store.recall(token) == result
    assert [request.method for request in script.requests] == ["GET", "POST"]
