"""Jira Cloud tracker.

Search uses the enhanced JQL endpoint, not the removed `/rest/api/3/search`:

    POST /rest/api/3/search/jql

Pagination is `nextPageToken`: the first request omits it, and each later
request sends the token from the previous page with the same JQL string.
The last page has no token. See Atlassian's "Search for issues using JQL
enhanced search" (REST v3).

Auth is HTTP basic: the account email and the API token. Every request
has a timeout. This module does not log the token or response bodies.
"""

import logging
import time
from datetime import date, datetime, timedelta
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx

from project_status.config import Settings
from project_status.domain.models import Period, Project, WorkItem, WorkState
from project_status.domain.snapshot import local_date
from project_status.errors import ConfigError, ProjectNotFound, UpstreamError
from project_status.keys import is_project_key, unknown_project_message

logger = logging.getLogger(__name__)

# Stable field keys. The Flagged field is a custom field whose id differs
# by site, so it is resolved once from GET /rest/api/3/field and then added.
_BASE_FIELDS = (
    "summary",
    "status",
    "assignee",
    "duedate",
    "resolutiondate",
    "updated",
)

_CATEGORY_TO_STATE = {
    "new": WorkState.TODO,
    "indeterminate": WorkState.IN_PROGRESS,
    "done": WorkState.DONE,
}

_HTTP_HINTS = {
    401: "Check JIRA_EMAIL and JIRA_API_TOKEN.",
    403: "Check JIRA_EMAIL and JIRA_API_TOKEN.",
    404: "Check JIRA_BASE_URL and the project key.",
}

_TIMEOUT_SECONDS = 20.0
_MAX_PAGES = 20
_MAX_WAIT_SECONDS = 5.0


