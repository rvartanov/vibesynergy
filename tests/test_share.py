"""Share links: chosen portal pages behind a secret public address."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from vibesynergy.api.app import create_app
from vibesynergy.core.timeutil import utc_now
from vibesynergy.portal import share
from vibesynergy.query import shared_view, thresholds, workout_reading
from vibesynergy.runtime import Runtime

PUBLIC = "server.example.ts.net"
WRITE = {"x-vibesynergy": "portal", "origin": f"https://{PUBLIC}"}


@pytest.fixture
def public(runtime):
    settings = replace(runtime.settings, server={"public_url": f"https://{PUBLIC}"})
    rt = Runtime.open(settings)
    yield rt, TestClient(create_app(rt, with_mcp=False), base_url=f"https://{PUBLIC}")
    rt.close()


def test_link_life_cycle(runtime) -> None:
    code, row = share.create(runtime.engine, "person-a", ["training", "activities"])
    assert len(code) >= 43 and row["state"] == "active" and "token_hash" not in row
    link = share.resolve(runtime.engine, code)
    assert link.title == "person-a" and link.pages == ("activities", "training")
    assert share.list_links(runtime.engine)[0]["uses"] == 1
    later = utc_now() + timedelta(days=8)
    assert share.resolve(runtime.engine, code, now=later) is None  # expired after 7 days
    assert share.revoke(runtime.engine, row["id"]) and not share.revoke(runtime.engine, row["id"])
    assert share.resolve(runtime.engine, code) is None
    assert share.resolve(runtime.engine, "x" * 43) is None
    for bad in (("", ["training"]), ("Anna", []), ("Anna", ["settings"])):
        with pytest.raises(ValueError):
            share.create(runtime.engine, *bad)


def test_shared_view_shows_only_its_pages(public) -> None:
    rt, client = public
    code, _ = share.create(rt.engine, "person-a", ["training"])
    base = f"/vibesynergy/share/{code}"
    first = client.get(base, follow_redirects=False)
    assert first.status_code == 307 and first.headers["location"] == f"{code}/"
    assert client.get(f"/share/{code}/api/meta").status_code == 200  # as the Funnel forwards
    page = client.get(f"{base}/")
    assert page.status_code == 200 and 'js/app.js"' in page.text
    assert "noindex" in page.headers["x-robots-tag"]
    version = client.get(f"{base}/version")
    assert version.status_code == 200 and version.headers["cache-control"] == "no-store"
    assert client.get(f"{base}/static/js/app.js").status_code == 200
    meta = client.get(f"{base}/api/meta").json()["data"]
    assert meta["share"] == {
        "title": "person-a",
        "pages": ["training"],
        "all": False,
        "can_write": False,
    }
    assert client.get(f"{base}/api/training").status_code == 200
    for blocked in ("/api/body", "/api/settings", "/api/mcp_clients", "/api/share_links"):
        assert client.get(f"{base}{blocked}").status_code == 403
    assert client.get("/vibesynergy/share/nope/").status_code == 404
    assert client.get(f"/vibesynergy/share/{'a' * 43}/").status_code == 404


def test_a_shared_view_reads_workouts_without_the_athletes_own_values(public) -> None:
    """How a zone feels is coaching text; heart rate, pace and power stay with the athlete."""
    rt, client = public
    thresholds.set_value(rt.engine, sport="run", metric="lthr", value=160.0)
    code, _ = share.create(rt.engine, "person-a", [share.ALL])
    shown = client.get(f"/vibesynergy/share/{code}/api/meta").json()["data"]["workout_reading"]
    assert shown["feel"]["effort"] and shown["own"] == {}
    own = workout_reading.reading(rt.engine, shared=False)["own"]
    assert list(own) == ["run"] and own["run"]["lthr"] == 160.0
    assert len(own["run"]["zones"]["hr"]) == 7


def test_the_best_efforts_follow_the_activities_page(public) -> None:
    rt, client = public
    path = "/api/activity-efforts?id=strava:1234567"
    activities, _ = share.create(rt.engine, "person-a", ["activities"])
    training, _ = share.create(rt.engine, "person-a", ["training"])
    # Allowed, but there is no such activity.
    missing = client.get(f"/vibesynergy/share/{activities}{path}")
    assert missing.status_code == 404 and missing.json()["code"] == "no_activity"
    assert client.get(f"/vibesynergy/share/{training}{path}").status_code == 403
    assert client.get(f"/vibesynergy{path}").status_code == 404  # no share link
    # The comparison tells about other activities, which a link need not show.
    before = "/api/activity-efforts-before?id=strava:1234567"
    assert client.get(f"/vibesynergy/share/{activities}{before}").status_code == 403


def test_data_history_and_sources_shares_gate_their_apis(public) -> None:
    rt, client = public
    data_code, _ = share.create(rt.engine, "Sync reader", ["data"])
    data_base = f"/vibesynergy/share/{data_code}"
    for path in ("/api/data", "/api/coverage", "/api/files", "/api/history"):
        assert client.get(f"{data_base}{path}").status_code == 200
    for blocked in ("/api/settings", "/api/mcp_clients", "/api/prefs"):
        assert client.get(f"{data_base}{blocked}").status_code == 403

    history_code, _ = share.create(rt.engine, "History reader", ["history"])
    history_base = f"/vibesynergy/share/{history_code}"
    for path in ("/api/data", "/api/history"):
        assert client.get(f"{history_base}{path}").status_code == 200
    assert client.get(f"{history_base}/api/settings").status_code == 403

    with pytest.raises(ValueError):
        share.create(rt.engine, "Sources reader", ["sources"])


def test_diary_and_day_shares_gate_their_apis(public) -> None:
    rt, client = public
    diary_code, _ = share.create(rt.engine, "Diary reader", ["diary"])
    diary_base = f"/vibesynergy/share/{diary_code}"
    assert client.get(f"{diary_base}/api/diary").status_code == 200
    # The day's health numbers (HRV, resting heart rate, sleep, form) stay out of a
    # diary-only link; a link that also shows the metrics gets them.
    assert client.get(f"{diary_base}/api/diary").json()["data"]["days"] == {}
    assert client.get(f"{diary_base}/api/today").status_code == 403
    assert client.get(f"{diary_base}/api/day", params={"date": "2026-09-01"}).status_code == 403

    day_code, _ = share.create(rt.engine, "Day reader", ["today"])
    day_base = f"/vibesynergy/share/{day_code}"
    assert client.get(f"{day_base}/api/today").status_code == 200
    assert client.get(f"{day_base}/api/diary").status_code == 403


def test_write_only_when_the_link_may(public) -> None:
    rt, client = public
    body = {"source": "withings", "start": "2026-09-01", "end": "2026-09-02"}
    read, _ = share.create(rt.engine, "Dad", ["data"])
    reply = client.post(f"/vibesynergy/share/{read}/api/resync", json=body, headers=WRITE)
    assert reply.status_code == 403
    write, _ = share.create(rt.engine, "Me on the road", ["data"], can_write=True)
    reply = client.post(f"/vibesynergy/share/{write}/api/resync", json=body, headers=WRITE)
    assert reply.status_code != 403  # reaches the endpoint (which judges the request itself)
    assert client.post(f"/vibesynergy/share/{write}/api/resync", json=body).status_code == 403


def test_revoked_link_stops_at_once(public) -> None:
    rt, client = public
    code, row = share.create(rt.engine, "person-a", ["training"])
    assert client.get(f"/vibesynergy/share/{code}/api/meta").status_code == 200
    share.revoke(rt.engine, row["id"])
    assert client.get(f"/vibesynergy/share/{code}/api/meta").status_code == 404


def test_personal_calendar_context_is_not_added_to_existing_shared_pages(public):
    from vibesynergy.core.timeutil import today_in
    from vibesynergy.model import PlannedItem
    from vibesynergy.normalize.normaliser import write_records

    rt, client = public
    day = today_in(rt.settings.timezone)
    raw = rt.raw.put(
        source="caldav",
        dataset="calendar",
        item_key="synthetic",
        payload=b"{}",
        content_type="application/json",
    )
    with rt.engine.begin() as conn:
        write_records(
            conn,
            [PlannedItem("private", day, "commitment", title="Private calendar title")],
            source="caldav",
            raw_item_id=raw.id,
        )
    code, _ = share.create(rt.engine, "Existing reader", ["today", "dashboard", "calendar"])
    for path in ("today", "dashboard", "calendar"):
        reply = client.get(f"/vibesynergy/share/{code}/api/{path}")
        assert reply.status_code == 200
        assert "Private calendar title" not in reply.text
        assert "calendar_url" not in reply.text


def test_the_calendar_page_is_events_only_without_metrics(public, monkeypatch) -> None:
    from vibesynergy.portal.routes import health

    rt, client = public
    monkeypatch.setattr(health.catalog, "check_metrics", lambda engine, ids: None)
    monkeypatch.setattr(
        health.qs, "daily_values", lambda engine, ids, span: {ids[0]: {span.start: 71.5}}
    )
    monkeypatch.setattr(health.training, "daily_trimp", lambda *a: {a[1].start: 71.5})
    for pages, shown in ((["calendar"], False), (["calendar", "metrics"], True)):
        code, _ = share.create(rt.engine, "Reader", pages)
        for metric in ("body.weight", "load"):
            url = f"/vibesynergy/share/{code}/api/calendar"
            data = client.get(url, params={"metric": metric}).json()["data"]
            assert bool(data["days"]) is shown
            assert "events" in data


def test_everything_link_follows_new_pages_and_edits_save_in_place(public) -> None:
    from vibesynergy.portal.app import create_portal_app

    rt, client = public
    owner = TestClient(create_portal_app(rt), base_url="http://localhost")
    code, row = share.create(rt.engine, "Coach A", ["training"])
    base = f"/vibesynergy/share/{code}"
    assert client.get(f"{base}/api/gear").status_code == 403
    # The owner ticks Everything on the open link: same address, saved directly.
    edit = owner.post(
        f"/api/share_links/{row['id']}", json={"pages": ["*"]}, headers={"x-vibesynergy": "portal"}
    )
    assert edit.status_code == 200 and edit.json()["data"]["link"]["pages"] == ["*"]
    shared = client.get(f"{base}/api/meta").json()["data"]
    assert shared["athlete"] is None  # a visitor is not told whose drafts the browser keeps
    meta = shared["share"]
    assert meta["all"] and {"coach", "zones", "gear", "dashboard"} <= set(meta["pages"])
    for allowed in ("/api/gear", "/api/thresholds", "/api/coach/feed", "/api/daily-coaching"):
        assert client.get(f"{base}{allowed}").status_code != 403, allowed
    for blocked in ("/api/settings", "/api/coach", "/api/share_links", "/api/prefs"):
        assert client.get(f"{base}{blocked}").status_code == 403, blocked
    renamed = owner.post(
        f"/api/share_links/{row['id']}",
        json={"title": "Coach A (coach)"},
        headers={"x-vibesynergy": "portal"},
    )
    assert renamed.json()["data"]["link"]["title"] == "Coach A (coach)"
    listing = owner.get("/api/share_links").json()["data"]
    assert "gear" in listing["pages"] and listing["all"] == "*"
    share.revoke(rt.engine, row["id"])
    gone = owner.post(
        f"/api/share_links/{row['id']}", json={"pages": ["*"]}, headers={"x-vibesynergy": "portal"}
    )
    assert gone.status_code >= 400


def test_without_a_public_address_the_dialog_says_so_first(runtime, public) -> None:
    """No [server] public_url: the list says links can't be made yet (#36)."""
    from vibesynergy.portal.app import create_portal_app

    bare = TestClient(create_portal_app(runtime), base_url="http://localhost")
    data = bare.get("/api/share_links").json()["data"]
    assert data["ready"] is False
    made = bare.post(
        "/api/share_links",
        json={"title": "Coach", "pages": ["training"]},
        headers={"x-vibesynergy": "portal"},
    )
    assert made.status_code == 400 and "public_url" in made.text
    rt, _ = public
    owner = TestClient(create_portal_app(rt), base_url="http://localhost")
    assert owner.get("/api/share_links").json()["data"]["ready"] is True


