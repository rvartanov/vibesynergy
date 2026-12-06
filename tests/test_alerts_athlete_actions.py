"""Portal actions that end an alert by the athlete's own doing mark it so (#224)."""

from __future__ import annotations

from dataclasses import replace

from fastapi.testclient import TestClient

from vibesynergy import alerts
from vibesynergy.core.secrets import SecretStore
from vibesynergy.portal.app import create_portal_app
from vibesynergy.runtime import Runtime

HOST = "https://server.example.ts.net"
WRITE = {"x-vibesynergy": "portal", "origin": HOST}
PHRASE = "correct horse battery"


def _portal(runtime):
    settings = replace(runtime.settings, server={"public_url": HOST})
    rt = Runtime.open(settings)
    return rt, TestClient(create_portal_app(rt), base_url=HOST)


def _marks(rt) -> dict:
    state = SecretStore(rt.settings.secrets_dir, alerts.SECRETS).get(alerts.STATE) or {}
    return state.get(alerts.SELF, {})


def test_dismissing_an_alert_marks_it(runtime) -> None:
    rt, client = _portal(runtime)
    try:
        done = client.post("/api/alerts/dismiss", json={"key": "system:Demo"}, headers=WRITE)
        assert done.status_code == 200, done.text
        assert "system:Demo" in _marks(rt)
    finally:
        rt.close()


def test_saving_intervals_credentials_marks_sign_in_alerts(runtime) -> None:
    rt, client = _portal(runtime)
    try:
        saved = client.post(
            "/api/sources/intervals_icu/credentials",
            json={"api_key": "demo-key", "athlete_id": "i1"},
            headers=WRITE,
        )
        assert saved.status_code == 200, saved.text
        assert "kind:login" in _marks(rt)
    finally:
        rt.close()


def test_connecting_a_calendar_link_marks_sign_in_alerts(runtime, monkeypatch) -> None:
    from vibesynergy.sources.runsynergy import feed

    monkeypatch.setattr(feed, "save", lambda *_a, **_k: {"set": True, "host": "demo.example"})
    rt, client = _portal(runtime)
    try:
        saved = client.post(
            "/api/sources/runsynergy/link",
            json={"url": "https://demo.example/feed.ics"},
            headers=WRITE,
        )
        assert saved.status_code == 200, saved.text
        assert "kind:login" in _marks(rt)
    finally:
        rt.close()


def test_a_new_or_revoked_token_marks_token_alerts(runtime) -> None:
    rt, client = _portal(runtime)
    try:
        client.post("/api/mcp/passphrase", json={"new": PHRASE}, headers=WRITE)
        body = {"name": "Demo", "scopes": ["read"], "days": 30, "passphrase": PHRASE}
        created = client.post("/api/mcp/pats", json=body, headers=WRITE)
        assert created.status_code == 200, created.text
        assert "kind:token" in _marks(rt)
        token_id = created.json()["data"]["tokens"][0]["id"]
        revoked = client.post("/api/mcp/pats/revoke", json={"id": token_id}, headers=WRITE)
        assert revoked.status_code == 200, revoked.text
        assert any(k.startswith("token:") for k in _marks(rt))
    finally:
        rt.close()
