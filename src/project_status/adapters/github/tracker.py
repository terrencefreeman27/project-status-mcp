"""GitHub Issues tracker.

A project is one `owner/repo`. Its issues come from the REST API:

    GET /repos/{owner}/{repo}/issues

That endpoint also returns pull requests, which are dropped. Pages follow
the `Link` header's `next` URL, and only on the API host, because the token
goes with each request.

Public repositories need no token. This module does not log the token or
response bodies.
"""

import time
from datetime import date, datetime, timezone
from datetime import time as clock_time

import httpx

from project_status.config import Settings
from project_status.domain.models import Period, Project, WorkItem, WorkState
from project_status.domain.snapshot import local_date
from project_status.errors import ConfigError, ProjectNotFound, UpstreamError
from project_status.keys import unknown_project_message

_API = "https://api.github.com"
_WEB = "https://github.com"

_HTTP_HINTS = {
    301: "The repository moved. Check GITHUB_REPOS.",
    401: "Check GITHUB_TOKEN.",
    403: "Check GITHUB_TOKEN, or wait for the rate limit to reset.",
    404: "Check GITHUB_REPOS. A private repository needs GITHUB_TOKEN.",
    429: "Wait for the rate limit to reset. GITHUB_TOKEN raises the limit.",
}

_TIMEOUT_SECONDS = 20.0
_PER_PAGE = 100
_MAX_PAGES = 20
_MAX_WAIT_SECONDS = 5.0


