"""RunSynergy's MCP as a source (#166): OAuth link, reading, merging with the calendar link.

Everything runs against a fake RunSynergy (``runsynergy_mcp_fake``) with made-up groups and
people; nothing reaches a real server.
"""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import date, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from runsynergy_mcp_fake import BASE, FakeRunSynergy
from sqlalchemy import select
from test_runsynergy import _calendar, _event

from vibesynergy.core.config import load_settings
from vibesynergy.core.timeutil import today_in
from vibesynergy.portal.app import create_portal_app
from vibesynergy.query import coach_brief, inbox, runsynergy
from vibesynergy.runtime import Runtime
from vibesynergy.sources.runsynergy import feed, mcp_client, mcp_link
from vibesynergy.store.schema import audit_log, planned_item, runsynergy_item

TAILNET = "server.example.ts.net"
WRITE = {"x-vibesynergy": "portal", "origin": f"https://{TAILNET}:8447"}
LINK = "https://runsynergy.example.com/agenda/made-up-token.ics"
REDIRECT = f"https://{TAILNET}:8447/api/runsynergy/callback"


@pytest.fixture
def fake(monkeypatch) -> FakeRunSynergy:
    server = FakeRunSynergy()
    server.install(monkeypatch)
    return server


@pytest.fixture
def portal(env, fake):
    settings = replace(load_settings(), server={"public_url": f"https://{TAILNET}"})
    rt = Runtime.open(settings)
    rt.migrate()
    client = TestClient(create_portal_app(rt), base_url=f"https://{TAILNET}:8447")
    yield rt, client
    rt.close()


def _link(client, fake: FakeRunSynergy, server: str | None = BASE) -> str:
    """Connect, let the fake sign-in agree, follow it back to the callback."""
    started = client.post(
        "/api/sources/runsynergy/mcp/connect", json={"server": server}, headers=WRITE
    )
    assert started.status_code == 200, started.text
    url = started.json()["data"]["url"]
    query = parse_qs(urlsplit(url).query)
    assert query["code_challenge_method"] == ["S256"] and query["resource"] == [f"{BASE}/mcp"]
    back = fake.sync_client().get(url).headers["location"]
    assert back.startswith(REDIRECT)
    landed = client.get(back.removeprefix(f"https://{TAILNET}:8447"), follow_redirects=False)
    assert landed.status_code == 303
    return landed.headers["location"]


def _store(rt):
    return mcp_link.store_for(rt.settings.secrets_dir)


def _today(rt) -> date:
    return today_in(rt.settings.timezone)


def _monday(rt) -> date:
    today = _today(rt)
    return today - timedelta(days=today.weekday())


def _trainings(rt) -> list[dict]:
    with rt.engine.connect() as conn:
        rows = conn.execute(select(planned_item).where(planned_item.c.source == "runsynergy"))
        return [dict(r._mapping) for r in rows]


def _items(rt, kind: str) -> list[dict]:
    with rt.engine.connect() as conn:
        rows = conn.execute(select(runsynergy_item).where(runsynergy_item.c.kind == kind))
        return [dict(r._mapping) for r in rows]


# -- linking --------------------------------------------------------------------------------


def test_linking_runs_oauth_with_pkce_and_never_shows_a_token(portal, fake) -> None:
    rt, client = portal
    assert _link(client, fake) == "/#/settings/sources?runsynergy=ok"
    status = client.get("/api/sources/runsynergy/mcp").json()["data"]
    assert status["linked"] is True and status["host"] == "runsynergy.example.com"
    tokens = _store(rt).get(mcp_link.TOKENS)
    assert tokens["access_token"] and tokens["refresh_token"]
    page = client.get("/api/settings")
    row = next(s for s in page.json()["data"]["sources"] if s["id"] == "runsynergy")
    assert row["enabled"] and row["login"]["state"] == "logged in"
    assert row["login"]["mcp"]["linked"] is True
    for body in (page.text, client.get("/api/sources/runsynergy/mcp").text):
        assert tokens["access_token"] not in body and tokens["refresh_token"] not in body
    with rt.engine.connect() as conn:
        actions = [r.action for r in conn.execute(select(audit_log))]
    assert "runsynergy.mcp.linked" in actions
    # One registration per server and callback: a second link reuses it.
    _link(client, fake)
    assert len(fake.clients) == 1


