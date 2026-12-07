"""Jira tracker against saved JSON responses. No network and no real token."""

import json
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
from zoneinfo import ZoneInfo

from project_status.adapters.jira.tracker import JiraTracker
from project_status.config import Mode, Settings, load_settings
from project_status.domain.models import WorkState
from project_status.domain.snapshot import iso_week_containing
from project_status.errors import ConfigError, ProjectNotFound, UpstreamError

FIXTURES = Path(__file__).parent / "fixtures" / "jira"
TOKEN = "jira-api-token-secret"
PERIOD = iso_week_containing(date(2026, 12, 2))
AS_OF = datetime(2026, 12, 2, 15, tzinfo=UTC)


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def settings(**overrides) -> Settings:
    values = {
        "mode": Mode.LIVE,
        "timezone": ZoneInfo("UTC"),
        "approval_ttl_seconds": 1800,
        "project_keys": ("PORTAL",),
        "jira_base_url": "https://example.atlassian.net",
        "jira_email": "you@example.com",
        "jira_api_token": TOKEN,
        "google_service_account_file": None,
        "sheets_spreadsheet_id": None,
        "slack_bot_token": None,
        "slack_channel_id": None,
    }
    values.update(overrides)
    return Settings(**values)


def tracker(handler, **setting_overrides) -> JiraTracker:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return JiraTracker(settings(**setting_overrides), client=client)


def test_search_pages_map_statuses_and_drop_an_older_resolution():
    bodies: list[dict] = []
    field_calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.extensions["timeout"]["read"] == 20.0
        assert request.headers["authorization"].startswith("Basic ")
        assert TOKEN not in str(request.url)
        if request.url.path == "/rest/api/3/field":
            field_calls["n"] += 1
            return httpx.Response(200, json=fixture("field_with_flagged.json"))
        assert request.url.path == "/rest/api/3/search/jql"
        body = json.loads(request.content)
        bodies.append(body)
        if "nextPageToken" not in body:
            return httpx.Response(200, json=fixture("search_page_1.json"))
        return httpx.Response(200, json=fixture("search_page_2.json"))

    items = tracker(handler).list_work_items("PORTAL", PERIOD, as_of=AS_OF)
    by_key = {item.key: item for item in items}

    assert [item.key for item in items] == [
        "PORTAL-18",
        "PORTAL-15",
        "PORTAL-21",
        "PORTAL-16",
        "PORTAL-12",
    ]
    assert "PORTAL-7" not in by_key
    assert by_key["PORTAL-18"].state is WorkState.TODO
    assert by_key["PORTAL-18"].due_on is None
    assert by_key["PORTAL-18"].assignee == "Avery Chen"
    assert by_key["PORTAL-15"].state is WorkState.IN_PROGRESS
    assert by_key["PORTAL-15"].assignee is None
    assert by_key["PORTAL-21"].state is WorkState.BLOCKED
    assert by_key["PORTAL-21"].blocked_reason is None
    assert by_key["PORTAL-21"].due_on == date(2026, 12, 4)
    assert by_key["PORTAL-16"].state is WorkState.BLOCKED
    assert by_key["PORTAL-16"].blocked_reason == "Waiting on legal"
    assert by_key["PORTAL-12"].state is WorkState.DONE
    assert len(bodies) == 2
    assert bodies[0]["jql"] == bodies[1]["jql"]
    assert "resolutiondate" in bodies[0]["jql"]
    assert 'project = "PORTAL"' in bodies[0]["jql"]
    assert bodies[1]["nextPageToken"] == "page-2-token"
    assert "nextPageToken" not in bodies[0]
    assert field_calls["n"] == 1
    assert bodies[0]["fieldsByKeys"] is False
    assert bodies[0]["fields"] == [
        "summary",
        "status",
        "assignee",
        "duedate",
        "resolutiondate",
        "updated",
        "customfield_10021",
    ]
    assert TOKEN not in json.dumps(bodies)


def test_list_projects_reads_the_saved_project():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/rest/api/3/project/PORTAL"
        return httpx.Response(200, json=fixture("project_portal.json"))

    projects = tracker(handler).list_projects()

    assert [(project.key, project.name) for project in projects] == [
        ("PORTAL", "Northwind Portal")
    ]
    assert projects[0].url == "https://example.atlassian.net/browse/PORTAL"


def test_an_unmapped_category_matches_the_demo_error():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rest/api/3/field":
            return httpx.Response(200, json=fixture("field_with_flagged.json"))
        return httpx.Response(200, json=fixture("search_unmapped.json"))

    with pytest.raises(ValueError, match="No status mapping for 'Mystery' on PORTAL-99"):
        tracker(handler).list_work_items("PORTAL", PERIOD, as_of=AS_OF)


