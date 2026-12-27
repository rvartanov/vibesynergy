"""Filing issues with the install's own GitHub token (#316): the separate right, the limits,
the privacy screen and what happens when GitHub refuses or does not answer. All synthetic."""

from __future__ import annotations

from datetime import timedelta

import anyio
import pytest
import requests
from mcp import Client
from sqlalchemy import select, update

from vibesynergy.bugs import REPO
from vibesynergy.core.secrets import SecretStore
from vibesynergy.mcp import scopes
from vibesynergy.mcp.identity import reset_connection, set_connection
from vibesynergy.mcp.server import build_server
from vibesynergy.query import issue_filing, issue_reports
from vibesynergy.store.schema import audit_log

TOKEN = "github_pat_" + "made_up_" * 4
ARGS = {"kind": "bug", "title": "Week view empty", "description": "Nothing shows."}


def keep(rt, repo: str = REPO):
    SecretStore(rt.settings.secrets_dir, issue_filing.SECRETS).set(
        "issues", {"token": TOKEN, "repo": repo, "since": "2026-01-01T00:00:00+00:00"}
    )


class Reply:
    def __init__(self, status: int = 201, body=None, headers: dict | None = None):
        self.status_code = status
        self.body = body
        self.headers = headers or {}

    def json(self):
        return self.body


@pytest.fixture
def github(monkeypatch):
    """GitHub's two write calls, recorded; ``next`` is what it answers."""
    sent: list[dict] = []
    state = {"next": None}

    def post(url, json=None, headers=None, auth=None, timeout=None, allow_redirects=True):
        # As the library prepares it, with whatever sign-in the server has lying around.
        call = requests.Request("POST", url, json=json, headers=headers, auth=auth)
        headers = requests.Session().prepare_request(call).headers
        sent.append({"url": url, "json": json, "headers": headers, "redirects": allow_redirects})
        if state["next"] is not None:
            if isinstance(state["next"], Exception):
                raise state["next"]
            return state["next"]
        number = 400 + len(sent)
        return Reply(
            201,
            {
                "number": number,
                "state": "open",
                "html_url": f"https://github.com/{REPO}/issues/{number}",
            },
        )

    monkeypatch.setattr(issue_filing.requests, "post", post)
    monkeypatch.setattr(
        issue_reports,
        "_get",
        lambda url, params=None: (
            {"items": []}
            if url.endswith("/search/issues")
            else {"number": 7, "title": "x", "state": "open"}
        ),
    )
    issue_reports._cache.clear()
    issue_reports._searches.clear()
    state["sent"] = sent
    return state


BOTH = ("issues", "issues.file")


def call(rt, tool: str, arguments: dict, granted: tuple[str, ...] | None = BOTH):
    async def go():
        async with Client(build_server(rt)) as client:
            return await client.call_tool(tool, arguments)

    tokens = set_connection(
        "pat:1", scopes=None if granted is None else frozenset(granted), label="Test app"
    )
    try:
        result = anyio.run(go)
    finally:
        reset_connection(tokens)
    if result.is_error:
        raise RuntimeError(result.content[0].text)
    return result.structured_content["data"]


def create(rt, granted: tuple[str, ...] | None = BOTH, **more):
    found = call(rt, "vibesynergy_issue_search", {"query": "week view"}, granted)
    return call(
        rt,
        "vibesynergy_issue_create",
        {"search_id": found["search_id"], "file": True, **ARGS, **more},
        granted,
    )


def test_it_drafts_unless_asked_to_file(runtime, github):
    keep(runtime)
    assert create(runtime, file=False)["status"] == "draft, not filed"
    comment = {"number": 7, "text": "Also in month view."}
    assert call(runtime, "vibesynergy_issue_comment", comment)["status"] == "draft, not posted"
    assert github["sent"] == []


@pytest.mark.parametrize("granted", [("issues",), None], ids=["no right", "local caller"])
def test_filing_needs_the_right(runtime, github, granted):
    keep(runtime)
    with pytest.raises(RuntimeError, match="isn't allowed to file"):
        create(runtime, granted)
    with pytest.raises(RuntimeError, match="isn't allowed to file"):
        arguments = {"number": 7, "text": "Also in month view.", "file": True}
        call(runtime, "vibesynergy_issue_comment", arguments, granted)
    assert github["sent"] == []


def test_filing_needs_a_token_for_this_repository(runtime, github):
    with pytest.raises(RuntimeError, match="keeps no GitHub token"):
        create(runtime)
    keep(runtime, "someone/fork")
    with pytest.raises(RuntimeError, match="keeps no GitHub token"):
        create(runtime)
    assert github["sent"] == []