class JiraTracker:
    """Tracker port backed by Jira Cloud."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.Client | None = None,
        sleep=time.sleep,
    ) -> None:
        base = settings.jira_base_url
        email = settings.jira_email
        token = settings.jira_api_token
        if not base or not email or not token:
            raise ConfigError(
                "Live mode cannot start. "
                "JIRA_BASE_URL, JIRA_EMAIL, and JIRA_API_TOKEN are missing."
            )
        # Scheme and host only. Userinfo, a path, or a query must not be requested or linked.
        self._base = _origin(base)
        self._zone = settings.timezone
        self._project_keys = settings.project_keys
        self._blocked = {name.casefold() for name in settings.blocked_statuses}
        self._timeout = httpx.Timeout(_TIMEOUT_SECONDS)
        self._sleep = sleep
        self._auth = httpx.BasicAuth(email, token)
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=self._timeout)
        self._flag_ready = False
        self._flag_id: str | None = None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def list_projects(self) -> list[Project]:
        """The allowlisted projects, in the order from settings."""
        projects: list[Project] = []
        for key in self._project_keys:
            payload = self._get_json(f"/rest/api/3/project/{_path_key(key)}")
            if not isinstance(payload, dict):
                raise UpstreamError("Jira", 200)
            name = payload.get("name")
            projects.append(
                Project(
                    key=key,
                    name=name.strip() if isinstance(name, str) and name.strip() else key,
                    url=f"{self._base}/browse/{key}",
                )
            )
        return projects

    def list_work_items(
        self, project_key: str, period: Period, as_of: datetime
    ) -> list[WorkItem]:
        """Open items, plus items resolved during `period`.

        `as_of` is accepted so this matches the tracker port. Jira dates
        come from the issue, not from `as_of`.
        """
        if project_key not in self._project_keys:
            raise ProjectNotFound(unknown_project_message(project_key))
        flagged_id = self._flagged_field_id()
        items: list[WorkItem] = []
        for issue in self._search(_jql(project_key, period), flagged_id):
            item = _work_item(
                issue,
                project_key=project_key,
                base=self._base,
                zone=self._zone,
                blocked=self._blocked,
                as_of=as_of,
                flagged_id=flagged_id,
            )
            if item.state is WorkState.DONE and not period.contains(
                local_date(item.updated_at, self._zone)
            ):
                continue
            items.append(item)
        return items

    def _flagged_field_id(self) -> str | None:
        """The custom-field id whose name is Flagged, looked up once."""
        if self._flag_ready:
            return self._flag_id
        payload = self._json(self._send("GET", "/rest/api/3/field"))
        self._flag_id = _find_flagged_field(payload)
        self._flag_ready = True
        if self._flag_id is None:
            logger.info(
                "Jira has no field named Flagged. Status-name blocking still applies."
            )
        return self._flag_id

    def _search(self, jql: str, flagged_id: str | None) -> list[dict]:
        fields = list(_BASE_FIELDS)
        if flagged_id:
            fields.append(flagged_id)
        issues: list[dict] = []
        seen_keys: set[str] = set()
        token: str | None = None
        seen_tokens: set[str] = set()
        for _page in range(_MAX_PAGES):
            body: dict = {
                "jql": jql,
                "maxResults": 50,
                "fields": fields,
                # Ids, not keys. System fields use the same string for both.
                # Flagged is a site-specific id such as customfield_10021.
                "fieldsByKeys": False,
            }
            if token:
                body["nextPageToken"] = token
            payload = self._post_json("/rest/api/3/search/jql", body)
            if not isinstance(payload, dict):
                raise ValueError("Jira search stopped before the last page.")
            batch = payload.get("issues")
            if isinstance(batch, list):
                for issue in batch:
                    if not isinstance(issue, dict):
                        continue
                    key = issue.get("key")
                    if isinstance(key, str):
                        if key in seen_keys:
                            continue
                        seen_keys.add(key)
                    issues.append(issue)
            if payload.get("isLast") is True:
                return issues
            nxt = payload.get("nextPageToken")
            if not isinstance(nxt, str) or not nxt or nxt in seen_tokens:
                raise ValueError("Jira search stopped before the last page.")
            seen_tokens.add(nxt)
            token = nxt
        raise ValueError("Jira search did not finish within 20 pages.")

    def _get_json(self, path: str) -> dict:
        return self._json(self._send("GET", path))

    def _post_json(self, path: str, body: dict) -> dict:
        payload = self._json(self._send("POST", path, json_body=body))
        if not isinstance(payload, dict):
            raise UpstreamError("Jira", 200)
        return payload

    def _send(self, method: str, path: str, *, json_body: dict | None = None) -> httpx.Response:
        response = self._once(method, path, json_body)
        if response.status_code != 429:
            self._raise_for_status(response)
            return response
        self._sleep(_retry_after_seconds(response))
        retried = self._once(method, path, json_body)
        self._raise_for_status(retried)
        return retried

    def _once(self, method: str, path: str, json_body: dict | None) -> httpx.Response:
        try:
            return self._client.request(
                method,
                f"{self._base}{path}",
                json=json_body,
                auth=self._auth,
                timeout=self._timeout,
                headers={"Accept": "application/json"},
            )
        except httpx.TimeoutException:
            raise UpstreamError("Jira", 408) from None
        except httpx.HTTPError:
            raise UpstreamError("Jira", 503) from None

    def _json(self, response: httpx.Response) -> object:
        try:
            return response.json()
        except ValueError:
            raise UpstreamError("Jira", response.status_code) from None

    def _raise_for_status(self, response: httpx.Response) -> None:
        code = response.status_code
        if code < 400:
            return
        raise UpstreamError("Jira", code, hint=_HTTP_HINTS.get(code)) from None


def _origin(base: str) -> str:
    """https://host[:port]. Nothing else from the configured URL is kept."""
    parsed = urlparse(base.strip())
    host = parsed.hostname
    if parsed.scheme != "https" or not host:
        raise ConfigError("Live mode cannot start. JIRA_BASE_URL must be an https URL.")
    if ":" in host:
        host = f"[{host}]"
    if parsed.port:
        return f"https://{host}:{parsed.port}"
    return f"https://{host}"


def _jql(project_key: str, period: Period) -> str:
    # Jira reads a date with no zone in the API user's zone, which can differ
    # from STATUS_TIMEZONE. Ask for one extra day on each side. The local
    # date filter below is what decides "done this week".
    start = (period.start - timedelta(days=1)).isoformat()
    end = (period.end + timedelta(days=1)).isoformat()
    # Build this string once per search and send it unchanged on every page.
    # The page token is tied to the exact JQL text.
    return (
        f'project = "{_path_key(project_key)}" AND ('
        f"statusCategory != Done OR "
        f'(resolutiondate >= "{start}" AND resolutiondate <= "{end}")'
        f") ORDER BY key ASC"
    )


