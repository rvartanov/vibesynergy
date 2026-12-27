"""Drafting issues over MCP (#316): the privacy screen, the duplicate step and the addresses."""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import pytest

from vibesynergy.mcp import scopes
from vibesynergy.query import issue_reports

REPO = "rvartanov/vibesynergy"


def _issue(number: int, title: str, body: str, state: str = "open") -> dict:
    return {
        "number": number,
        "title": title,
        "body": body,
        "state": state,
        "labels": [{"name": "bug"}],
        "updated_at": "2026-01-02T10:00:00Z",
        "html_url": f"https://github.com/{REPO}/issues/{number}",
    }


@pytest.fixture
def github(monkeypatch):
    calls: list[tuple] = []

    def fake(url, params=None):
        calls.append((url, params))
        return {
            "items": [
                _issue(1, "Calendar week view is empty", "Open the week view."),
                _issue(2, "Chart colours", "The calendar is fine.", "closed"),
            ]
        }

    monkeypatch.setattr(issue_reports, "_get", fake)
    issue_reports._cache.clear()
    issue_reports._searches.clear()
    return calls


@pytest.mark.parametrize(
    "text",
    [
        "mail me at someone@example.test",
        "token ghp_" + "a1" * 20,
        "password = hunter2hunter2",
        '{"password":"made-up"}',
        '{"user": "a", "access_token" : "made-up"}',
        '"{\\"password\\":\\"made-up\\"}"',
        "**Wachtwoord**: made-up",
        "the server is 192.0.2.10",
        "address 2001:db8::1",
        "see https://my-box.invalid.net/vibesynergy",
        "open my-box.tail0.ts.net",
        "it runs on localhost:8765",
        "file /home/someone/data.db",
        "at 52.12345, 4.98765",
        "call +31 6 12345678",
        "activity 12345678901",
        "strava:1234567",
        "I weigh 72,5 kg",
        "resting heart rate was 48",
        "see https://github.com/someone-else/repo",
        "https://someone:word@example.test/",
        "https://example.test/activity?id=12345678901",
        '<img src="//box.invalid/p.png">',
    ],
)
def test_screen_holds_personal_text(text) -> None:
    assert issue_reports.screen(text, REPO)


@pytest.mark.parametrize(
    "text",
    [
        "The week view is empty on 05-12-2026 at 14:30.",
        "See #316 and https://github.com/rvartanov/vibesynergy/issues/316",
        "Open https://example.test/vibesynergy and settings.py, then app.js",
        "Version 0.1.0-beta.0.44 on a 375 px screen, `std::vector` not involved",
    ],
)
def test_screen_allows_plain_text(text) -> None:
    assert issue_reports.screen(text, REPO) == []


def test_screen_knows_the_install_address() -> None:
    assert issue_reports.screen("on coachbox here", REPO, ("coachbox",))


def test_search_reads_only_and_create_needs_it(github) -> None:
    found = issue_reports.search(REPO, "pat:a", "calendar week empty")
    assert [c["number"] for c in found["candidates"]] == [1]
    assert "body" not in found["candidates"][0]
    assert "calendar" not in str(github)  # no words of the user leave the server
    args = {"kind": "bug", "title": "Week view empty", "description": "Nothing shows."}
    for client, search_id in (("pat:a", "nope"), ("pat:b", found["search_id"])):
        with pytest.raises(ValueError, match="issue_search"):
            issue_reports.draft(REPO, client, search_id=search_id, **args)
    out = issue_reports.draft(
        REPO, "pat:a", search_id=found["search_id"], related=[1], version="1.0", **args
    )
    assert out["status"] == "draft, not filed"
    query = parse_qs(urlsplit(out["url"]).query)
    assert query["template"] == ["bug_report.yml"] and query["version"] == ["1.0"]
    assert "Related: #1" in query["what"][0]


def test_create_holds_a_personal_draft_and_fills_the_request_form(github) -> None:
    search_id = issue_reports.search(REPO, "pat:a", "charts")["search_id"]
    with pytest.raises(ValueError, match="description: a health value"):
        issue_reports.draft(
            REPO, "pat:a", search_id=search_id, kind="bug", title="t", description="I am 72 kg"
        )
    out = issue_reports.draft(
        REPO,
        "pat:a",
        search_id=search_id,
        kind="improvement",
        title="Clearer charts",
        description="x " * 5000,
        app="someone@example.test",
    )
    assert parse_qs(urlsplit(out["url"]).query)["template"] == ["feature_request.yml"]
    assert "(an app)" in out["paste"]["problem"] and len(out["url"]) < issue_reports.MAX_URL


def test_list_get_and_comment(github, monkeypatch) -> None:
    assert issue_reports.list_issues(REPO, "closed")["issues"][0]["number"] == 2
    with pytest.raises(ValueError, match="Held back"):
        issue_reports.comment_draft(REPO, 1, "I am at 192.0.2.10")
    assert issue_reports.comment_draft(REPO, 1, "Also in month view.")["url"].startswith(
        f"https://github.com/{REPO}/issues/1"
    )
    monkeypatch.setattr(issue_reports, "_get", lambda url, params=None: {"pull_request": {}})
    with pytest.raises(ValueError, match="pull request"):
        issue_reports.get_issue(REPO, 3)


def test_the_scope_is_never_given_by_default() -> None:
    assert "issues" in scopes.OPT_IN_SCOPES
    assert "issues" not in scopes.expand_scopes([scopes.LEGACY_SCOPE])
