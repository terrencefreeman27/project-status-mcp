"""Load settings. This module is the only reader of the environment.

`repr` of a `Settings` object says whether a secret is set. It does not
print the secret.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

from project_status.errors import ConfigError


class Mode(StrEnum):
    DEMO = "demo"
    LIVE = "live"


_LIVE_VARIABLES: tuple[str, ...] = (
    "JIRA_BASE_URL",
    "JIRA_EMAIL",
    "JIRA_API_TOKEN",
    "JIRA_PROJECT_KEYS",
    "GOOGLE_SERVICE_ACCOUNT_FILE",
    "SHEETS_SPREADSHEET_ID",
    "SLACK_BOT_TOKEN",
    "SLACK_CHANNEL_ID",
)


@dataclass(frozen=True)
class Settings:
    mode: Mode
    timezone: ZoneInfo
    approval_ttl_seconds: int
    project_keys: tuple[str, ...]
    jira_base_url: str | None
    jira_email: str | None
    jira_api_token: str | None
    google_service_account_file: str | None
    sheets_spreadsheet_id: str | None
    slack_bot_token: str | None
    slack_channel_id: str | None

    def __repr__(self) -> str:
        return (
            "Settings("
            f"mode={self.mode.value!r}, "
            f"timezone={self.timezone.key!r}, "
            f"approval_ttl_seconds={self.approval_ttl_seconds}, "
            f"project_keys={self.project_keys!r}, "
            f"jira_base_url={self.jira_base_url!r}, "
            f"jira_email={_presence(self.jira_email)}, "
            f"jira_api_token={_presence(self.jira_api_token)}, "
            f"google_service_account_file={_presence(self.google_service_account_file)}, "
            f"sheets_spreadsheet_id={self.sheets_spreadsheet_id!r}, "
            f"slack_bot_token={_presence(self.slack_bot_token)}, "
            f"slack_channel_id={self.slack_channel_id!r})"
        )


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Read settings.

    Pass `environ` in tests. That path does not read the process environment
    and does not load a `.env` file. The no-argument path loads `.env` from
    the working directory, then lets real environment variables win.
    """
    if environ is None:
        load_dotenv(override=False)
        source: Mapping[str, str] = os.environ
    else:
        source = environ

    mode = _mode(source)
    settings = Settings(
        mode=mode,
        timezone=_timezone(source),
        approval_ttl_seconds=_ttl(source),
        project_keys=_project_keys(source),
        jira_base_url=_clean(source, "JIRA_BASE_URL"),
        jira_email=_clean(source, "JIRA_EMAIL"),
        jira_api_token=_clean(source, "JIRA_API_TOKEN"),
        google_service_account_file=_clean(source, "GOOGLE_SERVICE_ACCOUNT_FILE"),
        sheets_spreadsheet_id=_clean(source, "SHEETS_SPREADSHEET_ID"),
        slack_bot_token=_clean(source, "SLACK_BOT_TOKEN"),
        slack_channel_id=_clean(source, "SLACK_CHANNEL_ID"),
    )
    if settings.mode is Mode.LIVE:
        _require_live(settings)
    return settings


def _require_live(settings: Settings) -> None:
    missing = [name for name in _LIVE_VARIABLES if _live_value(settings, name) is None]
    if not missing:
        return
    names = ", ".join(missing)
    raise ConfigError(f"Live mode is missing {names}.")


def _live_value(settings: Settings, name: str) -> str | tuple[str, ...] | None:
    if name == "JIRA_PROJECT_KEYS":
        return settings.project_keys or None
    field = {
        "JIRA_BASE_URL": settings.jira_base_url,
        "JIRA_EMAIL": settings.jira_email,
        "JIRA_API_TOKEN": settings.jira_api_token,
        "GOOGLE_SERVICE_ACCOUNT_FILE": settings.google_service_account_file,
        "SHEETS_SPREADSHEET_ID": settings.sheets_spreadsheet_id,
        "SLACK_BOT_TOKEN": settings.slack_bot_token,
        "SLACK_CHANNEL_ID": settings.slack_channel_id,
    }[name]
    return field


def _mode(source: Mapping[str, str]) -> Mode:
    raw = (_clean(source, "STATUS_MODE") or "demo").lower()
    try:
        return Mode(raw)
    except ValueError:
        raise ConfigError("STATUS_MODE must be demo or live.") from None


def _timezone(source: Mapping[str, str]) -> ZoneInfo:
    name = _clean(source, "STATUS_TIMEZONE") or "UTC"
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        raise ConfigError(f"STATUS_TIMEZONE is not a recognized timezone: {name}.") from None


def _ttl(source: Mapping[str, str]) -> int:
    raw = _clean(source, "STATUS_APPROVAL_TTL_SECONDS") or "1800"
    try:
        ttl = int(raw)
    except ValueError:
        raise ConfigError(
            "STATUS_APPROVAL_TTL_SECONDS must be a whole number of seconds."
        ) from None
    if ttl <= 0:
        raise ConfigError("STATUS_APPROVAL_TTL_SECONDS must be greater than zero.")
    return ttl


def _project_keys(source: Mapping[str, str]) -> tuple[str, ...]:
    raw = _clean(source, "JIRA_PROJECT_KEYS")
    if raw is None:
        return ()
    keys = tuple(part.strip() for part in raw.split(",") if part.strip())
    if len(keys) != len(set(keys)):
        raise ConfigError("JIRA_PROJECT_KEYS lists a project more than once.")
    return keys


def _clean(source: Mapping[str, str], name: str) -> str | None:
    value = source.get(name)
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _presence(value: str | None) -> str:
    if value:
        return "set"
    return "missing"
