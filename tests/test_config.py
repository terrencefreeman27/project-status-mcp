"""Settings loading. A passed mapping is the only source, and secrets stay out of text."""

import asyncio
import logging
from pathlib import Path

import pytest
from mcp import Client

from project_status.approval.memory import InMemoryApprovalStore
from project_status.approval.sqlite import SqliteApprovalStore
from project_status.config import Mode, load_settings
from project_status.errors import ConfigError
from project_status.server import create_server
from project_status.wiring import build_app

SECRET = "super-secret-token-value"


def test_default_mode_is_demo_and_ignores_the_process_environment(monkeypatch):
    monkeypatch.setenv("STATUS_MODE", "live")
    monkeypatch.setenv("JIRA_API_TOKEN", SECRET)

    settings = load_settings({})

    assert settings.mode is Mode.DEMO
    assert settings.approval_ttl_seconds == 1800
    assert settings.timezone.key == "UTC"
    assert settings.jira_api_token is None
    assert settings.sheets_tab_name == "Status Log"
    assert SECRET not in repr(settings)


def test_sheets_tab_name_can_be_set_and_blank_uses_the_default():
    named = load_settings({"SHEETS_TAB_NAME": "Weekly"})
    blank = load_settings({"SHEETS_TAB_NAME": "   "})

    assert named.sheets_tab_name == "Weekly"
    assert blank.sheets_tab_name == "Status Log"
    assert "Weekly" in repr(named)


def test_jira_base_url_and_project_keys_do_not_echo_odd_values(tmp_path: Path):
    secret = "url-secret-value"
    credential = tmp_path / "service-account.json"
    credential.write_text('{"type": "service_account"}', encoding="utf-8")

    with pytest.raises(ConfigError) as caught:
        load_settings(
            {
                "STATUS_MODE": "live",
                "JIRA_BASE_URL": f"https://alice:{secret}@example.atlassian.net/wiki?token={secret}#part",
                "JIRA_EMAIL": "you@example.com",
                "JIRA_API_TOKEN": "token",
                "JIRA_PROJECT_KEYS": f"PORTAL, not a key {secret}",
                "GOOGLE_SERVICE_ACCOUNT_FILE": str(credential),
                "SHEETS_SPREADSHEET_ID": "sheet-123",
                "SLACK_BOT_TOKEN": "xoxb-token",
                "SLACK_CHANNEL_ID": "C0123456789",
            }
        )

    message = str(caught.value)
    assert "no user, password, path, query, or fragment" in message
    assert "uppercase project key" in message
    assert secret not in message
    assert "alice" not in message

    accepted = load_settings(
        {
            "STATUS_MODE": "live",
            "JIRA_BASE_URL": "https://example.atlassian.net/",
            "JIRA_EMAIL": "you@example.com",
            "JIRA_API_TOKEN": "token",
            "JIRA_PROJECT_KEYS": "PORTAL",
            "GOOGLE_SERVICE_ACCOUNT_FILE": str(credential),
            "SHEETS_SPREADSHEET_ID": "sheet-123",
            "SLACK_BOT_TOKEN": "xoxb-token",
            "SLACK_CHANNEL_ID": "C0123456789",
            "STATUS_DB_PATH": str(tmp_path / "ok.sqlite3"),
        }
    )
    assert accepted.jira_base_url == "https://example.atlassian.net/"


def test_db_path_defaults_and_can_be_set():
    assert load_settings({}).db_path == "./data/approvals.sqlite3"
    assert load_settings({"STATUS_DB_PATH": "   "}).db_path == "./data/approvals.sqlite3"
    chosen = load_settings({"STATUS_DB_PATH": "/tmp/plans.sqlite3"})
    assert chosen.db_path == "/tmp/plans.sqlite3"
    assert "/tmp/plans.sqlite3" in repr(chosen)


def test_live_mode_names_missing_variables_and_hides_secrets():
    with pytest.raises(ConfigError) as caught:
        load_settings(
            {
                "STATUS_MODE": "live",
                "JIRA_API_TOKEN": SECRET,
                "SLACK_BOT_TOKEN": SECRET,
            }
        )

    message = str(caught.value)
    assert message.startswith("config_error:")
    assert "JIRA_BASE_URL" in message
    assert "JIRA_PROJECT_KEYS" in message
    assert "GOOGLE_SERVICE_ACCOUNT_FILE" in message
    assert SECRET not in message


def test_repr_marks_secrets_as_set_without_their_values():
    settings = load_settings(
        {
            "JIRA_EMAIL": "owner@example.com",
            "JIRA_API_TOKEN": SECRET,
            "SLACK_BOT_TOKEN": SECRET,
            "GOOGLE_SERVICE_ACCOUNT_FILE": "/tmp/service-account.json",
            "SHEETS_SPREADSHEET_ID": "sheet-123",
        }
    )

    text = repr(settings)
    assert "jira_api_token=set" in text
    assert "slack_bot_token=set" in text
    assert "jira_email=set" in text
    assert "google_service_account_file=set" in text
    assert "sheet-123" in text
    assert SECRET not in text
    assert "owner@example.com" not in text
    assert "/tmp/service-account.json" not in text