def test_the_calendar_link_host_is_the_default_address(portal, fake) -> None:
    rt, client = portal
    feed.save(rt.settings.secrets_dir, LINK)
    assert client.get("/api/sources/runsynergy/mcp").json()["data"]["server"] == BASE
    assert _link(client, fake, server=None).endswith("runsynergy=ok")


def test_a_wrong_or_stale_state_is_refused(portal, fake) -> None:
    rt, client = portal
    client.post("/api/sources/runsynergy/mcp/connect", json={"server": BASE}, headers=WRITE)
    landed = client.get("/api/runsynergy/callback?code=x&state=forged", follow_redirects=False)
    assert landed.headers["location"].endswith("runsynergy=state_invalid")
    denied = client.get("/api/runsynergy/callback?error=access_denied", follow_redirects=False)
    assert denied.headers["location"].endswith("runsynergy=denied")
    assert not mcp_link.linked(_store(rt))


def test_only_https_addresses_are_used(portal) -> None:
    _, client = portal
    bad = client.post(
        "/api/sources/runsynergy/mcp/connect",
        json={"server": "http://runsynergy.example.com"},
        headers=WRITE,
    )
    assert bad.status_code == 400


def test_unlinking_revokes_at_runsynergy_and_forgets_here(portal, fake) -> None:
    rt, client = portal
    feed.save(rt.settings.secrets_dir, LINK)
    _link(client, fake)
    off = client.post("/api/sources/runsynergy/mcp/disconnect", headers=WRITE)
    assert off.status_code == 200 and off.json()["data"]["linked"] is False
    assert fake.revoked == {1}
    assert _store(rt).get(mcp_link.TOKENS) is None
    assert feed.link(rt.settings.secrets_dir) == LINK  # the calendar link stays


def test_disconnecting_the_source_ends_both_links(portal, fake) -> None:
    rt, client = portal
    feed.save(rt.settings.secrets_dir, LINK)
    _link(client, fake)
    client.post("/api/sources/runsynergy/disconnect", headers=WRITE)
    assert feed.link(rt.settings.secrets_dir) is None
    assert not mcp_link.linked(_store(rt)) and fake.revoked == {1}


# -- tokens ---------------------------------------------------------------------------------


def test_an_expiring_token_is_refreshed_and_the_rotated_one_kept(portal, fake) -> None:
    rt, client = portal
    _link(client, fake)
    store = _store(rt)
    for _ in range(2):  # two refreshes in a row: the second uses the rotated refresh token
        tokens = store.get(mcp_link.TOKENS)
        store.set(mcp_link.TOKENS, {**tokens, "expires_at": time.time()})
        (answer,) = mcp_client.call(store, [("mijn_loopgroepen", {})])
        assert answer["loopgroepen"]
    assert fake.token_requests == ["authorization_code", "refresh_token", "refresh_token"]
    assert not fake.revoked  # no refresh token was ever used twice


def test_a_refused_token_is_refreshed_once_and_retried(portal, fake) -> None:
    rt, client = portal
    _link(client, fake)
    fake.reject_next_access = True
    (answer,) = mcp_client.call(_store(rt), [("mijn_loopgroepen", {})])
    assert answer["loopgroepen"] and fake.token_requests[-1] == "refresh_token"


def test_a_revoked_link_asks_to_link_again(portal, fake) -> None:
    rt, client = portal
    _link(client, fake)
    fake.revoked.add(1)
    with pytest.raises(mcp_link.LinkError) as caught:
        mcp_client.call(_store(rt), [("mijn_loopgroepen", {})])
    assert caught.value.code == "reauth"


