"""GitHub tracker against mocked HTTP, plus its settings and wiring. No network."""

from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from project_status.adapters.demo.tracker import DemoTracker
from project_status.adapters.github.tracker import GitHubTracker
from project_status.adapters.jira.tracker import JiraTracker
from project_status.config import Settings, TrackerKind, load_settings
from project_status.domain.models import WorkState
from project_status.domain.snapshot import iso_week_containing
from project_status.errors import ConfigError, ProjectNotFound, UpstreamError
from project_status.services.read import get_project_status
from project_status.wiring import build_app

REPO = "octo/portal"
TOKEN = "github-token-secret"
BODY_SECRET = "response-body-secret"
PERIOD = iso_week_containing(date(2026, 12, 2))  # Nov 30 through Dec 6
AS_OF = datetime(2026, 12, 2, 15, tzinfo=UTC)


def settings(**overrides: str) -> Settings:
    return load_settings({"GITHUB_REPOS": REPO, **overrides})


def tracker(handler, **overrides: str) -> GitHubTracker:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GitHubTracker(settings(**overrides), client=client, sleep=lambda _seconds: None)


def issue(number: int, **fields) -> dict:
    return {
        "id": 1000 + number,
        "number": number,
        "title": f"Issue {number}",
        "state": "open",
        "labels": [],
        "assignee": None,
        "milestone": None,
        "updated_at": "2026-12-01T10:00:00Z",
        "closed_at": None,
        **fields,
    }


def closed(number: int, closed_at: str, **fields) -> dict:
    return issue(
        number, state="closed", closed_at=closed_at, updated_at="2026-12-02T12:00:00Z", **fields
    )