def test_every_share_choice_has_its_own_label() -> None:
    """Two pages named "Calendar" looked like one page listed twice (#43)."""
    import re
    from pathlib import Path

    js = Path(__file__).parents[1] / "src/vibesynergy/portal/static/js/settings_shares.js"
    names = dict(re.findall(r'^\s*"?([a-z*]+)"?: N\("([^"]+)"\)', js.read_text(), re.M))
    labels = [names[p] for p in share.CHOICES]
    assert len(labels) == len(set(labels)), labels


def _owner_texts(rt) -> str:
    """Every text of the owner's own coach settings, each with "made-up"; the own profile's
    article."""
    from vibesynergy.query import coach, coach_log, coach_profiles, kb_notes, kb_seeds, knowledge

    kb_seeds.sync(rt.engine, create_only=True)
    note = {"id": "a", "kind": "preference", "text": "made-up note"}
    for kind, payload in (
        ("policy", {"instructions": "made-up instruction"}),
        ("context", {"constraints": [note]}),
    ):
        drafted = coach.save_draft(rt.engine, kind, payload, expected_version=0, actor="portal")
        coach.activate(rt.engine, kind, expected_version=drafted["version"], actor="portal")
    profile = coach_profiles.listing(rt.engine, "en")["profiles"][0]["slug"]
    coach_profiles.save_custom(rt.engine, profile, "made-up profile")
    own = coach_profiles.own_slug(profile)
    cited = [{"citation": "made-up source"}]
    knowledge.upsert_article(rt.engine, slug=own, author="user", sources=cited)
    kb_notes.add_note(
        rt.engine, own, "made-up remark", author="client:coach", reason="made-up reason"
    )
    assert "made-up note" in str(coach_log.diff(rt.engine, "context", "context", 1))
    assert "made-up profile" in str(coach_log.diff(rt.engine, "article", own, 1))
    return own


