"""Settings loading. A passed mapping is the only source, and secrets stay out of text."""

import pytest

from project_status.config import Mode, load_settings
from project_status.errors import ConfigError

SECRET = "super-secret-token-value"


def test_default_mode_is_demo_and_ignores_the_process_environment(monkeypatch):
    monkeypatch.setenv("STATUS_MODE", "live")
    monkeypatch.setenv("JIRA_API_TOKEN", SECRET)

    settings = load_settings({})

    assert settings.mode is Mode.DEMO
    assert settings.approval_ttl_seconds == 1800
    assert settings.timezone.key == "UTC"
    assert settings.jira_api_token is None
    assert SECRET not in repr(settings)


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


def test_unknown_timezone_and_duplicate_project_keys_are_config_errors():
    with pytest.raises(ConfigError, match="STATUS_TIMEZONE"):
        load_settings({"STATUS_TIMEZONE": "Not/AZone"})

    with pytest.raises(ConfigError, match="JIRA_PROJECT_KEYS"):
        load_settings({"JIRA_PROJECT_KEYS": "PORTAL, PORTAL"})


def test_bad_mode_does_not_echo_the_value():
    with pytest.raises(ConfigError, match="STATUS_MODE must be demo or live") as caught:
        load_settings({"STATUS_MODE": SECRET})

    assert SECRET not in str(caught.value)