# -- reading --------------------------------------------------------------------------------


def _coach_event(rt, day: date) -> str:
    """A calendar-link event of a training he gives in "Track group"."""
    data = {
        "v": 1,
        "club": "Track group",
        "club_id": 9,
        "rol": "coach",
        "soort": "groep",
        "datum": day.isoformat(),
        "titel": "Baantraining",
    }
    return _event(f"rs-9-{day.isoformat()}-77@x", day.strftime("%Y%m%dT190000"), data)


def _runner_event(rt, day: date, number: int) -> str:
    """The calendar link's copy of a training he joins in "Run group"."""
    data = {
        "v": 1,
        "club": "Run group",
        "club_id": 3,
        "rol": "loper",
        "soort": "groep",
        "datum": day.isoformat(),
        "titel": "Duurloop met versnellingen",
    }
    return _event(f"rs-3-{day.isoformat()}-{number}@x", day.strftime("%Y%m%dT190000"), data)


def _serve_calendar(monkeypatch, text: str) -> None:
    import requests

    reply = SimpleNamespace(
        status_code=200,
        headers={"ETag": '"one"'},
        content=text.encode(),
        raise_for_status=lambda: None,
    )
    monkeypatch.setattr(requests, "get", lambda url, headers, timeout: reply)


def test_one_account_coach_in_one_group_runner_in_another(portal, fake, monkeypatch) -> None:
    rt, client = portal
    monday = _monday(rt)
    feed.save(rt.settings.secrets_dir, LINK)
    # The calendar link has the training he gives (Track group) and a copy of the Thursday
    # one he joins (Run group, number 41), which the MCP gives too.
    _serve_calendar(
        monkeypatch,
        _calendar(
            _coach_event(rt, monday + timedelta(days=1)),
            _runner_event(rt, monday + timedelta(days=3), 41),
        ),
    )
    _link(client, fake)
    results = rt.sync.sync("runsynergy")
    assert {r.dataset: r.error for r in results if r.error} == {}
    rows = _trainings(rt)
    by_day = {(r["date"], r["extra"].get("club")): r for r in rows}
    assert len(rows) == 3, [(r["date"], r["source_id"]) for r in rows]  # no training twice
    gives = by_day[(monday + timedelta(days=1), "Track group")]
    joins = by_day[(monday + timedelta(days=3), "Run group")]
    test = by_day[(monday + timedelta(days=10), "Run group")]
    assert runsynergy.role_of(gives["extra"]) == "coach"
    assert runsynergy.role_of(joins["extra"]) == "runner" and "via" not in joins["extra"]
    assert test["extra"]["via"] == "mcp" and test["extra"]["soort"] == "test"
    # The runner tools are asked only for the group he runs in.
    assert {a.get("slug") for _, a in fake.calls if a} == {"run-group"}
    roles = client.get("/api/sources/runsynergy/mcp").json()["data"]["clubs"]
    assert roles == [
        {"name": "Run group", "roles": ["loper"]},
        {"name": "Track group", "roles": ["coach"]},
    ]
    listed = runsynergy.group_trainings(rt.engine, monday, monday + timedelta(days=13))
    assert [(g["club"], g["role"], g["via"]) for g in listed] == [
        ("Track group", "coach", "calendar_link"),
        ("Run group", "runner", "calendar_link"),
        ("Run group", "runner", "mcp"),
    ]