@pytest.mark.parametrize("in_use", [True, False])
def test_the_coach_settings_go_with_no_link(public, in_use) -> None:
    """Instructions, memory and the own version of a coach profile stay with the owner, on
    every address a link may read."""
    from vibesynergy.query import coach_profiles

    rt, client = public
    own = _owner_texts(rt)
    if not in_use:
        coach_profiles.reset_custom(rt.engine, own.removeprefix(coach_profiles.OWN_PREFIX))
    log = "/coach-log/diff"
    asked = {
        "/coach-log": [
            "",
            *(f"?kind={k}" for k in ("memory", "policy", "source", "article")),
            f"?target={own}",
        ],
        log: [f"?kind={k}&target={k}&version={v}" for k in ("policy", "context") for v in (1, 2)]
        + [f"?kind=article&target={own}&version=1"],
        "/kb/article": [f"?slug={own}", f"?slug={own.removeprefix('own-')}"],
        "/knowledge/article": [f"?slug={own}", f"?slug={own.removeprefix('own-')}"],
        "/kb/search": ["?q=made", f"?q={own}"],
        "/kb/list": [f"?tab={t}{a}" for t in ("methods", "articles") for a in ("", "&archived=1")],
        "/coach/report/": ["1", "2", "3"],
        "/coach/feed": ["", "?include_retracted=true"],
    }
    code, _ = share.create(rt.engine, "person-a", ["*"], can_write=True)
    base = f"/vibesynergy/share/{code}/api"
    routes = sorted({r for page in share.PAGES.values() for r in page["read"]})
    assert set(asked) <= set(routes)
    for route in routes:
        for query in asked.get(route, [""]):
            reply = client.get(f"{base}{route}{query}")
            assert "made-up" not in reply.text, route + query
            if route != "/kb/search":  # it says back what was asked
                assert own not in reply.text, route + query
    for query in asked[log]:
        assert client.get(f"{base}{log}{query}").status_code == 404
    for route in ("/kb/article", "/knowledge/article"):
        assert client.get(f"{base}{route}?slug={own}").status_code == 404
        assert client.get(f"{base}{route}?slug={own.removeprefix('own-')}").status_code == 200
    assert client.get(f"{base}/coach-log?kind=article").json()["data"]["entries"]