def test_unknown_timezone_does_not_echo_the_value():
    with pytest.raises(ConfigError, match="STATUS_TIMEZONE") as caught:
        load_settings({"STATUS_TIMEZONE": SECRET})

    assert SECRET not in str(caught.value)


def test_demo_mode_ignores_invalid_live_values():
    settings = load_settings(
        {
            "JIRA_BASE_URL": f"http://{SECRET}",
            "JIRA_API_TOKEN": SECRET,
            "SLACK_BOT_TOKEN": SECRET,
            "JIRA_PROJECT_KEYS": "PORTAL, PORTAL",
        }
    )

    assert settings.mode is Mode.DEMO
    assert SECRET not in repr(settings)
    assert f"http://{SECRET}" not in repr(settings)


def test_bad_mode_does_not_echo_the_value():
    with pytest.raises(ConfigError, match="STATUS_MODE must be demo or live") as caught:
        load_settings({"STATUS_MODE": SECRET})

    assert SECRET not in str(caught.value)


def test_live_mode_reports_every_problem_in_one_error(tmp_path: Path):
    bad_json = tmp_path / "account.json"
    bad_json.write_text(f"not json {SECRET}", encoding="utf-8")

    with pytest.raises(ConfigError) as caught:
        load_settings(
            {
                "STATUS_MODE": "live",
                "JIRA_BASE_URL": f"http://jira.example/{SECRET}",
                "JIRA_EMAIL": "not-an-email",
                "JIRA_API_TOKEN": SECRET,
                "JIRA_PROJECT_KEYS": "PORTAL, PORTAL",
                "GOOGLE_SERVICE_ACCOUNT_FILE": str(bad_json),
                "SHEETS_SPREADSHEET_ID": "",
                "SLACK_BOT_TOKEN": f"xoxp-{SECRET}",
                "SLACK_CHANNEL_ID": "",
            }
        )

    message = str(caught.value)
    assert message.startswith("config_error: Live mode cannot start.")
    for name in (
        "JIRA_BASE_URL",
        "JIRA_EMAIL",
        "JIRA_PROJECT_KEYS",
        "GOOGLE_SERVICE_ACCOUNT_FILE",
        "SHEETS_SPREADSHEET_ID",
        "SLACK_BOT_TOKEN",
        "SLACK_CHANNEL_ID",
    ):
        assert name in message
    assert "JIRA_API_TOKEN is missing" not in message
    assert SECRET not in message
    assert "not json" not in message
    assert "xoxp-" not in message


def test_complete_live_settings_start_without_a_network_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    credential = tmp_path / "service-account.json"
    credential.write_text(
        '{"type": "service_account", "private_key": "' + SECRET + '"}',
        encoding="utf-8",
    )
    settings = load_settings(
        {
            "STATUS_MODE": "live",
            "JIRA_BASE_URL": "https://example.atlassian.net",
            "JIRA_EMAIL": "you@example.com",
            "JIRA_API_TOKEN": SECRET,
            "JIRA_PROJECT_KEYS": "PORTAL,BILL",
            "GOOGLE_SERVICE_ACCOUNT_FILE": str(credential),
            "SHEETS_SPREADSHEET_ID": "sheet-123",
            "SLACK_BOT_TOKEN": f"xoxb-{SECRET}",
            "SLACK_CHANNEL_ID": "C0123456789",
            "STATUS_DB_PATH": str(tmp_path / "approvals.sqlite3"),
        }
    )

    order: list[str] = []
    from project_status import wiring

    real_jira = wiring.JiraTracker
    real_sheets = wiring.SheetsStatusLog
    real_slack = wiring.SlackChat

    def track_jira(resolved, **kwargs):
        order.append("jira")
        return real_jira(resolved, **kwargs)

    def track_sheets(resolved, **kwargs):
        order.append("sheets")
        return real_sheets(resolved, **kwargs)

    def track_slack(resolved, **kwargs):
        order.append("slack")
        return real_slack(resolved, **kwargs)

    def explode(self, *args, **kwargs):
        raise AssertionError("startup made a request")

    monkeypatch.setattr(wiring, "JiraTracker", track_jira)
    monkeypatch.setattr(wiring, "SheetsStatusLog", track_sheets)
    monkeypatch.setattr(wiring, "SlackChat", track_slack)
    monkeypatch.setattr("httpx.Client.request", explode)

    app = build_app(settings)

    assert order == ["jira", "sheets", "slack"]
    assert isinstance(app.approvals, SqliteApprovalStore)
    assert isinstance(build_app(load_settings({})).approvals, InMemoryApprovalStore)
    assert app.chat.destination_id() == "C0123456789"
    assert app.status_log.destination_id() == "sheet-123"
    assert SECRET not in repr(settings)
    assert SECRET not in repr(app)
    app.tracker.close()
    app.status_log.close()
    app.chat.close()