def test_a_key_outside_the_allowlist_does_not_call_jira():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(request.url.path)

    with pytest.raises(ProjectNotFound, match="list_projects"):
        tracker(handler).list_work_items("BILL", PERIOD, as_of=AS_OF)


def test_http_errors_name_the_status_and_hide_the_body():
    secret = json.dumps(fixture("error_401.json"))

    def unauthorized(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json=fixture("error_401.json"))

    with pytest.raises(UpstreamError, match="HTTP 401") as caught:
        tracker(unauthorized).list_projects()
    assert "JIRA_EMAIL" in str(caught.value)
    assert "JIRA_API_TOKEN" in str(caught.value)
    assert "SECRET-TOKEN-VALUE" not in str(caught.value)
    assert secret not in str(caught.value)

    def missing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json=fixture("error_404.json"))

    with pytest.raises(UpstreamError, match="HTTP 404") as caught:
        tracker(missing).list_work_items("PORTAL", PERIOD, as_of=AS_OF)
    assert "JIRA_BASE_URL" in str(caught.value)
    assert "SECRET-TOKEN-VALUE" not in str(caught.value)


def test_rate_limit_is_retried_once_then_fails():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rest/api/3/field":
            return httpx.Response(200, json=fixture("field_with_flagged.json"))
        calls["n"] += 1
        return httpx.Response(
            429,
            headers={"Retry-After": "0"},
            json=fixture("error_429.json"),
        )

    with pytest.raises(UpstreamError, match="HTTP 429") as caught:
        tracker(handler).list_work_items("PORTAL", PERIOD, as_of=AS_OF)

    assert calls["n"] == 2
    assert "SECRET-TOKEN-VALUE" not in str(caught.value)


def test_one_rate_limit_then_the_saved_page_succeeds():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rest/api/3/field":
            return httpx.Response(200, json=fixture("field_with_flagged.json"))
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": "0"},
                json=fixture("error_429.json"),
            )
        return httpx.Response(200, json=fixture("search_page_2.json"))

    items = tracker(handler).list_work_items("PORTAL", PERIOD, as_of=AS_OF)

    assert calls["n"] == 2
    assert items == []


def test_blocked_status_names_come_from_settings():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rest/api/3/field":
            return httpx.Response(200, json=fixture("field_with_flagged.json"))
        issue = fixture("search_unmapped.json")
        issue["issues"][0]["fields"]["status"] = {
            "name": "Waiting",
            "statusCategory": {"key": "new"},
        }
        return httpx.Response(200, json=issue)

    items = tracker(handler, blocked_statuses=("Waiting",)).list_work_items(
        "PORTAL", PERIOD, as_of=AS_OF
    )

    assert items[0].state is WorkState.BLOCKED
    assert items[0].blocked_reason is None


def test_blocked_statuses_default_to_blocked():
    assert load_settings({}).blocked_statuses == ("Blocked",)
    custom = load_settings({"JIRA_BLOCKED_STATUSES": "Blocked, Waiting"})
    assert custom.blocked_statuses == ("Blocked", "Waiting")


def test_flagged_field_is_resolved_once_and_is_optional(caplog):
    field_calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rest/api/3/field":
            field_calls["n"] += 1
            return httpx.Response(200, json=fixture("field_without_flagged.json"))
        body = json.loads(request.content)
        assert "customfield_10021" not in body["fields"]
        return httpx.Response(200, json=fixture("search_blocked_by_name.json"))

    client = tracker(handler)
    caplog.set_level("INFO")
    first = client.list_work_items("PORTAL", PERIOD, as_of=AS_OF)
    second = client.list_work_items("PORTAL", PERIOD, as_of=AS_OF)
    by_key = {item.key: item for item in second}

    assert field_calls["n"] == 1
    assert first[0].state is WorkState.BLOCKED
    assert by_key["PORTAL-30"].state is WorkState.IN_PROGRESS
    assert "no field named Flagged" in caplog.text
    assert TOKEN not in caplog.text


def _search_page(issues: list[dict], *, last: bool = True, token: str | None = None) -> dict:
    page: dict = {"isLast": last, "issues": issues}
    if token:
        page["nextPageToken"] = token
    return page


def _issue(key: str, category: str, when: str, flagged: object = None) -> dict:
    return {
        "id": key,
        "key": key,
        "fields": {
            "summary": key,
            "status": {"name": "Done" if category == "done" else "In Progress", "statusCategory": {"key": category}},
            "assignee": None,
            "duedate": None,
            "resolutiondate": when if category == "done" else None,
            "updated": when,
            "customfield_10021": flagged,
        },
    }