def test_a_link_opens_a_message_and_not_the_rest_of_the_log(public) -> None:
    from sqlalchemy import insert

    from vibesynergy.core.timeutil import today_in
    from vibesynergy.query import coach_workouts
    from vibesynergy.store.schema import coach_decision_log

    rt, client = public
    said = coach_workouts.coach_write(
        rt.engine,
        entry_type="note",
        summary="A made-up message.",
        for_date=today_in(rt.settings.timezone),
        author="client:coach",
        idempotency_key="shared-note",
    )
    with rt.engine.begin() as conn:
        other = conn.execute(
            insert(coach_decision_log).values(
                subject_id=1,
                entry_type="memory",
                kind="note",
                meta={},
                text="made-up",
                author="x",
                at=utc_now(),
            )
        ).inserted_primary_key[0]
    code, _ = share.create(rt.engine, "person-a", ["coach"])
    base = f"/vibesynergy/share/{code}/api/coach"
    assert "A made-up message." in client.get(f"{base}/report/{said['id']}").text
    assert client.get(f"{base}/report/{other}").status_code == 404
    task = client.get(f"{base}/tasks").json()["data"]["tasks"][0]
    assert set(task) == set(shared_view.TASK_FIELDS)


def test_a_link_that_may_write_decides_only_on_what_it_shows(public) -> None:
    from vibesynergy.query import kb_wiki, knowledge

    rt, client = public
    own = _owner_texts(rt)
    article = kb_wiki.create_custom(
        rt.engine, "articles", "Hills", "A made-up text.", author="user"
    )
    ordinary = article["slug"]
    code, _ = share.create(rt.engine, "person-a", ["coach"], can_write=True)
    base = f"/vibesynergy/share/{code}/api/knowledge"
    for slug, status in ((own, 404), (ordinary, 200)):
        waiting = knowledge.propose_change(
            rt.engine,
            kind="article",
            target=slug,
            rationale="A made-up reason to change this text.",
            author="client:coach",
            changes={"body_md": "Another made-up text."},
        )
        reply = client.post(f"{base}/proposal/reject", headers=WRITE, json={"id": waiting["id"]})
        assert reply.status_code == status, reply.text