def board(open_issues: list[dict], closed_issues: list[dict] | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        found = open_issues if request.url.params["state"] == "open" else closed_issues or []
        return httpx.Response(200, json=found)

    return handler


def read(handler, **overrides: str):
    return tracker(handler, **overrides).list_work_items(REPO, PERIOD, as_of=AS_OF)


def test_projects_are_the_allowlist_and_need_no_request():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("made a request")

    projects = tracker(handler, GITHUB_REPOS="octo/portal, octo/bill").list_projects()

    assert [(item.key, item.name, item.url) for item in projects] == [
        ("octo/portal", "portal", "https://github.com/octo/portal"),
        ("octo/bill", "bill", "https://github.com/octo/bill"),
    ]


def test_an_unknown_repository_makes_no_request():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("made a request")

    with pytest.raises(ProjectNotFound, match="list_projects") as caught:
        tracker(handler).list_work_items("octo/private", PERIOD, as_of=AS_OF)
    assert "octo/private" not in str(caught.value)


def test_issue_fields_become_a_work_item():
    items = read(
        board(
            [
                issue(
                    7,
                    title="  Fix login ",
                    assignee={"login": "avery"},
                    milestone={"due_on": "2026-12-04T08:00:00Z"},
                ),
                issue(8, title=" ", updated_at=None),
            ]
        )
    )

    first, bare = items
    assert first.id == "1007"
    assert first.key == "octo/portal#7"
    assert first.project_key == REPO
    assert first.title == "Fix login"
    assert first.assignee == "avery"
    assert first.due_on == date(2026, 12, 4)
    assert first.updated_at == datetime(2026, 12, 1, 10, tzinfo=UTC)
    assert first.url == "https://github.com/octo/portal/issues/7"
    assert (bare.title, bare.assignee, bare.due_on) == ("(no title)", None, None)
    assert bare.updated_at == AS_OF


def test_labels_decide_the_open_state_and_blocked_wins():
    items = read(
        board(
            [
                issue(1),
                issue(2, labels=[{"name": "Blocked"}]),
                issue(3, labels=[{"name": "in progress"}]),
                issue(4, labels=["in-progress"]),
                issue(5, labels=[{"name": "in-progress"}, {"name": "blocked"}]),
                issue(6, labels=[{"name": "bug"}, {"name": None}]),
            ],
            [closed(9, "2026-12-01T10:00:00Z", labels=[{"name": "blocked"}])],
        )
    )

    assert [item.state for item in items] == [
        WorkState.TODO,
        WorkState.BLOCKED,
        WorkState.IN_PROGRESS,
        WorkState.IN_PROGRESS,
        WorkState.BLOCKED,
        WorkState.TODO,
        WorkState.DONE,
    ]


def test_label_names_come_from_settings():
    items = read(
        board([issue(1, labels=[{"name": "stuck"}]), issue(2, labels=[{"name": "wip"}])]),
        GITHUB_BLOCKED_LABELS="on hold, Stuck",
        GITHUB_IN_PROGRESS_LABELS="WIP",
    )

    assert [item.state for item in items] == [WorkState.BLOCKED, WorkState.IN_PROGRESS]


def test_pull_requests_are_dropped():
    items = read(
        board(
            [issue(1), issue(2, pull_request={"url": "x"})],
            [closed(3, "2026-12-01T10:00:00Z", pull_request={"url": "x"})],
        )
    )

    assert [item.key for item in items] == ["octo/portal#1"]


def test_only_issues_closed_in_the_local_week_are_kept():
    # New York is five hours behind UTC, so its week is 05:00Z Monday to 05:00Z Monday.
    seen: list[str] = []
    issues = board(
        [],
        [
            closed(1, "2026-11-30T04:59:59Z"),
            closed(2, "2026-11-30T05:00:00Z"),
            closed(3, "2026-12-07T04:59:59Z"),
            closed(4, "2026-12-07T05:00:00Z"),
        ],
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["state"] == "closed":
            seen.append(request.url.params["since"])
        return issues(request)

    items = read(handler, STATUS_TIMEZONE="America/New_York")

    assert [item.key for item in items] == ["octo/portal#2", "octo/portal#3"]
    assert items[0].updated_at == datetime(2026, 11, 30, 5, tzinfo=UTC)
    assert seen == ["2026-11-30T05:00:00Z"]


def test_an_issue_closed_between_the_two_searches_is_counted_once():
    items = read(board([issue(1)], [closed(1, "2026-12-02T14:59:00Z")]))

    assert [(item.key, item.state) for item in items] == [("octo/portal#1", WorkState.DONE)]


def test_every_page_is_read():
    cursors: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.github.com"
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        if request.url.params["state"] == "closed":
            return httpx.Response(200, json=[])
        cursor = request.url.params.get("after")
        cursors.append(cursor)
        if cursor == "two":
            return httpx.Response(200, json=[issue(2)])
        assert request.url.path == "/repos/octo/portal/issues"
        link = '<https://api.github.com/repositories/1/issues?state=open&after=two>; rel="next"'
        return httpx.Response(200, json=[issue(1)], headers={"Link": link})

    items = read(handler, GITHUB_TOKEN=TOKEN)

    assert [item.key for item in items] == ["octo/portal#1", "octo/portal#2"]
    assert cursors == [None, "two"]


@pytest.mark.parametrize(
    "target",
    ["https://evil.example/x", "http://api.github.com/x", "https://api.github.com@evil.example/x"],
)
def test_a_next_page_on_another_host_does_not_get_the_token(target: str):
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(str(request.url.copy_with(query=None)))
        return httpx.Response(200, json=[], headers={"Link": f'<{target}>; rel="next"'})

    with pytest.raises(ValueError, match="not on api.github.com"):
        read(handler, GITHUB_TOKEN=TOKEN)
    assert hosts == ["https://api.github.com/repos/octo/portal/issues"]


def test_endless_pages_are_an_error_and_not_a_short_count():
    def handler(request: httpx.Request) -> httpx.Response:
        link = '<https://api.github.com/repositories/1/issues?state=open>; rel="next"'
        return httpx.Response(200, json=[], headers={"Link": link})

    with pytest.raises(ValueError, match="20 pages"):
        read(handler)


def test_no_token_sends_no_authorization():
    def handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        return httpx.Response(200, json=[])

    assert read(handler) == []


@pytest.mark.parametrize("code", [301, 401, 403, 404, 410, 429, 500, 503])
def test_http_failures_name_github_and_the_status_only(code: int):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            code, json={"message": BODY_SECRET}, headers={"Location": "https://evil.example"}
        )

    with pytest.raises(UpstreamError) as caught:
        read(handler, GITHUB_TOKEN=TOKEN)

    message = str(caught.value)
    assert f"GitHub could not be reached (HTTP {code})" in message
    assert BODY_SECRET not in message
    assert TOKEN not in message


@pytest.mark.parametrize(("error", "code"), [(httpx.ReadTimeout, 408), (httpx.ConnectError, 503)])
def test_network_failures_are_upstream_errors(error: type[httpx.HTTPError], code: int):
    def handler(request: httpx.Request) -> httpx.Response:
        raise error(TOKEN)

    with pytest.raises(UpstreamError, match=f"GitHub.*HTTP {code}") as caught:
        read(handler)
    assert TOKEN not in str(caught.value)


def test_one_rate_limit_is_retried_after_a_capped_wait():
    waits: list[float] = []
    answers = [
        httpx.Response(429, headers={"Retry-After": "3600"}),
        httpx.Response(200, json=[issue(1)]),
        httpx.Response(200, json=[]),
    ]
    client = httpx.Client(transport=httpx.MockTransport(lambda request: answers.pop(0)))
    subject = GitHubTracker(settings(), client=client, sleep=waits.append)

    items = subject.list_work_items(REPO, PERIOD, as_of=AS_OF)

    assert [item.key for item in items] == ["octo/portal#1"]
    assert waits == [5.0]


@pytest.mark.parametrize("body", [f"<{BODY_SECRET}>", '{"message": "x"}', '["x"]'])
def test_an_answer_that_is_not_a_list_of_issues_is_an_error(body: str):
    with pytest.raises(UpstreamError, match="not a list of issues") as caught:
        read(lambda request: httpx.Response(200, text=body))
    assert BODY_SECRET not in str(caught.value)


def test_the_read_service_counts_a_repository():
    subject = tracker(
        board(
            [issue(1), issue(2, labels=[{"name": "blocked"}])],
            [closed(3, "2026-12-01T10:00:00Z")],
        )
    )

    snapshot = get_project_status(subject, REPO, as_of=AS_OF, zone=ZoneInfo("UTC"))

    counts = snapshot.counts
    assert (counts.todo, counts.blocked, counts.done_in_period) == (1, 1, 1)
    assert [item.key for item in snapshot.blockers] == ["octo/portal#2"]


# Settings and wiring


def live(tmp_path: Path, **overrides: str) -> dict[str, str]:
    credential = tmp_path / "service-account.json"
    credential.write_text('{"type": "service_account"}', encoding="utf-8")
    return {
        "STATUS_MODE": "live",
        "STATUS_TRACKER": "github",
        "GITHUB_REPOS": REPO,
        "GOOGLE_SERVICE_ACCOUNT_FILE": str(credential),
        "SHEETS_SPREADSHEET_ID": "sheet-123",
        "SLACK_BOT_TOKEN": "xoxb-token",
        "SLACK_CHANNEL_ID": "C0123456789",
        "STATUS_DB_PATH": str(tmp_path / "approvals.sqlite3"),
        **overrides,
    }


def test_defaults_are_jira_and_the_documented_labels():
    loaded = load_settings({})

    assert loaded.tracker is TrackerKind.JIRA
    assert loaded.github_repos == ()
    assert loaded.github_token is None
    assert loaded.github_blocked_labels == ("blocked",)
    assert loaded.github_in_progress_labels == ("in-progress", "in progress")


def test_github_live_mode_needs_no_jira_settings_and_no_token(tmp_path: Path, monkeypatch):
    def explode(self, *args, **kwargs):
        raise AssertionError("startup made a request")

    monkeypatch.setattr("httpx.Client.send", explode)
    app = build_app(load_settings(live(tmp_path)))

    assert isinstance(app.tracker, GitHubTracker)
    assert [project.key for project in app.tracker.list_projects()] == [REPO]
    app.tracker.close()


def test_jira_stays_the_live_default(tmp_path: Path):
    values = live(
        tmp_path,
        JIRA_BASE_URL="https://example.atlassian.net",
        JIRA_EMAIL="you@example.com",
        JIRA_API_TOKEN="token",
        JIRA_PROJECT_KEYS="PORTAL",
        GITHUB_REPOS="",
    )
    del values["STATUS_TRACKER"]

    assert isinstance(build_app(load_settings(values)).tracker, JiraTracker)


def test_demo_mode_ignores_the_tracker_choice():
    app = build_app(load_settings({"STATUS_TRACKER": "github", "GITHUB_REPOS": "../bad"}))

    assert isinstance(app.tracker, DemoTracker)


def test_the_token_is_redacted():
    text = repr(settings(GITHUB_TOKEN=TOKEN))

    assert "github_token=set" in text
    assert TOKEN not in text
    assert "github_token=missing" in repr(settings())


def test_an_unknown_tracker_is_refused_without_its_value():
    with pytest.raises(ConfigError, match="STATUS_TRACKER must be jira or github") as caught:
        load_settings({"STATUS_TRACKER": TOKEN})
    assert TOKEN not in str(caught.value)


@pytest.mark.parametrize(
    ("overrides", "problem"),
    [
        ({"GITHUB_REPOS": ""}, "GITHUB_REPOS is missing"),
        ({"GITHUB_REPOS": "octo/portal,Octo/Portal"}, "more than once"),
        ({"GITHUB_REPOS": "portal"}, "not owner/repo"),
        ({"GITHUB_REPOS": "octo/.."}, "not owner/repo"),
        ({"GITHUB_REPOS": "octo/portal/issues"}, "not owner/repo"),
        ({"GITHUB_REPOS": "octo/portal?x=1"}, "not owner/repo"),
        ({"GITHUB_TOKEN": f"{TOKEN}\nx"}, "GITHUB_TOKEN has"),
        ({"GITHUB_TOKEN": f"{TOKEN}é"}, "GITHUB_TOKEN has"),
    ],
)
def test_live_mode_names_a_bad_github_setting(tmp_path: Path, overrides, problem: str):
    with pytest.raises(ConfigError, match=problem) as caught:
        load_settings(live(tmp_path, **overrides))
    assert TOKEN not in str(caught.value)
    assert "JIRA" not in str(caught.value)