def test_results_and_messages_come_in_and_stay_private(portal, fake) -> None:
    rt, client = portal
    _link(client, fake)
    rt.sync.sync("runsynergy")
    results = runsynergy.results(rt.engine, date(2026, 1, 1), _today(rt))
    assert [(r["name"], r["metres"], r["time"], r["source"]) for r in results] == [
        ("Coopertest", 2900, None, "RunSynergy"),
        ("10 km", None, "48:30", "RunSynergy"),
    ]
    talk = runsynergy.messages(rt.engine, _today(rt) - timedelta(days=30), _today(rt))
    assert {m["text"] for m in talk} == {
        "Donderdag starten we bij de baan.",
        "Kan ik donderdag later komen?",
        "Prima, sluit aan na de warming-up.",
    }
    assert all(m["private"] for m in talk)
    # Waiting for you: what others wrote to him, read only; never his own words.
    notices = [
        n for n in inbox.inbox(rt, _today(rt))["notices"] if n["kind"] == "runsynergy_message"
    ]
    assert {n["text"] for n in notices} == {
        "Donderdag starten we bij de baan.",
        "Prima, sluit aan na de warming-up.",
    }
    # The AI coach's brief gets trainings and results, never the messages.
    brief = coach_brief.today_brief(rt, _today(rt))
    assert brief["runsynergy"]["results"][0]["name"] == "Coopertest"
    assert "Prima" not in str(brief) and "Donderdag" not in str(brief)


def test_a_role_that_ends_takes_its_data_along_on_the_next_sync(portal, fake) -> None:
    rt, client = portal
    _link(client, fake)
    rt.sync.sync("runsynergy")
    assert _items(rt, "result") and _items(rt, "message")
    assert any(r["extra"].get("via") == "mcp" for r in _trainings(rt))
    # RunSynergy: no longer a runner in "Run group", now its coach.
    fake.clubs[0]["rollen"] = ["coach"]
    rt.sync.sync("runsynergy", ["trainings", "results", "messages"])
    assert _items(rt, "result") == [] and _items(rt, "message") == []
    assert not any(r["extra"].get("via") == "mcp" for r in _trainings(rt))
    roles = mcp_link.status(_store(rt))["clubs"]
    assert roles[0] == {"name": "Run group", "roles": ["coach"]}


def test_results_and_messages_are_not_read_every_sync(portal, fake) -> None:
    rt, client = portal
    _link(client, fake)
    rt.sync.sync("runsynergy")
    fake.calls.clear()
    rt.sync.sync("runsynergy")  # a plain scheduled sync an hour later
    asked = {name for name, _ in fake.calls}
    assert "mijn_schema" in asked
    assert "mijn_resultaten" not in asked and "mijn_berichten" not in asked


def test_the_calendar_link_carries_on_when_the_mcp_fails(portal, fake, monkeypatch) -> None:
    rt, client = portal
    monday = _monday(rt)
    feed.save(rt.settings.secrets_dir, LINK)
    _serve_calendar(monkeypatch, _calendar(_coach_event(rt, monday + timedelta(days=1))))
    _link(client, fake)
    fake.revoked.add(1)  # the link was revoked in RunSynergy
    results = {r.dataset: r for r in rt.sync.sync("runsynergy", ["trainings"])}
    assert results["trainings"].error is None
    assert [r["extra"]["club"] for r in _trainings(rt)] == ["Track group"]


def test_the_mcp_tool_views_carry_the_runsynergy_data(portal, fake) -> None:
    from test_mcp import call

    rt, client = portal
    _link(client, fake)
    rt.sync.sync("runsynergy")
    thursday = _monday(rt) + timedelta(days=3)
    day = call(rt, "vibesynergy_day", date=thursday.isoformat())
    assert day["data"]["runsynergy"]["group_trainings"][0]["role"] == "runner"
    span = {"start": _monday(rt).isoformat(), "end": (thursday + timedelta(days=7)).isoformat()}
    planned = call(rt, "vibesynergy_plan", **span)
    assert [g["via"] for g in planned["data"]["runsynergy_trainings"]] == ["mcp", "mcp"]
    calendar = call(rt, "vibesynergy_calendar", **span)
    assert len(calendar["data"]["runsynergy"]["group_trainings"]) == 2