class GitHubTracker:
    """Tracker port backed by GitHub Issues."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.Client | None = None,
        sleep=time.sleep,
    ) -> None:
        if not settings.github_repos:
            raise ConfigError("Live mode cannot start. GITHUB_REPOS is missing.")
        self._repos = settings.github_repos
        self._zone = settings.timezone
        self._blocked = {name.casefold() for name in settings.github_blocked_labels}
        self._in_progress = {name.casefold() for name in settings.github_in_progress_labels}
        self._headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if settings.github_token:
            self._headers["Authorization"] = f"Bearer {settings.github_token}"
        self._timeout = httpx.Timeout(_TIMEOUT_SECONDS)
        self._sleep = sleep
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=self._timeout)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def list_projects(self) -> list[Project]:
        """The allowlisted repositories, in the order from settings.

        Makes no request. Without a token GitHub allows 60 an hour, and every
        status read lists the projects first.
        """
        return [
            Project(key=repo, name=repo.split("/", 1)[1], url=f"{_WEB}/{repo}")
            for repo in self._repos
        ]

    def list_work_items(
        self, project_key: str, period: Period, as_of: datetime
    ) -> list[WorkItem]:
        """Open issues, plus issues closed during `period`."""
        if project_key not in self._repos:
            raise ProjectNotFound(unknown_project_message(project_key))
        # `since` filters on the last update, which is never before the close.
        since = datetime.combine(period.start, clock_time.min, tzinfo=self._zone)
        stamp = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        issues = self._issues(project_key, {"state": "open"})
        issues += self._issues(project_key, {"state": "closed", "since": stamp})
        items: dict[str, WorkItem] = {}
        for issue in issues:
            if "pull_request" in issue:
                continue
            item = self._work_item(issue, project_key, as_of)
            if item.state is WorkState.DONE and not period.contains(
                local_date(item.updated_at, self._zone)
            ):
                continue
            # An issue closed between the two searches is in both. The later answer wins.
            items[item.key] = item
        return list(items.values())

    def _issues(self, repo: str, query: dict[str, str]) -> list[dict]:
        url = httpx.URL(
            f"{_API}/repos/{repo}/issues",
            params={**query, "sort": "created", "direction": "asc", "per_page": _PER_PAGE},
        )
        issues: list[dict] = []
        for _page in range(_MAX_PAGES):
            response = self._get(url)
            issues.extend(_issue_list(response))
            following = response.links.get("next", {}).get("url")
            if following is None:
                return issues
            url = _api_url(following)
        raise ValueError(f"GitHub issues did not finish within {_MAX_PAGES} pages.")

    def _get(self, url: httpx.URL) -> httpx.Response:
        response = self._once(url)
        if response.status_code == 429:
            self._sleep(_retry_after_seconds(response))
            response = self._once(url)
        code = response.status_code
        if code != 200:
            raise UpstreamError("GitHub", code, hint=_HTTP_HINTS.get(code))
        return response

    def _once(self, url: httpx.URL) -> httpx.Response:
        try:
            return self._client.get(
                url, headers=self._headers, timeout=self._timeout, follow_redirects=False
            )
        except httpx.TimeoutException:
            raise UpstreamError("GitHub", 408) from None
        except httpx.HTTPError:
            raise UpstreamError("GitHub", 503) from None

    def _work_item(self, issue: dict, repo: str, as_of: datetime) -> WorkItem:
        number = issue.get("number")
        if not isinstance(number, int):
            raise ValueError("GitHub returned an issue that has no number.")
        key = f"{repo}#{number}"
        state = self._state(issue, key)
        if state is WorkState.DONE:
            moment = _parse_moment(issue.get("closed_at"))
            if moment is None:
                raise ValueError(f"GitHub did not say when {key} was closed.")
        else:
            moment = _parse_moment(issue.get("updated_at")) or as_of
        return WorkItem(
            id=str(issue.get("id") or key),
            key=key,
            project_key=repo,
            title=_text(issue.get("title")) or "(no title)",
            state=state,
            assignee=_text(_field(issue.get("assignee"), "login")),
            updated_at=moment,
            due_on=_parse_date(_field(issue.get("milestone"), "due_on")),
            url=f"{_WEB}/{repo}/issues/{number}",
        )

    def _state(self, issue: dict, key: str) -> WorkState:
        """A closed issue is done whatever its labels say. Blocked beats in progress."""
        raw = issue.get("state")
        if raw == "closed":
            return WorkState.DONE
        if raw != "open":
            raise ValueError(f"No status mapping for {key}.")
        labels = _label_names(issue.get("labels"))
        if labels & self._blocked:
            return WorkState.BLOCKED
        if labels & self._in_progress:
            return WorkState.IN_PROGRESS
        return WorkState.TODO


def _issue_list(response: httpx.Response) -> list[dict]:
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if not isinstance(payload, list) or not all(isinstance(item, dict) for item in payload):
        raise UpstreamError("GitHub", 200, hint="The answer was not a list of issues.")
    return payload


def _api_url(value: str) -> httpx.URL:
    """The next page, only on the API host. The token must not go anywhere else."""
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL:
        url = None
    if url is None or f"{url.scheme}://{url.netloc.decode('ascii')}" != _API:
        raise ValueError("GitHub sent a next page that is not on api.github.com.")
    return url


def _retry_after_seconds(response: httpx.Response) -> float:
    try:
        seconds = float(response.headers.get("Retry-After", ""))
    except ValueError:
        return 1.0
    return min(max(seconds, 0.0), _MAX_WAIT_SECONDS)


def _label_names(raw: object) -> set[str]:
    """Label names, casefolded. GitHub documents each label as an object or a string."""
    if not isinstance(raw, list):
        return set()
    names = (label if isinstance(label, str) else _field(label, "name") for label in raw)
    return {name.strip().casefold() for name in names if isinstance(name, str)}


def _field(raw: object, name: str) -> object:
    return raw.get(name) if isinstance(raw, dict) else None


def _text(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    return raw.strip() or None


def _parse_date(value: object) -> date | None:
    """The civil date of a milestone.

    GitHub stores the chosen day as a morning UTC instant. Converting it to
    the local zone could move it to the day before.
    """
    moment = _parse_moment(value)
    return moment.astimezone(timezone.utc).date() if moment else None


def _parse_moment(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc)