def _path_key(project_key: str) -> str:
    if not is_project_key(project_key):
        raise ProjectNotFound(unknown_project_message(project_key))
    return project_key


def _retry_after_seconds(response: httpx.Response) -> float:
    raw = response.headers.get("Retry-After", "")
    try:
        seconds = float(raw)
    except ValueError:
        return 1.0
    if seconds < 0:
        return 0.0
    if seconds > _MAX_WAIT_SECONDS:
        return _MAX_WAIT_SECONDS
    return seconds


def _find_flagged_field(payload: object) -> str | None:
    if not isinstance(payload, list):
        return None
    for field in payload:
        if not isinstance(field, dict):
            continue
        name = field.get("name")
        field_id = field.get("id")
        if (
            isinstance(name, str)
            and name.casefold() == "flagged"
            and isinstance(field_id, str)
            and field_id
        ):
            return field_id
    return None


def _work_item(
    issue: dict,
    *,
    project_key: str,
    base: str,
    zone: ZoneInfo,
    blocked: set[str],
    as_of: datetime,
    flagged_id: str | None,
) -> WorkItem:
    fields = issue.get("fields") if isinstance(issue.get("fields"), dict) else {}
    key = issue.get("key")
    if not isinstance(key, str) or not key:
        raise ValueError("No status mapping for a Jira issue that has no key.")
    state, reason = _state(fields, key, blocked, flagged_id)
    resolved = _parse_moment(fields.get("resolutiondate"), zone)
    updated = _parse_moment(fields.get("updated"), zone)
    if state is WorkState.DONE and resolved is not None:
        moment = resolved
    else:
        moment = updated or as_of
    summary = fields.get("summary")
    title = summary.strip() if isinstance(summary, str) and summary.strip() else "(no title)"
    assignee = _assignee(fields.get("assignee"))
    return WorkItem(
        id=str(issue.get("id") or key),
        key=key,
        project_key=project_key,
        title=title,
        state=state,
        assignee=assignee,
        updated_at=moment,
        due_on=_parse_date(fields.get("duedate")),
        blocked_reason=reason,
        url=f"{base}/browse/{key}",
    )


def _state(
    fields: dict, key: str, blocked: set[str], flagged_id: str | None
) -> tuple[WorkState, str | None]:
    status = fields.get("status") if isinstance(fields.get("status"), dict) else {}
    name = status.get("name") if isinstance(status.get("name"), str) else ""
    category_raw = status.get("statusCategory")
    category = ""
    if isinstance(category_raw, dict) and isinstance(category_raw.get("key"), str):
        category = category_raw["key"].casefold()
    raw_flag = fields.get(flagged_id) if flagged_id else None
    flagged, flag_reason = _flag(raw_flag)
    # A resolved issue is done, even when it is also flagged.
    if category == "done":
        return WorkState.DONE, None
    if name.casefold() in blocked or flagged:
        return WorkState.BLOCKED, flag_reason
    mapped = _CATEGORY_TO_STATE.get(category)
    if mapped is None:
        label = name or category or "unknown"
        raise ValueError(f"No status mapping for {label!r} on {key}.")
    return mapped, None


def _flag(raw: object) -> tuple[bool, str | None]:
    if raw is None or raw == [] or raw == "":
        return False, None
    return True, _flag_reason(raw)


def _flag_reason(raw: object) -> str | None:
    """The Flagged option's value, unless that value is the literal Impediment."""
    if isinstance(raw, list):
        for item in raw:
            reason = _flag_reason(item)
            if reason:
                return reason
        return None
    if isinstance(raw, dict):
        raw = raw.get("value")
    if isinstance(raw, str):
        text = " ".join(raw.split())
        if text and text != "Impediment":
            return text
    return None


def _assignee(raw: object) -> str | None:
    if not isinstance(raw, dict):
        return None
    name = raw.get("displayName")
    if isinstance(name, str) and name.strip():
        return name.strip()
    return None


def _parse_date(value: object) -> date | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _parse_moment(value: object, zone: ZoneInfo) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    if len(text) >= 5 and text[-5] in "+-" and ":" not in text[-5:]:
        text = f"{text[:-2]}:{text[-2:]}"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=zone)
    return moment