def test_dotenv_secret_stays_out_of_the_error_and_repr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    for name in (
        "STATUS_MODE",
        "JIRA_BASE_URL",
        "JIRA_EMAIL",
        "JIRA_API_TOKEN",
        "JIRA_PROJECT_KEYS",
        "GOOGLE_SERVICE_ACCOUNT_FILE",
        "SHEETS_SPREADSHEET_ID",
        "SLACK_BOT_TOKEN",
        "SLACK_CHANNEL_ID",
    ):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / ".env").write_text(
        f"STATUS_MODE=live\nJIRA_API_TOKEN={SECRET}\nSLACK_BOT_TOKEN=xoxb-{SECRET}\n",
        encoding="utf-8",
    )

    with pytest.raises(ConfigError) as caught:
        load_settings()

    assert "JIRA_BASE_URL" in str(caught.value)
    assert SECRET not in str(caught.value)

    for name in ("STATUS_MODE", "JIRA_API_TOKEN", "SLACK_BOT_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / ".env").write_text(f"STATUS_MODE=demo\nJIRA_API_TOKEN={SECRET}\n", encoding="utf-8")
    settings = load_settings()
    assert settings.mode is Mode.DEMO
    assert settings.jira_api_token == SECRET
    assert SECRET not in repr(settings)


def test_startup_logs_do_not_contain_secrets(tmp_path: Path):
    bad_json = tmp_path / "account.json"
    bad_json.write_text(SECRET, encoding="utf-8")
    records: list[str] = []

    class Grab(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record.getMessage())

    handler = Grab()
    root = logging.getLogger()
    root.addHandler(handler)
    previous = root.level
    root.setLevel(logging.DEBUG)
    try:
        with pytest.raises(ConfigError) as caught:
            load_settings(
                {
                    "STATUS_MODE": "live",
                    "JIRA_API_TOKEN": SECRET,
                    "SLACK_BOT_TOKEN": f"xoxb-{SECRET}",
                    "GOOGLE_SERVICE_ACCOUNT_FILE": str(bad_json),
                }
            )
    finally:
        root.setLevel(previous)
        root.removeHandler(handler)

    blob = str(caught.value) + "\n" + "\n".join(records)
    assert SECRET not in blob


def test_tool_results_do_not_contain_secrets():
    from zoneinfo import ZoneInfo

    from project_status.config import Settings

    app = build_app(
        Settings(
            mode=Mode.DEMO,
            timezone=ZoneInfo("UTC"),
            approval_ttl_seconds=1800,
            project_keys=(),
            jira_base_url=f"https://{SECRET}.example",
            jira_email=f"{SECRET}@example.com",
            jira_api_token=SECRET,
            google_service_account_file=f"/tmp/{SECRET}.json",
            sheets_spreadsheet_id="sheet-123",
            slack_bot_token=f"xoxb-{SECRET}",
            slack_channel_id="C0123456789",
        )
    )
    server = create_server(app)

    async def calls():
        async with Client(server) as client:
            listed = await client.call_tool("list_projects", {})
            missing = await client.call_tool("get_project_status", {"project_key": "NOPE"})
            return listed, missing

    listed, missing = asyncio.run(calls())
    blob = str(listed) + text_of(missing) + repr(app)
    assert SECRET not in blob


def text_of(result) -> str:
    return result.content[0].text


def test_env_example_lists_every_variable_once():
    text = Path(".env.example").read_text(encoding="utf-8")
    names = (
        "STATUS_MODE",
        "STATUS_TRACKER",
        "STATUS_TIMEZONE",
        "STATUS_APPROVAL_TTL_SECONDS",
        "STATUS_DB_PATH",
        "JIRA_BASE_URL",
        "JIRA_EMAIL",
        "JIRA_API_TOKEN",
        "JIRA_PROJECT_KEYS",
        "JIRA_BLOCKED_STATUSES",
        "GITHUB_REPOS",
        "GITHUB_TOKEN",
        "GITHUB_BLOCKED_LABELS",
        "GITHUB_IN_PROGRESS_LABELS",
        "GOOGLE_SERVICE_ACCOUNT_FILE",
        "SHEETS_SPREADSHEET_ID",
        "SHEETS_TAB_NAME",
        "SLACK_BOT_TOKEN",
        "SLACK_CHANNEL_ID",
    )
    lines = text.splitlines()
    assignments = [line for line in lines if line and not line.startswith("#")]
    assert [line.split("=", 1)[0] for line in assignments] == list(names)
    for index, line in enumerate(lines):
        if line.startswith("#") or not line:
            continue
        assert lines[index - 1].startswith("#")
    ignored = Path(".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".env" in ignored
    assert "data/" in ignored
    assert SECRET not in text
