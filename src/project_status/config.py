"""Load settings. This module is the only reader of the environment.

`repr` of a `Settings` object says whether a secret is set. It does not
print the secret. Live-mode errors name variables and the problem. They
do not include the value.
"""

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

from project_status.errors import ConfigError
from project_status.keys import is_github_repo, is_project_key


class Mode(StrEnum):
    DEMO = "demo"
    LIVE = "live"


class TrackerKind(StrEnum):
    """Which tracker live mode reads. Demo mode always uses the sample one."""

    JIRA = "jira"
    GITHUB = "github"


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
    blocked_statuses: tuple[str, ...] = ("Blocked",)
    sheets_tab_name: str = "Status Log"
    db_path: str = "./data/approvals.sqlite3"
    tracker: TrackerKind = TrackerKind.JIRA
    github_repos: tuple[str, ...] = ()
    github_token: str | None = None
    github_blocked_labels: tuple[str, ...] = ("blocked",)
    github_in_progress_labels: tuple[str, ...] = ("in-progress", "in progress")

    def __repr__(self) -> str:
        return (
            "Settings("
            f"mode={self.mode.value!r}, "
            f"timezone={self.timezone.key!r}, "
            f"approval_ttl_seconds={self.approval_ttl_seconds}, "
            f"project_keys={self.project_keys!r}, "
            f"jira_base_url={_presence(self.jira_base_url)}, "
            f"jira_email={_presence(self.jira_email)}, "
            f"jira_api_token={_presence(self.jira_api_token)}, "
            f"google_service_account_file={_presence(self.google_service_account_file)}, "
            f"sheets_spreadsheet_id={self.sheets_spreadsheet_id!r}, "
            f"slack_bot_token={_presence(self.slack_bot_token)}, "
            f"slack_channel_id={self.slack_channel_id!r}, "
            f"blocked_statuses={self.blocked_statuses!r}, "
            f"sheets_tab_name={self.sheets_tab_name!r}, "
            f"db_path={self.db_path!r}, "
            f"tracker={self.tracker.value!r}, "
            f"github_repos={self.github_repos!r}, "
            f"github_token={_presence(self.github_token)}, "
            f"github_blocked_labels={self.github_blocked_labels!r}, "
            f"github_in_progress_labels={self.github_in_progress_labels!r})"
        )


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Read settings.

    Pass `environ` in tests. That path does not read the process environment
    and does not load a `.env` file. The no-argument path loads `.env` from
    the working directory, then lets real environment variables win.
    """
    if environ is None:
        env_file = Path.cwd() / ".env"
        if env_file.is_file():
            load_dotenv(env_file, override=False)
        source: Mapping[str, str] = os.environ
    else:
        source = environ

    mode = _mode(source)
    settings = Settings(
        mode=mode,
        timezone=_timezone(source),
        approval_ttl_seconds=_ttl(source),
        project_keys=_names(source, "JIRA_PROJECT_KEYS"),
        jira_base_url=_clean(source, "JIRA_BASE_URL"),
        jira_email=_clean(source, "JIRA_EMAIL"),
        jira_api_token=_clean(source, "JIRA_API_TOKEN"),
        google_service_account_file=_clean(source, "GOOGLE_SERVICE_ACCOUNT_FILE"),
        sheets_spreadsheet_id=_clean(source, "SHEETS_SPREADSHEET_ID"),
        slack_bot_token=_clean(source, "SLACK_BOT_TOKEN"),
        slack_channel_id=_clean(source, "SLACK_CHANNEL_ID"),
        blocked_statuses=_names(source, "JIRA_BLOCKED_STATUSES", ("Blocked",)),
        sheets_tab_name=_tab_name(source),
        db_path=_db_path(source),
        tracker=_tracker(source),
        github_repos=_names(source, "GITHUB_REPOS"),
        github_token=_clean(source, "GITHUB_TOKEN"),
        github_blocked_labels=_names(source, "GITHUB_BLOCKED_LABELS", ("blocked",)),
        github_in_progress_labels=_names(
            source, "GITHUB_IN_PROGRESS_LABELS", ("in-progress", "in progress")
        ),
    )
    if settings.mode is Mode.LIVE:
        require_live_settings(settings)
    return settings


def require_live_settings(settings: Settings) -> None:
    """Collect every live-mode problem, then raise one error if there are any.

    Demo mode does not call this. A bad token in demo mode is ignored.
    """
    problems = _live_problems(settings)
    if not problems:
        return
    raise ConfigError("Live mode cannot start. " + " ".join(problems))


def _live_problems(settings: Settings) -> list[str]:
    problems: list[str] = []
    if settings.tracker is TrackerKind.GITHUB:
        _check_github_repos(problems, settings.github_repos)
        _check_github_token(problems, settings.github_token)
    else:
        _check_https_url(problems, "JIRA_BASE_URL", settings.jira_base_url)
        _check_email(problems, "JIRA_EMAIL", settings.jira_email)
        _check_present(problems, "JIRA_API_TOKEN", settings.jira_api_token)
        _check_project_keys(problems, settings.project_keys)
    _check_service_account(problems, settings.google_service_account_file)
    _check_present(problems, "SHEETS_SPREADSHEET_ID", settings.sheets_spreadsheet_id)
    _check_slack_token(problems, settings.slack_bot_token)
    _check_present(problems, "SLACK_CHANNEL_ID", settings.slack_channel_id)
    return problems


def _check_present(problems: list[str], name: str, value: str | None) -> None:
    if not value:
        problems.append(f"{name} is missing.")


def _check_https_url(problems: list[str], name: str, value: str | None) -> None:
    if not value:
        problems.append(f"{name} is missing.")
        return
    parsed = urlparse(value)
    path = parsed.path.rstrip("/")
    if (
        parsed.scheme == "https"
        and parsed.hostname
        and not parsed.username
        and not parsed.password
        and not parsed.query
        and not parsed.fragment
        and not path
    ):
        return
    problems.append(
        f"{name} must be an https URL with no user, password, path, query, or fragment."
    )


def _check_email(problems: list[str], name: str, value: str | None) -> None:
    if not value:
        problems.append(f"{name} is missing.")
        return
    at = value.find("@")
    if at <= 0 or at == len(value) - 1 or "." not in value[at + 1 :]:
        problems.append(f"{name} must look like an email address.")


def _check_project_keys(problems: list[str], keys: tuple[str, ...]) -> None:
    if not keys:
        problems.append("JIRA_PROJECT_KEYS is missing.")
        return
    if len(keys) != len(set(keys)):
        problems.append("JIRA_PROJECT_KEYS lists a project more than once.")
    if any(not is_project_key(key) for key in keys):
        problems.append("JIRA_PROJECT_KEYS has a key that is not an uppercase project key.")


def _check_github_repos(problems: list[str], repos: tuple[str, ...]) -> None:
    if not repos:
        problems.append("GITHUB_REPOS is missing.")
        return
    # GitHub ignores case in both names.
    if len(repos) != len({repo.casefold() for repo in repos}):
        problems.append("GITHUB_REPOS lists a repository more than once.")
    if any(not is_github_repo(repo) for repo in repos):
        problems.append("GITHUB_REPOS has an entry that is not owner/repo.")


def _check_github_token(problems: list[str], value: str | None) -> None:
    """Optional. httpx would put a character it cannot send, with the token, in its error."""
    if value and not all("!" <= char <= "~" for char in value):
        problems.append("GITHUB_TOKEN has a space or a character that cannot be sent.")


def _check_slack_token(problems: list[str], value: str | None) -> None:
    if not value:
        problems.append("SLACK_BOT_TOKEN is missing.")
        return
    if not value.startswith("xoxb-") or value == "xoxb-":
        problems.append("SLACK_BOT_TOKEN must start with xoxb-.")


def _check_service_account(problems: list[str], path: str | None) -> None:
    if not path:
        problems.append("GOOGLE_SERVICE_ACCOUNT_FILE is missing.")
        return
    file = Path(path)
    if not file.is_file():
        problems.append("GOOGLE_SERVICE_ACCOUNT_FILE does not exist.")
        return
    try:
        parsed = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        problems.append("GOOGLE_SERVICE_ACCOUNT_FILE is not readable JSON.")
        return
    if not isinstance(parsed, dict):
        problems.append("GOOGLE_SERVICE_ACCOUNT_FILE must contain a JSON object.")


def _mode(source: Mapping[str, str]) -> Mode:
    raw = (_clean(source, "STATUS_MODE") or "demo").lower()
    try:
        return Mode(raw)
    except ValueError:
        raise ConfigError("STATUS_MODE must be demo or live.") from None


def _tracker(source: Mapping[str, str]) -> TrackerKind:
    raw = (_clean(source, "STATUS_TRACKER") or "jira").lower()
    try:
        return TrackerKind(raw)
    except ValueError:
        raise ConfigError("STATUS_TRACKER must be jira or github.") from None


def _timezone(source: Mapping[str, str]) -> ZoneInfo:
    name = _clean(source, "STATUS_TIMEZONE") or "UTC"
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        raise ConfigError("STATUS_TIMEZONE is not a recognized timezone.") from None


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


def _tab_name(source: Mapping[str, str]) -> str:
    return _clean(source, "SHEETS_TAB_NAME") or "Status Log"


def _db_path(source: Mapping[str, str]) -> str:
    return _clean(source, "STATUS_DB_PATH") or "./data/approvals.sqlite3"


def _names(
    source: Mapping[str, str], name: str, default: tuple[str, ...] = ()
) -> tuple[str, ...]:
    """A comma-separated list. No names means the default."""
    raw = _clean(source, name) or ""
    return tuple(part.strip() for part in raw.split(",") if part.strip()) or default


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