def test_the_right_alone_gives_no_reading_of_issues(runtime, github):
    with pytest.raises(RuntimeError, match="draft bug reports"):
        call(runtime, "vibesynergy_issue_search", {"query": "week"}, ("issues.file",))


def test_it_files_once_and_says_where(runtime, github):
    keep(runtime)
    out = create(runtime, expected="My sessions.", steps="Open Plan.", related=[3])
    assert (out["status"], out["number"], out["state"]) == ("filed", 401, "open")
    assert out["url"].endswith("/issues/401")
    (sent,) = github["sent"]
    assert sent["url"] == f"https://api.github.com/repos/{REPO}/issues"
    assert sent["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert sent["redirects"] is False
    assert sent["json"]["labels"] == ["bug"]
    assert sent["json"]["title"] == "Bug: Week view empty"
    for part in ("Nothing shows.", "My sessions.", "Open Plan.", "Related: #3", "Filed by an AI"):
        assert part in sent["json"]["body"]
    assert "Test app" not in sent["json"]["body"]  # a name its owner chose
    assert TOKEN not in str(out)
    with runtime.engine.connect() as conn:
        rows = conn.execute(select(audit_log)).all()
    assert TOKEN not in str(rows)
    (row,) = [r for r in rows if r.action == issue_filing.FILED]
    assert (row.actor, row.client_id, row.target, row.outcome) == ("mcp", "pat:1", "#401", "ok")


def test_a_search_is_good_for_one_issue(runtime, github):
    keep(runtime)
    found = call(runtime, "vibesynergy_issue_search", {"query": "week view"})
    arguments = {"search_id": found["search_id"], "file": True, **ARGS}
    call(runtime, "vibesynergy_issue_create", arguments)
    with pytest.raises(RuntimeError, match="issue_search"):
        call(runtime, "vibesynergy_issue_create", arguments)
    assert len(github["sent"]) == 1


def test_a_comment_is_posted(runtime, github):
    keep(runtime)
    arguments = {"number": 7, "text": "Also in month view.", "file": True}
    out = call(runtime, "vibesynergy_issue_comment", arguments)
    assert out["status"] == "posted"
    (sent,) = github["sent"]
    assert sent["url"] == f"https://api.github.com/repos/{REPO}/issues/7/comments"
    assert sent["json"]["body"].startswith("Also in month view.")


def test_nobody_is_mentioned_or_linked(runtime, github):
    keep(runtime)
    text = "cc @someone, `@someone, _@someone_ and someone/repo#1, see #316 and mail a@b"
    assert issue_filing.quiet("see #316") == "see #316"
    for hidden in ("&#64;x", "&#x40;x", "&commat;x", "a/b&#35;1", "a/b&num;1"):
        assert "&amp;" in issue_filing.quiet(hidden)
    assert issue_filing.quiet("sleep & rest") == "sleep & rest"
    quiet = issue_filing.quiet(text)
    assert "@someone" not in quiet and "repo#1" not in quiet
    create(runtime, title="Ask @someone", description="cc @someone")
    (sent,) = github["sent"]
    assert "@someone" not in sent["json"]["title"] + sent["json"]["body"]


def test_personal_text_never_leaves(runtime, github):
    keep(runtime)
    with pytest.raises(RuntimeError, match="Held back"):
        create(runtime, description="I weigh 72 kg")
    with pytest.raises(RuntimeError, match="Held back"):
        call(
            runtime,
            "vibesynergy_issue_comment",
            {"number": 7, "text": "at 192.0.2.10", "file": True},
        )
    assert github["sent"] == []


def test_the_daily_limit_holds_for_all_apps_together(runtime, github):
    keep(runtime)
    for _ in range(issue_filing.ISSUES_A_DAY):
        create(runtime)
    with pytest.raises(RuntimeError, match="5 new issues a day"):
        create(runtime)
    assert len(github["sent"]) == issue_filing.ISSUES_A_DAY
    comment = {"number": 7, "text": "Counted apart.", "file": True}
    call(runtime, "vibesynergy_issue_comment", comment)
    with runtime.engine.begin() as conn:
        conn.execute(update(audit_log).values(at=audit_log.c.at))
        for row in conn.execute(select(audit_log.c.id, audit_log.c.at)).all():
            conn.execute(
                update(audit_log)
                .where(audit_log.c.id == row.id)
                .values(at=row.at - timedelta(hours=25))
            )
    assert create(runtime)["status"] == "filed"


def test_a_refusal_is_said_and_does_not_count_until_there_are_many(runtime, github):
    keep(runtime)
    github["next"] = Reply(403, {"message": "secret detail"})
    for _ in range(issue_filing.ISSUES_A_DAY + 1):
        with pytest.raises(RuntimeError, match="refused it") as caught:
            create(runtime)
        assert "secret detail" not in str(caught.value)
    github["next"] = None
    assert create(runtime)["status"] == "filed"
    github["next"] = Reply(301)
    for _ in range(issue_filing.REFUSALS_A_DAY - issue_filing.ISSUES_A_DAY - 1):
        with pytest.raises(RuntimeError, match="has moved"):
            create(runtime)
    sent = len(github["sent"])
    with pytest.raises(RuntimeError, match="too many"):
        create(runtime)
    assert len(github["sent"]) == sent


def test_an_answer_that_makes_no_sense_is_no_crash(runtime, github):
    keep(runtime)
    github["next"] = Reply(201, ["x"])
    arguments = {"number": 7, "text": "Also in month view.", "file": True}
    with pytest.raises(RuntimeError, match="may have arrived"):
        call(runtime, "vibesynergy_issue_comment", arguments)


def test_no_answer_may_have_filed_it_so_it_counts(runtime, github):
    keep(runtime)
    github["next"] = requests.ConnectionError(f"failed with {TOKEN}")
    with pytest.raises(RuntimeError, match="may have arrived") as caught:
        create(runtime)
    assert TOKEN not in str(caught.value)
    with runtime.engine.connect() as conn:
        assert issue_filing.used_today(conn, issue_filing.FILED) == 1


CLASSIC = "ghp_" + "made" * 9


@pytest.mark.parametrize(
    ("token", "reply", "said"),
    [
        ("", None, "does not look like"),
        (TOKEN + " x", None, "does not look like"),
        (TOKEN, Reply(404), "does not accept"),
        (TOKEN, requests.ConnectionError(TOKEN), "could not be reached"),
        (CLASSIC, Reply(200, {}, {"X-OAuth-Scopes": "repo, public_repo"}), "more than needed"),
        (CLASSIC, Reply(200, {}, {}), "more than needed"),
    ],
)
def test_a_token_that_fails_or_may_do_too_much_is_not_kept(
    runtime, monkeypatch, token, reply, said
):
    def get(url, **kwargs):
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(issue_filing.requests, "get", get)
    with pytest.raises(ValueError, match=said) as caught:
        issue_filing.save_token(runtime.settings, REPO, token)
    assert not token or token not in str(caught.value)
    assert issue_filing.token(runtime.settings, REPO) is None


@pytest.mark.parametrize("token", [TOKEN, CLASSIC])
def test_the_command_keeps_and_removes_it(runtime, monkeypatch, token):
    from typer.testing import CliRunner

    from vibesynergy.cli import main, ops_cmds

    monkeypatch.setattr(ops_cmds, "_runtime", lambda *a, **k: runtime)
    monkeypatch.setattr("getpass.getpass", lambda prompt="": token)
    monkeypatch.setattr(
        issue_filing.requests,
        "get",
        lambda url, **kwargs: Reply(200, {}, {"X-OAuth-Scopes": "public_repo"}),
    )
    done = CliRunner().invoke(main.app, ["support", "issue-token"])
    assert done.exit_code == 0 and token not in done.output
    assert issue_filing.token(runtime.settings, REPO) == token
    done = CliRunner().invoke(main.app, ["support", "issue-token", "--remove"])
    assert done.exit_code == 0
    assert issue_filing.token(runtime.settings, REPO) is None


def test_the_right_is_never_given_by_default():
    assert "issues.file" in scopes.OPT_IN_SCOPES
    assert "issues.file" not in scopes.expand_scopes([scopes.LEGACY_SCOPE])


def test_a_sign_in_kept_elsewhere_on_the_server_is_not_used(runtime, github, monkeypatch, tmp_path):
    kept = tmp_path / "netrc"
    kept.write_text("machine api.github.com login person-a password made-up\n")
    kept.chmod(0o600)
    monkeypatch.setenv("NETRC", str(kept))
    keep(runtime)
    create(runtime)
    assert github["sent"][0]["headers"]["Authorization"] == f"Bearer {TOKEN}"


def test_a_related_number_is_an_issue_number(runtime, github):
    keep(runtime)
    with pytest.raises(RuntimeError, match="numbers of issues only"):
        create(runtime, related=[12345678901])
    assert github["sent"] == []