def test_done_this_week_asks_one_day_wider_and_filters_locally():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rest/api/3/field":
            return httpx.Response(200, json=fixture("field_with_flagged.json"))
        body = json.loads(request.content)
        assert "2026-11-29" in body["jql"]
        assert "2026-12-07" in body["jql"]
        assert "2026-11-30" not in body["jql"]
        return httpx.Response(
            200,
            json=_search_page(
                [
                    _issue("PORTAL-1", "done", "2026-12-06T23:00:00.000+0000"),
                    _issue("PORTAL-2", "done", "2026-11-29T23:00:00.000+0000"),
                ]
            ),
        )

    keys = [item.key for item in tracker(handler).list_work_items("PORTAL", PERIOD, as_of=AS_OF)]

    assert keys == ["PORTAL-1"]


def test_links_and_requests_keep_only_the_scheme_and_host():
    secret = "url-secret-value"
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        assert request.url.path == "/rest/api/3/project/PORTAL"
        return httpx.Response(200, json=fixture("project_portal.json"))

    client = tracker(
        handler,
        jira_base_url=f"https://alice:{secret}@example.atlassian.net/wiki?token={secret}#part",
    )
    projects = client.list_projects()

    assert projects[0].url == "https://example.atlassian.net/browse/PORTAL"
    assert seen == ["https://example.atlassian.net/rest/api/3/project/PORTAL"]
    assert secret not in projects[0].url
    assert secret not in seen[0]


def test_a_short_page_is_an_error_and_duplicate_keys_are_dropped():
    def incomplete(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rest/api/3/field":
            return httpx.Response(200, json=fixture("field_with_flagged.json"))
        return httpx.Response(200, json={"isLast": False, "issues": [_issue("PORTAL-1", "new", "2026-12-02T12:00:00.000+0000")]})

    with pytest.raises(ValueError, match="stopped before the last page"):
        tracker(incomplete).list_work_items("PORTAL", PERIOD, as_of=AS_OF)

    def repeated(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rest/api/3/field":
            return httpx.Response(200, json=fixture("field_with_flagged.json"))
        body = json.loads(request.content)
        if "nextPageToken" not in body:
            return httpx.Response(
                200,
                json=_search_page([_issue("PORTAL-1", "new", "2026-12-02T12:00:00.000+0000")], last=False, token="again"),
            )
        return httpx.Response(200, json={"isLast": False, "nextPageToken": "again", "issues": []})

    with pytest.raises(ValueError, match="stopped before the last page"):
        tracker(repeated).list_work_items("PORTAL", PERIOD, as_of=AS_OF)

    def duplicates(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rest/api/3/field":
            return httpx.Response(200, json=fixture("field_with_flagged.json"))
        body = json.loads(request.content)
        if "nextPageToken" not in body:
            return httpx.Response(
                200,
                json=_search_page([_issue("PORTAL-1", "new", "2026-12-02T12:00:00.000+0000")], last=False, token="page-2"),
            )
        return httpx.Response(
            200,
            json=_search_page(
                [
                    _issue("PORTAL-1", "new", "2026-12-02T12:00:00.000+0000"),
                    _issue("PORTAL-2", "new", "2026-12-02T12:00:00.000+0000"),
                ]
            ),
        )

    keys = [item.key for item in tracker(duplicates).list_work_items("PORTAL", PERIOD, as_of=AS_OF)]
    assert keys == ["PORTAL-1", "PORTAL-2"]


def test_a_done_issue_is_not_blocked_by_a_flag():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rest/api/3/field":
            return httpx.Response(200, json=fixture("field_with_flagged.json"))
        return httpx.Response(
            200,
            json=_search_page(
                [
                    _issue(
                        "PORTAL-3",
                        "done",
                        "2026-12-02T12:00:00.000+0000",
                        [{"value": "Waiting on legal"}],
                    ),
                    _issue(
                        "PORTAL-4",
                        "indeterminate",
                        "2026-12-02T12:00:00.000+0000",
                        [{"value": "Impediment"}],
                    ),
                    _issue(
                        "PORTAL-5",
                        "indeterminate",
                        "2026-12-02T12:00:00.000+0000",
                        [{"value": "Waiting on legal"}],
                    ),
                ]
            ),
        )

    by_key = {item.key: item for item in tracker(handler).list_work_items("PORTAL", PERIOD, as_of=AS_OF)}

    assert by_key["PORTAL-3"].state is WorkState.DONE
    assert by_key["PORTAL-3"].blocked_reason is None
    assert by_key["PORTAL-4"].state is WorkState.BLOCKED
    assert by_key["PORTAL-4"].blocked_reason is None
    assert by_key["PORTAL-5"].blocked_reason == "Waiting on legal"


def test_a_timeout_does_not_include_the_transport_message():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out talking to SECRET-TOKEN-VALUE")

    with pytest.raises(UpstreamError, match="HTTP 408") as caught:
        tracker(handler).list_projects()

    assert "SECRET-TOKEN-VALUE" not in str(caught.value)
    assert "timed out" not in str(caught.value)
